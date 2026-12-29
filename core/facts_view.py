"""v5.8 (LUMI-377): the facts she keeps about the owner — as a list that is read, and the corrections of it.

Both halves are pure. :func:`facts_page` answers one page of one user's facts; :func:`change_facts` takes the whole list and
one correction and answers the new list. ``Repository.edit_facts`` runs the second one under the store's lock and writes the
result once; ``Core.edit_fact`` names the user.

**Nothing is ever deleted**: a corrected fact stays as an obsolete row that names the text that took its place, a fact is
marked obsolete and restored, and the number of rows never falls. A fact is addressed by its text, so a text stands in the
list once.

The order of the list matters: her prompt takes the first ``memory.facts_core_max`` current facts of the identity core in
the store's order (:func:`prompt_facts`). So a correction takes the corrected row's place, and a pinned fact goes first.

v5.11 (LUMI-391): ``pinned`` marks what the owner put into the core by hand, whichever correction did it; a review keeps
it there. A fact that leaves the core loses the mark.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import tzinfo
from typing import Any

from core.history import _instant
from core.repository import LongTermFact

FACTS_PAGE_MAX = 200  # facts a page holds
FACTS_PAGE = 100  # … unless the client asks for another number
FACT_TEXT_MAX = 500  # characters of a fact the owner writes
FACTS_QUERY_MAX = 200  # characters of a search
FACT_FILTERS = ("all", "core", "obsolete")
FACT_ACTIONS = ("add", "correct", "obsolete", "restore", "pin", "unpin")
SOURCE_ADDED = "added in the admin panel"  # the source line of a row the owner wrote
SOURCE_CORRECTED = "corrected in the admin panel"


class FactRefused(ValueError):
    """The correction can't be made as asked; the message is a line for the owner (→ 400)."""


class UnknownFact(FactRefused):
    """No fact of this user has the text it names (→ 404)."""


@dataclass(frozen=True)
class FactChange:
    """One correction made: the row before it (``None`` for a new fact) and the row that is current now (for
    ``obsolete`` — the row marked so)."""

    before: LongTermFact | None
    after: LongTermFact


def prompt_facts(facts: Sequence[LongTermFact], core_max: int) -> list[LongTermFact]:
    """The facts her prompt holds: the current identity core in the store's order, at most ``core_max`` (0 — all)."""
    core = [f for f in facts if f.core and not f.obsolete]
    return core[:core_max] if core_max > 0 else core


# --- the corrections --------------------------------------------------------------------------------------------------
def _clean(text: object) -> str:
    line = " ".join(text.split()) if isinstance(text, str) else ""  # one fact is one line of her prompt
    if not line:
        raise FactRefused("the fact is empty")
    if len(line) > FACT_TEXT_MAX:
        raise FactRefused(f"a fact is at most {FACT_TEXT_MAX} characters (this one has {len(line)})")
    try:
        line.encode("utf-8")
    except UnicodeEncodeError:  # half of an emoji: no store or log can hold it (code review #19)
        raise FactRefused("the text has a broken character") from None
    return line


