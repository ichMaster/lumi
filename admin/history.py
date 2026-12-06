"""v5.2 (LUMI-346): the health history — the minute rows kept 48 hours, an hourly rollup per check kept 90 days,
uptime and the 48-cell strip.

Every health run appends one **minute row** per instance to ``health.jsonl`` in the panel's folder (the v2.10 row
``{ts, instance, checks, details}``; v5.2's probe rows ``{ts, instance, probe}`` share the file and are skipped
here). The rows are kept by time: older than :data:`MINUTE_KEEP` they are dropped by a rewrite at most once an hour
(:meth:`HealthStore.maintain`), which replaces the v2.10 rotation at 5 MB — the rotated ``health.jsonl.1`` is read once
and folded back.

Each closed hour is rolled up into ``health-hourly.jsonl``, one row per instance and hour::

    {hour, instance, minutes, red, checks: {<check>: {green, amber, red, off}}}

``hour`` is the hour's start in UTC (an hour is the same span whatever the local clock does), ``minutes`` the runs
in it and ``red`` the runs with any red check. An hour is closed once, at the first run after its end, and
``health-state.json`` keeps the last closed hour per instance; the rows of an hour written again replace the old ones
(the v5.1 review #3 rule), and rows older than :data:`HOURLY_KEEP` are dropped. The first run rolls up every hour the
minute files already hold.

**Uptime** is the share of ``green`` + ``amber`` minutes of a check among its minutes with data (``off`` and missing
minutes excluded); an instance's is the share of its minutes with no red check. **The strip** splits a range into 48
cells, each the worst state it covers (red > amber > green > off), ``None`` when it covers no data. 24 hours read the
minute rows; 7 and 30 days the hourly rows, plus the minute rows of the hours not closed yet.

Nothing here writes outside the panel's own folder, and nothing reads a data root.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger("lumi.admin.history")

MINUTE_FILE = "health.jsonl"
HOURLY_FILE = "health-hourly.jsonl"
STATE_FILE = "health-state.json"
MINUTE_KEEP = timedelta(hours=48)
HOURLY_KEEP = timedelta(days=90)
PRUNE_EVERY = timedelta(hours=1)
CELLS = 48
RECENT = 60  # the minutes of a check the page reads for "since when" (what the v2.10 history gave)
STATES = ("green", "amber", "red", "off")
_WORST = {"red": 3, "amber": 2, "green": 1, "off": 0}
RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}


@dataclass(frozen=True)
class Minute:
    """One run's statuses for one instance."""

    when: datetime
    instance: str
    checks: dict[str, str]


