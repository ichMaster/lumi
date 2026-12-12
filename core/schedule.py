"""Thought scheduler — the trigger model (v0.42 LUMI-166).

The pure, clock-driven foundation for the in-TUI scheduler (the loop itself lives in the TUI, v0.42
LUMI-167). A **schedule entry** binds one **trigger** to one **directive (+ a raw seed)**; each trigger
reduces to a pure :func:`due` ``(now, last_fired, trigger) -> bool`` predicate — **no sleeps**, so it is
unit-testable with a fixed clock, exactly like :func:`core.nudge.should_nudge`.

Five trigger types (ascending in specificity):

- ``every: <dur>``    — a wall-clock interval since the last fire.
- ``idle: <dur>``     — idle since the last real input (the migrated v0.4/v0.12 nudge rule).
- ``at: <HH:MM>``     — a fixed daily/weekly minute (fires **once** at its minute), optional ``days``.
- ``between: <HH:MM-HH:MM>, every: <dur>`` — a windowed periodic.
- ``cron: <expr>``    — a raw 5-field cron (minute hour dom month dow).

Placeholder topics (``{ambient_news}`` …) are kept **raw** here; they resolve at fire time in the TUI
(the v0.12 ``resolve``), never in this module. No core change, no model call — this is scheduling math.
See features/THOUGHT_SCHEDULER.md.
"""

from __future__ import annotations

import json
import logging
import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path

from core.nudge import _in_quiet_hours

_log = logging.getLogger("lumi.schedule")

# Day-of-week names → Python weekday (0 = Monday … 6 = Sunday).
DOW: dict[str, int] = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
}

_TRIGGER_KEYS = ("cron", "between", "at", "every", "idle")  # detection order (most specific first)


# The longest duration a row may give (v5.5 review #2): past it the firing math overflows a datetime (``inf`` at
# once, ``99999999999d`` in ``next_due``), so a longer one is junk to the parser and the row is skipped.
MAX_DURATION_S = 366 * 86400


def _duration_seconds(raw: object) -> float | None:
    """A duration like ``"10m"`` / ``"2h"`` / ``"600s"`` / ``"90"`` → its seconds as written (``inf`` and a
    negative one included); ``None`` when it isn't a number."""
    s = str(raw or "").strip().lower()
    if not s:
        return None
    unit, mult = s[-1], 1
    if unit == "s":
        s, mult = s[:-1], 1
    elif unit == "m":
        s, mult = s[:-1], 60
    elif unit == "h":
        s, mult = s[:-1], 3600
    elif unit == "d":
        s, mult = s[:-1], 86400
    try:
        return float(s) * mult
    except ValueError:
        return None


def _parse_duration(raw: object) -> int:
    """A duration → **seconds**, 0 on junk: not a number, not above zero (NaN too), or longer than
    :data:`MAX_DURATION_S`."""
    secs = _duration_seconds(raw)
    if secs is None or not 0 < secs <= MAX_DURATION_S:
        return 0
    return int(secs)


def _parse_hm(raw: object) -> tuple[int, int] | None:
    """``"08:00"`` → ``(8, 0)``; anything else → ``None``."""
    s = str(raw or "").strip()
    if ":" not in s:
        return None
    try:
        h, m = (int(x) for x in s.split(":", 1))
    except ValueError:
        return None
    if 0 <= h < 24 and 0 <= m < 60:
        return (h, m)
    return None


@dataclass(frozen=True)
class Trigger:
    """One parsed trigger — the ``kind`` selects which fields matter (see :func:`due`)."""

    kind: str                                  # every | idle | at | between | cron
    interval_s: int = 0                        # every / idle / between
    at_hm: tuple[int, int] | None = None       # at
    days: tuple[int, ...] = ()                 # at — restrict to these weekdays (empty = every day)
    window: tuple[tuple[int, int], tuple[int, int]] | None = None  # between — (start_hm, end_hm)
    cron: str = ""                             # cron — the raw 5-field expression

    def canonical(self) -> str:
        """A stable string for id/state keying (order-independent within a kind)."""
        return f"{self.kind}|{self.interval_s}|{self.at_hm}|{self.days}|{self.window}|{self.cron}"


