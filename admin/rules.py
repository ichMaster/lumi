"""v5.3 (LUMI-353): the alert rules — the model, its validation, the condition in words, ``alerts.yaml``, the defaults.

A **rule** is ``{id, kind, on, scope, severity, quiet, rate_limit_min, repeat_min, muted, …the kind's fields}``:

- ``kind`` — ``check`` · ``log`` · ``usage`` · ``container`` · ``schedule`` · (v5.4) ``change``;
- ``scope`` — the instances (``prod``, ``dev``) and/or ``box`` for ``check`` (the box: its disk) / ``container``
  (the box: the panel's own container) (``log``: instances); for ``usage`` and ``schedule`` one agent (``lili``: its
  instances from the registry — a usage rule summing them, a schedule rule watching each), optionally narrowed to one
  of its instances (``[lili, prod]``); :func:`scopes` gives the firings' scopes;
- ``severity`` — ``critical`` (ignores quiet hours) · ``warning`` · ``info``;
- ``quiet`` — ``HH:MM-HH:MM`` (may cross midnight) or none; ``rate_limit_min`` — no two failing messages of one
  rule × scope closer than this (0 = none); ``repeat_min`` — a still-firing, unacknowledged alert is sent again every
  N minutes (0 = once); ``muted`` — evaluated and recorded, never sent;
- the kind's fields (:data:`FIELDS`, their defaults):

  - ``check``: ``check`` (one of the thirteen, or ``any``), ``turns`` (``red`` / ``amber or red``), ``for_min``, and
    for ``model`` ``failures`` ("or N failures in 1 hour");
  - ``log``: ``logger`` (a prefix), ``level`` (at least), ``text`` (``regex: true`` — a regex, bounded like the log
    explorer's), ``count`` times within ``window_min``;
  - ``usage``: ``measure`` (``cost_today`` · ``forecast_month`` · ``provider_cost_today`` with ``provider`` ·
    ``turns_hour``) ``over`` a number;
  - ``container``: ``event`` (``restart_or_oom`` · ``oom`` · ``exit_nonzero`` — each held ``window_min`` after the
    last one · ``restarts`` — ``count`` in ``window_min`` · ``memory`` — over ``percent`` % of the limit · ``cpu`` —
    over ``percent`` %, both for ``for_min``) of ``services`` (none listed: all);
  - ``schedule``: ``row`` (a row or ``any``), no firing in ``hours`` hours, ``between`` ``HH:MM-HH:MM``;
  - ``change`` (v5.4, LUMI-359): ``sources`` — any of ``panel`` · ``outside`` · ``agent`` · ``docker`` · ``window``
    (default the first four): the audit's entries that change an instance, one message per instance and run, never a
    firing that stays — so no ``repeat_min`` (refused) and no recovery; ``severity`` ``info`` by default.

:func:`validate` refuses naming the field and the values it allows; :func:`describe` gives the condition in words.

**The file** ``<admin home>/alerts.yaml`` (``rules: [ … ]``): absent → :func:`default_rules`, and nothing is written
until the first edit; broken or invalid → the defaults plus the problem (never a crash, never silence). The default
reproduces v2.11: one ``check`` rule, any check, turns red, at once, on ``admin.yaml`` ``alerts.instances``,
``critical``, no quiet hours, a 10-minute rate limit, no reminders.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from admin import containers as ct
from admin import health as hl
from admin import logs as lg
from admin.registry import DEFAULT_AGENT, INSTANCES, AdminConfig, AlertsConfig

FILE = "alerts.yaml"
KINDS = ("check", "log", "usage", "container", "schedule", "change")
EVALUATED = KINDS  # the kinds the engine evaluates (v5.3: all five since LUMI-354; v5.4: change, by the audit)
SEVERITIES = ("critical", "warning", "info")
BOX = "box"
ANY = "any"
TURNS = ("red", "amber or red")
CONTAINER_EVENTS = ("restart_or_oom", "oom", "exit_nonzero", "restarts", "memory", "cpu")
ONE_EVENT = ("restart_or_oom", "oom", "exit_nonzero")
USAGE_MEASURES = ("cost_today", "forecast_month", "provider_cost_today", "turns_hour")
SOURCES = ("panel", "outside", "agent", "docker", "window")  # v5.4: a change rule's audit sources (admin/audit.py)
DEFAULT_SOURCES = ("panel", "outside", "agent", "docker")
SOURCE_WORDS = {"panel": "settings", "outside": "settings", "agent": "deploys", "docker": "containers",
                "window": "the window's actions"}
DEFAULT_ID = "any-check-red"
DEFAULT_RATE_MIN = 10
MINUTES_MAX = 1440
COUNT_MAX = 10_000
OVER_MAX = 1_000_000
RULE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
NAME = re.compile(r"^[A-Za-z0-9_.%:-]{1,64}$")
_CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
COMMON = ("id", "kind", "on", "scope", "severity", "quiet", "rate_limit_min", "repeat_min", "muted")
FIELDS: dict[str, dict[str, Any]] = {
    "check": {"check": ANY, "turns": "red", "for_min": 0, "failures": None},
    "log": {"logger": "", "level": "ERROR", "text": "", "regex": False, "count": 1, "window_min": 10},
    "usage": {"measure": "cost_today", "over": None, "provider": None},
    "container": {"event": "restart_or_oom", "services": [], "count": 3, "window_min": 10, "percent": None,
                  "for_min": 0},
    "schedule": {"row": ANY, "hours": None, "between": None},
    "change": {"sources": list(DEFAULT_SOURCES)},
}
EVENT_FIELDS = {  # the container fields each event keeps (the others are refused)
    **{e: ("event", "services", "window_min") for e in ONE_EVENT},
    "restarts": ("event", "services", "count", "window_min"),
    "memory": ("event", "services", "percent", "for_min"),
    "cpu": ("event", "services", "percent", "for_min"),
}


class RuleError(ValueError):
    """A rule (or the file) the panel won't take; ``str(exc)`` names the field and the values it allows."""


