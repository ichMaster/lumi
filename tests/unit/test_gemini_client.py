"""v0.39 LUMI-152 — the GeminiClient base (chat + structured emotion + safety). No paid calls.

A stubbed ``_transport`` captures the request body and returns canned ``generateContent`` responses, so
the wire shape (contents/parts, systemInstruction, responseSchema, safetySettings) and the graceful
block-degrade are exercised without the network.
"""
from __future__ import annotations

import pytest

from core.config import DEFAULT_MODEL_ALIASES, Config
from core.emotion import validate
from core.images import image_block
from core.llm import GeminiClient, LLMClient, LLMError, build_llm

_VALID = '{"reply":"привіт","emotion":"playful","intensity":0.7}'


def _resp(text: str, usage: dict | None = None, finish: str = "STOP") -> dict:
    r = {"candidates": [{"finishReason": finish, "content": {"parts": [{"text": text}]}}]}
    if usage is not None:
        r["usageMetadata"] = usage
    return r


class _Transport:
    def __init__(self, resp: dict) -> None:
        self.resp = resp
        self.bodies: list[dict] = []

    def __call__(self, url, headers, body):
        self.bodies.append(body)
        return self.resp


def _client(resp: dict) -> tuple[GeminiClient, _Transport]:
    t = _Transport(resp)
    return GeminiClient("k", _transport=t), t


# --- protocol + structured output ------------------------------------------------------------------
def test_satisfies_llmclient_protocol():
    assert isinstance(_client(_resp("{}"))[0], LLMClient)


def test_reply_structured_valid_json_through_v03_gate():
    c, _ = _client(_resp(_VALID))
    state = validate(c.reply_structured("sys", [{"role": "user", "content": "hi"}], "gemini-3.1-pro-preview"))
    assert state.reply == "привіт" and state.emotion.value == "playful" and state.intensity == 0.7


def test_structured_request_shape():
    c, t = _client(_resp(_VALID))
    c.reply_structured("SYS", [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}],
                       "gemini-3.1-pro-preview")
    body = t.bodies[-1]
    # system prompt rides systemInstruction (with the JSON shape appended), not a message
    assert body["systemInstruction"]["parts"][0]["text"].startswith("SYS")
    assert "JSON object" in body["systemInstruction"]["parts"][0]["text"]
    # contents translate assistant→model
    assert [c["role"] for c in body["contents"]] == ["user", "model"]
    # structured → JSON mode + schema
    gc = body["generationConfig"]
    assert gc["responseMimeType"] == "application/json"
    assert gc["responseSchema"]["required"] == ["reply", "emotion", "intensity"]
    # safety set to the most permissive thresholds
    assert all(s["threshold"] == "BLOCK_NONE" for s in body["safetySettings"])
    cats = {s["category"] for s in body["safetySettings"]}
    assert "HARM_CATEGORY_SEXUALLY_EXPLICIT" in cats


def test_plain_reply_no_schema():
    c, t = _client(_resp("just text"))
    assert c.reply("sys", [{"role": "user", "content": "hi"}], "m") == "just text"
    assert "responseSchema" not in t.bodies[-1]["generationConfig"]


def test_image_block_becomes_inline_data():
    img = image_block(b"\x89PNG", "image/png")
    c, t = _client(_resp(_VALID))
    c.reply_structured("sys", [{"role": "user", "content": [{"text": "глянь"}, img]}], "m")
    parts = t.bodies[-1]["contents"][0]["parts"]
    assert parts[0] == {"text": "глянь"}
    assert parts[1]["inlineData"]["mimeType"] == "image/png" and parts[1]["inlineData"]["data"]


# --- safety / graceful degrade ---------------------------------------------------------------------
def test_blocked_candidate_degrades_to_calm_never_raises():
    # finishReason SAFETY, no text → a graceful calm placeholder (a non-empty reply the v0.3 gate accepts).
    blocked = {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}
    c, _ = _client(blocked)
    state = validate(c.reply_structured("sys", [{"role": "user", "content": "x"}], "m"))
    assert state.emotion.value == "calm" and state.reply  # non-empty, never raised


