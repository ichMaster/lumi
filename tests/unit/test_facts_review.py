"""v5.11 LUMI-392 — the review of the facts (core/facts_review.py): the list and its ranges, the check of what the model
answers, apply and undo as pure functions, and the job with its file. The model is a mock: no paid call."""

from __future__ import annotations

import json
import threading
from dataclasses import replace
from datetime import UTC, datetime

import pytest

import core.facts_review as fr
from core.agent import build_core
from core.config import Config
from core.facts_review import (
    Findings,
    ReviewBusy,
    ReviewRefused,
    apply_review,
    review_client,
    undo_review,
)
from core.llm import LLMError, MockLLMClient, ResponseStats
from core.repository import LongTermFact
from core.usage import pricing_for
from state.local_store import JsonRepository

NOW = "2026-12-29T12:00:00+00:00"


def fact(text: str, day: int = 1, **marks) -> LongTermFact:
    return LongTermFact(user_id="owner", fact=text, meta="", confidence=marks.pop("confidence", 0.8),
                        ts=f"2026-12-{day:02d}T10:00:00+00:00", **marks)


def current(facts) -> list[str]:
    return [f.fact for f in facts if not f.obsolete]


def core_of(facts) -> list[str]:
    return [f.fact for f in facts if f.core and not f.obsolete]


# --- the list and the questions ----------------------------------------------------------------------------------------
def test_the_list_is_numbered_from_the_oldest_under_its_days_with_the_core_marked():
    facts = [fact("пізній", 3), fact("ядро", 1, core=True), fact("старий", 1, obsolete=True), fact("другий", 1)]
    listed = fr.numbered(facts)
    assert [f.fact for f in listed] == ["ядро", "другий", "пізній"]
    assert fr.list_text(listed, {1}) == "### 2026-12-01\n1. [ядро] ядро\n2. другий\n\n### 2026-12-03\n3. пізній"


def test_a_core_fact_is_one_her_prompt_holds_or_one_pinned_by_hand():
    facts = [fact("перший", core=True), fact("другий", core=True), fact("третій", core=True, pinned=True), fact("ні")]
    listed = fr.numbered(facts)
    assert fr.core_numbers(facts, listed, 1) == {1, 3}  # the second has the mark alone: her prompt takes one fact
    assert fr.core_numbers(facts, listed, 0) == {1, 2, 3}


@pytest.mark.parametrize(("total", "want"), [
    (1, [(1, 1)]), (10, [(1, 10)]), (11, [(1, 11)]), (12, [(1, 10), (11, 12)]), (20, [(1, 10), (11, 20)]),
    (21, [(1, 10), (11, 21)]), (0, []),
])
def test_every_number_is_in_one_range_and_a_short_rest_joins_the_one_before(total, want):
    assert fr.ranges(total, 10) == want


def test_the_authored_rules_have_their_three_parts_and_every_place_is_filled():
    rules = fr.load_rules()
    judge = fr._fill(rules.judge, **{"from": 1, "to": 9, "total": 9, "gone": "немає"})
    core = fr._fill(rules.core, size=50, gone="немає", pinned="3")
    assert "JSON" in rules.rules and "{" not in rules.rules
    assert "від 1 до 9" in judge and '"duplicates"' in judge and "щонайбільше 50" in core and '"core"' in core
    assert not any("{" + name + "}" in judge + core for name in ("from", "to", "total", "gone", "size", "pinned"))


@pytest.mark.parametrize("text", ['{"core": [1]}', '```json\n{"core": [1]}\n```', 'Here it is: {"core": [1]} done'])
def test_an_answer_is_read_with_or_without_a_fence(text):
    assert fr.parse_answer(text) == {"core": [1]}


@pytest.mark.parametrize("text", ["", "I can't", '{"core": [1', "[1, 2]", "} {"])
def test_an_answer_that_is_no_object_is_none(text):
    assert fr.parse_answer(text) is None