@dataclass(frozen=True)
class Known:
    """What a rule may name: the registry's instances and each agent's instances."""

    instances: tuple[str, ...] = INSTANCES
    agents: dict[str, tuple[str, ...]] = field(default_factory=lambda: {DEFAULT_AGENT[0]: INSTANCES})

    @classmethod
    def of(cls, cfg: AdminConfig) -> Known:
        return cls(tuple(i.name for i in cfg.instances), {a.id: tuple(a.instances) for a in cfg.agent_list()})


@dataclass
class Rule:
    id: str
    kind: str
    on: bool = True
    scope: tuple[str, ...] = ()
    severity: str = "warning"
    quiet: str | None = None
    rate_limit_min: int = DEFAULT_RATE_MIN
    repeat_min: int = 0
    muted: bool = False
    fields: dict[str, Any] = field(default_factory=dict)

    @property
    def words(self) -> str:
        return describe(self)

    @property
    def evaluated(self) -> bool:
        return self.kind in EVALUATED

    def to_dict(self) -> dict[str, Any]:
        """The rule as ``alerts.yaml`` keeps it (common keys first, then the kind's)."""
        out: dict[str, Any] = {"id": self.id, "kind": self.kind, "on": self.on, "scope": list(self.scope),
                               "severity": self.severity, "quiet": self.quiet, "rate_limit_min": self.rate_limit_min,
                               "repeat_min": self.repeat_min, "muted": self.muted}
        for key, value in self.fields.items():
            out[key] = list(value) if isinstance(value, tuple | list) else value
        return out

    def view(self) -> dict[str, Any]:
        return self.to_dict() | {"words": self.words, "evaluated": self.evaluated}


