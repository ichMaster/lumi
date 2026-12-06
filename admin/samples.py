"""v5.2 (LUMI-347): the containers and the box, sampled every minute — their figures, their stores, their events.

After each health run :meth:`Samples.run` takes one sample of every container (``ContainerRunner.sample``: the
reduced inspect and one stats sample, GET only) and of the host, and turns them into **minute records**:

* a container — ``{ts, group, service, state, health, cpu, mem, limit, rx, tx, rd, wr, restarts, exit_code, oom,
  image}``: ``cpu`` is the CPU % over the minute, from the deltas against the previous sample (``Δcontainer / Δsystem
  × online CPUs × 100``; the first sample has none); ``rx`` … ``wr`` the bytes since the previous sample (a counter
  that went down — the container restarted — counts again from zero, never a negative figure);
* the host (``group: "host"``) — ``{ts, group, load, mem, mem_total, disk_free, disk_total, running, total}``.

They are kept 48 hours (``containers/minutes.jsonl``) and rolled up per closed UTC hour for 90 days
(``containers/hourly.jsonl``: a container's CPU p5 / median / p95, its memory peak and limit, its I/O sums; the host's
load median and peak, memory peak, the least disk free, the fewest running), each hour closed once
(``containers/state.json``).

**Container events** come from two successive samples of one container: ``die`` at its ``FinishedAt`` (the exit code,
an OOM kill named), ``start`` at its ``StartedAt``, ``restart`` when its restart count rises, ``health`` when its
health status changes. They are kept 400 days (``container-events.jsonl``) and joined into the incidents of their
instance (± 2 minutes; the panel's own container belongs to no instance).

Nothing here writes outside the panel's own folder, and nothing sends a request to Docker but the runner's GETs.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from admin import readers as rd
from admin.containers import PANEL_GROUP, PANEL_SERVICE, SERVICES, ContainerRunner

log = logging.getLogger("lumi.admin.samples")

DIR = "containers"
MINUTES_FILE = "minutes.jsonl"
HOURLY_FILE = "hourly.jsonl"
STATE_FILE = "state.json"
EVENTS_FILE = "container-events.jsonl"
HOST = "host"
MINUTE_KEEP = timedelta(hours=48)
HOURLY_KEEP = timedelta(days=90)
EVENT_KEEP = timedelta(days=400)
PRUNE_EVERY = timedelta(hours=1)
JOIN = timedelta(minutes=2)
SPARK_POINTS = 48
RANGES = {"24h": (timedelta(hours=24), timedelta(minutes=15)), "7d": (timedelta(days=7), timedelta(hours=1))}
COUNTERS = (("rx", "net_rx"), ("tx", "net_tx"), ("rd", "blk_read"), ("wr", "blk_write"))


def _when(ts: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.astimezone()


def hour_of(when: datetime) -> datetime:
    return when.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _q(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, round(q * (len(ordered) - 1))))
    return ordered[k]


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


# --- the pure figures --------------------------------------------------------------------------------------------------


def cpu_percent(prev: dict | None, cur: dict) -> float | None:
    """The CPU % over the minute between two samples; ``None`` for the first one, a reset or no system delta."""
    if not prev:
        return None
    c0, c1 = _num(prev.get("cpu_total")), _num(cur.get("cpu_total"))
    s0, s1 = _num(prev.get("cpu_system")), _num(cur.get("cpu_system"))
    online = _num(cur.get("cpu_online")) or 1.0
    if None in (c0, c1, s0, s1) or s1 <= s0 or c1 < c0:
        return None
    return round((c1 - c0) / (s1 - s0) * online * 100, 2)


def delta(prev: dict | None, cur: dict, key: str) -> int | None:
    """The bytes of a counter since the previous sample; a counter that went down starts again (its value now)."""
    now = _num(cur.get(key))
    if now is None:
        return None
    before = _num((prev or {}).get(key))
    if before is None:
        return None
    return int(now - before) if now >= before else int(now)


def container_minute(when: datetime, group: str, service: str, prev: dict | None, cur: dict) -> dict:
    """One container's minute record from its sample and the previous one (see the module doc)."""
    row = {"ts": when.isoformat(timespec="seconds"), "group": group, "service": service,
           "state": cur.get("state"), "health": cur.get("health"), "cpu": cpu_percent(prev, cur),
           "mem": cur.get("mem_used"), "limit": cur.get("mem_limit"), "restarts": cur.get("restart_count"),
           "exit_code": cur.get("exit_code"), "oom": bool(cur.get("oom_killed")), "image": cur.get("image")}
    for short, key in COUNTERS:
        row[short] = delta(prev, cur, key)
    return row