@dataclass(frozen=True)
class ScheduleEntry:
    """One authored schedule row: a directive + a trigger + an optional **raw** seed.

    ``seeds`` (v0.42) is an alternative to ``directive``/``topic``: a path to a file of ``%directive``
    lines (e.g. ``core/think_seeds.md``) — the fire picks one at **random** (no immediate repeat), so a
    single row carries a whole seed menu (the migrated in-app ``%think`` A-menu). When ``seeds`` is set,
    ``directive`` is a nominal label for the id/cap bucket (defaults to ``"seeds"``).
    """

    directive: str
    trigger: Trigger
    topic: str | None = None
    enabled: bool = True
    seeds: str = ""  # a %directive-lines file; the fire picks one at random
    show: bool = False  # v0.42: write the thought to the chat (like a typed %name! open directive)
    days_raw: tuple[str, ...] = field(default=(), repr=False)  # for round-trip/debug only
    # v2.9: a row's label, so an instance's settings.yaml can change it by name — NOT part of its id (naming a
    # row never changes its schedule.state key) and not part of equality.
    name: str = field(default="", compare=False)

    @property
    def id(self) -> str:
        """A content-stable id (survives reordering) for the ``schedule.state`` key."""
        return f"{self.directive}#{self.trigger.canonical()}#{self.topic or ''}#{self.seeds}"


# --- the pure predicate ----------------------------------------------------------------------------
def _floor_minute(dt: datetime) -> datetime:
    return dt.replace(second=0, microsecond=0)


def _new_minute(last_fired: datetime | None, now: datetime) -> bool:
    """True if ``now`` is a later minute than ``last_fired`` — the once-per-minute guard for ``at``/``cron``
    so repeated sub-minute ticks never double-fire."""
    return last_fired is None or _floor_minute(last_fired) < _floor_minute(now)


def _in_window(now: datetime, window: tuple[tuple[int, int], tuple[int, int]]) -> bool:
    (sh, sm), (eh, em) = window
    cur = now.hour * 60 + now.minute
    start, end = sh * 60 + sm, eh * 60 + em
    if start <= end:
        return start <= cur < end
    return cur >= start or cur < end  # wraps past midnight


def due(
    now: datetime,
    last_fired: datetime | None,
    trigger: Trigger,
    *,
    last_input: datetime | None = None,
) -> bool:
    """Is this trigger due at ``now``? Pure — no sleeps, no quiet-hours/caps (those live in the loop).

    ``last_fired`` is this entry's previous fire (``None`` = never); ``last_input`` is the TUI's own
    in-memory last real input, required by ``idle:`` (ignored otherwise).
    """
    k = trigger.kind
    if k == "every":
        return last_fired is None or (now - last_fired).total_seconds() >= trigger.interval_s
    if k == "idle":
        anchor = last_input or now
        if last_fired is not None:
            anchor = max(anchor, last_fired)
        return (now - anchor).total_seconds() >= trigger.interval_s
    if k == "at":
        if trigger.at_hm is None:
            return False
        h, m = trigger.at_hm
        if now.hour != h or now.minute != m:
            return False
        if trigger.days and now.weekday() not in trigger.days:
            return False
        return _new_minute(last_fired, now)
    if k == "between":
        if trigger.window is None or not _in_window(now, trigger.window):
            return False
        return last_fired is None or (now - last_fired).total_seconds() >= trigger.interval_s
    if k == "cron":
        return _cron_match(trigger.cron, now) and _new_minute(last_fired, now)
    return False


# --- v4.4 LUMI-315: when an entry is next due, for the window's Schedule (read-only) ----------------
NEXT_DUE_HORIZON_DAYS = 8  # a week and a day: every weekly `at` / cron is found


def _quiet_for(trigger: Trigger, minute: datetime, quiet_hours: tuple[int, int] | None) -> bool:
    """The scheduler's veto (``core.scheduler._quiet_vetoed``): quiet hours stop every kind but an ``at``."""
    return bool(quiet_hours) and trigger.kind != "at" and _in_quiet_hours(minute, quiet_hours)


