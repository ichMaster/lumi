"""v5.6 (LUMI-367): the last turn's prompt as data — its sections are the exact text the model was given, the split is the
cache's, and the figures are that turn's own."""

from datetime import UTC, datetime

import pytest

from core import usage_origin
from core.agent import Core
from core.clock import fixed_clock
from core.llm import LLMError, MockLLMClient, ResponseStats
from core.prompt import (
    build_system_prompt,
    join_sections,
    message_text,
    prompt_view,
    system_sections,
)
from core.repository import LongTermFact
from state.local_store import JsonRepository

STATE = {"reply": "Привіт.", "emotion": "calm", "intensity": 0.5}


def _core(tmp_path, llm=None, **kw):
    repo = JsonRepository(tmp_path / "s.json")
    repo.add_fact(LongTermFact(user_id="owner", fact="любить каву", meta="", confidence=0.9,
                               ts="2026-12-20T10:00:00+00:00", core=True))
    return Core(llm=llm or MockLLMClient(states=STATE), repository=repo, canon="# Я\nТи — Лілі.\n\n# Голос\nТепло.",
                model="m", clock=fixed_clock(datetime(2026, 12, 24, 21, 16, tzinfo=UTC)), **kw)


def test_the_sections_are_the_prompt_the_model_was_given(tmp_path):
    core = _core(tmp_path, voice_tags="Позначки: [sighs].", prompt_cache=True)
    session = core.start_session()
    core.reply("привіт", session)
    sent = core._llm.calls[-1]
    view = core.prompt_view()
    assert "\n\n".join(s["text"] for s in view["sections"]) == sent["system"] == core.last_prompt["system"]
    assert "\n\n".join(s["text"] for s in view["sections"] if s["cached"]) == core.last_prompt["cache_prefix"]
    names = [s["name"] for s in view["sections"]]
    assert names[:3] == ["canon", "inner_voice", "voice_tags"] and "facts" in names and view["cache"] is True
    canon = view["sections"][0]  # the canon's own headings stay inside its section
    assert canon["text"].count("# ") == 2 and canon["bytes"] == len(canon["text"].encode())
    assert view["system_bytes"] == len(sent["system"].encode("utf-8"))


def test_every_overlay_is_a_section_and_the_join_is_the_builders_text():
    kw = {"summaries": ["с"], "day_summaries": ["д"], "week_summaries": ["т"], "facts": ["ф"], "digest": "к",
          "style": "стиль", "emotion": True, "relation": True, "intent": True, "ambient": "зараз", "mood": "настрій",
          "closeness": "близько", "thoughts": "думки", "recall": "було", "fact_recall": "факт", "space_today": "Агора"}
    prefix, tail = system_sections([("canon", "C")], **kw)
    assert [n for n, _ in prefix] == ["canon", "answer_rules", "weeks", "days", "sessions", "facts", "mood"]
    assert [n for n, _ in tail] == ["digest", "recall", "fact_recall", "room", "now", "closeness", "thoughts", "style"]
    assert join_sections(prefix, tail) == build_system_prompt("C", **kw)


def test_the_figures_are_the_turns_own_after_a_thought(tmp_path):
    llm = MockLLMClient(states=STATE)
    core = _core(tmp_path, llm)
    session = core.start_session()

    def answer(**kw):
        llm.last_stats = ResponseStats(model="big", latency_ms=900, input_tokens=10, output_tokens=4,
                                       cache_read_tokens=100, cache_write_tokens=7)
        return dict(STATE)

    llm.reply_structured = answer
    with usage_origin.usage_origin(usage_origin.ORIGIN_TURN, usage_origin.CHANNEL_TELEGRAM):
        core.reply("привіт", session)
    before = core.prompt_view()
    assert before["model"] == "big" and before["latency_ms"] == 900 and before["status"] == "done"
    assert before["tokens"] == {"input": 10, "cache_read": 100, "cache_write": 7, "output": 4}
    assert (before["origin"], before["channel"], before["at"]) == ("turn", "telegram", "2026-12-24T21:16:00+00:00")
    core.last_stats = ResponseStats(model="small", latency_ms=1, input_tokens=1, output_tokens=1)  # a thought's call
    assert core.prompt_view() == before


def test_a_running_and_a_failed_turn_have_no_figures(tmp_path):
    llm = MockLLMClient(states=STATE)
    core = _core(tmp_path, llm)
    session = core.start_session()
    seen = []

    def fails(**kw):
        seen.append(core.prompt_view())
        raise LLMError("no answer")

    llm.reply_structured = fails
    assert core.prompt_view() is None
    with pytest.raises(LLMError):
        core.reply("привіт", session)
    assert (seen[0]["status"], seen[0]["tokens"], seen[0]["model"]) == ("running", None, None)
    assert (core.prompt_view()["status"], core.prompt_view()["tokens"]) == ("failed", None)


def test_an_image_is_counted_never_returned():
    content = [{"type": "text", "text": "дивись"}, {"type": "image", "data": "QUJD", "media_type": "image/png"}]
    assert message_text(content) == ("дивись", 1) and message_text("рядок") == ("рядок", 0)
    last = {"system": "C", "sections": ([("canon", "C")], []), "messages": [{"role": "user", "content": content}]}
    view = prompt_view(last)
    assert view["messages"][0]["images"] == 1 and "QUJD" not in str(view)


def test_a_long_prompt_is_cut_at_the_bound_between_characters():
    last = {"system": "ж" * 10, "sections": ([("canon", "ж" * 10)], [("now", "зараз")]),
            "messages": [{"role": "user", "content": "привіт"}]}
    view = prompt_view(last, max_bytes=9)
    assert view["cut"] is True and view["system_bytes"] == 20
    assert view["sections"][0] == {"name": "canon", "cached": True, "text": "ж" * 4, "bytes": 20, "cut": True}
    assert [x["cut"] for x in [view["sections"][1], view["messages"][0]]] == [True, True]
    assert prompt_view(last)["cut"] is False
