"""v5.3 (LUMI-354): every alert rule's condition as a pure function of the data and a moment, what the ``log``,
``usage`` and ``schedule`` rules read, the box's disk, and the **back-test** that replays a rule over the last 7 days.

**One condition per kind**, used by the engine (:class:`admin.alerts.Alerts`, after each health run, at its moment)
and by :func:`backtest` (at every stored health run for ``check``, every minute otherwise) — so a back-test is what the
engine would have done over the same data:

- ``check`` — :func:`check_condition` over a run's results; the box's only check is its disk free, from the newest host
  minute sample (:func:`box_results`, the v5.2 box reader's figure, the instance disk check's thresholds);
- ``container`` — :func:`container_condition` over the container events and each service's newest fresh minute row
  (:class:`RowIndex`);
- ``log`` — :func:`log_condition`: N lines of the instance's ``lumi.log`` and its two Telegram daemons' logs that pass
  the rule's level, logger and text (the log explorer's parser and regex bound) inside the last M minutes; the engine
  follows the files by offset (:class:`LogTail` — in a trimmed file from the same line on; its first read takes
  the newest :data:`LOG_FIRST_READ` bytes of each file);
- ``usage`` — :func:`usage_condition` over a :class:`Series` of the ledgers' records (``cache-log.jsonl`` priced as the
  Usage view prices it, ``media-ledger.jsonl``): the day's cost so far (all providers, or one), the month's forecast
  (the month's earlier days from the panel's rollups, today from the ledgers; the Usage view's formula), the
  ``kind: "reply"`` calls of the last hour; an agent's instances summed, or one instance;
- ``schedule`` — :func:`schedule_condition` over a row's firings (``schedule.state`` by the row's directive, and the
  ``schedule:<row>`` origins of the model-call ledger by its name or directive; ``any``: every row's): the last firing
  older than H hours inside the rule's window holds, a firing within H hours recovers it, outside the window nothing
  changes. An instance whose scheduler is off has no schedule data;
- ``change`` (v5.4, LUMI-359) — no condition but an event: :func:`is_change` picks the audit entries that change an
  instance (a panel write that succeeded, every outside change, a deploy / confirm / rollback, a container started,
  stopped or restarted outside the panel — not a restart after a crash — and the window's actions when the rule lists
  them), :func:`change_text` puts one in words (a secret named, never shown) and :func:`change_message` makes an
  instance's changes of one run one message.

**The back-test** (:func:`backtest`) sends nothing and writes nothing. It reads the health minute rows (48 hours) and
beyond them the hourly rollup (an hour counts when its red, or amber and red, minutes reach the rule's ``for_min`` —
marked approximate); the logs' newest 8 MB per file (the instances keep 10 days); the ledgers and the daily rollups;
the container events and minute rows; the ``schedule:<row>`` origins; (v5.4) the audit, whose matching entries of one
minute and one instance are one message. The answer counts the firings, gives each one's start, end and detail
(redacted), and names the window each part covered.
"""

from __future__ import annotations

import calendar
import json
import os
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from admin import containers as ct
from admin import health as hl
from admin import logs as lg
from admin import readers as rd
from admin import rules as rl
from admin import usage as us
from admin.edit import WRITE_ACTIONS
from admin.health import AMBER, GREEN, RED, CheckResult
from core.ledgers import MEDIA_LEDGER
from core.usage import media_cost

FRESH = timedelta(minutes=2)  # a minute row older than this says nothing about now
HOST = "host"                 # the host's group in the containers' minute rows (admin.samples.HOST)
LOG_SOURCES = ("lumi", "tg-in", "tg-out")  # a log rule reads lumi.log and the two Telegram daemons' logs
LOG_FIRST_READ = 2_000_000    # the engine's first read of one log file (its newest bytes)
LOG_KEEP_MAX = 50_000         # the most lines the engine keeps per instance for its log rules' windows
SCHEDULE_KEEP = timedelta(days=31)  # the longest `hours` a schedule rule takes
SCHEDULE_ORIGIN = "schedule:"
STATE_FILE = "schedule.state"
BACKTEST_DAYS = 7
Note = Callable[[str], str]   # a detail's text → redacted and capped
Result = tuple[bool, str] | None  # (holds, detail), or None: no data (the firing stays as it was)


def when_of(ts: Any, tz=None) -> datetime | None:
    """An ISO time → an aware datetime (a naive one is the panel's time zone), or ``None``."""
    try:
        when = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        return when.replace(tzinfo=tz) if tz is not None else when.astimezone()
    return when


def iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


# --- check ---------------------------------------------------------------------------------------------------------


def check_condition(f: dict, results: list[CheckResult], failures: int | None, note: Note) -> tuple[bool, str]:
    """A ``check`` rule over one run's results (and, for ``model``, the failures of the last hour)."""
    statuses = (RED,) if f["turns"] == "red" else (AMBER, RED)
    hit = [r for r in results if r.status in statuses and (f["check"] == rl.ANY or r.name == f["check"])]
    parts = [f"{r.name} ({note(r.detail)})" if r.detail else r.name for r in hit]
    if f.get("failures") and failures is not None and failures >= f["failures"]:
        parts.append(f"{failures} model failures in the last hour")
    return bool(parts), ", ".join(parts)


