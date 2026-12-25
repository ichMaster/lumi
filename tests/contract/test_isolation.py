"""Contract test: the per-user isolation invariant (LUMI-007).

A record written under user A is never retrievable in user B's context. Pinned at
the data level from v0.2 (auth-boundary enforcement comes in v2.3). ARCHITECTURE
§Identity, users, and memory scopes — "the isolation invariant (hard rule)".
"""

import pytest

from core.repository import make_message
from state.local_store import JsonRepository
from state.sqlite_store import SqliteRepository


def test_sessions_are_isolated_by_user(tmp_path):
    repo = JsonRepository(tmp_path / "store.json")

    alice = repo.create_session("alice")
    repo.append_message(make_message(alice.id, "alice", "user", "Alice's secret"))
    bob = repo.create_session("bob")

    alice_ids = {s.id for s in repo.list_sessions("alice")}
    bob_ids = {s.id for s in repo.list_sessions("bob")}

    # Each user sees only their own sessions — never the other's.
    assert alice_ids == {alice.id}
    assert bob_ids == {bob.id}
    assert alice.id not in bob_ids
    assert bob.id not in alice_ids


def test_a_users_session_does_not_leak_into_another_users_list(tmp_path):
    repo = JsonRepository(tmp_path / "store.json")
    repo.create_session("alice")
    # Bob has no sessions; Alice's must not appear under Bob.
    assert repo.list_sessions("bob") == []


# --- v3 Agora: the isolation invariant restated for spaces ---------------------------------------------------------


def test_a_space_lives_in_a_file_of_its_own_with_no_user_id(tmp_path):
    """A space's records never land in the relationship store, and the space store holds no ``user_id`` at all —
    a rollback drops one file, and no space line is ever readable as a user's memory."""
    import sqlite3

    from core.space import SpaceMessage
    from state.space_store import SqliteSpaceStore

    repo = JsonRepository(tmp_path / "store.json")
    owner = repo.create_session("owner")
    repo.append_message(make_message(owner.id, "owner", "user", "his own line"))
    store = SqliteSpaceStore(tmp_path / "spaces.sqlite")
    store.add_lines([SpaceMessage(channel="agora", session_id="agora-2026-11-16", speaker="Ада", role="user",
                                  text="рядок кімнати", ts="2026-11-16T08:01:12+02:00", source_id="$e")])

    raw = sqlite3.connect(tmp_path / "spaces.sqlite")
    columns = {row[1] for table in ("space_messages", "space_vectors", "space_gists")
               for row in raw.execute(f"PRAGMA table_info({table})")}
    data = " ".join(row[0] for row in raw.execute("SELECT data FROM space_messages"))
    raw.close()
    assert "user_id" not in columns and "user_id" not in data
    assert "his own line" not in data  # his records never in the space store
    texts = [m.text for s in repo.list_sessions("owner") for m in repo.load_messages(s.id)]
    assert texts == ["his own line"]  # the room's line never in his
    assert (tmp_path / "store.json").read_text(encoding="utf-8").count("рядок кімнати") == 0


