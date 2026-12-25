"""v5.4 (LUMI-358): the audit's four watchers — the deploy agent's log, the settings files changed outside the panel,
the window's actions and Docker's container events — over fixtures; the first run seeds, the cursors survive a
restart, nothing the panel did itself is reported again, and no secret value is ever written."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from admin import audit as au
from admin import containers as ct
from admin import edit as ed
from admin import watchers as wt
from tests._admin_world import (
    LABEL_SECRET,
    NOW,
    SECRETS,
    FakeDocker,
    all_secret_values,
    build_world,
    redact_all,
)

pytestmark = pytest.mark.usefixtures("roomy_admin_disk")  # the world's disk, never the host's (tests/conftest.py)


class Clock:
    def __init__(self, when):
        self.when = when

    def __call__(self):
        return self.when


def world(tmp_path: Path):
    _app, cfg, runner, _servers, _health = build_world(tmp_path)
    clock = Clock(NOW)
    audit = au.Audit(cfg.home / "audit-unit.jsonl", clock=clock)
    watchers = wt.Watchers(cfg, audit, runner, clock=clock, redact=lambda text: redact_all(cfg, text))
    return watchers, cfg, runner, audit, clock


def rows(audit: au.Audit, **filters) -> list[dict]:
    """Oldest first."""
    return list(reversed(audit.entries(**filters)[0]))


def append(path: Path, *lines: str) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write("".join(line + "\n" for line in lines))


def at(seconds: float) -> str:
    """A deploy.log stamp, ``seconds`` after NOW (local time)."""
    return (NOW + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S")


# --- agent ----------------------------------------------------------------------------------------------------------


def test_the_first_run_seeds_and_records_nothing(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    (cfg.instances[1].data / "actions.jsonl").write_text('{"ts": "2026-11-10T14:00:00+02:00", "action": "upload", '
                                                         '"path": "old.md"}\n', encoding="utf-8")
    watchers.run()
    assert rows(audit) == []  # the deploy.log's lines, the files, the old action: all before v5.4's first minute
    state = json.loads((cfg.home / wt.WATCH_FILE).read_text(encoding="utf-8"))
    assert set(state) == {"agent", "outside", "window", "docker"}
    assert state["agent"]["offset"] == (cfg.agent_lock.parent / "deploy.log").stat().st_size
    assert (cfg.home / wt.WATCH_FILE).stat().st_mode & 0o777 == 0o600


def test_agent_a_deploy_a_confirm_and_prods_deploy_with_its_archive_once_its_outcome_comes(tmp_path):
    watchers, cfg, runner, audit, _clock = world(tmp_path)
    log = cfg.agent_lock.parent / "deploy.log"
    watchers.run()
    append(log, f"{at(-600)} dev: deploying 0123456789abcdef as sha-0123456 (was fedcba9876543210, containers)",
           f"{at(-480)} dev: 0123456789abcdef is live — the smoke is green",
           f"{at(-420)} prod: the owner confirmed v5.4.0",
           f"{at(-419)} prod: deploying v5.4.0 as v5.4.0 (was v5.3.1, containers)",
           f"{at(-390)} prod: her data is archived → /home/ich/lumi/prod/backups/data-20261110-1453-v5.3.1.tar.gz")
    watchers.run()
    got = rows(audit)
    assert [(r["source"], r["action"], r["instance"], r["target"], r["result"]) for r in got] == [
        ("agent", "deploy", "dev", "0123456789abcdef", "done"), ("agent", "confirm", "prod", "v5.4.0", "done")]
    assert got[0]["changes"] == {"from": "fedcba9876543210", "to": "0123456789abcdef", "tag": "sha-0123456"}
    assert got[0]["ts"] == (NOW - timedelta(seconds=480)).isoformat()  # the outcome line's time
    # prod's deploy waits for its outcome — across a panel restart (a new runner over the same cursor file)
    again = wt.Watchers(cfg, audit, runner, clock=watchers.clock)
    append(log, f"{at(-300)} prod: v5.4.0 is live — the smoke is green")
    again.run()
    last = rows(audit)[-1]
    assert (last["action"], last["instance"], last["target"], last["result"]) == ("deploy", "prod", "v5.4.0", "done")
    assert last["changes"] == {"from": "v5.3.1", "to": "v5.4.0", "tag": "v5.4.0",
                               "archive": "/home/ich/lumi/prod/backups/data-20261110-1453-v5.3.1.tar.gz"}
    again.run()
    assert len(rows(audit)) == 3  # nothing twice


def test_agent_a_failed_smoke_a_rollback_and_a_failed_pull(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    log = cfg.agent_lock.parent / "deploy.log"
    watchers.run()
    append(log, f"{at(-900)} dev: deploying aaaa111 as sha-aaaa111 (was bbbb222, containers)",
           f"{at(-840)} dev: aaaa111 failed the smoke — health didn't answer; server (restarted) — back to bbbb222 "
           "(containers)",
           f"{at(-839)} dev: `env LUMI_IMAGE_TAG=sha-bbbb222 docker compose --env-file /deploy/compose/dev.env -f "
           "/deploy/compose/compose.yaml up -d --remove-orphans` failed: no such image",
           f"{at(-700)} prod: rolling back v5.4.0 (containers) → v5.3.1 (containers) (by hand)",
           f"{at(-640)} prod: v5.3.1 is live — the smoke says: lumi.log has 2 errors since the start",
           f"{at(-600)} dev: deploying cccc333 as sha-cccc333 (was bbbb222, containers)",
           f"{at(-590)} dev: `env LUMI_IMAGE_TAG=sha-cccc333 docker compose --env-file /deploy/compose/dev.env -f "
           "/deploy/compose/compose.yaml pull --quiet` failed: net/http: timeout",
           f"{at(-500)} superseded images removed: sha-0000000",
           f"{at(-400)} prod: deploying v5.4.1 as v5.4.1 (was v5.3.1, containers)",
           f"{at(-399)} prod: `tar -czf /home/ich/lumi/prod/backups/data-x.tar.gz -C /home/ich/lumi/prod data` failed: "
           "tar: data/x: file changed as we read it",
           "tar: exiting with failure status — not deploying; starting it again")  # the output's second line
    watchers.run()
    got = [(r["action"], r["instance"], r["target"], r["changes"], r["result"]) for r in rows(audit)]
    assert got[3:] == [("deploy", "prod", "v5.4.1", {"from": "v5.3.1", "to": "v5.4.1", "tag": "v5.4.1"},
                        "failed: tar -czf /home/ich/lumi/prod/backups/data-x.tar.gz -C /home/ich/lumi/prod data "
                        "failed")]
    del got[3:]
    assert got == [
        ("deploy", "dev", "aaaa111", {"from": "bbbb222", "to": "aaaa111", "tag": "sha-aaaa111"},
         "failed: health didn't answer; server (restarted) — back to bbbb222"),
        ("rollback", "prod", "v5.3.1", {"from": "v5.4.0", "to": "v5.3.1"},
         "failed: lumi.log has 2 errors since the start"),
        ("deploy", "dev", "cccc333", {"from": "bbbb222", "to": "cccc333", "tag": "sha-cccc333"},
         "failed: docker compose pull --quiet failed"),
    ]


def test_v5_4_review_2_a_write_that_fails_half_way_writes_each_entry_once_and_no_false_failure(tmp_path, monkeypatch):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    log = cfg.agent_lock.parent / "deploy.log"
    actions = cfg.instances[0].data / "actions.jsonl"
    watchers.run()
    real, failed = audit.record, []

    def full_disk_once(action, *args, **kwargs):
        if action in ("confirm", "rename") and action not in failed:
            failed.append(action)
            raise OSError(28, "No space left on device")
        return real(action, *args, **kwargs)

    monkeypatch.setattr(audit, "record", full_disk_once)
    append(log, f"{at(-600)} dev: deploying 0123456789abcdef as sha-0123456 (was fedcba9876543210, containers)",
           f"{at(-480)} dev: 0123456789abcdef is live — the smoke is green",
           f"{at(-419)} prod: deploying v5.4.0 as v5.4.0 (was v5.3.1, containers)",
           f"{at(-418)} prod: the owner confirmed v5.4.0")
    append(actions, json.dumps({"ts": "2026-11-10T14:40:00+02:00", "action": "upload", "path": "notes/a.md"}),
           json.dumps({"ts": "2026-11-10T14:41:00+02:00", "action": "rename", "path": "notes/a.md",
                       "to": "notes/b.md"}))
    watchers.run()  # the confirm's write and then the rename's write fail; the steps after them still run
    assert failed == ["confirm", "rename"]
    watchers.run()
    append(log, f"{at(-300)} prod: v5.4.0 is live — the smoke is green")
    watchers.run()
    assert [(r["source"], r["action"], r["instance"], r["target"], r["result"]) for r in rows(audit)] == [
        ("agent", "deploy", "dev", "0123456789abcdef", "done"),
        ("window", "upload", "prod", "notes/a.md", "done"),
        ("agent", "confirm", "prod", "v5.4.0", "done"),
        ("window", "rename", "prod", "notes/a.md → notes/b.md", "done"),
        ("agent", "deploy", "prod", "v5.4.0", "done")]  # once each, and prod's deploy not "failed: no outcome"


def test_agent_a_cut_log_is_read_from_its_start(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    log = cfg.agent_lock.parent / "deploy.log"
    watchers.run()
    log.write_text(f"{at(-60)} prod: the owner confirmed v5.4.1\n", encoding="utf-8")  # shorter than the offset
    watchers.run()
    assert [(r["action"], r["target"]) for r in rows(audit)] == [("confirm", "v5.4.1")]


# --- outside -----------------------------------------------------------------------------------------------------------


def test_outside_a_changed_setting_is_one_entry_with_its_diff_and_an_unchanged_file_none(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    dev = cfg.instances[1]
    watchers.run()
    path = dev.root / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("scheduler:\n  enabled: true",
                                                             "scheduler:\n  enabled: false"), encoding="utf-8")
    watchers.run()
    watchers.run()
    got = rows(audit)
    assert [(r["source"], r["action"], r["instance"], r["target"], r["result"]) for r in got] == [
        ("outside", "settings changed", "dev", "settings.yaml", "done")]
    assert got[0]["changes"] == {"scheduler.enabled": [True, False]}


def test_outside_a_secret_is_named_never_shown_and_never_kept(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    dev = cfg.instances[1]
    watchers.run()
    path = dev.root / "secrets.yaml"
    old = SECRETS["dev"]["providers.anthropic_api_key"]
    new = "sk-NEW-ROTATED-SECRET-0042"
    path.write_text(path.read_text(encoding="utf-8").replace(old, new) + "  openai_api_key: 'sk-ADDED-SECRET-0043'\n",
                    encoding="utf-8")
    watchers.run()
    (entry,) = rows(audit)
    assert (entry["action"], entry["target"]) == ("secrets changed", "secrets.yaml")
    assert entry["changes"] == {"providers.anthropic_api_key": "(secret)", "providers.openai_api_key": "(secret)"}
    for f in (audit.path, cfg.home / wt.WATCH_FILE):
        text = f.read_text(encoding="utf-8")
        assert [s for s in [*all_secret_values(), new, "sk-ADDED-SECRET-0043"] if s in text] == [], f


def test_outside_an_unparsable_file_is_one_failed_entry_until_it_parses_again(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    path = cfg.instances[0].root / "settings.yaml"
    good = path.read_text(encoding="utf-8")
    watchers.run()
    path.write_text("bridge: [\n", encoding="utf-8")
    watchers.run()
    path.write_text("bridge: [\n# still broken\n", encoding="utf-8")
    watchers.run()
    assert [(r["action"], r["instance"], r["result"]) for r in rows(audit)] == [
        ("settings changed", "prod", "failed: unreadable")]
    path.write_text(good.replace("bridge:\n  enabled: true", "bridge:\n  enabled: false"), encoding="utf-8")
    watchers.run()
    last = rows(audit)[-1]
    assert (last["result"], last["changes"]) == ("done", {"bridge.enabled": [True, False]})  # against the last good


def test_outside_the_panels_own_write_is_never_outside_and_an_earlier_outside_edit_comes_first(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    dev = cfg.instances[1]
    watchers.run()
    plan = ed.plan_settings(dev.root, {"persona.think_show": "open"})
    with watchers.panel_write(dev):
        ed.apply(plan, ed.hashes(plan.old))
    watchers.run()
    assert rows(audit) == []  # the panel's write is known — the panel's own audit line is app.py's to write
    path = dev.root / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("scheduler:\n  enabled: true",
                                                             "scheduler:\n  enabled: false"), encoding="utf-8")
    plan = ed.plan_settings(dev.root, {"bridge.enabled": "false"})  # previewed after the outside edit
    with watchers.panel_write(dev):
        ed.apply(plan, ed.hashes(plan.old))
    watchers.run()
    got = rows(audit)
    assert [(r["source"], r["changes"]) for r in got] == [("outside", {"scheduler.enabled": [True, False]})]


def test_v5_6_outside_a_text_added_changed_or_removed_by_hand_is_one_entry_each_and_the_panels_save_none(tmp_path):
    from admin import texts as tx

    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    dev = cfg.instances[1]
    copy = dev.root / "authored" / "core" / "nudges.md"
    copy.parent.mkdir(parents=True)
    copy.write_text("перша\n", encoding="utf-8")
    watchers.run()  # the first run seeds: the copies already there are known
    release = tx.Release("test", "випуск\n")
    with watchers.panel_write(dev):
        tx.plan_save(dev.root, "core/nudges.md", "панель\n", release).write(None)
    watchers.run()
    assert rows(audit) == []
    copy.write_text("рукою\n", encoding="utf-8")
    (dev.root / "authored" / "core" / "emoji.md").write_text("x\n", encoding="utf-8")
    (dev.root / "authored" / "core" / "config.py").write_text("x\n", encoding="utf-8")  # not one of her texts
    watchers.run()
    watchers.run()
    copy.unlink()
    watchers.run()
    got = [(r["source"], r["action"], r["target"], r["agent"], r["changes"]) for r in rows(audit)]
    assert got == [
        ("outside", "text changed", "core/emoji.md", "lili", {"core/emoji.md": "added by hand"}),
        ("outside", "text changed", "core/nudges.md", "lili", {"core/nudges.md": "changed by hand"}),
        ("outside", "text changed", "core/nudges.md", "lili", {"core/nudges.md": "removed by hand"})]
    assert "рукою" not in (cfg.home / "audit-watch.json").read_text(encoding="utf-8")


def test_v5_6_outside_a_state_kept_by_an_older_panel_takes_the_copies_as_known(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    dev = cfg.instances[1]
    watchers.run()
    del watchers.state()["outside"]["dev"]["texts"]  # as v5.5 wrote it
    copy = dev.root / "authored" / "core" / "nudges.md"
    copy.parent.mkdir(parents=True)
    copy.write_text("перша\n", encoding="utf-8")
    watchers.run()
    assert rows(audit) == []
    copy.write_text("друга\n", encoding="utf-8")
    watchers.run()
    assert [r["changes"] for r in rows(audit)] == [{"core/nudges.md": "changed by hand"}]


@pytest.mark.parametrize("action", ed.WRITE_ACTIONS)
def test_v5_6_a_restart_after_any_write_of_the_panel_is_not_an_outside_one(tmp_path, action):
    """v5.5's model and schedule saves were missing: their restarts were recorded as made outside the panel. "text keep"
    restarts nothing, so a restart after it is somebody else's (code review #24)."""
    watchers, _cfg, runner, audit, clock = world(tmp_path)
    watchers.run()
    runner.docker_events = [ev(40, "restart", "dev", "server")]
    audit.record(action, "dev", "x", source="panel", ts=(NOW + timedelta(seconds=45)).isoformat())
    clock.when = NOW + timedelta(seconds=300)
    watchers.run()
    assert len(rows(audit, source="docker")) == (1 if action == "text keep" else 0)


