"""v5.11 LUMI-393 — the review of the facts through the server's routes, over a real core and store (the mock model): she
answers while the model reads, the next prompt holds the new core, and an undo gives it all back."""

from __future__ import annotations

import json
import threading

import pytest

from core.llm import LLMError
from core.repository import fact_vector_id
from state.local_store import JsonRepository
from state.sqlite_store import SqliteRepository
from tests._review_world import AUTH, JUDGED, NAMES, RANKED, ReviewModel, review_client, wait_for

REVIEW = "/v1/facts/review"


def _prompt_facts(client) -> list[str]:
    """The facts of the next turn's prompt, in its order."""
    assert client.post("/v1/turn", json={"text": "привіт"}, headers=AUTH).status_code == 200
    text = json.dumps(client.get("/v1/prompt", headers=AUTH).json(), ensure_ascii=False)
    return sorted((n for n in NAMES if n in text), key=text.index)


def _ready(client) -> str:
    assert client.post(REVIEW, headers=AUTH).status_code == 200
    return wait_for(client, "ready")["review"]["id"]


@pytest.mark.parametrize("store", [JsonRepository, SqliteRepository])
def test_the_applied_core_is_in_her_next_prompt_and_an_undo_gives_the_old_one_back(tmp_path, store):
    client, core, repo = review_client(tmp_path, store=store)
    before, old = repo.facts("owner"), _prompt_facts(client)
    assert set(old) == {"живе у Луцьку", "працює вночі", "закріплений рукою"}
    review = _ready(client)
    assert repo.facts("owner") == before  # the review itself changes nothing
    done = client.post(f"{REVIEW}/apply", json={"id": review, "drop": [3, 4, 1], "core": [7, 2]}, headers=AUTH)
    assert done.status_code == 200 and done.headers["cache-control"] == "no-store"
    assert done.json() == {"obsolete": 3, "core": 3, "skipped": [], "counts": {"current": 4, "core": 3, "in_prompt": 3,
                                                                               "obsolete": 3}}
    assert _prompt_facts(client) == ["закріплений рукою", "колись жив у Одесі", "п'є чай"]
    moved = next(f for f in repo.facts("owner") if f.fact == "живе у Луцьку")
    assert moved.obsolete and moved.replaced_by == "колись жив у Одесі"
    assert "живе у Луцьку" not in {r.text for _s, r in core.recall("живе", 9, scope="facts")}
    assert client.post(f"{REVIEW}/undo", headers=AUTH).json() == {
        "restored": 6, "skipped": [], "counts": {"current": 7, "core": 3, "in_prompt": 3, "obsolete": 0}}
    assert repo.facts("owner") == before and _prompt_facts(client) == old


def test_she_answers_and_the_facts_are_corrected_while_the_model_reads(tmp_path):
    gate = threading.Event()
    client, _core, repo = review_client(tmp_path, llm=ReviewModel(JUDGED, RANKED, gate=gate))
    try:
        assert client.post(REVIEW, headers=AUTH).json()["state"] == "running"
        assert client.post("/v1/turn", json={"text": "привіт"}, headers=AUTH).status_code == 200
        assert client.post("/v1/facts/correct", json={"fact": "болить голова", "confidence": 0.9}, headers=AUTH).status_code == 200
        second, undo = client.post(REVIEW, headers=AUTH), client.post(f"{REVIEW}/undo", headers=AUTH)
        assert (second.status_code, second.json()["detail"]) == (409, "a review is running already") and undo.status_code == 400
    finally:
        gate.set()
    review = wait_for(client, "ready")["review"]["id"]
    done = client.post(f"{REVIEW}/apply", json={"id": review, "drop": [3, 4]}, headers=AUTH).json()
    assert (done["obsolete"], done["core"], done["skipped"]) == (1, None, ["болить голова"])  # corrected meanwhile: it stays
    assert not next(f for f in repo.facts("owner") if f.fact == "болить голова").obsolete


def test_a_running_turn_is_a_409_and_changes_nothing(tmp_path, monkeypatch):
    import server.app as server_app

    monkeypatch.setattr(server_app, "FACTS_WAIT_S", 0.05)
    client, _core, repo = review_client(tmp_path)
    review, before, lock = _ready(client), repo.facts("owner"), client.app.state.service.lock
    apply = {"json": {"id": review, "drop": [3]}, "headers": AUTH}
    assert lock.acquire(timeout=1)
    try:
        for path in ("apply", "undo"):
            refused = client.post(f"{REVIEW}/{path}", **apply)
            assert (refused.status_code, refused.json()["detail"]) == (409, "busy")
        assert client.get(REVIEW, headers=AUTH).status_code == 200  # reading never waits
        assert repo.facts("owner") == before
    finally:
        lock.release()
    assert client.post(f"{REVIEW}/apply", **apply).status_code == 200


