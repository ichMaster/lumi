"""v5.8 LUMI-377 — a fact corrected through the server's own routes, over a real core and store (the mock model, the mock
embedder): it is in her next prompt in the old one's place and in her recall, the old one is kept; a running turn answers
409 and nothing changes; what is written about an edit never holds its text."""

from __future__ import annotations

import json
import threading

import pytest
from fastapi.testclient import TestClient

import server.app as server_app
from core.agent import Core
from core.embedder import MockEmbedder
from core.llm import MockLLMClient
from core.repository import LongTermFact, fact_vector_id
from server.app import create_app
from state.local_store import JsonRepository
from state.sqlite_store import SqliteRepository

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Lumi-Client": "admin"}
NAMES = ["п'є чай", "працює вночі", "не любить поспіху"]


def _world(tmp_path, store=SqliteRepository, *, user="owner", core_max=2, embedder=None):
    repo = store(tmp_path / "s.json")
    for n, name in enumerate(NAMES):
        repo.add_fact(LongTermFact("owner", name, "", 0.5, f"2026-11-0{n + 1}T08:00:00+02:00", core=True))
    repo.add_fact(LongTermFact("ada", "таємниця Ади", "", 0.5, "2026-11-01T08:00:00+02:00", core=True))
    embedder = embedder or MockEmbedder()
    core = Core(llm=MockLLMClient(states={"reply": "так", "emotion": "calm", "intensity": 0.5}), repository=repo, canon="C",
                model="m", user_id=user, facts_enabled=True, facts_core_max=core_max, embedder=embedder, recall_enabled=True)
    core.backfill_facts()
    client = TestClient(create_app(core, token=TOKEN, env="dev", version="5.8.0", actions_log=tmp_path / "actions.jsonl"))
    return client, core, repo


def _prompt_facts(client) -> list[str]:
    """The facts of the next turn's prompt, as the /prompt route shows them."""
    assert client.post("/v1/turn", json={"text": "привіт"}, headers=AUTH).status_code == 200
    text = json.dumps(client.get("/v1/prompt", headers=AUTH).json(), ensure_ascii=False)
    return [n for n in [*NAMES, "працює вранці", "грає на гітарі"] if n in text]


@pytest.mark.parametrize("store", [JsonRepository, SqliteRepository])
def test_a_corrected_fact_is_in_the_next_prompt_in_the_old_ones_place(tmp_path, store):
    client, core, repo = _world(tmp_path, store)
    assert _prompt_facts(client) == ["п'є чай", "працює вночі"]
    done = client.post("/v1/facts/correct", json={"fact": "працює вночі", "text": "працює вранці"}, headers=AUTH)
    assert done.status_code == 200 and done.headers["cache-control"] == "no-store"
    answer = done.json()
    assert set(answer) == {"before", "after", "counts"} and answer["before"]["text"] == "працює вночі"
    assert (answer["after"]["in_prompt"], answer["after"]["confidence"], answer["counts"]["current"]) == (True, 0.5, 3)
    assert _prompt_facts(client) == ["п'є чай", "працює вранці"]  # two is the cap: the place was kept
    old = next(f for f in repo.facts("owner") if f.fact == "працює вночі")
    assert old.obsolete and old.replaced_by == "працює вранці"
    # her recall finds the new text and no longer the old one
    assert repo.has_vector("owner", fact_vector_id("owner", "працює вранці"))
    found = {r.text for _s, r in core.recall("працює", 5, scope="facts")}
    assert "працює вранці" in found and "працює вночі" not in found


def test_an_obsolete_fact_leaves_the_prompt_and_a_restored_one_comes_back(tmp_path):
    client, core, _repo = _world(tmp_path)
    calls = len(core._embedder.calls)
    assert client.post("/v1/facts/obsolete", json={"fact": "п'є чай"}, headers=AUTH).json()["after"]["obsolete"] is True
    assert _prompt_facts(client) == ["працює вночі", "не любить поспіху"]
    assert "п'є чай" not in {r.text for _s, r in core.recall("чай", 5, scope="facts")}
    assert client.post("/v1/facts/restore", json={"fact": "п'є чай"}, headers=AUTH).status_code == 200
    assert _prompt_facts(client) == ["п'є чай", "працює вночі"]
    assert "п'є чай" in {r.text for _s, r in core.recall("чай", 5, scope="facts")}
    assert ["п'є чай"] not in core._embedder.calls[calls:]  # its vector was still there: no second paid call


def test_a_pinned_fact_goes_first_in_the_prompt(tmp_path):
    client, _core, _repo = _world(tmp_path)
    added = client.post("/v1/facts/add", json={"text": "грає на гітарі", "confidence": 0.9, "core": True}, headers=AUTH).json()
    assert added["before"] is None and added["after"]["in_prompt"] is True
    assert set(_prompt_facts(client)) == {"п'є чай", "грає на гітарі"}
    client.post("/v1/facts/unpin", json={"fact": "грає на гітарі"}, headers=AUTH)
    client.post("/v1/facts/pin", json={"fact": "не любить поспіху"}, headers=AUTH)
    assert set(_prompt_facts(client)) == {"п'є чай", "не любить поспіху"}