def next_due(
    now: datetime,
    last_fired: datetime | None,
    trigger: Trigger,
    *,
    last_input: datetime | None = None,
    quiet_hours: tuple[int, int] | None = None,
    horizon_days: int = NEXT_DUE_HORIZON_DAYS,
) -> datetime | None:
    """The first moment from ``now`` on when the scheduler would fire this trigger: :func:`due` holds and the quiet
    hours don't veto it (an ``at`` beats quiet hours, as the scheduler's own veto does). The day caps are the
    caller's (:meth:`core.scheduler.Scheduler.view`). ``None`` past ``horizon_days``.

    ``every`` / ``between`` start at ``last_fired + interval``, ``idle`` at the later of the last input and the last
    fire plus the interval ("if silent" — new input moves it); an ``at`` jumps day by day to its minute; the rest step
    by the minute. Pure: no clock read, no state."""
    end = now + timedelta(days=max(0, horizon_days))
    anchor_input = last_input or now
    k = trigger.kind
    if k == "at":
        if trigger.at_hm is None:
            return None
        h, m = trigger.at_hm
        this_minute = now.replace(second=0, microsecond=0)
        day = this_minute.replace(hour=h, minute=m)
        while day <= end:
            when = max(day, now)  # inside the minute already → now; later today or another day → its minute
            if day >= this_minute and due(when, last_fired, trigger):
                return when
            day += timedelta(days=1)
        return None
    start = now
    if k in ("every", "between") and last_fired is not None:
        start = max(now, last_fired + timedelta(seconds=trigger.interval_s))
    elif k == "idle":
        anchor = max(anchor_input, last_fired) if last_fired is not None else anchor_input
        start = max(now, anchor + timedelta(seconds=trigger.interval_s))
    when = start
    while when <= end:
        if due(when, last_fired, trigger, last_input=anchor_input) and not _quiet_for(trigger, when, quiet_hours):
            return when
        when = when.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return None


def trigger_view(trigger: Trigger) -> dict:
    """The structured trigger for a client: ``{kind, interval_s, at, days, window, cron}`` — ``at`` and the window's
    ends as ``"HH:MM"``, ``days`` as weekday numbers (0 = Monday), absent parts ``None`` / ``[]``."""
    def hm(value: tuple[int, int] | None) -> str | None:
        return f"{value[0]:02d}:{value[1]:02d}" if value else None

    return {
        "kind": trigger.kind,
        "interval_s": trigger.interval_s or None,
        "at": hm(trigger.at_hm),
        "days": list(trigger.days),
        "window": [hm(trigger.window[0]), hm(trigger.window[1])] if trigger.window else None,
        "cron": trigger.cron or None,
    }


# --- cron (5-field: minute hour day-of-month month day-of-week) ------------------------------------
def _cron_field(field_str: str, lo: int, hi: int) -> set[int]:
    """Expand one cron field (``*`` / ``*/n`` / ``a-b`` / ``a,b`` / ``a-b/n`` / ``v``) to its value set."""
    out: set[int] = set()
    for part in field_str.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            step = max(1, int(step_s))
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
        else:
            a = b = int(part)
        out.update(range(a, b + 1, step))
    return out


def _cron_match(expr: str, now: datetime) -> bool:
    """True if ``now`` (to the minute) matches a 5-field cron ``expr`` (standard dom/dow OR rule)."""
    parts = expr.split()
    if len(parts) != 5:
        return False
    minute, hour, dom, month, dow = parts
    try:
        if now.minute not in _cron_field(minute, 0, 59):
            return False
        if now.hour not in _cron_field(hour, 0, 23):
            return False
        if now.month not in _cron_field(month, 1, 12):
            return False
        dom_set = _cron_field(dom, 1, 31)
        dow_set = _cron_field(dow, 0, 7)  # cron dow: 0 or 7 = Sunday
        dow_now = (now.weekday() + 1) % 7  # Python Mon=0 → cron Sun=0
        dom_ok = now.day in dom_set
        dow_ok = dow_now in dow_set or (dow_now == 0 and 7 in dow_set)
        dom_restricted, dow_restricted = dom.strip() != "*", dow.strip() != "*"
        if dom_restricted and dow_restricted:
            return dom_ok or dow_ok  # the classic cron OR when BOTH are restricted
        return dom_ok and dow_ok
    except (ValueError, TypeError):
        return False