# --- the check of the answers --------------------------------------------------------------------------------------------
def dup(n, keep, why="same"):
    return {"n": n, "keep": keep, "why": why}


def test_only_known_numbers_of_the_range_are_taken_and_the_rest_is_counted():
    found = Findings(10, set())
    found.judged({"duplicates": [dup(1, 2), dup(1, 3), dup(7, 2), dup(3, 3), dup(4, 99), dup("5", 2), dup(True, 2), "x"],
                  "outdated": [{"n": 2, "newer": 9, "why": "moved"}, {"n": 5, "newer": 4}, {"n": 3}],
                  "irrelevant": {"n": 3}}, 1, 5)
    assert found.gone == {1: ("duplicates", 2, "same"), 2: ("outdated", 9, "moved")}
    assert found.ignored == 9


def test_the_fact_that_stays_is_the_last_of_a_chain_and_a_loop_is_not_taken():
    found = Findings(9, set())
    found.judged({"duplicates": [dup(1, 2), dup(2, 3), dup(3, 1)]}, 1, 9)
    assert found.ignored == 1 and [(x["n"], x["other"]) for x in found.proposal()["duplicates"]] == [(1, 3), (2, 3)]


def test_a_fact_that_stays_for_another_is_not_irrelevant_in_either_order():
    found = Findings(9, set())
    found.judged({"duplicates": [dup(1, 2)], "irrelevant": [{"n": 2, "why": "x"}]}, 1, 9)
    assert set(found.gone) == {1} and found.ignored == 1
    for core in (set(), {5}):  # also when the irrelevant one is a core fact, which stays until the owner says otherwise
        later = Findings(9, core)
        later.judged({"irrelevant": [{"n": 5, "why": "x"}]}, 1, 5)
        later.judged({"duplicates": [dup(6, 5)]}, 6, 9)
        assert set(later.gone) == {5} and later.ignored == 1


def test_a_core_fact_is_never_among_the_ticked_lists_and_stays_for_its_duplicates():
    found = Findings(9, {2})
    found.judged({"duplicates": [dup(1, 2), dup(2, 3)], "irrelevant": [{"n": 4, "why": " a \n b "}]}, 1, 9)
    got = found.proposal()
    assert got["duplicates"] == [{"n": 1, "why": "same", "other": 2}]
    assert got["calls"] == [{"n": 2, "why": "same", "other": 3, "kind": "duplicates"}]
    assert got["irrelevant"] == [{"n": 4, "why": "a b"}] and found.ticked() == {1, 4}


def test_the_new_core_has_no_dropped_no_pinned_and_no_double_fact_and_keeps_its_size():
    found = Findings(9, {2})
    found.judged({"duplicates": [dup(1, 2), dup(2, 3)]}, 1, 9)
    assert found.ranked({"core": [9, 1, 9, 5, 0, "7", 2, 8, 6]}, 4, {5}) == [9, 2, 8, 6]
    assert found.ignored == 5
    assert found.ranked({"core": "all"}, 4, set()) == [] == found.ranked({}, 4, set())


# --- apply and undo ---------------------------------------------------------------------------------------------------------
def review_of(facts, core_max=0, core=(), **lists) -> dict:
    listed = fr.numbered(facts)
    held = fr.core_numbers(facts, listed, core_max)
    return {"id": "r1", "model": "claude-opus-5-6",
            "list": [{"text": f.fact, "confidence": f.confidence, "core": f.core, "pinned": f.pinned, "held": n in held}
                     for n, f in enumerate(listed, 1)],
            "proposal": {"duplicates": [], "outdated": [], "irrelevant": [], "calls": [], "core": list(core)} | lists}


FACTS = [fact("закріплений", 2, core=True, pinned=True), fact("давнє ядро", 1, core=True), fact("пес Рекс", 3),
         fact("має пса на ім'я Рекс", 4), fact("любить чай", 5), fact("болить голова", 6), fact("колишнє", 1, obsolete=True)]