def test_the_rooms_lines_reach_his_context_only_labelled(tmp_path):
    """v3.2: a space's records are readable in its member's private context only as the space's — «Агора сьогодні»
    (its own section) or a recall line «в Агорі, <speaker>: …» — never as his words."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from core.agent import Core
    from core.clock import fixed_clock
    from core.embedder import MockEmbedder
    from core.llm import MockLLMClient
    from core.space import AgoraSpace, ObservedLine
    from state.space_store import SqliteSpaceStore

    now = datetime(2026, 11, 16, 21, 0, tzinfo=ZoneInfo("Europe/Kyiv"))
    emb = MockEmbedder()
    core = Core(llm=MockLLMClient(), repository=JsonRepository(tmp_path / "store.json"), canon="C", model="m",
                clock=fixed_clock(now), embedder=emb, recall_enabled=True, rag_enabled=True, rag_floor=0.1)
    space = AgoraSpace(SqliteSpaceStore(tmp_path / "spaces.sqlite"), None, model="m", canon="C",
                       clock=fixed_clock(now), embedder=emb, today_lines=5)
    core.attach_space(space)
    space.observe([ObservedLine("$old", "Ада", "кімнатний туман учора", "2026-11-14T08:00:00+02:00"),
                   ObservedLine("$new", "Бруно", "кімнатний туман сьогодні", "2026-11-16T08:00:00+02:00")])
    system, _ = core._system_prompt(core.start_session(), recall=core._recall_block("кімнатний туман"))
    today = system.split("# Агора сьогодні\n\n", 1)[1]
    assert "Бруно: кімнатний туман сьогодні" in today
    assert "в Агорі, Ада: кімнатний туман учора" in system
    outside = system.replace(today, "").replace("в Агорі, Ада: кімнатний туман учора", "")
    assert "кімнатний туман" not in outside  # nowhere else — and never as «ти: …»


def test_the_history_holds_one_users_messages_only(tmp_path):
    """v5.7: ``Core.history_page`` — A's messages never reach B, whatever B asks for (a page, a search, all time)."""
    from core.agent import Core
    from core.llm import MockLLMClient

    for store in (JsonRepository, SqliteRepository):
        repo = store(tmp_path / store.__name__ / "s.json")
        cores = {u: Core(llm=MockLLMClient(states={"reply": f"для {u}", "emotion": "calm", "intensity": 0.5}),
                         repository=repo, canon="C", model="m", user_id=u) for u in ("owner", "ada")}
        for user, core in cores.items():
            core.reply(f"таємниця {user}", core.start_session())
        for user, core in cores.items():
            other = "ada" if user == "owner" else "owner"
            assert {i["text"] for i in core.history_page()["items"]} == {f"таємниця {user}", f"для {user}"}
            assert core.history_page(query=other, all_time=True)["items"] == []


def test_the_summaries_hold_one_users_memory_only(tmp_path):
    """v5.8: ``Core.summaries_page`` — every layer of A's memory stays A's, whatever B asks for."""
    from core.agent import Core
    from core.llm import MockLLMClient
    from core.repository import (
        DaySummary,
        FactsDigest,
        SessionDigest,
        ShortSummary,
        WeekSummary,
        make_message,
    )

    ts = "2026-11-19T08:30:00+02:00"
    for store in (JsonRepository, SqliteRepository):
        repo = store(tmp_path / store.__name__ / "s.json")
        for user in ("owner", "ada"):
            sid = repo.create_session(user).id
            repo.append_message(make_message(sid, user, "user", "?", ts=ts))
            repo.add_summary(ShortSummary(user, sid, f"сесія {user}", "", ts))
            repo.set_digest(SessionDigest(sid, f"початок {user}", 1, ts))
            repo.set_day_summary(DaySummary(user, "2026-11-19", f"день {user}", 1, ts))
            repo.set_week_summary(WeekSummary(user, "2026-11-16", f"тиждень {user}", 1, ts))
            repo.set_facts_digest(FactsDigest(user, f"факти {user}", 1, ts))
        for user, other in (("owner", "ada"), ("ada", "owner")):
            core = Core(llm=MockLLMClient(), repository=repo, canon="C", model="m", user_id=user)
            texts = {i["text"] for i in core.summaries_page()["items"]}
            assert texts == {f"{what} {user}" for what in ("сесія", "початок", "день", "тиждень", "факти")}
            assert core.summaries_page(query=other)["items"] == []


def test_the_facts_are_listed_and_corrected_for_one_user_only(tmp_path):
    """v5.8: ``Core.facts_page`` / ``edit_fact`` — B can't read, correct or tell from a refusal that A has a fact."""
    from core.agent import Core
    from core.facts_view import UnknownFact
    from core.llm import MockLLMClient
    from core.repository import LongTermFact

    for store in (JsonRepository, SqliteRepository):
        repo = store(tmp_path / store.__name__ / "s.json")
        for user in ("owner", "ada"):
            repo.add_fact(LongTermFact(user, f"таємниця {user}", "", 0.5, "2026-11-19T08:30:00+02:00", core=True))
        ada = Core(llm=MockLLMClient(), repository=repo, canon="C", model="m", user_id="ada")
        assert [i["text"] for i in ada.facts_page(obsolete=True)["items"]] == ["таємниця ada"]
        for action in ("correct", "obsolete", "restore", "pin", "unpin"):
            with pytest.raises(UnknownFact) as refused:
                ada.edit_fact(action, fact="таємниця owner", text="інакше")
            assert "owner" not in str(refused.value)
        ada.edit_fact("add", text="таємниця owner")  # her own row; the owner's stays as it was
        ada.edit_fact("obsolete", fact="таємниця owner")
        assert [(f.fact, f.obsolete) for f in repo.facts("owner")] == [("таємниця owner", False)]
