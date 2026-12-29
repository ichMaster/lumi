"""v5.8 LUMI-377 — the facts she keeps about the owner: the list and its corrections (``core/facts_view.py``), written once
by ``Repository.edit_facts``.

Pinned: nothing is ever deleted — every earlier text stays, the number of rows never falls; a corrected core fact keeps its
place in her prompt, a pinned one goes first; a text stands in the list once; a refusal names the reason and changes
nothing; the list's orders, filters, search and paging."""

from __future__ import annotations

import json
from zoneinfo import ZoneInfo

import pytest

from core.facts_view import (
    FACT_TEXT_MAX,
    SOURCE_ADDED,
    SOURCE_CORRECTED,
    FactRefused,
    UnknownFact,
    change_facts,
    facts_page,
    prompt_facts,
)
from core.repository import LongTermFact
from state.local_store import JsonRepository
from state.sqlite_store import SqliteRepository

KYIV = ZoneInfo("Europe/Kyiv")
NOW = "2026-12-25T12:00:00+02:00"
STORES = (JsonRepository, SqliteRepository)


def _fact(text: str, day: int = 1, **kw) -> LongTermFact:
    return LongTermFact("owner", text, kw.pop("meta", ""), kw.pop("confidence", 0.5), f"2026-11-{day:02d}T08:00:00+00:00", **kw)


FACTS = [_fact("п'є чай", 1, core=True), _fact("має кота", 2), _fact("жив біля моря", 3, core=True, obsolete=True),
         _fact("працює вночі", 4, core=True), _fact("читає про птахів", 5, meta="з розмови про зорі"),
         _fact("не любить поспіху", 6, core=True)]


def _change(action, facts=FACTS, **kw):
    return change_facts(facts, action, user_id="owner", now=NOW, **kw)


def _core(rows) -> list[str]:
    return [f.fact for f in prompt_facts(rows, 0)]


# --- the corrections ----------------------------------------------------------------------------------------------
def test_a_corrected_fact_takes_the_old_ones_place_and_the_old_one_is_kept():
    rows, change = _change("correct", fact="працює вночі", text="  працює   вранці ", confidence=0.9)
    assert _core(rows) == ["п'є чай", "працює вранці", "не любить поспіху"] and len(rows) == len(FACTS) + 1
    new = next(f for f in rows if f.fact == "працює вранці")
    assert (new.core, new.confidence, new.meta, new.ts, new.obsolete) == (True, 0.9, SOURCE_CORRECTED, NOW, False)
    old = next(f for f in rows if f.fact == "працює вночі")
    assert (old.obsolete, old.replaced_by, old.obsolete_ts, old.confidence, old.core) == (True, "працює вранці", NOW, 0.5, True)
    assert (change.before.fact, change.after) == ("працює вночі", new) and not change.before.obsolete


def test_only_the_confidence_or_the_core_mark_changes_the_row_itself():
    rows, change = _change("correct", fact="має кота", text="має кота", confidence=0.95)
    assert len(rows) == len(FACTS) and rows[1] == _fact("має кота", 2, confidence=0.95) == change.after
    rows, _ = _change("correct", fact="має кота", core=True)
    assert _core(rows)[0] == "має кота" and len(rows) == len(FACTS)
    rows, _ = _change("correct", fact="п'є чай", core=False, confidence=0.5)
    assert _core(rows) == ["працює вночі", "не любить поспіху"]


def test_a_fact_whose_text_is_not_touched_keeps_it_as_it_is_stored():  # code review #2
    odd, long = _fact("живе в\u00a0Києві,  біля парку", 7), _fact("ж" * (FACT_TEXT_MAX + 40), 8)
    for kept in (odd, long):
        for kw in ({}, {"text": kept.fact}):
            rows, change = _change("correct", [*FACTS, kept], fact=kept.fact, confidence=0.9, **kw)
            assert len(rows) == len(FACTS) + 1 and change.after.fact == kept.fact and change.after.confidence == 0.9


