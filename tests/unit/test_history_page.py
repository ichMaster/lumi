"""v5.7 LUMI-371 — one page of the conversation (``core/history.py`` ``history_page``) and what the stores and the
core give it (``Repository.messages_for``, ``Message.pictures`` / ``own``, ``Core.history_page``).

Pinned: newest first, back to the first message, each exactly once — also with equal stamps, a message written between
two pages, and UTC stamps beside local ones; the jump to a day; the channel filter with a message without a channel; the
search (any case, 30 days or all time, its counts); the tools joined by the turn's stamp; and what never shows: a hidden
seed, her reasoning, a stamp, the machine's markup."""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from core import usage_origin
from core.agent import Core
from core.clock import fixed_clock
from core.history import HISTORY_TEXT_MAX, history_page
from core.llm import MockLLMClient
from core.repository import make_message
from core.scheduler import spoken_seed
from state.local_store import JsonRepository
from state.sqlite_store import SqliteRepository

KYIV = ZoneInfo("Europe/Kyiv")
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=KYIV)
STORES = (JsonRepository, SqliteRepository)


def _turn(when: datetime, asked: str, reply: str, *, session="s1", channel="window", **hers):
    ts = when.isoformat()
    own = hers.pop("own", None)
    return [make_message(session, "owner", "user", asked, ts=ts, channel=channel, own=own),
            make_message(session, "owner", "lili", reply, ts=ts, emotion="calm", intensity=0.5, channel=channel, own=own,
                         **hers)]


def _talk(n: int = 12) -> list:
    """``n`` turns a day apart up to today, oldest first."""
    return [m for i in range(n) for m in _turn(NOW - timedelta(days=n - 1 - i), f"питання {i}", f"відповідь {i}")]


def _page(messages, tools=(), **kw):
    return history_page(messages, tools, now=NOW, zone=KYIV, **kw)


def _texts(page) -> list[str]:
    return [i["text"] for i in page["items"]]


def _all(messages, **kw) -> list[str]:
    seen, cursor = [], None
    for _ in range(100):
        page = _page(messages, before=cursor, **kw)
        seen += _texts(page)
        cursor = page["next"]
        if cursor is None:
            return seen
    raise AssertionError("the paging never ended")


# --- paging ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("limit", [1, 3, 100])
def test_newest_first_back_to_the_first_message_each_once(limit):
    messages = _talk()  # both messages of a turn carry one stamp: the cursor falls between them at limit 1 and 3
    assert _all(messages, limit=limit) == [m.text for m in reversed(messages)]


def test_an_item_has_exactly_these_keys():
    item = _page(_talk(1))["items"][0]
    assert item == {"when": "2026-12-25T12:00:00+02:00", "role": "lili", "text": "відповідь 0", "cut": False,
                    "emotion": "calm", "intensity": 0.5, "move": None, "channel": "window", "pictures": [], "tools": [],
                    "own": False}
    assert set(_page(_talk(1))) == {"items", "next", "next_day", "search", "tools_from"}


def test_a_message_written_between_two_pages_shifts_nothing():
    messages = _talk(6)
    first = _page(messages, limit=5)
    later = messages + _turn(NOW + timedelta(minutes=1), "ще одне", "так")
    rest = _page(later, limit=100, before=first["next"])
    assert _texts(first) + _texts(rest) == [m.text for m in reversed(messages)]


def test_utc_and_local_stamps_are_in_one_order_and_one_zone():
    day = datetime(2026, 7, 1, 23, 30, tzinfo=KYIV)
    messages = _turn(day + timedelta(minutes=5), "друге", "2") + _turn(day.astimezone(UTC), "перше", "1")
    page = _page(messages)
    assert _texts(page) == ["2", "друге", "1", "перше"]
    assert {i["when"] for i in page["items"]} == {"2026-07-01T23:30:00+03:00", "2026-07-01T23:35:00+03:00"}


def test_the_older_page_names_its_day_and_a_day_starts_the_page():
    messages = _talk(5)
    page = _page(messages, limit=4)
    assert page["next_day"] == "2026-12-23"
    jumped = _page(messages, limit=2, date="2026-12-23")
    assert _texts(jumped) == ["відповідь 2", "питання 2"] and jumped["next_day"] == "2026-12-22"
    assert _texts(_page(messages, date="2026-12-01")) == []  # before the first message
    assert len(_page(messages, date="9999-12-31")["items"]) == 10


@pytest.mark.parametrize("bad", [{"limit": 0}, {"limit": 101}, {"limit": True}, {"date": "25.12.2026"}, {"date": "2026-13-01"},
                                 {"before": "не курсор"}, {"channels": ["sms"]}, {"query": "ж" * 201}])
def test_refusals(bad):
    with pytest.raises(ValueError):
        _page(_talk(1), **bad)