# --- parsing core/schedule.yaml (v2.9; core/schedule.toml before) ----------------------------------
# A row's trigger: one KIND key (first match wins, as _entry_from_row reads them) + its modifiers (`days` for `at`,
# `every` for `between`). An override naming another kind replaces the authored trigger; its own kind or a modifier
# merges (code review #4).
TRIGGER_KINDS = ("cron", "between", "at", "every", "idle")
TRIGGER_KEYS = (*TRIGGER_KINDS, "days")
ROW_KEYS = ("name", "directive", "seeds", "topic", "enabled", "show", *TRIGGER_KEYS)


def seeds_inside(seeds: str) -> bool:
    """A row's ``seeds`` names a file inside the app: a relative path with no ``..`` (v5.5 review #13 — an absolute
    path, ``~`` or ``..`` could name any file, its lines then served by ``GET /v1/schedule`` and sent to the model)."""
    s = seeds.strip()
    return bool(s) and not s.startswith(("/", "~", "\\")) and ".." not in re.split(r"[/\\]", s)


def _days_list(raw: object) -> list:
    """A row's ``days`` as a list: a list as written, one day name as a list of one, nothing (``days:`` left empty —
    YAML's null) or anything else as none (v5.5 review #3: a null ``days`` stopped the server's boot)."""
    if isinstance(raw, (list, tuple)):
        return list(raw)
    if isinstance(raw, str):
        return [raw]
    return []


def _entry_from_row(row: dict) -> ScheduleEntry | None:
    """One ``[[schedule]]`` row → a :class:`ScheduleEntry`, or ``None`` if malformed (skipped)."""
    directive = str(row.get("directive", "")).strip()
    seeds = str(row.get("seeds", "")).strip()
    if not directive and not seeds:
        return None
    if seeds and not seeds_inside(seeds):  # a file outside the app: skipped (review #13)
        return None
    if not directive:  # a seeds-menu row: a nominal label for the id/cap bucket
        directive = "seeds"
    topic = row.get("topic")
    topic = str(topic).strip() if topic is not None else None
    enabled = bool(row.get("enabled", True))
    show = bool(row.get("show", False))
    days_list = _days_list(row.get("days"))
    days_raw = tuple(str(d).strip().lower() for d in days_list if str(d).strip())
    days = tuple(DOW[d] for d in days_raw if d in DOW)

    trig: Trigger | None = None
    if "cron" in row:
        expr = str(row["cron"]).strip()
        trig = Trigger("cron", cron=expr) if len(expr.split()) == 5 else None
    elif "between" in row:
        span = str(row["between"]).strip()
        every = _parse_duration(row.get("every"))
        if "-" in span and every > 0:
            a, b = span.split("-", 1)
            sa, sb = _parse_hm(a), _parse_hm(b)
            if sa and sb:
                trig = Trigger("between", interval_s=every, window=(sa, sb))
    elif "at" in row:
        hm = _parse_hm(row["at"])
        if hm:
            trig = Trigger("at", at_hm=hm, days=days)
    elif "every" in row:
        secs = _parse_duration(row["every"])
        if secs > 0:
            trig = Trigger("every", interval_s=secs)
    elif "idle" in row:
        secs = _parse_duration(row["idle"])
        if secs > 0:
            trig = Trigger("idle", interval_s=secs)

    if trig is None:
        return None
    return ScheduleEntry(
        directive=directive, trigger=trig, topic=topic, enabled=enabled, seeds=seeds, show=show,
        days_raw=days_raw, name=str(row.get("name") or "").strip(),
    )


