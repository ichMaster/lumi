"""v5.11: a server whose core has the review of the facts, with a model that answers from a script (never a paid call)."""

from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from core.agent import Core
from core.embedder import MockEmbedder
from core.facts_review import FactsReview
from core.llm import LLMError, MockLLMClient, ResponseStats
from core.repository import LongTermFact
from server.app import create_app
from state.sqlite_store import SqliteRepository

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
# their numbers in a review: 1 … 7
NAMES = ["живе у Луцьку", "п'є чай", "любить чай", "болить голова", "працює вночі", "закріплений рукою", "колись жив у Одесі"]
JUDGED = {"duplicates": [{"n": 3, "keep": 2, "why": "the same"}, {"n": 5, "keep": 2, "why": "an odd one"}],
          "outdated": [{"n": 1, "newer": 7, "why": "moved"}], "irrelevant": [{"n": 4, "why": "one day"}]}
RANKED = {"core": [7, 2]}


class ReviewModel(MockLLMClient):
    """Answers the review's questions; ``gate`` (an event) holds every answer until it is set."""

    def __init__(self, *answers, gate=None) -> None:
        super().__init__(replies=[a if isinstance(a, str) else json.dumps(a) for a in answers or (JUDGED, RANKED)])
        self._gate = gate

    def reply(self, system, messages, model, cache_prefix=None, **kw):
        assert self._gate is None or self._gate.wait(10)
        text = super().reply(system, messages, model, cache_prefix)
        self.last_stats = ResponseStats(model=model, latency_ms=5, input_tokens=100, output_tokens=1000, cache_read_tokens=2000,
                                        cache_write_tokens=0, stop_reason="end_turn")
        return text


def review_client(tmp_path, *, llm=None, user: str = "owner", store=SqliteRepository, core_max: int = 3, env: str = "dev"):
    """``(the client, the core, its store)``: the first and the fifth fact are in the core, the sixth is pinned by hand; a
    second user has one fact."""
    repo = store(tmp_path / "s.json")
    for n, name in enumerate(NAMES, 1):
        repo.add_fact(LongTermFact("owner", name, "", 0.5, f"2026-11-0{n}T08:00:00+02:00", core=n in (1, 5, 6), pinned=n == 6))
    repo.add_fact(LongTermFact("ada", "таємниця Ади", "", 0.5, "2026-11-01T08:00:00+02:00", core=True))
    core = Core(llm=MockLLMClient(states={"reply": "так", "emotion": "calm", "intensity": 0.5}), repository=repo, canon="C",
                model="m", user_id=user, facts_enabled=True, facts_core_max=core_max, embedder=MockEmbedder(), recall_enabled=True)
    core.backfill_facts()

    def make():
        if isinstance(llm, LLMError):
            raise llm
        return llm or ReviewModel()

    core.facts_review = FactsReview(repo, user, path=tmp_path / "facts-review" / f"{user}.json", model="claude-opus-5-6",
                                    make_llm=make, clock=core.clock, core_max=core_max)
    client = TestClient(create_app(core, token=TOKEN, env=env, version="5.11.0", actions_log=tmp_path / "actions.jsonl"))
    return client, core, repo


def wait_for(client, state: str) -> dict:
    """The review's view once it is in ``state``."""
    until = time.monotonic() + 10
    while (view := client.get("/v1/facts/review", headers=AUTH).json())["state"] != state:
        assert time.monotonic() < until, view
        time.sleep(0.01)
    return view
