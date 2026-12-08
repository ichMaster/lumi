"""v5.3 LUMI-353 — the alert rules (``admin/rules.py``): a rule of each kind validates and has its words, a refusal
names the field and the values it allows, ``alerts.yaml`` absent → the default rule (v2.11), broken → the defaults
plus the problem, the quiet hours across midnight, the file written and read back; LUMI-354: every kind evaluated, the
scopes a rule fires on."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from admin import rules as rl
from admin.registry import AlertsConfig

TZ = timezone(timedelta(hours=2))
KNOWN = rl.Known(("prod", "dev"), {"lili": ("prod", "dev")})

EACH_KIND = [
    ({"id": "model-red", "kind": "check", "scope": ["prod", "dev"], "check": "model", "failures": 3,
      "severity": "warning", "quiet": "01:00-08:00"}, "model red, or 3 failures in 1 hour"),
    ({"id": "server-red", "kind": "check", "scope": ["prod", "dev"], "check": "server", "for_min": 1,
      "severity": "critical"}, "server red for 1 minute"),
    ({"id": "tools-errors", "kind": "log", "scope": ["prod"], "logger": "lumi.tools", "level": "ERROR", "count": 3,
      "window_min": 10}, "ERROR from lumi.tools, 3 times in 10 minutes"),
    ({"id": "timeouts", "kind": "log", "scope": ["dev"], "text": r"time(d)? ?out", "regex": True},
     "ERROR from any logger matching /time(d)? ?out/, once in 10 minutes"),
    ({"id": "cost", "kind": "usage", "scope": ["lili"], "measure": "cost_today", "over": 5},
     "today’s cost over $5.00"),
    ({"id": "forecast", "kind": "usage", "scope": ["lili", "prod"], "measure": "forecast_month", "over": 80,
      "severity": "info"}, "the month’s forecast over $80.00"),
    ({"id": "anthropic", "kind": "usage", "scope": ["lili"], "measure": "provider_cost_today",
      "provider": "anthropic", "over": 2.5}, "anthropic’s cost today over $2.50"),
    ({"id": "busy", "kind": "usage", "scope": ["lili"], "measure": "turns_hour", "over": 30},
     "turns in an hour over 30"),
    ({"id": "restart", "kind": "container", "scope": ["prod", "dev"], "event": "restart_or_oom"},
     "a restart or an OOM kill"),
    ({"id": "restarts", "kind": "container", "scope": ["dev"], "event": "restarts", "count": 3, "window_min": 10,
      "services": ["server"]}, "3 restarts in 10 minutes — server"),
    ({"id": "memory", "kind": "container", "scope": ["prod"], "event": "memory", "percent": 85, "for_min": 5},
     "memory over 85 % of the limit for 5 minutes"),
    ({"id": "cpu", "kind": "container", "scope": ["box"], "event": "cpu", "percent": 150, "services": ["admin"]},
     "CPU over 150 % — admin"),
    ({"id": "brief", "kind": "schedule", "scope": ["lili", "prod"], "hours": 12, "between": "08:00–23:30"},
     "no firing in 12 h between 08:00 and 23:30"),
    ({"id": "brief-row", "kind": "schedule", "scope": ["lili"], "row": "morning-brief", "hours": 26},
     "no firing of morning-brief in 26 h"),
    ({"id": "disk", "kind": "check", "scope": ["box"], "check": "disk", "turns": "amber or red", "for_min": 5},
     "disk amber or red for 5 minutes"),
]


@pytest.mark.parametrize("raw, words", EACH_KIND, ids=[r["id"] for r, _ in EACH_KIND])
def test_a_rule_of_each_kind_validates_and_has_its_words(raw, words):
    rule = rl.validate(raw, KNOWN)
    assert rule.words == words and rl.describe(rule) == words
    assert rule.kind == raw["kind"] and rule.scope == tuple(raw["scope"])
    assert rule.evaluated is True  # v5.3 LUMI-354: every kind is evaluated
    assert rl.validate(rule.to_dict(), KNOWN) == rule  # what the file keeps reads back the same


SCOPES = {"model-red": ("prod", "dev"), "cost": ("lili",), "forecast": ("prod",), "brief": ("prod",),
          "brief-row": ("prod", "dev"), "cpu": ("box",), "disk": ("box",), "timeouts": ("dev",)}


@pytest.mark.parametrize("rule_id, scopes", SCOPES.items())
def test_v5_3_lumi_354_the_scopes_a_rule_fires_on(rule_id, scopes):
    """A usage rule fires once — on its agent (summed) or the instance it names; a schedule rule on each of its agent's
    instances (a scheduler is an instance's), or the one it names; the others on their scope as listed."""
    raw = next(r for r, _ in EACH_KIND if r["id"] == rule_id)
    assert rl.scopes(rl.validate(raw, KNOWN), KNOWN) == scopes


@pytest.mark.parametrize("change, field, allowed", [
    ({"id": "Bad Id"}, "id", "lowercase letters"),
    ({"kind": "weather"}, "kind", "check / log / usage / container / schedule"),
    ({"severity": "urgent"}, "severity", "critical / warning / info"),
    ({"scope": ["staging"]}, "scope", "prod / dev / box"),
    ({"scope": []}, "scope", "a list of the instances"),
    ({"quiet": "25:00-08:00"}, "quiet", "HH:MM-HH:MM"),
    ({"quiet": "08:00-08:00"}, "quiet", "two different times"),
    ({"rate_limit_min": -1}, "rate_limit_min", "a whole number 0–1440"),
    ({"repeat_min": "often"}, "repeat_min", "a whole number 0–1440"),
    ({"on": "yes"}, "on", "true / false"),
    ({"check": "kettle"}, "check", "any / server / state"),
    ({"turns": "green"}, "turns", "red / amber or red"),
    ({"failures": 3}, "failures", "only with check: model"),
    ({"colour": "red"}, "colour", "allowed: id, kind, on, scope"),
    ({"scope": ["box"]}, "scope", "box only with check: disk"),
])
def test_a_refusal_names_the_field_and_the_values_it_allows(change, field, allowed):
    raw = {"id": "server-red", "kind": "check", "scope": ["prod"], "check": "server"} | change
    with pytest.raises(rl.RuleError) as err:
        rl.validate(raw, KNOWN)
    assert field in str(err.value) and allowed in str(err.value)


@pytest.mark.parametrize("raw, field, allowed", [
    ({"kind": "log", "scope": ["prod"], "level": "LOUD"}, "level", "DEBUG / INFO / WARNING / ERROR / CRITICAL"),
    ({"kind": "log", "scope": ["prod"], "text": "(a+)+", "regex": True}, "text", "repeated group"),
    ({"kind": "log", "scope": ["prod"], "text": ".*.*x", "regex": True}, "text", "open repeat"),
    ({"kind": "log", "scope": ["prod"], "text": r"(.|\s)*x", "regex": True}, "text", "alternation"),
    ({"kind": "log", "scope": ["prod"], "text": "x" * 201}, "text", "at most 200"),
    ({"kind": "log", "scope": ["box"]}, "scope", "prod / dev"),
    ({"kind": "usage", "scope": ["prod"], "over": 5}, "scope", "one agent"),
    ({"kind": "usage", "scope": ["lili", "staging"], "over": 5}, "scope", "one agent"),
    ({"kind": "usage", "scope": ["lili"], "over": 0}, "over", "a number over 0"),
    ({"kind": "usage", "scope": ["lili"], "measure": "provider_cost_today", "over": 1}, "provider",
     "the provider's name"),
    ({"kind": "usage", "scope": ["lili"], "measure": "joy", "over": 1}, "measure", "cost_today / forecast_month"),
    ({"kind": "container", "scope": ["prod"], "event": "sneeze"}, "event", "restart_or_oom / oom"),
    ({"kind": "container", "scope": ["prod"], "event": "memory"}, "percent", "a number over 0, at most 100"),
    ({"kind": "container", "scope": ["prod"], "services": ["kettle"]}, "services", "server / telegram-inbound"),
    ({"kind": "container", "scope": ["prod"], "event": "oom", "percent": 80}, "percent",
     "allowed: event, services, window_min"),
    ({"kind": "schedule", "scope": ["lili"]}, "hours", "a number over 0"),
    ({"kind": "schedule", "scope": ["lili"], "hours": 2, "between": "late"}, "between", "HH:MM-HH:MM"),
])
def test_each_kinds_fields_refuse_naming_the_field(raw, field, allowed):
    with pytest.raises(rl.RuleError) as err:
        rl.validate({"id": "r"} | raw, KNOWN)
    assert f"{field}" in str(err.value) and allowed in str(err.value), str(err.value)


def test_the_default_rule_is_v2_11():
    [rule] = rl.default_rules(AlertsConfig(chat_id=1, instances=("prod",), token="t"))
    assert rule.to_dict() == {"id": "any-check-red", "kind": "check", "on": True, "scope": ["prod"],
                              "severity": "critical", "quiet": None, "rate_limit_min": 10, "repeat_min": 0,
                              "muted": False, "check": "any", "turns": "red", "for_min": 0, "failures": None}
    assert rule.words == "any check red"
    [both] = rl.default_rules(AlertsConfig(chat_id=1, instances=("prod", "dev"), token="t"))
    assert both.scope == ("prod", "dev")  # admin.yaml alerts.instances


def test_no_file_means_the_defaults_and_nothing_written(tmp_path):
    rules, problem = rl.load(tmp_path, KNOWN, AlertsConfig())
    assert [r.id for r in rules] == ["any-check-red"] and problem is None
    assert not (tmp_path / rl.FILE).exists()


@pytest.mark.parametrize("text, says", [
    ("rules: [\n", "not valid YAML"),
    ("rules:\n  - {id: a, kind: check, scope: [prod], severity: loud}\n", "severity"),
    ("rules:\n  - {id: a, kind: check, scope: [prod]}\n  - {id: a, kind: check, scope: [dev]}\n", "used twice"),
    ("rules: {a: 1}\n", "rules must be a list"),
    ("alerts: []\n", "allowed: rules"),
    ("- 1\n", "must be a mapping"),
])
def test_a_broken_file_means_the_defaults_plus_its_problem(tmp_path, text, says):
    (tmp_path / rl.FILE).write_text(text, encoding="utf-8")
    rules, problem = rl.load(tmp_path, KNOWN, AlertsConfig())
    assert [r.id for r in rules] == ["any-check-red"]
    assert says in problem and "the default rule is in use" in problem and problem.startswith(rl.FILE)


def test_the_file_written_reads_back_and_keeps_its_rules(tmp_path):
    rules = [rl.validate(raw, KNOWN) for raw, _ in EACH_KIND]
    rl.save(tmp_path, rules)
    text = (tmp_path / rl.FILE).read_text(encoding="utf-8")
    assert text.startswith("# The admin panel's alert rules") and "today’s" not in text  # data, not words
    again, problem = rl.load(tmp_path, KNOWN, AlertsConfig())
    assert problem is None and again == rules
    assert rl.parse("", KNOWN) == [] and rl.parse("rules: []\n", KNOWN) == []  # no rules: nothing alerts


@pytest.mark.parametrize("on", ["on", "'on'", '"on"'])
def test_v5_3_review_4_a_hand_written_on_reads_as_the_field_quoted_or_not(on):
    text = f"rules:\n  - id: a\n    kind: check\n    scope: [prod]\n    {on}: false\n"
    [rule] = rl.parse(text, KNOWN)
    assert rule.on is False


def test_v5_3_review_4_on_written_twice_is_refused_naming_it():
    with pytest.raises(rl.RuleError, match="on is written twice"):
        rl.parse("rules:\n  - {id: a, kind: check, scope: [prod], on: false, 'on': true}\n", KNOWN)


@pytest.mark.parametrize("window, hhmm, inside", [
    ("01:00-08:00", "00:59", False), ("01:00-08:00", "01:00", True), ("01:00-08:00", "07:59", True),
    ("01:00-08:00", "08:00", False), ("22:00-07:00", "23:30", True), ("22:00-07:00", "03:00", True),
    ("22:00-07:00", "07:00", False), ("22:00-07:00", "12:00", False), (None, "03:00", False),
])
def test_quiet_hours_may_cross_midnight(window, hhmm, inside):
    h, m = (int(x) for x in hhmm.split(":"))
    assert rl.in_window(window, datetime(2026, 12, 8, h, m, tzinfo=TZ)) is inside


def test_the_known_names_come_from_the_registry(tmp_path):
    from admin.readers import Instance
    from admin.registry import AdminConfig, Agent

    cfg = AdminConfig(home=tmp_path, token="t" * 40, instances=(Instance("prod", tmp_path, "http://x:1", "p"),),
                      host="127.0.0.1", port=8767, agents=(Agent("ada", "Ada", ("prod",)),))
    known = rl.Known.of(cfg)
    assert known.instances == ("prod",) and known.agents == {"ada": ("prod",)}
    with pytest.raises(rl.RuleError, match="scope"):
        rl.validate({"id": "x", "kind": "check", "scope": ["dev"]}, known)
    assert rl.validate({"id": "x", "kind": "usage", "scope": ["ada"], "over": 1}, known).scope == ("ada",)