def _rows_toml(text: str) -> list[dict]:
    try:
        data = tomllib.loads(text)
    except (ValueError, TypeError) as exc:
        _log.warning("schedule.toml parse failed: %s", exc)
        return []
    rows = data.get("schedule", [])
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _rows_yaml(text: str) -> list[dict]:
    import yaml

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        _log.warning("schedule.yaml parse failed: %s", exc)
        return []
    rows = data.get("schedule", []) if isinstance(data, dict) else []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def merge_rows(rows: list[dict], overrides: list[dict] | tuple = ()) -> list[dict]:
    """An instance's rows (v2.9, settings.yaml ``schedule:``) over the authored ones, by ``name``: an override's
    fields win over the row of the same name; one that names another trigger kind replaces the authored trigger,
    while its own kind or a modifier (``days`` for ``at``, ``every`` for ``between``) merges into it. A new name
    adds a row. Unnamed rows pass through untouched."""
    out = [dict(r) for r in rows]
    index = {str(r.get("name")).strip(): i for i, r in enumerate(out) if str(r.get("name") or "").strip()}
    for override in overrides:
        name = str(override.get("name") or "").strip()
        if not name:
            continue
        if name in index:
            base = out[index[name]]
            kind = _kind(base)
            named = [k for k in TRIGGER_KINDS if k in override]
            same = all(k == kind or (k == "every" and kind == "between") for k in named)
            if not same:  # another kind of trigger: the authored one goes, with its modifiers
                base = {k: v for k, v in base.items() if k not in TRIGGER_KEYS}
            out[index[name]] = base | dict(override)
        else:
            index[name] = len(out)
            out.append(dict(override))
    return out


def merged_rows(path: str | Path, overrides: list[dict] | tuple = ()) -> list[dict]:
    """The rows an instance runs: the authored ``schedule.yaml`` rows with its ``overrides`` merged by name
    (v2.11 — the admin panel shows them). A missing/unreadable file → only the overrides (never raises)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        text = ""
    return merge_rows(_rows_yaml(text), overrides)


def _kind(row: dict) -> str | None:
    """The trigger kind a row fires on — the first of ``TRIGGER_KINDS`` it names (``_entry_from_row``'s order)."""
    return next((k for k in TRIGGER_KINDS if k in row), None)


def _entries(rows: list[dict], overrides: list[dict] | tuple = ()) -> list[ScheduleEntry]:
    named = {str(o.get("name") or "").strip() for o in overrides} - {""}
    out = []
    for row in rows:
        try:
            entry = _entry_from_row(row)
        except Exception as exc:  # noqa: BLE001 — one row never stops the boot (v5.5 review #3)
            _log.warning("schedule row %r can't be read (%s) — skipped", row.get("name"), type(exc).__name__)
            continue
        if entry is not None:
            out.append(entry)
        elif str(row.get("name") or "").strip() in named:  # an instance's change made the row invalid — say so
            _log.warning("schedule row %r (changed in settings.yaml) has no valid trigger — skipped", row.get("name"))
    return out


def parse_schedule(text: str) -> list[ScheduleEntry]:
    """Parse ``schedule.toml`` text (the pre-v2.9 format) → entries. Malformed rows are skipped (never fatal)."""
    return _entries(_rows_toml(text))


def parse_schedule_yaml(text: str, overrides: list[dict] | tuple = ()) -> list[ScheduleEntry]:
    """Parse ``schedule.yaml`` text (v2.9) → entries, an instance's ``overrides`` merged by name. Malformed rows
    are skipped (never fatal)."""
    return _entries(merge_rows(_rows_yaml(text), overrides), overrides)


_WARNED_TOML: set[str] = set()


def load_schedule(path: str | Path, overrides: list[dict] | tuple = ()) -> list[ScheduleEntry]:
    """Read + parse the authored schedule file (+ an instance's ``overrides``). A ``.toml`` path still parses for
    this one release, with a warning. A missing/unreadable file → only the overrides (never raises)."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if p.suffix == ".toml":
        if str(p) not in _WARNED_TOML:
            _WARNED_TOML.add(str(p))
            _log.warning("%s is TOML — deprecated since v2.9; core/schedule.yaml is the format now", p)
        return _entries(merge_rows(_rows_toml(text), overrides), overrides)
    return _entries(merge_rows(_rows_yaml(text), overrides), overrides)


# --- v5.5 LUMI-361: the panel's schedule math — a row's problems, its firings, the missed ones, its words --------
_DURATION_HINT = "a duration above zero, like 10m, 2h or 600s"


def _duration_problem(key: str, raw: object) -> str | None:
    """Why ``raw`` isn't a duration the parser takes, naming the field — ``None`` when it is one."""
    secs = _duration_seconds(raw)
    if secs is not None and secs > MAX_DURATION_S:  # inf too
        return f"{key}: `{raw}` — at most 366 days"
    if _parse_duration(raw) <= 0:
        return f"{key}: `{raw}` — {_DURATION_HINT}"
    return None
_CRON_FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day-of-month", 1, 31), ("month", 1, 12),
                ("day-of-week", 0, 7))