def test_v5_6_every_action_of_the_panels_write_path_is_a_known_write():
    source = (Path(wt.__file__).parent / "app.py").read_text(encoding="utf-8")
    used = set(re.findall(r'(?:\bwrite|plan_or_write)\(\w+, "([^"]+)"', source))
    assert {"settings", "model save", "schedule save", "text save", "text keep"} <= used <= set(ed.WRITE_ACTIONS)


def test_outside_a_refused_write_teaches_nothing(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    dev = cfg.instances[1]
    watchers.run()
    plan = ed.plan_settings(dev.root, {"bridge.enabled": "false"})
    path = dev.root / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "# an edit after the preview\n", encoding="utf-8")
    try:
        with watchers.panel_write(dev):
            ed.apply(plan, ed.hashes(plan.old))
    except ed.Stale:
        pass
    else:  # pragma: no cover - the apply must refuse
        raise AssertionError("a stale plan was applied")
    assert [(r["source"], r["changes"]) for r in rows(audit)] == [("outside", {})]  # the comment, found first
    path.write_text(path.read_text(encoding="utf-8") + "# and another\n", encoding="utf-8")
    watchers.run()
    assert len(rows(audit)) == 2


# --- window --------------------------------------------------------------------------------------------------------


def test_window_each_action_line_is_one_entry_with_its_source_and_agent(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    actions = cfg.instances[0].data / "actions.jsonl"
    watchers.run()
    append(actions, json.dumps({"ts": "2026-11-10T14:40:00+02:00", "action": "upload", "path": "notes/a.md",
                                "size": 120, "client": "desktop/5.4.0"}),
           json.dumps({"ts": "2026-11-10T14:41:00+02:00", "action": "rename", "path": "notes/a.md",
                       "to": "notes/b.md", "client": "desktop/5.4.0"}),
           "not json",
           json.dumps({"ts": "2026-11-10T14:42:00+02:00", "action": "trash", "path": "notes/b.md",
                       "to": ".trash/b.md"}))
    with actions.open("a", encoding="utf-8") as f:
        f.write('{"ts": "2026-11-10T14:43:00+02:00", "action": "restore"')  # half a line: waits for its end
    watchers.run()
    got = rows(audit)
    assert [(r["source"], r["agent"], r["instance"], r["action"], r["target"], r["changes"], r.get("client"), r["ts"])
            for r in got] == [
        ("window", "lili", "prod", "upload", "notes/a.md", {"size": 120}, {"app": "desktop/5.4.0"},
         "2026-11-10T14:40:00+02:00"),
        ("window", "lili", "prod", "rename", "notes/a.md → notes/b.md", {}, {"app": "desktop/5.4.0"},
         "2026-11-10T14:41:00+02:00"),
        ("window", "lili", "prod", "trash", "notes/b.md → .trash/b.md", {}, None, "2026-11-10T14:42:00+02:00")]
    with actions.open("a", encoding="utf-8") as f:
        f.write(', "path": ".trash/b.md"}\n')
    watchers.run()
    assert [(r["action"], r["target"]) for r in rows(audit)][-1] == ("restore", ".trash/b.md")


def test_window_the_panels_own_line_is_no_second_entry(tmp_path):
    """v5.8: the panel's correction of a fact is in the audit already; one sent past the panel is still an entry."""
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    actions = cfg.instances[0].data / "actions.jsonl"
    watchers.run()
    line = {"ts": "2026-11-10T14:40:00+02:00", "action": "fact-correct", "size": 12}
    append(actions, json.dumps(line | {"client": "admin"}), json.dumps(line | {"action": "fact-pin", "client": "cli/5.8.0"}))
    watchers.run()
    assert [(r["source"], r["action"], r["client"]) for r in rows(audit)] == [("window", "fact-pin", {"app": "cli/5.8.0"})]
    append(actions, json.dumps(line | {"client": "admin"}))
    watchers.run()
    watchers.run()
    assert len(rows(audit)) == 1


# --- docker ----------------------------------------------------------------------------------------------------------


def ev(seconds: float, action: str, instance: str, service: str, exit_code: int | None = None) -> dict:
    return {"time": NOW.timestamp() + seconds, "action": action, "project": f"lumi-{instance}", "service": service,
            "exit_code": exit_code}


def test_docker_outside_stop_start_restart_are_one_entry_each_and_what_the_panel_or_a_deploy_did_is_none(tmp_path):
    watchers, cfg, runner, audit, clock = world(tmp_path)
    watchers.run()  # seeds at NOW
    runner.docker_events = [
        ev(10, "die", "dev", "server", 143), ev(11, "stop", "dev", "server"),                        # an outside stop
        ev(20, "die", "dev", "telegram-inbound", 0), ev(21, "stop", "dev", "telegram-inbound"),
        ev(22, "start", "dev", "telegram-inbound"), ev(22.5, "restart", "dev", "telegram-inbound"),  # a restart
        ev(30, "die", "prod", "telegram-outbound", 1), ev(30.2, "start", "prod", "telegram-outbound"),  # a crash
        ev(95, "die", "prod", "server", 0), ev(96, "stop", "prod", "server"),            # the panel's stop
        ev(140, "restart", "dev", "telegram-outbound"),                                  # a settings write's restart
        ev(210, "die", "prod", "server", 0), ev(211, "stop", "prod", "server"),          # inside prod's deploy
        ev(214, "start", "prod", "server"),
        ev(450, "start", "dev", "server"),                                               # after it: outside
        ev(470, "start", "other", "server"), ev(480, "stop", "admin", "admin"),          # not an instance's
        ev(570, "stop", "prod", "telegram-inbound"),                                     # the last minute: waits
    ]
    audit.record("stop", "prod", "server", source="panel", ts=(NOW + timedelta(seconds=100)).isoformat())
    audit.record("settings", "dev", "persona.think_show", source="panel",
                 ts=(NOW + timedelta(seconds=150)).isoformat())
    append(cfg.agent_lock.parent / "deploy.log", f"{at(200)} prod: deploying v5.4.0 as v5.4.0 (was v5.3.1, containers)",
           f"{at(230)} prod: v5.4.0 is live — the smoke is green")
    clock.when = NOW + timedelta(seconds=600)
    watchers.run()
    docker = [(r["action"], r["instance"], r["target"], r["changes"], r["ts"]) for r in rows(audit, source="docker")]
    stamp = lambda s: (NOW + timedelta(seconds=s)).isoformat()  # noqa: E731
    assert docker == [("stop", "dev", "server", {}, stamp(11)), ("restart", "dev", "telegram-inbound", {}, stamp(22)),
                      ("start", "prod", "telegram-outbound", {"after_exit": 1}, stamp(30)),
                      ("start", "dev", "server", {}, stamp(450))]
    clock.when = NOW + timedelta(seconds=720)
    watchers.run()
    clock.when = NOW + timedelta(seconds=780)
    watchers.run()
    docker = [(r["action"], r["instance"], r["target"]) for r in rows(audit, source="docker")]
    assert docker[4:] == [("stop", "prod", "telegram-inbound")]  # recorded once, a run later


def test_docker_a_bare_die_is_a_stop_with_its_exit_code_and_two_dies_two_stops():
    group = [ev(0, "die", "dev", "server", 137)]
    assert wt.changes_of(group) == [{"time": group[0]["time"], "action": "stop", "changes": {"exit_code": 137}}]
    assert [c["action"] for c in wt.changes_of([ev(0, "die", "dev", "server", 1), ev(1, "die", "dev", "server", 1),
                                                 ev(2, "start", "dev", "server")])] == ["stop", "start"]


def test_docker_the_runner_reads_events_with_get_only_and_keeps_the_compose_labels_only():
    docker = FakeDocker()
    t = int(NOW.timestamp())
    docker.events = [
        {"Type": "container", "Action": "die", "time": t, "timeNano": t * 10**9 + 5,
         "Actor": {"ID": "abc", "Attributes": {"com.docker.compose.project": "lumi-dev",
                                               "com.docker.compose.service": "server", "exitCode": "137",
                                               "name": "lumi-dev-server-1", "image": "ghcr.io/x:sha-1",
                                               "com.example.note": LABEL_SECRET}}},
        {"Type": "container", "Action": "exec_start: sh", "time": t, "Actor": {"Attributes": {}}},
        {"Type": "container", "Action": "start", "time": t, "Actor": {"Attributes": {"name": "no-compose"}}},
        {"Type": "network", "Action": "connect", "time": t},
    ]
    runner = ct.DockerRunner({"dev": "lumi-dev"}, docker)
    got = runner.events(t - 60, t + 60)
    assert got == [{"time": t + 5e-9, "action": "die", "project": "lumi-dev", "service": "server", "exit_code": 137}]
    assert {m for m, _ in docker.calls} == {"GET"} and docker.calls[0][1].startswith(f"/events?since={t - 60}&until=")


def test_docker_an_unreachable_daemon_skips_the_minute_and_keeps_the_cursor(tmp_path):
    watchers, cfg, _runner, audit, clock = world(tmp_path)
    docker = FakeDocker()
    watchers.runner = ct.DockerRunner({i.name: i.project for i in cfg.instances}, docker)
    watchers.run()
    since = watchers.state()["docker"]["since"]
    docker.down = True
    clock.when = NOW + timedelta(seconds=300)
    watchers.run()  # never raises
    assert watchers.state()["docker"]["since"] == since and rows(audit) == []


# --- v5.4 LUMI-360: the Settings view's "changed outside" marks --------------------------------------------------------


def test_v5_4_outside_marks_name_each_key_changed_outside_since_the_panel_last_wrote_it():
    def e(ts: str, source: str, action: str, changes: dict, result: str = "done") -> dict:
        return {"ts": f"2026-11-19T{ts}:00+02:00", "source": source, "action": action, "changes": changes,
                "result": result}

    newest_first = [
        e("22:30", "panel", "settings", {"a": [1, 2]}),  # the panel wrote a after its outside change: no mark
        e("22:20", "panel", "settings", {"b": [1, 2]}, "refused: busy"),  # a refused write changes nothing
        e("22:14", "outside", "settings changed", {"a": ["1", "3"], "b": ["x", "y"], "TOKEN": "(secret)"}),
        e("22:10", "outside", "settings changed", {"b": ["w", "x"], "c": [1, 2]}),  # b's newer change is the mark
        e("22:05", "outside", "settings changed", {"d": [1, 2]}, "failed: unreadable"),  # unreadable: no keys known
        e("21:00", "panel", "settings", {"c": [0, 1]}),  # before c's outside change: the mark stays
        e("20:00", "window", "rename", {"size": 3}),
    ]
    marks = wt.outside_marks(newest_first)
    assert marks == {"b": "2026-11-19T22:14:00+02:00", "TOKEN": "2026-11-19T22:14:00+02:00",
                     "c": "2026-11-19T22:10:00+02:00"}
    assert wt.outside_marks([]) == {}


def test_v5_4_review_3_a_rollback_without_its_outcome_hides_container_changes_45_minutes_at_most(tmp_path):
    watchers, cfg, runner, audit, clock = world(tmp_path)
    watchers.run()  # seeds at NOW
    append(cfg.agent_lock.parent / "deploy.log",
           f"{at(60)} prod: rolling back v5.4.0 (containers) → v5.3.1 (containers) (by hand)")  # interrupted: no outcome
    runner.docker_events = [ev(600, "die", "prod", "server", 0), ev(601, "stop", "prod", "server"),  # the rollback's
                            ev(3660, "die", "prod", "server", 0), ev(3661, "stop", "prod", "server")]  # an hour on
    clock.when = NOW + timedelta(seconds=3800)
    watchers.run()
    assert [(r["action"], r["instance"], r["target"], r["ts"]) for r in rows(audit, source="docker")] == [
        ("stop", "prod", "server", (NOW + timedelta(seconds=3661)).isoformat())]
    append(cfg.agent_lock.parent / "deploy.log", f"{at(3900)} prod: deploying v5.4.1 as v5.4.1 (was v5.3.1, containers)")
    clock.when = NOW + timedelta(seconds=3960)
    watchers.run()
    assert [(r["action"], r["target"], r["result"]) for r in rows(audit, source="agent")] == [
        ("rollback", "v5.3.1", "failed: no outcome in the deploy log")]  # the next one still closes it


def test_v5_4_review_4_a_shorter_actions_file_is_seeded_at_its_end_and_a_missing_one_read_from_its_start(tmp_path):
    watchers, cfg, _runner, audit, _clock = world(tmp_path)
    actions = cfg.instances[0].data / "actions.jsonl"
    line = lambda minute, path: json.dumps({"ts": f"2026-11-10T14:{minute:02d}:00+02:00",  # noqa: E731
                                            "action": "upload", "path": path})
    watchers.run()
    append(actions, line(40, "a.md"), line(41, "b.md"), line(42, "c.md"))
    watchers.run()
    actions.write_text(line(30, "old.md") + "\n", encoding="utf-8")  # her data root restored from an older archive
    watchers.run()
    append(actions, line(45, "d.md"))
    watchers.run()
    actions.unlink()  # gone, then a new file
    watchers.run()
    append(actions, line(50, "e.md"))
    watchers.run()
    assert [r["target"] for r in rows(audit, source="window")] == ["a.md", "b.md", "c.md", "d.md", "e.md"]


def test_v5_4_review_5_a_failed_smokes_way_back_is_inside_its_deploys_window(tmp_path):
    watchers, cfg, runner, audit, clock = world(tmp_path)
    watchers.run()  # seeds at NOW
    append(cfg.agent_lock.parent / "deploy.log", f"{at(60)} prod: deploying v5.4.0 as v5.4.0 (was v5.3.1, containers)",
           f"{at(200)} prod: v5.4.0 failed the smoke — health didn't answer — back to v5.3.1 (containers)")
    runner.docker_events = [ev(490, "die", "prod", "server", 0), ev(491, "stop", "prod", "server"),  # the way back:
                            ev(500, "start", "prod", "server"),                                       # 300 s grace
                            ev(620, "die", "prod", "server", 0), ev(621, "stop", "prod", "server")]  # 7 minutes on
    clock.when = NOW + timedelta(seconds=800)
    watchers.run()
    assert [(r["action"], r["target"], r["result"]) for r in rows(audit, source="agent")] == [
        ("deploy", "v5.4.0", "failed: health didn't answer — back to v5.3.1")]
    assert [(r["action"], r["target"], r["ts"]) for r in rows(audit, source="docker")] == [
        ("stop", "server", (NOW + timedelta(seconds=621)).isoformat())]


def test_v5_4_review_6_a_time_without_an_offset_is_read_in_the_panels_zone(tmp_path):
    watchers, cfg, runner, audit, clock = world(tmp_path)
    watchers.run()
    append(cfg.instances[0].data / "actions.jsonl",
           json.dumps({"ts": "2026-11-10T14:40:00", "action": "upload", "path": "naive.md"}))  # a foreign line
    audit.record("stop", "prod", "server", source="panel", ts=(NOW + timedelta(seconds=30)).replace(tzinfo=None)
                 .isoformat())  # a hand-written panel line, inside the docker run's ±60 s
    runner.docker_events = [ev(10, "die", "prod", "server", 0), ev(11, "stop", "prod", "server")]
    clock.when = NOW + timedelta(seconds=200)
    watchers.run()  # the docker watcher reads the panel's naive line and doesn't fail
    day = timedelta(days=1)
    got = rows(audit, start=NOW - day, end=NOW + day)  # the time filter compares it without a TypeError
    assert [(r["source"], r["target"]) for r in got if r["source"] != "docker"] == [("panel", "server"),
                                                                                     ("window", "naive.md")]
    assert wt._when("2026-11-10T14:40:00").tzinfo is not None and au._when("2026-11-10T14:40:00").tzinfo is not None
    assert json.loads((cfg.home / wt.WATCH_FILE).read_text(encoding="utf-8"))["docker"]["since"] == int(
        (NOW + timedelta(seconds=200)).timestamp())  # the docker step finished its run
