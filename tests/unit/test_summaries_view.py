"""v5.8 LUMI-376 — every layer of her memory on one timeline (``core/summaries_view.py``) and what the stores and the
room give it (``Repository.session_spans``, ``AgoraSpace.digest_entries``, ``Core.summaries_page``).

Pinned: a session's span and count come from its messages, also with UTC and local stamps mixed; a chosen day has its
sessions, its day digest and its week, in that order from the top down; paging gives every entry once, also when one is
written between two pages; the search, the tiers and their counts; what is out of date says so; another user's session is
never there; the room's entries are labelled and never say "written"."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from core.agent import Core
from core.clock import fixed_clock
from core.llm import MockLLMClient
from core.repository import (
    DaySummary,
    FactsDigest,
    LongTermFact,
    SessionDigest,
    ShortSummary,
    WeekSummary,
    make_message,
)
from core.space import SpaceDigest, SpaceGist, SpaceMessage
from core.summaries_view import SUMMARIES_TEXT_MAX, summaries_page
from state.local_store import JsonRepository
from state.sqlite_store import SqliteRepository
from tests._agora_world import make_space

KYIV = ZoneInfo("Europe/Kyiv")
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=KYIV)  # a Friday
STORES = (JsonRepository, SqliteRepository)

SPANS = {"a": ("2026-11-19T08:05:00+02:00", "2026-11-19T06:20:00+00:00", 8),  # the last one stored in UTC: 08:20
         "b": ("2026-11-19T20:58:00+02:00", "2026-11-19T21:40:00+02:00", 62),
         "c": ("2026-11-11T23:50:00+02:00", "2026-11-12T00:30:00+02:00", 14)}
WORLD = {
    "summaries": [ShortSummary("owner", "c", "Детально про вівторок.", "Ніч і чай.", "2026-11-12T00:31:00+02:00"),
                  ShortSummary("owner", "a", "Детально про ранок.", "Ранок, дощ.", "2026-11-19T06:31:00+00:00"),
                  ShortSummary("owner", "b", "Детально про птахів.\n\nІ про втому.", "Птахи.", "2026-11-19T21:52:00+02:00"),
                  ShortSummary("owner", "gone", "Без повідомлень.", "", "2026-11-18T10:00:00+02:00")],
    "digests": [SessionDigest("b", "Перші сорок: дощ, рослини.", 40, "2026-11-19T21:20:00+02:00"),
                SessionDigest("ada", "чуже", 9, "2026-11-19T21:20:00+02:00")],
    "spans": SPANS,
    "days": [DaySummary("owner", "2026-11-12", "Тихий день.", 1, "2026-11-13T04:10:00+02:00"),
             DaySummary("owner", "2026-11-19", "Дощ, птахи.", 2, "2026-11-20T04:10:00+02:00")],
    "weeks": [WeekSummary("owner", "2026-11-09", "Тиждень один.", 1, "2026-11-16T04:12:00+02:00"),
              WeekSummary("owner", "2026-11-16", "Тиждень два.", 3, "2026-11-20T04:12:00+02:00")],
    "facts_digest": FactsDigest("owner", "п'є чай", 46, "2026-06-22T05:00:00+03:00"),
    "facts": [LongTermFact("owner", f"факт {n}", "", 0.5, "2026-06-01T05:00:00+03:00") for n in range(46)],
}


def _page(**kw):
    return summaries_page(**(WORLD | {"now": NOW, "zone": KYIV} | kw))


def _tags(page) -> list[tuple[str, str]]:
    return [(i["day"], i["tier"]) for i in page["items"]]


def test_the_timeline_is_newest_first_with_what_covers_more_above():
    page = _page()
    assert _tags(page) == [("2026-11-20", "week"),  # this week stands on today, not on its Sunday
                           ("2026-11-19", "day"), ("2026-11-19", "session"), ("2026-11-19", "digest"),
                           ("2026-11-19", "session"), ("2026-11-18", "session"), ("2026-11-15", "week"),
                           ("2026-11-12", "day"), ("2026-11-12", "session"), ("2026-06-22", "facts")]
    assert page["counts"] == {"session": 4, "digest": 1, "day": 2, "week": 2, "facts": 1, "room": 0} and page["next"] is None


def test_a_session_says_its_hours_and_count_from_its_messages():
    evening, morning, no_messages, night = [i for i in _page()["items"] if i["tier"] == "session"]
    assert (evening["from"], evening["to"]) == ("2026-11-19T20:58:00+02:00", "2026-11-19T21:40:00+02:00")
    assert evening["covers"] == {"n": 62, "of": None, "unit": "messages", "voices": None}
    assert evening["gist"] == "Птахи." and evening["text"].endswith("І про втому.") and evening["written"][11:16] == "21:52"
    assert (morning["from"][11:16], morning["to"][11:16], morning["written"][11:16]) == ("08:05", "08:20", "08:31")
    assert night["from"][:10] == "2026-11-11" and night["day"] == "2026-11-12"  # over midnight: on the day it ended
    assert (no_messages["from"], no_messages["to"], no_messages["covers"]["n"]) == (None, None, None)
    assert no_messages["day"] == "2026-11-18"  # where it was written


def test_a_digest_says_how_much_of_the_session_it_covers_and_another_users_is_never_there():
    digests = [i for i in _page()["items"] if i["tier"] == "digest"]
    assert [d["text"] for d in digests] == ["Перші сорок: дощ, рослини."]
    assert digests[0]["covers"] == {"n": 40, "of": 62, "unit": "messages", "voices": None}


def test_a_chosen_day_has_its_week_its_digest_and_its_sessions():
    page = _page(since="2026-11-19", until="2026-11-19")
    assert _tags(page) == [("2026-11-19", t) for t in ("week", "day", "session", "digest", "session")]
    week = page["items"][0]
    assert (week["from"], week["to"], week["covers"]["n"], week["covers"]["unit"]) == ("2026-11-16", "2026-11-22", 3, "sessions")
    assert _tags(_page(since="2026-11-11", until="2026-11-11")) == [("2026-11-11", "week"), ("2026-11-11", "session")]
    assert _page(since="2027-01-01")["items"] == []


@pytest.mark.parametrize("limit", [1, 2, 3, 7])
def test_paging_gives_every_entry_once_also_when_one_is_written_between(limit):
    whole, seen, cursor, world = _page()["items"], [], None, dict(WORLD)
    for n in range(20):
        page = summaries_page(**(world | {"now": NOW, "zone": KYIV}), before=cursor, limit=limit)
        seen += page["items"]
        cursor = page["next"]
        if cursor is None:
            break
        if n == 0:  # a session ends meanwhile, on today's date: it moves nothing already read or still to come
            world = world | {"summaries": [*WORLD["summaries"], ShortSummary("owner", "d", "нова", "", NOW.isoformat())]}
    assert [i for i in seen if i["text"] != "нова"] == whole


def test_the_search_the_tiers_and_their_counts():
    found = _page(query="ПТАХ")
    assert _tags(found) == [("2026-11-19", "day"), ("2026-11-19", "session")]
    assert found["counts"] == {"session": 1, "digest": 0, "day": 1, "week": 0, "facts": 0, "room": 0}
    only = _page(tiers=("week", "facts"))
    assert {t for _d, t in _tags(only)} == {"week", "facts"} and only["counts"]["session"] == 4
    assert _tags(_page(tiers=("room",))) == []


def test_the_facts_digest_says_that_the_facts_have_changed_since():
    old = _page(tiers=("facts",))["items"][0]
    assert _page(tiers=("facts",), facts=WORLD["facts"][1:])["items"][0]["stale"] is True
    assert old["stale"] is False and (old["from"], old["to"]) == (None, None) and old["covers"]["n"] == 46
    # as many as then, but one of them was corrected since
    corrected = [*WORLD["facts"][1:], LongTermFact("owner", "інакше", "", 0.5, "2026-11-19T05:00:00+02:00")]
    assert _page(tiers=("facts",), facts=corrected)["items"][0]["stale"] is True


def test_a_long_text_is_cut_and_says_so():
    long = [DaySummary("owner", "2026-11-19", "ж" * (SUMMARIES_TEXT_MAX + 1), 1, NOW.isoformat())]
    item = _page(days=long, tiers=("day",))["items"][0]
    assert len(item["text"]) == SUMMARIES_TEXT_MAX and item["cut"] is True


@pytest.mark.parametrize("bad", [{"limit": 0}, {"limit": 101}, {"limit": True}, {"tiers": ("month",)}, {"since": "19.11.2026"},
                                 {"until": "2026-13-01"}, {"since": "2026-11-20", "until": "2026-11-19"}, {"before": "x"},
                                 {"before": "W10"}, {"query": "a" * 201}])
def test_a_bad_question_is_refused(bad):
    with pytest.raises(ValueError):
        _page(**bad)


@pytest.mark.parametrize("store", STORES)
def test_session_spans_are_one_users_and_survive_a_reopen(tmp_path, store):
    repo = store(tmp_path / "s.json")
    mine, empty, theirs = repo.create_session("owner"), repo.create_session("owner"), repo.create_session("ada")
    for minute in (1, 2, 3):
        repo.append_message(make_message(mine.id, "owner", "user", "?", ts=f"2026-11-19T08:0{minute}:00+02:00"))
        repo.append_message(make_message(theirs.id, "ada", "user", "чуже", ts="2026-11-19T09:00:00+02:00"))
    for opened in (repo, store(tmp_path / "s.json")):
        assert opened.session_spans("owner") == {mine.id: ("2026-11-19T08:01:00+02:00", "2026-11-19T08:03:00+02:00", 3)}
        assert list(opened.session_spans("ada")) == [theirs.id] and opened.session_spans("nobody") == {}
    assert empty.id not in repo.session_spans("owner")


def test_the_rooms_own_digests_are_labelled_and_say_their_voices(tmp_path):
    space = make_space(tmp_path)
    lines = [SpaceMessage("agora", "agora-2026-11-15", who, role, "…", f"2026-11-15T10:0{i}:00+02:00", f"$ {i}")
             for i, (who, role) in enumerate([("Ада", "user"), ("Лілі", "lili"), ("Ich", "user"), ("Бруно", "user")])]
    space.store.add_lines(lines)
    space.store.set_digest(SpaceDigest("agora", "agora-2026-11-15", "Сперечались про фільм.", 3))
    space.store.add_gist(SpaceGist("agora", "2026-11-15", "Кіно і дощ."))
    core = Core(llm=MockLLMClient(), repository=JsonRepository(tmp_path / "s.json"), canon="C", model="m",
                clock=fixed_clock(NOW))
    assert core.summaries_page()["items"] == []  # the space is off
    core.attach_space(space)
    page = core.summaries_page(tiers=("room",))
    session, day = sorted(page["items"], key=lambda i: i["about"], reverse=True)
    assert (session["about"], session["text"]) == ("session", "Сперечались про фільм.")
    assert session["covers"] == {"n": 3, "of": 4, "unit": "lines", "voices": 3}
    assert [datetime.fromisoformat(session[k]).astimezone(KYIV).strftime("%H:%M") for k in ("from", "to")] == ["10:00", "10:02"]
    assert (day["about"], day["text"], day["day"]) == ("day", "Кіно і дощ.", "2026-11-15")
    assert session["written"] is None and day["written"] is None and page["counts"]["room"] == 2


@pytest.mark.parametrize("store", STORES)
def test_the_cores_page_counts_the_current_facts_and_writes_nothing(tmp_path, store):
    repo = store(tmp_path / "s.json")
    session = repo.create_session("owner")
    repo.append_message(make_message(session.id, "owner", "user", "привіт", ts="2026-11-19T08:01:00+02:00"))
    repo.add_summary(ShortSummary("owner", session.id, "Довго.", "Коротко.", "2026-11-19T08:30:00+02:00"))
    repo.set_digest(SessionDigest(session.id, "Початок.", 1, "2026-11-19T08:20:00+02:00"))
    repo.set_facts_digest(FactsDigest("owner", "п'є чай", 1, "2026-11-19T05:00:00+02:00"))
    repo.add_fact(LongTermFact("owner", "п'є чай", "", 0.5, "2026-11-19T05:00:00+02:00"))
    repo.add_fact(LongTermFact("owner", "п'є каву", "", 0.5, "2026-11-19T05:00:00+02:00", obsolete=True))
    llm = MockLLMClient()
    core = Core(llm=llm, repository=repo, canon="C", model="m", clock=fixed_clock(NOW))
    before = (tmp_path / "s.json").read_bytes()
    page = core.summaries_page()
    assert [i["tier"] for i in page["items"]] == ["facts", "session", "digest"] and page["items"][0]["stale"] is False
    assert (tmp_path / "s.json").read_bytes() == before and core.last_stats is None  # a due day digest is not written here