def disk_status(row: dict | None) -> CheckResult | None:
    """The box's disk check from one host minute row (the instance disk check's thresholds), or ``None``."""
    free, total = (row or {}).get("disk_free"), (row or {}).get("disk_total")
    if not isinstance(free, int | float) or not isinstance(total, int | float) or total <= 0:
        return None
    frac = free / total
    status = RED if frac < hl.DISK_RED else AMBER if frac < hl.DISK_AMBER else GREEN
    return CheckResult("disk", status, f"{round(frac * 100)} % free")


class RowIndex:
    """The containers' (and the host's) minute rows by group and service, in time order — each service's newest row
    at a moment in a bisect."""

    def __init__(self, rows: Iterable[dict]) -> None:
        by: dict[tuple[str, str], list[tuple[datetime, dict]]] = {}
        for row in rows:
            when = when_of(row.get("ts"))
            if when is not None:
                by.setdefault((str(row.get("group")), str(row.get("service") or "")), []).append((when, row))
        self.by: dict[tuple[str, str], tuple[list[datetime], list[dict]]] = {}
        for key, items in by.items():
            items.sort(key=lambda x: x[0])
            self.by[key] = ([w for w, _ in items], [r for _, r in items])

    def latest(self, group: str, t: datetime) -> dict[str, dict]:
        """Each service of ``group``: its newest row at or before ``t``, if no older than :data:`FRESH`."""
        out: dict[str, dict] = {}
        for (g, service), (times, rows) in self.by.items():
            if g != group:
                continue
            i = bisect_right(times, t)
            if i and t - times[i - 1] <= FRESH:
                out[service] = rows[i - 1]
        return out

    def times(self, group: str) -> list[datetime]:
        return sorted({w for (g, _), (times, _) in self.by.items() if g == group for w in times})


def box_results(index: RowIndex, t: datetime) -> list[CheckResult] | None:
    """The box's checks at ``t`` — its disk free from the newest fresh host row — or ``None`` (no fresh sample)."""
    result = disk_status(index.latest(HOST, t).get(""))
    return [result] if result is not None else None


# --- container -----------------------------------------------------------------------------------------------------


def container_condition(f: dict, scope: str, t: datetime, events: list[dict],
                        latest: dict[str, dict]) -> Result:
    """A ``container`` rule at ``t``: its events inside ``(t − window, t]``, or each service's newest fresh row — no
    fresh row of a watched service is no data (``None``, nothing changes — code review #7), never "recovered"."""
    event, services = f["event"], set(f.get("services") or ())

    def mine(service: Any) -> bool:
        return not services or service in services

    if event in ("memory", "cpu"):
        parts, read = [], 0
        for service, row in latest.items():
            if not mine(service):
                continue
            if event == "memory":
                mem, limit = row.get("mem"), row.get("limit")
                if not isinstance(mem, int | float) or not isinstance(limit, int | float) or limit <= 0:
                    continue
                read += 1
                value = mem / limit * 100
                if value > f["percent"]:
                    parts.append(f"{service} memory {value:.0f} % of the limit")
            else:
                value = row.get("cpu")
                if not isinstance(value, int | float):
                    continue
                read += 1
                if value > f["percent"]:
                    parts.append(f"{service} CPU {value:.0f} %")
        return (bool(parts), ", ".join(parts)) if read else None
    floor = t - timedelta(minutes=f["window_min"])
    recent = [e for e in events if e.get("group") == scope and mine(e.get("service"))
              and floor < (when_of(e.get("ts")) or floor) <= t]
    if event == "restarts":
        counts: dict[str, int] = {}
        for e in recent:
            if e.get("what") == "restart":
                counts[str(e.get("service"))] = counts.get(str(e.get("service")), 0) + 1
        parts = [f"{s}: {n} restarts in {f['window_min']} min" for s, n in counts.items() if n >= f["count"]]
        return bool(parts), ", ".join(parts)
    parts = []
    for e in recent:
        service, what = e.get("service"), e.get("what")
        oom = what == "die" and bool(e.get("oom"))
        if event in ("restart_or_oom", "oom") and oom:
            parts.append(f"{service} OOM killed (exit {e.get('exit_code')})")
        elif event == "restart_or_oom" and what == "restart":
            parts.append(f"{service} restarted")
        elif event == "exit_nonzero" and what == "die" and e.get("exit_code") not in (None, *ct.CLEAN_EXITS):
            parts.append(f"{service} exited with {e.get('exit_code')}")
    return bool(parts), ", ".join(dict.fromkeys(parts))


# --- log -----------------------------------------------------------------------------------------------------------


def log_filters(f: dict) -> lg.Filters:
    return lg.Filters(level=f["level"], logger=f["logger"],
                      test=lg.matcher(f["text"], f["regex"]) if f.get("text") else None)


def log_matches(f: dict, entries: Iterable[lg.Entry]) -> list[lg.Entry]:
    """The lines a ``log`` rule counts — its level at least, its logger prefix, its text — in time order."""
    flt = log_filters(f)
    found = [e for e in entries if e.level != "CONT" and flt.eligible(e) and (flt.test is None or flt.matches(e))]
    return sorted(found, key=lambda e: e.when)


