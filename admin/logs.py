"""The log explorer (v5.3, LUMI-352): one read-only view over every log on the box.

**The sources**, each with an id that is also the page's deep link (``src=<group>-<source>``):

- per instance (``prod``, ``dev``): ``lumi`` (``lumi.log``), ``mood`` (``mood.log``), ``tg-in``
  (``telegram-inbound.log``), ``tg-out`` (``telegram-outbound.log``) — read from its data root, which the panel mounts
  read-only — and ``ctr``, the instance's three containers' logs, each line labelled with its service;
- the box: ``box-panel`` (the panel's own container's log — it has no log file) and ``box-deploy`` (the deploy agent's
  ``deploy.log`` beside its lock, ``/deploy`` mounted read-only).

Every source parses into **entries** — one per logical line, ``{ts, src, service, level, logger, message,
traceback}`` — with a continuation line (a traceback, a multi-line message) folded under the line before it. The
query merges the chosen sources by time and filters them; it is pure over the entries, so the page, the download and
the tests read the same thing.

**Bounds:** a file source reads its newest :data:`FILE_READ_MAX` bytes, a container source at most
``LOG_TAIL_MAX`` lines since the range's start, and the answer says when a source was cut. A regex is checked before
it runs (:func:`matcher`): Python's ``re`` has no timeout, so a pattern that could backtrack without end is refused,
and each line is cut to :data:`LINE_MAX` characters before it is matched. Every message and traceback line passes
through the instances' secrets (the ``redact`` the caller gives) before it leaves.

**The follow** (:class:`Follower`): the live tail's reader — a file followed by its offset (in a trimmed file
from the same line on, a truncated one from its start), a container by ``since`` with the lines already sent skipped.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from admin import containers as ct
from admin import readers as rd

try:  # the parser `re` itself uses; walked only to refuse a pattern that could backtrack without end
    from re import _parser as _sre  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - Python < 3.11 is not supported by the project
    import sre_parse as _sre  # type: ignore[no-redef]

FILE_SOURCES = {"lumi": "lumi.log", "mood": "mood.log", "tg-in": "telegram-inbound.log",
                "tg-out": "telegram-outbound.log"}
INSTANCE_SOURCES = (*FILE_SOURCES, "ctr")
BOX_SOURCES = ("panel", "deploy")
LABELS = {"lumi": "lumi.log", "mood": "mood.log", "tg-in": "telegram-in", "tg-out": "telegram-out", "ctr": "containers",
          "panel": "panel.log", "deploy": "deploy-agent.log"}
BOX = ct.PANEL_GROUP
DEPLOY_LOG = "deploy.log"

FILE_READ_MAX = 8_000_000  # the newest bytes of one file source a query reads (the instances keep 10 days)
LINE_MAX = 2_000           # a line is cut to this many characters before a pattern is matched against it
PATTERN_MAX = 200          # the longest pattern (text or regex) a query takes
MATCH_MAX = 500            # the most matches one answer carries (then `more`)
LINES_MAX = 2_000          # the most lines one answer without a pattern carries (then `more`)
DOWNLOAD_MAX = 20_000      # the most lines a download carries
AT_SPAN = 50               # the lines before and after the moment a deep link opens
CONTEXT = 2                # the lines of the same source shown before and after a match
OPEN_MAX = 1               # the most open repeats (unbounded, or longer than SHORT_MAX) one regex may hold
SHORT_MAX = 8              # a repeat of varying length up to this many rounds is short (\d{1,3})
SHORT_WAYS_MAX = 4096      # the most ways the short repeats may split a match (\d{1,3} four times: 81)
SHORT_WAYS_OPEN_MAX = 16   # … beside an open repeat, which multiplies them by the line's length again
RANGES = {"1h": timedelta(hours=1), "6h": timedelta(hours=6), "24h": timedelta(hours=24)}
RANGE_MAX = timedelta(days=10)  # a custom range reaches back at most as far as the instances keep their logs
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

_DEPLOY_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) ?(.*)$")
_DOCKER_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2}) ?(.*)$")
_UVICORN_LINE = re.compile(r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL):\s+(.*)$")  # uvicorn's own "ERROR:    …"
_EXC_LINE = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt|Warning)\b")


class Refused(ValueError):
    """A query the explorer won't run; ``str(exc)`` says why (the route answers 422)."""


