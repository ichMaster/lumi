"""v5.4 (LUMI-359): the ``change`` alert rule kind — its validation, what a change is and its words, one message per
instance and run, no recovery and no reminder, a secret never in a message, quiet hours / mute / snooze / the rate
limit, a refused send tried again, and the back-test. Telegram is the fake sender (no network)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from admin import evaluators as ev
from admin import rules as rl
from tests._admin_world import NOW, SECRETS, alerts_world, all_secret_values

CHANGE = """rules:
  - id: changes
    kind: change
    scope: [prod, dev]
{extra}"""


def world(tmp_path, extra: str = ""):
    client, alerts, sender, (cfg, *_), t, run = alerts_world(tmp_path, CHANGE.format(extra=extra))
    return client, alerts, sender, cfg, t, run, client.app.state.audit


def change_messages(sender) -> list[str]:
    return [m for m in sender.sent if m.startswith("🔧")]


# --- the rule --------------------------------------------------------------------------------------------------------


def test_a_change_rule_validates_its_sources_and_refuses_a_reminder_and_the_box():
    rule = rl.validate({"id": "c", "kind": "change", "scope": ["dev"]})
    assert rule.fields == {"sources": ["panel", "outside", "agent", "docker"]} and rule.severity == "info"
    assert rule.words == "change — settings or deploys or containers"
    assert rl.validate({"id": "c", "kind": "change", "scope": ["dev"], "sources": ["window", "agent"],
                        "repeat_min": 0}).fields == {"sources": ["agent", "window"]}
    with pytest.raises(rl.RuleError, match=r"sources = 'fly' .*panel / outside / agent / docker / window"):
        rl.validate({"id": "c", "kind": "change", "scope": ["dev"], "sources": ["panel", "fly"]})
    with pytest.raises(rl.RuleError, match="sources"):
        rl.validate({"id": "c", "kind": "change", "scope": ["dev"], "sources": []})
    with pytest.raises(rl.RuleError, match="a change has no reminder"):
        rl.validate({"id": "c", "kind": "change", "scope": ["dev"], "repeat_min": 30})
    with pytest.raises(rl.RuleError, match="scope"):
        rl.validate({"id": "c", "kind": "change", "scope": ["box"]})
    with pytest.raises(rl.RuleError, match="for_min is not a field of a change rule"):
        rl.validate({"id": "c", "kind": "change", "scope": ["dev"], "for_min": 5})


def entry(source: str, action: str, target: str = "", result: str = "done", **changes) -> dict:
    return {"ts": NOW.isoformat(), "source": source, "action": action, "instance": "dev", "target": target,
            "changes": changes, "result": result}


@pytest.mark.parametrize(("e", "sources", "expected"), [
    (entry("panel", "settings", "x"), rl.DEFAULT_SOURCES, True),
    (entry("panel", "secret set", "telegram.token"), rl.DEFAULT_SOURCES, True),
    (entry("panel", "settings", "x", "refused: busy"), rl.DEFAULT_SOURCES, False),
    (entry("panel", "settings", "x", "done; restart {'server': 'failed: x'}"), rl.DEFAULT_SOURCES, True),
    (entry("panel", "probe", "model"), rl.DEFAULT_SOURCES, False),
    (entry("panel", "stop", "server"), rl.DEFAULT_SOURCES, False),  # a service action: not a write of her files
    (entry("panel", "fact corrected", "facts", text=["a", "b"]), rl.SOURCES, False),  # v5.8: her facts stay on the box
    (entry("outside", "settings changed", "settings.yaml"), rl.DEFAULT_SOURCES, True),
    (entry("outside", "settings changed", "settings.yaml", "failed: unreadable"), rl.DEFAULT_SOURCES, True),
    (entry("agent", "deploy", "v5.4.0"), rl.DEFAULT_SOURCES, True),
    (entry("agent", "confirm", "v5.4.0"), rl.DEFAULT_SOURCES, True),
    (entry("agent", "rollback", "v5.3.1"), rl.DEFAULT_SOURCES, True),
    (entry("docker", "stop", "server"), rl.DEFAULT_SOURCES, True),
    (entry("docker", "start", "server", after_exit=1), rl.DEFAULT_SOURCES, False),  # Docker's restart after a crash
    (entry("window", "upload", "a.md"), rl.DEFAULT_SOURCES, False),  # only when the rule lists window
    (entry("window", "upload", "a.md"), rl.SOURCES, True),
    (entry("outside", "settings changed", "settings.yaml"), ("panel", "agent"), False),
])
def test_what_a_change_is(e, sources, expected):
    assert ev.is_change(e, sources) is expected


def test_a_changes_words_name_keys_tags_and_services_and_never_a_secrets_value():
    assert ev.change_text(entry("outside", "settings changed", "settings.yaml",
                                **{"thoughts.quiet_hours": ["1-8", "1-7"]})) == \
        "settings changed outside the panel: thoughts.quiet_hours 1-8 → 1-7"
    assert ev.change_text(entry("outside", "secrets changed", "secrets.yaml", **{"telegram.token": "(secret)"})) == \
        "secrets.yaml: telegram.token changed outside the panel"
    assert ev.change_text(entry("agent", "deploy", "v5.4.0", tag="v5.4.0", archive="/home/ich/lumi/prod/backups/"
                                "data-20261110-1453-v5.3.1.tar.gz")) == \
        "deploy v5.4.0 (archive data-20261110-1453-v5.3.1.tar.gz), the smoke is green"
    assert ev.change_text(entry("agent", "deploy", "abc", "failed: health didn't answer — back to x", tag="sha-abc")) \
        == "deploy sha-abc, failed: health didn't answer — back to x"
    assert ev.change_text(entry("docker", "stop", "server")) == "server stopped outside the panel"
    assert ev.change_text(entry("panel", "settings", "persona.think_show", **{"persona.think_show": [None, "open"]})) \
        == "settings changed in the panel: persona.think_show default → open"
    assert ev.change_text(entry("panel", "secret set", "telegram.token")) == "secrets.yaml: telegram.token set in the panel"
    # v5.6 (LUMI-368): the text actions, and v5.5's, which no change rule told before
    assert ev.change_text(entry("outside", "text changed", "core/canon/lili.md",
                                **{"core/canon/lili.md": "changed by hand"})) == \
        "her text core/canon/lili.md changed by hand, outside the panel"
    assert ev.change_text(entry("panel", "text save", "core/styles.md", **{"core/styles.md": "+2 −1 lines"})) == \
        "her text saved in the panel: core/styles.md +2 −1 lines"
    assert ev.change_text(entry("panel", "rollback", "20261224-1", **{"core/styles.md": "+1 −2 lines"})) == \
        "her text rolled back in the panel: core/styles.md +1 −2 lines"
    for action in ("model save", "schedule save", "schedule reset", "schedule copy", "text save", "text reset",
                   "text copy", "text keep"):
        assert ev.is_change(entry("panel", action, "x", **{"a": "b"}), ("panel",)), action
    assert ev.change_text(entry("window", "rename", "a.md → b.md")) == "rename a.md → b.md in the window"
    assert ev.change_message("dev", ["a", "b"]) == "🔧 Lumi dev — 2 changes:\n· a\n· b"


# --- the engine ------------------------------------------------------------------------------------------------------


def test_one_message_per_instance_and_run_and_nothing_after_it(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path)
    run()  # the rule's first read: it starts at the stream's end
    audit.record("settings changed", "dev", "settings.yaml", source="outside",
                 changes={"thoughts.quiet_hours": ["1-8", "1-7"]})
    run()
    assert change_messages(sender) == ["🔧 Lumi dev — settings changed outside the panel: thoughts.quiet_hours 1-8 → 1-7"]
    audit.record("stop", "dev", "server", source="docker")
    audit.record("start", "dev", "server", source="docker")
    audit.record("deploy", "dev", "abc", source="agent", changes={"tag": "sha-abc"})
    audit.record("deploy", "prod", "v5.4.0", source="agent", changes={"tag": "v5.4.0"})
    audit.record("probe", "dev", "model", source="panel")  # not a change
    t[0] += timedelta(minutes=10)  # past the rate limit
    run()
    got = change_messages(sender)[1:]
    assert sorted(got) == sorted(["🔧 Lumi dev — 3 changes:\n· server stopped outside the panel\n"
                                  "· server started outside the panel\n· deploy sha-abc, the smoke is green",
                                  "🔧 Lumi prod — deploy v5.4.0, the smoke is green"])
    run(15)
    assert len(change_messages(sender)) == 3  # no recovery, no reminder
    hist = client.get("/api/alerts/history", headers={"Authorization": f"Bearer {cfg.token}"}).json()["entries"]
    assert [h["what"] for h in hist if h["rule"] == "changes"] == ["change"] * 3


def test_a_rule_added_now_says_nothing_of_the_past_and_one_switched_on_again_neither(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path)
    audit.record("settings changed", "dev", "settings.yaml", source="outside", changes={"a.b": [1, 2]})
    run(2)
    assert change_messages(sender) == []
    alerts.switch("changes", False)
    run()
    audit.record("stop", "dev", "server", source="docker")  # while the rule is off
    run()
    alerts.switch("changes", True)
    run(2)
    assert change_messages(sender) == []


def test_an_empty_audit_is_read_from_its_start(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path)
    run()
    assert alerts.change_at["changes"] == ""
    audit.record("stop", "dev", "server", source="docker")
    run()
    assert change_messages(sender) == ["🔧 Lumi dev — server stopped outside the panel"]


def test_a_secret_is_never_in_a_change_message(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path)
    run()
    token = SECRETS["dev"]["server.token"]
    audit.record("secrets changed", "dev", "secrets.yaml", source="outside", changes={"server.token": "(secret)"})
    audit.record("upload", "dev", f"notes/{token}.md", source="window")  # not listed: no message
    audit.record("stop", "dev", f"server {token}", source="docker")  # a careless source, written unredacted
    run()
    (text,) = change_messages(sender)
    assert "server.token changed outside the panel" in text
    assert [s for s in all_secret_values() if s in text] == []


def test_quiet_hours_hold_a_change_for_the_morning_message(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path, "    quiet: '14:00-16:00'\n")
    run()
    audit.record("stop", "dev", "server", source="docker")
    run()
    assert change_messages(sender) == []
    t[0] = NOW.replace(hour=16, minute=1)
    run()
    batch = [m for m in sender.sent if m.startswith("⏸")]
    assert len(batch) == 1 and "dev 15:01: 🔧 server stopped outside the panel" in batch[0]
    run(3)
    assert len([m for m in sender.sent if m.startswith(("⏸", "🔧"))]) == 1


def test_a_critical_change_rule_ignores_the_quiet_hours(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path, "    quiet: '14:00-16:00'\n    severity: critical\n")
    run()
    audit.record("stop", "dev", "server", source="docker")
    run()
    assert change_messages(sender) == ["🔧 Lumi dev — server stopped outside the panel"]


def test_mute_drops_a_change_and_snooze_holds_it_to_its_end(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path)
    run()
    alerts.mute("changes")
    audit.record("stop", "dev", "server", source="docker")
    run()
    alerts.unmute("changes")
    run()
    assert change_messages(sender) == []  # dropped, never sent later
    alerts.snooze("changes", "1h")
    audit.record("start", "dev", "server", source="docker")
    run(30)
    assert change_messages(sender) == []
    t[0] += timedelta(minutes=31)
    run()
    assert change_messages(sender) == ["🔧 Lumi dev — server started outside the panel"]


def test_the_rate_limit_holds_the_next_changes_and_sends_them_as_one(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path)
    run()
    audit.record("stop", "dev", "server", source="docker")
    run()
    audit.record("start", "dev", "server", source="docker")
    run()
    audit.record("restart", "dev", "telegram-inbound", source="docker")
    run(3)
    assert len(change_messages(sender)) == 1
    run(6)  # the 10 minutes since the first message are over
    assert change_messages(sender)[1:] == ["🔧 Lumi dev — 2 changes:\n· server started outside the panel\n"
                                           "· telegram-inbound restarted outside the panel"]


def test_a_refused_send_is_tried_again_next_run(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path)
    run()
    sender.fail = True
    audit.record("stop", "dev", "server", source="docker")
    run(2)
    sender.fail = False
    run()
    assert change_messages(sender) == ["🔧 Lumi dev — server stopped outside the panel"]


def test_the_backtest_counts_the_last_seven_days_messages_and_sends_and_writes_nothing(tmp_path):
    client, alerts, sender, cfg, t, run, audit = world(tmp_path)
    for days, minute, source, action, target in ((10, 0, "docker", "stop", "server"),      # before the 7 days
                                                 (3, 0, "docker", "stop", "server"),
                                                 (3, 0, "docker", "start", "server"),      # the same minute: one
                                                 (2, 5, "outside", "secrets changed", "secrets.yaml"),
                                                 (1, 0, "window", "upload", "a.md"),       # not listed
                                                 (1, 9, "panel", "probe", "model")):       # not a change
        audit.record(action, "dev", target, source=source,
                     ts=(NOW - timedelta(days=days) + timedelta(minutes=minute)).isoformat(),
                     changes={"telegram.token": "(secret)"} if source == "outside" else None)
    home = sorted((p.name, p.stat().st_mtime_ns) for p in cfg.home.iterdir())
    bt = client.post("/api/alerts/backtest", headers={"Authorization": f"Bearer {cfg.token}"},
                     json={"rule": {"id": "changes", "kind": "change", "scope": ["dev"]}}).json()
    assert bt["fired"] == 2 and [f["scope"] for f in bt["firings"]] == ["dev", "dev"]
    assert bt["firings"][0]["detail"].startswith("🔧 Lumi dev — 2 changes:")
    assert "telegram.token changed outside the panel" in bt["firings"][1]["detail"]
    assert sender.sent == [] and sorted((p.name, p.stat().st_mtime_ns) for p in cfg.home.iterdir()) == home