def log_condition(f: dict, matches: list[lg.Entry], times: list[datetime], t: datetime, note: Note
                  ) -> tuple[bool, str]:
    """``count`` matching lines inside ``(t − window_min, t]``."""
    hi = bisect_right(times, t)
    n = hi - bisect_right(times, t - timedelta(minutes=f["window_min"]))
    if n < f["count"]:
        return False, ""
    last = matches[hi - 1]
    words = "1 matching line" if n == 1 else f"{n} matching lines"
    head = f"{last.logger}: " if last.logger else ""
    return True, f"{words} in {f['window_min']} min — the last: {note(head + last.message)}"


def _seed(path: Path, limit: int) -> tuple[str, int]:
    """The newest ``limit`` bytes of a file, whole lines only, and the offset right after them."""
    try:
        with open(path, "rb") as fh:
            size = os.fstat(fh.fileno()).st_size
            start = max(0, size - limit)
            fh.seek(start)
            data = fh.read(size - start)
    except OSError:
        return "", 0
    if start:  # the read began inside a line: drop it
        nl = data.find(b"\n")
        data, start = (data[nl + 1:], start + nl + 1) if nl >= 0 else (b"", size)
    cut = data.rfind(b"\n")
    data = data[:cut + 1] if cut >= 0 else b""
    return data.decode("utf-8", errors="replace"), start + len(data)


class LogTail:
    """An instance's log rule sources followed by offset: the lines at or above a level, kept for the longest window."""

    def __init__(self, sources: list[lg.Source], tz) -> None:
        self.sources = [s for s in sources if s.path is not None]
        self.tz = tz
        self.follower: lg.Follower | None = None
        self.entries: list[lg.Entry] = []
        self.last: dict[str, lg.Entry] = {}  # each source's newest line (a continuation folds under it)

    def _jump(self) -> list[list[lg.Entry]]:
        """A file whose unread part is more than one read: its newest bytes instead, as the first read takes them
        (code review #6) — a log storm is counted on its newest lines, never on a backlog older than every window."""
        found: list[list[lg.Entry]] = []
        if self.follower is None:
            return found
        for s in self.sources:
            cur = self.follower.files.get(s.id)
            try:
                size = s.path.stat().st_size  # type: ignore[union-attr]
            except OSError:
                continue
            if cur is None or size - cur.offset <= lg.Follower.READ_MAX:
                continue  # one read takes it (a trimmed file is the follower's: it finds its place)
            text, end = _seed(s.path, min(size - cur.offset, LOG_FIRST_READ))  # type: ignore[arg-type]
            self.follower.files[s.id] = lg._FileCursor(end, mark=lg.mark_before(s.path, end))  # type: ignore[arg-type]
            found.append(lg.parse_text(s, text, self.tz))
        return found

    def poll(self, now: datetime, keep: timedelta, level: str) -> list[lg.Entry]:
        floor = lg.LEVELS.index(level) if level in lg.LEVELS else 0
        if self.follower is None:
            self.follower = lg.Follower(self.sources, None, now=now)  # type: ignore[arg-type] — files only
            found = []
            for s in self.sources:
                text, end = _seed(s.path, LOG_FIRST_READ)  # type: ignore[arg-type]
                self.follower.files[s.id] = lg._FileCursor(end, mark=lg.mark_before(s.path, end))  # type: ignore[arg-type]
                found.append(lg.parse_text(s, text, self.tz))
            new = lg.merge(found, [s.id for s in self.sources])
        else:
            jumped = self._jump()
            new = [e for part in jumped for e in part] + self.follower.poll(containers=False)
        for e in new:
            if e.level == "CONT":
                prev = self.last.get(e.src)
                if prev is not None:
                    prev.traceback.extend(e.traceback)
                continue
            self.last[e.src] = e
            if lg.LEVELS.index(e.level if e.level in lg.LEVELS else "INFO") >= floor:
                self.entries.append(e)
        cutoff = now - keep
        self.entries = sorted((e for e in self.entries if e.when > cutoff), key=lambda e: e.when)[-LOG_KEEP_MAX:]
        return self.entries


def log_sources(instances: Iterable[rd.Instance], scope: str) -> list[lg.Source]:
    return [s for s in lg.sources(instances, None).values() if s.group == scope and s.name in LOG_SOURCES]


# --- usage ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Spend:
    when: datetime
    cost: float
    provider: str
    reply: bool


def spends(calls: Iterable[dict], media: Iterable[dict], ttl: str, tz) -> list[Spend]:
    """The ledgers' records as spends — a model call priced as the Usage view prices it, a media call by its price
    (an unpriced one costs nothing here, as there)."""
    out = []
    for rec in calls:
        when = when_of(rec.get("ts"), tz)
        if when is not None:
            cost, _ = us._model_cost(rec, ttl)
            out.append(Spend(when, cost, us.model_provider(str(rec.get("model") or "")), rec.get("kind") == "reply"))
    for rec in media:
        when = when_of(rec.get("ts"), tz)
        if when is not None:
            out.append(Spend(when, media_cost(rec) or 0.0, str(rec.get("provider") or "?"), False))
    return out


def read_spends(inst: rd.Instance, since: str, ttl: str, tz) -> list[Spend]:
    """An instance's spends dated ``since`` (a local day) or later."""
    return spends(us.read_since(inst.data / us.CACHE_LOG, since, tz), us.read_since(inst.data / MEDIA_LEDGER, since, tz),
                  ttl, tz)


