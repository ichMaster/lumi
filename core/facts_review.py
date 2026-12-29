"""v5.11 (LUMI-392): the review of the facts she keeps about the owner — what the `/review-facts` skill did, as code.

A model reads one user's current facts as a numbered list and answers with **numbers and short reasons only**, so it can't
rewrite a fact. The code checks every number, keeps a **proposal** in a file, and changes nothing in the store until the
owner applies it:

- **duplicates** (each with the fact that stays), **outdated** ones (each with the newer fact), **irrelevant** ones;
- **the core facts it would let go**, apart: the owner's call. A core fact here is one her prompt holds now, or one pinned by
  hand; the ``core`` mark alone says little, because the extraction sets it too;
- **the new identity core** in its order: the facts pinned by hand first, always, then what the model chose.

**The calls** (:meth:`FactsReview.start`): one per range of :data:`REVIEW_RANGE` numbers, each with the whole list in view
(the list is the cached prefix), then one that ranks the core. They run without the turn lock.

**Apply and undo** are pure functions over the store's list (:func:`apply_review`, :func:`undo_review`), written once by
``Repository.edit_facts``. Nothing is ever deleted. A fact changed since the proposal is skipped and named; undo leaves alone
what was changed after the apply.

The file, ``<data root>/facts-review/<user_id>.json``: ``review`` — the current proposal — and ``last`` — the last applied
review with what undo needs. A new review replaces the first, not the second.
"""

from __future__ import annotations

import json
import logging
import math
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.facts_view import prompt_facts
from core.history import _instant
from core.llm import LLMClient, LLMError, ResponseStats, build_llm
from core.repository import LongTermFact, Repository
from core.usage import pricing_for

if TYPE_CHECKING:
    from core.config import Config

RULES_PATH = Path(__file__).with_name("facts_review.md")
REVIEW_RANGE = 400  # facts one call judges: a longer range is answered with less care
REVIEW_MAX_TOKENS = 64_000  # an answer's cap, the reasoning included
REVIEW_EFFORT = "high"
REVIEW_TRIES = 2  # an answer that can't be read is asked for once more
CORE_SIZE = 50  # the core's size while memory.facts_core_max is 0 (no cap)
WHY_MAX = 200  # characters of a reason kept
KINDS = (("duplicates", "keep"), ("outdated", "newer"), ("irrelevant", None))
STATES = ("none", "running", "ready", "failed", "applied")

# The estimate before a start: Ukrainian text in tokens, and what a call answers, its reasoning included. Measured on dev
# (2026-12-29): 99 facts in two calls had 2.1 characters per token and 4,000 tokens of answers; the estimate stays above it.
CHARS_PER_TOKEN = 2.1
OUTPUT_PER_CALL = 3_000
OUTPUT_PER_FACT = 35

log = logging.getLogger("lumi.review")


class ReviewRefused(ValueError):
    """It can't be done as asked; the message is a line for the owner (→ 400)."""


class ReviewBusy(ReviewRefused):
    """A review is running (→ 409)."""


class ReviewFailed(RuntimeError):
    """The model gave no answer that can be used; the message is a line for the owner."""


# --- the list and the questions ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Rules:
    """The authored text (``core/facts_review.md``) by its headings."""

    rules: str
    judge: str
    core: str


def load_rules(path: Path = RULES_PATH) -> Rules:
    parts: dict[str, list[str]] = {}
    name = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            name = line[3:].strip()
            parts[name] = []
        elif name:
            parts[name].append(line)
    return Rules(**{k: "\n".join(parts[k]).strip() for k in ("rules", "judge", "core")})


def numbered(facts: Sequence[LongTermFact]) -> list[LongTermFact]:
    """The current facts, the oldest first: fact ``n`` of a review is item ``n - 1``."""
    return sorted((f for f in facts if not f.obsolete), key=lambda f: _instant(f.ts))


def core_numbers(facts: Sequence[LongTermFact], listed: Sequence[LongTermFact], core_max: int) -> set[int]:
    """The numbers of the core facts: what her prompt holds now, and what is pinned by hand."""
    held = {id(f) for f in prompt_facts(facts, core_max)}
    return {n for n, f in enumerate(listed, 1) if id(f) in held or (f.core and f.pinned)}