def scopes(rule: Rule, known: Known) -> tuple[str, ...]:
    """The scopes a rule fires on, one firing each: its instances and/or ``box``; for ``usage`` its agent (its
    instances summed) or the one instance it names; for ``schedule`` each of its agent's instances (a scheduler is an
    instance's), or the one it names."""
    if rule.kind == "usage":
        return (rule.scope[-1],)
    if rule.kind == "schedule":
        return (rule.scope[1],) if len(rule.scope) > 1 else tuple(known.agents.get(rule.scope[0], ()))
    return rule.scope


def default_rules(alerts: AlertsConfig | None = None) -> list[Rule]:
    """The v2.11 behaviour as one rule: any check turns red, at once, on the alerting instances, critical, no quiet
    hours, a 10-minute rate limit, no reminders."""
    names = tuple((alerts or AlertsConfig()).instances)
    return [Rule(id=DEFAULT_ID, kind="check", on=True, scope=names, severity="critical", quiet=None,
                 rate_limit_min=DEFAULT_RATE_MIN, repeat_min=0, muted=False, fields=dict(FIELDS["check"]))]


# --- the condition in words ----------------------------------------------------------------------------------------


def _mins(n: int) -> str:
    return "1 minute" if n == 1 else f"{n} minutes"


def _money(x: float) -> str:
    return f"${x:,.2f}"


def clock_range(text: str | None) -> str:
    return (text or "").replace("-", "–")


def describe(rule: Rule) -> str:
    """The rule's condition in words — the rules table's column, the messages' «…»."""
    f = rule.fields
    if rule.kind == "check":
        text = f"{'any check' if f['check'] == ANY else f['check']} {f['turns']}"
        if f.get("for_min"):
            text += f" for {_mins(f['for_min'])}"
        if f.get("failures"):
            text += f", or {f['failures']} failures in 1 hour"
        return text
    if rule.kind == "log":
        text = f"{f['level']} from {f['logger'] or 'any logger'}"
        if f.get("text"):
            text += f" matching /{f['text']}/" if f.get("regex") else f" containing «{f['text']}»"
        times = "once" if f["count"] == 1 else f"{f['count']} times"
        return f"{text}, {times} in {_mins(f['window_min'])}"
    if rule.kind == "usage":
        over, measure = f["over"], f["measure"]
        if measure == "turns_hour":
            return f"turns in an hour over {over:g}"
        what = {"cost_today": "today’s cost", "forecast_month": "the month’s forecast",
                "provider_cost_today": f"{f.get('provider')}’s cost today"}[measure]
        return f"{what} over {_money(over)}"
    if rule.kind == "container":
        event = f["event"]
        text = {"restart_or_oom": "a restart or an OOM kill", "oom": "an OOM kill",
                "exit_nonzero": "an exit with an error code"}.get(event, "")
        if event == "restarts":
            text = f"{f['count']} restarts in {_mins(f['window_min'])}"
        elif event in ("memory", "cpu"):
            text = (f"memory over {f['percent']:g} % of the limit" if event == "memory"
                    else f"CPU over {f['percent']:g} %")
            if f.get("for_min"):
                text += f" for {_mins(f['for_min'])}"
        if f.get("services"):
            text += f" — {', '.join(f['services'])}"
        return text
    if rule.kind == "change":
        words = list(dict.fromkeys(SOURCE_WORDS[s] for s in f["sources"]))
        return "change — " + " or ".join(words)
    text = "no firing" + (f" of {f['row']}" if f["row"] != ANY else "") + f" in {f['hours']:g} h"
    if f.get("between"):
        a, b = f["between"].split("-")
        text += f" between {a} and {b}"
    return text


# --- quiet hours ---------------------------------------------------------------------------------------------------


def _minute_of(text: str) -> int:
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def in_window(window: str | None, when: datetime) -> bool:
    """``when``'s local time inside ``HH:MM-HH:MM`` (the start included, the end not; it may cross midnight)."""
    if not window:
        return False
    start, end = (_minute_of(p) for p in window.split("-"))
    now = when.hour * 60 + when.minute
    return start <= now < end if start < end else now >= start or now < end