# numbers: 1 давнє ядро · 2 закріплений · 3 пес Рекс · 4 має пса на ім'я Рекс · 5 любить чай · 6 болить голова
REVIEW = review_of(FACTS, duplicates=[{"n": 3, "other": 4, "why": ""}], irrelevant=[{"n": 6, "why": ""}], core=[5, 4])


def test_apply_drops_the_ticked_facts_and_puts_the_core_in_its_order_after_the_pinned_ones():
    rows, done = apply_review(FACTS, REVIEW, drop=[3, 6], core=[5, 4], now=NOW)
    by = {f.fact: f for f in rows}
    assert core_of(rows) == ["закріплений", "любить чай", "має пса на ім'я Рекс"]
    assert current(rows) == ["закріплений", "любить чай", "має пса на ім'я Рекс", "давнє ядро"]
    assert (by["пес Рекс"].replaced_by, by["пес Рекс"].obsolete_ts) == ("має пса на ім'я Рекс", NOW)
    assert by["болить голова"].obsolete and by["болить голова"].replaced_by is None
    assert by["любить чай"].pinned is False  # chosen by the model, not by hand: the next review may let it go
    assert len(rows) == len(FACTS)  # nothing is deleted
    assert (done["obsolete"], done["core"], done["skipped"]) == (2, 3, [])


def test_undo_gives_back_every_mark_and_the_order():
    rows, done = apply_review(FACTS, REVIEW, drop=[3, 6], core=[5, 4], now=NOW)
    back, out = undo_review(rows, json.loads(json.dumps(done)))  # as the file keeps it
    assert back == FACTS and out["skipped"] == []


def test_no_core_ticked_leaves_the_core_and_the_order_as_they_are():
    for none in (None, []):
        rows, done = apply_review(FACTS, REVIEW, drop=[6], core=none, now=NOW)
        assert core_of(rows) == core_of(FACTS) and [f.fact for f in rows] == [f.fact for f in FACTS]
        assert done["core"] is None and undo_review(rows, done)[0] == FACTS


@pytest.mark.parametrize(("drop", "core"), [([4], None), (["3"], None), ([True], None), ("3", None), (None, [1]), (None, 5)])
def test_a_number_that_is_not_in_the_proposal_is_refused(drop, core):
    with pytest.raises(ReviewRefused):
        apply_review(FACTS, REVIEW, drop=drop, core=core, now=NOW)


def test_nothing_ticked_is_refused():
    with pytest.raises(ReviewRefused, match="nothing is ticked"):
        apply_review(FACTS, REVIEW, drop=[], core=[], now=NOW)


def test_a_fact_changed_since_the_proposal_is_skipped_and_named_and_keeps_its_marks():
    since = [replace(f, confidence=0.4) if f.fact == "болить голова" else
             replace(f, core=True) if f.fact == "любить чай" else f for f in FACTS]
    rows, done = apply_review(since, REVIEW, drop=[3, 6], core=[5, 4], now=NOW)
    assert done["skipped"] == ["болить голова", "любить чай"] and done["obsolete"] == 1
    assert core_of(rows) == ["закріплений", "має пса на ім'я Рекс", "любить чай"]  # hers by hand, after the chosen ones


def test_a_fact_is_not_dropped_when_the_one_that_should_stay_is_gone():
    since = [replace(f, obsolete=True) if f.fact == "має пса на ім'я Рекс" else f for f in FACTS]
    rows, done = apply_review(since, REVIEW, drop=[3], core=[5], now=NOW)
    assert "пес Рекс" in current(rows) and done["skipped"] == ["пес Рекс"]


