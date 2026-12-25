"""v5.7 (code review #3) — a Telegram or a dictated line the in-process TUI takes from the inbox is the owner's words:
its turn is stored through its channel, never as the hidden seed of a turn she started herself. Mock model, no network."""
import json

import pytest

from core.agent import Core
from core.llm import MockLLMClient
from state.local_store import JsonRepository
from tui.app import LumiApp


@pytest.mark.parametrize("source,channel", [(None, "telegram"), ("voice", "tui")])
async def test_an_inbox_line_is_the_owners_and_shows_in_the_history(tmp_path, source, channel):
    repo = JsonRepository(tmp_path / "store.json")
    app = LumiApp(Core(llm=MockLLMClient("Привіт!"), repository=repo, canon="Ти — Лілі.", model="m"))
    async with app.run_test() as pilot:
        app._bridge, app._inbox_path, app._inbox_pos = True, tmp_path / "inbox.jsonl", tmp_path / "inbox.pos"
        line = {"id": 1, "text": "мої слова", **({"source": source} if source else {})}
        app._inbox_path.write_text(json.dumps(line) + "\n", encoding="utf-8")
        await app._drain_inbox()
        await pilot.pause()
        app._core.drain_post()
        assert [(m.role, m.own, m.channel) for m in repo.messages_for("owner")] == [("user", None, channel), ("lili", None, channel)]
        assert app._core.history_page(query="слова")["search"]["matches"] == 1


async def test_her_own_nudge_is_still_a_hidden_seed(tmp_path):
    repo = JsonRepository(tmp_path / "store.json")
    app = LumiApp(Core(llm=MockLLMClient("Привіт!"), repository=repo, canon="Ти — Лілі.", model="m"))
    async with app.run_test() as pilot:
        await app._run_turn("опиши карину", hidden=True)
        await pilot.pause()
        app._core.drain_post()
        assert [(m.own, m.channel) for m in repo.messages_for("owner")] == [(True, None)] * 2