# --- validation ------------------------------------------------------------------------------------------------------


def _bad(where: str, key: str, value: Any, allowed: str) -> RuleError:
    return RuleError(f"{where}: {key} = {value!r} is not valid — allowed: {allowed}")


def _bool(raw: dict, key: str, default: bool, where: str) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise _bad(where, key, value, "true / false")
    return value


def _int(raw: dict, key: str, default: int | None, lo: int, hi: int, where: str) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise _bad(where, key, value, f"a whole number {lo}–{hi}")
    return value


def _number(raw: dict, key: str, where: str, hi: float = OVER_MAX) -> float:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value <= hi:
        raise _bad(where, key, value, f"a number over 0, at most {hi:g}")
    return float(value)


def _choice(raw: dict, key: str, default: Any, allowed: tuple[str, ...], where: str) -> str:
    value = raw.get(key, default)
    if value not in allowed:
        raise _bad(where, key, value, " / ".join(allowed))
    return value


def _window(raw: dict, key: str, where: str) -> str | None:
    value = raw.get(key)
    if value is None or value == "":
        return None
    parts = str(value).replace("–", "-").split("-") if isinstance(value, str) else []
    if len(parts) != 2 or not all(_CLOCK.match(p.strip()) for p in parts) or parts[0].strip() == parts[1].strip():
        raise _bad(where, key, value, "HH:MM-HH:MM (two different times; it may cross midnight) or none")
    return "-".join(p.strip() for p in parts)


def _scope(raw: dict, kind: str, known: Known, where: str) -> tuple[str, ...]:
    value = raw.get("scope")
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value or not all(isinstance(s, str) for s in value) \
            or len(set(value)) != len(value):
        raise _bad(where, "scope", value, "a list of the instances it watches, without repeats")
    if kind in ("usage", "schedule"):
        agent, rest = value[0], value[1:]
        if agent not in known.agents or len(rest) > 1 or (rest and rest[0] not in known.agents[agent]):
            agents = " / ".join(f"[{a}] or [{a}, one of {', '.join(i)}]" for a, i in known.agents.items())
            raise _bad(where, "scope", value, f"one agent, optionally one of its instances: {agents}")
        return tuple(value)
    allowed = (*known.instances, *((BOX,) if kind in ("check", "container") else ()))
    bad = [s for s in value if s not in allowed]
    if bad:
        raise _bad(where, "scope", value, " / ".join(allowed))
    return tuple(value)