def test_a_fact_pinned_since_stays_first_and_one_added_since_is_not_touched():
    since = [replace(f, core=True, pinned=True) if f.fact == "любить чай" else f for f in FACTS] + [fact("новий", 9, core=True)]
    rows, done = apply_review(since, REVIEW, drop=[], core=[5, 4], now=NOW)
    assert core_of(rows) == ["закріплений", "любить чай", "має пса на ім'я Рекс", "новий"] and done["skipped"] == []


def test_a_pinned_fact_goes_only_by_the_owners_tick():
    review = review_of(FACTS, calls=[{"n": 2, "kind": "irrelevant", "why": ""}], core=[5])
    assert core_of(apply_review(FACTS, review, drop=[], core=[5], now=NOW)[0]) == ["закріплений", "любить чай"]
    rows, done = apply_review(FACTS, review, drop=[2], core=[5], now=NOW)
    assert core_of(rows) == ["любить чай"] and undo_review(rows, done)[0] == FACTS


def test_undo_leaves_alone_what_was_changed_or_added_after_the_apply():
    rows, done = apply_review(FACTS, REVIEW, drop=[3, 6], core=[5, 4], now=NOW)
    rows = [replace(f, obsolete=False, replaced_by=None, obsolete_ts=None) if f.fact == "болить голова" else f for f in rows]
    rows = [fact("закріплений потім", 20, core=True, pinned=True), *rows, fact("доданий потім", 20)]
    back, out = undo_review(rows, done)
    assert out["skipped"] == ["болить голова"]
    assert core_of(back) == ["закріплений потім", "закріплений", "давнє ядро"]
    assert [f.fact for f in back if f.fact not in ("закріплений потім", "доданий потім")] == [f.fact for f in FACTS]
    assert back[-1].fact == "доданий потім"


def test_an_undo_leaves_what_she_learned_since_behind_the_old_core():  # code review #1
    """Days after the apply: the extraction added core guesses at the end, the owner corrected a core fact twice."""
    rows, done = apply_review(FACTS, REVIEW, drop=[3, 6], core=[5, 4], now=NOW)
    learned = [fact(f"нове {n}", 20, core=True) for n in range(60)]
    back, out = undo_review([*rows, *learned], done)
    assert core_of(back)[:2] == ["закріплений", "давнє ядро"] and core_of(back)[2:] == [f.fact for f in learned]
    assert out["skipped"] == [] and back[:len(FACTS)] == FACTS


def test_a_fact_corrected_since_the_apply_takes_the_place_of_the_old_one_after_an_undo():  # code review #1
    facts = [fact("закріплений", 1, core=True, pinned=True), fact("перше", 2, core=True), fact("друге", 3, core=True), fact("інше", 4)]
    review = review_of(facts, core=[2, 4])
    rows, done = apply_review(facts, review, drop=None, core=[2, 4], now=NOW)

    def corrected(rows, text, new):  # as core.facts_view.change_facts does: the old row obsolete, the new one in its place
        i = next(i for i, f in enumerate(rows) if f.fact == text)
        return [*rows[:i], replace(rows[i], fact=new, replaced_by=None), replace(rows[i], obsolete=True, obsolete_ts=NOW, replaced_by=new, core=False),
                *rows[i + 1:]]
    for text, new in (("перше", "перше, точніше"), ("перше, точніше", "перше, ще точніше"), ("закріплений", "закріплений, точніше")):
        rows = corrected(rows, text, new)
    back, out = undo_review(rows, done)
    assert core_of(back) == ["закріплений, точніше", "перше, ще точніше", "друге"] and len(back) == len(rows)
    before = [fact("поза ядром", 1), *facts[:3]]  # it stood before the core; the review put it in
    rows, done = apply_review(before, review_of(before, core=[1]), drop=None, core=[1], now=NOW)
    back, _ = undo_review(corrected(rows, "поза ядром", "поза ядром, точніше"), done)
    assert core_of(back) == ["закріплений", "перше", "друге", "поза ядром, точніше"]