def test_a_current_row_names_no_replacement():  # code review #20: brought back by hand, its old mark left on it
    back = _fact("має пса", 7, core=True, replaced_by="має кота", obsolete_ts=NOW)
    rows = [*FACTS, back]
    for action, kw in (("correct", {"text": "має двох псів"}), ("correct", {"confidence": 0.9}), ("pin", {}), ("unpin", {})):
        after = _change(action, rows, fact="має пса", **kw)[1].after
        assert (after.replaced_by, after.obsolete_ts, after.obsolete) == (None, None, False), action
    with pytest.raises(FactRefused, match="nothing"):
        _change("correct", rows, fact="має пса", confidence=0.5)
    assert _change("obsolete", rows, fact="має пса")[1].after.replaced_by is None


def test_a_correction_that_also_pins_goes_first():
    rows, _ = _change("correct", fact="має кота", text="має двох котів", core=True)
    assert _core(rows)[0] == "має двох котів" and len(rows) == len(FACTS) + 1


def test_correcting_back_brings_the_kept_row_back():
    rows, _ = _change("correct", fact="працює вночі", text="працює вранці")
    rows, change = _change("correct", rows, fact="працює вранці", text="працює вночі")
    assert len(rows) == len(FACTS) + 1 and _core(rows) == ["п'є чай", "працює вночі", "не любить поспіху"]
    assert change.after.ts == FACTS[3].ts and (change.after.replaced_by, change.after.obsolete_ts) == (None, None)
    assert next(f for f in rows if f.fact == "працює вранці").replaced_by == "працює вночі"


def test_an_added_fact_and_a_pinned_one():
    rows, change = _change("add", text="грає на гітарі")
    assert rows[-1] == change.after and change.before is None and len(rows) == len(FACTS) + 1
    assert (change.after.meta, change.after.confidence, change.after.core) == (SOURCE_ADDED, 0.8, False)
    rows, _ = _change("add", text="грає на гітарі", core=True, confidence=1)
    assert _core(rows)[0] == "грає на гітарі"
    rows, _ = _change("pin", fact="не любить поспіху")  # in the core already, but not among the first
    assert _core(rows) == ["не любить поспіху", "п'є чай", "працює вночі"]
    rows, _ = _change("pin", fact="має кота")
    assert _core(rows)[0] == "має кота" and prompt_facts(rows, 1)[0].fact == "має кота"
    rows, _ = _change("unpin", rows, fact="має кота")
    assert "має кота" not in _core(rows) and len(rows) == len(FACTS)
    rows, _ = _change("add", [], text="перший", core=True)
    assert _core(rows) == ["перший"]


def test_the_mark_of_a_hand_pin_follows_the_correction_that_made_it():  # v5.11 LUMI-391
    def pinned(action, facts=FACTS, **kw):
        rows, change = _change(action, facts, **kw)
        return rows, change.after.pinned

    assert not any(f.pinned for f in FACTS)  # the core mark alone never says it
    rows, by_hand = pinned("pin", fact="працює вночі")
    assert by_hand and [f.fact for f in rows if f.pinned] == ["працює вночі"]
    assert pinned("add", text="грає на гітарі", core=True)[1] and not pinned("add", text="грає на гітарі")[1]
    assert pinned("correct", fact="має кота", core=True)[1]  # put into the core in the dialog
    assert not pinned("correct", fact="працює вночі", confidence=0.9)[1]  # in the core already: nobody pinned it
    assert not pinned("correct", fact="працює вночі", core=True, text="працює вдень")[1]
    rows, by_hand = pinned("correct", rows, fact="працює вночі", text="працює вдень")  # another wording of the pinned one
    assert by_hand
    assert not pinned("correct", rows, fact="працює вдень", core=False)[1] and not pinned("unpin", rows, fact="працює вдень")[1]
    gone, _ = pinned("obsolete", rows, fact="працює вдень")
    assert pinned("restore", gone, fact="працює вдень")[1]  # it comes back as it was