def _confidence(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1 or math.isnan(value):
        raise FactRefused("the confidence is a number from 0 to 1")
    return round(float(value), 2)


def _find(rows: list[LongTermFact], text: object) -> int:
    """The row with that text: the current one, else the obsolete one."""
    found = [i for i, f in enumerate(rows) if f.fact == text]
    if not found:
        raise UnknownFact("no such fact — the list may have changed")
    return next((i for i in found if not rows[i].obsolete), found[-1])


def _current(rows: list[LongTermFact], text: object) -> int:
    i = _find(rows, text)
    if rows[i].obsolete:
        raise FactRefused("the fact is obsolete — restore it first")
    return i


def _as_current(row: LongTermFact, **changes: Any) -> LongTermFact:
    """The row as a current one: it names no replacement — a row brought back by hand may still do (code review #20)."""
    return replace(row, obsolete=False, replaced_by=None, obsolete_ts=None, **changes)


def _core_start(rows: list[LongTermFact]) -> int:
    """Where the identity core begins: a fact put here is the first one in her prompt."""
    return next((i for i, f in enumerate(rows) if f.core and not f.obsolete), len(rows))


def _place(rows: list[LongTermFact], row: LongTermFact, at: int) -> LongTermFact:
    """Put ``row`` at ``at`` — or, when its text is kept as an obsolete row, bring that one back there, with the date and
    the source it had. Returns the row as it stands."""
    old = next((i for i, f in enumerate(rows) if f.fact == row.fact), None)
    if old is not None:
        kept = rows.pop(old)
        at -= old < at
        row = replace(row, meta=kept.meta, ts=kept.ts)
    rows.insert(at, row)
    return row


def change_facts(facts: Sequence[LongTermFact], action: str, *, user_id: str, now: str, fact: str | None = None,
                 text: str | None = None, confidence: float | None = None, core: bool | None = None,
                 ) -> tuple[list[LongTermFact], FactChange]:
    """``(the new list, what changed)`` for one correction of one user's facts:

    - ``add`` ``text`` (``confidence`` 0.8, ``core`` no) — a new row at the end, or first in the identity core;
    - ``correct`` ``fact`` — to another ``text``: the old row obsolete, naming the new one, which stands in its place; with
      the same text the row itself gets the ``confidence`` and ``core`` (what isn't given stays as it is);
    - ``obsolete`` / ``restore`` ``fact`` — out of her prompt and her recall, and back;
    - ``pin`` / ``unpin`` ``fact`` — first in the identity core, or out of it.

    A new text that is kept as obsolete brings that row back instead of a second one; one that is already a current fact is
    refused. :class:`FactRefused` / :class:`UnknownFact` say why in a line for the owner; ``facts`` is never changed."""
    rows = list(facts)
    if action == "add":
        line = _clean(text)
        if any(f.fact == line and not f.obsolete for f in rows):
            raise FactRefused("she already keeps this fact")
        new = LongTermFact(user_id=user_id, fact=line, meta=SOURCE_ADDED,
                           confidence=_confidence(0.8 if confidence is None else confidence), ts=now, core=bool(core),
                           pinned=bool(core))
        return rows, FactChange(None, _place(rows, new, _core_start(rows) if new.core else len(rows)))
    if action == "correct":
        i = _current(rows, fact)
        old = rows[i]
        line = old.fact if text is None or text == old.fact else _clean(text)  # a text not touched stays as kept (review #2)
        inside = old.core if core is None else bool(core)
        new = _as_current(old, confidence=old.confidence if confidence is None else _confidence(confidence), core=inside,
                          pinned=inside and (old.pinned or not old.core))  # put into the core here: by hand
        if line == old.fact:
            if (new.confidence, new.core) == (old.confidence, old.core):
                raise FactRefused("nothing is changed")
            if new.core and not old.core:
                rows.pop(i)
                i = _core_start(rows)
                rows.insert(i, new)
            else:
                rows[i] = new
            return rows, FactChange(old, new)
        if any(f.fact == line and not f.obsolete for f in rows):
            raise FactRefused("she already keeps this fact")
        new = replace(new, fact=line, meta=SOURCE_CORRECTED, ts=now)
        rows[i] = replace(old, obsolete=True, replaced_by=line, obsolete_ts=now)
        return rows, FactChange(old, _place(rows, new, _core_start(rows) if new.core and not old.core else i))
    if action == "restore":
        i = _find(rows, fact)
        if not rows[i].obsolete:
            raise FactRefused("the fact is current already")
        old, rows[i] = rows[i], _as_current(rows[i])
        return rows, FactChange(old, rows[i])
    if action not in FACT_ACTIONS:
        raise FactRefused(f"unknown action {action!r} (one of {', '.join(FACT_ACTIONS)})")
    i = _current(rows, fact)
    old = rows[i]
    if action == "obsolete":
        rows[i] = replace(old, obsolete=True, replaced_by=None, obsolete_ts=now)
        return rows, FactChange(old, rows[i])
    if action == "unpin":
        if not old.core:
            raise FactRefused("the fact is not in the identity core")
        rows[i] = _as_current(old, core=False, pinned=False)
        return rows, FactChange(old, rows[i])
    new = _as_current(old, core=True, pinned=True)  # pin: also one that is in the core already, but below what her prompt takes
    rows.pop(i)
    rows.insert(_core_start(rows), new)
    return rows, FactChange(old, new)


# --- the list ---------------------------------------------------------------------------------------------------------
def _mark(f: LongTermFact) -> str:
    return hashlib.blake2b(f.fact.encode("utf-8"), digest_size=12).hexdigest()


def fact_view(f: LongTermFact, *, in_prompt: bool, zone: tzinfo | None = None) -> dict[str, Any]:
    """One fact as the routes answer it."""
    def local(ts: str | None) -> str | None:
        return _instant(ts).astimezone(zone).isoformat(timespec="seconds") if ts else None

    return {"text": f.fact, "source": f.meta, "confidence": f.confidence, "core": f.core, "pinned": f.pinned,
            "in_prompt": in_prompt, "obsolete": f.obsolete, "replaced_by": f.replaced_by, "obsolete_when": local(f.obsolete_ts),
            "when": local(f.ts)}


def facts_counts(facts: Sequence[LongTermFact], core_max: int) -> dict[str, int]:
    """``{current, core, in_prompt, obsolete}`` — of all the facts."""
    current = [f for f in facts if not f.obsolete]
    return {"current": len(current), "core": sum(f.core for f in current), "in_prompt": len(prompt_facts(facts, core_max)),
            "obsolete": len(facts) - len(current)}


def facts_page(facts: Sequence[LongTermFact], *, core_max: int = 0, show: str = "all", obsolete: bool = False,
               query: str = "", before: str | None = None, limit: int = FACTS_PAGE,
               zone: tzinfo | None = None) -> dict[str, Any]:
    """One page of one user's facts: ``{items, next, matches, counts, core_max}``.

    - ``items`` — ``[{text, source, confidence, core, pinned, in_prompt, obsolete, replaced_by, obsolete_when, when}]``;
    - ``show`` — ``all`` (newest first), ``core`` (the identity core in the order her prompt takes it) or ``obsolete`` (the
      last marked first); ``obsolete`` adds the obsolete ones to the first two;
    - ``query`` — a substring of the text or the source in any case; ``matches`` — how many facts the question finds;
    - ``next`` — the opaque cursor after the last item (``before``), ``None`` when there are no more. It names that fact, so
      a fact added meanwhile shifts nothing.

    A bad question is a :class:`ValueError`."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= FACTS_PAGE_MAX:
        raise ValueError(f"limit is 1..{FACTS_PAGE_MAX}")
    if show not in FACT_FILTERS:
        raise ValueError(f"unknown filter {show!r} (one of {', '.join(FACT_FILTERS)})")
    if len(query) > FACTS_QUERY_MAX:
        raise ValueError(f"the search is at most {FACTS_QUERY_MAX} characters")
    needle = query.strip().casefold()
    order = list(facts)
    if show != "core":  # newest first; of equal stamps, the last written first
        order = sorted(reversed(order), key=lambda f: _instant((show == "obsolete" and f.obsolete_ts) or f.ts), reverse=True)
    if before:
        place = next((i for i, f in enumerate(order) if _mark(f) == before), None)
        if place is None:
            raise ValueError("a malformed cursor")
    else:
        place = -1

    def matches(f: LongTermFact) -> bool:
        if show == "obsolete":
            kept = f.obsolete
        else:
            kept = (obsolete or not f.obsolete) and (show == "all" or f.core)
        return kept and (not needle or needle in f"{f.fact}\n{f.meta}".casefold())

    inside = {id(f) for f in prompt_facts(facts, core_max)}
    rest = [f for f in order[place + 1:] if matches(f)]
    page = rest[:limit]
    return {"items": [fact_view(f, in_prompt=id(f) in inside, zone=zone) for f in page],
            "next": _mark(page[-1]) if len(rest) > limit else None, "matches": sum(matches(f) for f in facts),
            "counts": facts_counts(facts, core_max), "core_max": core_max}