# --- the channels and the search ----------------------------------------------------------------------------------
def test_the_channel_filter_and_a_message_without_a_channel():
    messages = (_turn(NOW - timedelta(days=3), "старе", "a", channel=None) + _turn(NOW - timedelta(days=2), "тг", "b", channel="telegram")
                + _turn(NOW, "вікно", "c"))
    assert _texts(_page(messages, channels=["window"])) == ["c", "вікно"]
    assert _texts(_page(messages, channels=["none", "telegram"])) == ["b", "тг", "a", "старе"]
    assert len(_page(messages)["items"]) == 6  # no filter: every message, one without a channel too


def test_the_search_is_a_substring_in_any_case_over_30_days_or_all_time():
    messages = (_turn(NOW - timedelta(days=31), "Птахи летять", "давно") + _turn(NOW - timedelta(days=29), "де ПТАХ?", "ось")
                + _turn(NOW, "привіт", "бачила птаха"))
    page = _page(messages, query=" птах ")
    assert _texts(page) == ["бачила птаха", "де ПТАХ?"]
    assert page["search"] == {"matches": 2, "messages": 4, "days": 30}
    everything = _page(messages, query="птах", all_time=True)
    assert len(everything["items"]) == 3 and everything["search"] == {"matches": 3, "messages": 6, "days": None}
    nothing = _page(messages, query="кит")
    assert nothing["items"] == [] and nothing["next"] is None and nothing["search"]["matches"] == 0


def test_a_search_pages_through_its_matches_and_counts_the_filtered_channel_only():
    messages = _talk(8) + _turn(NOW, "питання з телеграму", "так", channel="telegram")
    page = _page(messages, query="питання", limit=3, channels=["window"])
    assert page["search"] == {"matches": 8, "messages": 16, "days": 30}
    assert _all(messages, query="питання", limit=3, channels=["window"]) == [f"питання {i}" for i in reversed(range(8))]


# --- the tools ----------------------------------------------------------------------------------------------------
def test_a_replys_tools_are_joined_by_the_turns_stamp():
    messages = _talk(2)
    turn = messages[-1].ts
    ledger = [{"ts": "2026-12-15T08:00:00+02:00", "tool": "old", "outcome": "ok", "ms": 1, "turn_id": "інший", "input": ""},
              {"ts": "x", "tool": "wiki_search", "outcome": "ok", "ms": 220, "turn_id": turn, "input": "query=птахи",
               "result_chars": 9, "session_id": "s1"},
              {"ts": "x", "tool": "web_lookup", "outcome": "error:TimeoutError", "ms": 15000, "turn_id": turn, "input": "q"},
              {"ts": "x", "tool": "note", "outcome": "ok", "ms": 3, "turn_id": "", "input": "a thought's"}]
    hers, asked, *older = _page(messages, ledger)["items"]
    assert hers["tools"] == [{"tool": "wiki_search", "outcome": "ok", "ms": 220, "input": "query=птахи"},
                             {"tool": "web_lookup", "outcome": "error:TimeoutError", "ms": 15000, "input": "q"}]
    assert asked["tools"] == [] and all(i["tools"] == [] for i in older)
    assert _page(messages, ledger)["tools_from"] == "2026-12-15T08:00:00+02:00" and _page(messages)["tools_from"] is None


# --- what never shows ---------------------------------------------------------------------------------------------
def test_a_hidden_seed_never_shows_and_her_line_says_she_spoke_first():
    old = _turn(NOW - timedelta(days=2), spoken_seed("дощ нагадав про нього"), "Я тут подумала…", channel=None)
    new = _turn(NOW - timedelta(days=1), "опиши карину", "Я б хотіла намалювати…", channel=None, own=True)
    page = _page(old + new + _turn(NOW, "(ти щойно подумала: «…» — це я пишу)", "Ага."))
    assert [(i["role"], i["own"]) for i in page["items"]] == [("lili", False), ("user", False), ("lili", True), ("lili", True)]
    found = _page(old + new, query="подумала")  # her own words are found, the seed's are not
    assert _texts(found) == ["Я тут подумала…"] and found["search"]["messages"] == 2


def test_the_june_idle_nudge_is_a_seed_too():
    nudge = _turn(NOW - timedelta(days=2), "це меседж щоб ти написала перша, давай про погоду", "Дощ іде.", channel=None)
    page = _page(nudge + _turn(NOW, "це меседж щоб ти написала перша — я такого не писав", "Ага."))  # through a channel: his words
    assert [(i["role"], i["own"]) for i in page["items"]] == [("lili", False), ("user", False), ("lili", True)]


