"""Idle nudge (v0.4) — a hidden self-started turn after a long silence.

Pure, clock-driven helpers (testable, **no sleeps**): :func:`should_nudge` decides
if it's time; :func:`load_nudges` reads the authored openers. The TUI runs the
chosen opener through the normal turn **as a hidden user message** — the line is
never displayed, only Лілі's reply — so she appears to speak first.
"""

from __future__ import annotations

import random
from datetime import datetime
from pathlib import Path


def load_nudges(path: str | Path) -> list[str]:
    """Read the authored openers (one per line; ``#`` lines are comments)."""
    p = Path(path)
    return parse_nudges(p.read_text(encoding="utf-8")) if p.is_file() else []


def parse_nudges(text: str) -> list[str]:
    """The openers in a file's text (v5.6: the panel checks a text before it is a file)."""
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def pick_nudge_index(count: int, last: int) -> int:
    """A random opener index in ``range(count)``, avoiding ``last`` (no immediate repeat)."""
    if count <= 1:
        return 0
    return random.choice([i for i in range(count) if i != last])


def _in_quiet_hours(now: datetime, quiet: tuple[int, int]) -> bool:
    start, end = quiet
    if start == end:
        return False
    hour = now.hour
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end  # wraps past midnight


def should_nudge(
    last_activity: datetime,
    now: datetime,
    interval_s: int,
    quiet_hours: tuple[int, int] | None = None,
) -> bool:
    """True if it's been ``interval_s`` since ``last_activity`` (and not quiet hours)."""
    if quiet_hours and _in_quiet_hours(now, quiet_hours):
        return False
    return (now - last_activity).total_seconds() >= interval_s


def proactive_due(
    last_activity: datetime,
    last_fired: datetime,
    now: datetime,
    interval_s: int,
    quiet_hours: tuple[int, int] | None = None,
) -> bool:
    """True if a proactive mechanism (idle nudge / proactive think) is due.

    Due means idle since **both** the last real input (``last_activity``) **and** its **own**
    last fire (``last_fired``) for ``interval_s``. Because each mechanism keeps its own
    ``last_fired``, two of them pace **independently** — one firing never resets the other's
    idle clock, so a short-fuse think can't starve a long-fuse nudge (and vice-versa).
    """
    return should_nudge(max(last_activity, last_fired), now, interval_s, quiet_hours)
