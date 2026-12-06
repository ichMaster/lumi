"""v5.2 LUMI-348 — ``Core.probe_model``: one short call to her reply model on a client of its own (the mock LLM —
no paid call), recorded in the cache log as kind and origin ``probe``; the answer cut; a failure as ``ok: false``
with the exception's type only."""

from __future__ import annotations

import json

from core.agent import PROBE_ANSWER_MAX, Core
from core.llm import LLMError, MockLLMClient
from state.local_store import JsonRepository


def _core(tmp_path, *, factory=None, llm=None) -> Core:
    return Core(llm=llm or MockLLMClient(), repository=JsonRepository(tmp_path / "s.json"), canon="C",
                model="m-reply", cache_log_path=tmp_path / "cache-log.jsonl", cache_monitor=True,
                llm_factory=factory)


def _records(tmp_path) -> list[dict]:
    path = tmp_path / "cache-log.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_the_probe_answers_on_a_client_of_its_own_and_is_recorded_as_a_probe(tmp_path):
    built: list[tuple[str, str, MockLLMClient]] = []

    def factory(provider, model):
        client = MockLLMClient(replies="Так, я на зв'язку. " * 10)
        built.append((provider, model, client))
        return client

    core = _core(tmp_path, factory=factory)
    out = core.probe_model()
    assert out["ok"] is True and out["model"] == "m-reply" and out["error"] is None and out["ms"] >= 0
    assert len(out["answer"]) == PROBE_ANSWER_MAX and out["answer"].startswith("Так, я на зв'язку.")
    assert [b[1] for b in built] == ["m-reply"]  # her reply model, on a fresh client
    assert core._llm.last_stats is None  # the core's own client (a turn's) is untouched
    [record] = _records(tmp_path)
    assert record["kind"] == "probe" and record["origin"] == "probe" and record["model"] == "m-reply"
    assert core.totals.turns == 0 and core.totals.input_tokens == 0  # not part of her conversation


def test_a_failing_model_is_ok_false_with_the_exceptions_type_only(tmp_path):
    class Broken(MockLLMClient):
        def reply(self, *a, **kw):
            raise LLMError("the key sk-PROBE-SECRET was refused")

    out = _core(tmp_path, factory=lambda _p, _m: Broken()).probe_model()
    assert out == {"ok": False, "model": "m-reply", "ms": out["ms"], "answer": "", "error": "LLMError"}
    assert "sk-PROBE-SECRET" not in json.dumps(out) and _records(tmp_path) == []
    out = _core(tmp_path, factory=lambda _p, _m: (_ for _ in ()).throw(LLMError("no key"))).probe_model()
    assert out["ok"] is False and out["error"] == "LLMError"  # the client couldn't even be built


def test_without_a_factory_the_cores_own_client_answers(tmp_path):
    llm = MockLLMClient(replies="тут")
    out = _core(tmp_path, llm=llm).probe_model()
    assert out["ok"] is True and out["answer"] == "тут" and _records(tmp_path)[0]["kind"] == "probe"