def test_the_core_stays_when_every_chosen_fact_changed_meanwhile():  # code review #6
    since = [replace(f, confidence=0.4) if f.fact == "любить чай" else f for f in FACTS]
    rows, done = apply_review(since, REVIEW, drop=None, core=[5], now=NOW)
    assert rows == since and (done["core"], done["skipped"], done["order"]) == (None, ["любить чай"], None)


# --- the job ------------------------------------------------------------------------------------------------------------------
class Model(MockLLMClient):
    """Answers the questions in turn; every call costs the same tokens."""

    def __init__(self, *answers, stop: str | None = None) -> None:
        super().__init__(replies=[a if isinstance(a, str) else json.dumps(a) for a in answers])
        self._stop = stop

    def reply(self, system, messages, model, cache_prefix=None, **kw):
        assert cache_prefix == system  # the whole list is the cached prefix of every call
        text = super().reply(system, messages, model, cache_prefix)
        self.last_stats = ResponseStats(model=model, latency_ms=5, input_tokens=100, output_tokens=1000,
                                        cache_read_tokens=2000, cache_write_tokens=0, stop_reason=self._stop)
        return text


JUDGED = {"duplicates": [{"n": 3, "keep": 4, "why": "same dog"}], "outdated": [], "irrelevant": [{"n": 6, "why": "one day"}]}


@pytest.fixture
def made(tmp_path):
    repo = JsonRepository(tmp_path / "store.json")
    repo.edit_facts("owner", lambda _: (list(FACTS), None))
    records = []

    def make(llm, **kw):
        def client():
            if isinstance(llm, Exception):
                raise llm
            return llm
        return fr.FactsReview(repo, kw.pop("user_id", "owner"), path=tmp_path / "facts-review" / "owner.json",
                              model="claude-opus-5-6", make_llm=client, clock=lambda: datetime(2026, 12, 29, 12, tzinfo=UTC),
                              record=lambda *a: records.append(a), **kw)
    return make, repo, records, tmp_path / "facts-review" / "owner.json"


def test_a_review_goes_from_the_question_to_the_proposal_and_back(made):
    make, repo, records, path = made
    review = make(Model(JUDGED, {"core": [5, 4]}))
    before = review.view()
    assert before["state"] == "none" and before["review"] is None is before["last"]
    assert before["next"] | {"cost": 0} == {"model": "claude-opus-5-6", "facts": 6, "core_size": 50, "calls": 2, "cost": 0}
    review.start()()
    view = review.view()
    got = view["review"]
    assert view["state"] == "ready" and (got["done"], got["calls"], got["ignored"], got["error"]) == (2, 2, 0, None)
    assert got["usage"] == {"input": 200, "output": 2000, "cache_read": 4000, "cache_write": 0, "ms": got["usage"]["ms"],
                            "cost": pytest.approx(0.0424)}
    assert got["proposal"]["duplicates"] == [{"n": 3, "why": "same dog", "text": "пес Рекс",
                                              "other": {"n": 4, "text": "має пса на ім'я Рекс"}}]
    assert [(x["text"], x["pinned"], x["held"]) for x in got["proposal"]["core"]] == [
        ("закріплений", True, True), ("любить чай", False, False), ("має пса на ім'я Рекс", False, False)]
    assert [x["text"] for x in got["proposal"]["leaves"]] == ["давнє ядро"]
    assert repo.facts("owner") == FACTS  # nothing is changed before the owner applies it
    assert [r[1] for r in records] == ["claude-opus-5-6"] * 2

    assert review.apply(got["id"], drop=[3, 6], core=[5, 4]) == {"obsolete": 2, "core": 3, "skipped": []}
    assert core_of(repo.facts("owner")) == ["закріплений", "любить чай", "має пса на ім'я Рекс"]
    assert review.view()["state"] == "applied" and review.view()["last"]["obsolete"] == 2
    with pytest.raises(ReviewRefused):
        review.apply(got["id"], drop=[3])  # once

    again = make(Model())  # a restart: the file has all of it
    done, facts = again.undo()
    assert done["skipped"] == [] and {f.fact for f in facts} == {"пес Рекс", "болить голова"}
    assert repo.facts("owner") == FACTS and again.view()["state"] == "ready" and again.view()["last"] is None
    with pytest.raises(ReviewRefused, match="no applied review"):
        again.undo()


