"""v2.11 LUMI-262 — alerts through the dedicated admin bot (``admin/alerts.py``): one failing message per episode,
one recovery, the rate limit, prod only unless listed, a sender that never raises and never logs its token.
No network, no real Telegram."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

from admin import alerts as al
from admin import health as hl
from admin import registry as rg
from admin import rules as rl
from admin.health import AMBER, GREEN, RED, CheckResult
from admin.registry import AlertsConfig

TZ = timezone(timedelta(hours=2))
BOT = "123456:ADMIN-BOT-SECRET-TOKEN-xyz"
CFG = AlertsConfig(chat_id=4242, instances=("prod",), token=BOT)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 11, 18, 0, tzinfo=TZ)

    def __call__(self) -> datetime:
        return self.now

    def tick(self, minutes: float) -> None:
        self.now += timedelta(minutes=minutes)


def _run(**checks: str) -> list[CheckResult]:
    return [CheckResult(name, status, "down — unreachable" if status == RED else "") for name, status in checks.items()]


def _machine(cfg=CFG):
    clock, sender = Clock(), al.FakeSender()
    return al.Alerts(cfg, sender, clock=clock), clock, sender


def test_one_failing_and_one_recovery_message_per_episode():
    alerts, clock, sender = _machine()
    alerts.observe({"prod": _run(server=GREEN, state=GREEN)})
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED, state=RED, mood=AMBER)})
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED, state=GREEN)})  # the red set changes: nothing more
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN, state=GREEN)})
    assert sender.sent == ["⚠ Lumi prod failing: server (down — unreachable), state (down — unreachable)"
                           " — «any check red»",  # v5.3: the text gains the rule
                           "✓ Lumi prod recovered after 2 min — «any check red»"]
    assert alerts.status() | {"last_sent": {}} == {"on": True, "why": None, "instances": ["prod"], "failing": [],
                                                   "last_sent": {}}


def test_a_flapping_instance_sends_one_failing_message_within_the_window():
    alerts, clock, sender = _machine()
    for _ in range(3):  # red 1 min, green 1 min, three times — within 10 minutes
        alerts.observe({"prod": _run(server=RED)})
        clock.tick(1)
        alerts.observe({"prod": _run(server=GREEN)})
        clock.tick(1)
    assert [m[0] for m in sender.sent] == ["⚠", "✓"]
    alerts.observe({"prod": _run(server=RED)})  # still red when the window ends → its message goes then
    clock.tick(5)
    alerts.observe({"prod": _run(server=RED)})
    assert [m[0] for m in sender.sent] == ["⚠", "✓", "⚠"]


def test_a_recovery_is_never_sent_without_a_failing_message():
    alerts, clock, sender = _machine()
    alerts.observe({"prod": _run(server=RED)})
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN)})
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED)})  # suppressed by the rate limit
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN)})  # so no recovery for it
    assert [m[0] for m in sender.sent] == ["⚠", "✓"]


def test_dev_is_ignored_unless_listed():
    alerts, clock, sender = _machine()
    alerts.observe({"dev": _run(server=RED), "prod": _run(server=GREEN)})
    assert sender.sent == []
    both, _, sender2 = _machine(AlertsConfig(chat_id=1, instances=("prod", "dev"), token=BOT))
    both.observe({"dev": _run(server=RED)})
    assert sender2.sent == ["⚠ Lumi dev failing: server (down — unreachable) — «any check red»"]


def test_a_failed_send_is_retried_on_the_next_run():
    alerts, clock, sender = _machine()
    sender.fail = True
    alerts.observe({"prod": _run(server=RED)})
    sender.fail = False
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED)})
    assert len(sender.sent) == 1


def test_alerts_are_off_without_a_token_or_a_chat_id_and_the_runner_is_unaffected(tmp_path):
    for cfg in (AlertsConfig(chat_id=None, token=BOT), AlertsConfig(chat_id=1, token="")):
        alerts = al.Alerts(cfg, None)
        alerts.observe({"prod": _run(server=RED)})
        assert alerts.status()["on"] is False and "alerts are off" in alerts.status()["why"]
    calls = []
    runner = hl.HealthRunner([], tmp_path / "health.jsonl", on_run=lambda latest: calls.append(latest))
    runner.run_once()
    boom = hl.HealthRunner([], tmp_path / "h2.jsonl", on_run=lambda latest: 1 / 0)
    assert boom.run_once() == {} and calls == [{}]  # a failing hook never stops the checks


def test_a_message_is_redacted_and_its_details_capped():
    clock, sender = Clock(), al.FakeSender()
    alerts = al.Alerts(CFG, sender, clock=clock, redact=lambda name, text: text.replace("SECRET-1", "•••"))
    alerts.observe({"prod": [CheckResult("model", RED, "x" * 300 + " SECRET-1")]})
    assert "SECRET-1" not in sender.sent[0] and len(sender.sent[0]) < 200


def test_review_3_a_secret_cut_by_the_cap_is_still_redacted():
    clock, sender = Clock(), al.FakeSender()
    secret = "SECRET-1-A-LONGER-VALUE"
    alerts = al.Alerts(CFG, sender, clock=clock, redact=lambda name, text: text.replace(secret, "•••"))
    alerts.observe({"prod": [CheckResult("model", RED, "x" * 110 + " " + secret)]})  # the cap cuts it at 119
    assert "SECRET" not in sender.sent[0] and "•••" in sender.sent[0]


# --- the sender ------------------------------------------------------------------------------------------------


def test_the_sender_posts_to_the_one_chat_with_the_token_only_in_the_path():
    calls = []

    def post(url, body, timeout):
        calls.append((url, json.loads(body), timeout))
        return 200

    sender = al.TelegramSender(BOT, 4242, post=post)
    assert sender.send("⚠ Lumi prod failing: server") is True
    [(url, body, timeout)] = calls
    assert url == f"https://api.telegram.org/bot{BOT}/sendMessage"
    assert body == {"chat_id": 4242, "text": "⚠ Lumi prod failing: server", "disable_web_page_preview": True}
    assert BOT not in json.dumps(body) and timeout == 10.0 and BOT not in repr(sender)


@pytest.mark.parametrize("post", [
    lambda url, body, timeout: (_ for _ in ()).throw(OSError(f"connect to {url} failed")),
    lambda url, body, timeout: 401,
])
def test_a_failing_send_is_swallowed_and_logged_without_the_token(caplog, post):
    caplog.set_level(logging.WARNING, logger="lumi.admin.alerts")
    assert al.TelegramSender(BOT, 4242, post=post).send("x") is False
    assert caplog.records and BOT not in caplog.text


# --- the registry: the alerts block ---------------------------------------------------------------------------------


_ADMIN = """instances:
  prod: {root: /instances/prod, url: "http://192.168.1.197:8765", project: lumi-prod}