# --- the sources ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    id: str              # "dev-lumi", "box-deploy"
    group: str           # an instance's name, or "box"
    name: str            # "lumi", "mood", "tg-in", "tg-out", "ctr", "panel", "deploy"
    path: Path | None    # a file source's file; None for a container source

    @property
    def label(self) -> str:
        return LABELS[self.name]


def sources(instances: Iterable[rd.Instance], deploy_dir: Path | None) -> dict[str, Source]:
    """Every source on the box, by id, in the page's order: each instance's five, then the box's two."""
    out: dict[str, Source] = {}
    for inst in instances:
        for name in INSTANCE_SOURCES:
            path = inst.data / FILE_SOURCES[name] if name in FILE_SOURCES else None
            out[f"{inst.name}-{name}"] = Source(f"{inst.name}-{name}", inst.name, name, path)
    out[f"{BOX}-panel"] = Source(f"{BOX}-panel", BOX, "panel", None)
    out[f"{BOX}-deploy"] = Source(f"{BOX}-deploy", BOX, "deploy", deploy_dir / DEPLOY_LOG if deploy_dir else None)
    return out


def source_list(srcs: dict[str, Source]) -> dict[str, Any]:
    """``GET /api/logs/sources``: the groups and their sources — each file's presence and size (a container source's
    presence is Docker's to say, so it isn't asked here)."""
    groups: dict[str, dict] = {}
    for s in srcs.values():
        g = groups.setdefault(s.group, {"group": s.group, "prod": s.group == "prod", "sources": []})
        size = None
        if s.path is not None:
            try:
                size = s.path.stat().st_size
            except OSError:
                size = None
        g["sources"].append({"id": s.id, "name": s.name, "label": s.label, "container": s.path is None and
                             s.name in ("ctr", "panel"), "present": None if s.path is None else size is not None,
                             "size": size})
    return {"groups": list(groups.values())}


def resolve(srcs: dict[str, Source], ids: str) -> list[Source]:
    """The comma-separated ids of a query → its sources; an unknown id is refused."""
    chosen: list[Source] = []
    for raw in (ids or "").split(","):
        sid = raw.strip()
        if not sid:
            continue
        if sid not in srcs:
            raise Refused(f"unknown source {sid!r}")
        if srcs[sid] not in chosen:
            chosen.append(srcs[sid])
    if not chosen:
        raise Refused("choose at least one source")
    return chosen


# --- the entries and their parsers (pure) ---------------------------------------------------------------------------


@dataclass
class Entry:
    when: datetime
    src: str
    message: str
    level: str | None = None
    logger: str | None = None
    service: str | None = None
    traceback: list[str] = field(default_factory=list)
    seq: int = 0  # its order inside its source (ties of one second keep the file's order)

    def view(self, redact: Callable[[str], str]) -> dict[str, Any]:
        return {"ts": self.when.isoformat(timespec="seconds"), "src": self.src, "service": self.service,
                "level": self.level, "logger": self.logger, "message": redact(self.message),
                "traceback": [redact(x) for x in self.traceback]}


def _local(day: str, clock: str, tz) -> datetime | None:
    try:
        return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=tz)
    except ValueError:
        return None


def parse_lumi(lines: Iterable[str], src: str, tz, *, service: str | None = None) -> list[Entry]:
    """Lumi log lines (``readers._LOG_LINE``: date, time, level, logger, message); a continuation line folds under the
    line before it. A continuation with no line before it (the file's read began mid-traceback) is dropped."""
    out: list[Entry] = []
    for raw in lines:
        raw = raw.rstrip("\n")
        m = rd._LOG_LINE.match(raw.rstrip())
        when = _local(m[1], m[2], tz) if m else None
        if m is None or when is None:
            if out and raw.strip():
                out[-1].traceback.append(raw)
            continue
        out.append(Entry(when, src, m[5], m[3], m[4], service, seq=len(out)))
    return out