def list_text(listed: Sequence[LongTermFact], core: set[int]) -> str:
    lines, day = [], ""
    for n, f in enumerate(listed, 1):
        if f.ts[:10] != day:
            day = f.ts[:10]
            lines.append(f"\n### {day}")
        lines.append(f"{n}. {'[ядро] ' if n in core else ''}{f.fact}")
    return "\n".join(lines).strip()


def ranges(total: int, size: int = REVIEW_RANGE) -> list[tuple[int, int]]:
    """The ranges of numbers, one per judging call. A short rest joins the range before it."""
    out = [(lo, min(lo + size - 1, total)) for lo in range(1, total + 1, size)]
    if len(out) > 1 and out[-1][1] - out[-1][0] + 1 < size // 4:
        out[-2:] = [(out[-2][0], total)]
    return out


def _fill(text: str, **values: object) -> str:
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def _numbers(numbers: Iterable[int]) -> str:
    return ", ".join(map(str, sorted(numbers))) or "немає"


def parse_answer(text: str) -> dict | None:
    """The JSON object of an answer, or ``None`` (cut, or no object at all)."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


# --- the check of the answers -------------------------------------------------------------------------------------------
def _number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass
class Findings:
    """What the answers propose, checked as they come. ``gone``: number → ``(kind, the fact that stays or None, why)``."""

    total: int
    core: set[int]
    gone: dict[int, tuple[str, int | None, str]] = field(default_factory=dict)
    ignored: int = 0  # lines dropped: a number that isn't there, one named twice, facts that would replace each other

    def _chain(self, n: int) -> list[int]:
        """``n`` and every fact that takes its place, one after another."""
        out = [n]
        while (at := self.gone.get(out[-1])) is not None and at[1] is not None:
            out.append(at[1])
        return out

    def stays(self, n: int) -> int:
        """The fact that stands for ``n`` when what is ticked beforehand is applied: a core fact stays until the owner
        says otherwise."""
        for m in self._chain(n):
            if m not in self.gone or m in self.core:
                return m
        return n

    def judged(self, answer: dict, first: int, last: int) -> None:
        """Take one range's answer."""
        for kind, names in KINDS:
            items = answer.get(kind)
            for item in items if isinstance(items, list) else []:
                if not self._take(kind, names, item if isinstance(item, dict) else {}, first, last):
                    self.ignored += 1

    def _take(self, kind: str, names: str | None, item: dict, first: int, last: int) -> bool:
        n, other = _number(item.get("n")), None
        if n is None or not first <= n <= last or n in self.gone:
            return False
        if names is None:
            if any(at[1] == n for at in self.gone.values()):
                return False  # it stays in another one's place
        else:
            other = _number(item.get(names))
            if other is None or not 1 <= other <= self.total or n in (chain := self._chain(other)):
                return False
            if chain[-1] in self.gone or (names == "newer" and other < n):
                return False  # what should stay is irrelevant itself, or what is called newer is older
            other = self.stays(other)
        why = str(item.get("why") or "").encode("utf-8", "replace").decode("utf-8")  # half of an emoji can't be written
        self.gone[n] = (kind, other, " ".join(why.split())[:WHY_MAX])
        return True

    def ticked(self) -> set[int]:
        """What is proposed to go and is no core fact: ticked beforehand."""
        return set(self.gone) - self.core

    def ranked(self, answer: dict, size: int, pinned: set[int]) -> list[int]:
        """The new core of the last answer: at most ``size`` facts, never a pinned one (they come first anyway)."""
        items, out = answer.get("core"), []
        for value in items if isinstance(items, list) else []:
            n = _number(value)
            if n is None or not 1 <= n <= self.total or n in out or n in pinned or n in self.ticked():
                self.ignored += 1
            else:
                out.append(n)
        return out[:size]

    def proposal(self) -> dict[str, list[dict]]:
        """The lists as they are kept; the lines with one fact that stays stand together."""
        out: dict[str, list[dict]] = {"duplicates": [], "outdated": [], "irrelevant": [], "calls": []}
        for n, (kind, other, why) in self.gone.items():
            line = {"n": n, "why": why} | ({} if other is None else {"other": self.stays(other)})
            if n in self.core:
                out["calls"].append(line | {"kind": kind})
            else:
                out[kind].append(line)
        for lines in out.values():
            lines.sort(key=lambda x: (x.get("other", x["n"]), x["n"]))
        return out