_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _cron_problems(expr: str) -> list[str]:
    """Why a cron expression never fires: not five fields (the parser skips it), or a field ``_cron_field`` can't
    read or that is out of its range (the parser takes it, ``_cron_match`` never matches it)."""
    parts = expr.split()
    if len(parts) != 5:
        return [f"cron: `{expr}` — five fields (minute hour day-of-month month day-of-week)"]
    for raw, (name, lo, hi) in zip(parts, _CRON_FIELDS, strict=True):
        for part in (p.strip() for p in raw.split(",")):
            if not part:
                continue
            body, _, step = part.partition("/")
            try:
                if step:
                    int(step)
                if body == "*":
                    continue
                a, b = body.split("-", 1) if "-" in body else (body, body)
                first, last = int(a), int(b)
            except ValueError:
                return [f"cron: {name} `{raw}` — not a number"]
            if not (lo <= first <= hi and lo <= last <= hi):
                return [f"cron: {name} `{raw}` — out of {lo}–{hi}"]
            if first > last:
                return [f"cron: {name} `{raw}` — a range runs from the smaller value, like {last}-{first}"]
    return []


def row_problems(row: dict, *, directives: Iterable[str] | None = None) -> list[str]:
    """Why a schedule row doesn't work as written, in words that name the field and what it allows — ``[]`` when it
    does. Every row the parser skips (:func:`_entry_from_row` → ``None``) has a problem, by the parser's own rules
    for the trigger kind it reads; and three rows the parser takes but that never fire as meant are named too: a
    directive not in her registry (``directives``, e.g. ``core.thoughts.REGISTRY``; ``None`` skips the check), an
    unknown day name (the parser drops it — an ``at`` left with no day fires every day), a cron field out of range.
    The parser itself is unchanged."""
    problems: list[str] = []
    directive = str(row.get("directive", "")).strip()
    seeds = str(row.get("seeds", "")).strip()
    if not directive and not seeds:
        problems.append("no directive — give `directive` (one of her directives) or `seeds` (a file of %directive "
                        "lines)")
    elif seeds and not seeds_inside(seeds):
        problems.append(f"seeds: `{seeds}` — a file inside the app, its path relative and without `..`, like "
                        "core/think_seeds.md")
    elif directive and not seeds and directives is not None:
        known = {str(d).lower() for d in directives}
        if directive.lower().removesuffix("!") not in known:
            problems.append(f"directive `{directive}` is not one of hers — one of: {', '.join(sorted(known))}")
    kind = _kind(row)
    if kind is None:
        problems.append("no trigger — give one of: every, idle, at (with days), between (with every), cron")
    elif kind == "cron":
        problems += _cron_problems(str(row["cron"]).strip())
    elif kind == "between":
        span = str(row["between"]).strip()
        a, sep, b = span.partition("-")
        if not sep or _parse_hm(a) is None or _parse_hm(b) is None:
            problems.append(f"between: `{span}` — a window HH:MM-HH:MM, like 08:00-23:00")
        if "every" not in row:
            problems.append("between needs every — " + _DURATION_HINT)
        elif problem := _duration_problem("every", row.get("every")):
            problems.append(problem)
    elif kind == "at":
        if _parse_hm(row["at"]) is None:
            problems.append(f"at: `{row['at']}` — a time HH:MM from 00:00 to 23:59 (quoted in YAML)")
        days = row.get("days") or []
        if isinstance(days, str):  # one day name: the parser reads it as a list of one
            days = [days]
        if not isinstance(days, (list, tuple)):
            problems.append(f"days: `{days}` — a list of day names, like [mon, wed, fri]")
        elif unknown := [str(d).strip() for d in days if str(d).strip().lower() not in DOW]:
            problems.append(f"days: `{', '.join(unknown)}` — each one of mon, tue, wed, thu, fri, sat, sun")
    elif problem := _duration_problem(kind, row[kind]):  # every / idle
        problems.append(problem)
    return problems