def test_no_candidates_degrades_to_calm():
    c, _ = _client({"promptFeedback": {"blockReason": "SAFETY"}})
    state = validate(c.reply_structured("sys", [{"role": "user", "content": "x"}], "m"))
    assert state.emotion.value == "calm" and state.reply


def test_malformed_json_degrades_to_calm():
    c, _ = _client(_resp("totally not json"))
    state = validate(c.reply_structured("sys", [{"role": "user", "content": "x"}], "m"))
    assert state.emotion.value == "calm" and state.reply == "totally not json"


def test_api_error_wrapped_as_llmerror():
    def boom(url, headers, body):
        raise RuntimeError("network down")

    c = GeminiClient("k", _transport=boom, retries=0)
    with pytest.raises(LLMError, match="Gemini call failed"):
        c.reply("sys", [{"role": "user", "content": "hi"}], "m")


@pytest.mark.parametrize("code, tries", [(400, 1), (401, 1), (403, 1), (404, 1), (408, 3), (429, 3), (500, 3),
                                         (503, 3)])
def test_v5_3_review_18_a_4xx_is_not_asked_again_except_408_and_429(code, tries):
    import urllib.error

    calls = []

    def fails(url, headers, body):
        calls.append(body)
        raise urllib.error.HTTPError("https://generativelanguage.googleapis.com/x", code, "no", {}, None)

    c = GeminiClient("k", _transport=fails, retries=2, backoff=0)
    with pytest.raises(LLMError, match="Gemini call failed"):
        c.reply("sys", [{"role": "user", "content": "hi"}], "m")
    assert len(calls) == tries


def test_v5_3_review_18_a_network_error_is_still_asked_again():
    import urllib.error

    calls = []

    def down(url, headers, body):
        calls.append(body)
        raise urllib.error.URLError("no route")

    c = GeminiClient("k", _transport=down, retries=2, backoff=0)
    with pytest.raises(LLMError):
        c.reply("sys", [{"role": "user", "content": "hi"}], "m")
    assert len(calls) == 3


# --- stats -----------------------------------------------------------------------------------------
def test_last_stats_from_usage_metadata():
    c, _ = _client(_resp(_VALID, usage={"promptTokenCount": 120, "candidatesTokenCount": 40,
                                        "cachedContentTokenCount": 10}))
    c.reply_structured("sys", [{"role": "user", "content": "hi"}], "gemini-3.1-pro-preview")
    s = c.last_stats
    assert s.input_tokens == 120 and s.output_tokens == 40 and s.cache_read_tokens == 10
    assert s.model == "gemini-3.1-pro-preview" and c.last_thinking is None


# --- factory + alias -------------------------------------------------------------------------------
def test_build_llm_builds_gemini_and_checks_key():
    assert isinstance(build_llm(Config(provider="gemini", gemini_api_key="k")), GeminiClient)
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        build_llm(Config(provider="gemini"))


def test_default_gemini_alias_present():
    assert DEFAULT_MODEL_ALIASES["gemini"] == ("gemini", "gemini-3.1-pro-preview")


# --- v1.3 LUMI-186: explicit cachedContents lifecycle (no paid calls) ----------------------------