# --- apply and undo -------------------------------------------------------------------------------------------------------
def _marks(f: LongTermFact) -> list:
    return [f.obsolete, f.replaced_by, f.obsolete_ts, f.core, f.pinned]


def _with_marks(f: LongTermFact, marks: Sequence) -> LongTermFact:
    obsolete, replaced_by, obsolete_ts, core, pinned = marks
    return replace(f, obsolete=obsolete, replaced_by=replaced_by, obsolete_ts=obsolete_ts, core=core, pinned=pinned)


def _places(rows: Sequence[LongTermFact]) -> dict[str, int]:
    """Text → its row: the current one, else the last obsolete one."""
    out: dict[str, int] = {}
    for i, f in enumerate(rows):
        if f.fact not in out or rows[out[f.fact]].obsolete:
            out[f.fact] = i
    return out


def _picked(value: object, allowed: set[int], what: str) -> list[int]:
    if value is None:
        return []
    if not isinstance(value, list) or any(_number(n) is None for n in value):
        raise ReviewRefused(f"{what} is a list of numbers")
    out = list(dict.fromkeys(value))
    strange = [n for n in out if n not in allowed]
    if strange:
        raise ReviewRefused(f"fact {strange[0]} is not in the proposal's {what}")
    return out


def apply_review(facts: Sequence[LongTermFact], review: dict, *, drop: object, core: object,
                 now: str) -> tuple[list[LongTermFact], dict]:
    """``(the new list, what was applied)``: the facts ``drop`` names become obsolete, each naming the fact that stays; the
    identity core becomes the pinned facts and then ``core`` in its order, every other listed fact leaves it. Nothing in
    ``core``, or nothing left of it → the core stays as it is. A fact changed since the proposal keeps all its marks and is
    named in ``skipped``; a fact added since is not touched."""
    lines = {x["n"]: x for name in ("duplicates", "outdated", "irrelevant", "calls") for x in review["proposal"][name]}
    dropped = _picked(drop, set(lines), "drop")
    chosen = _picked(core, set(review["proposal"]["core"]), "core")
    if not dropped and not chosen:
        raise ReviewRefused("nothing is ticked")
    rows, listed = list(facts), review["list"]
    at, before = _places(rows), [_marks(f) for f in rows]
    skipped: list[str] = []

    def row(n: int) -> int | None:
        """Where fact ``n`` stands, while it is as it was when the model read it."""
        kept = listed[n - 1]
        i = at.get(kept["text"])
        same = i is not None and not rows[i].obsolete and before[i][3:] == [kept["core"], kept["pinned"]]
        return i if same and rows[i].confidence == kept["confidence"] else None

    places = {n: row(n) for n in range(1, len(listed) + 1)}
    gone: set[int] = set()
    for n in dropped:
        i, other = places[n], lines[n].get("other")
        if i is None or (other is not None and places[other] is None):
            skipped.append(listed[n - 1]["text"])
            continue
        gone.add(i)
        rows[i] = replace(rows[i], obsolete=True, obsolete_ts=now,
                          replaced_by=None if other is None else listed[other - 1]["text"])
    order = None
    size = 0
    first = [i for i, f in enumerate(rows) if f.pinned and f.core and not f.obsolete]
    then: list[int] = []
    if chosen:
        for n in chosen:
            i = places[n]
            if i is None:
                now_at = at.get(listed[n - 1]["text"])
                if now_at not in first:
                    skipped.append(listed[n - 1]["text"])
            elif i not in gone and i not in first:
                then.append(i)
    if chosen and then:
        mine = {i for i in places.values() if i is not None}
        left = [i for i, f in enumerate(rows) if f.core and not f.obsolete and i not in mine and i not in first]
        block = [*first, *then, *left]
        start = next((i for i, f in enumerate(rows) if f.core and not f.obsolete), len(rows))
        held = set(block)
        for i in mine - held:  # a dropped one too, so that one restored later isn't in the core by an old mark
            if not rows[i].pinned:
                rows[i] = replace(rows[i], core=False)
        for i in then:
            rows[i] = replace(rows[i], core=True)
        order, size = [f.fact for f in rows], len(block)
        moved = [*(i for i in range(start) if i not in held), *block, *(i for i in range(start, len(rows)) if i not in held)]
    else:
        moved = list(range(len(rows)))
    changed = [[rows[i].fact, before[i], _marks(rows[i])] for i in range(len(rows)) if _marks(rows[i]) != before[i]]
    return [rows[i] for i in moved], {
        "ts": now, "id": review["id"], "model": review["model"], "obsolete": len(gone), "core": size if then else None,
        "skipped": list(dict.fromkeys(skipped)), "changed": changed, "order": order,
        "pinned": [f.fact for f in facts if f.pinned]}