def events_between(group: str, service: str, prev: dict | None, cur: dict, when: datetime) -> list[dict]:
    """The container events two successive samples show (none for the first sample, or an unknown state)."""
    if not prev or cur.get("state") in (None, "unknown", "missing") or prev.get("state") in ("unknown", "missing"):
        return []
    base = {"kind": "container", "group": group, "service": service}
    out = []
    if cur.get("finished_at") and cur.get("finished_at") != prev.get("finished_at"):
        out.append(base | {"ts": cur["finished_at"], "what": "die", "exit_code": cur.get("exit_code"),
                           "oom": bool(cur.get("oom_killed"))})
    if cur.get("started_at") and cur.get("started_at") != prev.get("started_at"):
        out.append(base | {"ts": cur["started_at"], "what": "start"})
    r0, r1 = prev.get("restart_count"), cur.get("restart_count")
    if isinstance(r0, int) and isinstance(r1, int) and r1 > r0:
        out.append(base | {"ts": cur.get("started_at") or when.isoformat(timespec="seconds"), "what": "restart",
                           "count": r1})
    if cur.get("health") and cur.get("health") != prev.get("health"):
        out.append(base | {"ts": when.isoformat(timespec="seconds"), "what": "health", "status": cur["health"]})
    return out


def host_minute(when: datetime, box: dict, running: int, total: int) -> dict:
    mem = box.get("memory") or {}
    used = mem["total"] - mem["available"] if mem.get("total") is not None and mem.get("available") is not None \
        else None
    disks = list((box.get("disks") or {}).values())
    disk = disks[0] if disks else {}
    return {"ts": when.isoformat(timespec="seconds"), "group": HOST, "load": box.get("load"), "mem": used,
            "mem_total": mem.get("total"), "disk_free": disk.get("free"), "disk_total": disk.get("total"),
            "running": running, "total": total}


def hourly_rows(minutes: Iterable[dict]) -> list[dict]:
    """The hourly rollup of minute records: one row per container (or the host) and UTC hour."""
    groups: dict[tuple, list[dict]] = {}
    for m in minutes:
        when = _when(m.get("ts"))
        if when is None:
            continue
        groups.setdefault((hour_of(when), m.get("group"), m.get("service")), []).append(m)
    out = []
    for (hour, group, service), rows in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]),
                                                                              str(kv[0][2]))):
        if group == HOST:
            loads = [r["load"][0] for r in rows if isinstance(r.get("load"), list) and r["load"]]
            out.append({"hour": hour.isoformat(), "group": HOST, "samples": len(rows),
                        "load": [_q(loads, 0.5), max(loads)] if loads else None,
                        "mem": max((r["mem"] for r in rows if r.get("mem") is not None), default=None),
                        "mem_total": rows[-1].get("mem_total"),
                        "disk_free": min((r["disk_free"] for r in rows if r.get("disk_free") is not None),
                                         default=None),
                        "disk_total": rows[-1].get("disk_total"),
                        "running": min((r["running"] for r in rows if r.get("running") is not None), default=None),
                        "total": rows[-1].get("total")})
            continue
        cpus = [r["cpu"] for r in rows if r.get("cpu") is not None]
        row = {"hour": hour.isoformat(), "group": group, "service": service, "samples": len(rows),
               "cpu": [_q(cpus, 0.05), _q(cpus, 0.5), _q(cpus, 0.95)] if cpus else None,
               "mem": max((r["mem"] for r in rows if r.get("mem") is not None), default=None),
               "limit": next((r["limit"] for r in reversed(rows) if r.get("limit") is not None), None)}
        for short, _key in COUNTERS:
            values = [r[short] for r in rows if r.get(short) is not None]
            row[short] = sum(values) if values else None
        out.append(row)
    return out


