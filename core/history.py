"""v5.7 (LUMI-371): the conversation as pages — one user's stored messages for a client that reads them.

:func:`history_page` is pure: it takes the messages ``Repository.messages_for`` returned (one user's, never another's)
and the records of ``tools.jsonl``, and answers one page, newest first. The server maps it to ``GET /v1/history``; the
admin panel's History view draws it.

What a page never holds:

* **a hidden seed** — a turn she starts herself is stored as a pair whose ``user`` text is the directive she was given
  («(ти щойно подумала: …»), not the owner's words. It is left out and never searched; her line says ``own: true``;
* **her reasoning and the machine's markup** — neither belongs to a reply; an old one that still holds a ``<think>``
  block, a leading time stamp, a reply tag or a tool call spelled out as text is read without them (the stored record is
  never changed). Every other ``<…>`` and ``[…]`` is her own words — HTML, ``List<String>``, a song's ``[Chorus]``;
* **the room's lines** — they are in the space's own store, which nothing here opens.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta, tzinfo
from datetime import date as _date
from functools import cache
from typing import Any

from core.clock import strip_leading_stamp
from core.prompt import split_emotion, split_intent, split_reasoning, split_style
from core.repository import Message
from core.scheduler import spoken_seed
from core.thoughts import decode_thought_cursor, encode_thought_cursor

HISTORY_PAGE_MAX = 100  # messages a page holds
HISTORY_TEXT_MAX = 16_000  # characters of one message (the rest → "cut")
HISTORY_QUERY_MAX = 200  # characters of a search
HISTORY_SEARCH_DAYS = 30  # a search's window unless all time is asked for
CHANNEL_NONE = "none"  # a message without a channel: older than v5.1, or a turn of her own
HISTORY_CHANNELS = ("window", "tui", "cli", "api", "telegram", CHANNEL_NONE)

# What models wrote into old replies beside the reply's own tags: a call spelled out as text, reasoning in a tag of the
# model's own — gone with what it holds — and the state's markup, whose marker alone goes.
_BLOCK = r"tools?[._]\w+|tool_code|api_(?:call|response)|function_calls?|invoke|parameter|t_think|think\w*|thoughts?"
_BLOCK_RE = re.compile(rf"<({_BLOCK})\b[^<>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_MARKER_RE = re.compile(rf"</?(?:{_BLOCK}|state|relation|intensity|emation)\b[^<>\n]*(?:>|\Z)", re.IGNORECASE)


@cache
def _seed_starts() -> tuple[str, ...]:
    """How the seeds stored before v5.7 begin: a thought she went on to say, the v0.4 idle nudge (June 2026)."""
    return spoken_seed("\0").split("\0")[0], "це меседж щоб ти написала перша"


def _instant(ts: str) -> datetime:
    """A stored stamp as an aware instant (a naive one is the server's local time; an unreadable one sorts first)."""
    try:
        return datetime.fromisoformat(ts).astimezone(UTC)
    except (TypeError, ValueError, OverflowError):  # OverflowError: a stamp at the very edge of the calendar
        return datetime(1970, 1, 1, tzinfo=UTC)


def _key(when: datetime) -> str:
    return when.isoformat(timespec="microseconds")


def _is_seed(m: Message) -> bool:
    """Whether a ``user`` message is the hidden seed of her own turn: marked since v5.7, known by its words before."""
    return m.role == "user" and (m.own is True or (m.channel is None and m.text.startswith(_seed_starts())))


def shown_text(m: Message) -> str:
    """A message's text as it is read: the owner's unchanged, hers without a stamp, reasoning, the reply's tags and the
    machine's markup. One that was nothing else reads ``…``."""
    if m.role == "user" or not m.text:
        return m.text
    text = split_reasoning(strip_leading_stamp(m.text))[1]
    for split in (split_emotion, split_intent, split_style):
        text = split(text)[1]
    clean = _MARKER_RE.sub("", _BLOCK_RE.sub("", text))
    if clean != text:
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(line.rstrip() for line in clean.split("\n")))
    return text.strip() or "…"


def _day_end(day: str, zone: tzinfo | None) -> str:
    """The key of the first instant after ``day`` in ``zone`` (``None`` — the server's)."""
    try:
        nxt = _date.fromisoformat(day) + timedelta(days=1)
        return _key(datetime(nxt.year, nxt.month, nxt.day, tzinfo=zone).astimezone(UTC))
    except OverflowError:  # 9999-12-31: every message is on or before it
        return "~"


def _checked_day(day: str) -> str:
    try:
        if len(day) == 10 and _date.fromisoformat(day).isoformat() == day:
            return day
    except ValueError:
        pass
    raise ValueError("not a date (YYYY-MM-DD)")


