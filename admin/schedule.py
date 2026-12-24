"""The panel's schedule (v5.5, LUMI-363): her timetable as rows, and a change to one row as a v2.11 plan.

**The rows** are the instance's merged rows (``core.schedule.merged_rows`` — the panel's authored ``core/schedule.yaml``
with the instance's ``schedule:`` overrides), each marked ``authored``, ``changed here`` or ``added here``, its trigger
in words, its problems (``core.schedule.row_problems`` with her registry), and — joined by name from the instance's own
``GET /v1/schedule`` — what runs now: its last firing and its next due time (the server's caps applied). The outcome of
the last firing is the server's ``lumi.schedule: fired <row> → <outcome>`` line in its ``lumi.log`` (LUMI-361); the
missed and the next five firings are ``core.schedule``'s, with the instance's quiet hours, in the box's zone.

**A change** is one row: the form → the row → the override (the fields that differ from the authored row, all of them
for a new row) → the instance's ``schedule:`` section with that name replaced → ``admin.edit.plan_section``. Reset
removes the name's override; a copy puts dev's override of a name on prod. Every function here is pure over its
inputs, except :func:`zone` (the process's ``TZ``) and :func:`instance_overrides` / :func:`outcomes` (read-only files).
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any

import yaml

from admin import edit as ed
from admin import readers as rd
from core import schedule as sc
from core.placeholders import PLACEHOLDER_NAMES
from core.scheduler import scheduled_text
from core.thoughts import REGISTRY

FORM_KINDS = ("every", "idle", "at")  # cron is edited in "Advanced · YAML"
SETTINGS_KEYS = ("scheduler.enabled", "thoughts.quiet_hours", "scheduler.day_cap", "thoughts.spoken_ratio")
LOG_TAIL_BYTES = 2_000_000  # the newest part of lumi.log the outcomes are read from
NEXT_N = 5
NEXT_UP = 5
NAME_MAX = 80
MINUTE = "%Y-%m-%dT%H:%M"
_FIRED = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})[,.]\d+ INFO lumi\.schedule: fired (.+?) → (.+)$")
_OPEN = re.compile(r"^%(\w+)(!?)")
_EMPTY = (None, "", [], ())


def directives() -> list[str]:
    """Her registry's directive names — what a row's ``directive`` may be."""
    return sorted(REGISTRY)


def placeholders() -> list[str]:
    """The placeholders a topic may carry (they fill in when the row fires)."""
    return sorted(PLACEHOLDER_NAMES)


def zone() -> tzinfo | None:
    """The box's zone — the container's ``TZ`` (compose sets it, as for the instances) — so the firings are exact
    across a DST change; ``None`` (the local fixed offset) when it isn't set or isn't known here."""
    name = os.environ.get("TZ", "").strip().lstrip(":")
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 — an unknown zone or no zone data: the fixed offset, as next_due has
        return None


# --- the rows ----------------------------------------------------------------------------------------------------


def authored_rows(path: str | Path | None = None) -> list[dict]:
    """The authored rows (the panel image's ``core/schedule.yaml``)."""
    from core.config import DEFAULT_SCHEDULE_PATH

    return sc.merged_rows(path or DEFAULT_SCHEDULE_PATH, ())


def instance_overrides(root: Path) -> list[dict]:
    """The instance's ``schedule:`` section rows, as written (``[]`` when it has none or it can't be read)."""
    return _section_rows(ed.read_files(Path(root)).settings)


def _name(row: Mapping) -> str:
    return str(row.get("name") or "").strip()


def mark(name: str, authored: Iterable[str], overridden: Iterable[str]) -> str:
    """``authored`` (no override), ``changed here`` (an override of an authored name) or ``added here``."""
    if name not in set(overridden):
        return "authored"
    return "changed here" if name in set(authored) else "added here"


def entry_of(row: Mapping) -> sc.ScheduleEntry | None:
    """The entry the scheduler would build from a merged row (``None`` when it would skip it)."""
    return sc._entry_from_row(dict(row))


def form_of(row: Mapping) -> dict[str, Any]:
    """A row as the form's fields: the kind (``cron`` too — it opens in "Advanced · YAML") and its raw values."""
    kind = sc._kind(dict(row))
    form: dict[str, Any] = {"kind": "every" if kind == "between" else kind, "every": None, "between": None,
                            "idle": None, "at": None, "days": [], "cron": None}
    if kind in ("every", "between"):
        form["every"] = _text(row.get("every"))
    if kind == "between":
        start, _, end = str(row.get("between") or "").partition("-")
        form["between"] = [start.strip(), end.strip()]
    if kind == "idle":
        form["idle"] = _text(row.get("idle"))
    if kind == "at":
        form["at"] = _text(row.get("at"))
        days = row.get("days") or []
        form["days"] = [str(d).strip().lower() for d in days] if isinstance(days, (list, tuple)) else []
    if kind == "cron":
        form["cron"] = _text(row.get("cron"))
    return form


def _text(value: Any) -> str | None:
    return None if value is None else str(value).strip()


def row_from_form(form: Mapping) -> tuple[dict[str, Any], list[str]]:
    """The form → a row ``{name, directive | seeds, topic, show, enabled, <trigger>}`` and the form's own problems
    (a missing name, a kind the form doesn't offer). The trigger's values are checked later, by ``row_problems``."""
    problems: list[str] = []
    name = str(form.get("name") or "").strip()
    if not name:
        problems.append("name: give the row a name — its overrides and its firing line go by it")
    elif len(name) > NAME_MAX or "\n" in name:
        problems.append(f"name: one line of at most {NAME_MAX} characters")
    row: dict[str, Any] = {"name": name}
    for key in ("directive", "seeds", "topic"):
        value = form.get(key)
        if value is not None:
            row[key] = str(value).strip()
    row["show"] = bool(form.get("show", False))
    row["enabled"] = bool(form.get("enabled", True))
    kind = str(form.get("kind") or "").strip()
    if kind == "every":
        row["every"] = str(form.get("every") or "").strip()
        window = form.get("between")
        if isinstance(window, (list, tuple)) and any(str(w or "").strip() for w in window):
            start, end = (str(w or "").strip() for w in (list(window) + ["", ""])[:2])
            row["between"] = f"{start}-{end}"
        elif isinstance(window, str) and window.strip():
            row["between"] = window.strip()
    elif kind == "idle":
        row["idle"] = str(form.get("idle") or "").strip()
    elif kind == "at":
        row["at"] = str(form.get("at") or "").strip()
        days = form.get("days") or []
        row["days"] = [str(d).strip().lower() for d in days if str(d).strip()] if isinstance(days, (list, tuple)) else []
    else:
        problems.append(f"kind: `{kind or '—'}` — every, idle or at (a cron row is edited in Advanced · YAML)")
    return row, problems


def _same(a: Any, b: Any) -> bool:
    return (a in _EMPTY and b in _EMPTY) or a == b


def _default(key: str) -> Any:
    return {"enabled": True, "show": False}.get(key)


def override_for(row: Mapping, authored: Mapping | None) -> dict[str, Any]:
    """The override that makes ``authored`` into ``row``: ``row`` whole for a new name; else its name and the fields
    that differ — with ``merge_rows``' trigger rule: another kind names the new trigger whole (the authored one goes),
    the same kind only its changed parts."""
    if authored is None:
        return {k: v for k, v in row.items() if not (k in ("topic", "seeds", "directive") and v in _EMPTY)}
    out: dict[str, Any] = {"name": _name(row)}
    for key in ("directive", "seeds", "topic", "show", "enabled"):
        if key not in row:
            continue
        old = authored.get(key, _default(key))
        if not _same(row[key], old):
            out[key] = row[key]
    if sc._kind(dict(row)) != sc._kind(dict(authored)):
        out |= {k: row[k] for k in sc.TRIGGER_KEYS if k in row}
    else:
        out |= {k: row[k] for k in sc.TRIGGER_KEYS if k in row and not _same(row[k], authored.get(k))}
    return out


def with_override(overrides: list[dict], name: str, override: Mapping | None) -> list[dict]:
    """The instance's overrides with ``name``'s replaced by ``override`` (``None``, or one naming only the row —
    no change — removes it); a new name goes last. The other rows stay as written."""
    keep = override is not None and set(override) - {"name"}
    out: list[dict] = []
    placed = False
    for row in overrides:
        if _name(row) == name:
            if keep and not placed:
                out.append(dict(override))
                placed = True
            continue
        out.append(dict(row))
    if keep and not placed:
        out.append(dict(override))
    return out


def section_text(rows: list[dict]) -> str:
    """The ``schedule:`` section's body as YAML (``""`` removes the section) — the times quoted, as the settings'
    check asks."""
    if not rows:
        return ""
    return yaml.safe_dump(rows, allow_unicode=True, sort_keys=False, default_flow_style=False, width=10**6)


def merged_row(name: str, authored: list[dict], overrides: list[dict]) -> dict | None:
    """The row ``name`` once ``overrides`` merge over the authored rows (``None`` when there is none)."""
    return next((r for r in sc.merge_rows(authored, overrides) if _name(r) == name), None)


def section_problems(settings_text: str) -> list[str]:
    """Why the ``schedule:`` section of ``settings_text`` wouldn't run as written: each named row merged over the
    authored row of its name and checked as the form checks it (v5.5 review #3: Advanced · YAML wrote rows the form
    refuses, and a null ``days`` stopped the server's boot). The settings' own check already refuses a section that
    isn't a list of named mappings. ``[]`` when there is no section."""
    authored, overrides = authored_rows(), [r for r in _section_rows(settings_text) if _name(r)]
    problems = []
    for row in overrides:
        name = _name(row)
        merged = merged_row(name, authored, overrides) or dict(row)
        problems += [f"{name}: {p}" for p in sc.row_problems(merged, directives=directives())]
    return problems


def _section_rows(settings_text: str) -> list[dict]:
    _, sections, _ = ed._parsed(settings_text, ed.SETTINGS)
    data = sections.get("schedule")
    return [dict(r) for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def change_problems(row: Mapping, merged: Mapping | None) -> list[str]:
    """The row's own problems, then whether the merge gives the row the form asked for: an authored ``between`` row
    keeps its window when the override names only ``every`` (``merge_rows`` merges a modifier), so that change can't
    be written as an override."""
    problems = sc.row_problems(dict(merged or row), directives=directives())
    if problems or merged is None:
        return problems
    want, got = entry_of(row), entry_of(merged)
    if want is not None and got is not None and want.trigger != got.trigger:
        problems.append(f"{_name(row)}: its authored `between` window stays under an override — give the row a "
                        "window, or add a new row without one")
    return problems


# --- what runs now and what fired ----------------------------------------------------------------------------------


def outcomes(data: Path, *, limit: int = LOG_TAIL_BYTES) -> dict[str, list[tuple[str, str]]]:
    """The firing lines in the newest ``limit`` bytes of the instance's ``lumi.log``: ``{row: [(local time, outcome)]}``
    oldest first (``YYYY-MM-DDTHH:MM:SS``, the server's local time)."""
    out: dict[str, list[tuple[str, str]]] = {}
    text = rd.tail_bytes(Path(data) / "lumi.log", limit).decode("utf-8", errors="replace")
    for line in text.splitlines():
        m = _FIRED.match(line)
        if m:
            out.setdefault(m.group(2), []).append((m.group(1).replace(" ", "T"), m.group(3).strip()))
    return out


def outcome_of(lines: list[tuple[str, str]], last_fired: str | None) -> dict[str, str] | None:
    """The firing line of the last firing: the newest line at or after its minute (the line follows the act)."""
    if not last_fired:
        return None
    for at, result in reversed(lines):
        if at[:16] >= last_fired[:16]:
            return {"at": at, "result": result}
        break
    return None


def aware(minute: str | None, tz: tzinfo | None) -> datetime | None:
    """A server-local minute ``YYYY-MM-DDTHH:MM`` (or a stamp with an offset) as an aware moment."""
    if not minute:
        return None
    try:
        when = datetime.fromisoformat(minute)
    except ValueError:
        return None
    if when.tzinfo is not None:
        return when
    return when.replace(tzinfo=tz) if tz is not None else when.astimezone()


def _minute(when: datetime | None, tz: tzinfo | None) -> str | None:
    if when is None:
        return None
    return (sc.in_zone(when, tz) if tz is not None else when.astimezone()).strftime(MINUTE)


def _running_matches(entry: sc.ScheduleEntry | None, running: Mapping | None) -> bool:
    """Whether the server runs the row as the settings now say it (else it changes at the next restart)."""
    if entry is None or running is None:
        return False
    return (running.get("directive") == entry.directive and (running.get("topic") or None) == (entry.topic or None)
            and (running.get("seeds") or None) == (entry.seeds or None) and running.get("show") == entry.show
            and running.get("enabled") == entry.enabled and running.get("trigger") == sc.trigger_view(entry.trigger))


def row_view(row: Mapping, *, mark_: str, running: Mapping | None, served: bool, state_fired: str | None,
             lines: list[tuple[str, str]], now: datetime, quiet_hours: tuple[int, int] | None,
             grace_s: int, tz: tzinfo | None, scheduler_off: bool = False) -> dict[str, Any]:
    """One row for the Schedule view. ``scheduler_off``: nothing fires, so nothing is missed (review #7)."""
    entry = entry_of(row)
    problems = sc.row_problems(dict(row), directives=directives())
    last = (running or {}).get("last_fired") if served else None
    last = last or state_fired
    last_at = aware(last, tz)
    view: dict[str, Any] = {
        "name": _name(row) or None, "directive": row.get("directive") or None,
        "topic": row.get("topic") or None, "seeds": row.get("seeds") or None,
        "show": bool(row.get("show", False)), "enabled": bool(row.get("enabled", True)),
        "form": form_of(row), "words": sc.trigger_words(entry.trigger) if entry else None, "mark": mark_,
        "problems": problems, "last_fired": _minute(last_at, tz) if last_at else None,
        "outcome": outcome_of(lines, _minute(last_at, tz)) if last_at else None,
        "missed": [], "next": [], "next_due": (running or {}).get("next_due") if served else None,
        "if_silent": bool(entry and entry.trigger.kind == "idle"),
        "pending": None if not served else not _running_matches(entry, running),
    }
    if entry is not None and entry.enabled:
        if not scheduler_off:
            view["missed"] = [_minute(w, tz) for w in sc.missed_firings(now, last_at, entry.trigger, grace_s=grace_s,
                                                                        quiet_hours=quiet_hours, tz=tz)]
        view["next"] = [_minute(w, tz) for w in sc.next_firings(now, last_at, entry.trigger, n=NEXT_N,
                                                                quiet_hours=quiet_hours, tz=tz)]
    return view


def view(*, instance: str, authored: list[dict], overrides: list[dict], settings: list[dict],
         running: Mapping | None, error: str | None, state: Mapping[str, str], lines: Mapping[str, list],
         now: datetime, quiet_hours: tuple[int, int] | None, grace_s: int, tz: tzinfo | None,
         hashes: Mapping[str, str]) -> dict[str, Any]:
    """The Schedule view of one instance. ``running`` is its ``GET /v1/schedule`` answer (``None`` when it couldn't be
    read — ``error`` says why; its scheduler off is a 404, ``served: false``); ``state`` its ``schedule.state``, read
    when the server can't be; ``settings`` the four scheduler settings as the settings view gives them."""
    authored_names = [_name(r) for r in authored]
    override_names = [_name(r) for r in overrides if _name(r)]
    served = isinstance(running, Mapping)
    # The scheduler off: the server answers it isn't served (its 404), or — unreachable — its settings say so. Then
    # nothing fires and nothing is missed (v5.5 review #7: every row was listed as missed, each a paid Run now away).
    enabled = next((s.get("value") for s in settings if s.get("key") == "scheduler.enabled"), None)
    scheduler_off = not served and (error is None or enabled is False)
    by_name = {str(e.get("name")): e for e in (running or {}).get("entries", []) if isinstance(e, Mapping)
               and e.get("name")} if served else {}
    rows = []
    for row in sc.merge_rows(authored, overrides):
        name = _name(row)
        entry = entry_of(row)
        fired = state.get(entry.id) if entry is not None and not served else None
        rows.append(row_view(row, mark_=mark(name, authored_names, override_names), running=by_name.get(name),
                             served=served, state_fired=fired, lines=list(lines.get(name or "", [])), now=now,
                             quiet_hours=quiet_hours, grace_s=grace_s, tz=tz, scheduler_off=scheduler_off))
    upcoming = []
    for r in rows:
        if not r["enabled"] or r["problems"]:
            continue
        at = r["next_due"] or (r["next"][0] if r["next"] else None)
        if at:
            upcoming.append({"name": r["name"], "at": at, "words": r["words"]})
    upcoming.sort(key=lambda u: u["at"])
    missed = [{"name": r["name"], "at": r["missed"]} for r in rows if r["missed"]]
    return {
        "instance": instance, "reachable": served or error is None, "served": served, "error": error,
        "now": _minute(now, tz), "quiet_hours": list(quiet_hours) if quiet_hours else None,
        "day_cap": (running or {}).get("day_cap") if served else None,
        "fired_today": (running or {}).get("fired_today") if served else None,
        "rows": rows, "next_up": upcoming[:NEXT_UP], "missed": missed, "settings": settings,
        "directives": directives(), "placeholders": placeholders(), "kinds": list(FORM_KINDS),
        "hashes": dict(hashes),
    }


def settings_items(settings_view: Mapping) -> list[dict]:
    """The four scheduler settings, as ``admin.edit.view`` describes them, in their order."""
    items = {s["key"]: s for g in settings_view.get("groups", []) for s in g.get("settings", [])}
    return [items[k] for k in SETTINGS_KEYS if k in items]


def preview(row: Mapping, problems: list[str], *, last_fired: datetime | None, now: datetime,
            quiet_hours: tuple[int, int] | None, tz: tzinfo | None) -> dict[str, Any]:
    """What the form's row would do: its problems, its trigger in words, its next five firings (no write)."""
    entry = None if problems else entry_of(row)
    return {"ok": not problems and entry is not None, "problems": problems,
            "words": sc.trigger_words(entry.trigger) if entry else None,
            "next": [_minute(w, tz) for w in sc.next_firings(now, last_fired, entry.trigger, n=NEXT_N,
                                                             quiet_hours=quiet_hours, tz=tz)] if entry else [],
            "row": dict(row)}


# --- run now -----------------------------------------------------------------------------------------------------


def run_line(row: Mapping, *, authored: Path | None = None) -> str:
    """The line the scheduler would fire for ``row`` (``scheduled_text``: a seeds row picks one of its lines); a shown
    row in its open ``%name!`` form, so its thought reaches the chat as the scheduler's would. ``""`` when there is
    nothing to fire (an empty seeds file). ``authored`` (v5.6) — the instance's own copies of her texts."""
    entry = entry_of(row)
    if entry is None:
        return ""
    line = scheduled_text(entry, {}, authored=authored)
    if line and entry.show:
        line = _OPEN.sub(lambda m: f"%{m.group(1)}!", line, count=1)
    return line