"""


def _home(tmp_path, alerts_yaml: str = "", bot: str | None = BOT):
    home = tmp_path / "admin"
    home.mkdir(parents=True)
    (home / "admin.yaml").write_text(_ADMIN + alerts_yaml, encoding="utf-8")
    secrets = "admin:\n  token: " + "t" * 40 + "\n"
    if bot is not None:
        secrets += f"alerts:\n  telegram_token: '{bot}'\n"
    (home / "secrets.yaml").write_text(secrets, encoding="utf-8")
    return home


def test_the_alerts_block_loads_and_the_token_stays_out_of_repr(tmp_path):
    cfg = rg.load(_home(tmp_path, "alerts:\n  chat_id: 4242\n"), environ={})
    assert cfg.alerts == AlertsConfig(chat_id=4242, instances=("prod",), token=BOT)
    assert cfg.alerts.off_reason is None and BOT not in repr(cfg) and "t" * 40 not in repr(cfg)


def test_no_alerts_block_means_alerts_off(tmp_path):
    cfg = rg.load(_home(tmp_path, bot=None), environ={})
    assert "chat_id" in cfg.alerts.off_reason
    cfg = rg.load(_home(tmp_path / "x", "alerts:\n  chat_id: 1\n", bot=None), environ={})
    assert "telegram_token" in cfg.alerts.off_reason


@pytest.mark.parametrize("text, key", [
    ("alerts:\n  chat_id: me\n", "alerts.chat_id"),
    ("alerts:\n  chat_id: 1\n  instances: [staging]\n", "alerts.instances"),
    ("alerts: [1]\n", "alerts must be a mapping"),
])
def test_a_bad_alerts_block_refuses_naming_the_key(tmp_path, text, key):
    with pytest.raises(rg.AdminConfigError) as err:
        rg.load(_home(tmp_path, text), environ={})
    assert key in str(err.value)


# --- v5.3 LUMI-353: the rules, the engine and the delivery ----------------------------------------------------------

LINK = "http://192.168.1.197:8767"


def _rule(**kw) -> str:
    """One rule as an ``alerts.yaml`` list item (flow style)."""
    return "  - {" + ", ".join(f"{k}: {v}" for k, v in kw.items()) + "}\n"


def _engine(tmp_path, *rules: str, cfg=CFG, **kw):
    if rules:
        (tmp_path / rl.FILE).write_text("rules:\n" + "".join(rules), encoding="utf-8")
    clock, sender = Clock(), al.FakeSender()
    return al.Alerts(cfg, sender, clock=clock, home=tmp_path, **kw), clock, sender


def _history(tmp_path) -> list[dict]:
    return [json.loads(line) for line in (tmp_path / al.HISTORY_FILE).read_text(encoding="utf-8").splitlines()]


class FakeSamples:
    """The two things the engine reads from ``admin.samples.Samples``: the container events and the minute rows."""

    def __init__(self) -> None:
        self.minutes: list[dict] = []
        self.evts: list[dict] = []

    def events(self, *, since=None, group=None) -> list[dict]:
        return [e for e in self.evts if since is None or datetime.fromisoformat(e["ts"]) >= since]

    def event(self, when, what: str, service: str = "server", group: str = "dev", **kw) -> None:
        self.evts.append({"kind": "container", "group": group, "service": service, "ts": when.isoformat(),
                          "what": what, **kw})


def test_v5_3_no_file_the_default_rule_and_its_state_and_history(tmp_path):
    alerts, clock, sender = _engine(tmp_path)
    assert [r["id"] for r in alerts.view()["rules"]] == ["any-check-red"] and alerts.view()["problem"] is None
    alerts.observe({"prod": _run(server=RED)})
    clock.tick(2)
    alerts.observe({"prod": _run(server=GREEN)})
    assert sender.sent == ["⚠ Lumi prod failing: server (down — unreachable) — «any check red»",
                           "✓ Lumi prod recovered after 2 min — «any check red»"]
    rows = _history(tmp_path)
    assert [(r["what"], r["sent"], r["rule"], r["scope"]) for r in rows] == [
        ("failing", True, "any-check-red", "prod"), ("recovered", True, "any-check-red", "prod")]
    assert not (tmp_path / rl.FILE).exists()  # nothing written until the first edit
    state = json.loads((tmp_path / al.STATE_FILE).read_text())
    assert state["rate"] == {"any-check-red|prod": "2026-11-11T18:00:00+02:00"} and state["firings"] == {}


def test_v5_3_a_broken_file_runs_the_default_and_says_why(tmp_path):
    alerts, clock, sender = _engine(tmp_path, "  - {id: x, kind: check, scope: [prod], severity: loud}\n")
    view = alerts.view()
    assert [r["id"] for r in view["rules"]] == ["any-check-red"] and "severity" in view["problem"]
    alerts.observe({"prod": _run(server=RED)})
    assert len(sender.sent) == 1


def test_v5_3_the_check_evaluator_amber_for_n_minutes_and_model_failures(tmp_path):
    failures = {"prod": 0}
    alerts, clock, sender = _engine(
        tmp_path, _rule(id="mood-amber", kind="check", scope="[prod]", check="mood", turns="'amber or red'",
                        for_min=2, severity="critical"),
        _rule(id="model", kind="check", scope="[prod]", check="model", failures=3, severity="critical"),
        model_failures=lambda name: failures[name])
    for _ in range(2):  # amber for under 2 minutes: nothing yet
        alerts.observe({"prod": _run(mood=AMBER, model=GREEN)})
        clock.tick(1)
    assert sender.sent == []
    alerts.observe({"prod": _run(mood=AMBER, model=GREEN)})
    assert sender.sent == ["⚠ Lumi prod failing: mood — «mood amber or red for 2 minutes»"]
    failures["prod"] = 4  # the model check green, but 4 failures in the hour
    clock.tick(1)
    alerts.observe({"prod": _run(mood=AMBER, model=GREEN)})
    assert sender.sent[-1] == ("⚠ Lumi prod failing: 4 model failures in the last hour — "
                               "«model red, or 3 failures in 1 hour»")
    clock.tick(1)
    failures["prod"] = 0
    alerts.observe({"prod": _run(mood=GREEN, model=GREEN)})
    assert sender.sent[-2:] == ["✓ Lumi prod recovered after 4 min — «mood amber or red for 2 minutes»",
                                "✓ Lumi prod recovered after 1 min — «model red, or 3 failures in 1 hour»"]


def test_v5_3_the_container_evaluator_events_fire_and_recover_after_their_window(tmp_path):
    samples = FakeSamples()
    alerts, clock, sender = _engine(
        tmp_path, _rule(id="restart", kind="container", scope="[prod, dev]", event="restart_or_oom",
                        severity="critical"),
        _rule(id="crash", kind="container", scope="[dev]", event="exit_nonzero", severity="critical"),
        _rule(id="flaky", kind="container", scope="[dev]", event="restarts", count=3, window_min=10,
              severity="critical"), cfg=AlertsConfig(chat_id=1, instances=("prod", "dev"), token=BOT),
        samples=samples)
    alerts.observe({})
    samples.event(clock.now - timedelta(seconds=30), "die", exit_code=137, oom=True)
    samples.event(clock.now, "restart", count=1)
    samples.event(clock.now, "die", service="telegram-inbound", exit_code=143)  # a stop: not an error exit
    clock.tick(1)
    alerts.observe({})
    assert sender.sent == ["⚠ Lumi dev failing: server OOM killed (exit 137), server restarted — "
                           "«a restart or an OOM kill»"]
    clock.tick(5)
    samples.event(clock.now, "die", exit_code=1)
    samples.event(clock.now, "restart", count=2)
    samples.event(clock.now, "restart", count=3)
    clock.tick(1)
    alerts.observe({})
    assert sender.sent[1] == ("⚠ Lumi dev failing: server exited with 1 — «an exit with an error code»; "
                              "server: 3 restarts in 10 min — «3 restarts in 10 minutes»")  # one run: one message
    clock.tick(10)
    alerts.observe({})  # the window passed with no new event: all three recover
    assert [m[:13] for m in sender.sent[2:]] == ["✓ Lumi dev re"] * 3


def test_v5_3_the_container_evaluator_memory_and_cpu_for_n_minutes(tmp_path):
    samples = FakeSamples()
    alerts, clock, sender = _engine(
        tmp_path, _rule(id="mem", kind="container", scope="[prod]", event="memory", percent=85, for_min=3,
                        severity="critical"),
        _rule(id="cpu", kind="container", scope="[box]", event="cpu", percent=150, severity="critical"),
        samples=samples)

    def minute(mem: int, cpu: float) -> None:
        ts = clock.now.isoformat()
        samples.minutes.extend([{"ts": ts, "group": "prod", "service": "server", "mem": mem, "limit": 1000,
                                 "cpu": 5.0}, {"ts": ts, "group": "box", "service": "admin", "mem": 1, "limit": 0,
                                               "cpu": cpu}])

    for _ in range(3):
        minute(900, 10.0)
        alerts.observe({})
        clock.tick(1)
    assert sender.sent == []
    minute(910, 240.0)
    alerts.observe({})
    assert sender.sent == ["⚠ Lumi prod failing: server memory 91 % of the limit — «memory over 85 % of the limit "
                           "for 3 minutes»", "⚠ Lumi box failing: admin CPU 240 % — «CPU over 150 %»"]
    clock.tick(5)  # no fresh row says nothing about now: they recover
    alerts.observe({})
    assert [m[:16] for m in sender.sent[2:]] == ["✓ Lumi prod reco", "✓ Lumi box recov"]


def test_v5_3_quiet_hours_hold_and_go_as_one_message_once_critical_ignores_them(tmp_path):
    alerts, clock, sender = _engine(
        tmp_path, _rule(id="server-red", kind="check", scope="[prod, dev]", check="server", severity="warning",
                        quiet="'01:00-08:00'"),
        _rule(id="state-red", kind="check", scope="[prod]", check="state", severity="critical",
              quiet="'01:00-08:00'"), cfg=AlertsConfig(chat_id=1, instances=("prod", "dev"), token=BOT))
    clock.now = datetime(2026, 11, 12, 1, 30, tzinfo=TZ)
    alerts.observe({"prod": _run(server=RED, state=GREEN), "dev": _run(server=GREEN)})
    clock.tick(30)
    alerts.observe({"prod": _run(server=RED, state=RED), "dev": _run(server=RED)})
    assert sender.sent == ["⚠ Lumi prod failing: state (down — unreachable) — «state red»"]  # critical: at once
    clock.tick(60)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=RED)})  # prod's recovers at night
    assert len(sender.sent) == 1
    clock.now = datetime(2026, 11, 12, 7, 59, tzinfo=TZ)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=RED)})
    assert len(sender.sent) == 1
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=RED)})
    assert sender.sent[1] == ("⏸ Lumi — held overnight:\n"
                              "· prod 01:30: server (down — unreachable) — «server red» — recovered after 1 h 30 min\n"
                              "· dev 02:00: server (down — unreachable) — «server red» — still failing")
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=RED)})
    assert len(sender.sent) == 2  # sent once
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=GREEN)})
    assert sender.sent[2] == "✓ Lumi dev recovered after 6 h 2 min — «server red»"  # the batch was its message
    held = [r for r in _history(tmp_path) if r["reason"] == "quiet_hours"]
    assert [(r["scope"], r["sent"]) for r in held] == [("prod", False), ("dev", False)]
    batch = [r for r in _history(tmp_path) if r["what"] == "quiet-hours batch"]
    assert [(r["scope"], r["sent"]) for r in batch] == [("prod", True), ("dev", True)]


def test_v5_3_a_rules_rate_limit(tmp_path):
    alerts, clock, sender = _engine(tmp_path, _rule(id="server-red", kind="check", scope="[prod]", check="server",
                                                    severity="critical", rate_limit_min=30))
    alerts.observe({"prod": _run(server=RED)})
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN)})
    clock.tick(1)
    events = alerts.observe({"prod": _run(server=RED)})
    assert events[0]["why"] == al.held_rate(30) and len(sender.sent) == 2
    clock.tick(27)
    alerts.observe({"prod": _run(server=RED)})
    assert len(sender.sent) == 2
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED)})  # the window ended, still firing: it goes now
    assert len(sender.sent) == 3 and sender.sent[2].startswith("⚠ Lumi prod failing: server")


def test_v5_3_reminders_repeat_until_acknowledged_and_the_firing_stays_listed(tmp_path):
    alerts, clock, sender = _engine(tmp_path, _rule(id="server-red", kind="check", scope="[prod]", check="server",
                                                    severity="critical", repeat_min=15), panel_url=LINK + "/",
                                    incident_of=lambda name: "prod-20261111-180000")
    alerts.observe({"prod": _run(server=RED)})
    assert sender.sent == [f"⚠ Lumi prod failing: server (down — unreachable) — «server red»\n"
                           f"{LINK}/#/server/incidents?id=prod-20261111-180000"]
    for _ in range(14):
        clock.tick(1)
        alerts.observe({"prod": _run(server=RED)})
    assert len(sender.sent) == 1
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED)})
    assert sender.sent[1] == (f"🔁 Lumi prod still failing since 18:00 (15 min): server (down — unreachable) — "
                              f"«server red»\n{LINK}/#/server/incidents?id=prod-20261111-180000")
    [firing] = alerts.view()["firing"]
    acked = alerts.ack(firing["id"])
    assert acked["acked"] == "2026-11-11T18:15:00+02:00"
    clock.tick(30)
    alerts.observe({"prod": _run(server=RED)})
    assert len(sender.sent) == 2 and alerts.view()["firing"][0]["acked"]  # no more reminders; still listed
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN)})
    assert sender.sent[2].startswith("✓ Lumi prod recovered") and alerts.view()["firing"] == []
    rows = alerts.history(30)
    assert [r["what"] for r in rows] == ["recovered", "reminder", "failing"]
    assert {r["ack"] for r in rows} == {"2026-11-11T18:15:00+02:00"}
    with pytest.raises(KeyError):
        alerts.ack("nope")


@pytest.mark.parametrize("until, held, goes_at", [
    ("1h", "held — snoozed until 19:00", datetime(2026, 11, 11, 19, 0, tzinfo=TZ)),
    ("morning", "held — snoozed until 08:00", datetime(2026, 11, 12, 8, 0, tzinfo=TZ)),
])
def test_v5_3_snooze_holds_one_rule_for_an_hour_or_until_the_morning(tmp_path, until, held, goes_at):
    alerts, clock, sender = _engine(tmp_path)
    view = alerts.snooze("any-check-red", until)
    assert view["snoozed_until"] == goes_at.isoformat() and view["words"] == "any check red"
    clock.tick(10)
    events = alerts.observe({"prod": _run(server=RED)})
    assert events[0]["why"] == held and sender.sent == []
    clock.now = goes_at - timedelta(minutes=1)
    assert alerts.observe({"prod": _run(server=RED)}) == [] and sender.sent == []  # said once
    clock.now = goes_at
    alerts.observe({"prod": _run(server=RED)})
    assert len(sender.sent) == 1 and alerts.view()["rules"][0]["snoozed_until"] is None
    with pytest.raises(ValueError):
        alerts.snooze("any-check-red", "forever")
    with pytest.raises(KeyError):
        alerts.snooze("nope", "1h")


def test_v5_3_mute_keeps_a_rule_evaluated_and_recorded_but_never_sent(tmp_path):
    alerts, clock, sender = _engine(tmp_path)
    alerts.mute("any-check-red")
    written, problem = rl.load(tmp_path, rl.Known(), CFG)  # the first edit writes the defaults with the change
    assert problem is None and [(r.id, r.muted) for r in written] == [("any-check-red", True)]
    events = alerts.observe({"prod": _run(server=RED)})
    assert events[0]["why"] == al.HELD_MUTED and sender.sent == []
    assert alerts.view()["firing"][0]["muted"] is True and alerts.status()["failing"] == ["prod"]
    clock.tick(1)
    alerts.unmute("any-check-red")
    alerts.observe({"prod": _run(server=RED)})
    assert len(sender.sent) == 1
    assert [(r["reason"], r["sent"]) for r in _history(tmp_path)] == [("muted", False), (None, True)]


def test_v5_3_mute_refuses_while_the_file_is_broken(tmp_path):
    alerts, _, _ = _engine(tmp_path, "  - {id: x, kind: kettle}\n")
    before = (tmp_path / rl.FILE).read_text()
    with pytest.raises(al.Refused, match="fix the file"):
        alerts.mute("any-check-red")
    assert (tmp_path / rl.FILE).read_text() == before


def test_v5_3_two_alerts_of_one_incident_make_one_message(tmp_path):
    samples = FakeSamples()
    rules = (_rule(id="server-red", kind="check", scope="[dev]", check="server", severity="critical"),
             _rule(id="restart", kind="container", scope="[dev]", event="restart_or_oom", severity="critical"),
             _rule(id="state-red", kind="check", scope="[dev]", check="state", severity="critical"))
    alerts, clock, sender = _engine(tmp_path, *rules, samples=samples, incident_of=lambda name: "dev-1")
    samples.event(clock.now, "restart", count=1)
    alerts.observe({"dev": _run(server=RED, state=GREEN)})
    assert sender.sent == ["⚠ Lumi dev failing: server (down — unreachable) — «server red»; server restarted — "
                           "«a restart or an OOM kill»\nincident dev-1"]  # one run, one message; the id only
    clock.tick(1)
    events = alerts.observe({"dev": _run(server=RED, state=RED)})
    assert events == [{"ts": "2026-11-11T18:01:00+02:00", "instance": "dev", "what": "failing", "sent": False,
                       "why": "held — grouped with «server red» — same incident", "rule": "state-red"}]
    assert len(sender.sent) == 1


def test_v5_3_the_same_rule_flapping_inside_one_incident_is_not_grouped(tmp_path):
    alerts, clock, sender = _engine(tmp_path, incident_of=lambda name: "prod-1")  # v2.11's flap, one incident
    for _ in range(3):
        alerts.observe({"prod": _run(server=RED)})
        clock.tick(1)
        alerts.observe({"prod": _run(server=GREEN)})
        clock.tick(1)
    alerts.observe({"prod": _run(server=RED)})
    clock.tick(5)
    alerts.observe({"prod": _run(server=RED)})
    assert [m[0] for m in sender.sent] == ["⚠", "✓", "⚠"]


def test_v5_3_the_state_survives_a_restart_of_the_engine(tmp_path):
    alerts, clock, sender = _engine(tmp_path, _rule(id="server-red", kind="check", scope="[prod, dev]",
                                                    check="server", severity="warning", quiet="'22:00-07:00'"),
                                    cfg=AlertsConfig(chat_id=1, instances=("prod", "dev"), token=BOT))
    alerts.observe({"prod": _run(server=RED), "dev": _run(server=GREEN)})
    clock.tick(2)
    after = al.Alerts(alerts.cfg, sender, clock=clock, home=tmp_path)  # a restart mid-firing
    after.observe({"prod": _run(server=GREEN), "dev": _run(server=GREEN)})
    assert sender.sent == ["⚠ Lumi prod failing: server (down — unreachable) — «server red»",
                           "✓ Lumi prod recovered after 2 min — «server red»"]  # the firing continued
    clock.tick(1)
    after = al.Alerts(alerts.cfg, sender, clock=clock, home=tmp_path)
    events = after.observe({"prod": _run(server=RED), "dev": _run(server=GREEN)})
    assert events[0]["why"] == al.HELD_RATE and len(sender.sent) == 2  # the rate window survived
    after.snooze("server-red", "1h")
    snoozed = al.Alerts(alerts.cfg, sender, clock=clock, home=tmp_path)
    assert snoozed.view()["rules"][0]["snoozed_until"] == "2026-11-11T19:03:00+02:00"  # the snooze survived
    clock.now = datetime(2026, 11, 11, 23, 0, tzinfo=TZ)
    after.observe({"prod": _run(server=GREEN), "dev": _run(server=RED)})  # dev queued for the morning
    again = al.Alerts(alerts.cfg, sender, clock=clock, home=tmp_path)
    assert again.view()["firing"] == after.view()["firing"] and again.held == after.held and again.held
    assert again.view()["rules"][0]["last_fired"] == {"ts": "2026-11-11T23:00:00+02:00", "scope": "dev"}
    clock.now = datetime(2026, 11, 12, 7, 0, tzinfo=TZ)
    again.observe({"prod": _run(server=GREEN), "dev": _run(server=RED)})
    assert sender.sent[2:] == ["⏸ Lumi — held overnight:\n· dev 11-11 23:00: server (down — unreachable) — "
                               "«server red» — still failing"]  # the queue survived, and goes once


def test_v5_3_the_history_keeps_400_days_and_reads_by_days(tmp_path):
    alerts, clock, sender = _engine(tmp_path)
    old = {"firing": "f", "rule": "any-check-red", "scope": "prod", "what": "failing", "sent": True, "why": None}
    lines = [old | {"ts": (clock.now - timedelta(days=d)).isoformat()} for d in (401, 40)]
    (tmp_path / al.HISTORY_FILE).write_text("".join(json.dumps(r) + "\n" for r in lines) + "not json\n")
    alerts.observe({"prod": _run(server=RED)})
    kept = _history(tmp_path)
    assert [r["ts"][:10] for r in kept] == ["2026-10-02", "2026-11-11"]  # the 401-day line is gone
    assert [r["ts"][:10] for r in alerts.history(30)] == ["2026-11-11"]
    assert [r["ts"][:10] for r in alerts.history(400)] == ["2026-11-11", "2026-10-02"]


def test_v5_3_log_usage_and_schedule_rules_are_kept_but_not_evaluated_yet(tmp_path):
    alerts, clock, sender = _engine(
        tmp_path, _rule(id="tools", kind="log", scope="[prod]", logger="lumi.tools", count=3),
        _rule(id="cost", kind="usage", scope="[lili]", over=5),
        _rule(id="brief", kind="schedule", scope="[lili]", hours=12))
    view = alerts.view()
    assert [(r["id"], r["evaluated"]) for r in view["rules"]] == [("tools", False), ("cost", False),
                                                                    ("brief", False)]
    assert alerts.observe({"prod": _run(server=RED)}) == [] and sender.sent == []
