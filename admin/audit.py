"""The audit (v2.11, LUMI-261; one stream with its sources and its chain, v5.4 LUMI-357).

Every change to an instance is one JSON line in ``~/lumi/admin/audit.jsonl``::

    {ts, source, action, instance, agent, target, changes, result, client?, prev}

- ``source`` — ``panel`` (the panel's own actions, refusals included, with the ``client``: the request's address and
  browser), ``agent`` (the deploy agent's deploys, confirms and rollbacks), ``outside`` (a settings file changed
  outside the panel), ``window`` (the owner's actions in the window), ``docker`` (a container started, stopped or
  restarted outside the panel). A v2.11 line has none and reads as ``panel``.
- ``changes`` is what the editor or the watcher reports (``{key: [old, new]}`` for a plain setting, ``{key:
  "(secret)"}`` for a secret — :func:`admin.edit.changed`), so a secret value never reaches the line; a ``redact``
  function (the instances' current secret values and the panel's own → ``•••``) runs over every line as well.
- ``result`` is ``done``, ``refused: <why>`` or ``failed: <why>``.
- **The chain:** ``prev`` is the SHA-256 (hex) of the line written before it — its UTF-8 bytes without the newline.
  The last line's hash, the **head**, is kept in ``audit-head.json`` beside the log (``0600``) with the last verify's
  result, so an edit of the last line is found too. The first chained line's ``prev`` is the hash of the last v2.11
  line; the lines before it stay as they were ("before the chain").
- **Retention:** past :data:`MAX_BYTES` the generations shift (``audit.jsonl`` → ``.1`` → … → ``.11``), at most
  :data:`GENERATIONS` kept; the next line's ``prev`` is still the hash of the line written before it, so the chain
  crosses the cut. The oldest kept line's predecessor is gone — it is the chain's start (``since``).
- **Verify** walks the kept generations oldest first and names the first line that doesn't follow the line before it
  (an edited line breaks the chain at the line after it; a removed or an inserted line where the chain no longer
  fits; an edited last line at the head).

Lines are appended under one lock (read the head → hash → append → the new head).
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import os
import re
import threading
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

AUDIT_FILE = "audit.jsonl"
HEAD_FILE = "audit-head.json"
MAX_BYTES = 2_000_000
GENERATIONS = 12  # the current file and eleven rotated ones: 12 × 2 MB
SOURCES = ("panel", "agent", "outside", "window", "docker")
RESULTS = ("done", "refused", "failed")
READ_MAX = 1000  # the most entries one read answers
EXPORT_MAX = 20_000  # the most entries one export holds
AFTER_MAX = 5_000  # v5.4: the most entries a change rule reads behind its position in one run
CSV_COLUMNS = ("ts", "source", "instance", "agent", "action", "target", "result", "changes", "client", "hash")


def _now() -> datetime:
    return datetime.now().astimezone()


def line_hash(line: str) -> str:
    """The SHA-256 of one line as written (UTF-8, no newline)."""
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def result_word(result: Any) -> str:
    """``done`` / ``refused`` / ``failed`` — the result's first word (``done; restart {...}`` is ``done``)."""
    m = re.match(r"[a-z]+", str(result or ""))
    return m.group(0) if m else ""


def _one_of(value: str | Iterable[str] | None) -> set[str] | None:
    """A filter's value → the set it accepts; none given → ``None`` (no filter)."""
    if not value:
        return None
    return {value} if isinstance(value, str) else set(value)


def _when(ts: Any) -> datetime | None:
    """An entry's time; one without an offset (a hand-written or foreign line) in the panel's zone (code review #6)."""
    try:
        when = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.astimezone()