def _kind_fields(raw: dict, kind: str, scope: tuple[str, ...], where: str) -> dict[str, Any]:
    if kind == "check":
        check = _choice(raw, "check", ANY, (ANY, *hl.CHECKS), where)
        out = {"check": check, "turns": _choice(raw, "turns", "red", TURNS, where),
               "for_min": _int(raw, "for_min", 0, 0, MINUTES_MAX, where), "failures": None}
        if raw.get("failures") is not None:
            if check != "model":
                raise _bad(where, "failures", raw["failures"], "only with check: model (N failures in 1 hour)")
            out["failures"] = _int(raw, "failures", None, 1, COUNT_MAX, where)
        if BOX in scope and check != "disk":
            raise _bad(where, "scope", list(scope), "box only with check: disk (the box's disk free)")
        return out
    if kind == "log":
        logger = raw.get("logger", "")
        if not isinstance(logger, str) or len(logger) > 100 or any(c.isspace() for c in logger):
            raise _bad(where, "logger", logger, "a logger name prefix (e.g. lumi.tools), no spaces, or empty for any")
        text, regex = raw.get("text", ""), _bool(raw, "regex", False, where)
        if not isinstance(text, str) or len(text) > lg.PATTERN_MAX:
            raise _bad(where, "text", text, f"text of at most {lg.PATTERN_MAX} characters")
        if regex:
            if not text.strip():
                raise _bad(where, "text", text, "a regex (regex: true needs one)")
            try:
                lg.check_regex(text)
            except lg.Refused as exc:
                raise RuleError(f"{where}: text — {exc}") from None
        return {"logger": logger, "level": _choice(raw, "level", "ERROR", lg.LEVELS, where), "text": text,
                "regex": regex, "count": _int(raw, "count", 1, 1, COUNT_MAX, where),
                "window_min": _int(raw, "window_min", 10, 1, MINUTES_MAX, where)}
    if kind == "usage":
        measure = _choice(raw, "measure", "cost_today", USAGE_MEASURES, where)
        provider = raw.get("provider")
        if measure == "provider_cost_today":
            if not isinstance(provider, str) or not NAME.match(provider):
                raise _bad(where, "provider", provider, "the provider's name (e.g. anthropic)")
        elif provider is not None:
            raise _bad(where, "provider", provider, "only with measure: provider_cost_today")
        return {"measure": measure, "over": _number(raw, "over", where), "provider": provider}
    if kind == "container":
        event = _choice(raw, "event", "restart_or_oom", CONTAINER_EVENTS, where)
        keep = EVENT_FIELDS[event]
        extra = [k for k in FIELDS["container"] if k in raw and k not in keep]
        if extra:
            raise RuleError(f"{where}: {extra[0]} is not a field of a container rule on {event} — allowed: "
                            + ", ".join(keep))
        names = (*ct.SERVICES, *((ct.PANEL_SERVICE,) if BOX in scope else ()))
        services = raw.get("services") or []
        if not isinstance(services, list) or not all(s in names for s in services) \
                or len(set(services)) != len(services):
            raise _bad(where, "services", services, "a list of " + " / ".join(names) + ", or none for all")
        out: dict[str, Any] = {"event": event, "services": list(services)}
        if event in ("restarts", *ONE_EVENT):
            out["window_min"] = _int(raw, "window_min", 10, 1, MINUTES_MAX, where)
        if event == "restarts":
            out["count"] = _int(raw, "count", 3, 1, COUNT_MAX, where)
        if event in ("memory", "cpu"):
            out["percent"] = _number(raw, "percent", where, hi=100 if event == "memory" else 10_000)
            out["for_min"] = _int(raw, "for_min", 0, 0, MINUTES_MAX, where)
        return {k: out[k] for k in keep}
    if kind == "change":
        sources = raw.get("sources", list(DEFAULT_SOURCES))
        if not isinstance(sources, list) or not sources or not all(isinstance(x, str) for x in sources) \
                or len(set(sources)) != len(sources):
            raise _bad(where, "sources", sources, "a list of " + " / ".join(SOURCES) + ", at least one, no repeats")
        wrong = [x for x in sources if x not in SOURCES]
        if wrong:
            raise _bad(where, "sources", wrong[0], " / ".join(SOURCES))
        return {"sources": [x for x in SOURCES if x in sources]}
    row = raw.get("row", ANY)
    if not isinstance(row, str) or not NAME.match(row):
        raise _bad(where, "row", row, "a schedule row's name, or any")
    return {"row": row, "hours": _number(raw, "hours", where, hi=24 * 31), "between": _window(raw, "between", where)}


