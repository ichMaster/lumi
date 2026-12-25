"""Bounded log retention: trim a log file in-place to entries from the last N days.

Run at start and every few hours by whichever process owns the data root — the server (``server/__main__.py``, v5.9.2) or
the in-process TUI — so the logs beside the store don't grow unbounded. The rewrite truncates the **same inode** (not a
rename) and writes with ``O_APPEND``, so a process appending concurrently (the server's threads, the Telegram daemons in
their own containers) keeps its file descriptor valid and continues at EOF; what it appended while the lines were being
chosen is kept too. Best-effort — never raises; a malformed line is simply kept.

A line's date is read from whichever of the three shapes it has: a leading ``YYYY-MM-DD`` (lumi.log, the daemons' logs), a
``===== YYYY-MM-DD =====`` block marker (mood.log), or a ``"ts": "YYYY-MM-DD`` JSON field (the ``.jsonl`` files). A line
with no date (a traceback/continuation) inherits the prior line's keep state, so multi-line records aren't split.
"""

from __future__ import annotations

import os
import re
from datetime import date, timedelta
from pathlib import Path

LOG_RETENTION_DAYS = 10  # keep this many days of each log
LEDGER_RETENTION_DAYS = 400  # …and of the two ledgers below, as long as the admin panel keeps its daily rollups

# What is trimmed in the data root. Never here: outbox.jsonl / inbox.jsonl (the message BUS, pointer-consumed),
# actions.jsonl (the trash is restored from it) and usage-ledger.jsonl (one row per session, the usage report's history).
LOG_FILES = ("lumi.log", "mood.log", "cache-log.jsonl", "tool-log.jsonl", "telegram-inbound.log", "telegram-outbound.log")
# v5.1's records of the paid calls and of her tools: small, and the panel's Gallery reads a picture's model and when she
# sent it from them, its History a reply's tools (v5.7, v5.9)
LEDGER_FILES = ("media-ledger.jsonl", "tools.jsonl")

_LEADING_DATE = re.compile(rb"(\d{4}-\d{2}-\d{2})")
_BLOCK_DATE = re.compile(rb"=====\s*(\d{4}-\d{2}-\d{2})")
_TS_DATE = re.compile(rb'"ts":\s*"(\d{4}-\d{2}-\d{2})')


def _line_date(line: bytes) -> str | None:
    """The ``YYYY-MM-DD`` of a log line, or ``None`` for a continuation line (no date of its own)."""
    m = _LEADING_DATE.match(line) or _BLOCK_DATE.match(line) or _TS_DATE.search(line)
    return m.group(1).decode("ascii") if m else None


def _read_rest(fd: int) -> bytes:
    """Everything from the descriptor's position to the file's end."""
    parts = []
    while chunk := os.read(fd, 1 << 20):
        parts.append(chunk)
    return b"".join(parts)


def trim_log_days(path: str | Path, days: int = LOG_RETENTION_DAYS, *, today: date | None = None) -> bool:
    """Trim ``path`` in-place to lines dated within the last ``days`` days. Returns True if it rewrote.

    No-op (leaves the file and its inode untouched) when the file is missing, has no dated line, or nothing is older than
    the cutoff. Continuation lines (no date) inherit the prior line's keep state. Never raises."""
    cutoff = ((today or date.today()) - timedelta(days=days)).isoformat()
    try:
        fd = os.open(path, os.O_RDWR | os.O_APPEND)
    except OSError:
        return False
    try:
        keep, dropped, dated = False, False, False
        kept: list[bytes] = []
        for line in _read_rest(fd).splitlines(keepends=True):
            d = _line_date(line)
            if d is not None:
                keep, dated = d >= cutoff, True
            if keep:
                kept.append(line)
            else:
                dropped = True
        if not (dropped and dated):
            return False  # already within the window (or not a dated log) — don't churn the file
        left = memoryview(b"".join(kept) + _read_rest(fd))  # + what was appended while the lines were being chosen
        os.ftruncate(fd, 0)  # the same inode; every O_APPEND writer, this one included, continues at EOF
        while left:
            left = left[os.write(fd, left):]
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def trim_lumi_logs(state_dir: str | Path, days: int = LOG_RETENTION_DAYS, *, today: date | None = None) -> int:
    """Trim every known log under ``state_dir`` to the last ``days`` days, and the two ledgers to
    :data:`LEDGER_RETENTION_DAYS`; return how many files were rewritten."""
    d = Path(state_dir)
    return (sum(trim_log_days(d / name, days, today=today) for name in LOG_FILES)
            + sum(trim_log_days(d / name, LEDGER_RETENTION_DAYS, today=today) for name in LEDGER_FILES))