def test_the_questions_name_the_range_what_is_gone_and_what_is_pinned(made, monkeypatch):
    monkeypatch.setattr(fr, "ranges", lambda total: [(1, 3), (4, total)])
    make, *_ = made
    llm = Model({"duplicates": [{"n": 3, "keep": 4, "why": ""}]}, {"irrelevant": [{"n": 6, "why": ""}]}, {"core": [5]})
    make(llm, core_max=4).start()()
    asked = [c["messages"][0]["content"] for c in llm.calls]
    assert "від 1 до 3" in asked[0] and "лишаються: немає" in asked[0]
    assert "від 4 до 6" in asked[1] and "лишаються: 3" in asked[1]
    assert "щонайбільше 3" in asked[2] and "прибрати: 3, 6" in asked[2] and "словами: 2" in asked[2]  # 4, less the pinned one
    assert len({c["system"] for c in llm.calls}) == 1 and "2. [ядро] закріплений" in llm.calls[0]["system"]


def test_a_core_full_of_pinned_facts_is_not_ranked(made):
    make, *_ = made
    llm = Model(JUDGED)
    review = make(llm, core_max=1)
    review.start()()
    assert len(llm.calls) == 1 and review.view()["state"] == "ready"
    assert review.view()["review"]["proposal"]["core"] == [] == review.view()["review"]["proposal"]["leaves"]


def test_an_answer_that_cannot_be_read_is_asked_for_once_more(made):
    make, *_ = made
    llm = Model("sorry", JUDGED, {"core": [5]})
    review = make(llm)
    review.start()()
    assert review.view()["state"] == "ready" and len(llm.calls) == 3
    assert review.view()["review"]["usage"]["output"] == 3000  # the useless answer is on the bill too


@pytest.mark.parametrize(("llm", "line", "calls"), [
    (Model("sorry"), "could not be read, twice", 2),
    (Model('{"core": [', stop="max_tokens"), "was cut, twice", 2),
    (Model("", stop="refusal"), "declined to answer", 1),
])
def test_a_failed_review_says_why_and_changes_nothing(made, llm, line, calls):
    make, repo, *_ = made
    review = make(llm)
    review.start()()
    view = review.view()
    assert view["state"] == "failed" and line in view["review"]["error"] and len(llm.calls) == calls
    assert repo.facts("owner") == FACTS and view["next"]["facts"] == 6
    with pytest.raises(ReviewRefused):
        review.apply(view["review"]["id"], drop=[3])


def test_a_call_that_raises_fails_the_review_with_its_line(made):
    make, *_ = made

    class Down(MockLLMClient):
        def reply(self, *a, **kw):
            raise LLMError("Claude call failed: overloaded")

    review = make(Down())
    review.start()()
    assert review.view()["review"]["error"] == "Claude call failed: overloaded"


def test_without_a_key_or_without_facts_nothing_starts(made):
    make, repo, _, path = made
    with pytest.raises(ReviewRefused, match="no key"):
        make(LLMError("no key")).start()
    with pytest.raises(ReviewRefused, match="no facts"):
        make(Model(), user_id="somebody else").start()
    assert not path.exists()