class Audit:
    """The append-only, chained audit stream of one panel (``path`` in its writable folder)."""

    def __init__(self, path: Path, *, clock: Callable[[], datetime] = _now, max_bytes: int = MAX_BYTES,
                 generations: int = GENERATIONS) -> None:
        self.path = Path(path)
        self.head_path = self.path.with_name(HEAD_FILE)
        self.clock = clock
        self.max_bytes = max_bytes
        self.generations = max(1, generations)
        self._lock = threading.Lock()
        self._head: str | None = None
        self._head_loaded = False

    # --- the files ----------------------------------------------------------------------------------------------

    def generation(self, n: int) -> Path:
        """The current file (0) or a rotated one (``audit.jsonl.<n>``)."""
        return self.path if n == 0 else self.path.with_name(f"{self.path.name}.{n}")

    @staticmethod
    def _lines(path: Path) -> list[str]:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return []
        return text.removesuffix("\n").split("\n") if text else []  # "\n" alone ends a line: a text may hold U+2028 (v5.8)

    def _head_file(self) -> dict[str, Any]:
        try:
            data = json.loads(self.head_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_head(self, **fields: Any) -> None:
        data = self._head_file() | fields
        tmp = self.head_path.with_name(self.head_path.name + ".tmp")
        self.head_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, json.dumps(data, ensure_ascii=False).encode("utf-8"))
        finally:
            os.close(fd)
        os.replace(tmp, self.head_path)

    def _last_line(self) -> str | None:
        for n in range(self.generations):
            lines = self._lines(self.generation(n))
            if lines:
                return lines[-1]
        return None

    def head(self) -> str | None:
        """The last line's hash. From ``audit-head.json`` when it is there — so an edited last line is found, never
        re-anchored; a head one line behind (the panel stopped between the line and the head) moves to that line when
        it chains to it; no head file — the last line's hash (the v2.11 log, or a lost file)."""
        if not self._head_loaded:
            stored = self._head_file().get("hash")
            last = self._last_line()
            if isinstance(stored, str) and stored:
                head = stored
                if last is not None:
                    with contextlib.suppress(ValueError, AttributeError):
                        if json.loads(last).get("prev") == stored:
                            head = line_hash(last)
            else:
                head = line_hash(last) if last is not None else None
            self._head, self._head_loaded = head, True
        return self._head

    # --- the writer ---------------------------------------------------------------------------------------------

    def _rotate(self) -> None:
        for n in range(self.generations - 1, 0, -1):
            older = self.generation(n - 1)
            if older.exists():
                os.replace(older, self.generation(n))

    def record(self, action: str, instance: str | None, target: str = "", *, changes: dict | None = None,
               result: str = "done", redact: Callable[[str], str] | None = None, source: str = "panel",
               agent: str | None = None, client: dict | None = None, ts: str | None = None) -> dict[str, Any]:
        """Append one entry, chained to the line before it; returns it as written (with its ``hash``)."""
        if source not in SOURCES:
            raise ValueError(f"unknown audit source {source!r}")
        entry: dict[str, Any] = {"ts": ts or self.clock().isoformat(timespec="seconds"), "source": source,
                                 "action": action, "instance": instance, "agent": agent, "target": target,
                                 "changes": changes or {}, "result": result}
        if client:
            entry["client"] = client
        text = json.dumps(entry, ensure_ascii=False, default=str)
        if redact is not None:
            text = redact(text)
        entry = json.loads(text)
        with self._lock:
            entry["prev"] = self.head()
            line = json.dumps(entry, ensure_ascii=False)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(FileNotFoundError):
                if self.path.stat().st_size + len(line) > self.max_bytes:
                    self._rotate()
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, (line + "\n").encode("utf-8"))
            finally:
                os.close(fd)
            self._head = line_hash(line)
            self._save_head(hash=self._head)
        return entry | {"hash": self._head}

    # --- reading ------------------------------------------------------------------------------------------------

    def _newest_first(self) -> Iterator[tuple[int, int, str]]:
        """Every kept line, newest first: (generation, its 1-based line number, the line)."""
        for n in range(self.generations):
            lines = self._lines(self.generation(n))
            for i in range(len(lines) - 1, -1, -1):
                yield n, i + 1, lines[i]

    def entries(self, *, source: str | Iterable[str] | None = None, instance: str | None = None,
                agent: str | None = None, action: str | None = None, result: str | Iterable[str] | None = None,
                start: datetime | None = None, end: datetime | None = None, q: str | None = None,
                before: str | None = None, limit: int = READ_MAX) -> tuple[list[dict[str, Any]], bool]:
        """The entries newest first that pass every filter given — the source (a v2.11 line is ``panel``; one, or
        several — v5.4 LUMI-360), the instance, the agent, the action, the result's first word (one or several), a
        time range, a text (case-insensitive, in the line as written — already redacted) — after the entry whose hash
        is ``before`` (paging); each with its ``hash``, ``generation`` and ``line``. Also whether more were left."""
        needle = q.casefold() if q else None
        sources, results = _one_of(source), _one_of(result)
        out: list[dict[str, Any]] = []
        passed = before is None
        for gen, num, line in self._newest_first():
            digest = line_hash(line)
            if not passed:
                passed = digest == before
                continue
            if needle is not None and needle not in line.casefold():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            entry.setdefault("source", "panel")
            if sources is not None and entry.get("source") not in sources:
                continue
            if instance and entry.get("instance") != instance:
                continue
            if agent and entry.get("agent") != agent:
                continue
            if action and entry.get("action") != action:
                continue
            if results is not None and result_word(entry.get("result")) not in results:
                continue
            if start is not None or end is not None:
                when = _when(entry.get("ts"))
                if when is None or (start is not None and when < start) or (end is not None and when > end):
                    continue
            if len(out) >= limit:
                return out, True
            out.append(entry | {"hash": digest, "generation": gen, "line": num})
        return out, False

    def after(self, digest: str | None, limit: int = AFTER_MAX) -> tuple[list[dict[str, Any]], str | None, bool]:
        """v5.4 (LUMI-359): the entries written after the one whose hash is ``digest``, oldest first (each with its
        ``hash``), the newest entry's hash — the next position — and whether the position was found. ``None``: no
        position yet — nothing read, the stream's end returned (``""`` when the stream is empty, which reads from its
        start next time). ``""``: every kept entry. A position no longer among the kept lines (or more than ``limit``
        entries behind) → nothing, the stream's end, ``False``."""
        newer: list[dict[str, Any]] = []
        newest: str | None = None
        for _gen, _num, line in self._newest_first():
            h = line_hash(line)
            newest = newest or h
            if digest is None:
                return [], newest, True
            if h == digest:
                return newer[::-1], newest, True
            if len(newer) >= limit:
                return [], newest, False
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entry.setdefault("source", "panel")
                newer.append(entry | {"hash": h})
        if digest == "":
            return newer[::-1], newest or "", True
        return [], newest or "", digest is None

    def read(self, limit: int = 200, instance: str | None = None) -> list[dict[str, Any]]:
        """The v2.11 read: the newest lines first, optionally one instance's."""
        return self.entries(instance=instance, limit=limit)[0]

    # --- verify ---------------------------------------------------------------------------------------------------

    def verify(self) -> dict[str, Any]:
        """Walk the kept generations oldest first; the result is saved with the head (the banner's "verified at")."""
        with self._lock:
            head = self.head()
            entries = chained = 0
            since = None
            prev_line: str | None = None
            prev_at: tuple[int, int] | None = None
            broken: dict[str, Any] | None = None
            for n in range(self.generations - 1, -1, -1):
                for i, line in enumerate(self._lines(self.generation(n)), start=1):
                    entries += 1
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        entry = None
                    if since is None and isinstance(entry, dict):
                        since = entry.get("ts")
                    has_prev = isinstance(entry, dict) and "prev" in entry
                    if broken is None and (has_prev or chained):
                        if not has_prev:
                            broken = {"generation": n, "line": i, "after": prev_at, "why": "an unchained line"}
                        elif prev_line is not None and entry["prev"] != line_hash(prev_line):
                            broken = {"generation": n, "line": i, "after": prev_at,
                                      "why": "it doesn't follow the line before it",
                                      "ts": entry.get("ts")}
                    if has_prev:
                        chained += 1
                    prev_line, prev_at = line, {"generation": n, "line": i}
            last_hash = line_hash(prev_line) if prev_line is not None else None
            if broken is None and head is not None and last_hash != head:
                broken = {"generation": (prev_at or {}).get("generation"), "line": (prev_at or {}).get("line"),
                          "after": None, "why": "the last line isn't the one the panel wrote"}
            result = {"ok": broken is None, "at": self.clock().isoformat(timespec="seconds"), "entries": entries,
                      "chained": chained, "since": since, "last_hash": head, "broken": broken}
            self._save_head(verify=result)
        return result

    def chain(self) -> dict[str, Any]:
        """What the banner shows without walking the log: the last verify's result and the head."""
        return {"verified": self._head_file().get("verify"), "last_hash": self.head()}

    # --- export -----------------------------------------------------------------------------------------------------

    @staticmethod
    def as_jsonl(rows: list[dict[str, Any]]) -> str:
        return "".join(json.dumps({k: v for k, v in r.items() if k not in ("generation", "line")},
                                  ensure_ascii=False) + "\n" for r in rows)

    @staticmethod
    def as_csv(rows: list[dict[str, Any]]) -> str:
        buf = io.StringIO()
        out = csv.writer(buf, lineterminator="\n")
        out.writerow(CSV_COLUMNS)
        for r in rows:
            out.writerow([r.get(c) if c not in ("changes", "client") else
                          (json.dumps(r.get(c), ensure_ascii=False) if r.get(c) else "") for c in CSV_COLUMNS])
        return buf.getvalue()
