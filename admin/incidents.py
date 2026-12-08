"""v5.2 (LUMI-346): incidents — when an instance went red, for how long, which checks, what happened inside.

**The builder** (:func:`step`, pure) is stepped once per health run per instance. An incident opens at the
instance's first red check and ends at the first run with none red. It stays *pending* for :data:`REOPEN` after that
end: a red inside that window reopens the same incident (a flap, counted), so a flapping check is one incident; once
the window passes with no red, the incident is closed for good. An incident records its id (``<instance>-<start>``),
its start and end, the checks that were red (in the order they went red), the first red detail (redacted by the
caller), each check's red and amber spans inside it (for the timeline lanes), the flap count and its events
(``alert`` events — each failing / recovered message the v2.11 alert sent or held; v5.2's container events are joined
by the reader).

**The store** (:class:`Incidents`) keeps the closed ones in ``incidents.jsonl`` (one line each, :data:`KEEP` = 400
days) and the open (or pending) one per instance in ``incidents-open.json``, rewritten whenever it changes, so a panel
restart in the middle of an incident continues it. A gap longer than :data:`GAP` between two runs (the panel was down
longer than a restart takes) closes it at the last red minute it saw.

Nothing here writes outside the panel's own folder.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger("lumi.admin.incidents")

CLOSED_FILE = "incidents.jsonl"
OPEN_FILE = "incidents-open.json"
REOPEN = timedelta(minutes=5)
GAP = timedelta(minutes=10)
KEEP = timedelta(days=400)
DETAIL_MAX = 300
MARKED = ("red", "amber")


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def _when(ts: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.astimezone()


@dataclass
class Incident:
    """One incident of one instance (see the module doc). Times are ISO strings; ``end`` is ``None`` while ongoing."""

    id: str
    instance: str
    start: str
    end: str | None = None
    checks: list[str] = field(default_factory=list)
    first_detail: str = ""
    spans: dict[str, list[list]] = field(default_factory=dict)  # check → [[start, end | None, status], …]
    flaps: int = 0
    events: list[dict] = field(default_factory=list)
    last_run: str = ""
    last_red: str = ""

    @property
    def ongoing(self) -> bool:
        return self.end is None

    def duration_s(self, now: datetime | None = None) -> int | None:
        start = _when(self.start)
        end = _when(self.end) if self.end else now
        if start is None or end is None:
            return None
        return max(0, int((end - start).total_seconds()))

    def public(self, now: datetime | None = None, *, events: Iterable[dict] = ()) -> dict[str, Any]:
        """The incident as the API gives it: its fields (no internal stamps), its duration and its events (its own
        alerts plus ``events``, the container events the reader joins), sorted by time."""
        out = {k: v for k, v in asdict(self).items() if k not in ("last_run", "last_red")}
        out["duration_s"] = self.duration_s(now)
        out["events"] = sorted([*self.events, *events], key=lambda e: str(e.get("ts", "")))
        out["alerts"] = sum(1 for e in out["events"] if e.get("kind") == "alert")
        return out

    @classmethod
    def from_dict(cls, data: dict) -> Incident | None:
        try:
            return cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})
        except TypeError:
            return None


def incident_id(instance: str, when: datetime) -> str:
    return f"{instance}-{when.strftime('%Y%m%d-%H%M%S')}"


def _close_spans(inc: Incident, when: str) -> None:
    for spans in inc.spans.values():
        if spans and spans[-1][1] is None:
            spans[-1][1] = when


def _mark(inc: Incident, statuses: dict[str, str], when: str) -> None:
    """Extend or start each check's red / amber span; end the spans whose status changed."""
    for name, status in statuses.items():
        spans = inc.spans.get(name)
        last = spans[-1] if spans else None
        if status in MARKED:
            if last is not None and last[1] is None and last[2] == status:
                continue
            if last is not None and last[1] is None:
                last[1] = when
            inc.spans.setdefault(name, []).append([when, None, status])
        elif last is not None and last[1] is None:
            last[1] = when