class _CacheTransport:
    """Records cachedContents create/delete/patch calls; POST returns a fresh cache name."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []  # (method, url)
        self.n = 0
        self.fail_create = False

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        if method == "POST":
            if self.fail_create:
                raise RuntimeError("cachedContents.create 400")
            self.n += 1
            return {"name": f"cachedContents/c{self.n}", "usageMetadata": {"totalTokenCount": 12000}}
        return {}  # DELETE / PATCH

    @property
    def creates(self) -> int:
        return sum(1 for m, _ in self.calls if m == "POST")

    @property
    def deletes(self) -> int:
        return sum(1 for m, _ in self.calls if m == "DELETE")


def _cache_client(ttl="1h"):
    gen = _Transport(_resp(_VALID))
    cache = _CacheTransport()
    c = GeminiClient("k", explicit_cache=True, cache_ttl=ttl, _transport=gen, _cache_transport=cache)
    return c, gen, cache


PREFIX = "СТАБІЛЬНИЙ ПРЕФІКС канону + памʼяті."


def test_first_flagged_call_creates_cache_and_references_it_without_system_instruction():
    c, gen, cache = _cache_client(ttl="1h")
    full = PREFIX + "\n# волатильний хвіст цього ходу"
    c.reply_structured(full, [{"role": "user", "content": "привіт"}], "gemini-3.1-pro-preview",
                       cache_prefix=PREFIX)
    # a cache was created with the 1h TTL and the prefix as its system
    assert cache.creates == 1
    # the generate body references the cache, carries NO systemInstruction, and leads with the tail
    body = gen.bodies[-1]
    assert body["cachedContent"] == "cachedContents/c1"
    assert "systemInstruction" not in body
    assert body["contents"][0]["parts"][0]["text"].startswith("\n# волатильний хвіст")
    assert c.last_cache_event == "created"


def test_create_body_carries_ttl_and_prefix():
    c, gen, cache = _cache_client(ttl="1h")
    # inspect the create call body by using a capturing cache transport
    seen = {}

    def cap(method, url, headers, body):
        if method == "POST":
            seen["body"] = body
            return {"name": "cachedContents/x", "usageMetadata": {"totalTokenCount": 9}}
        return {}

    c._cache_transport = cap
    c.reply_structured(PREFIX + "tail", [{"role": "user", "content": "hi"}], "gemini-3.1-pro-preview",
                       cache_prefix=PREFIX)
    assert seen["body"]["ttl"] == "3600s"  # 1h
    assert seen["body"]["model"] == "models/gemini-3.1-pro-preview"
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == PREFIX


def test_seconds_override_wins_over_the_5m_1h_ttl():
    # cache_ttl_s (e.g. 5h = 18000s) overrides the coarse 5m/1h cache_ttl in the create body
    gen = _Transport(_resp(_VALID))
    seen = {}

    def cap(method, url, headers, body):
        if method == "POST":
            seen["body"] = body
            return {"name": "cachedContents/x", "usageMetadata": {"totalTokenCount": 9}}
        return {}

    c = GeminiClient("k", explicit_cache=True, cache_ttl="1h", cache_ttl_s=18000,
                     _transport=gen, _cache_transport=cap)
    c.reply_structured(PREFIX + "tail", [{"role": "user", "content": "hi"}], "gemini-3.1-pro-preview",
                       cache_prefix=PREFIX)
    assert seen["body"]["ttl"] == "18000s"  # 5h override, not 3600s


def test_same_prefix_reuses_the_handle_no_second_create():
    c, gen, cache = _cache_client()
    for _ in range(3):
        c.reply_structured(PREFIX + "tail", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    assert cache.creates == 1  # created once, reused thereafter


def test_prefix_change_recreates_once_and_deletes_the_stale():
    c, gen, cache = _cache_client()
    c.reply_structured(PREFIX + "a", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    c.reply_structured("NEW PREFIX b", [{"role": "user", "content": "hi"}], "m", cache_prefix="NEW PREFIX")
    assert cache.creates == 2 and cache.deletes == 1  # one recreate + best-effort delete of the old
    assert c.last_cache_event == "recreated:prefix"


def test_review_17_each_model_keeps_its_own_cache():
    # Replies (pro) and thoughts (flash) share one client: one handle made every switch a new (paid) cache and
    # deleted the other model's. Now each model keeps its handle — two creates, then reuse, nothing deleted.
    c, gen, cache = _cache_client()
    events = []
    for model in ("gemini-3.1-pro-preview", "gemini-2.5-flash", "gemini-3.1-pro-preview", "gemini-2.5-flash"):
        c.reply_structured(PREFIX + "t", [{"role": "user", "content": "hi"}], model, cache_prefix=PREFIX)
        events.append(c.last_cache_event)
    assert cache.creates == 2 and cache.deletes == 0 and events == ["created", "created", None, None]
    assert [b["cachedContent"] for b in gen.bodies] == ["cachedContents/c1", "cachedContents/c2",
                                                        "cachedContents/c1", "cachedContents/c2"]


def test_review_17_two_threads_past_expiry_make_one_cache():
    # Two threads that both found the handle expired each made a cache (one orphaned until its TTL). Now the second
    # waits for the first's create and reuses it.
    import threading

    entered, release, second_posted = threading.Event(), threading.Event(), threading.Event()

    class _Slow(_CacheTransport):
        def __call__(self, method, url, headers, body):
            if method == "POST" and not entered.is_set():
                entered.set()
                release.wait(5)
            elif method == "POST":
                second_posted.set()
            return super().__call__(method, url, headers, body)

    gen, cache = _Transport(_resp(_VALID)), _Slow()
    c = GeminiClient("k", explicit_cache=True, cache_ttl="1h", _transport=gen, _cache_transport=cache)

    def ask():
        c.reply_structured(PREFIX + "t", [{"role": "user", "content": "hi"}], "gemini-2.5-flash", cache_prefix=PREFIX)

    a = threading.Thread(target=ask)
    a.start()
    assert entered.wait(5)
    b = threading.Thread(target=ask)
    b.start()
    raced = second_posted.wait(0.3)  # the second thread's create, if it makes one while the first is still waiting
    release.set()
    a.join(5)
    b.join(5)
    assert not raced and cache.creates == 1
    assert [x["cachedContent"] for x in gen.bodies] == ["cachedContents/c1", "cachedContents/c1"]


def test_cache_api_failure_degrades_to_implicit_and_the_turn_succeeds():
    c, gen, cache = _cache_client()
    cache.fail_create = True
    state = c.reply_structured(PREFIX + "tail", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    body = gen.bodies[-1]
    assert "cachedContent" not in body  # fell back to implicit…
    assert "systemInstruction" in body   # …the full system rides as usual
    assert state["reply"] == "привіт"    # the turn still produced a reply
    assert c.last_cache_event == "fallback:create-error"


def test_off_is_byte_identical_no_cache_api_call():
    gen = _Transport(_resp(_VALID))
    cache = _CacheTransport()
    c = GeminiClient("k", explicit_cache=False, _transport=gen, _cache_transport=cache)
    c.reply_structured(PREFIX + "tail", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    assert cache.calls == []  # the caches API is never touched
    body = gen.bodies[-1]
    assert "cachedContent" not in body and "systemInstruction" in body  # today's payload shape


def test_tool_loop_rounds_never_reference_the_cache():
    # LUMI-184 probe finding: a cached-content request can't carry tools/tool_config (HTTP 400) —
    # and the tool-loop's rounds all carry `tools`, so the whole tool turn stays on the IMPLICIT
    # path (avoiding the 400). Explicit caching applies only to tool-less replies (below).
    c, gen, cache = _cache_client()

    def tool_exec(name, args):
        return "tool result"

    class _LoopTransport:
        def __init__(self):
            self.bodies = []
            self.step = 0

        def __call__(self, url, headers, body):
            self.bodies.append(body)
            self.step += 1
            if self.step == 1:  # round 1 → one tool call, then round 2 answers
                return {"candidates": [{"content": {"parts": [
                    {"functionCall": {"name": "find_in_file", "args": {}}}]}}]}
            return _resp(_VALID)

    lt = _LoopTransport()
    c._transport = lt
    c.reply_structured(PREFIX + "tail", [{"role": "user", "content": "hi"}], "m",
                       cache_prefix=PREFIX,
                       tools=[{"name": "find_in_file", "description": "", "input_schema": {}}],
                       tool_executor=tool_exec, max_steps=3)
    # every round carried tools → NO round set cachedContent (no 400), and no cache was created
    assert all("cachedContent" not in b for b in lt.bodies)
    assert cache.creates == 0


def test_tool_less_reply_still_references_the_cache():
    # The single-call (no-tools) path is where explicit caching applies.
    c, gen, cache = _cache_client()
    c.reply_structured(PREFIX + "tail", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    assert cache.creates == 1 and "cachedContent" in gen.bodies[-1]


# --- v5.3: the cache's TTL runs out on Google's side (prod 2026-10-20 … 2026-12-08: every thought after it 403'd) ----
class _Wall:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def _forbidden() -> Exception:
    import urllib.error

    return urllib.error.HTTPError("https://generativelanguage.googleapis.com/x", 403, "Forbidden", {}, None)


class _DropsCache:
    """generateContent that answers HTTP 403 for a request naming one of ``gone`` (Google dropped that cache)."""

    def __init__(self, resp: dict, gone: set[str]) -> None:
        self.resp, self.gone, self.bodies = resp, gone, []

    def __call__(self, url, headers, body):
        self.bodies.append(body)
        if body.get("cachedContent") in self.gone:
            raise _forbidden()
        return self.resp


def test_the_cache_is_made_again_before_its_ttl_runs_out():
    # A long-running server with an unchanged prefix used to name the same cache forever; Google drops it after
    # the TTL (5h on prod), so the handle now expires 5 minutes early and the next call makes a new cache.
    gen, cache, wall = _Transport(_resp("думка")), _CacheTransport(), _Wall()
    c = GeminiClient("k", explicit_cache=True, cache_ttl="1h", cache_ttl_s=18000, _transport=gen,
                     _cache_transport=cache, _wall_clock=wall)
    c.reply(PREFIX + "tail", [{"role": "user", "content": "%think"}], "gemini-2.5-flash", cache_prefix=PREFIX)
    wall.t += 4 * 3600 + 54 * 60  # 4h54m: still inside the TTL less the margin → reused
    c.reply(PREFIX + "tail", [{"role": "user", "content": "%think"}], "gemini-2.5-flash", cache_prefix=PREFIX)
    assert cache.creates == 1 and gen.bodies[-1]["cachedContent"] == "cachedContents/c1"
    wall.t += 2 * 60  # 4h56m: past 5h − 5 min → a new cache; the old one is left to its TTL (review #17: a call on
    # another thread may still name it inside the margin)
    c.reply(PREFIX + "tail", [{"role": "user", "content": "%think"}], "gemini-2.5-flash", cache_prefix=PREFIX)
    assert cache.creates == 2 and cache.deletes == 0
    assert gen.bodies[-1]["cachedContent"] == "cachedContents/c2"
    assert c.last_cache_event == "recreated:expired"


def test_a_short_ttl_expires_a_tenth_early():
    gen, cache, wall = _Transport(_resp("думка")), _CacheTransport(), _Wall()
    c = GeminiClient("k", explicit_cache=True, cache_ttl="5m", _transport=gen, _cache_transport=cache,
                     _wall_clock=wall)
    c.reply(PREFIX + "t", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    wall.t += 269  # 300 s − 30 s margin = 270 s
    c.reply(PREFIX + "t", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    assert cache.creates == 1
    wall.t += 2
    c.reply(PREFIX + "t", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    assert cache.creates == 2


def test_a_dropped_cache_403_makes_a_new_one_and_the_thought_is_not_lost(caplog):
    # Google drops the cache early (or the clock stood still while a Mac slept): the call naming it gets 403. The
    # thought used to fail ("%think failed — nothing recorded"); now the cache is made again and asked once more.
    gen = _DropsCache(_resp("думка вголос"), gone={"cachedContents/c1"})
    cache = _CacheTransport()
    c = GeminiClient("k", explicit_cache=True, cache_ttl_s=18000, retries=0, _transport=gen, _cache_transport=cache)
    with caplog.at_level("WARNING"):
        text = c.reply(PREFIX + "tail", [{"role": "user", "content": "%think"}], "gemini-2.5-flash",
                       cache_prefix=PREFIX)
    assert text == "думка вголос"
    assert [b.get("cachedContent") for b in gen.bodies] == ["cachedContents/c1", "cachedContents/c2"]
    assert cache.creates == 2 and c.last_cache_event == "recreated:expired"
    assert "cachedContents/c1 is gone (HTTP 403)" in caplog.text
    # the next call reuses the new cache — no more 403s, no more creates
    c.reply(PREFIX + "tail", [{"role": "user", "content": "%think"}], "gemini-2.5-flash", cache_prefix=PREFIX)
    assert gen.bodies[-1]["cachedContent"] == "cachedContents/c2" and cache.creates == 2


def test_a_dropped_cache_in_the_tool_loops_final_round_is_made_again():
    # The think path's tool-loop: the tool round is implicit (tools can't ride a cached request); the forced final
    # round names the cache — a 403 there makes a new one and asks once more instead of failing the thought.
    class _Loop(_DropsCache):
        def __call__(self, url, headers, body):
            if body.get("tools"):
                self.bodies.append(body)
                return {"candidates": [{"content": {"parts": [{"functionCall": {"name": "list_files", "args": {}}}]}}]}
            return super().__call__(url, headers, body)

    gen, cache = _Loop(_resp("подивилась у свої нотатки"), gone={"cachedContents/c1"}), _CacheTransport()
    c = GeminiClient("k", explicit_cache=True, cache_ttl_s=18000, retries=0, _transport=gen, _cache_transport=cache)
    text = c.reply(PREFIX + "tail", [{"role": "user", "content": "%review"}], "gemini-2.5-flash",
                   cache_prefix=PREFIX, tools=[{"name": "list_files", "description": "", "input_schema": {}}],
                   tool_executor=lambda name, args: "notes/2026-12-08.md", max_steps=1)
    assert text == "подивилась у свої нотатки"
    assert [b.get("cachedContent") for b in gen.bodies] == [None, "cachedContents/c1", "cachedContents/c2"]


def test_a_403_that_is_not_the_cache_still_fails_and_is_asked_at_most_once_more():
    # A 403 without a cache (a bad key) is raised as before — never retried by this path.
    class _Always:
        def __init__(self):
            self.bodies = []

        def __call__(self, url, headers, body):
            self.bodies.append(body)
            raise _forbidden()

    plain = _Always()
    c = GeminiClient("k", retries=0, _transport=plain)
    with pytest.raises(LLMError, match="403"):
        c.reply("SYS", [{"role": "user", "content": "hi"}], "m")
    assert len(plain.bodies) == 1
    # with the cache: the 403 makes ONE new cache and one more ask; a second 403 is raised, never a loop
    cached, cache = _Always(), _CacheTransport()
    c = GeminiClient("k", explicit_cache=True, retries=0, _transport=cached, _cache_transport=cache)
    with pytest.raises(LLMError, match="403"):
        c.reply(PREFIX + "t", [{"role": "user", "content": "hi"}], "m", cache_prefix=PREFIX)
    assert len(cached.bodies) == 2 and cache.creates == 2


# --- LUMI_REASONING=off: explicit thinkingBudget=0 (2.5-flash/lite think by default) ---------------
def test_reasoning_off_sends_thinking_budget_zero():
    t = _Transport(_resp(_VALID))
    c = GeminiClient("k", thinking_off=True, _transport=t)
    c.reply_structured("SYS", [{"role": "user", "content": "hi"}], "gemini-2.5-flash")
    tc = t.bodies[-1]["generationConfig"]["thinkingConfig"]
    assert tc == {"thinkingBudget": 0}          # explicit disable
    assert "includeThoughts" not in tc          # no reasoning surfaced


def test_reasoning_off_does_not_inflate_max_output_tokens():
    # budget 0 must NOT reserve the thinking headroom (that's only for a dynamic/positive budget)
    t = _Transport(_resp(_VALID))
    c = GeminiClient("k", thinking_off=True, max_tokens=8192, _transport=t)
    c.reply_structured("SYS", [{"role": "user", "content": "hi"}], "gemini-2.5-flash")
    assert t.bodies[-1]["generationConfig"]["maxOutputTokens"] == 8192


def test_reasoning_off_budget_zero_on_the_tool_loop_rounds_too():
    # With tools on, the reply runs the loop; every round must still carry thinkingBudget=0
    def tool_exec(name, args):
        return "tool result"

    class _LoopTransport:
        def __init__(self):
            self.bodies = []
            self.step = 0

        def __call__(self, url, headers, body):
            self.bodies.append(body)
            self.step += 1
            if self.step == 1:
                return {"candidates": [{"content": {"parts": [
                    {"functionCall": {"name": "find_in_file", "args": {}}}]}}]}
            return _resp(_VALID)

    lt = _LoopTransport()
    c = GeminiClient("k", thinking_off=True, _transport=lt)
    c.reply_structured("SYS", [{"role": "user", "content": "hi"}], "gemini-2.5-flash-lite",
                       tools=[{"name": "find_in_file", "description": "", "input_schema": {}}],
                       tool_executor=tool_exec, max_steps=3)
    assert lt.bodies  # loop ran
    assert all(b["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0} for b in lt.bodies)


def test_tool_loop_rounds_reserve_the_thinking_headroom():
    # The '…' empty-reply bug: with thinking ON, the tool-loop rounds sent maxOutputTokens WITHOUT
    # the answer headroom — on a reasoning model the thinking ate the whole budget, the visible parts
    # came back empty, and the turn degraded to the blocked-state placeholder. Every loop round must
    # reserve the answer above the thinking budget, exactly like the single-call path.
    from core.llm import _GEMINI_THINKING_HEADROOM

    def tool_exec(name, args):
        return "tool result"

    class _LoopTransport:
        def __init__(self):
            self.bodies = []
            self.step = 0

        def __call__(self, url, headers, body):
            self.bodies.append(body)
            self.step += 1
            if self.step == 1:
                return {"candidates": [{"content": {"parts": [
                    {"functionCall": {"name": "find_in_file", "args": {}}}]}}]}
            return _resp(_VALID)

    lt = _LoopTransport()
    c = GeminiClient("k", thinking=True, max_tokens=1024, _transport=lt)
    c.reply_structured("SYS", [{"role": "user", "content": "hi"}], "gemini-3.1-pro-preview",
                       tools=[{"name": "find_in_file", "description": "", "input_schema": {}}],
                       tool_executor=tool_exec, max_steps=3)
    assert len(lt.bodies) >= 2  # a tool round + the answer round
    assert all(
        b["generationConfig"]["maxOutputTokens"] == 1024 + _GEMINI_THINKING_HEADROOM
        for b in lt.bodies
    )


def test_thinking_off_wins_over_thinking_on():
    # both flags set → off wins (no includeThoughts, budget 0)
    t = _Transport(_resp(_VALID))
    c = GeminiClient("k", thinking=True, thinking_off=True, effort="high", _transport=t)
    c.reply_structured("SYS", [{"role": "user", "content": "hi"}], "gemini-2.5-flash")
    assert t.bodies[-1]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


def test_reasoning_off_skips_budget_zero_on_a_pro_model():
    # 3.1-pro (a mandatory-thinking model) rejects budget 0 → we must NOT send thinkingConfig at all
    # (degrade to "thinking on, unsurfaced" instead of a 400).
    t = _Transport(_resp(_VALID))
    c = GeminiClient("k", thinking_off=True, _transport=t)
    c.reply_structured("SYS", [{"role": "user", "content": "hi"}], "gemini-3.1-pro-preview")
    assert "thinkingConfig" not in t.bodies[-1]["generationConfig"]


def test_reasoning_off_defaults_off_no_thinking_config():
    # DEFAULT (flag off) → NO thinkingConfig injected: behaviour is byte-identical to before.
    # thinking_off only fires when explicitly enabled — never disables thinking on its own.
    t = _Transport(_resp(_VALID))
    c = GeminiClient("k", _transport=t)  # thinking_off defaults False, thinking defaults False
    c.reply_structured("SYS", [{"role": "user", "content": "hi"}], "gemini-2.5-flash")
    assert "thinkingConfig" not in t.bodies[-1]["generationConfig"]