def _when(ts: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.astimezone()


def hour_of(when: datetime) -> datetime:
    """The start of ``when``'s hour, in UTC."""
    return when.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _minute(row: dict) -> Minute | None:
    checks = row.get("checks")
    when = _when(row.get("ts"))
    if when is None or not isinstance(checks, dict) or not isinstance(row.get("instance"), str):
        return None
    return Minute(when, row["instance"], {str(k): str(v) for k, v in checks.items()})


def _read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _parse(line: str) -> dict | None:
    try:
        row = json.loads(line)
    except (json.JSONDecodeError, ValueError):
        return None
    return row if isinstance(row, dict) else None


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# --- the pure figures ----------------------------------------------------------------------------------------------


def worst(states: Iterable[str]) -> str | None:
    """The worst of the states (red > amber > green > off); ``None`` for none."""
    best: str | None = None
    for s in states:
        if s in _WORST and (best is None or _WORST[s] > _WORST[best]):
            best = s
    return best


def ratio(up: int, total: int) -> float | None:
    return round(up / total, 6) if total else None


def check_uptime(counts: dict[str, int]) -> float | None:
    """A check's uptime from its minutes per state: green + amber among green + amber + red (``off`` excluded)."""
    up = counts.get("green", 0) + counts.get("amber", 0)
    return ratio(up, up + counts.get("red", 0))


def hourly_rows(minutes: Iterable[Minute]) -> list[dict]:
    """The hourly rollup rows of these minutes: one per instance and hour (see the module doc)."""
    rows: dict[tuple[str, datetime], dict] = {}
    for m in minutes:
        key = (m.instance, hour_of(m.when))
        row = rows.setdefault(key, {"hour": key[1].isoformat(), "instance": m.instance, "minutes": 0, "red": 0,
                                    "checks": {}})
        row["minutes"] += 1
        if any(s == "red" for s in m.checks.values()):
            row["red"] += 1
        for name, status in m.checks.items():
            if status in STATES:
                counts = row["checks"].setdefault(name, {})
                counts[status] = counts.get(status, 0) + 1
    return [rows[k] for k in sorted(rows, key=lambda k: (k[1], k[0]))]


@dataclass
class Window:
    """What a range covers for one instance: the closed hours' rows and the minutes after the last closed hour."""

    start: datetime
    end: datetime
    hours: list[dict]
    minutes: list[Minute]


def counts_of(window: Window) -> tuple[dict[str, dict[str, int]], int, int]:
    """``(per check {state: minutes}, the instance's minutes, its red minutes)`` over a window."""
    per: dict[str, dict[str, int]] = {}
    minutes = red = 0
    for row in window.hours:
        minutes += int(row.get("minutes") or 0)
        red += int(row.get("red") or 0)
        for name, counts in (row.get("checks") or {}).items():
            mine = per.setdefault(name, {})
            for s, n in counts.items():
                mine[s] = mine.get(s, 0) + int(n)
    for m in window.minutes:
        minutes += 1
        if any(s == "red" for s in m.checks.values()):
            red += 1
        for name, status in m.checks.items():
            mine = per.setdefault(name, {})
            mine[status] = mine.get(status, 0) + 1
    return per, minutes, red


def strip(window: Window, cells: int = CELLS) -> dict[str, list[str | None]]:
    """Per check, ``cells`` cells over the window, each the worst state it covers (``None`` when none). An hourly row
    lands in the cell its hour starts in."""
    width = (window.end - window.start) / cells
    out: dict[str, list[str | None]] = {}

    def put(name: str, when: datetime, status: str) -> None:
        i = int((when - window.start) / width)
        if not 0 <= i < cells or status not in _WORST:
            return
        row = out.setdefault(name, [None] * cells)
        if row[i] is None or _WORST[status] > _WORST[row[i]]:
            row[i] = status

    for row in window.hours:
        when = _when(row.get("hour"))
        if when is None:
            continue
        for name, counts in (row.get("checks") or {}).items():
            state = worst(s for s, n in counts.items() if n)
            if state is not None:
                put(name, when, state)
    for m in window.minutes:
        for name, status in m.checks.items():
            put(name, m.when, status)
    return out


# --- the store -------------------------------------------------------------------------------------------------------


class HealthStore:
    """The minute rows (48 h, in memory and in ``health.jsonl``) and the hourly rollups (90 days, in memory and in
    ``health-hourly.jsonl``) of every instance. :meth:`maintain` runs after each health run and never raises."""

    def __init__(self, path: Path, *, clock: Callable[[], datetime] = lambda: datetime.now().astimezone()) -> None:
        self.path = Path(path)
        self.home = self.path.parent
        self.clock = clock
        self.rotated = self.path.with_name(self.path.name + ".1")  # v2.10's rotation, folded back once
        self.minutes: list[Minute] = []
        self.probes: dict[str, dict] = {}  # v5.2 (LUMI-348): each instance's last probe row {ts, ok, model, ms, error}
        for line in _read_lines(self.rotated) + _read_lines(self.path):
            row = _parse(line)
            m = _minute(row) if row is not None else None
            if m is not None:
                self.minutes.append(m)
            elif row is not None:
                self._note_probe(row)
        self.minutes.sort(key=lambda m: m.when)
        self.hours: list[dict] = [r for line in _read_lines(self.home / HOURLY_FILE)
                                  if (r := _parse(line)) is not None and _when(r.get("hour")) is not None]
        self._last_prune: datetime | None = None

    # --- writing ----------------------------------------------------------------------------------------------------
    def add(self, row: dict) -> None:
        """Append one row (a minute row or a probe row) to ``health.jsonl``; a minute row joins the memory too."""
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass  # the history is best-effort; the checks still show
        m = _minute(row)
        if m is not None:
            self.minutes.append(m)
        else:
            self._note_probe(row)

    def _note_probe(self, row: dict) -> None:
        probe = row.get("probe")
        if isinstance(probe, dict) and isinstance(row.get("instance"), str):
            self.probes[row["instance"]] = {"ts": row.get("ts"),
                                            **{k: probe.get(k) for k in ("ok", "model", "ms", "error")}}

    def closed_through(self) -> dict[str, str]:
        try:
            data = json.loads((self.home / STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) \
            else {}

    def maintain(self, now: datetime | None = None) -> None:
        """Close the finished hours, then (at most once an hour) drop the minute rows past 48 hours. Never raises."""
        now = now or self.clock()
        try:
            self.close_hours(now)
        except Exception:  # noqa: BLE001 — a rollup problem never stops the health loop
            log.warning("the hourly health rollup failed", exc_info=True)
        if self._last_prune is None or now - self._last_prune >= PRUNE_EVERY:
            try:
                self.prune(now)
                self._last_prune = now
            except Exception:  # noqa: BLE001 — as above
                log.warning("pruning the health history failed", exc_info=True)

    def close_hours(self, now: datetime) -> int:
        """Roll up every finished hour not closed yet, per instance; the number of hourly rows written."""
        current = hour_of(now)
        state = self.closed_through()
        fresh: list[Minute] = []
        for m in self.minutes:
            h = hour_of(m.when)
            last = _when(state.get(m.instance))
            if h < current and (last is None or h > last):
                fresh.append(m)
        floor = (now - HOURLY_KEEP).astimezone(UTC)
        rows = [r for r in hourly_rows(fresh) if (_when(r["hour"]) or floor) >= floor]
        if not rows:
            return 0
        written = {(r["instance"], r["hour"]) for r in rows}
        kept = [r for r in self.hours if (r.get("instance"), r.get("hour")) not in written
                and (_when(r.get("hour")) or floor) >= floor]
        self.hours = sorted(kept + rows, key=lambda r: (str(r.get("hour")), str(r.get("instance"))))
        _write_atomic(self.home / HOURLY_FILE, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.hours))
        for r in rows:
            if r["hour"] > state.get(r["instance"], ""):
                state[r["instance"]] = r["hour"]
        _write_atomic(self.home / STATE_FILE, json.dumps(state, sort_keys=True) + "\n")
        return len(rows)

    def prune(self, now: datetime) -> None:
        """Keep the minute rows of the last 48 hours (the probe rows too), in memory and in ``health.jsonl`` (the
        rotated ``.1`` folded in and removed); hourly rows past 90 days are dropped by the next close."""
        cutoff = now - MINUTE_KEEP
        self.minutes = [m for m in self.minutes if m.when >= cutoff]
        lines = _read_lines(self.rotated) + _read_lines(self.path)
        kept = [line for line in lines if (row := _parse(line)) is not None
                and (w := _when(row.get("ts"))) is not None and w >= cutoff]
        if len(kept) != len(lines) or self.rotated.exists():
            _write_atomic(self.path, "".join(line + "\n" for line in kept))
            self.rotated.unlink(missing_ok=True)
        floor = (now - HOURLY_KEEP).astimezone(UTC)
        hours = [r for r in self.hours if (_when(r.get("hour")) or floor) >= floor]
        if len(hours) != len(self.hours):
            self.hours = hours
            _write_atomic(self.home / HOURLY_FILE, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in hours))

    # --- reading ----------------------------------------------------------------------------------------------------
    def window(self, instance: str, span: timedelta, now: datetime) -> Window:
        """What ``span`` back from ``now`` covers for ``instance``: 24 hours or less from the minutes alone; longer
        from the closed hours plus the minutes after the last closed one."""
        start = now - span
        if span <= timedelta(hours=24):
            return Window(start, now, [], [m for m in self.minutes if m.instance == instance and start <= m.when <= now])
        closed = [w for r in self.hours if r.get("instance") == instance and (w := _when(r.get("hour"))) is not None]
        stated = _when(self.closed_through().get(instance))
        last = max([*closed, *([stated] if stated is not None else [])], default=None)
        boundary = last + timedelta(hours=1) if last is not None else start
        hours = [r for r in self.hours if r.get("instance") == instance
                 and (w := _when(r.get("hour"))) is not None and start <= w and (last is None or w <= last)]
        minutes = [m for m in self.minutes if m.instance == instance and max(start, boundary) <= m.when <= now]
        return Window(start, now, hours, minutes)

    def recent(self, instance: str, check: str, n: int = RECENT) -> list[tuple[str, str]]:
        """The last ``n`` minutes of one check, ``(ts, status)``, oldest first."""
        out: list[tuple[str, str]] = []
        for m in reversed(self.minutes):
            if m.instance != instance or check not in m.checks:
                continue
            out.append((m.when.isoformat(timespec="seconds"), m.checks[check]))
            if len(out) >= n:
                break
        return out[::-1]

    def uptime(self, instance: str, span: timedelta, now: datetime) -> dict[str, Any]:
        """``{instance: ratio, checks: {name: ratio}}`` over ``span`` (``None`` where there is no data)."""
        per, minutes, red = counts_of(self.window(instance, span, now))
        return {"instance": ratio(minutes - red, minutes), "checks": {n: check_uptime(c) for n, c in per.items()}}