def step(current: Incident | None, instance: str, when: datetime, results: dict[str, tuple[str, str]],
         ) -> tuple[Incident | None, Incident | None]:
    """One run of one instance → ``(the open or pending incident, an incident closed for good now)``.

    ``results`` maps each check to ``(status, detail)``; the details are already redacted. Pure but for the
    incident it mutates (the caller's own copy)."""
    stamp = _iso(when)
    red = [name for name, (status, _detail) in results.items() if status == "red"]
    closed: Incident | None = None
    if current is not None and current.last_run:
        last = _when(current.last_run)
        if last is not None and when - last > GAP:  # the panel was down: end it where it was last seen red
            if current.end is None:
                current.end = current.last_red or current.last_run
                _close_spans(current, current.end)
            closed, current = current, None
    if current is None:
        if not red:
            return None, closed
        first = red[0]
        current = Incident(id=incident_id(instance, when), instance=instance, start=stamp,
                           first_detail=(results[first][1] or "")[:DETAIL_MAX])
    elif current.end is not None:  # pending
        if red:
            current.end = None
            current.flaps += 1
        elif when - (_when(current.end) or when) >= REOPEN:
            current.last_run = stamp
            return None, current  # closed for good
        else:
            current.last_run = stamp
            return current, closed
    for name in red:
        if name not in current.checks:
            current.checks.append(name)
    current.last_run = stamp
    if red:
        current.last_red = stamp
        _mark(current, {name: status for name, (status, _d) in results.items()}, stamp)
    else:
        current.end = stamp
        _close_spans(current, stamp)
    return current, closed


# --- the store -------------------------------------------------------------------------------------------------------


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Incidents:
    """The closed incidents (``incidents.jsonl``, 400 days) and the open one per instance (``incidents-open.json``).
    :meth:`observe` is called once per run per instance; it never raises."""

    def __init__(self, home: Path, *, clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 events: Callable[[str, datetime, datetime], list[dict]] | None = None) -> None:
        self.home = Path(home)
        self.clock = clock
        self.events = events  # (instance, start, end) → the container events inside it (LUMI-347)
        self.open: dict[str, Incident] = {}
        try:
            data = json.loads((self.home / OPEN_FILE).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        for name, raw in (data.items() if isinstance(data, dict) else []):
            inc = Incident.from_dict(raw) if isinstance(raw, dict) else None
            if inc is not None:
                self.open[name] = inc

    @property
    def closed_path(self) -> Path:
        return self.home / CLOSED_FILE

    def observe(self, instance: str, when: datetime, results: dict[str, tuple[str, str]]) -> Incident | None:
        """Step the instance's incident with one run; the incident closed for good by it, if any."""
        try:
            before = self.open.get(instance)
            snapshot = json.dumps(asdict(before), sort_keys=True) if before is not None else None
            current, closed = step(before, instance, when, results)
            if closed is not None:
                self._append(closed, when)
            if current is None:
                self.open.pop(instance, None)
            else:
                self.open[instance] = current
            after = json.dumps(asdict(current), sort_keys=True) if current is not None else None
            if after != snapshot:
                self._save_open()
            return closed
        except Exception:  # noqa: BLE001 — an incident problem never stops the checks
            log.warning("the incident of %s failed to update", instance, exc_info=True)
            return None

    def record_alert(self, event: dict) -> bool:
        """Put one alert event (``{ts, instance, what, sent, why}``) on the instance's open or pending incident."""
        inc = self.open.get(str(event.get("instance")))
        if inc is None:
            return False
        inc.events.append({"kind": "alert", **event})
        self._save_open()
        return True

    def _save_open(self) -> None:
        try:
            _write_atomic(self.home / OPEN_FILE,
                          json.dumps({k: asdict(v) for k, v in self.open.items()}, ensure_ascii=False) + "\n")
        except OSError:
            log.warning("the open incidents could not be saved")

    def _append(self, inc: Incident, now: datetime) -> None:
        floor = now - KEEP
        rows = [r for r in self._closed() if (_when(r.get("end") or r.get("start")) or now) >= floor]
        rows.append(asdict(inc))
        _write_atomic(self.closed_path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))

    def _closed(self) -> list[dict]:
        try:
            lines = self.closed_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                out.append(row)
        return out

    # --- reading ----------------------------------------------------------------------------------------------------
    def all(self) -> list[Incident]:
        """Every kept incident, the open ones first, then the newest first."""
        closed = [i for r in self._closed() if (i := Incident.from_dict(r)) is not None]
        opened = list(self.open.values())
        return sorted(opened, key=lambda i: i.start, reverse=True) + \
            sorted(closed, key=lambda i: i.start, reverse=True)

    def _joined(self, inc: Incident) -> list[dict]:
        if self.events is None:
            return []
        start, end = _when(inc.start), _when(inc.end) if inc.end else self.clock()
        if start is None or end is None:
            return []
        try:
            return self.events(inc.instance, start, end)
        except Exception:  # noqa: BLE001 — the container events are a join, never a failure of the list
            return []

    def listing(self, *, instance: str | None, days: int, now: datetime) -> list[dict]:
        """The list rows over ``days``: id, instance, start, end, duration, the red checks, the first detail and the
        count of alerts (no spans, no events)."""
        floor = now - timedelta(days=days)
        out = []
        for inc in self.all():
            if instance and inc.instance != instance:
                continue
            if not inc.ongoing and (_when(inc.end) or now) < floor:
                continue
            full = inc.public(now, events=self._joined(inc))
            out.append({k: full[k] for k in ("id", "instance", "start", "end", "duration_s", "checks", "first_detail",
                                              "alerts", "flaps")}
                       | {"ongoing": inc.ongoing, "events": len(full["events"])})
        return out

    def get(self, incident_id: str, now: datetime) -> dict | None:
        inc = next((i for i in self.all() if i.id == incident_id), None)
        return inc.public(now, events=self._joined(inc)) | {"ongoing": inc.ongoing} if inc is not None else None