def day_totals(rollups: us.Rollups | None, instances: list[rd.Instance], first: date, last: date) -> dict[str, float]:
    """The cost of each day ``first``…``last`` (the panel's rollups, the days not closed yet from the ledgers)."""
    if rollups is None or first > last:
        return {}
    out: dict[str, float] = {}
    for inst in instances:
        rows, _ = rollups.rows(inst, first.isoformat(), last.isoformat())
        for r in rows:
            if r.get("row") == "group":
                out[str(r["day"])] = out.get(str(r["day"]), 0.0) + float(r.get("cost") or 0.0)
    return out


class Series:
    """Spends in time order with running sums (all, and per provider), the replies' times, and the earlier days' totals
    for the month's forecast."""

    def __init__(self, items: Iterable[Spend], past: dict[str, float] | None = None) -> None:
        ordered = sorted(items, key=lambda s: s.when)
        self.times, self.sums = self._sums(ordered)
        by: dict[str, list[Spend]] = {}
        for s in ordered:
            by.setdefault(s.provider, []).append(s)
        self.providers = {p: self._sums(v) for p, v in by.items()}
        self.replies = [s.when for s in ordered if s.reply]
        self.past = past or {}

    @staticmethod
    def _sums(items: list[Spend]) -> tuple[list[datetime], list[float]]:
        sums = [0.0]
        for s in items:
            sums.append(sums[-1] + s.cost)
        return [s.when for s in items], sums

    def cost_day(self, t: datetime, provider: str | None = None) -> float:
        """The cost of ``t``'s local day up to ``t``."""
        times, sums = self.providers.get(provider, ([], [0.0])) if provider else (self.times, self.sums)
        start = t.replace(hour=0, minute=0, second=0, microsecond=0)
        return sums[bisect_right(times, t)] - sums[bisect_left(times, start)]

    def turns_hour(self, t: datetime) -> int:
        return bisect_right(self.replies, t) - bisect_right(self.replies, t - timedelta(hours=1))

    def forecast(self, t: datetime) -> float:
        """The month's forecast at ``t``: to date × the month's days ÷ the days elapsed (the Usage view's)."""
        day = t.date()
        first, today = day.replace(day=1).isoformat(), day.isoformat()
        to_date = sum(v for d, v in self.past.items() if first <= d < today) + self.cost_day(t)
        return to_date * calendar.monthrange(day.year, day.month)[1] / day.day


def usage_value(f: dict, series: Series, t: datetime) -> float:
    measure = f["measure"]
    if measure == "turns_hour":
        return float(series.turns_hour(t))
    if measure == "forecast_month":
        return series.forecast(t)
    return series.cost_day(t, f.get("provider") if measure == "provider_cost_today" else None)


def usage_condition(f: dict, series: Series, t: datetime) -> tuple[bool, str]:
    """A ``usage`` rule: its measure at ``t`` over its number."""
    value = usage_value(f, series, t)
    if not value > f["over"]:
        return False, ""
    measure = f["measure"]
    if measure == "turns_hour":
        return True, f"{value:g} turns in the last hour"
    what = {"cost_today": "today’s cost", "forecast_month": "the month’s forecast",
            "provider_cost_today": f"{f.get('provider')}’s cost today"}[measure]
    return True, f"{what} {rl._money(value)}"


# --- schedule ------------------------------------------------------------------------------------------------------


def state_firings(state: dict, row: str, tz) -> list[datetime]:
    """``schedule.state``'s last firings of the row (its key's directive part), or of every row for ``any``."""
    out = []
    for key, value in (state or {}).items():
        if row == rl.ANY or str(key).split("#", 1)[0] == row:
            when = when_of(value, tz)
            if when is not None:
                out.append(when)
    return out


def origin_firings(records: Iterable[dict], row: str, tz) -> list[datetime]:
    """The model calls a scheduled row made (``origin: schedule:<row>`` — its name, else its directive)."""
    out = []
    for rec in records:
        origin = str(rec.get("origin") or "")
        if origin.startswith(SCHEDULE_ORIGIN) and (row == rl.ANY or origin[len(SCHEDULE_ORIGIN):] == row):
            when = when_of(rec.get("ts"), tz)
            if when is not None:
                out.append(when)
    return out


def _ago(delta: timedelta) -> str:
    hours = delta.total_seconds() / 3600
    return f"{hours:.0f} h" if hours >= 10 else f"{hours:.1f} h"


def schedule_condition(f: dict, firings: list[datetime], t: datetime) -> Result:
    """A ``schedule`` rule at ``t`` over the row's firings in time order (see the module doc)."""
    i = bisect_right(firings, t)
    if i == 0:
        return None  # it never fired (that the data shows): nothing to say
    last = firings[i - 1]
    if t - last <= timedelta(hours=f["hours"]):
        return False, ""
    if f.get("between") and not rl.in_window(f["between"], t):
        return None
    local = last.astimezone(t.tzinfo)
    stamp = local.strftime("%H:%M") if local.date() == t.date() else local.strftime("%m-%d %H:%M")
    if f["row"] == rl.ANY:
        return True, f"no row fired since {stamp} ({_ago(t - last)} ago)"
    return True, f"{f['row']} last fired {stamp} ({_ago(t - last)} ago)"