def bucket(rows: list[dict], *, host: bool = False) -> dict | None:
    """One chart point from the minute records inside it (``None`` when there are none — a gap)."""
    if not rows:
        return None
    if host:
        loads = [r["load"][0] for r in rows if isinstance(r.get("load"), list) and r["load"]]
        return {"load": _q(loads, 0.5), "load_max": max(loads) if loads else None,
                "mem": max((r["mem"] for r in rows if r.get("mem") is not None), default=None),
                "mem_total": rows[-1].get("mem_total"),
                "disk_free": min((r["disk_free"] for r in rows if r.get("disk_free") is not None), default=None),
                "disk_total": rows[-1].get("disk_total"),
                "running": min((r["running"] for r in rows if r.get("running") is not None), default=None)}
    cpus = [r["cpu"] for r in rows if r.get("cpu") is not None]
    out = {"cpu": [_q(cpus, 0.05), _q(cpus, 0.5), _q(cpus, 0.95)] if cpus else None,
           "mem": max((r["mem"] for r in rows if r.get("mem") is not None), default=None),
           "limit": next((r["limit"] for r in reversed(rows) if r.get("limit") is not None), None)}
    for short, _key in COUNTERS:
        values = [r[short] for r in rows if r.get(short) is not None]
        out[short] = sum(values) if values else None
    return out


def _hour_point(row: dict, *, host: bool = False) -> dict:
    if host:
        load = row.get("load") or [None, None]
        return {"load": load[0], "load_max": load[1], "mem": row.get("mem"), "mem_total": row.get("mem_total"),
                "disk_free": row.get("disk_free"), "disk_total": row.get("disk_total"), "running": row.get("running")}
    return {k: row.get(k) for k in ("cpu", "mem", "limit", "rx", "tx", "rd", "wr")}


# --- the store -----------------------------------------------------------------------------------------------------