@pytest.mark.parametrize("store", STORES)
def test_a_store_written_before_the_mark_loads_and_the_mark_survives_a_reopen(tmp_path, store):  # v5.11 LUMI-391
    path = tmp_path / "store.json"
    repo = store(path)
    for f in FACTS:
        repo.add_fact(f)
    getattr(repo, "close", lambda: None)()
    data = json.loads(path.read_text(encoding="utf-8"))
    for row in data["facts"]["owner"]:
        del row["pinned"]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    again = store(path)
    assert again.facts("owner") == FACTS
    again.edit_facts("owner", lambda facts: _change("pin", facts, fact="має кота"))
    getattr(again, "close", lambda: None)()
    assert [f.fact for f in store(path).facts("owner") if f.pinned] == ["має кота"]


def test_an_added_text_that_was_kept_as_obsolete_comes_back():
    rows, change = _change("add", text="жив біля моря", confidence=0.7)
    assert len(rows) == len(FACTS) and [f.fact for f in rows].count("жив біля моря") == 1
    assert (change.after.obsolete, change.after.confidence, change.after.ts) == (False, 0.7, FACTS[2].ts)


def test_obsolete_and_restored_at_the_same_place():
    rows, change = _change("obsolete", fact="п'є чай")
    assert _core(rows) == ["працює вночі", "не любить поспіху"] and len(rows) == len(FACTS)
    assert change.after.obsolete_ts == NOW and change.after.replaced_by is None
    rows, change = _change("restore", rows, fact="п'є чай")
    assert rows == FACTS and change.after == FACTS[0]


@pytest.mark.parametrize("action,kw,why", [
    ("add", {"text": "  \n "}, "empty"), ("add", {}, "empty"), ("add", {"text": "ж" * (FACT_TEXT_MAX + 1)}, "501"),
    ("add", {"text": "кава \ud83d"}, "broken character"), ("correct", {"fact": "має кота", "text": "\ud83d"}, "broken character"),
    ("add", {"text": "має кота"}, "already keeps"), ("correct", {"fact": "має кота", "text": "п'є чай"}, "already keeps"),
    ("correct", {"fact": "має кота", "text": "має кота"}, "nothing"), ("correct", {"fact": "має кота", "confidence": 1.5}, "0 to 1"),
    ("add", {"text": "нове", "confidence": float("nan")}, "0 to 1"), ("correct", {"fact": "жив біля моря", "text": "x"}, "restore"),
    ("obsolete", {"fact": "жив біля моря"}, "restore"), ("pin", {"fact": "жив біля моря"}, "restore"),
    ("restore", {"fact": "має кота"}, "current already"), ("unpin", {"fact": "має кота"}, "not in the identity core"),
    ("delete", {"fact": "має кота"}, "unknown action")])
def test_a_refusal_says_why(action, kw, why):
    with pytest.raises(FactRefused, match=why):
        _change(action, **kw)


@pytest.mark.parametrize("action", ["correct", "obsolete", "restore", "pin", "unpin"])
def test_a_fact_that_is_not_there(action):
    with pytest.raises(UnknownFact):
        _change(action, fact="чуже", text="x")


def test_no_chain_of_corrections_ever_loses_a_text():
    rows, texts = list(FACTS), {f.fact for f in FACTS}
    for n, (action, kw) in enumerate([("correct", {"fact": "має кота", "text": "має пса"}), ("pin", {"fact": "має пса"}),
                                      ("correct", {"fact": "має пса", "text": "має кота", "core": False}), ("add", {"text": "малює"}),
                                      ("obsolete", {"fact": "малює"}), ("add", {"text": "малює", "core": True}),
                                      ("restore", {"fact": "жив біля моря"}), ("unpin", {"fact": "жив біля моря"})]):
        before = len(rows)
        rows, change = _change(action, rows, **kw)
        texts |= {change.after.fact}
        assert {f.fact for f in rows} == texts and before <= len(rows) == len(texts), n


# --- the list -----------------------------------------------------------------------------------------------------
def _page(facts=FACTS, **kw):
    return facts_page(facts, zone=KYIV, **{"core_max": 2} | kw)


def _texts(page) -> list[str]:
    return [i["text"] for i in page["items"]]