# --- the last day's events (the Overview's "Last 24 hours") ------------------------------------------------------------

FEED_CONTAINER = ("die", "restart")  # a start or a health change follows one of these; the feed names the cause
FEED_MAX = 200
# v5.4 (LUMI-360): the audit entries the feed tells — the deploy agent's steps, an instance's files written by the panel
# (done) or changed outside it, a container started / stopped outside the panel (a restart, or a start after a crash,
# is already a container row)
FEED_AGENT = ("deploy", "rollback", "confirm")
FEED_PANEL = ("settings", "secret set", "secret clear", "section", "rollback", "promote")  # admin/app.py write()
FEED_DOCKER = ("start", "stop")
FEED_KEYS = 8  # the most keys one change row names (then "and N more")


def _result_word(result: Any) -> str:
    return str(result or "").split(":", 1)[0].split(";", 1)[0].strip()


def _audit_row(e: dict) -> dict | None:
    """One audit entry as a feed row, or ``None`` when the feed doesn't tell it. Keys only — never a value."""
    source, action = e.get("source") or "panel", e.get("action")
    word, changes = _result_word(e.get("result")), e.get("changes") or {}
    if not isinstance(changes, dict):
        changes = {}
    base = {"ts": e.get("ts"), "instance": e.get("instance"), "source": source, "what": action}
    if source == "agent" and action in FEED_AGENT:
        return base | {"kind": "deploy", "target": e.get("target"), "tag": changes.get("tag"),
                       "from": changes.get("from"), "result": word,
                       "detail": None if word == "done" else str(e.get("result") or "")[:200]}
    if (source == "panel" and action in FEED_PANEL and word == "done") or source == "outside":
        keys = [str(k) for k in changes]
        return base | {"kind": "change", "target": e.get("target"), "keys": keys[:FEED_KEYS],
                       "more": max(0, len(keys) - FEED_KEYS), "result": word}
    if source == "docker" and action in FEED_DOCKER and "after_exit" not in changes:
        return base | {"kind": "change", "service": e.get("target"), "exit_code": changes.get("exit_code"),
                       "result": word}
    return None


def feed(incidents: Iterable[Incident], container_events: Iterable[dict], *, since: datetime, now: datetime,
         limit: int = FEED_MAX, audit_entries: Iterable[dict] = ()) -> list[dict]:
    """The events between ``since`` and ``now``, newest first, each with its instance: one row per incident that
    opened or closed in the window (or is still open), each container death (the exit code, an OOM kill named) and
    restart, and each alert its incident sent or held; v5.4 — each deploy of the deploy agent (a ``deploy`` row: its
    step, tag, result) and each change of an instance (a ``change`` row: its files' keys written in the panel or
    outside it, a container started / stopped outside the panel). Pure."""

    def inside(ts: Any) -> bool:
        when = _when(ts)
        return when is not None and since <= when <= now

    out: list[dict] = []
    for inc in incidents:
        if inside(inc.start) or (inc.end and inside(inc.end)) or inc.ongoing:
            out.append({"ts": inc.start if inside(inc.start) or not inc.end else inc.end, "instance": inc.instance,
                        "kind": "incident", "what": "ongoing" if inc.ongoing else "recovered", "id": inc.id,
                        "checks": list(inc.checks), "detail": inc.first_detail, "duration_s": inc.duration_s(now)})
        for e in inc.events:
            if e.get("kind") == "alert" and inside(e.get("ts")):
                out.append({"ts": e["ts"], "instance": inc.instance, "kind": "alert", "what": e.get("what"),
                            "sent": e.get("sent") is True, "why": e.get("why"), "id": inc.id})
    for e in container_events:
        if e.get("what") in FEED_CONTAINER and inside(e.get("ts")):
            out.append({"ts": e["ts"], "instance": e.get("group"), "kind": "container", "what": e["what"],
                        "service": e.get("service"), "exit_code": e.get("exit_code"), "oom": e.get("oom") is True,
                        "count": e.get("count")})
    for e in audit_entries:
        if inside(e.get("ts")) and (row := _audit_row(e)) is not None:
            out.append(row)
    out.sort(key=lambda r: _when(r["ts"]) or now, reverse=True)
    return out[:limit]