def in_zone(moment: datetime, tz: tzinfo) -> datetime:
    """``moment`` as the scheduler's clock shows it in the zone ``tz``: the zone's wall time with that instant's own
    fixed offset (``core.clock.system_clock`` gives fixed offsets, so a DST change shows as an offset change and the
    elapsed time between two stamps stays real)."""
    local = moment.astimezone(UTC).astimezone(tz)  # through UTC: a wall time already in ``tz`` is read too
    return local.replace(tzinfo=timezone(local.utcoffset() or timedelta(0)))


def _next_in_zone(now: datetime, last_fired: datetime | None, trigger: Trigger, *, last_input: datetime | None,
                  quiet_hours: tuple[int, int] | None, tz: tzinfo,
                  horizon_days: int = NEXT_DUE_HORIZON_DAYS) -> datetime | None:
    """:func:`next_due` over real instants seen in the zone ``tz`` (exact across a DST change): the same starts and
    the same ``due`` + quiet-hours veto, each step one real minute; an ``at`` tries each day's wall time (both
    readings of a time the change repeats, none of one it skips)."""
    now = in_zone(now, tz)
    end = now + timedelta(days=max(0, horizon_days))
    anchor_input = last_input or now
    k = trigger.kind
    if k == "at":
        if trigger.at_hm is None:
            return None
        h, m = trigger.at_hm
        this_minute = _floor_minute(now)
        for offset in range(max(0, horizon_days) + 1):
            day = now.date() + timedelta(days=offset)
            for fold in (0, 1):
                moment = in_zone(datetime(day.year, day.month, day.day, h, m, tzinfo=tz, fold=fold), tz)
                if (moment.hour, moment.minute) != (h, m) or not this_minute <= moment <= end:
                    continue  # a wall time the change skips, or outside the span
                when = max(moment, now)
                if due(when, last_fired, trigger):
                    return when
        return None
    start = now
    if k in ("every", "between") and last_fired is not None:
        start = max(now, last_fired + timedelta(seconds=trigger.interval_s))
    elif k == "idle":
        anchor = max(anchor_input, last_fired) if last_fired is not None else anchor_input
        start = max(now, anchor + timedelta(seconds=trigger.interval_s))
    when = in_zone(start, tz)
    while when <= end:
        if due(when, last_fired, trigger, last_input=anchor_input) and not _quiet_for(trigger, when, quiet_hours):
            return when
        when = in_zone(_floor_minute(when) + timedelta(minutes=1), tz)
    return None


def _next(now: datetime, last_fired: datetime | None, trigger: Trigger, *, last_input: datetime | None,
          quiet_hours: tuple[int, int] | None, tz: tzinfo | None) -> datetime | None:
    if tz is None:
        return next_due(now, last_fired, trigger, last_input=last_input, quiet_hours=quiet_hours)
    return _next_in_zone(now, last_fired, trigger, last_input=last_input, quiet_hours=quiet_hours, tz=tz)


def next_firings(now: datetime, last_fired: datetime | None, trigger: Trigger, *, n: int = 5,
                 quiet_hours: tuple[int, int] | None = None, last_input: datetime | None = None,
                 tz: tzinfo | None = None) -> list[datetime]:
    """The next ``n`` moments the scheduler would fire this trigger: :func:`next_due` iterated, each moment found
    taken as the next ``last_fired`` (the day caps are the caller's). ``idle`` is "if silent" from ``last_input``.
    ``tz`` (a zone, e.g. ``ZoneInfo("Europe/Kyiv")``; aware datetimes then) makes the moments exact across a DST
    change; without it they keep ``now``'s offset, as :func:`next_due` does. Pure: no clock read, no state."""
    out: list[datetime] = []
    cursor, last = now, last_fired
    while len(out) < max(0, n):
        when = _next(cursor, last, trigger, last_input=last_input, quiet_hours=quiet_hours, tz=tz)
        if when is None:
            break
        out.append(when)
        cursor = last = when
    return out