def test_all_is_newest_first_and_core_is_in_the_prompts_order():
    page = _page()
    assert _texts(page) == ["не любить поспіху", "читає про птахів", "працює вночі", "має кота", "п'є чай"]
    assert page["counts"] == {"current": 5, "core": 3, "in_prompt": 2, "obsolete": 1} and page["core_max"] == 2
    core = _page(show="core")
    assert [(i["text"], i["in_prompt"]) for i in core["items"]] == [("п'є чай", True), ("працює вночі", True),
                                                                   ("не любить поспіху", False)]
    assert _page(show="core", core_max=0)["counts"]["in_prompt"] == 3
    assert page["items"][-1]["when"] == "2026-11-01T10:00:00+02:00"


def test_the_obsolete_ones_are_shown_on_request_with_what_replaced_them():
    rows, _ = _change("correct", fact="працює вночі", text="працює вранці")
    assert _texts(_page(rows, show="obsolete")) == ["працює вночі", "жив біля моря"]  # the last marked first
    old = _page(rows, show="obsolete")["items"][0]
    assert (old["replaced_by"], old["obsolete_when"], old["in_prompt"]) == ("працює вранці", NOW, False)
    assert _texts(_page(rows, show="core", obsolete=True)) == ["п'є чай", "жив біля моря", "працює вранці", "працює вночі",
                                                              "не любить поспіху"]
    assert len(_texts(_page(rows, obsolete=True))) == 7


def test_the_search_reads_the_text_and_the_source():
    assert _texts(_page(query="ЗОРІ")) == ["читає про птахів"] and _page(query="ЗОРІ")["matches"] == 1
    assert _texts(_page(query="моря")) == [] and _texts(_page(query="моря", obsolete=True)) == ["жив біля моря"]


def test_paging_gives_each_fact_once_also_when_one_is_added_between():
    many = [_fact(f"факт {n}", 1 + n // 10) for n in range(47)]  # tens of them with one stamp, as a session writes them
    for show in ("all", "core"):
        rows, seen, cursor = [f if show == "all" else LongTermFact(**{**f.__dict__, "core": True}) for f in many], [], None
        while True:
            page = _page(rows, show=show, limit=10, before=cursor)
            seen += _texts(page)
            cursor = page["next"]
            if cursor is None:
                break
            rows, _ = change_facts(rows, "add", user_id="owner", now=NOW, text=f"нове {len(seen)}", core=show == "core")
        assert sorted(seen) == sorted(f.fact for f in many), show


@pytest.mark.parametrize("bad", [{"limit": 0}, {"limit": 201}, {"show": "new"}, {"before": "x"}, {"query": "a" * 201}])
def test_a_bad_question_is_refused(bad):
    with pytest.raises(ValueError):
        _page(**bad)


# --- the store ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("store", STORES)
def test_an_edit_is_written_once_survives_a_reopen_and_leaves_the_others_alone(tmp_path, store):
    repo = store(tmp_path / "s.json")
    for f in FACTS:
        repo.add_fact(f)
    repo.add_fact(LongTermFact("ada", "має кота", "", 0.5, NOW))
    writes, persist = [], type(repo)._persist
    repo._persist = lambda: (writes.append(1), persist(repo))
    change = repo.edit_facts("owner", lambda facts: _change("correct", facts, fact="має кота", text="має пса"))
    assert change.after.fact == "має пса" and writes == [1]
    again = store(tmp_path / "s.json")
    assert again.facts("owner") == repo.facts("owner") and [f.replaced_by for f in again.facts("owner")].count("має пса") == 1
    assert [(f.fact, f.obsolete) for f in again.facts("ada")] == [("має кота", False)]


def test_a_refused_or_unwritten_edit_changes_nothing(tmp_path):
    repo = JsonRepository(tmp_path / "s.json")
    repo.add_fact(FACTS[0])
    with pytest.raises(FactRefused):
        repo.edit_facts("owner", lambda facts: _change("add", facts, text="п'є чай"))

    def full():
        raise OSError("no space left")

    repo._persist = full
    with pytest.raises(OSError):
        repo.edit_facts("owner", lambda facts: _change("add", facts, text="нове"))
    assert repo.facts("owner") == [FACTS[0]] == JsonRepository(tmp_path / "s.json").facts("owner")