def validate(raw: Any, known: Known | None = None, where: str = "rule") -> Rule:
    """One rule from its mapping, or :class:`RuleError` naming the field and the values it allows."""
    known = known or Known()
    if not isinstance(raw, dict):
        raise RuleError(f"{where} must be a mapping of id, kind, scope, … and the kind's fields")
    rule_id = raw.get("id")
    if not isinstance(rule_id, str) or not RULE_ID.match(rule_id):
        raise _bad(where, "id", rule_id, "lowercase letters, digits and - (e.g. server-red), 1–48 characters")
    where = f"{where} ({rule_id})"
    kind = _choice(raw, "kind", None, KINDS, where)
    unknown = [k for k in raw if k not in COMMON and k not in FIELDS[kind]]
    if unknown:
        raise RuleError(f"{where}: {unknown[0]} is not a field of a {kind} rule — allowed: "
                        + ", ".join((*COMMON, *FIELDS[kind])))
    scope = _scope(raw, kind, known, where)
    if kind == "change" and raw.get("repeat_min") not in (None, 0):
        raise RuleError(f"{where}: repeat_min is not a field of a change rule — a change has no reminder (0 or none)")
    severity = _choice(raw, "severity", "info" if kind == "change" else "warning", SEVERITIES, where)
    return Rule(id=rule_id, kind=kind, on=_bool(raw, "on", True, where), scope=scope,
                severity=severity, quiet=_window(raw, "quiet", where),
                rate_limit_min=_int(raw, "rate_limit_min", DEFAULT_RATE_MIN, 0, MINUTES_MAX, where),
                repeat_min=_int(raw, "repeat_min", 0, 0, MINUTES_MAX, where),
                muted=_bool(raw, "muted", False, where), fields=_kind_fields(raw, kind, scope, where))


# --- the file ----------------------------------------------------------------------------------------------------------


def parse(text: str, known: Known | None = None) -> list[Rule]:
    """``alerts.yaml``'s text → its rules, or :class:`RuleError` (a YAML error names its line, never the line)."""
    from core.settings import SettingsError, parse_yaml

    try:
        data = parse_yaml(text, FILE)
    except SettingsError as exc:
        raise RuleError(str(exc).removeprefix("Lumi settings — ")) from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise RuleError("the file must be a mapping: rules: [ … ]")
    extra = [k for k in data if k != "rules"]
    if extra:
        raise RuleError(f"{extra[0]} is not a key of {FILE} — allowed: rules")
    raw = data.get("rules") or []
    if not isinstance(raw, list):
        raise RuleError("rules must be a list of rules")
    out: list[Rule] = []
    for i, item in enumerate(raw):
        if isinstance(item, dict) and True in item:  # YAML 1.1 reads an unquoted on: as the key True (review #4)
            if "on" in item:
                raise RuleError(f"rules[{i}]: on is written twice (on: and 'on':) — keep one")
            item = {("on" if k is True else k): v for k, v in item.items()}
        rule = validate(item, known, where=f"rules[{i}]")
        if any(r.id == rule.id for r in out):
            raise RuleError(f"rules[{i}]: id = {rule.id!r} is used twice — an id names one rule")
        out.append(rule)
    return out


def load(home: Path | None, known: Known | None = None, alerts: AlertsConfig | None = None
         ) -> tuple[list[Rule], str | None]:
    """The rules and the file's problem: absent → the defaults and none; broken → the defaults and the problem."""
    if home is None:
        return default_rules(alerts), None
    try:
        text = (Path(home) / FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return default_rules(alerts), None
    except (OSError, UnicodeDecodeError) as exc:
        return default_rules(alerts), f"{FILE} can't be read ({type(exc).__name__}) — the default rule is in use"
    try:
        return parse(text, known), None
    except RuleError as exc:
        return default_rules(alerts), f"{FILE}: {exc} — the default rule is in use"


HEADER = ("# The admin panel's alert rules (v5.3) — written by the panel's Alerts view; docs/LINUX_DEPLOY.md §Alerts.\n"
          "# Absent, the panel uses one rule: any check turns red on alerts.instances, critical, 10-minute limit.\n")


def dump(rules: list[Rule]) -> str:
    import yaml

    return HEADER + yaml.safe_dump({"rules": [r.to_dict() for r in rules]}, sort_keys=False, allow_unicode=True,
                                   default_flow_style=False)


def save(home: Path, rules: list[Rule]) -> None:
    """Write ``alerts.yaml`` atomically (the panel's own file)."""
    path = Path(home) / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(dump(rules), encoding="utf-8")
    os.replace(tmp, path)
