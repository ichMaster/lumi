"""v2.11 LUMI-262 — alerts through the dedicated admin bot (``admin/alerts.py``): one failing message per episode,
one recovery, the rate limit, prod only unless listed, a sender that never raises and never logs its token.
v5.3 LUMI-353 — the rule engine and the delivery; LUMI-354 — the ``log``, ``usage`` and ``schedule`` rules, the box
scope, the back-test equal to the live firings per kind (sending and writing nothing), the editor.
No network, no real Telegram; the clock injected."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

from admin import alerts as al
from admin import evaluators as ev
from admin import health as hl
from admin import history as hs
from admin import readers as rd
from admin import registry as rg
from admin import rules as rl
from admin import usage as us
from admin.health import AMBER, GREEN, RED, CheckResult
from admin.registry import AlertsConfig

pytestmark = pytest.mark.usefixtures("roomy_admin_disk")  # the world's disk, never the host's (tests/conftest.py)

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
    assert alerts.status() | {"last_sent": {}} == {"on": True, "why": None, "instances": ["prod"], "last_sent": {}}
    assert alerts.view()["firing"] == []  # v5.3 LUMI-356: the page reads the firing alerts, not a failing list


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


def test_v5_3_review_5_a_hand_edit_is_read_before_the_rules_are_used_or_written(tmp_path):
    alerts, clock, sender = _engine(tmp_path, "  - {id: x, kind: check, scope: [prod], severity: loud}\n")
    assert alerts.view()["problem"]
    path = tmp_path / rl.FILE
    path.write_text("rules:\n" + _rule(id="state-red", kind="check", scope="[prod]", check="state"), encoding="utf-8")
    view = alerts.view()  # fixed by hand: used at once, no restart
    assert view["problem"] is None and [r["id"] for r in view["rules"]] == ["state-red"]
    alerts.observe({"prod": _run(server=RED, state=GREEN)})
    assert sender.sent == []  # the default rule no longer runs
    path.write_text(path.read_text(encoding="utf-8")
                    + _rule(id="server-red", kind="check", scope="[prod]", check="server"), encoding="utf-8")
    alerts.mute("state-red")  # the hand-added rule is not written over by the rules in memory
    assert [r.id for r in rl.parse(path.read_text(encoding="utf-8"), alerts.known)] == ["state-red", "server-red"]
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED, state=GREEN)})
    assert [m[:24] for m in sender.sent] == ["⚠ Lumi prod failing: ser"]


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
    clock.tick(5)  # no fresh row says nothing about now: nothing changes (code review #7 — it recovered before)
    alerts.observe({})
    assert len(sender.sent) == 2 and {f["rule"] for f in alerts.view()["firing"]} == {"mem", "cpu"}
    minute(910, 240.0)  # the samples come back, still over: no flap, no second message
    alerts.observe({})
    assert len(sender.sent) == 2
    clock.tick(1)
    minute(500, 10.0)  # under the limits: they recover
    alerts.observe({})
    assert [m[:16] for m in sender.sent[2:]] == ["✓ Lumi prod reco", "✓ Lumi box recov"]


def test_v5_3_review_7_the_back_test_of_a_memory_rule_counts_one_firing_across_a_gap_in_the_samples(tmp_path):
    rows = []
    for minute, mem in [(0, 900), (1, 900), (2, 900), (10, 900), (11, 900), (12, 100)]:  # 3..9: the Docker API down
        ts = (T0 + timedelta(minutes=minute)).isoformat()
        rows.append({"ts": ts, "group": "prod", "service": "server", "mem": mem, "limit": 1000, "cpu": 1.0})
    f = {"event": "memory", "services": [], "percent": 85, "for_min": 0}
    index = ev.RowIndex(rows)
    assert ev.container_condition(f, "prod", T0 + timedelta(minutes=6), [], index.latest("prod", T0 + timedelta(
        minutes=6))) is None  # no fresh sample: no data, never "recovered"
    firings = ev.replay(ev.minutes_between(T0, T0 + timedelta(minutes=12)),
                        lambda t: ev.container_condition(f, "prod", t, [], index.latest("prod", t)), 0)
    assert [(x["since"][11:16], x["until"][11:16]) for x in firings] == [("18:00", "18:12")]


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


class _TelegramLimit(al.FakeSender):
    """Refuses what Telegram refuses: a text over 4096 UTF-16 units."""

    def send(self, text: str) -> bool:
        return len(text.encode("utf-16-le")) // 2 <= al.TELEGRAM_MAX and super().send(text)


def test_v5_3_review_2_a_long_overnight_batch_is_cut_to_fit_and_the_held_entries_clear(tmp_path):
    names = ["server", "state", "mood", "model", "telegram", "scheduler", "disk", "marker", "deploy", "archive",
             "drift", "room", "voice"]
    rules = [_rule(id=f"{n}-red", kind="check", scope="[prod, dev]", check=n, severity="warning",
                   quiet="'01:00-08:00'") for n in names]
    alerts, clock, _ = _engine(tmp_path, *rules, cfg=AlertsConfig(chat_id=1, instances=("prod", "dev"), token=BOT))
    alerts.sender = sender = _TelegramLimit()
    long = "🔥 " + "x" * 300  # each detail is capped at 120 — 26 rows still pass 4096
    red = {"prod": [CheckResult(n, RED, long) for n in names], "dev": [CheckResult(n, RED, long) for n in names]}
    clock.now = datetime(2026, 11, 12, 1, 30, tzinfo=TZ)
    alerts.observe(red)
    assert sender.sent == [] and len(alerts.held) == 26
    clock.now = datetime(2026, 11, 12, 8, 0, tzinfo=TZ)
    alerts.observe(red)
    assert len(sender.sent) == 1, "the batch was refused as too long"
    text = sender.sent[0]
    assert text.startswith("⏸ Lumi — held overnight:\n· prod 01:30: server (🔥 x") and text.endswith(al.CUT_NOTE)
    assert len(text.encode("utf-16-le")) // 2 <= al.FIT_MAX + len(al.CUT_NOTE)
    assert "\n" + al.CUT_NOTE.lstrip("\n") in text  # cut at a line break, never inside a row
    assert alerts.held == []  # sent: nothing stays held, nothing is sent twice
    clock.tick(1)
    alerts.observe(red)
    assert len(sender.sent) == 1


@pytest.mark.parametrize("text", ["short", "a\n" * 1000, "😀" * 3000, "x" * 5000])
def test_v5_3_review_2_fit_keeps_a_message_within_telegrams_limit(text):
    fitted = al._fit(text)
    assert len(fitted.encode("utf-16-le")) // 2 <= al.TELEGRAM_MAX
    assert fitted == text or fitted.endswith(al.CUT_NOTE)
    assert fitted.encode("utf-16-le", errors="strict")  # never half of a surrogate pair


def test_v5_3_review_8_a_recovery_inside_quiet_hours_waits_for_the_morning_message(tmp_path):
    alerts, clock, sender = _engine(
        tmp_path, _rule(id="server-red", kind="check", scope="[prod]", check="server", severity="warning",
                        quiet="'23:00-08:00'"),
        _rule(id="state-red", kind="check", scope="[prod]", check="state", severity="critical",
              quiet="'23:00-08:00'"))
    clock.now = datetime(2026, 11, 11, 22, 50, tzinfo=TZ)
    alerts.observe({"prod": _run(server=RED, state=RED)})  # before the quiet hours: sent
    assert len(sender.sent) == 1
    clock.now = datetime(2026, 11, 12, 3, 0, tzinfo=TZ)
    alerts.observe({"prod": _run(server=GREEN, state=GREEN)})  # both recover in the night
    assert sender.sent[1:] == ["✓ Lumi prod recovered after 4 h 10 min — «state red»"]  # the critical one at once
    clock.now = datetime(2026, 11, 12, 8, 0, tzinfo=TZ)
    alerts.observe({"prod": _run(server=GREEN, state=GREEN)})
    assert sender.sent[2:] == ["⏸ Lumi — held overnight:\n· prod 11-11 22:50: server (down — unreachable) — "
                               "«server red» — recovered after 4 h 10 min"]
    held = [r for r in _history(tmp_path) if r["what"] == "recovered" and not r["sent"]]
    assert [(r["rule"], r["reason"]) for r in held] == [("server-red", "quiet_hours")]


def test_v5_3_review_8_a_muted_rule_never_rides_the_batch_and_a_snoozed_one_waits_for_its_end(tmp_path):
    alerts, clock, sender = _engine(
        tmp_path, _rule(id="server-red", kind="check", scope="[prod, dev]", check="server", severity="warning",
                        quiet="'01:00-08:00'"),
        _rule(id="state-red", kind="check", scope="[prod]", check="state", severity="warning",
              quiet="'01:00-08:00'"), cfg=AlertsConfig(chat_id=1, instances=("prod", "dev"), token=BOT))
    clock.now = datetime(2026, 11, 12, 2, 0, tzinfo=TZ)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=RED)})
    assert sender.sent == [] and len(alerts.held) == 2
    alerts.mute("state-red")
    clock.now = datetime(2026, 11, 12, 7, 30, tzinfo=TZ)
    alerts.snooze("server-red", "1h")  # until 08:30
    clock.now = datetime(2026, 11, 12, 8, 0, tzinfo=TZ)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=RED)})
    assert sender.sent == [] and [h["rule"] for h in alerts.held] == ["server-red"]  # muted: dropped; snoozed: waits
    clock.now = datetime(2026, 11, 12, 8, 31, tzinfo=TZ)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=RED)})
    assert sender.sent == ["⏸ Lumi — held overnight:\n· dev 02:00: server (down — unreachable) — «server red» — "
                           "still failing"]
    alerts.unmute("state-red")  # still red: its failing message goes now, not lost with the dropped entry
    clock.tick(1)
    alerts.observe({"prod": _run(server=GREEN, state=RED), "dev": _run(server=RED)})
    assert sender.sent[1:] == ["⚠ Lumi prod failing: state (down — unreachable) — «state red»"]


def test_v5_3_review_8_a_muted_rule_sends_no_recovery_a_snoozed_one_still_does(tmp_path):
    alerts, clock, sender = _engine(
        tmp_path, _rule(id="server-red", kind="check", scope="[prod]", check="server", severity="critical"),
        _rule(id="state-red", kind="check", scope="[prod]", check="state", severity="critical"))
    alerts.observe({"prod": _run(server=RED, state=RED)})
    assert len(sender.sent) == 1
    alerts.mute("server-red")
    alerts.snooze("state-red", "1h")
    clock.tick(2)
    alerts.observe({"prod": _run(server=GREEN, state=GREEN)})
    assert sender.sent[1:] == ["✓ Lumi prod recovered after 2 min — «state red»"]
    rec = [(r["rule"], r["sent"], r["reason"]) for r in _history(tmp_path) if r["what"] == "recovered"]
    assert sorted(rec) == [("server-red", False, "muted"), ("state-red", True, None)]


class _SlowSender(al.FakeSender):
    """Telegram slow or down: each send waits until the test lets it go."""

    def __init__(self) -> None:
        super().__init__()
        import threading

        self.entered, self.go = threading.Event(), threading.Event()

    def send(self, text: str) -> bool:
        self.entered.set()
        self.go.wait(10)
        return super().send(text)


def test_v5_3_review_10_a_slow_send_never_holds_the_routes_and_its_result_is_recorded_after(tmp_path):
    import threading
    import time

    alerts, clock, _ = _engine(tmp_path, _rule(id="server-red", kind="check", scope="[prod]", check="server",
                                               severity="critical", repeat_min=30))
    alerts.sender = sender = _SlowSender()
    run = threading.Thread(target=alerts.observe, args=({"prod": _run(server=RED)},))
    run.start()
    assert sender.entered.wait(5)  # the run is inside its send
    started = time.monotonic()
    view = alerts.view()  # the routes' reads and the owner's actions don't wait for Telegram
    [firing] = view["firing"]
    alerts.snooze("server-red", "1h")
    alerts.ack(firing["id"])
    assert time.monotonic() - started < 1.0
    assert firing["sent"] is False  # not recorded until the send answers
    sender.go.set()
    run.join(5)
    assert not run.is_alive()
    after = alerts.view()["firing"][0]
    assert after["sent"] is True and after["acked"] and sender.sent[0].startswith("⚠ Lumi prod failing")
    assert [(r["what"], r["sent"]) for r in _history(tmp_path) if r["what"] != "ack"] == [("failing", True)]
    assert alerts.status()["last_sent"]["prod"] == "2026-11-11T18:00:00+02:00"


def test_v5_3_review_10_a_refused_send_is_recorded_as_refused_and_tried_again(tmp_path):
    alerts, clock, sender = _engine(tmp_path, _rule(id="server-red", kind="check", scope="[prod]", check="server",
                                                    severity="critical", rate_limit_min=0))
    sender.fail = True
    alerts.observe({"prod": _run(server=RED)})
    assert alerts.view()["firing"][0]["sent"] is False
    sender.fail = False
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED)})
    assert len(sender.sent) == 1 and alerts.view()["firing"][0]["sent"] is True
    assert [(r["sent"], r["reason"]) for r in _history(tmp_path)] == [(False, "refused"), (True, None)]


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
    assert [(f["scope"], f["muted"]) for f in alerts.view()["firing"]] == [("prod", True)]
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


def test_v5_3_review_3_a_grouped_hold_ends_with_its_incident_and_a_critical_is_never_held_behind_a_warning(tmp_path):
    open_now = {"dev": "dev-1"}
    rules = (_rule(id="server-red", kind="check", scope="[dev]", check="server", severity="warning"),
             _rule(id="state-red", kind="check", scope="[dev]", check="state", severity="warning"),
             _rule(id="mood-red", kind="check", scope="[dev]", check="mood", severity="critical"))
    alerts, clock, sender = _engine(tmp_path, *rules, incident_of=lambda name: open_now.get(name))
    alerts.observe({"dev": _run(server=RED, state=GREEN, mood=GREEN)})
    assert sender.sent == ["⚠ Lumi dev failing: server (down — unreachable) — «server red»\nincident dev-1"]
    clock.tick(1)
    events = alerts.observe({"dev": _run(server=RED, state=RED, mood=RED)})
    assert [(e["rule"], e["sent"], e["why"]) for e in events] == [
        ("state-red", False, "held — grouped with «server red» — same incident"),  # a warning behind a warning
        ("mood-red", True, None)]  # a critical is never held behind a warning
    assert sender.sent[1] == "⚠ Lumi dev failing: mood (down — unreachable) — «mood red»\nincident dev-1"
    clock.tick(1)
    open_now["dev"] = None  # the incident closes; the held warning is told now, not two days later
    alerts.observe({"dev": _run(server=GREEN, state=RED, mood=RED)})
    assert sender.sent[2:] == ["✓ Lumi dev recovered after 2 min — «server red»",
                               "⚠ Lumi dev failing: state (down — unreachable) — «state red»\nincident dev-1"]


def test_v5_3_review_3_a_warning_stays_grouped_behind_a_critical_while_the_incident_is_open(tmp_path):
    rules = (_rule(id="state-red", kind="check", scope="[dev]", check="state", severity="critical"),
             _rule(id="server-red", kind="check", scope="[dev]", check="server", severity="warning"))
    alerts, clock, sender = _engine(tmp_path, *rules, incident_of=lambda name: "dev-1")
    alerts.observe({"dev": _run(state=RED, server=GREEN)})
    clock.tick(1)
    alerts.observe({"dev": _run(state=RED, server=RED)})
    clock.tick(1)
    alerts.observe({"dev": _run(state=RED, server=RED)})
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


# --- v5.3 LUMI-354: the log / usage / schedule rules, the box, the back-test, the editor ----------------------------

BOTH = AlertsConfig(chat_id=1, instances=("prod", "dev"), token=BOT)
T0 = datetime(2026, 11, 11, 18, 0, tzinfo=TZ)  # Clock()'s start


def _inst(tmp_path, name: str, *, scheduler: bool = True) -> rd.Instance:
    root = tmp_path / name
    (root / "data").mkdir(parents=True)
    (root / "settings.yaml").write_text(f"instance:\n  env: {name}\nscheduler:\n  enabled: {str(scheduler).lower()}\n",
                                        encoding="utf-8")
    return rd.Instance(name, root, "http://127.0.0.1:1", f"lumi-{name}")


def _line(when: datetime, level: str, logger: str, message: str) -> str:
    return f"{when:%Y-%m-%d %H:%M:%S},001 {level} {logger}: {message}\n"


def _add(path, text: str) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(text)


def _call(when: datetime, *, kind: str = "reply", origin: str = "turn") -> str:
    """One model call costing $1.00 (a million input tokens of Haiku)."""
    return json.dumps({"ts": when.isoformat(), "kind": kind, "model": "claude-haiku-4-5", "input": 1_000_000,
                       "output": 0, "cache_read": 0, "cache_write": 0, "origin": origin}) + "\n"


def _engine354(tmp_path, *rules: str, **kw):
    home = tmp_path / "admin"
    home.mkdir(parents=True, exist_ok=True)
    (home / rl.FILE).write_text("rules:\n" + "".join(rules), encoding="utf-8")
    clock, sender = Clock(), al.FakeSender()
    return al.Alerts(BOTH, sender, clock=clock, home=home, **kw), clock, sender


def test_v5_3_lumi_354_a_log_rule_fires_once_after_n_lines_and_recovers_when_its_window_empties(tmp_path):
    dev = _inst(tmp_path, "dev")
    lumi, tg_in = dev.data / "lumi.log", dev.data / "telegram-inbound.log"
    lumi.write_text(_line(T0 - timedelta(hours=1), "ERROR", "lumi.tools", "web timeout"), encoding="utf-8")
    alerts, clock, sender = _engine354(
        tmp_path, _rule(id="timeouts", kind="log", scope="[dev]", logger="lumi.tools", text="timeout", count=2,
                        window_min=5, severity="critical", rate_limit_min=0), instances=[dev],
        redact=lambda _name, text: text.replace("SECRET-XYZ", "•••"))
    alerts.observe({})  # the first read: the old line is outside the 5 minutes
    _add(lumi, _line(clock.now, "ERROR", "lumi.tools", "call timeout one")
         + _line(clock.now, "INFO", "lumi.tools", "a timeout below the level")
         + _line(clock.now, "ERROR", "lumi.brain", "a timeout of another logger"))
    clock.tick(1)
    alerts.observe({})
    _add(tg_in, _line(clock.now, "ERROR", "lumi.tools.tg", "send failed"))  # the daemons' logs are read too
    clock.tick(1)
    alerts.observe({})
    assert sender.sent == []  # one matching line so far: "send failed" doesn't say timeout (yet)
    _add(tg_in, "Traceback (most recent call last):\n    TimeoutError: read timeout\n")  # its traceback, a run later
    clock.tick(1)
    alerts.observe({})
    assert sender.sent == ["⚠ Lumi dev failing: 2 matching lines in 5 min — the last: lumi.tools.tg: send failed — "
                           "«ERROR from lumi.tools containing «timeout», 2 times in 5 minutes»"]
    clock.tick(1)
    alerts.observe({})  # still two in the window: no second message
    clock.tick(2)
    alerts.observe({})  # 18:06: the 18:00 line left the window
    assert sender.sent[1] == ("✓ Lumi dev recovered after 3 min — «ERROR from lumi.tools containing «timeout», "
                              "2 times in 5 minutes»")
    lumi.write_text("", encoding="utf-8")  # trimmed: read again from its start
    clock.tick(4)
    _add(lumi, _line(clock.now, "ERROR", "lumi.tools", "timeout SECRET-XYZ") * 2)
    alerts.observe({})
    assert len(sender.sent) == 3 and "timeout •••" in sender.sent[2] and "SECRET-XYZ" not in sender.sent[2]


def test_v5_9_2_a_cut_log_or_ledger_is_never_counted_twice(tmp_path):
    """The instance trims its files while the engine follows them: the lines of the window stay counted once."""
    from core.logtrim import trim_log_days

    dev = _inst(tmp_path, "dev")
    lumi, ledger = dev.data / "lumi.log", dev.data / "cache-log.jsonl"
    old = T0 - timedelta(days=30)
    lumi.write_text(_line(old, "INFO", "lumi.x", "a month ago") * 40, encoding="utf-8")
    alerts, clock, sender = _engine354(
        tmp_path, _rule(id="errors", kind="log", scope="[dev]", level="ERROR", count=3, window_min=10,
                        rate_limit_min=0, severity="critical"), instances=[dev])
    alerts.observe({})
    _add(lumi, _line(clock.now, "ERROR", "lumi.brain", "one") + _line(clock.now, "ERROR", "lumi.brain", "two"))
    clock.tick(1)
    alerts.observe({})
    assert trim_log_days(lumi, today=clock.now.date())
    clock.tick(1)
    alerts.observe({})
    assert sender.sent == []  # two errors, not four
    _add(lumi, _line(clock.now, "ERROR", "lumi.brain", "three"))
    clock.tick(1)
    alerts.observe({})
    assert [m[:38] for m in sender.sent] == ["⚠ Lumi dev failing: 3 matching lines in"[:38]]

    def call(when: datetime) -> str:
        return json.dumps({"ts": when.isoformat(), "origin": "schedule:think"}) + "\n"

    ledger.write_text(call(old) * 40, encoding="utf-8")
    tail = ev.OriginTail(ledger, T0.tzinfo)
    tail.poll(T0)
    _add(ledger, call(T0))
    assert [r["ts"] for r in tail.poll(T0)][-1:] == [T0.isoformat()]
    assert trim_log_days(ledger, today=T0.date())
    _add(ledger, call(T0 + timedelta(minutes=1)))
    assert [r["ts"] for r in tail.poll(T0 + timedelta(minutes=1))][-2:] == [
        T0.isoformat(), (T0 + timedelta(minutes=1)).isoformat()]
    assert sum(r["ts"] == T0.isoformat() for r in tail.found) == 1


def test_v5_3_review_6_a_log_storm_is_counted_on_its_newest_lines_and_never_recovers_on_a_backlog(tmp_path):
    dev = _inst(tmp_path, "dev")
    lumi = dev.data / "lumi.log"
    lumi.write_text("", encoding="utf-8")
    alerts, clock, sender = _engine354(
        tmp_path, _rule(id="errors", kind="log", scope="[dev]", level="ERROR", count=3, window_min=10,
                        rate_limit_min=0, severity="critical"), instances=[dev])
    alerts.observe({})  # the first read: an empty file
    old = _line(clock.now - timedelta(minutes=30), "INFO", "lumi.chatter", "x" * 200)
    _add(lumi, old * (2_500_000 // len(old)))  # 2.5 MB of half-hour-old chatter not yet read …
    _add(lumi, _line(clock.now, "ERROR", "lumi.brain", "boom") * 5)  # … and the errors of the last minute after it
    clock.tick(1)
    alerts.observe({})
    assert [m[:40] for m in sender.sent] == ["⚠ Lumi dev failing: 5 matching lines in "]
    for _ in range(3):  # the storm goes on, more than one read a minute: the firing holds, no recovery
        _add(lumi, old * (1_500_000 // len(old)) + _line(clock.now + timedelta(minutes=1), "ERROR", "lumi.brain",
                                                         "boom") * 3)
        clock.tick(1)
        alerts.observe({})
    assert len(sender.sent) == 1


def _usage_home(tmp_path, home) -> None:
    """The month's earlier days in the panel's rollups: $1 a day on dev, closed through 2026-11-10."""
    (home / us.USAGE_DIR).mkdir(parents=True, exist_ok=True)
    rows = [{"day": f"2026-11-{d:02d}", "row": "group", "provider": "anthropic", "service": "model", "model": "x",
             "kind": "reply", "origin": "turn", "channel": "", "calls": 1, "cost": 1.0} for d in range(1, 11)]
    (home / us.USAGE_DIR / "dev.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (home / us.USAGE_DIR / us.STATE_FILE).write_text(json.dumps({"dev": "2026-11-10", "prod": "2026-11-10"}),
                                                     encoding="utf-8")


def test_v5_3_lumi_354_usage_rules_fire_and_recover_today_s_cost_the_forecast_turns_summed_a_provider(tmp_path):
    prod, dev = _inst(tmp_path, "prod"), _inst(tmp_path, "dev")
    alerts, clock, sender = _engine354(
        tmp_path, _rule(id="cost", kind="usage", scope="[lili, dev]", measure="cost_today", over=1.5,
                        severity="critical"),
        _rule(id="busy", kind="usage", scope="[lili]", measure="turns_hour", over=2, severity="critical"),
        _rule(id="google", kind="usage", scope="[lili]", measure="provider_cost_today", provider="google",
              over=0.1, severity="critical"),
        _rule(id="forecast", kind="usage", scope="[lili, dev]", measure="forecast_month", over=31,
              severity="critical"), instances=[prod, dev])
    _usage_home(tmp_path, alerts.home)
    alerts.rollups = us.Rollups(alerts.home, [prod, dev], clock=clock)
    (dev.data / "cache-log.jsonl").write_text(_call(T0 - timedelta(minutes=10)), encoding="utf-8")
    (prod.data / "cache-log.jsonl").write_text(_call(T0 - timedelta(minutes=5)), encoding="utf-8")
    alerts.observe({})  # dev $1 today, two turns in the hour (prod + dev), the forecast (10 + 1) × 30 / 11 = $30
    assert sender.sent == []
    clock.tick(1)
    _add(dev.data / "cache-log.jsonl", _call(clock.now))
    alerts.observe({})
    assert sender.sent == [
        "⚠ Lumi dev failing: today’s cost $2.00 — «today’s cost over $1.50»; the month’s forecast $32.73 — "
        "«the month’s forecast over $31.00»",
        "⚠ Lumi lili failing: 3 turns in the last hour — «turns in an hour over 2»"]  # prod's and dev's summed
    clock.tick(51)  # 18:52: the 17:50 turn left the hour
    alerts.observe({})
    assert sender.sent[2] == "✓ Lumi lili recovered after 51 min — «turns in an hour over 2»"
    clock.now = datetime(2026, 11, 12, 0, 1, tzinfo=TZ)  # a new day: today's cost starts again; the forecast
    alerts.observe({})                                   # (10 + 2 + 0) × 30 / 12 = $30
    assert sender.sent[3:] == ["✓ Lumi dev recovered after 6 h 0 min — «today’s cost over $1.50»",
                               "✓ Lumi dev recovered after 6 h 0 min — «the month’s forecast over $31.00»"]
    assert not any("google" in m for m in sender.sent)  # all of it was Anthropic's


def test_v5_3_lumi_354_schedule_rules_fire_on_a_stale_row_inside_their_window_and_recover_on_a_firing(tmp_path):
    prod, dev = _inst(tmp_path, "prod", scheduler=False), _inst(tmp_path, "dev")
    state = {"%brief#at 08:00##": (T0 - timedelta(hours=13)).isoformat()}
    (dev.data / "schedule.state").write_text(json.dumps(state), encoding="utf-8")
    (prod.data / "schedule.state").write_text(json.dumps(state), encoding="utf-8")  # its scheduler is off: no data
    ledger = dev.data / "cache-log.jsonl"
    ledger.write_text(_call(T0 - timedelta(hours=30), kind="think", origin="schedule:morning-walk"), encoding="utf-8")
    alerts, clock, sender = _engine354(
        tmp_path, _rule(id="brief", kind="schedule", scope="[lili]", row="'%brief'", hours=12,
                        between="'08:00-23:00'", severity="critical"),
        _rule(id="walk", kind="schedule", scope="[lili, dev]", row="morning-walk", hours=26, severity="critical"),
        _rule(id="night", kind="schedule", scope="[lili, dev]", hours=1, between="'02:00-03:00'",
              severity="critical"), instances=[prod, dev])
    alerts.observe({})
    assert sender.sent == ["⚠ Lumi dev failing: %brief last fired 05:00 (13 h ago) — «no firing of %brief in 12 h "
                           "between 08:00 and 23:00»; morning-walk last fired 11-10 12:00 (30 h ago) — «no firing of "
                           "morning-walk in 26 h»"]  # prod's scheduler is off; night is outside its window
    clock.tick(5)
    (dev.data / "schedule.state").write_text(json.dumps({"%brief#at 08:00##": clock.now.isoformat()}),
                                             encoding="utf-8")
    _add(ledger, _call(clock.now, kind="think", origin="schedule:morning-walk"))
    alerts.observe({})
    assert sender.sent[1:] == ["✓ Lumi dev recovered after 5 min — «no firing of %brief in 12 h between 08:00 and "
                               "23:00»", "✓ Lumi dev recovered after 5 min — «no firing of morning-walk in 26 h»"]


def test_v5_3_review_9_a_schedule_firing_clears_when_the_scheduler_is_off_and_reminds_only_inside_its_window(
        tmp_path):
    dev = _inst(tmp_path, "dev")
    (dev.data / "schedule.state").write_text(json.dumps({"%brief#at 08:00##": (T0 - timedelta(hours=13)).isoformat()}),
                                             encoding="utf-8")
    alerts, clock, sender = _engine354(
        tmp_path, _rule(id="brief", kind="schedule", scope="[lili, dev]", row="'%brief'", hours=12,
                        between="'08:00-23:00'", severity="critical", repeat_min=30, rate_limit_min=0),
        instances=[dev])
    alerts.observe({})  # 18:00: fails
    assert len(sender.sent) == 1
    clock.now = datetime(2026, 11, 11, 22, 59, tzinfo=TZ)
    alerts.observe({})
    reminders = len(sender.sent) - 1
    assert reminders >= 1  # inside the window: reminders every 30 minutes
    for _ in range(4):  # 23:00 on: outside the window, no data, the firing stays — and no reminder
        clock.tick(30)
        alerts.observe({})
    assert len(sender.sent) == 1 + reminders and alerts.view()["firing"]
    (dev.root / "settings.yaml").write_text("instance:\n  env: dev\nscheduler:\n  enabled: false\n", encoding="utf-8")
    clock.now = datetime(2026, 11, 12, 9, 0, tzinfo=TZ)
    alerts.observe({})  # the scheduler switched off: the firing clears, no recovery, nothing more
    assert alerts.view()["firing"] == [] and len(sender.sent) == 1 + reminders
    clock.tick(60)
    alerts.observe({})
    assert len(sender.sent) == 1 + reminders


def test_v5_3_lumi_354_a_box_check_reads_the_box_disk_from_the_newest_host_sample(tmp_path):
    samples = FakeSamples()
    alerts, clock, sender = _engine(tmp_path, _rule(id="box-disk", kind="check", scope="[box]", check="disk",
                                                    severity="critical"), samples=samples)

    def host(free: int) -> None:
        samples.minutes.append({"ts": clock.now.isoformat(), "group": "host", "disk_free": free, "disk_total": 100})

    alerts.observe({})  # no host sample yet: nothing
    host(30)
    alerts.observe({})
    clock.tick(1)
    host(3)
    alerts.observe({})
    assert sender.sent == ["⚠ Lumi box failing: disk (3 % free) — «disk red»"]
    clock.tick(5)
    alerts.observe({})  # no fresh sample says nothing about now: the firing stays
    assert len(sender.sent) == 1 and [f["scope"] for f in alerts.view()["firing"]] == ["box"]
    host(40)
    alerts.observe({})
    assert sender.sent[1] == "✓ Lumi box recovered after 5 min — «disk red»"


# --- the back-test equals the live firings, per kind ---------------------------------------------------------------


def _live(alerts, clock, minutes: int, *, latest=lambda t: {}, before=lambda t: None) -> set[tuple[str, str]]:
    """The engine once a minute for ``minutes`` runs (the clock ends on the last): every firing it opened."""
    opened: set[tuple[str, str]] = set()
    for i in range(minutes):
        if i:
            clock.tick(1)
        before(clock.now)
        alerts.observe(latest(clock.now))
        opened |= {(f.scope, f.since) for f in alerts.firings.values()}
    return opened


def _fingerprint(root) -> dict:
    return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(root.rglob("*")) if p.is_file()}


def _backtest(tmp_path, alerts, sender, **kw) -> tuple[set[tuple[str, str]], dict]:
    before, sent = _fingerprint(tmp_path), list(sender.sent)
    out = alerts.backtest(alerts.rules[0], **kw)
    assert _fingerprint(tmp_path) == before and sender.sent == sent  # nothing written, nothing sent
    return {(f["scope"], f["since"]) for f in out["firings"] if not f["approximate"]}, out


def _at(minute: int) -> datetime:
    return T0 + timedelta(minutes=minute)


def test_v5_3_lumi_354_the_backtest_of_a_check_rule_equals_the_live_firings(tmp_path):
    alerts, clock, sender = _engine(tmp_path, _rule(id="server", kind="check", scope="[dev]", check="server",
                                                    for_min=2, severity="critical"), cfg=BOTH)
    store = hs.HealthStore(tmp_path / "health" / "health.jsonl", clock=clock)
    red = {*range(10, 15), 40, 41, *range(70, 91)}

    def statuses(t: datetime) -> dict[str, str]:
        minute = int((t - T0).total_seconds() // 60)
        return {"server": RED if minute in red else AMBER if 50 <= minute < 55 else GREEN, "state": GREEN}

    live = _live(alerts, clock, 120, latest=lambda t: {"dev": [CheckResult(n, s, "x") for n, s in statuses(t).items()]},
                 before=lambda t: store.add({"ts": t.isoformat(), "instance": "dev", "checks": statuses(t)}))
    store.hours.append({"hour": (T0 - timedelta(days=3)).isoformat(), "instance": "dev", "minutes": 60, "red": 5,
                        "checks": {"server": {"red": 5, "green": 55}}})  # beyond the minute rows: the hourly rollup
    replayed, out = _backtest(tmp_path, alerts, sender, health=store)
    assert replayed == live == {("dev", _at(10).isoformat()), ("dev", _at(70).isoformat())}
    assert out["fired"] == 3 and out["approximate"] == 1
    assert {c["part"].split(" (")[0] for c in out["covered"]} == {"the health runs", "the hourly health rollup"}


@pytest.mark.parametrize("rule, since", [
    (_rule(id="flaky", kind="container", scope="[dev]", event="restarts", count=2, window_min=5, severity="critical"),
     (12, 61)),
    (_rule(id="mem", kind="container", scope="[dev]", event="memory", percent=80, for_min=3, severity="critical"),
     (20,)),  # 18:50–18:51 is two minutes: under for_min
], ids=["restarts", "memory"])
def test_v5_3_lumi_354_the_backtest_of_a_container_rule_equals_the_live_firings(tmp_path, rule, since):
    samples = FakeSamples()
    for m in (10, 12, 30, 60, 61, 62):
        samples.event(_at(m), "restart", count=m)
    for m in range(0, 100):
        mem = 900 if 20 <= m < 30 or 50 <= m < 52 else 100
        samples.minutes.append({"ts": _at(m).isoformat(), "group": "dev", "service": "server", "mem": mem,
                                "limit": 1000, "cpu": 1.0})
    alerts, clock, sender = _engine(tmp_path, rule, cfg=BOTH, samples=samples)
    live = _live(alerts, clock, 100)
    replayed, _ = _backtest(tmp_path, alerts, sender)
    assert replayed == live == {("dev", _at(m).isoformat()) for m in since}


def test_v5_3_lumi_354_the_backtest_of_a_log_rule_equals_the_live_firings(tmp_path):
    dev = _inst(tmp_path, "dev")
    (dev.data / "lumi.log").write_text("".join(
        _line(_at(m), "ERROR", "lumi.brain", f"boom {m}") for m in (5, 6, 30, 50, 51, 52)), encoding="utf-8")
    alerts, clock, sender = _engine354(tmp_path, _rule(id="boom", kind="log", scope="[dev]", text="boom", count=2,
                                                       window_min=3, severity="critical"), instances=[dev])
    live = _live(alerts, clock, 80)
    replayed, out = _backtest(tmp_path, alerts, sender)
    assert replayed == live == {("dev", _at(6).isoformat()), ("dev", _at(51).isoformat())}
    assert [c["part"] for c in out["covered"]] == ["lumi.log", "telegram-in", "telegram-out"]


def test_v5_3_lumi_354_the_backtest_of_a_usage_rule_equals_the_live_firings(tmp_path):
    prod, dev = _inst(tmp_path, "prod"), _inst(tmp_path, "dev")
    (dev.data / "cache-log.jsonl").write_text("".join(_call(_at(m)) for m in (0, 10, 20, 100)), encoding="utf-8")
    (prod.data / "cache-log.jsonl").write_text("".join(_call(_at(m)) for m in (15, 30)), encoding="utf-8")
    alerts, clock, sender = _engine354(tmp_path, _rule(id="busy", kind="usage", scope="[lili]", measure="turns_hour",
                                                       over=3, severity="critical"), instances=[prod, dev])
    live = _live(alerts, clock, 150)
    replayed, _ = _backtest(tmp_path, alerts, sender)
    assert replayed == live == {("lili", _at(20).isoformat())}  # four turns in an hour from 18:20


def test_v5_3_lumi_354_the_backtest_of_a_schedule_rule_equals_the_live_firings(tmp_path):
    dev = _inst(tmp_path, "dev")
    (dev.data / "cache-log.jsonl").write_text("".join(_call(_at(m), kind="think", origin="schedule:walk")
                                                      for m in (0, 100, 130)), encoding="utf-8")
    (dev.data / "schedule.state").write_text(json.dumps({"%other#every 10m##": _at(0).isoformat()}),
                                             encoding="utf-8")
    alerts, clock, sender = _engine354(tmp_path, _rule(id="walk", kind="schedule", scope="[lili, dev]", row="walk",
                                                       hours=0.5, severity="critical"), instances=[dev])
    live = _live(alerts, clock, 140)
    replayed, _ = _backtest(tmp_path, alerts, sender)
    assert replayed == live == {("dev", _at(31).isoformat())}  # stale after 30 minutes, until the 18:100 firing


# --- the editor -------------------------------------------------------------------------------------------------------


TOOLS = {"id": "tools", "kind": "log", "scope": ["prod"], "logger": "lumi.tools", "count": 3}


def test_v5_3_lumi_354_the_editor_previews_a_diff_and_applies_it_against_its_hash_the_first_write_keeps_the_default(
        tmp_path):
    alerts, clock, sender = _engine(tmp_path)  # no file: the default rule
    pv = alerts.preview({"rule": TOOLS})
    assert (pv["action"], pv["id"], pv["new"], pv["first_write"]) == ("save", "tools", True, True)
    assert pv["words"] == "ERROR from lumi.tools, 3 times in 10 minutes" and pv["rule"]["kind"] == "log"
    assert "+- id: any-check-red\n" in pv["diff"] and "+- id: tools\n" in pv["diff"]
    assert not (tmp_path / rl.FILE).exists()  # a preview writes nothing
    assert alerts.apply({"rule": TOOLS}, pv["hash"]) == {"action": "save", "id": "tools",
                                                          "words": "ERROR from lumi.tools, 3 times in 10 minutes"}
    assert [r.id for r in alerts.rules] == ["any-check-red", "tools"]  # the engine read the file again
    assert [r.id for r in rl.parse((tmp_path / rl.FILE).read_text(encoding="utf-8"))] == ["any-check-red", "tools"]

    changed = {"rule": TOOLS | {"count": 5}}
    pv = alerts.preview(changed)
    assert not pv["new"] and "-  count: 3\n" in pv["diff"] and "+  count: 5\n" in pv["diff"]
    alerts.switch("tools", False)  # the file changes after the preview
    before = (tmp_path / rl.FILE).read_text(encoding="utf-8")
    with pytest.raises(al.Stale, match="preview again"):
        alerts.apply(changed, pv["hash"])
    assert (tmp_path / rl.FILE).read_text(encoding="utf-8") == before and alerts.rule("tools").on is False

    with pytest.raises(rl.RuleError, match="count"):
        alerts.preview({"rule": TOOLS | {"count": 0}})
    with pytest.raises(rl.RuleError):
        alerts.preview({})
    pv = alerts.preview({"delete": "tools"})
    assert pv["action"] == "delete" and "-- id: tools\n" in pv["diff"] and pv["rule"] is None
    alerts.apply({"delete": "tools"}, pv["hash"])
    assert [r.id for r in alerts.rules] == ["any-check-red"]
    with pytest.raises(KeyError):
        alerts.preview({"delete": "tools"})


def test_v5_3_lumi_354_on_off_and_a_broken_file_refuses_the_editor(tmp_path):
    alerts, clock, sender = _engine(tmp_path)
    alerts.observe({"prod": _run(server=RED)})
    assert alerts.view()["firing"] and alerts.switch("any-check-red", False)["on"] is False
    clock.tick(1)
    alerts.observe({"prod": _run(server=RED)})  # off: not evaluated, its firing gone without a recovery
    assert alerts.view()["firing"] == [] and len(sender.sent) == 1
    assert alerts.switch("any-check-red", True)["on"] is True
    (tmp_path / rl.FILE).write_text("rules: [ {id: x, kind: loud} ]\n", encoding="utf-8")
    alerts.reload()
    for call in (lambda: alerts.preview({"rule": TOOLS}), lambda: alerts.switch("any-check-red", False)):
        with pytest.raises(al.Refused, match="fix the file"):
            call()