def test_one_review_at_a_time_and_none_is_applied_or_undone_while_it_runs(made):
    make, *_ = made
    asked, go = threading.Event(), threading.Event()

    class Slow(Model):
        def reply(self, *a, **kw):
            asked.set()
            assert go.wait(5)
            return super().reply(*a, **kw)

    review = make(Model(JUDGED, {"core": [5]}))
    review.start()()
    review.apply(review.view()["review"]["id"], drop=[3])
    review._make_llm = lambda: Slow(JUDGED, {"core": [5]})
    job = threading.Thread(target=review.start())
    job.start()
    assert asked.wait(5)
    view = review.view()
    assert view["state"] == "running" and view["next"] is None and view["review"]["done"] == 0
    for refused in (review.start, review.undo):
        with pytest.raises(ReviewBusy):
            refused()
    with pytest.raises(ReviewRefused):
        review.apply(view["review"]["id"], drop=[3])
    go.set()
    job.join(5)
    assert review.view()["state"] == "ready" and review.view()["last"]["obsolete"] == 1  # the applied one can still go back


def test_a_review_the_server_did_not_finish_reads_as_failed(made):
    make, *_ = made
    make(Model(JUDGED)).start()  # the job never ran
    view = make(Model()).view()
    assert view["state"] == "failed" and "the server stopped" in view["review"]["error"]


def test_a_file_that_cannot_be_read_starts_from_nothing(made):
    make, _, _, path = made
    path.parent.mkdir()
    for text in ("{broken", "[]"):
        path.write_text(text)
        assert make(Model()).view()["state"] == "none"


def test_half_an_emoji_in_a_reason_stops_nothing(made):  # code review #5
    make, repo, _records, path = made
    review = make(Model('{"duplicates": [], "irrelevant": [{"n": 6, "why": "one \\ud83d day"}]}', {"core": [5]}))
    review.start()()
    view = review.view()
    assert view["state"] == "ready" and view["review"]["proposal"]["irrelevant"][0]["why"] == "one ? day"
    assert json.loads(path.read_text(encoding="utf-8"))["review"]["state"] == "ready"
    assert review.apply(view["review"]["id"], drop=[6])["obsolete"] == 1


@pytest.mark.parametrize("odd", [{}, {"result": {"duplicates": []}}, {"duplicates": "none"}])
def test_an_answer_of_another_shape_is_asked_for_once_more(made, odd):  # code review #8
    make, *_ = made
    review = make(Model(odd, JUDGED, odd, {"core": [5]}))
    review.start()()
    view = review.view()["review"]
    assert [x["n"] for x in view["proposal"]["duplicates"]] == [3] and [x["n"] for x in view["proposal"]["core"]] == [2, 5]
    assert (view["done"], view["usage"]["output"]) == (2, 4000)  # four calls paid
    review = make(Model(odd, odd))
    review.start()()
    assert review.view()["state"] == "failed" and "could not be read, twice" in review.view()["review"]["error"]


def test_a_wipe_stops_the_calls_of_a_running_review(made):  # code review #7
    make, _repo, _records, path = made

    class Wiping(Model):
        def reply(self, *a, **kw):
            review.forget()  # /forget while the model reads the first range
            return super().reply(*a, **kw)

    llm = Wiping(JUDGED, {"core": [5]})
    review = make(llm)
    review.start()()
    assert len(llm.calls) == 1 and review.view()["state"] == "none" and not path.exists()


def test_what_undo_needs_is_written_before_a_fact_changes(made, monkeypatch):  # code review #4
    make, repo, _records, path = made
    review = make(Model(JUDGED, {"core": [5]}))
    review.start()()
    before, number = repo.facts("owner"), review.view()["review"]["id"]
    real = review._save

    def full():
        raise OSError("No space left on device")
    monkeypatch.setattr(review, "_save", full)
    with pytest.raises(OSError):
        review.apply(number, drop=[3])
    assert repo.facts("owner") == before and review.view()["state"] == "ready" and review.view()["last"] is None
    monkeypatch.setattr(review, "_save", real)
    persist = repo._persist
    monkeypatch.setattr(repo, "_persist", full)
    with pytest.raises(OSError):
        review.apply(number, drop=[3])
    assert repo.facts("owner") == before and make(Model()).view()["state"] == "ready"  # the file says so too

    def stopped():  # the store is written, and the server is gone before anything else
        persist()
        raise SystemExit
    monkeypatch.setattr(repo, "_persist", persist)
    review.apply(number, drop=[3])
    again = make(Model())  # the next start, from the file alone
    assert again.view()["last"]["obsolete"] == 1
    again.undo()
    assert repo.facts("owner") == before and json.loads(path.read_text(encoding="utf-8"))["last"] is None