def _tools_by_turn(records: Iterable[dict[str, Any]], turns: set[str]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        turn = r.get("turn_id")
        if isinstance(turn, str) and turn in turns:
            ms = r.get("ms")
            out.setdefault(turn, []).append({
                "tool": str(r.get("tool") or "?"), "outcome": str(r.get("outcome") or "?"),
                "ms": ms if isinstance(ms, int | float) else None, "input": str(r.get("input") or "")})
    return out


def history_page(messages: Sequence[Message], tools: Sequence[dict[str, Any]] = (), *, now: datetime,
                 before: str | None = None, limit: int = HISTORY_PAGE_MAX, date: str | None = None,
                 channels: Sequence[str] = (), query: str = "", all_time: bool = False,
                 zone: tzinfo | None = None) -> dict[str, Any]:
    """One page of the conversation, newest first: ``{items, next, next_day, search, tools_from}``.

    - ``items`` — ``[{when, role, text, cut, emotion, intensity, move, channel, pictures, tools, own}]``, at most
      ``limit`` (1..100). ``when`` is in ``zone`` (``None`` — the server's); ``tools`` are the reply's calls in order,
      ``[{tool, outcome, ms, input}]``, joined by the stamp both messages of the turn carry;
    - ``next`` — an opaque cursor for the older page (``before``), ``None`` when nothing older matches; ``next_day`` —
      that older message's date. The cursor names a message by its instant and its place among equal ones, so a message
      written meanwhile never shifts it;
    - ``date`` (used only without ``before``) starts at the newest message on or before that day's end;
    - ``channels`` — any of :data:`HISTORY_CHANNELS`; empty = all;
    - ``query`` — a substring of the text whatever its case, over the last :data:`HISTORY_SEARCH_DAYS` days unless
      ``all_time``. Then ``search`` is ``{matches, messages, days}``: how many match, how many were searched, the
      window (``None`` — all time); else ``None``;
    - ``tools_from`` — the oldest tool record's time (the ledger keeps ten days), or ``None``.

    A malformed cursor, a ``limit`` outside 1..100, a bad date, an unknown channel or a longer query is a
    :class:`ValueError`."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= HISTORY_PAGE_MAX:
        raise ValueError(f"limit is 1..{HISTORY_PAGE_MAX}")
    wanted = {c for c in channels if c}
    if unknown := sorted(wanted - set(HISTORY_CHANNELS)):
        raise ValueError(f"unknown channel {unknown[0]!r} (one of {', '.join(HISTORY_CHANNELS)})")
    needle = query.strip().casefold()
    if len(query) > HISTORY_QUERY_MAX:
        raise ValueError(f"the search is at most {HISTORY_QUERY_MAX} characters")
    if date:
        _checked_day(date)

    stream = sorted(((_key(_instant(m.ts)), m) for m in messages), key=lambda pair: pair[0])  # stable: stored order
    keys = [k for k, _m in stream]
    seeds = {(m.session_id, m.ts) for _k, m in stream if _is_seed(m)}

    def shown(m: Message) -> bool:
        return not _is_seed(m) and (not wanted or (m.channel or CHANNEL_NONE) in wanted)

    def matches(m: Message) -> bool:
        if not shown(m):
            return False
        return not needle or needle in (shown_text(m) if "<" in m.text or m.text.lstrip()[:1] == "[" else m.text).casefold()

    first = 0
    if needle and not all_time:
        first = bisect_left(keys, _key((now - timedelta(days=HISTORY_SEARCH_DAYS)).astimezone(UTC)))
    if before:
        when, k = decode_thought_cursor(before)
        start = min(bisect_left(keys, when) + k, bisect_right(keys, when))
    elif date:
        start = bisect_left(keys, _day_end(date, zone))
    else:
        start = len(stream)

    picked: list[int] = []
    older: int | None = None
    for i in range(start - 1, first - 1, -1):
        if not matches(stream[i][1]):
            continue
        if len(picked) == limit:
            older = i
            break
        picked.append(i)

    def local(m: Message) -> datetime:
        return _instant(m.ts).astimezone(zone)

    calls = _tools_by_turn(tools, {stream[i][1].ts for i in picked if stream[i][1].role == "lili"})
    items = []
    for i in picked:
        m = stream[i][1]
        text = shown_text(m)
        hers = m.role == "lili"
        items.append({
            "when": local(m).isoformat(timespec="seconds"), "role": m.role, "text": text[:HISTORY_TEXT_MAX],
            "cut": len(text) > HISTORY_TEXT_MAX, "emotion": m.emotion, "intensity": m.intensity, "move": m.intent,
            "channel": m.channel, "pictures": list(m.pictures or ()), "tools": calls.get(m.ts, []) if hers else [],
            "own": hers and (m.own is True or (m.session_id, m.ts) in seeds)})
    search = None
    if needle:
        window = [m for _k, m in stream[first:] if shown(m)]
        search = {"matches": sum(matches(m) for m in window), "messages": len(window),
                  "days": None if all_time else HISTORY_SEARCH_DAYS}
    last = picked[-1] if picked else 0
    return {
        "items": items,
        "next": encode_thought_cursor(keys[last], last - bisect_left(keys, keys[last])) if older is not None else None,
        "next_day": local(stream[older][1]).date().isoformat() if older is not None else None,
        "search": search,
        "tools_from": next((str(r["ts"]) for r in tools if r.get("ts")), None),
    }