def undo_review(facts: Sequence[LongTermFact], last: dict) -> tuple[list[LongTermFact], dict]:
    """``(the list as it was before that review, {restored, skipped})``: the marks, and the order when the core was changed.
    A fact changed after the review stays as it is and is named; one added after it stays too: at the end, unless it was
    pinned by hand (then first) or corrects a fact of that time (then in its place, inside the core only if that was)."""
    rows, at = list(facts), _places(facts)
    skipped: list[str] = []
    restored: list[str] = []
    came = {f.replaced_by: f.fact for f in rows if f.obsolete and f.replaced_by}  # before the marks are given back
    for text, before, after in last["changed"]:
        i = at.get(text)
        if i is None or _marks(rows[i]) != after:
            skipped.append(text)
            continue
        rows[i] = _with_marks(rows[i], before)
        restored.append(text)
    if last["order"] is not None:
        old = defaultdict(deque)
        for place, text in enumerate(last["order"]):
            old[text].append(place)
        place_of, pinned = {text: places[0] for text, places in old.items()}, set(last["pinned"])
        outside = {text for text, before, _ in last["changed"] if not before[3]}  # that review put them into the core

        def origin(text: str) -> str:
            """The fact of that time which ``text`` corrects, through every correction since; else ``text`` itself."""
            seen: set[str] = set()
            now = text
            while now not in place_of and now in came and now not in seen:
                seen.add(now)
                now = came[now]
            return now if now in place_of else text

        known: list[tuple[float, LongTermFact]] = []
        first: list[LongTermFact] = []
        rest: list[LongTermFact] = []
        for f in rows:
            was = origin(f.fact)
            if f.core and f.pinned and not f.obsolete and was not in pinned:  # pinned by hand since: it stays the first
                first.append(f)
            elif old[f.fact]:
                known.append((old[f.fact].popleft(), f))
            elif was in place_of and not (f.core and was in outside):
                known.append((place_of[was] + 0.5, f))
            else:
                rest.append(f)
        rows = [f for _, f in sorted(known, key=lambda x: x[0])]
        start = next((i for i, f in enumerate(rows) if f.core and not f.obsolete), len(rows))
        rows[start:start] = first
        rows += rest
    return rows, {"restored": restored, "skipped": skipped}


# --- the estimate and the bill --------------------------------------------------------------------------------------------
def cost_usd(model: str, *, ttl: str = "5m", input: int = 0, output: int = 0, cache_read: int = 0, cache_write: int = 0) -> float:
    p = pricing_for(model)
    return (input * p.input + output * p.output + cache_read * p.cache_read + cache_write * p.cache_write(ttl)) / 1_000_000


def estimate(model: str, chars: int, total: int, ttl: str = "5m") -> dict[str, Any]:
    """``{calls, cost}`` of a review of ``total`` facts whose list and rules have ``chars`` characters. A rough figure: how
    long the model reasons is not known before it answers."""
    calls = len(ranges(total)) + 1
    prompt = math.ceil(chars / CHARS_PER_TOKEN)
    cost = cost_usd(model, ttl=ttl, cache_write=prompt, cache_read=prompt * (calls - 1),
                    output=calls * OUTPUT_PER_CALL + total * OUTPUT_PER_FACT)
    return {"calls": calls, "cost": round(cost, 2)}