def _read(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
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


def _write_atomic(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)


def _append(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


class Samples:
    """Every container and the host, every minute (see the module doc). :meth:`run` never raises."""

    def __init__(self, home: Path, runner: ContainerRunner, instances: Iterable[rd.Instance], *,
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone(), proc: Path = Path("/proc"),
                 box: Callable[..., dict] = rd.box) -> None:
        self.home = Path(home)
        self.dir = self.home / DIR
        self.runner = runner
        self.instances = list(instances)
        self.clock = clock
        self.proc = proc
        self._box = box
        self.prev: dict[tuple[str, str], dict] = {}  # the last raw sample of each container
        self.latest: dict[tuple[str, str], dict] = {}  # its reduced fields + when (for the list and the facts)
        self.minutes: list[dict] = _read(self.dir / MINUTES_FILE)
        self.hours: list[dict] = _read(self.dir / HOURLY_FILE)
        self._last_prune: datetime | None = None

    # --- sampling ---------------------------------------------------------------------------------------------------
    def run(self) -> None:
        now = self.clock()
        try:
            self._sample(now)
        except Exception:  # noqa: BLE001 — a sampling problem never stops the health loop
            log.warning("the container sample failed", exc_info=True)
        try:
            self.maintain(now)
        except Exception:  # noqa: BLE001 — as above
            log.warning("the container rollup failed", exc_info=True)

    def _sample(self, now: datetime) -> None:
        rows: list[dict] = []
        events: list[dict] = []
        running = total = 0
        for group in self.runner.groups():
            try:
                found = self.runner.sample(group)
            except Exception:  # noqa: BLE001 — one group's surprise never stops the others
                found = {}
            for service, cur in found.items():
                total += 1
                running += cur.get("state") == "running"
                key = (group, service)
                prev = self.prev.get(key)
                rows.append(container_minute(now, group, service, prev, cur))
                events += events_between(group, service, prev, cur, now)
                if cur.get("state") not in ("unknown",):
                    self.prev[key] = cur
                self.latest[key] = cur | {"sampled_at": now.isoformat(timespec="seconds")}
        box = self._box([i.root for i in self.instances], proc=self.proc)
        rows.append(host_minute(now, box, running, total))
        self.minutes += rows
        _append(self.dir / MINUTES_FILE, rows)
        _append(self.home / EVENTS_FILE, events)

    # --- the rollups and the bounds ---------------------------------------------------------------------------------
    def closed_through(self) -> datetime | None:
        try:
            data = json.loads((self.dir / STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        last = _when(data.get("last")) if isinstance(data, dict) else None
        hours = [w for r in self.hours if (w := _when(r.get("hour"))) is not None]
        return max([*hours, *([last] if last is not None else [])], default=None)

    def maintain(self, now: datetime) -> None:
        current = hour_of(now)
        last = self.closed_through()
        fresh = [m for m in self.minutes if (w := _when(m.get("ts"))) is not None and hour_of(w) < current
                 and (last is None or hour_of(w) > last)]
        floor = (now - HOURLY_KEEP).astimezone(UTC)
        rows = [r for r in hourly_rows(fresh) if (_when(r["hour"]) or floor) >= floor]
        if rows:
            written = {(r["hour"], r.get("group"), r.get("service")) for r in rows}
            kept = [r for r in self.hours if (r.get("hour"), r.get("group"), r.get("service")) not in written
                    and (_when(r.get("hour")) or floor) >= floor]
            self.hours = sorted(kept + rows, key=lambda r: (str(r.get("hour")), str(r.get("group")),
                                                            str(r.get("service"))))
            _write_atomic(self.dir / HOURLY_FILE, self.hours)
            newest = max(_when(r["hour"]) for r in rows)
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / STATE_FILE).write_text(json.dumps({"last": newest.isoformat()}) + "\n", encoding="utf-8")
        if self._last_prune is None or now - self._last_prune >= PRUNE_EVERY:
            self._prune(now)
            self._last_prune = now

    def _prune(self, now: datetime) -> None:
        cutoff = now - MINUTE_KEEP
        kept = [m for m in self.minutes if (_when(m.get("ts")) or now) >= cutoff]
        if len(kept) != len(self.minutes) or not (self.dir / MINUTES_FILE).exists():
            self.minutes = kept
            _write_atomic(self.dir / MINUTES_FILE, kept)
        floor = (now - HOURLY_KEEP).astimezone(UTC)
        hours = [r for r in self.hours if (_when(r.get("hour")) or floor) >= floor]
        if len(hours) != len(self.hours):
            self.hours = hours
            _write_atomic(self.dir / HOURLY_FILE, hours)
        events = _read(self.home / EVENTS_FILE)
        alive = [e for e in events if (_when(e.get("ts")) or now) >= now - EVENT_KEEP]
        if len(alive) != len(events):
            _write_atomic(self.home / EVENTS_FILE, alive)

    # --- reading ------------------------------------------------------------------------------------------------------
    def events(self, *, since: datetime | None = None, group: str | None = None) -> list[dict]:
        out = []
        for e in _read(self.home / EVENTS_FILE):
            when = _when(e.get("ts"))
            if when is None or (since is not None and when < since) or (group is not None and e.get("group") != group):
                continue
            out.append(e)
        return sorted(out, key=lambda e: str(e.get("ts")))

    def events_for(self, instance: str, start: datetime, end: datetime) -> list[dict]:
        """The container events of an instance inside an incident (± 2 minutes) — for :mod:`admin.incidents`."""
        return [e for e in self.events(since=start - JOIN, group=instance)
                if (_when(e.get("ts")) or end) <= end + JOIN]

    def _minutes_of(self, group: str, service: str | None) -> list[tuple[datetime, dict]]:
        out = []
        for m in self.minutes:
            if m.get("group") != group or (service is not None and m.get("service") != service):
                continue
            when = _when(m.get("ts"))
            if when is not None:
                out.append((when, m))
        return out

    def series(self, group: str, service: str | None, range_name: str, now: datetime) -> dict:
        """The chart points of a container (or the host, ``group="host"``) over 24 h (15-minute points, from the
        minutes) or 7 d (hourly points: the closed hours, then the minutes of the hours not closed yet). A point with no
        data is ``None``: a gap."""
        span, step = RANGES[range_name]
        host = group == HOST
        minutes = self._minutes_of(group, service)
        if range_name == "24h":
            start = now - span
            n = int(span / step)
            buckets: list[list[dict]] = [[] for _ in range(n)]
            for when, m in minutes:
                i = int((when - start) / step)
                if 0 <= i < n:
                    buckets[i].append(m)
            points = [bucket(b, host=host) for b in buckets]
            return {"range": range_name, "start": start.isoformat(timespec="seconds"),
                    "step_s": int(step.total_seconds()), "points": points}
        first = hour_of(now) - span + step
        n = int(span / step)
        last = self.closed_through()
        by_hour = {r["hour"]: r for r in self.hours if r.get("group") == group
                   and (host or r.get("service") == service)}
        open_minutes: dict[str, list[dict]] = {}
        for when, m in minutes:
            h = hour_of(when)
            if last is None or h > last:
                open_minutes.setdefault(h.isoformat(), []).append(m)
        points = []
        for i in range(n):
            h = (first + step * i).isoformat()
            if h in by_hour:
                points.append(_hour_point(by_hour[h], host=host))
            else:
                points.append(bucket(open_minutes.get(h, []), host=host))
        return {"range": range_name, "start": first.isoformat(), "step_s": int(step.total_seconds()),
                "points": points}

    def spark(self, group: str, service: str, now: datetime) -> dict:
        """The list's sparklines: 48 half-hour points of CPU % (the median) and memory over the last 24 hours."""
        start = now - timedelta(hours=24)
        step = timedelta(minutes=30)
        cpu: list[list[float]] = [[] for _ in range(SPARK_POINTS)]
        mem: list[float | None] = [None] * SPARK_POINTS
        limit = None
        for when, m in self._minutes_of(group, service):
            i = int((when - start) / step)
            if not 0 <= i < SPARK_POINTS:
                continue
            if m.get("cpu") is not None:
                cpu[i].append(m["cpu"])
            if m.get("mem") is not None:
                mem[i] = max(mem[i] or 0, m["mem"])
            limit = m.get("limit") if m.get("limit") is not None else limit
        return {"cpu": [_q(c, 0.5) for c in cpu], "mem": mem, "limit": limit}

    def oom_kills(self, group: str, service: str, now: datetime, days: int = 30) -> int:
        return sum(1 for e in self.events(since=now - timedelta(days=days), group=group)
                   if e.get("service") == service and e.get("what") == "die" and e.get("oom"))

    def last_minute(self, group: str, service: str) -> dict | None:
        mine = self._minutes_of(group, service)
        return mine[-1][1] if mine else None

    # --- the views ------------------------------------------------------------------------------------------------
    def _known(self) -> dict[str, list[str]]:
        """Each group's containers: those sampled since the panel started, else those in the kept minutes."""
        out: dict[str, set[str]] = {g: set() for g in self.runner.groups()}
        for group, service in self.latest:
            out.setdefault(group, set()).add(service)
        for m in self.minutes:
            if m.get("group") in out and m.get("service"):
                out[m["group"]].add(m["service"])
        order = {s: i for i, s in enumerate((*SERVICES, PANEL_SERVICE))}
        return {g: sorted(s, key=lambda x: (order.get(x, 99), x)) for g, s in out.items()}

    def _current(self, group: str, service: str) -> dict:
        """The container's newest known fields: the sample of this run, else its last kept minute."""
        cur = self.latest.get((group, service))
        if cur is not None:
            return cur
        last = self.last_minute(group, service) or {}
        return {"state": last.get("state") or "unknown", "health": last.get("health"),
                "restart_count": last.get("restarts"), "exit_code": last.get("exit_code"),
                "oom_killed": last.get("oom"), "image": last.get("image"), "sampled_at": last.get("ts")}

    def running(self) -> tuple[int, int]:
        """(running, total) containers, as the newest sample saw them."""
        known = [(g, s) for g, services in self._known().items() for s in services]
        return sum(1 for g, s in known if self._current(g, s).get("state") == "running"), len(known)

    def containers_view(self, now: datetime) -> dict:
        """``GET /api/containers``: each group's containers — the latest state and figures and the 24-hour
        sparklines."""
        groups = []
        for group, services in self._known().items():
            rows = []
            for service in services:
                cur = self._current(group, service)
                last = self.last_minute(group, service) or {}
                rows.append({"service": service, "name": cur.get("name"), "state": cur.get("state"),
                             "health": cur.get("health"),
                             "uptime_s": uptime_of(cur.get("started_at"), now) if cur.get("state") == "running"
                             else None,
                             "restarts": cur.get("restart_count"), "exit_code": cur.get("exit_code"),
                             "oom": bool(cur.get("oom_killed")), "image": cur.get("image"),
                             "cpu": last.get("cpu"), "mem": last.get("mem"), "limit": last.get("limit"),
                             "sampled_at": cur.get("sampled_at"), "spark": self.spark(group, service, now),
                             "actions": group != PANEL_GROUP})
            groups.append({"group": group, "containers": rows})
        running, total = self.running()
        return {"now": now.isoformat(timespec="seconds"), "groups": groups, "running": running, "total": total}

    def container_view(self, group: str, service: str, range_name: str, now: datetime) -> dict | None:
        """``GET /api/containers/{group}/{service}``: the facts and the four series; ``None`` for an unknown one."""
        if service not in self._known().get(group, []):
            return None
        cur = self._current(group, service)
        span = RANGES[range_name][0]
        facts = {k: cur.get(k) for k in ("name", "state", "health", "image", "created", "started_at", "finished_at",
                                         "restart_policy", "restart_count", "exit_code", "oom_killed", "ports")}
        facts["uptime_s"] = uptime_of(cur.get("started_at"), now) if cur.get("state") == "running" else None
        facts["oom_kills_30d"] = self.oom_kills(group, service, now)
        events = [e for e in self.events(since=now - span, group=group) if e.get("service") == service]
        return {"group": group, "service": service, "facts": facts, "actions": group != PANEL_GROUP,
                "series": self.series(group, service, range_name, now), "events": events}

    def box_view(self, range_name: str, now: datetime) -> dict:
        """``GET /api/box``: the host's facts (the kernel, the cores, the uptime, the load, the memory, the disks,
        the running containers) and its series."""
        box = self._box([i.root for i in self.instances], proc=self.proc)
        running, total = self.running()
        return {"facts": box | {"running": running, "total": total},
                "series": self.series(HOST, None, range_name, now)}


def uptime_of(started_at: str | None, now: datetime) -> int | None:
    start = _when(started_at)
    return max(0, int((now - start).total_seconds())) if start is not None else None