def test_the_estimate_grows_with_the_list_and_counts_the_calls():
    small, large = fr.estimate("claude-opus-5-6", 5_000, 99), fr.estimate("claude-opus-5-6", 190_000, 2538)
    assert small["calls"] == 2 and large["calls"] == 7 + 1
    assert 0 < small["cost"] < 1 < large["cost"] < 6
    assert fr.estimate("claude-opus-5-6", 190_000, 2538, "1h")["cost"] > large["cost"]  # a longer lifetime costs more to write
    assert fr.cost_usd("claude-opus-5-6", ttl="1h", cache_write=1_000_000) == 8.0 != fr.cost_usd("claude-opus-5-6", cache_write=1_000_000)


# --- the core's side -------------------------------------------------------------------------------------------------------------
def _core(tmp_path, **cfg):
    config = Config(store_path=tmp_path / "data" / "store.json", cache_monitor=True, **cfg)
    repo = JsonRepository(config.store_path)
    repo.edit_facts("owner", lambda _: (list(FACTS), None))
    return build_core(config=config, llm=MockLLMClient(), repository=repo)


def test_the_review_runs_on_claude_whatever_her_replies_run_on():
    client = review_client(Config(provider="gemini", api_key="sk-test", facts_review_model="claude-opus-5-6",
                                  max_tokens=100, effort="low", prompt_cache_ttl="1h", tool_step_routing=True))
    kwargs = client._base_kwargs("SYS", [{"role": "user", "content": "x"}], "claude-opus-5-6", "SYS")
    assert kwargs["max_tokens"] == fr.REVIEW_MAX_TOKENS and kwargs["output_config"] == {"effort": "high"}
    assert kwargs["thinking"]["type"] == "adaptive"
    assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}  # the instance's lifetime (code review #9)
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        review_client(Config(provider="gemini", api_key=None))


def test_the_core_keeps_the_file_beside_her_store_and_records_every_call(tmp_path):
    core = _core(tmp_path, facts_core_max=30, facts_review_model="claude-opus-5-6")
    review, llm = core.facts_review, Model(JUDGED, {"core": [5]})
    review._make_llm = lambda: llm
    review.start()()
    assert review.view()["state"] == "ready" and "щонайбільше 29" in llm.calls[1]["messages"][0]["content"]
    assert (tmp_path / "data" / "facts-review" / "owner.json").is_file()
    records = [json.loads(line) for line in (tmp_path / "data" / "cache-log.jsonl").read_text().splitlines()]
    assert [(r["kind"], r["origin"], r["model"], r["output"]) for r in records] == [("review", "review", "claude-opus-5-6", 1000)] * 2
    assert core.totals.output_tokens == 0  # not part of her conversation


def test_wiping_her_memory_wipes_the_review_with_the_texts_in_it(tmp_path):
    core = _core(tmp_path)
    core.facts_review._make_llm = lambda: Model(JUDGED, {"core": [5]})
    core.facts_review.start()()
    path = tmp_path / "data" / "facts-review" / "owner.json"
    core.clear_memory("somebody else")
    assert path.exists()
    core.clear_memory()
    assert not path.exists() and core.facts_review.view()["state"] == "none"


def test_the_price_of_the_reviews_model_is_known():
    assert (pricing_for("claude-opus-5-6").input, pricing_for("claude-opus-5-6").output) == (4.0, 20.0)
