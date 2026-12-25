"""v5.8 (LUMI-376): every layer of what she remembers of the conversation, as entries on one timeline.

:func:`summaries_page` is pure: it takes one user's stored records (never another's) — the sessions' summaries, the running
digests of long sessions, the day and week digests, the facts digest — and the room's own digests, and answers one page,
newest first. The server maps it to ``GET /v1/summaries``; the admin panel's Summaries view draws it.

An entry stands on the last day it covers, never later than today or the end of the asked range: the week of a chosen day is
on that day, above its day digest and its sessions.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import date as _date
from datetime import datetime, timedelta, tzinfo
from typing import Any

from core.history import _checked_day, _instant, _key
from core.repository import (
    DaySummary,
    FactsDigest,
    LongTermFact,
    SessionDigest,
    ShortSummary,
    WeekSummary,
)

SUMMARIES_PAGE_MAX = 100  # entries a page holds
SUMMARIES_PAGE = 50  # … unless the client asks for another number
SUMMARIES_TEXT_MAX = 32_000  # characters of one text (the rest → "cut")
SUMMARIES_QUERY_MAX = 200  # characters of a search
SUMMARY_TIERS = ("session", "digest", "day", "week", "facts", "room")

_RANK = {"facts": "3", "week": "2", "day": "1"}  # a day's order: the facts digest, the week, the day, then the hours


def _encode(key: Sequence[str]) -> str:
    return base64.urlsafe_b64encode(json.dumps(list(key)).encode()).decode("ascii").rstrip("=")


def _decode(cursor: str) -> tuple[str, ...]:
    try:
        key = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, binascii.Error, UnicodeDecodeError, RecursionError):
        key = None
    if not isinstance(key, list) or len(key) != 5 or not all(isinstance(part, str) for part in key):
        raise ValueError("a malformed cursor")
    return tuple(key)


def _week_end(monday: str) -> str:
    try:
        return (_date.fromisoformat(monday) + timedelta(days=6)).isoformat()
    except (ValueError, OverflowError):
        return monday


def summaries_page(*, summaries: Sequence[ShortSummary] = (), digests: Iterable[SessionDigest] = (),
                   spans: Mapping[str, tuple[str, str, int]] | None = None, days: Iterable[DaySummary] = (),
                   weeks: Iterable[WeekSummary] = (), facts_digest: FactsDigest | None = None,
                   facts: Sequence[LongTermFact] = (),
                   room: Iterable[Mapping[str, Any]] = (), now: datetime, tiers: Sequence[str] = (),
                   since: str | None = None, until: str | None = None, query: str = "", before: str | None = None,
                   limit: int = SUMMARIES_PAGE, zone: tzinfo | None = None) -> dict[str, Any]:
    """One page of the timeline, newest first: ``{items, next, counts}``.

    - ``items`` — ``[{tier, about, day, from, to, covers: {n, of, unit, voices}, written, gist, text, cut, stale}]``:

      - ``session`` — a session's summary: ``from`` / ``to`` its first and last message (``None`` when it has none left),
        ``covers`` their count; ``gist`` the one line, ``text`` the detailed summary;
      - ``digest`` — the running digest of a long session: ``covers`` its ``n`` oldest messages ``of`` all;
      - ``day`` / ``week`` — ``from`` / ``to`` the days, ``covers`` the sessions;
      - ``facts`` — the facts digest: ``covers`` the facts; ``stale`` when they have changed since;
      - ``room`` — the Agora room's own (``about``: ``session``, the running digest of a room session with its lines and
        voices, or ``day``, a room day in a sentence or two); never ``written`` — the room keeps no such time.

    - ``spans`` — ``{session id: (first ts, last ts, messages)}`` of the same user; a digest of a session that isn't there is
      left out, so another user's never shows;
    - ``tiers`` — any of :data:`SUMMARY_TIERS`, empty = all; ``since`` / ``until`` — days: an entry that touches the range is
      in it; ``query`` — a substring of the gist or the text whatever its case;
    - ``counts`` — how many entries of each tier the range and the search leave, whatever ``tiers`` asks for;
    - ``next`` — the opaque cursor of the older page (``before``), ``None`` when there is none. It names the last entry by its
      place in time, so an entry written meanwhile never shifts it.

    A malformed cursor, a ``limit`` outside 1..100, a bad date, a range that ends before it begins, an unknown tier or a
    longer query is a :class:`ValueError`."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= SUMMARIES_PAGE_MAX:
        raise ValueError(f"limit is 1..{SUMMARIES_PAGE_MAX}")
    wanted = {t for t in tiers if t}
    if unknown := sorted(wanted - set(SUMMARY_TIERS)):
        raise ValueError(f"unknown tier {unknown[0]!r} (one of {', '.join(SUMMARY_TIERS)})")
    if len(query) > SUMMARIES_QUERY_MAX:
        raise ValueError(f"the search is at most {SUMMARIES_QUERY_MAX} characters")
    needle = query.strip().casefold()
    first = _checked_day(since) if since else "0001-01-01"
    last = _checked_day(until) if until else "9999-12-31"
    if last < first:
        raise ValueError("the range ends before it begins")
    cursor = _decode(before) if before else None
    today = now.astimezone(zone).date().isoformat()
    spans = spans or {}
    found: list[tuple[tuple[str, ...], dict[str, Any]]] = []

    def local(ts: str) -> str:
        return _instant(ts).astimezone(zone).isoformat(timespec="seconds")

    def add(tier: str, n: int, *, start: str | None, end: str | None, text: str, covers: dict[str, Any],
            written: str | None = None, gist: str = "", about: str | None = None, stale: bool = False) -> None:
        stamp = end or written or ""  # what it stands on: the last thing it covers, else when it was written
        lo, hi = (start or stamp)[:10], stamp[:10]
        if not lo <= last or not hi >= first or (needle and needle not in f"{gist}\n{text}".casefold()):
            return
        day = max(min(hi, last, max(today, lo)), lo)
        at = _key(_instant(stamp)) if len(stamp) > 10 else ""
        found.append(((day, _RANK.get(tier, "0"), at, tier, f"{n:09d}"), {
            "tier": tier, "about": about, "day": day, "from": start, "to": end,
            "covers": {"n": None, "of": None, "unit": None, "voices": None} | covers, "written": written, "gist": gist,
            "text": text, "stale": stale}))

    for n, s in enumerate(summaries):
        span = spans.get(s.session_id)
        add("session", n, start=local(span[0]) if span else None, end=local(span[1]) if span else None, text=s.summary,
            covers={"n": span[2] if span else None, "unit": "messages"}, written=local(s.ts), gist=s.gist)
    for n, d in enumerate(digests):
        if (span := spans.get(d.session_id)) and d.summary.strip():
            add("digest", n, start=local(span[0]), end=local(span[1]), text=d.summary,
                covers={"n": d.compacted_count, "of": span[2], "unit": "messages"}, written=local(d.ts))
    for n, d in enumerate(days):
        add("day", n, start=d.date, end=d.date, text=d.summary, covers={"n": d.count, "unit": "sessions"}, written=local(d.ts))
    for n, w in enumerate(weeks):
        add("week", n, start=w.week_start, end=_week_end(w.week_start), text=w.summary,
            covers={"n": w.count, "unit": "sessions"}, written=local(w.ts))
    if facts_digest is not None and facts_digest.summary.strip():
        add("facts", 0, start=None, end=None, text=facts_digest.summary, covers={"n": facts_digest.count, "unit": "facts"},
            written=local(facts_digest.ts), stale=facts_digest.count != sum(not f.obsolete for f in facts)
            or any(_instant(f.obsolete_ts or f.ts) > _instant(facts_digest.ts) for f in facts))
    for n, r in enumerate(room):
        timed = r.get("first") and r.get("last")
        add("room", n, start=local(r["first"]) if timed else r["day"], end=local(r["last"]) if timed else r["day"],
            text=r["text"], about=r["about"], covers={k: r.get(k) for k in ("n", "of", "unit", "voices")})

    found.sort(key=lambda pair: pair[0], reverse=True)
    counts = {tier: sum(item["tier"] == tier for _k, item in found) for tier in SUMMARY_TIERS}
    listed = [(k, item) for k, item in found
              if (not wanted or item["tier"] in wanted) and (cursor is None or k < cursor)]
    page = listed[:limit]
    return {
        "items": [{**item, "text": item["text"][:SUMMARIES_TEXT_MAX], "cut": len(item["text"]) > SUMMARIES_TEXT_MAX}
                  for _k, item in page],
        "next": _encode(page[-1][0]) if len(listed) > limit else None,
        "counts": counts,
    }