def parse_mood(text: str, src: str, tz) -> list[Entry]:
    """``mood.log``: one entry per reading at its header's date (the header carries no time — the day's start), its
    first line as the message and the rest folded under it; level ``INFO``, logger ``mood``."""
    out: list[Entry] = []
    heads = list(rd._MOOD_HEADER.finditer(text))
    for i, h in enumerate(heads):
        when = _local(h[1], "00:00:00", tz)
        if when is None:
            continue
        body = text[h.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        lines = [x for x in body.splitlines() if x.strip()]
        if not lines:
            continue
        out.append(Entry(when, src, lines[0], "INFO", "mood", traceback=lines[1:], seq=len(out)))
    return out


def parse_deploy(lines: Iterable[str], src: str, tz) -> list[Entry]:
    """The deploy agent's ``deploy.log``: ``YYYY-mm-dd HH:MM:SS <message>``; level ``INFO``, logger ``deploy``."""
    out: list[Entry] = []
    for raw in lines:
        m = _DEPLOY_LINE.match(raw.rstrip())
        when = _local(m[1], m[2], tz) if m else None
        if m is None or when is None:
            if out and raw.strip():
                out[-1].traceback.append(raw.rstrip())
            continue
        out.append(Entry(when, src, m[3], "INFO", "deploy", seq=len(out)))
    return out


def docker_when(stamp: str, frac: str | None, zone: str) -> datetime | None:
    """A Docker log stamp (RFC 3339 with up to nanoseconds, trailing zeros trimmed) → an aware datetime (µs)."""
    try:
        base = datetime.fromisoformat(stamp + ("+00:00" if zone == "Z" else zone))
    except ValueError:
        return None
    return base.replace(microsecond=int((frac or "0")[:6].ljust(6, "0")))


def parse_docker(lines: Iterable[str], src: str, tz, *, service: str) -> list[Entry]:
    """A container's log read with ``timestamps=1``: each line's time is Docker's stamp. A Lumi line keeps its level,
    logger and message, a uvicorn line (``ERROR:    …``) its level under the logger ``uvicorn``; any other line is a message on its own, unless it continues the entry before it (indented, a
    ``Traceback`` header, or the exception line that ends a traceback). A line without a stamp folds under the line
    before it, or is dropped when there is none."""
    out: list[Entry] = []
    for raw in lines:
        m = _DOCKER_STAMP.match(raw.rstrip("\n"))
        when = docker_when(m[1], m[2], m[3]) if m else None
        if m is None or when is None:
            if out and raw.strip():
                out[-1].traceback.append(raw.rstrip())
            continue
        text = m[4].rstrip()
        lumi = rd._LOG_LINE.match(text)
        when = when.astimezone(tz)
        if lumi:
            out.append(Entry(when, src, lumi[5], lumi[3], lumi[4], service, seq=len(out)))
            continue
        if uv := _UVICORN_LINE.match(text):  # the server's and the panel's uvicorn lines keep their level (review #13)
            out.append(Entry(when, src, uv[2], uv[1], "uvicorn", service, seq=len(out)))
            continue
        prev = out[-1] if out else None
        if prev is not None and prev.service == service and text and (
                text[0].isspace() or text.startswith("Traceback (most recent call last)")
                or (prev.traceback and _EXC_LINE.match(text))):
            prev.traceback.append(text)
            continue
        if text:
            out.append(Entry(when, src, text, None, None, service, seq=len(out)))
    return out


# --- reading a source ---------------------------------------------------------------------------------------------


def read_file(path: Path, limit: int = FILE_READ_MAX) -> tuple[str, int | None]:
    """The newest ``limit`` bytes of a file (from a line's start) and its whole size; a missing file → ``("", None)``."""
    try:
        size = path.stat().st_size
    except OSError:
        return "", None
    return rd.tail_bytes(path, limit).decode("utf-8", errors="replace"), size


def parse_text(source: Source, text: str, tz) -> list[Entry]:
    if source.name == "mood":
        return parse_mood(text, source.id, tz)
    if source.name == "deploy":
        return parse_deploy(text.splitlines(), source.id, tz)
    return parse_lumi(text.splitlines(), source.id, tz)


def container_services(source: Source) -> list[tuple[str, str]]:
    """The (group, service) pairs a container source reads."""
    if source.name == "panel":
        return [(BOX, ct.PANEL_SERVICE)]
    return [(source.group, s) for s in ct.SERVICES]


def read_source(source: Source, runner: ct.ContainerRunner, *, since: datetime, tz, until: datetime | None = None,
                file_limit: int = FILE_READ_MAX) -> tuple[list[Entry], str | None]:
    """One source's entries, and a note when it was cut (or couldn't be read). A container is read from ``since`` to
    ``until`` (its newest lines inside them — code review #14: without the end an old range got today's lines)."""
    if source.path is not None:
        text, size = read_file(source.path, file_limit)
        if size is None:
            return [], "not there"
        note = (f"searched the newest {_mb(file_limit)} of {_mb(size)}" if size > file_limit else None)
        return parse_text(source, text, tz), note
    if source.name == "deploy":  # no deploy folder mounted on this panel
        return [], "not there"
    entries: list[Entry] = []
    cut = []
    for group, service in container_services(source):
        lines = runner.logs(group, service, ct.LOG_TAIL_MAX, since=int(since.timestamp()), timestamps=True,
                            until=int(until.timestamp()) + 1 if until is not None else None)
        if len(lines) >= ct.LOG_TAIL_MAX:
            cut.append(service)
        entries += parse_docker(lines, source.id, tz, service=service)
    note = f"the newest {ct.LOG_TAIL_MAX} lines of {', '.join(cut)}" if cut else None
    return entries, note


def _mb(n: int) -> str:
    return f"{n / 1_000_000:.0f} MB" if n >= 1_000_000 else f"{n / 1000:.0f} KB"


# --- the pattern (pure) ---------------------------------------------------------------------------------------------

_REPEATS = {n for n in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT") if hasattr(_sre, n)}


def _op(name: str):
    return getattr(_sre, name, None)


def _walk(items) -> Iterable[tuple[Any, Any]]:
    for op, arg in items:
        yield op, arg
        if str(op) in _REPEATS:
            yield from _walk(arg[2])
        elif op is _op("SUBPATTERN"):
            yield from _walk(arg[-1])
        elif op is _op("BRANCH"):
            for branch in arg[1]:
                yield from _walk(branch)
        elif op in (_op("ASSERT"), _op("ASSERT_NOT")):
            yield from _walk(arg[1])
        elif op is _op("ATOMIC_GROUP"):
            yield from _walk(arg)


def _variable(op, arg) -> bool:
    """A repeat whose length varies and can take more than one round (``a+``, ``.*``, ``\\w{1,9}`` — not ``\\d{2}``)."""
    return str(op) in _REPEATS and arg[1] > 1 and arg[0] != arg[1]


def _unbounded_inside(items) -> bool:
    return any(_variable(op, arg) for op, arg in _walk(items))


def check_regex(pattern: str) -> re.Pattern[str]:
    """Compile a regex the explorer (and a ``log`` alert rule) may run, or raise :class:`Refused` saying why: longer
    than :data:`PATTERN_MAX`, not a valid regex, a backreference, a nested quantifier (a repeated group that holds a
    repeat of varying length — ``(a+)+``, ``(.*)*``, ``(\\w+\\s?)*``), an alternation inside a repeat (``(.|\\s)*``,
    ``(a|aa)*``), more than :data:`OPEN_MAX` open repeat (``.*``, ``\\w+``, ``x{1,99}``) or more than
    short ones (``\\d{1,3}``) splitting a match too many ways (:data:`SHORT_WAYS_MAX`, beside an open repeat
    :data:`SHORT_WAYS_OPEN_MAX`). Each of those shapes backtracks without end on some line — and Python's
    ``re`` holds the GIL while it runs, so one such search stopped the whole panel (v5.3 code review #1: ``.*.*x`` on
    a 2000-character line ran for minutes). One open repeat costs at most ~20 ms on a line cut to :data:`LINE_MAX`."""
    if len(pattern) > PATTERN_MAX:
        raise Refused(f"the pattern is longer than {PATTERN_MAX} characters")
    try:
        parsed = _sre.parse(pattern, re.IGNORECASE)
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise Refused(f"not a valid regex — {exc}") from None
    opened, ways = 0, 1
    for op, arg in _walk(parsed):
        if op in (_op("GROUPREF"), _op("GROUPREF_EXISTS")):
            raise Refused("a backreference can make a search run without end — not allowed here")
        if str(op) in _REPEATS and arg[1] > 1 and _unbounded_inside(arg[2]):
            raise Refused("a repeated group that holds a repeat (like (a+)+) can make a search run without end — "
                          "not allowed here")
        if str(op) in _REPEATS and arg[1] > 1 and any(o is _op("BRANCH") for o, _ in _walk(arg[2])):
            raise Refused("an alternation inside a repeat (like (.|\\s)* or (a|aa)*) can make a search run without "
                          "end — write a class instead, like [\\s\\S]*")
        if _variable(op, arg):
            if arg[1] > SHORT_MAX:
                opened += 1
            else:
                ways *= arg[1] - arg[0] + 1
    if opened > OPEN_MAX:
        raise Refused(f"more than {OPEN_MAX} open repeat (like .* or \\w+) in one pattern — too slow to run here; "
                      "search the text or keep one")
    if ways > (SHORT_WAYS_OPEN_MAX if opened else SHORT_WAYS_MAX):
        raise Refused("too many short repeats (like \\d{1,3}) in one pattern" + (" beside an open one" if opened else "")
                      + " — too slow to run here")
    return compiled


def matcher(q: str, regex: bool) -> Callable[[str], bool] | None:
    """The query's text (a case-insensitive substring) or regex as a test on one line, cut to :data:`LINE_MAX`; no
    text → ``None``."""
    q = (q or "").strip()
    if not q:
        return None
    if regex:
        compiled = check_regex(q)
        return lambda line: compiled.search(line[:LINE_MAX]) is not None
    if len(q) > PATTERN_MAX:
        raise Refused(f"the text is longer than {PATTERN_MAX} characters")
    needle = q.lower()
    return lambda line: needle in line[:LINE_MAX].lower()


# --- the query (pure over entries) ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Filters:
    level: str = ""
    logger: str = ""
    test: Callable[[str], bool] | None = None

    def eligible(self, e: Entry) -> bool:
        floor = LEVELS.index(self.level) if self.level in LEVELS else 0
        if LEVELS.index(e.level if e.level in LEVELS else "INFO") < floor:
            return False
        return not self.logger or (e.logger or "").startswith(self.logger)

    def matches(self, e: Entry) -> bool:
        if self.test is None:
            return False
        return any(self.test(x) for x in (e.message, e.logger or "", *e.traceback))


def window(range_name: str, start: str, end: str, now: datetime) -> tuple[datetime, datetime]:
    """A query's time window: a named range ending now, or ``from`` / ``to`` (ISO; a naive time is the panel's)."""
    if range_name and range_name != "custom":
        if range_name not in RANGES:
            raise Refused(f"range must be one of {', '.join(RANGES)} or from / to")
        return now - RANGES[range_name], now

    def parse(text: str, default: datetime) -> datetime:
        if not text:
            return default
        try:
            when = datetime.fromisoformat(text)
        except ValueError:
            raise Refused(f"not a time: {text!r}") from None
        return when if when.tzinfo else when.replace(tzinfo=now.tzinfo)

    lo, hi = parse(start, now - RANGES["1h"]), parse(end, now)
    if lo > hi:
        raise Refused("from is after to")
    return max(lo, now - RANGE_MAX), hi


def merge(groups: Iterable[list[Entry]], order: list[str]) -> list[Entry]:
    """Every source's entries in one list by time (ties: the sources' order, then each file's own order)."""
    rank = {sid: i for i, sid in enumerate(order)}
    out = [e for g in groups for e in g]
    out.sort(key=lambda e: (e.when, rank.get(e.src, 0), e.seq))
    return out


def select(entries: list[Entry], f: Filters, *, start: datetime, end: datetime, at: datetime | None = None,
           limit: int = LINES_MAX, matches_max: int = MATCH_MAX) -> dict[str, Any]:
    """The answer's rows over the merged entries. Each row is ``{"entry": Entry, "match": bool, "at": bool}`` or a
    ``{"gap": N}`` of hidden lines.

    - ``at``: the :data:`AT_SPAN` eligible lines before and after the moment (the one nearest it marked);
    - a pattern: each match with the :data:`CONTEXT` lines of its own source before and after it, the eligible lines
      between the shown ones folded into gaps; at most ``matches_max`` matches;
    - neither: the newest ``limit`` eligible lines of the window.
    """
    rows: list[dict[str, Any]] = []
    if at is not None:
        pool = [e for e in entries if f.eligible(e)]
        if not pool:
            return {"rows": [], "matches": 0, "more": False}
        near = min(range(len(pool)), key=lambda i: (abs((pool[i].when - at).total_seconds()), i))
        lo, hi = max(0, near - AT_SPAN), min(len(pool), near + AT_SPAN + 1)
        rows = [{"entry": pool[i], "match": f.matches(pool[i]), "at": i == near} for i in range(lo, hi)]
        return {"rows": rows, "matches": sum(r["match"] for r in rows), "more": lo > 0 or hi < len(pool)}
    pool = [e for e in entries if start <= e.when <= end and f.eligible(e)]
    if f.test is None:
        shown = pool[-limit:]
        return {"rows": [{"entry": e, "match": False, "at": False} for e in shown], "matches": 0,
                "more": len(pool) > len(shown)}
    hits = [i for i, e in enumerate(pool) if f.matches(e)]
    more = len(hits) > matches_max
    hits = hits[-matches_max:] if more else hits
    by_src: dict[str, list[int]] = {}
    for i, e in enumerate(pool):
        by_src.setdefault(e.src, []).append(i)
    pos = {i: k for idxs in by_src.values() for k, i in enumerate(idxs)}
    keep: set[int] = set()
    for i in hits:
        mine = by_src[pool[i].src]
        k = pos[i]
        keep.update(mine[max(0, k - CONTEXT):k + CONTEXT + 1])
    hit_set = set(hits)
    last = -1
    for i in sorted(keep):
        if i - last > 1:
            rows.append({"gap": i - last - 1})
        rows.append({"entry": pool[i], "match": i in hit_set, "at": False})
        last = i
    if rows and last < len(pool) - 1:
        rows.append({"gap": len(pool) - 1 - last})
    return {"rows": rows, "matches": len(hits), "more": more}


def view_rows(result: dict[str, Any], redact: Callable[[str], str]) -> list[dict[str, Any]]:
    return [r if "gap" in r else r["entry"].view(redact) | {"match": r["match"], "at": r["at"]}
            for r in result["rows"]]


def as_text(rows: list[dict[str, Any]]) -> str:
    """The download: one line per entry (``time level src logger: message``), its traceback indented under it."""
    out: list[str] = []
    for r in rows:
        if "gap" in r:
            out.append(f"… {r['gap']} lines hidden")
            continue
        head = " ".join(x for x in (r["ts"].replace("T", " ")[:19], r["level"] or "-", r["src"]
                                    + (f"/{r['service']}" if r.get("service") else "")) if x)
        out.append(f"{head} {r['logger'] + ': ' if r['logger'] else ''}{r['message']}")
        out += [f"    {x}" for x in r["traceback"]]
    return "\n".join(out) + ("\n" if out else "")


# --- the follow (the live tail's reader) ----------------------------------------------------------------------------


MARK_BYTES = 512  # what a followed file's cursor remembers of the bytes before it
MARK_MIN = 24  # a shorter rest of it names no place (a dated line is longer)


def mark_before(path: Path, offset: int) -> bytes:
    """The bytes right before ``offset`` — how a cursor finds its place again in a file that was cut."""
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, offset - MARK_BYTES))
            return fh.read(min(offset, MARK_BYTES))
    except OSError:
        return b""