# --- the job --------------------------------------------------------------------------------------------------------------
def review_client(cfg: Config) -> LLMClient:
    """The review's own client: always Claude, whatever her replies run on, with the instance's cache lifetime (a call can
    reason for longer than five minutes). :class:`LLMError` when there is no key."""
    return build_llm(replace(cfg, provider="anthropic", model=cfg.facts_review_model, max_tokens=REVIEW_MAX_TOKENS,
                             thinking=True, effort=REVIEW_EFFORT, tool_step_routing=False))


class FactsReview:
    """One user's review: its file, the calls, apply and undo. The caller gives :meth:`start`'s job a thread of its own, and
    holds the turn lock around :meth:`apply` and :meth:`undo`."""

    def __init__(self, repository: Repository, user_id: str, *, path: Path, model: str, make_llm: Callable[[], LLMClient],
                 clock: Callable[[], datetime], core_max: int = 0, rules_path: Path = RULES_PATH,
                 cache_ttl: str = "5m", record: Callable[[ResponseStats | None, str, int], None] | None = None) -> None:
        self._repo, self._user_id, self._path, self.model = repository, user_id, Path(path), model
        self._make_llm, self._clock, self._core_max, self._rules_path = make_llm, clock, core_max, rules_path
        self._ttl, self._record = cache_ttl, record
        self._lock = threading.RLock()  # the file and its copy here; never held during a call of the model
        self._data = self._read()
        review = self._data.get("review")
        if review and review["state"] == "running":  # the server that ran it is gone, and what it paid with it
            review |= {"state": "failed", "error": "the server stopped while the review ran"}

    def _read(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            log.warning("the kept review can't be read — a new one starts from nothing", exc_info=True)
            return {}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        temp.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, self._path)

    def _save_quietly(self) -> None:
        try:
            self._save()
        except (OSError, ValueError):  # what is here still holds until the server stops
            log.warning("the review can't be written", exc_info=True)

    def _now(self) -> str:
        return self._clock().isoformat(timespec="seconds")

    # --- the review ------------------------------------------------------------------------------------------------
    def _question(self) -> tuple[list[LongTermFact], set[int], Rules, str]:
        facts = self._repo.facts(self._user_id)
        listed, rules = numbered(facts), load_rules(self._rules_path)
        core = core_numbers(facts, listed, self._core_max)
        return listed, core, rules, f"{rules.rules}\n\n{list_text(listed, core)}"

    def start(self) -> Callable[[], None]:
        """Begin a review and return its job: the paid calls, for a thread of its own. It replaces a proposal that was not
        applied. :class:`ReviewBusy` while one runs, :class:`ReviewRefused` when there is nothing to read or no key."""
        with self._lock:
            if (self._data.get("review") or {}).get("state") == "running":
                raise ReviewBusy("a review is running already")
            listed, core, rules, system = self._question()
            if not listed:
                raise ReviewRefused("there are no facts to review")
            try:
                llm = self._make_llm()
            except LLMError as exc:
                raise ReviewRefused(str(exc)) from None
            review = {"id": secrets.token_hex(6), "state": "running", "started": self._now(), "finished": None,
                      "model": self.model, "facts": len(listed), "error": None, "done": 0,
                      **estimate(self.model, len(system), len(listed), self._ttl),
                      "usage": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "ms": 0, "cost": 0.0},
                      "list": [{"text": f.fact, "confidence": f.confidence, "core": f.core, "pinned": f.pinned,
                                "held": n in core} for n, f in enumerate(listed, 1)]}
            review["estimate"] = review.pop("cost")
            kept, self._data["review"] = self._data.get("review"), review
            try:
                self._save()
            except OSError:
                self._data["review"] = kept
                raise
        return lambda: self._run(review, llm, listed, core, rules, system)

    def _run(self, review: dict, llm: LLMClient, listed: list[LongTermFact], core: set[int], rules: Rules, system: str) -> None:
        try:
            found = Findings(len(listed), core)
            for first, last in ranges(len(listed)):
                task = _fill(rules.judge, **{"from": first, "to": last, "total": len(listed), "gone": _numbers(found.gone)})
                found.judged(self._ask(review, llm, system, task, [kind for kind, _ in KINDS]), first, last)
            pinned = {n for n, f in enumerate(listed, 1) if f.pinned and f.core}
            size = max((self._core_max or CORE_SIZE) - len(pinned), 0)
            chosen: list[int] = []
            if size:
                task = _fill(rules.core, size=size, gone=_numbers(found.ticked()), pinned=_numbers(pinned))
                chosen = found.ranked(self._ask(review, llm, system, task, ["core"]), size, pinned)
            with self._lock:
                review |= {"proposal": found.proposal() | {"core": chosen}, "ignored": found.ignored, "state": "ready"}
        except (ReviewFailed, LLMError) as exc:
            self._failed(review, str(exc))
        except Exception as exc:  # noqa: BLE001 — the job's thread has nobody to raise to
            log.exception("the review of the facts failed")
            self._failed(review, type(exc).__name__)
        with self._lock:
            review["finished"] = self._now()
            if self._current(review):
                self._save_quietly()

    def _current(self, review: dict) -> bool:
        """``False`` once her memory was wiped while this review ran: it holds nothing more and asks nothing more."""
        return self._data.get("review") is review

    def _failed(self, review: dict, why: str) -> None:
        with self._lock:
            review |= {"state": "failed", "error": " ".join(why.split())[:300]}

    def _ask(self, review: dict, llm: LLMClient, system: str, task: str, lists: Sequence[str]) -> dict:
        """One question, its answer read as JSON with one of ``lists`` at least. Every call is on the bill, a useless answer
        too."""
        why = ""
        for _ in range(REVIEW_TRIES):
            with self._lock:
                if not self._current(review):
                    raise ReviewFailed("her memory was wiped while it ran")
            started = time.monotonic()
            text = llm.reply(system, [{"role": "user", "content": task}], self.model, cache_prefix=system)
            stats = getattr(llm, "last_stats", None)
            self._bill(review, stats, int((time.monotonic() - started) * 1000))
            answer = parse_answer(text or "")
            if answer is not None and any(isinstance(answer.get(name), list) for name in lists):
                with self._lock:
                    review["done"] += 1
                    if self._current(review):
                        self._save_quietly()
                return answer
            stop = getattr(stats, "stop_reason", None)
            if stop == "refusal":
                raise ReviewFailed(f"{self.model} declined to answer")
            why = "was cut" if stop == "max_tokens" else "could not be read"
        raise ReviewFailed(f"the answer of {self.model} {why}, twice")

    def _bill(self, review: dict, stats: ResponseStats | None, ms: int) -> None:
        tokens = {"input": getattr(stats, "input_tokens", None) or 0, "output": getattr(stats, "output_tokens", None) or 0,
                  "cache_read": getattr(stats, "cache_read_tokens", None) or 0,
                  "cache_write": getattr(stats, "cache_write_tokens", None) or 0}
        with self._lock:
            usage = review["usage"]
            for name, value in tokens.items():
                usage[name] += value
            usage["ms"] += ms
            usage["cost"] = round(usage["cost"] + cost_usd(self.model, ttl=self._ttl, **tokens), 4)
        if self._record is not None:
            self._record(stats, self.model, ms)

    # --- what the owner sees and does --------------------------------------------------------------------------------
    def view(self) -> dict[str, Any]:
        """``{state, next, review, last}``: ``next`` — what a new review would be (``None`` while one runs); ``review`` — the
        current one with its progress, its bill and, once it is ready, the proposal with the texts; ``last`` — the last
        applied one, which :meth:`undo` takes back."""
        with self._lock:
            review, last = self._data.get("review"), self._data.get("last")
            state = review["state"] if review else "none"
            shown = None if review is None else {
                k: review[k] for k in ("id", "started", "finished", "model", "facts", "calls", "done", "estimate", "usage", "error")}
            if review and "proposal" in review:
                shown |= {"ignored": review["ignored"], "proposal": self._shown(review)}
            answer = {"state": state, "next": None, "review": shown,
                      "last": None if last is None else {k: last[k] for k in ("ts", "id", "model", "obsolete", "core", "skipped")}}
        if state != "running":
            listed, _, _, system = self._question()
            answer["next"] = {"model": self.model, "facts": len(listed), "core_size": self._core_max or CORE_SIZE,
                              **(estimate(self.model, len(system), len(listed), self._ttl) if listed else {"calls": 0, "cost": 0.0})}
        return answer

    @staticmethod
    def _shown(review: dict) -> dict[str, list[dict]]:
        listed, proposal = review["list"], review["proposal"]

        def fact(n: int) -> dict:
            return {"n": n, "text": listed[n - 1]["text"]}

        def line(x: dict) -> dict:
            return (x | fact(x["n"]) | ({"other": fact(x["other"])} if "other" in x else {})
                    | ({"pinned": listed[x["n"] - 1]["pinned"]} if "kind" in x else {}))

        out = {name: [line(x) for x in proposal[name]] for name in ("duplicates", "outdated", "irrelevant", "calls")}
        pinned = [n for n, f in enumerate(listed, 1) if f["pinned"] and f["core"]]
        core = [*pinned, *proposal["core"]] if proposal["core"] else []  # nothing chosen: the core stays as it is
        gone = {x["n"] for name in ("duplicates", "outdated", "irrelevant") for x in proposal[name]}
        out["core"] = [fact(n) | {"pinned": n in pinned, "held": listed[n - 1]["held"]} for n in core]
        out["leaves"] = [fact(n) for n, f in enumerate(listed, 1) if core and f["held"] and n not in core and n not in gone]
        return out

    def apply(self, review_id: object, *, drop: object = None, core: object = None) -> dict[str, Any]:
        """Apply what the owner ticked of the current proposal, in one write of the store. → ``{obsolete, core, skipped}``.
        The file is written first: what :meth:`undo` needs is there before a fact changes, and without it none does."""
        with self._lock:
            review = self._data.get("review")
            if not review or review["state"] != "ready" or review["id"] != review_id:
                raise ReviewRefused("this proposal is no longer the current one — look at the review again")
            now, kept = self._now(), self._data.get("last")

            def change(facts: list[LongTermFact]) -> tuple[list[LongTermFact], dict]:
                rows, last = apply_review(facts, review, drop=drop, core=core, now=now)
                self._data["last"], review["state"] = last, "applied"
                self._save()
                return rows, last

            try:
                last = self._repo.edit_facts(self._user_id, change)
            except BaseException:
                if review["state"] == "applied":  # the file or the store couldn't be written: nothing is applied
                    self._data["last"], review["state"] = kept, "ready"
                    self._save_quietly()
                raise
            return {k: last[k] for k in ("obsolete", "core", "skipped")}

    def forget(self) -> None:
        """This user's memory was wiped: the file goes too, it holds the texts of the facts. A review that runs meanwhile
        ends with nothing kept."""
        with self._lock:
            self._data = {}
            self._path.unlink(missing_ok=True)

    def undo(self) -> tuple[dict[str, Any], list[LongTermFact]]:
        """Take the last applied review back: ``({restored, skipped}, the facts that are current again)``. Its proposal, when
        it is still the current one, can be applied once more."""
        with self._lock:
            review, last = self._data.get("review"), self._data.get("last")
            if last is None:
                raise ReviewRefused("no applied review to undo")
            if review and review["state"] == "running":
                raise ReviewBusy("a review is running — wait for it to end")
            done = self._repo.edit_facts(self._user_id, lambda facts: undo_review(facts, last))
            self._data["last"] = None
            if review and review["id"] == last["id"] and review["state"] == "applied":
                review["state"] = "ready"
            self._save_quietly()
            back = {text for text, before, after in last["changed"] if after[0] and not before[0]} & set(done["restored"])
            facts = [f for f in self._repo.facts(self._user_id) if f.fact in back and not f.obsolete]
            return {"restored": len(done["restored"]), "skipped": done["skipped"]}, facts