class OriginTail:
    """The ``schedule:<row>`` calls of an instance's model-call ledger, followed by offset (in a trimmed file from
    the same line on); the first read takes the last :data:`SCHEDULE_KEEP`."""

    READ_MAX = 4_000_000

    def __init__(self, path: Path, tz) -> None:
        self.path = Path(path)
        self.tz = tz
        self.offset: int | None = None
        self.rest = b""
        self.mark = b""  # the bytes before the offset (:func:`admin.logs.find_place`)
        self.found: list[dict] = []  # {ts, origin} of each scheduled call

    def poll(self, now: datetime) -> list[dict]:
        if self.offset is None:
            try:
                self.offset = self.path.stat().st_size
            except OSError:
                self.offset = 0
            self.mark = lg.mark_before(self.path, self.offset)
            rows = us.read_since(self.path, (now - SCHEDULE_KEEP).date().isoformat(), self.tz)
        else:
            rows = self._new()
        self.found += [{"ts": r.get("ts"), "origin": r.get("origin")} for r in rows
                       if str(r.get("origin") or "").startswith(SCHEDULE_ORIGIN)]
        floor = now - SCHEDULE_KEEP
        self.found = [r for r in self.found if (when_of(r["ts"], self.tz) or now) >= floor]
        return self.found

    def _new(self) -> list[dict]:
        try:
            size = self.path.stat().st_size
        except OSError:
            return []
        if size == self.offset or not size:
            return []
        try:
            with open(self.path, "rb") as fh:
                place = lg.find_place(fh, self.offset, self.mark) if self.offset else 0
                if place is None:  # truncated or replaced: read it from its start
                    place, self.rest, self.mark = 0, b"", b""
                fh.seek(place)
                data = fh.read(self.READ_MAX)
        except OSError:
            return []
        self.offset, self.mark = place + len(data), (self.mark + data)[-lg.MARK_BYTES:]
        data = self.rest + data
        cut = data.rfind(b"\n")
        self.rest, data = (data, b"") if cut < 0 else (data[cut + 1:], data[:cut + 1])
        out = []
        for line in data.decode("utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
        return out


def scheduler_on(inst: rd.Instance, now: datetime) -> bool:
    try:
        return bool(rd.scheduler(inst, now=now)["enabled"])
    except Exception:  # noqa: BLE001 — unreadable settings: no schedule data
        return False


def schedule_state(inst: rd.Instance) -> dict:
    from core.schedule import load_state

    return load_state(inst.data / STATE_FILE)


# --- the back-test ---------------------------------------------------------------------------------------------------


@dataclass
class Stores:
    """What a back-test reads: the instances, the health store, the container samples, the usage rollups."""

    instances: list[rd.Instance]
    known: rl.Known
    health: Any = None   # admin.history.HealthStore — .minutes, .hours
    samples: Any = None  # admin.samples.Samples — .minutes, .hours, .events()
    rollups: us.Rollups | None = None
    log_limit: int = lg.FILE_READ_MAX
    audit: Any = None    # admin.audit.Audit — v5.4: the change rules' stream


def minutes_between(start: datetime, end: datetime) -> list[datetime]:
    """Every minute from ``start`` to ``end`` (both included) — the engine's runs, one a minute."""
    n = int((end - start).total_seconds() // 60)
    return [start + timedelta(minutes=i) for i in range(n + 1)]


def replay(times: Iterable[datetime], condition: Callable[[datetime], Result], for_min: int) -> list[dict]:
    """The engine's firing logic over these moments: a firing opens once the condition has held ``for_min`` minutes,
    stays while it holds, ends when it stops; no data changes nothing."""
    holding: datetime | None = None
    current: dict | None = None
    out: list[dict] = []
    for t in times:
        result = condition(t)
        if result is None:
            continue
        holds, detail = result
        if not holds:
            holding = None
            if current is not None:
                current["until"] = iso(t)
                current = None
            continue
        if holding is None:
            holding = t
        if t - holding < timedelta(minutes=for_min):
            continue
        if current is None:
            current = {"since": iso(holding), "until": None, "detail": detail, "approximate": False}
            out.append(current)
    return out


def _part(part: str, scope: str, start: datetime | None, end: datetime | None, *, approximate: bool = False) -> dict:
    return {"part": part, "scope": scope, "from": iso(start) if start else None, "to": iso(end) if end else None,
            "approximate": approximate}


def _hours_as_firings(hours: list[tuple[datetime, bool, str]]) -> list[dict]:
    """Counting hours (start, counts, detail) → approximate firings, consecutive hours joined."""
    out: list[dict] = []
    current: dict | None = None
    last: datetime | None = None
    for hour, counts, detail in sorted(hours, key=lambda h: h[0]):
        if counts and current is not None and last is not None and hour - last <= timedelta(hours=1):
            current["until"] = iso(hour + timedelta(hours=1))
        elif counts:
            current = {"since": iso(hour), "until": iso(hour + timedelta(hours=1)), "detail": detail,
                       "approximate": True}
            out.append(current)
        else:
            current = None
        last = hour
    return out


def _bt_check(rule: rl.Rule, scope: str, st: Stores, start: datetime, now: datetime, note: Note
              ) -> tuple[list[dict], list[dict], list[str]]:
    f = rule.fields
    statuses = (RED,) if f["turns"] == "red" else (AMBER, RED)
    need = max(1, f.get("for_min") or 0)
    firings: list[dict] = []
    covered: list[dict] = []
    notes: list[str] = []
    if f.get("failures"):
        notes.append("the model's failures in an hour aren't kept minute by minute — replayed from the check's "
                     "status alone")
    if scope == rl.BOX:
        if st.samples is None:
            return [], [], ["no container samples on this panel"]
        index = RowIndex(r for r in st.samples.minutes if r.get("group") == HOST)
        times = [w for w in index.times(HOST) if start <= w <= now]

        def at(t: datetime) -> Result:
            results = box_results(index, t)
            return None if results is None else check_condition(f, results, None, note)

        firings += replay(times, at, f.get("for_min") or 0)
        first = times[0] if times else now
        covered.append(_part("the box's minute samples", scope, times[0] if times else None,
                             times[-1] if times else None))
        hours = []
        for r in getattr(st.samples, "hours", []):
            hour = when_of(r.get("hour"))
            if r.get("group") != HOST or hour is None or not start <= hour < first:
                continue
            result = disk_status(r)  # the hour's lowest disk free
            hours.append((hour, result is not None and result.status in statuses,
                          f"disk ({result.detail})" if result else ""))
        firings += _hours_as_firings(hours)
        if hours:
            covered.append(_part("the box's hourly rollup (its lowest disk free)", scope, min(h[0] for h in hours),
                                 first, approximate=True))
        return firings, covered, notes
    if st.health is None:
        return [], [], ["no health history on this panel"]
    minutes = sorted((m for m in st.health.minutes if m.instance == scope and start <= m.when <= now),
                     key=lambda m: m.when)
    by_time = {m.when: m for m in minutes}
    firings += replay([m.when for m in minutes], lambda t: check_condition(
        f, [CheckResult(n, s, "") for n, s in by_time[t].checks.items()], None, note), f.get("for_min") or 0)
    first = minutes[0].when if minutes else now
    covered.append(_part("the health runs (minute rows, 48 hours)", scope, minutes[0].when if minutes else None,
                         minutes[-1].when if minutes else None))
    hours = []
    for r in st.health.hours:
        hour = when_of(r.get("hour"))
        if r.get("instance") != scope or hour is None or not start <= hour < first:
            continue
        checks = r.get("checks") or {}
        names = list(checks) if f["check"] == rl.ANY else [f["check"]]
        counted = {n: sum(int((checks.get(n) or {}).get(s, 0)) for s in statuses) for n in names}
        n = int(r.get("red") or 0) if f["check"] == rl.ANY and f["turns"] == "red" else max(counted.values(), default=0)
        hit = [k for k, v in counted.items() if v]
        hours.append((hour, n >= need, f"{', '.join(hit)} — {n} minutes" if hit else ""))
    firings += _hours_as_firings(hours)
    if hours:
        covered.append(_part("the hourly health rollup (an hour counts when its minutes reach for_min)", scope,
                             min(h[0] for h in hours), first, approximate=True))
    return firings, covered, notes


def _bt_container(rule: rl.Rule, scope: str, st: Stores, start: datetime, now: datetime
                  ) -> tuple[list[dict], list[dict], list[str]]:
    f = rule.fields
    if st.samples is None:
        return [], [], ["no container samples on this panel"]
    if f["event"] in ("memory", "cpu"):
        index = RowIndex(r for r in st.samples.minutes if r.get("group") == scope)
        times = [w for w in index.times(scope) if start <= w <= now]
        grid = minutes_between(times[0], now) if times else []
        firings = replay(grid, lambda t: container_condition(f, scope, t, [], index.latest(scope, t)),
                         f.get("for_min") or 0)
        return firings, [_part("the containers' minute rows (48 hours)", scope, times[0] if times else None,
                               times[-1] if times else None)], []
    window = timedelta(minutes=f["window_min"])
    events = sorted((e for e in st.samples.events(since=start - window, group=scope)
                     if when_of(e.get("ts")) is not None), key=lambda e: when_of(e.get("ts")))
    times = [when_of(e.get("ts")) for e in events]

    def condition(t: datetime) -> Result:
        lo, hi = bisect_right(times, t - window), bisect_right(times, t)
        return container_condition(f, scope, t, events[lo:hi], {})

    firings = replay(minutes_between(start, now), condition, 0)
    return firings, [_part("the container events", scope, start, now)], []


def _bt_log(rule: rl.Rule, scope: str, st: Stores, start: datetime, now: datetime, note: Note
            ) -> tuple[list[dict], list[dict], list[str]]:
    f = rule.fields
    groups, covered, notes = [], [], []
    sources = log_sources(st.instances, scope)
    for s in sources:
        entries, cut = lg.read_source(s, None, since=start, tz=now.tzinfo,  # type: ignore[arg-type] — files only
                                      file_limit=st.log_limit)
        groups.append(entries)
        if cut and cut != "not there":
            notes.append(f"{s.id}: {cut}")
        first = entries[0].when if entries else None
        covered.append(_part(f"{s.label}", scope, max(start, first) if first else None, now if first else None))
    matches = log_matches(f, lg.merge(groups, [s.id for s in sources]))
    times = [e.when for e in matches]
    firings = replay(minutes_between(start, now), lambda t: log_condition(f, matches, times, t, note), 0)
    return firings, covered, notes


def _usage_instances(st: Stores, scope: str) -> list[rd.Instance]:
    names = st.known.agents.get(scope) or (scope,)
    return [i for i in st.instances if i.name in names]


def _ttl(st: Stores, inst: rd.Instance) -> str:
    return st.rollups.ttl_of(inst) if st.rollups is not None else "5m"


def _bt_usage(rule: rl.Rule, scope: str, st: Stores, start: datetime, now: datetime
              ) -> tuple[list[dict], list[dict], list[str]]:
    f = rule.fields
    insts = _usage_instances(st, scope)
    tz = now.tzinfo
    since = (start - timedelta(hours=1)).date().isoformat()
    items = [s for inst in insts for s in read_spends(inst, since, _ttl(st, inst), tz)]
    past = {}
    covered = [_part("the model-call and media ledgers", scope,
                     max(start, min(s.when for s in items)) if items else None, now if items else None)]
    if f["measure"] == "forecast_month":
        first = start.date().replace(day=1)
        past = day_totals(st.rollups, insts, first, now.date() - timedelta(days=1))
        covered.append(_part("the daily usage rollups (the month's earlier days)", scope,
                             datetime.combine(first, datetime.min.time(), tzinfo=tz), now))
    series = Series(items, past)
    firings = replay(minutes_between(start, now), lambda t: usage_condition(f, series, t), 0)
    return firings, covered, []


# --- v5.4 (LUMI-359): the change rules — the audit's entries that change an instance ----------------------------------

PANEL_WRITES = WRITE_ACTIONS  # admin/app.py write()
AGENT_STEPS = ("deploy", "confirm", "rollback")
DOCKER_ACTIONS = ("start", "stop", "restart")
CHANGES_MAX = 20  # the most changes one message lists (then "… and N more")


def _word(result: Any) -> str:
    text = str(result or "")
    return text.split(":", 1)[0].split(";", 1)[0].strip()


def is_change(entry: dict, sources: Iterable[str]) -> bool:
    """An audit entry a change rule with these ``sources`` tells: a panel write of an instance's files that was done,
    every outside change, a deploy / confirm / rollback of the deploy agent, a container started / stopped / restarted
    outside the panel (not Docker's restart after a crash — the container rules' business), a window action."""
    source = entry.get("source") or "panel"
    if source not in sources:
        return False
    action, changes = entry.get("action"), entry.get("changes") or {}
    if source == "panel":
        return action in PANEL_WRITES and _word(entry.get("result")) == "done"
    if source == "agent":
        return action in AGENT_STEPS
    if source == "docker":
        return action in DOCKER_ACTIONS and "after_exit" not in changes
    return source in ("outside", "window")


def _value(value: Any) -> str:
    if value is None:
        return "default"
    if isinstance(value, list | tuple):
        return ", ".join(str(v) for v in value) or "[]"
    return str(value)


def diff_words(changes: dict) -> str:
    """``{key: [old, new]}`` → ``key old → new``; a secret ``key changed``; a section ``key (section edited)``."""
    parts = []
    for key, value in (changes or {}).items():
        if isinstance(value, list) and len(value) == 2:
            parts.append(f"{key} {_value(value[0])} → {_value(value[1])}")
        elif value == "(secret)":
            parts.append(f"{key} changed")
        else:
            parts.append(f"{key} {value}")
    return ", ".join(parts)


def _outcome(entry: dict) -> str:
    result = str(entry.get("result") or "")
    return "the smoke is green" if _word(result) == "done" else result


def change_text(entry: dict) -> str:
    """One change in words — the message's line. A secret is named by its key; its value is never in an entry."""
    source = entry.get("source") or "panel"
    action, target = str(entry.get("action") or ""), str(entry.get("target") or "")
    changes = entry.get("changes") or {}
    if source == "outside":
        if _word(entry.get("result")) == "failed":
            return f"{target} changed outside the panel and can't be read"
        if target == "secrets.yaml":
            return f"secrets.yaml: {', '.join(changes) or 'its text'} changed outside the panel"
        if action == "text changed":  # v5.6: a copy of one of her texts
            return f"her text {diff_words(changes) or target}, outside the panel"
        return f"settings changed outside the panel: {diff_words(changes) or 'a comment or the layout only'}"
    if source == "panel":
        if action in ("secret set", "secret clear"):
            return f"secrets.yaml: {target} {'set' if action == 'secret set' else 'cleared'} in the panel"
        what = {"settings": "settings changed", "section": f"the {target} section changed",
                "rollback": "settings rolled back", "promote": "settings promoted from dev",
                "model save": "the models saved", "schedule save": f"the schedule row {target} saved",
                "schedule reset": f"the schedule row {target} reset",
                "schedule copy": f"the schedule row {target} copied from dev", "text save": "her text saved",
                "text reset": "her text reset", "text copy": "her text copied from dev",
                "text keep": "her text kept"}.get(action, action)
        if action == "rollback" and any(str(k).startswith("core/") for k in changes):
            what = "her text rolled back"
        diff = diff_words(changes)
        return f"{what} in the panel" + (f": {diff}" if diff else "")
    if source == "agent":
        if action == "confirm":
            return f"{target} confirmed for prod"
        if action == "deploy":
            archive = changes.get("archive")
            kept = f" (archive {Path(str(archive)).name})" if archive else ""
            return f"deploy {changes.get('tag') or target}{kept}, {_outcome(entry)}"
        return f"rolled back {changes.get('from')} → {changes.get('to') or target}, {_outcome(entry)}"
    if source == "docker":
        verb = {"start": "started", "stop": "stopped", "restart": "restarted"}.get(action, action)
        code = changes.get("exit_code")
        return f"{target} {verb} outside the panel" + (f" (exit code {code})" if code is not None else "")
    return f"{action} {target} in the window"


def change_message(scope: str, texts: list[str]) -> str:
    """An instance's changes of one run as one message."""
    if len(texts) == 1:
        return f"🔧 Lumi {scope} — {texts[0]}"
    shown = texts[:CHANGES_MAX]
    more = [f"· … and {len(texts) - CHANGES_MAX} more (the panel's audit)"] if len(texts) > CHANGES_MAX else []
    return f"🔧 Lumi {scope} — {len(texts)} changes:\n" + "\n".join([*(f"· {x}" for x in shown), *more])


def _bt_change(rule: rl.Rule, scope: str, st: Stores, start: datetime, now: datetime, note: Note
               ) -> tuple[list[dict], list[dict], list[str]]:
    """The audit's entries of the last days on this instance that the rule tells, one message per minute — the
    engine reads the stream once a minute."""
    if st.audit is None:
        return [], [], ["the audit can't be read"]
    entries, more = st.audit.entries(instance=scope, start=start, end=now, limit=20_000)
    by_minute: dict[str, list[str]] = {}
    for entry in reversed(entries):
        if not is_change(entry, rule.fields["sources"]):
            continue
        when = when_of(entry.get("ts"), now.tzinfo)
        if when is None:
            continue
        by_minute.setdefault(iso(when.replace(second=0, microsecond=0)), []).append(change_text(entry))
    firings = [{"since": minute, "until": None, "detail": note(change_message(scope, texts)), "approximate": False}
               for minute, texts in sorted(by_minute.items())]
    first = when_of(entries[-1].get("ts"), now.tzinfo) if entries else None
    covered = [_part("the audit", scope, max(start, first) if first else None, now if first else None)]
    return firings, covered, (["the audit holds more than 20,000 entries for these days — the newest were read"]
                              if more else [])


def _bt_schedule(rule: rl.Rule, scope: str, st: Stores, start: datetime, now: datetime
                 ) -> tuple[list[dict], list[dict], list[str]]:
    f = rule.fields
    inst = next((i for i in st.instances if i.name == scope), None)
    if inst is None:
        return [], [], [f"{scope}: not in the registry"]
    if not scheduler_on(inst, now):
        return [], [], [f"{scope}: the scheduler is off — nothing to replay"]
    tz = now.tzinfo
    records = us.read_since(inst.data / us.CACHE_LOG,
                            (start - timedelta(hours=f["hours"]) - timedelta(days=1)).date().isoformat(), tz)
    firings_at = sorted(origin_firings(records, f["row"], tz) + state_firings(schedule_state(inst), f["row"], tz))
    firings = replay(minutes_between(start, now), lambda t: schedule_condition(f, firings_at, t), 0)
    first = min((w for r in records if (w := when_of(r.get("ts"), tz)) is not None), default=None)
    covered = [_part(f"the schedule:{f['row'] if f['row'] != rl.ANY else '<row>'} calls of the model-call ledger",
                     scope, max(start, first) if first else None, now if first else None)]
    return firings, covered, ["a row whose firing calls no model shows only in schedule.state (its last firing)"]


def backtest(rule: rl.Rule, st: Stores, now: datetime, note: Note, days: int = BACKTEST_DAYS) -> dict:
    """How many times ``rule`` would have fired in the last ``days`` and when — replayed by the engine's conditions
    over the stored data; nothing sent, nothing written. A detail's text from the data goes through ``note``
    (redacted, then capped)."""
    start = now - timedelta(days=days)
    firings: list[dict] = []
    covered: list[dict] = []
    notes: list[str] = []
    for scope in rl.scopes(rule, st.known):
        if rule.kind == "check":
            got = _bt_check(rule, scope, st, start, now, note)
        elif rule.kind == "container":
            got = _bt_container(rule, scope, st, start, now)
        elif rule.kind == "log":
            got = _bt_log(rule, scope, st, start, now, note)
        elif rule.kind == "usage":
            got = _bt_usage(rule, scope, st, start, now)
        elif rule.kind == "change":
            got = _bt_change(rule, scope, st, start, now, note)
        else:
            got = _bt_schedule(rule, scope, st, start, now)
        firings += [x | {"scope": scope} for x in got[0]]  # each condition redacts and caps its own data
        covered += got[1]
        notes += got[2]
    firings.sort(key=lambda x: (x["since"], x["scope"]))
    return {"rule": rule.view(), "from": iso(start), "to": iso(now), "days": days, "fired": len(firings),
            "approximate": sum(1 for x in firings if x["approximate"]), "firings": firings, "covered": covered,
            "notes": notes}