def find_place(fh, offset: int, mark: bytes) -> int | None:
    """Where the next unread byte of a followed file is: ``offset`` while the bytes before it are still ``mark``. A file cut
    from its start (v5.9.2: the instance trims its logs to their last days) keeps its newest lines, so the place is right
    after the mark, or after what the cut left of it. ``None`` when nothing of it is there: another file, read from its
    start."""
    fh.seek(max(0, offset - len(mark)))
    if mark and fh.read(len(mark)) == mark:
        return offset
    size = fh.seek(0, os.SEEK_END)
    start = max(0, size - FILE_READ_MAX)
    fh.seek(start)
    data = fh.read(size - start)
    while len(mark) >= MARK_MIN:
        at = data.rfind(mark)
        if at >= 0:
            return start + at + len(mark)
        cut = mark.find(b"\n")
        mark = mark[cut + 1:] if cut >= 0 else b""  # the cut took whole lines: try without the oldest one
    return None


@dataclass
class _FileCursor:
    offset: int
    rest: bytes = b""
    after: datetime | None = None  # a read back: its first read keeps the entries from this moment on
    head: bool = False  # the read back began inside a line: its first bytes up to a newline are dropped
    mark: bytes = b""  # the bytes read right before the offset (:func:`find_place`)


class Follower:
    """New entries of the chosen sources since it was made: each file by its offset (a file that was trimmed goes on from
    the same line, a truncated or replaced one is read from its start), each container by ``since`` with the lines already seen skipped.
    :meth:`poll` returns the new entries in time order; a line that continues one already sent comes as an entry with
    ``cont`` set, so the page adds it to that line.

    ``after`` (the newest moment the page already holds) makes the first poll begin there instead of now: a file reads
    back its newest :data:`BACK_READ` bytes and keeps the entries from ``after`` on, a container reads ``since``
    ``after`` — the lines written between the page's answer and the stream, or in a reconnect's wait, are not lost
    (code review #16). ``after`` is at most :data:`BACK_MAX` before now; its whole second comes again (the page drops
    the lines it holds)."""

    READ_MAX = 1_000_000  # the most bytes one poll reads from one file
    BACK_READ = 256_000  # the most bytes a read back takes from one file
    BACK_MAX = timedelta(hours=1)  # the oldest moment a read back begins at

    def __init__(self, chosen: list[Source], runner: ct.ContainerRunner, *, now: datetime,
                 after: datetime | None = None) -> None:
        self.chosen = chosen
        self.runner = runner
        self.tz = now.tzinfo
        self.files: dict[str, _FileCursor] = {}
        self.ctr_since: dict[tuple[str, str], datetime] = {}
        self.ctr_seen: dict[tuple[str, str], set[str]] = {}
        if after is not None:
            after = min(max(after, now - self.BACK_MAX), now)
        for s in chosen:
            if s.path is not None:
                try:
                    size = s.path.stat().st_size
                except OSError:
                    size = 0
                start = max(0, size - self.BACK_READ) if after is not None else size
                self.files[s.id] = _FileCursor(start, after=after, head=after is not None and start > 0,
                                               mark=mark_before(s.path, start))
            elif s.name != "deploy":
                for pair in container_services(s):
                    self.ctr_since[pair] = (after or now).astimezone(UTC)
                    self.ctr_seen[pair] = set()

    def _file(self, s: Source) -> list[Entry]:
        cur = self.files[s.id]
        try:
            size = s.path.stat().st_size  # type: ignore[union-attr]
        except OSError:
            return []
        if size == cur.offset or not size:  # (empty: being cut right now, or truncated — the next line tells)
            return []
        try:
            with open(s.path, "rb") as fh:  # type: ignore[arg-type]
                place = find_place(fh, cur.offset, cur.mark) if cur.offset else 0
                if place is None:  # truncated or replaced: read it from its start
                    place, cur.rest, cur.head, cur.mark = 0, b"", False, b""
                fh.seek(place)
                data = fh.read(self.READ_MAX)
        except OSError:
            return []
        cur.offset, cur.mark = place + len(data), (cur.mark + data)[-MARK_BYTES:]
        data = cur.rest + data
        if cur.head:  # a read back began inside a line: the entries start after its end
            first = data.find(b"\n")
            if first < 0:
                cur.rest = b""
                return []
            data, cur.head = data[first + 1:], False
        cut = data.rfind(b"\n")
        if cut < 0:
            cur.rest = data
            return []
        cur.rest, data = data[cut + 1:], data[:cut + 1]
        text = data.decode("utf-8", errors="replace")
        lead: list[str] = []
        lines = text.splitlines()
        if s.name != "mood":  # continuation lines at the start belong to a line already sent
            probe = rd._LOG_LINE if s.name != "deploy" else _DEPLOY_LINE
            while lines and not probe.match(lines[0].rstrip()):
                if lines[0].strip():
                    lead.append(lines[0].rstrip())
                lines.pop(0)
        out = parse_text(s, "\n".join(lines), self.tz)
        if cur.after is not None:  # a read back: only the moment the page holds on, no older line's continuation
            out, lead, cur.after = [e for e in out if e.when >= cur.after], [], None
        if lead:
            first = out[0].when if out else datetime.now(self.tz)
            out.insert(0, Entry(first, s.id, "", traceback=lead, seq=-1))
            out[0].level = "CONT"
        return out

    def _container(self, s: Source) -> list[Entry]:
        out: list[Entry] = []
        for pair in container_services(s):
            since = self.ctr_since[pair]
            lines = self.runner.logs(pair[0], pair[1], ct.LOG_TAIL_MAX, since=int(since.timestamp()),
                                     timestamps=True)
            seen = self.ctr_seen[pair]
            fresh: list[tuple[datetime, str]] = []
            for line in lines:
                m = _DOCKER_STAMP.match(line)
                when = docker_when(m[1], m[2], m[3]) if m else None
                if when is None or when < since or line in seen:
                    continue  # Docker's `since` is whole seconds: the lines already sent come again
                fresh.append((when, line))
            if fresh:
                newest = max(w for w, _ in fresh)
                self.ctr_seen[pair] = ({x for w, x in fresh if w == newest} if newest > since
                                       else seen | {x for _, x in fresh})
                self.ctr_since[pair] = newest
            out += parse_docker([x for _, x in fresh], s.id, self.tz, service=pair[1])
        return out

    def poll(self, *, containers: bool = True) -> list[Entry]:
        found: list[list[Entry]] = []
        for s in self.chosen:
            if s.path is not None:
                found.append(self._file(s))
            elif containers and s.name != "deploy":
                found.append(self._container(s))
        return merge(found, [s.id for s in self.chosen])


def stream_rows(entries: list[Entry], f: Filters, redact: Callable[[str], str]) -> list[dict[str, Any]]:
    """The live tail's rows: a continuation of a line already sent (``cont``) passes as it is; a line passes the level
    and logger filters, and the pattern when there is one."""
    out = []
    for e in entries:
        if e.level == "CONT":
            out.append(e.view(redact) | {"level": None, "cont": True})
        elif f.eligible(e) and (f.test is None or f.matches(e)):
            out.append(e.view(redact) | {"match": f.test is not None})
    return out