def test_an_edit_during_a_turn_is_refused_and_succeeds_after_it(tmp_path, monkeypatch):
    monkeypatch.setattr(server_app, "FACTS_WAIT_S", 0.05)
    client, _core, repo = _world(tmp_path)
    before, lock = repo.facts("owner"), client.app.state.service.lock
    edit = {"json": {"fact": "п'є чай", "text": "п'є каву"}, "headers": AUTH}
    assert lock.acquire(timeout=1)
    try:
        refused = client.post("/v1/facts/correct", **edit)
        assert refused.status_code == 409 and refused.json()["detail"] == "busy" and repo.facts("owner") == before
        assert client.get("/v1/facts", headers=AUTH).status_code == 200  # reading never waits
    finally:
        lock.release()
    assert client.post("/v1/facts/correct", **edit).status_code == 200


def test_a_turn_that_ends_in_time_is_waited_for(tmp_path):
    client, _core, _repo = _world(tmp_path)
    lock = client.app.state.service.lock
    lock.acquire()
    threading.Timer(0.2, lock.release).start()
    assert client.post("/v1/facts/obsolete", json={"fact": "п'є чай"}, headers=AUTH).status_code == 200


def test_the_vector_is_made_after_the_lock_and_its_failure_undoes_nothing(tmp_path):
    free = []

    class Down(MockEmbedder):
        def embed(self, texts, *, is_query=False):
            if texts == ["п'є каву"]:
                free.append(lock.acquire(blocking=False))
                if free[-1]:
                    lock.release()
                raise RuntimeError("the provider is down")
            return super().embed(texts, is_query=is_query)

    client, core, repo = _world(tmp_path, embedder=Down())
    lock = client.app.state.service.lock
    assert client.post("/v1/facts/correct", json={"fact": "п'є чай", "text": "п'є каву"}, headers=AUTH).status_code == 200
    assert free == [True] and [f.fact for f in repo.facts("owner") if not f.obsolete][0] == "п'є каву"
    core._embedder = MockEmbedder()
    assert core.backfill_facts() == 1  # the next start picks it up


def test_a_refusal_is_a_readable_line_and_leaves_the_lock_free(tmp_path):
    client, _core, repo = _world(tmp_path)
    before = repo.facts("owner")
    for action, body, status, why in (("add", {"text": " "}, 400, "empty"), ("add", {"text": "п'є чай"}, 400, "already"),
                                      ("obsolete", {"fact": "таємниця Ади"}, 404, "no such fact"),
                                      ("delete", {"fact": "п'є чай"}, 404, "no such action"),
                                      ("correct", {"fact": "п'є чай", "confidence": 2}, 400, "0 to 1")):
        answer = client.post(f"/v1/facts/{action}", json=body, headers=AUTH)
        assert answer.status_code == status and why in answer.json()["detail"], action
        assert "Ади" not in answer.text
    assert repo.facts("owner") == before and not client.app.state.service.lock.locked()


def test_a_disk_that_is_full_changes_nothing_and_says_so(tmp_path):
    client, _core, repo = _world(tmp_path, JsonRepository)
    before = repo.facts("owner")

    def full():
        raise OSError("no space left")

    repo._persist = full
    answer = client.post("/v1/facts/add", json={"text": "нове"}, headers=AUTH)
    assert answer.status_code == 500 and "nothing is changed" in answer.json()["detail"] and repo.facts("owner") == before


def test_the_action_log_names_the_edit_and_never_its_text(tmp_path):
    client, _core, _repo = _world(tmp_path)
    client.post("/v1/facts/correct", json={"fact": "п'є чай", "text": "п'є каву"}, headers=AUTH)
    client.post("/v1/facts/add", json={"text": "п'є каву"}, headers=AUTH)  # refused: nothing to log
    lines = [json.loads(line) for line in (tmp_path / "actions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [{k: v for k, v in line.items() if k != "ts"} for line in lines] == [
        {"action": "fact-correct", "size": 8, "client": "admin", "origin": "admin"}]


def test_each_user_edits_only_their_own(tmp_path):
    client, _core, repo = _world(tmp_path, user="ada")
    assert [i["text"] for i in client.get("/v1/facts?obsolete=true", headers=AUTH).json()["items"]] == ["таємниця Ади"]
    mine = repo.facts("owner")
    for action in ("correct", "obsolete", "restore", "pin", "unpin"):
        assert client.post(f"/v1/facts/{action}", json={"fact": "п'є чай", "text": "x"}, headers=AUTH).status_code == 404
    client.post("/v1/facts/add", json={"text": "п'є чай"}, headers=AUTH)
    assert repo.facts("owner") == mine and len(repo.facts("ada")) == 2