def test_what_can_not_be_done_is_refused_with_a_line(tmp_path):
    client, _core, repo = review_client(tmp_path)
    before = repo.facts("owner")
    assert client.post(f"{REVIEW}/apply", json={"id": "none", "drop": [3]}, headers=AUTH).status_code == 400
    review = _ready(client)
    for body, status in (({"id": "another", "drop": [3]}, 400), ({"id": review, "drop": [2]}, 400), ({"id": review}, 400),
                         ({"id": review, "core": [3]}, 400), ({"id": review, "drop": ["3"]}, 422), ({"drop": [3]}, 422)):
        answer = client.post(f"{REVIEW}/apply", json=body, headers=AUTH)
        assert answer.status_code == status and answer.json()["detail"], body
    assert repo.facts("owner") == before and not client.app.state.service.lock.locked()
    assert client.get(REVIEW, headers=AUTH).json()["state"] == "ready"  # a refusal keeps the proposal

    keyless, *_ = review_client(tmp_path / "keyless", llm=LLMError("ANTHROPIC_API_KEY is not set"))
    refused = keyless.post(REVIEW, headers=AUTH)
    assert refused.status_code == 400 and "ANTHROPIC_API_KEY" in refused.json()["detail"]


def test_a_disk_that_is_full_changes_nothing_and_the_proposal_stays(tmp_path):
    client, _core, repo = review_client(tmp_path, store=JsonRepository)
    review, before = _ready(client), repo.facts("owner")

    def full():
        raise OSError("no space left")

    persist, repo._persist = repo._persist, full
    answer = client.post(f"{REVIEW}/apply", json={"id": review, "drop": [3]}, headers=AUTH)
    assert answer.status_code == 500 and "nothing is changed" in answer.json()["detail"] and repo.facts("owner") == before
    repo._persist = persist
    assert client.post(f"{REVIEW}/apply", json={"id": review, "drop": [3]}, headers=AUTH).status_code == 200


def test_each_of_the_three_writes_one_line_without_a_text(tmp_path):
    client, *_ = review_client(tmp_path)
    review = _ready(client)
    client.post(f"{REVIEW}/apply", json={"id": review, "drop": [3, 4]}, headers=AUTH | {"X-Lumi-Client": "admin"})
    client.post(f"{REVIEW}/undo", headers=AUTH | {"X-Lumi-Client": "cli-1"})
    client.post(f"{REVIEW}/undo", headers=AUTH)  # refused: nothing to log
    text = (tmp_path / "actions.jsonl").read_text(encoding="utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    assert [(x["action"], x["size"]) for x in lines] == [("facts-review", 7), ("facts-review-apply", 2), ("facts-review-undo", 2)]
    assert lines[1]["origin"] == "admin" and not any(name in text for name in NAMES)


def test_a_restored_fact_gets_its_missing_vector_after_the_answer(tmp_path):
    client, core, repo = review_client(tmp_path)
    client.post(f"{REVIEW}/apply", json={"id": _ready(client), "drop": [3]}, headers=AUTH)
    vector = fact_vector_id("owner", "любить чай")
    core._recall_enabled = False
    asked, core.index_fact = [], lambda f: asked.append((f.fact, f.obsolete, client.app.state.service.lock.locked()))
    assert repo.has_vector("owner", vector)
    client.post(f"{REVIEW}/undo", headers=AUTH)
    assert asked == [("любить чай", False, False)]


def test_a_second_users_review_reads_only_their_own_facts(tmp_path):
    llm = ReviewModel({"irrelevant": [{"n": 1, "why": "x"}]}, {"core": []})
    client, _core, repo = review_client(tmp_path, llm=llm, user="ada")
    mine = repo.facts("owner")
    review = _ready(client)
    assert all("таємниця Ади" in c["system"] and not any(n in c["system"] for n in NAMES) for c in llm.calls)
    view = client.get(REVIEW, headers=AUTH).json()["review"]
    assert view["facts"] == 1 and [x["text"] for x in view["proposal"]["calls"]] == ["таємниця Ади"]  # a core fact of hers
    client.post(f"{REVIEW}/apply", json={"id": review, "drop": [1]}, headers=AUTH)
    assert repo.facts("owner") == mine and repo.facts("ada")[0].obsolete
    assert not (tmp_path / "facts-review" / "owner.json").exists()