@pytest.mark.parametrize("stored,shown", [
    ("[2026-12-25 12:00] <think>таємне</think>Добре.<emotion>calm 0.4</emotion><intent>deepen</intent><style>тиха</style>", "Добре."),
    ("<t_think>таємне\nдовге</t_think>\n\nДобре.", "Добре."),
    ("Добре.\n\n<tools.set_state>\n<state emotion=\"calm\" intensity=\"0.6\" />\n<relation warmth=\"0.5\" />\n</tools.set_state>", "Добре."),
    ("Добре.\n<relation warmth=0.8 vulnerability=0.5 playful=0.1>", "Добре."),
    ("<tool_code>таємне()</tool_code><api_response>{}</api_response>", "…"),  # nothing else in it
])
def test_the_machines_markup_and_her_reasoning_never_show(stored, shown):
    messages = _turn(NOW, "[2026-12-25 12:00] <think>як є</think>", stored)
    hers, asked = _page(messages)["items"]
    assert hers["text"] == shown and asked["text"] == "[2026-12-25 12:00] <think>як є</think>"  # the owner's words as written
    assert _page(messages, query="таємне")["items"] == []


def test_her_own_angle_and_square_brackets_stay_and_are_found():
    # code review #2: the history cleaned a reply as a thought, where every <…> goes
    text = "Ось: `<b>жирний</b>`, `List<String>`, `ssh <host>`, `dict[str, int]`.\n\n[Chorus]\nДощ, a < b\n```html\n<p>Привіт</p>\n```"
    messages = _turn(NOW, "?", text)
    assert _page(messages)["items"][0]["text"] == text
    for query in ("жирний", "list<string>", "dict[str", "[chorus]", "<p>привіт"):
        assert _page(messages, query=query)["search"]["matches"] == 1, query


@pytest.mark.parametrize("stamp", ["0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00", "", "учора"])
def test_one_unreadable_stamp_never_breaks_a_page(stamp):
    # make_message stamps an empty time with the machine's own clock: the record itself must hold the stamp
    lost = [replace(make_message("s1", "owner", "lili", "загублена"), ts=stamp)]
    assert _texts(_page(lost + _turn(NOW, "питання", "відповідь"))) == ["відповідь", "питання", "загублена"]


def test_a_long_message_is_cut_and_says_so():
    hers = _page(_turn(NOW, "?", "ж" * (HISTORY_TEXT_MAX + 1)))["items"][0]
    assert len(hers["text"]) == HISTORY_TEXT_MAX and hers["cut"] is True


# --- the stores and the core --------------------------------------------------------------------------------------
@pytest.mark.parametrize("store", STORES)
def test_messages_for_is_one_users_across_the_sessions_and_survives_a_reopen(tmp_path, store):
    repo = store(tmp_path / "s.json")
    mine, other, theirs = repo.create_session("owner"), repo.create_session("owner"), repo.create_session("ada")
    for session, user, text in ((mine, "owner", "1"), (theirs, "ada", "чуже"), (other, "owner", "2")):
        repo.append_message(make_message(session.id, user, "lili", text, pictures=("art/a.png",) if text == "1" else None))
    for opened in (repo, store(tmp_path / "s.json")):
        got = opened.messages_for("owner")
        assert [(m.text, m.pictures, m.own) for m in got] == [("1", ("art/a.png",), None), ("2", None, None)]
        assert [m.text for m in opened.messages_for("ada")] == ["чуже"] and opened.messages_for("nobody") == []


def test_the_conversation_is_decoded_outside_the_stores_lock(tmp_path, monkeypatch):
    # code review #9: a running turn's writes wait for the SELECT alone
    repo = SqliteRepository(tmp_path / "s.json")
    repo.append_message(make_message(repo.create_session("owner").id, "owner", "lili", "1"))
    free, decode = [], SqliteRepository._messages_of

    def probe():
        free.append(repo._lock.acquire(blocking=False))
        if free[-1]:
            repo._lock.release()

    def decoding(rows):
        other = threading.Thread(target=probe)  # the lock is re-entrant: only another thread can tell
        other.start()
        other.join()
        return decode(rows)

    monkeypatch.setattr(SqliteRepository, "_messages_of", staticmethod(decoding))
    assert [m.text for m in repo.messages_for("owner")] == ["1"] and free == [True]


@pytest.mark.parametrize("origin,own", [(usage_origin.ORIGIN_TURN, None), ("", None), (usage_origin.ORIGIN_IDLE, True),
                                        (usage_origin.schedule("muse"), True)])
def test_the_core_marks_the_turn_she_started_herself(tmp_path, origin, own):
    repo = JsonRepository(tmp_path / "s.json")
    core = Core(llm=MockLLMClient(states={"reply": "так", "emotion": "calm", "intensity": 0.5}), repository=repo, canon="C",
                model="m", clock=fixed_clock(NOW))
    with usage_origin.usage_origin(origin, "window" if origin == usage_origin.ORIGIN_TURN else ""):
        core.reply("текст", core.start_session())
    assert [m.own for m in repo.messages_for("owner")] == [own, own]
    assert [i["role"] for i in core.history_page()["items"]] == (["lili"] if own else ["lili", "user"])