def missed_firings(now: datetime, last_fired: datetime | None, trigger: Trigger, *, grace_s: int,
                   quiet_hours: tuple[int, int] | None = None, lookback_h: int = 24, cap: int = 12,
                   tz: tzinfo | None = None) -> list[datetime]:
    """The moments this trigger was due after ``last_fired`` that did not fire: the scheduler's own firings from
    ``last_fired`` on (:func:`next_firings`' rules — the quiet hours veto all but an ``at``), up to ``now - grace_s``
    (a firing that is just due isn't missed yet), at most ``lookback_h`` back and ``cap`` of them. An ``idle``
    trigger never misses (it waits for silence); a row never fired has none. The day caps aren't known here, so a
    firing the cap stopped is listed too. Pure."""
    if last_fired is None or trigger.kind == "idle":
        return []
    until = now - timedelta(seconds=max(0, grace_s))
    since = now - timedelta(hours=max(0, lookback_h))
    cursor = last = last_fired
    if last_fired < since:  # start at the lookback, an interval row on its own cadence
        cursor = since
        if trigger.kind in ("every", "between") and trigger.interval_s > 0:
            steps = int((since - last_fired).total_seconds() // trigger.interval_s)
            last = last_fired + timedelta(seconds=steps * trigger.interval_s)
    out: list[datetime] = []
    while len(out) < max(0, cap):
        when = _next(cursor, last, trigger, last_input=None, quiet_hours=quiet_hours, tz=tz)
        if when is None or when > until:
            break
        if when >= since:
            out.append(when)
        cursor = last = when
    return out


def _duration_words(seconds: int) -> str:
    parts = []
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min"), (1, "s")):
        if seconds >= size:
            parts.append(f"{seconds // size} {unit}")
            seconds %= size
    return " ".join(parts) or "0 s"


def trigger_words(trigger: Trigger) -> str:
    """A trigger in English words for the panel: "every 20 min", "every 3 h between 08:30 and 23:30", "15 min after
    you go quiet", "at 07:10 on Mon, Wed, Fri", "cron 0 9 * * 1"."""
    def hm(value: tuple[int, int] | None) -> str:
        return f"{value[0]:02d}:{value[1]:02d}" if value else "?"

    k = trigger.kind
    if k == "every":
        return f"every {_duration_words(trigger.interval_s)}"
    if k == "idle":
        return f"{_duration_words(trigger.interval_s)} after you go quiet"
    if k == "at":
        days = f" on {', '.join(_DAY_NAMES[d] for d in sorted(set(trigger.days)))}" if trigger.days else ""
        return f"at {hm(trigger.at_hm)}{days}"
    if k == "between":
        start, end = trigger.window or (None, None)
        return f"every {_duration_words(trigger.interval_s)} between {hm(start)} and {hm(end)}"
    if k == "cron":
        return f"cron {trigger.cron}"
    return k


# --- schedule.state (last-fired per entry) ---------------------------------------------------------
def load_state(path: str | Path) -> dict[str, str]:
    """Read ``schedule.state`` → ``{entry_id: last_fired_iso}``. Missing/corrupt → ``{}`` (never raises)."""
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def save_state(path: str | Path, state: dict[str, str]) -> None:
    """Write ``{entry_id: last_fired_iso}`` to ``schedule.state`` (best-effort; logs on failure)."""
    p = Path(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        _log.warning("schedule.state write failed: %s", exc)


def last_fired_of(state: dict[str, str], entry: ScheduleEntry) -> datetime | None:
    """The stored last-fired stamp for ``entry`` (parsed to a datetime), or ``None``."""
    raw = state.get(entry.id)
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None
