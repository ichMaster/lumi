"""The Textual terminal client — Лілі in the terminal (v0).

A thin client: it imports ``core`` and renders. On submit it calls
``core.reply(...)`` **off the UI thread** (``asyncio.to_thread``) so the UI never
freezes during the model call, and a failed call surfaces as a readable line
rather than crashing the loop. No model/SDK or storage logic lives here — in
v2.1 this is refactored into a server client calling the same contract.
"""

from __future__ import annotations

import asyncio
import logging
import random
import shutil
import subprocess
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

from rich.console import RenderableType
from rich.markdown import Markdown
from rich.markup import escape
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Footer, Header, Label, RichLog, Static, TextArea

from core import usage_origin
from core.agent import Core
from core.commands import (  # v2.2 (LUMI-211): the command layer; the constants are re-exported for clients/tests
    BIORHYTHM_OFF,  # noqa: F401
    CANCELLED_LINE,
    CLEARED_LINE,  # noqa: F401
    MEMORY_EMPTY,  # noqa: F401
    MOOD_PENDING,  # noqa: F401
    CommandResult,
    fmt_latency,
    fmt_tokens,
    run_command,
    tokens_line,
)
from core.config import load_config
from core.emoji import EmojiRenderer, load_emoji_map
from core.emotion import Emotion, EmotionState, LogRenderer
from core.images import image_block, media_type_for
from core.llm import LLMError
from core.nudge import load_nudges, pick_nudge_index, proactive_due
from core.repository import Session
from core.schedule import load_schedule
from core.thoughts import parse_directive
from core.worldcontext import fetch_world_context
from state.bus import (
    drain_inbox_records,
    mirror_reply,
    mirror_thought,
    mirror_user,
    set_listen_flag,
)
from tui.remote import NOT_YET, ServerBusy, ServerUnavailable, client_mode_config
from tui.sound import SoundPlayer

USER_LABEL = "You"
LILI_LABEL = "Lili"  # her name as the interface writes it (v4.8); her persona and her words stay Ukrainian
_log = logging.getLogger("lumi.tui")

ERROR_LINE = "Lili is unavailable right now. Try again in a moment."

# Speaker colors — so your lines and Лілі's read apart at a glance.
USER_COLOR = "cyan"
TELEGRAM_LABEL = "📱 Telegram"  # v0.13: an incoming line from the Telegram bridge
TELEGRAM_COLOR = "blue"
VOICE_LABEL = "🎤 you"  # v0.26: a dictated line (source="voice") — shown as your own line
VOICE_COLOR = "cyan"
LILI_COLOR = "green"
ERROR_COLOR = "red"
SYSTEM_COLOR = "yellow"
THINKING_COLOR = "grey50"  # Лілі's reasoning, dimmed apart from her reply

# Technical connection status (no icons) — same vocabulary across states.
STATUS_READY = "online"
STATUS_BUSY = "requesting…"
STATUS_OFFLINE = "offline"

# v0.33: surfacing an autonomous act (a %directive) in the TUI — a status-line state (always on) + an
# optional chat-log meta line (gated by LUMI_THOUGHT_SURFACE). Distinct from a chat turn's `requesting…`.
_THOUGHT_VERBS = {
    "think": "is thinking", "wonder": "is wondering", "note": "is taking a note", "review": "is rereading her notes",
    "explore": "is wandering her files", "journal": "is writing her journal", "lookup": "is searching Wikipedia",
    "learn": "is learning", "catchup": "is reading the news", "brief": "is skimming the news",
    "search": "is searching the web", "events": "is looking at what's ahead", "recall": "is remembering",
    "prompt": "is doing what you asked", "gaze": "is looking at a picture", "imagine": "is drawing",
    "share": "is sharing a picture",
}


def thought_status_label(name: str, last_tool: str | None = None) -> str:
    """The v0.33 status-line busy state for a running directive (+ its active tool) — e.g. ``✦ %brief · news_read…``."""
    return f"✦ %{name}{f' · {last_tool}' if last_tool else ''}…"


def thought_meta_line(name: str) -> str:
    """The v0.33 (gated) chat-log meta line marking an autonomous act — e.g. ``✦ Lili is reading the news…``."""
    return f"✦ {LILI_LABEL} {_THOUGHT_VERBS.get(name, 'is musing')}…"


def command_renderable(result: CommandResult) -> RenderableType:
    """A command-layer result (v2.2) in the look the TUI always gave it — the kind picks the style."""
    if result.kind == "info":
        return Markdown(result.text)
    style = {
        "notice": SYSTEM_COLOR, "ack": f"bold {SYSTEM_COLOR}", "meta": THINKING_COLOR,
        "warning": "yellow", "error": ERROR_COLOR,
    }.get(result.kind, SYSTEM_COLOR)
    return Text(result.text, style=style)


PUSHES_LOST = "⚠ lost the server's pushes — reconnecting…"  # v2.4: once per outage
PUSHES_BACK = "✓ the server's pushes are back"
REPLAY_NOTE = "· while you were away ·"  # v2.5: introduces the replayed conversation (once per batch)


class ServerEvent(Message):
    """v2.4: one push from the server (``state`` / ``turn`` / ``thought`` / ``_offline`` / ``_online``; v2.6
    ``_auth`` — the token was rejected, the listener stopped), posted from the listener thread and handled on
    the UI thread."""

    def __init__(self, event: str, data: dict) -> None:
        super().__init__()
        self.event = event
        self.data = data


def env_badge(env: str | None, version: str | None) -> str:
    """The v2.1 status-line badge naming which Лілі this is — ``prod v2.1.0 · `` (bold red) / ``dev … · `` (dim).

    ``env`` unset → ``""``, so the status line stays byte-identical. The version is dropped when unknown.
    """
    if not env:
        return ""
    label = escape(f"{env} v{version}" if version else env)
    style = "bold red" if env == "prod" else "dim"
    return f"[{style}]{label}[/] · "


class ConfirmScreen(ModalScreen[bool]):
    """A tiny yes/no modal — returns ``True`` on confirm, ``False`` otherwise."""

    BINDINGS = [
        ("y", "confirm", "Yes"),
        ("т", "confirm", "Yes"),
        ("n", "cancel", "No"),
        ("escape", "cancel", "Cancel"),
    ]
    CSS = """
    ConfirmScreen {
        align: center middle;
    }
    #dialog {
        width: auto;
        max-width: 70%;
        height: auto;
        border: round $warning;
        padding: 1 2;
        background: $panel;
    }
    """

    def __init__(self, question: str) -> None:
        super().__init__()
        self._question = question

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._question)
            yield Label("[y] yes   ·   [n] no")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


class ChatInput(TextArea):
    """A multi-line chat input: Enter submits, Shift+Enter inserts a newline.

    Sized to ~3 lines and scrolls when the message is longer (or pasted).
    """

    class Submitted(Message):
        """Posted when the user submits the input (Enter)."""

        def __init__(self, value: str) -> None:
            self.value = value
            super().__init__()

    def on_focus(self) -> None:
        # Blink the cursor only while the box is focused.
        self.cursor_blink = True

    def on_blur(self) -> None:
        self.cursor_blink = False

    async def _on_key(self, event: events.Key) -> None:
        if event.key == "enter":
            event.prevent_default()
            event.stop()
            self.post_message(self.Submitted(self.text))
            return
        if event.key == "shift+enter":
            event.prevent_default()
            event.stop()
            self.insert("\n")
            return
        await super()._on_key(event)


class LumiApp(App[None]):
    """A minimal chat loop: scrollable history, an input line, clean exit."""

    TITLE = "Lumi — Lili"
    # priority=True so these app shortcuts win over the multi-line input's own
    # key bindings (TextArea otherwise captures ctrl+y/o/l/t while focused).
    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", priority=True),
        Binding("ctrl+c", "quit", "Quit", priority=True),
        Binding("ctrl+y", "copy_reply", "Copy reply", priority=True),
        Binding("ctrl+o", "copy_all", "Copy all", priority=True),
        Binding("ctrl+l", "clear", "Clear screen", priority=True),
        Binding("ctrl+t", "toggle_mouse", "Mouse select", priority=True),
        Binding("ctrl+s", "toggle_sound", "Sound", priority=True),
        Binding("ctrl+d", "toggle_listen", "Dictate", priority=True),
    ]
    CSS = """
    #thinking {
        height: 6;                 /* a small fixed peek at Lili's reasoning */
        border: round $primary-darken-3;
        padding: 0 1;
        margin: 1 1 0 1;
        color: $text-muted;
    }

    #history {
        height: 1fr;
        /* No border: terminal mouse-selection (Ctrl+T) would otherwise copy the
           side │ chars along with the text. */
        padding: 0 1;
        margin: 1 1 1 1;
    }
    /* Each conversation line is a mounted widget — auto-height, tight packing (chat-log feel). */
    #history > Static {
        height: auto;
        margin: 0;
    }

    #prompt {
        height: 5;          /* border (2) + ~3 text lines; scrolls if longer */
        border: round $accent;
        margin: 1 1 1 1;
    }

    #status, #stats {
        height: 1;
        padding: 0 2;
        color: $text-muted;
        background: $panel;
    }
    """

    def __init__(self, core: Core, session: Session | None = None) -> None:
        super().__init__()
        self._core = core
        # v2.2 (LUMI-213): client mode — `core` is a tui.remote.RemoteCore over the server API.
        self._remote: bool = bool(getattr(core, "is_remote", False))
        self._not_yet: list[str] = []  # features this .env enables that the server can't host yet
        self._replaying = False  # v2.5: inside a replayed batch (its note is shown once)
        self._session = session
        # Plain-text mirror of the conversation (for tests + simplicity).
        self.transcript: list[str] = []
        # Лілі's most recent reply, for one-key copy.
        self._last_reply: str | None = None
        # v1.4: the streamed reply grows in place inside the conversation flow — a message widget mounted
        # into #history at turn start, grown per delta, and finalized as the reply itself (no separate box,
        # no re-commit). `_stream_label`/`_stream_body` hold that widget while a streamed turn is in flight.
        self._stream_buf: str = ""
        self._stream_think_buf: str = ""
        self._stream_label: Static | None = None
        self._stream_body: Static | None = None
        # What's currently in the Thinking box (last turn's reasoning, or None).
        self._thinking_shown: str | None = None
        # The v0.3 emotion renderer — the "logged" tier (IEmotionRenderer).
        self._renderer = LogRenderer()
        # The v0.5 emoji tier — its glyph goes next to Лілі's reply (built-in map;
        # the authored core/emoji.md is loaded in on_mount).
        self._emoji = EmojiRenderer()
        # v0.4 idle nudge state (configured in on_mount; off by default).
        self._nudge_enabled: bool = False
        self._idle_seconds: int = 240
        self._quiet_hours: tuple[int, int] | None = None
        self._nudges: list[str] = []
        self._nudge_idx: int = -1
        # `_last_activity` is reset ONLY by real input (keyboard / Telegram). The nudge and the
        # think each keep their OWN last-fired stamp so they pace independently and never reset
        # each other's idle clock (both run together).
        self._last_activity = self._core.clock()
        self._last_nudge_ts = self._core.clock()
        # v0.12 proactive thinking state (configured in on_mount; on with the thought-stream).
        self._think_seeds: list[str] = []  # `%`-directive seeds from think_seeds.md (the A menu)
        self._seed_idx: int = -1
        self._think_n: int = 0  # a varying rng_seed + the A/B alternation counter
        self._last_think_ts = self._core.clock()
        self._think_busy: bool = False  # avoid overlapping proactive thinks
        # v0.42 the in-TUI thought scheduler (no daemon, no bus); configured in on_mount, off by default.
        self._scheduler = None
        self._sched_busy: bool = False  # scheduled acts serialize (they share the model)
        self._tick_service = None  # v0.42 fast ephemeral-handler tick (LUMI-168); on when scheduler on
        self._sched_seed_idx: dict[str, int] = {}  # v0.42: per-entry last-picked index for `seeds` rows
        self._authored = None  # v5.6: the instance's own copies of her texts (set in on_mount)
        self._thoughts_spoken_ratio = 0.0  # set in on_mount; the fraction of LOUD idle thinks that speak
        # v0.13 bridge state (configured in on_mount; off by default). The TUI reads inbox / writes outbox.
        self._bridge: bool = False
        self._voice: bool = False  # v0.14: the local voicer also consumes the outbox
        self._inbox_path: Path | None = None
        self._inbox_pos: Path | None = None
        self._outbox_path: Path | None = None
        self._inbox_busy: bool = False  # avoid overlapping inbox drains
        # v0.26 dictation: the TUI flips listen.flag on a key; the dictator records + writes inbox.
        self._dictation: bool = False
        self._listen_flag_path: Path | None = None
        self._listening: bool = False  # the current listen.flag state (the TUI is the sole writer)
        # When True the app releases the mouse so the terminal can select text.
        self._mouse_selection: bool = False
        # Connection state for the status line (False after a failed turn).
        self._connected: bool = True
        # True while a turn (or session save) is in flight — the SINGLE-TURN MUTEX shared by the
        # keyboard + every proactive worker (they'd race the session/store otherwise). Toggled via
        # _set_busy; it also locks the input box UNLESS the v1.2 buffer is on. Toggled via _set_busy.
        self._busy: bool = False
        # v1.2 non-blocking input buffer (configured in on_mount; off by default). When on, the input
        # box stays editable during a turn and a submit-while-busy is FIFO-queued here (one reply each).
        self._input_buffer: bool = False
        self._input_queue: deque[str] = deque()
        self._draining: bool = False  # a drain loop is in flight (absorbs re-entrant kicks)
        # v0.7.x send/receive sound — off by default, toggled with Ctrl+S (lazy init).
        self._sound = SoundPlayer()
        self._sound_on: bool = False
        # v1.6.2 (LUMI-202) voice mode: the in-TUI live loop (mic → Deepgram WS → one Core.reply on
        # the talking register → ElevenLabs → speaker). "text" is the default AND the fallback —
        # every voice failure degrades here with a readable line, never a dead TUI.
        self._mode: str = "text"
        self._app_cfg = None                    # the loaded Config (set in on_mount)
        self._env_badge: str = ""               # v2.1 LUMI_ENV badge ("" → status line unchanged)
        self._voice_loop = None                 # voice.live.VoiceLoop while mode == "voice"
        self._voice_pipeline = None             # voice.stream_tts.SpeechPipeline (the speaker side)
        self._voice_stream = None               # voice.stream_stt.DeepgramStream (the mic side)
        self._voice_audio: tuple | None = None  # the (mic, spk) sounddevice streams
        self._voice_workers: list = []          # the pump/synth Textual workers (cancelled on stop)
        # v1.6.3 LUMI-206: the per-turn stage stamps (commit/endpoint from VoiceLoop, llm-first from
        # the reply stream, first audio from the pipeline) + the session history for /latency.
        self._voice_stage: dict | None = None
        self._voice_stages: list[dict] = []

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="status")
        yield Static(id="stats")
        with Vertical():
            thinking = RichLog(id="thinking", wrap=True, markup=False)
            thinking.border_title = "Thinking"
            thinking.border_subtitle = "Lili's reasoning — last turn only"
            yield thinking
            yield VerticalScroll(id="history")  # the conversation — one mounted widget per line/message
            prompt = ChatInput(id="prompt", show_line_numbers=False, soft_wrap=True)
            prompt.border_title = "You"
            prompt.border_subtitle = "Enter — send · Shift+Enter — newline · /mode-set /style /mood /model /model-set /biorhythm /closeness /recall /web /journal /new /prompt /latency /memory /forget"
            yield prompt
        yield Footer()

    def on_mount(self) -> None:
        if self._session is None:
            self._session = self._core.start_session()
        self._render_status()
        self._render_stats()
        self.query_one("#prompt", ChatInput).focus()
        if not self._remote:  # v2.2: in client mode the server takes its own ambient snapshot
            self.run_worker(self._refresh_world(), exclusive=False)  # ambient fetch (v0.4)
        # mood (v0.6) — render the bar after, so the startup mood call's tokens show up
        self.run_worker(self._render_after(asyncio.to_thread(self._core.ensure_mood)), exclusive=False)
        # v0.16 semantic recall: index the existing history once, off the UI thread, so /recall
        # works on a fresh store and the first search never blocks (no-op when recall is off).
        self.run_worker(asyncio.to_thread(self._core.ensure_backfill), exclusive=False)
        # v0.4 idle nudge: load config + openers, then poll on a coarse interval.
        cfg = load_config()
        if self._remote:  # v2.2: the server is the brain — what it can't host yet stays off in the client
            cfg, self._not_yet = client_mode_config(cfg)
        self._app_cfg = cfg  # v1.6.2: voice mode reads keys/tuning from the loaded config
        self._env_badge = env_badge(cfg.env, cfg.app_version)  # v2.1: which Лілі is this (prod/dev)
        self._authored = getattr(cfg, "authored_dir", None)  # v5.6: the instance's own copies of her texts
        self._emoji = EmojiRenderer(load_emoji_map(cfg.emoji_path))  # authored map (v0.5)
        self._nudge_enabled = cfg.idle_nudge
        self._idle_seconds = cfg.idle_seconds
        self._quiet_hours = cfg.quiet_hours
        self._input_buffer = cfg.input_buffer  # v1.2: keep the input editable + queue while busy
        self._image_enabled = cfg.image  # v0.22: /image shares a picture for her to see + describe
        self._vision_max = cfg.vision_max
        self._web_lookup_enabled = cfg.web_lookup  # v0.27: /web fires a live web lookup
        self._journal_enabled = cfg.journal  # v0.28: /journal reads/writes her day-summary diary
        self._thought_surface = cfg.thought_surface  # v0.33: surface a running directive in the log
        self._sound_on = cfg.sound  # start on only if LUMI_SOUND=on; else toggle with F2
        now = self._core.clock()
        self._last_activity = self._last_nudge_ts = self._last_think_ts = now
        # Bounded log retention: trim .lumi/*.log|jsonl to the last N days at startup + on a periodic
        # tick (off the UI thread; in-place, so concurrently-appending writers are unaffected).
        if not self._remote:  # v2.2: a client never touches the server's data root
            self._log_state_dir = cfg.store_path.parent
            self._trim_logs()
            self.set_interval(6 * 3600, self._trim_logs)  # every 6h — bounds a long-running session
        # Two separate menus, two independent timers — the nudge (openers) and the think (seeds)
        # run together and pace on their own stamps.
        # v0.42 LUMI-169: when the scheduler is ON it owns the idle rule (the migrated `idle:` %think
        # entry, which graduates a fraction to spoken) — so the legacy in-app timers are retired. When
        # OFF, they run exactly as before (byte-identical).
        self._thoughts_spoken_ratio = cfg.thoughts_spoken_ratio  # for scheduled-think graduation
        if self._nudge_enabled and not cfg.scheduler:  # v0.4: random opener from nudges.md after idle
            self._nudges = load_nudges(cfg.nudge_path)
            self.set_interval(30, self._maybe_nudge)
        if cfg.thoughts and not cfg.scheduler:  # v0.12: random %think seed (A) or free musing (B)
            self._think_seeds = load_nudges(cfg.think_seeds_path)
            self.set_interval(30, self._maybe_think)
        # v0.42: the in-TUI scheduler — fires %directives on a clock via run_directive (no bus, no daemon).
        if cfg.scheduler:
            from core.scheduler import (  # imported lazily (only when scheduler on)
                Scheduler,
                TickService,
            )

            self._scheduler = Scheduler(
                load_schedule(cfg.schedule_path, getattr(cfg, "schedule_overrides", ())), cfg.schedule_state_path,
                day_cap=cfg.sched_day_cap, quiet_hours=cfg.thoughts_quiet_hours, authored=self._authored,
            )
            for entry in self._scheduler.catch_up(now, catchup_h=cfg.sched_catchup_h):
                self.run_worker(self._run_scheduled([entry]), exclusive=False)  # startup catch-up
            self.set_interval(max(1.0, cfg.sched_tick_ms / 1000), self._sched_tick)
            # The fast tick service (LUMI-168): ephemeral code handlers (v1.7 registers %update_state).
            self._tick_service = TickService()
            self.set_interval(max(1.0, cfg.sched_tick_fast_ms / 1000), self._tick_service.tick)
        # v0.13 bridge: the TUI consumes the inbox FIFO (Telegram → file) on a fast poll, and
        # mirrors Лілі's replies to the outbox FIFO (→ Telegram). Off unless LUMI_BRIDGE=on.
        self._bridge = cfg.bridge
        self._voice = cfg.voice  # v0.14: the local voicer also consumes the outbox
        self._sched_show_to_outbox = cfg.sched_show_to_outbox  # v0.42: shown scheduled thoughts → outbox
        self._dictation = cfg.dictation  # v0.26: the dictator writes inbox; the TUI drains it
        # The outbox is written when EITHER the Telegram bridge or the local voicer wants it.
        if self._bridge or self._voice:
            self._outbox_path = cfg.outbox_path
        # The inbox is drained when EITHER the Telegram bridge or local dictation feeds it.
        if self._bridge or self._dictation:
            self._inbox_path = cfg.inbox_path
            self._inbox_pos = cfg.inbox_path.with_suffix(".pos")
            self.set_interval(1, self._poll_inbox)
        if self._dictation:
            self._listen_flag_path = cfg.listen_flag_path
            set_listen_flag(self._listen_flag_path, False)  # start not-listening (the TUI owns the flag)
        if self._input_buffer:  # v1.2: keep the input focused + repainting while a turn runs, so
            self.set_interval(0.1, self._keep_input_live)  # your typing shows even under the reply's load
        if self._not_yet:  # v2.2: say once what this .env enables that the server doesn't host yet
            self.call_after_refresh(self._announce_not_yet)
        if self._remote:  # v2.4: the status line + surfaced thoughts follow the server's pushes
            self._core.listen(self._post_server_event)
        if cfg.mode_set == "voice":  # v1.6.2: start the live loop only AFTER the initial DOM is
            # attached — starting the worker synchronously in on_mount can race Textual's own
            # attachment of #history (a MountError if a key/device failure emits a line instantly).
            self.call_after_refresh(lambda: self.run_worker(self._start_voice_mode(), exclusive=False))

    async def _refresh_world(self) -> None:
        """Fetch the ambient *now / here* snapshot off-thread and hand it to the core.

        Only when configured (a place / coords / news feed); otherwise no ambient
        block. Best-effort — never blocks the UI, never raises.
        """
        # v2.9 (code review #8): the config loaded at start — settings apply after a restart, and a file edited into an
        # invalid state mid-session must never raise inside this worker (on /new)
        cfg = self._app_cfg if self._app_cfg is not None else load_config()
        if not (cfg.location or (cfg.lat is not None and cfg.lon is not None) or cfg.news_url):
            return
        try:
            world = await asyncio.to_thread(
                fetch_world_context,
                self._core.clock,
                location=cfg.location,
                lat=cfg.lat,
                lon=cfg.lon,
                weather_url=cfg.weather_url,
                news_url=cfg.news_url,
                news_cap=cfg.news_cap,
            )
            self._core.set_world_context(world)
        except Exception:  # noqa: BLE001 — ambient context is best-effort
            pass

    def on_unmount(self) -> None:
        if self._remote:
            self._core.stop()  # v2.4: stop hearing pushes (never blocks)
        # Fallback for non-quit teardown (e.g. a crash): summarize if action_quit
        # didn't already (it nulls self._session once it has processed).
        if self._session is not None:
            try:
                self._core.end_session(self._session)
            except Exception:  # noqa: BLE001
                pass

    async def action_quit(self) -> None:
        """Quit — but summarize the current session first, then exit when done."""
        if self._session is not None:
            self._set_busy(True)
            note = "Saving session before exit (summary + facts)…"
            self._emit(note, Text(note, style=f"bold {SYSTEM_COLOR}"))
            await self._process_current_session()
            self._session = None  # so on_unmount won't re-process it
        self.exit()

    @staticmethod
    def _styled(label: str, message: str, color: str) -> Text:
        """A colored ``label: message`` line (bold label, tinted message)."""
        line = Text()
        line.append(f"{label}: ", style=f"bold {color}")
        line.append(message, style=color)
        return line

    @staticmethod
    def _markdown_block(label: str, message: str, color: str) -> list[RenderableType]:
        """A colored speaker label, then the message rendered as Markdown.

        Лілі writes Markdown (``**bold**``, italics, lists, code); render it so
        the formatting shows instead of literal asterisks. The label keeps the
        speaker color; the body uses Markdown's own styling.
        """
        return [Text(f"{label}:", style=f"bold {color}"), Markdown(message)]

    def _emit(self, plain: str, *renderables: RenderableType) -> None:
        # ``transcript`` stays plain text (tests + simplicity); the conversation is mounted widgets.
        self.transcript.append(plain)
        blocks = [Static(r) for r in renderables] if renderables else [Static(plain)]
        self._mount_lines(*blocks)

    def _mount_lines(self, *widgets: Static, before: Static | None = None) -> None:
        """Mount conversation line-widgets into #history (optionally ``before`` an anchor) + auto-scroll."""
        container = self.query_one("#history", VerticalScroll)
        if before is not None:
            container.mount(*widgets, before=before)
        else:
            container.mount(*widgets)
        self.call_after_refresh(self._scroll_history_end)

    def _scroll_history_end(self) -> None:
        self.query_one("#history", VerticalScroll).scroll_end(animate=False)

    def _say(self, label: str, message: str, color: str) -> None:
        self._emit(f"{label}: {message}", self._styled(label, message, color))

    def _say_markdown(self, label: str, message: str, color: str) -> None:
        self._emit(f"{label}: {message}", *self._markdown_block(label, message, color))

    def _show_tool_trace(self, *, before: Static | None = None) -> None:
        """Show the file tools Лілі used this turn — dim lines above her reply (v0.19; off unless
        `LUMI_FILE_TOOL_TRACE`). The full detail also streams to `.lumi/tool-log.jsonl`.

        ``before`` (v1.4): on a streamed turn the reply widget is already mounted, so the traces mount
        **above** it (they logically precede the reply) instead of appending after."""
        for name, args, result in getattr(self._core, "last_tool_calls", ()):
            arg_str = " ".join(f"{k}={v}" for k, v in args.items())
            preview = " ".join((result or "").split())[:90]
            line = f"🔧 {name}({arg_str}) → {preview}"
            if before is not None:
                self.transcript.append(line)
                self._mount_lines(Static(Text(line, style="grey50")), before=before)
            else:
                self._emit(line, Text(line, style="grey50"))

    def _render_thinking(self, thinking: str | None) -> None:
        """Show the last turn's reasoning in the Thinking box only (empty if none).

        Always replaces the box contents — never the chat — so the box holds just
        the most recent response's thinking, and is empty when there was none.

        v0.38: honours ``LUMI_THINK_SHOW`` — ``off`` hides the box entirely (the monologue is still
        logged in the core); ``debug``/``open`` render it.
        """
        if getattr(self._core, "think_show", "debug") == "off":
            thinking = None
        self._thinking_shown = thinking or None
        box = self.query_one("#thinking", RichLog)
        box.clear()
        if thinking:
            box.write(Text(thinking, style=f"italic {THINKING_COLOR}"))

    # --- status line -----------------------------------------------------
    @staticmethod
    def _fmt_tokens(n: int | None) -> str:
        return fmt_tokens(n)

    @staticmethod
    def _fmt_latency(ms: int) -> str:
        return fmt_latency(ms)

    @staticmethod
    def _short_model(model: str) -> str:
        return model[len("claude-") :] if model.startswith("claude-") else model

    def _status_text(self, busy: str | None = None) -> str:
        """The technical connection/status line (no icons)."""
        model = self._short_model(self._core.model)
        if self._core.profile:  # v0.41: an active profile marks the whole-stack mode
            model = f"{self._core.profile}:{model}"
        think = f" · thinking:{'on' if self._core.thinking else 'off'}"
        snd = f" · sound:{'on' if self._sound_on else 'off'}"
        style_part = f" · style: {self._core.style}"  # always show (incl. 'normal')
        emo = self._core.last_emotion
        emo_part = f" · {emo.emotion.value} {emo.intensity:.1f}" if emo else ""
        intent = getattr(self._core, "last_intent", None)  # v1.1: the chosen conversation move
        intent_part = f" · intent:{intent}" if intent else ""
        pending = f" · ⋯{len(self._input_queue)}" if self._input_queue else ""  # v1.2 queued lines
        mode_part = " · mode:voice" if self._mode == "voice" else ""  # v1.6.2: surfaced when live
        meta = f"{model}{mode_part}{think}{snd}{style_part}{emo_part}{intent_part}{pending}"
        badge = self._env_badge  # v2.1: "" unless LUMI_ENV is set → byte-identical
        if busy:
            return f"{badge}status: [yellow]{busy}[/] · {meta}"
        if not self._connected:
            return f"{badge}status: [red]{STATUS_OFFLINE}[/] · {model} · no connection"
        return f"{badge}status: [green]{STATUS_READY}[/] · {meta}"

    def _stats_text(self) -> str:
        """The statistics line — last response + running totals (total tokens only)."""
        stats = self._core.last_stats
        totals = self._core.totals
        if stats is None:  # show as soon as ANY model call ran (e.g. the startup mood), not just replies
            return "stats: —"
        last_tok = (stats.input_tokens or 0) + (stats.output_tokens or 0)
        total_tok = totals.total_tokens  # all tokens: fresh input + cache read/write + output
        # v1.4: two time indicators when streaming — "first" = time-to-first-symbol, then the full response.
        ttft = getattr(self._core, "last_ttft_ms", None)
        first = f"first {self._fmt_latency(ttft)} · " if ttft is not None else ""
        last = f"last {self._fmt_tokens(last_tok)} tok · {first}{self._fmt_latency(stats.latency_ms)}"
        if stats.cache_read_tokens:  # v0.15: prefix served from the prompt cache
            last += f" · cache {self._fmt_tokens(stats.cache_read_tokens)}↩"
        if stats.cache_write_tokens:  # the prefix was (re)written to the cache this turn
            last += f" · wrote {self._fmt_tokens(stats.cache_write_tokens)}↑"
        total = (
            f"total {totals.turns} turns · {self._fmt_tokens(total_tok)} tok"
            f" · avg {self._fmt_latency(totals.avg_latency_ms)}"
        )
        return f"stats: {last}   ·   {total}"

    def _render_status(self, busy: str | None = None) -> None:
        self.query_one("#status", Static).update(self._status_text(busy))

    def _render_stats(self) -> None:
        self.query_one("#stats", Static).update(self._stats_text())

    async def _render_after(self, coro) -> None:
        """Await a background model-consuming task, then refresh the stats bar — so the startup
        mood call (and other off-thread housekeeping) shows its real token cost, not just replies."""
        try:
            await coro
        finally:
            self._render_stats()

    async def on_chat_input_submitted(self, event: ChatInput.Submitted) -> None:
        prompt = self.query_one("#prompt", ChatInput)

        text = event.value.strip()
        # v1.2: with the buffer on, a submit while Лілі is answering is QUEUED (not dropped) — the
        # box is editable so you can keep typing; the drain (LUMI-182) answers each in order.
        if self._busy and self._input_buffer:
            prompt.text = ""
            if text:
                self._enqueue_input(text)
            prompt.focus()
            return
        # Off (default): the box is disabled during a turn, so a stray submit is a no-op that
        # keeps the draft (the pre-v1.2 safety net).
        if self._busy:
            return

        prompt.text = ""
        if not text:
            prompt.focus()
            return
        # v1.2: run the turn as a WORKER so this submit handler returns immediately. An inline
        # `await` here would hold the app's message pump for the whole reply — blocking the
        # dispatch of your subsequent keystrokes, so typing wouldn't show while she answers.
        # Off (no buffer) the box is disabled anyway, so a worker vs inline is behavior-identical.
        self.run_worker(self._handle_input_line(text), exclusive=False)

    def _enqueue_input(self, text: str) -> None:
        """v1.2 (LUMI-181): queue a line typed while busy and **echo it now** — the full "you sent
        X" surface (the chat row + the Telegram mirror + the send sound) happens here, once, at
        submit; the eventual turn runs with ``already_shown`` so nothing is duplicated."""
        self._input_queue.append(text)
        # A command / %directive shows no user row on the live path either — echo only plain chat.
        if not text.startswith(("/", "%")):
            self._say(USER_LABEL, text, USER_COLOR)
            if self._bridge:  # v0.13: your line → Telegram (mirror at submit, in order)
                mirror_user(self._outbox_path, text)
            if self._sound_on:
                self._sound.send()
        self._last_activity = self._core.clock()  # queued input still resets the idle clock
        # (the pending-count indicator is added in LUMI-183 — it must not clobber the busy status here)

    async def _handle_input_line(self, text: str, *, echoed: bool = False) -> None:
        """Route one input line — a command, a %directive, or a chat turn — the single path
        shared by the live submit and the v1.2 queue drain. ``echoed`` (a queued line whose user
        row was already shown, LUMI-181) suppresses the duplicate row on the turn."""
        prompt = self.query_one("#prompt", ChatInput)

        # Commands — handled here, not sent to the model or persisted as a turn.
        # v2.2 (LUMI-211): the core-state commands run through the command layer (core/commands.py) —
        # one implementation any client renders; the client-bound ones below stay in the TUI.
        try:  # only a "/" line can be a command — chat never pays a command round-trip (client mode)
            if not text.startswith("/"):
                result = None
            elif self._remote:
                result = await asyncio.to_thread(self._layer, text)
                if not self._connected:  # the server answered — back online (not only after a turn)
                    self._connected = True
                    self._render_status()
            else:
                result = self._layer(text)
        except LLMError as exc:  # v2.2 client mode: the server is down / busy / rejected the token
            self._emit_server_error(exc)
            prompt.focus()
            return
        if result is not None:
            await self._apply_command_result(text, result)
            prompt.focus()
            return
        if text == "/mode-set" or text.startswith("/mode-set "):  # v1.6.2: text | voice
            await self._mode_set_command(text)
            prompt.focus()
            return
        if text in ("/web", "/search", "/w") or text.startswith(("/web ", "/search ", "/w ")):
            await self._web_command(text)
            prompt.focus()
            return
        if text == "/new":
            await self._new_session()
            prompt.focus()
            return
        if text.startswith("/image "):  # v0.22: share an image for her to see + describe
            await self._image_command(text)
            prompt.focus()
            return

        # %directive (v0.12) — her mind acts, not a chat message. Unknown %name → falls through.
        if text.startswith("%") and self._session is not None:
            parsed = parse_directive(text)
            if parsed is not None:  # v0.33: surface the running act on the status line (not `requesting…`)
                self._render_status(busy=thought_status_label(parsed.name))
            if self._remote:  # v2.4: it runs on the server — off the UI thread, the input held meanwhile
                self._set_busy(True)
                try:
                    outcome = await asyncio.to_thread(self._core.run_directive, text, self._session)
                except LLMError as exc:
                    self._set_busy(False)
                    self._emit_server_error(exc)
                    self._drain_input_queue()
                    return
                self._set_busy(False)
            else:
                # v5.1 (LUMI-340): a directive you typed is its calls' origin (an unknown %name makes none)
                with usage_origin.usage_origin(usage_origin.directive(parsed.name) if parsed else "",
                                               usage_origin.CHANNEL_TUI):
                    outcome = self._core.run_directive(text, self._session)
            if outcome.is_directive:
                if self._thought_surface and parsed is not None:  # v0.33: a subtle chat-log meta line
                    line = thought_meta_line(parsed.name)
                    self._emit(line, Text(line, style="grey50"))
                if outcome.mode == "open" and outcome.thought is not None:
                    body = f"💭 {outcome.thought.text}"
                    self._emit(body, Markdown(body))  # silent → nothing shown
                if outcome.saved_to:  # v0.33: confirm a code-owned save to a sink (notes / a file)
                    saved = f"✦ saved → {outcome.saved_to}"
                    self._emit(saved, Text(saved, style="grey50"))
                self._last_activity = self._core.clock()
                prompt.focus()
                self._render_status()  # reset to the ready status
                self._render_stats()
                self._drain_input_queue()  # v2.4 client mode: lines typed while it ran (no-op otherwise)
                return
            self._render_status()  # not a fired directive → reset; falls through to chat

        self._last_activity = self._core.clock()  # real input resets the idle timer
        # keyboard turn → also mirror your line to Telegram; a queued line's user row is already shown.
        await self._run_turn(text, mirror_input=True, already_shown=echoed)

    def action_toggle_sound(self) -> None:
        """Toggle the send/receive sound (Ctrl+S). Turning it on probes the audio device."""
        if not self._sound_on:
            if not self._sound.ensure():  # lazily init the mixer; False → no audio device
                self.notify("No audio device — sound unavailable.",
                            severity="warning", timeout=2)
                return
            self._sound_on = True
        else:
            self._sound_on = False
        self.notify(f"Sound {'on' if self._sound_on else 'off'}.", timeout=1)
        self._render_status()

    def action_toggle_listen(self) -> None:
        """Toggle dictation listening (Ctrl+D, v0.26) — flip the `listen.flag` the dictator reads.

        The TUI is the **only** writer of the flag: ``on`` → the dictator records; ``off`` → it recognizes
        and writes your line to `inbox` (which the TUI then drains). A no-op when dictation is off."""
        if self._remote:  # v2.2: the dictator writes the server's inbox — v2.5
            self.notify(f"Dictation: {NOT_YET}.", severity="warning", timeout=2)
            return
        if not self._dictation or self._listen_flag_path is None:
            self.notify("Dictation is off (set LUMI_DICTATION=on + run the dictator).",
                        severity="warning", timeout=2)
            return
        self._listening = not self._listening
        set_listen_flag(self._listen_flag_path, self._listening)
        if self._listening:
            self._say(VOICE_LABEL, "🎙 listening…", VOICE_COLOR)
        else:
            self.notify("Stopped listening — recognizing…", timeout=1)
        self._render_status()

    def _set_busy(self, busy: bool) -> None:
        """Toggle the single-turn mutex. Normally this also **locks the input box** while Лілі
        replies (disabled until it's your turn); with the v1.2 input buffer on, the box stays
        editable (a submit-while-busy is queued instead) — so `_busy` is only the model mutex.
        The box is refocused when the turn ends either way."""
        self._busy = busy
        prompt = self.query_one("#prompt", ChatInput)
        if not self._input_buffer:
            prompt.disabled = busy  # off → today's behavior: the box is locked during a turn
        # Keep the input focused: always with the v1.2 buffer (so you can type through a turn —
        # otherwise starting a turn can leave the box unfocused and keystrokes go nowhere), and on
        # turn-end otherwise (your turn again).
        if self._input_buffer or not busy:
            prompt.focus()

    async def _image_command(self, text: str) -> None:
        """``/image <path> [message]`` (v0.22) — share an image for Лілі to see + describe.

        Reads the file you point at (any path you own), attaches it as a multimodal block on the turn,
        and lets her reply. Gated by ``LUMI_IMAGE``; a non-image / missing file shows a notice."""
        if not self._feature_on("image", self._image_enabled):
            where = "on the server — set LUMI_IMAGE=on in its .env" if self._remote else "— set LUMI_IMAGE=on"
            self.notify(f"Vision is off {where} to share images.", severity="warning", timeout=3)
            return
        parts = text[len("/image"):].strip().split(None, 1)
        path = parts[0].strip() if parts else ""
        message = parts[1].strip() if len(parts) > 1 else "Подивись, будь ласка, на це зображення."
        p = Path(path).expanduser()
        if media_type_for(p) is None:
            self.notify("Not an image (png/jpg/gif/webp).", severity="warning", timeout=3)
            return
        if not p.is_file():
            self.notify(f"No such file: {path}", severity="warning", timeout=3)
            return
        try:
            block = image_block(p)
        except OSError as exc:
            self.notify(f"Couldn't read the image: {exc}", severity="warning", timeout=3)
            return
        self._last_activity = self._core.clock()
        await self._run_turn(message, images=[block], mirror_input=True, display_text=f"🖼 {path} — {message}")

    async def _reply_streamed(self, text: str, images: list[dict] | None,
                              register: str | None = None):
        """v1.4: run the turn with streaming — the reply grows **in place inside the conversation**. A
        message widget (label + body) is mounted into ``#history`` at turn start; deltas grow its body
        (marshalled from the reply thread to the UI thread via ``call_from_thread``); reasoning routes to
        the Thinking box. The **same** widget is finalized as the reply in :meth:`_finalize_streamed_reply`
        — one message, appearing once, no separate box and no re-commit."""
        self._stream_buf = ""
        self._stream_think_buf = ""
        self._stream_label = Static(Text(f"{LILI_LABEL}:", style=f"bold {LILI_COLOR}"))
        # The body streams in the DEFAULT text color — matching the final Markdown render — so it doesn't
        # flip color when the stream finalizes (only the label carries the speaker color).
        self._stream_body = Static(Text(""))
        self._mount_lines(self._stream_label, self._stream_body)
        show_think = getattr(self._core, "think_show", "debug") != "off"

        speak = self._voice_pipeline if register == "voice" else None  # v1.6.2: she also SPEAKS it

        def _on_delta(chunk: str) -> None:
            if speak is not None:
                speak.feed_delta(chunk)  # lock-protected — safe from the reply thread
                stage = self._voice_stage  # LUMI-206: the turn's second stamp — the first delta
                if stage is not None and stage.get("llm_ts") is None:
                    stage["llm_ts"] = time.monotonic()
            self.call_from_thread(self._grow_stream_reply, chunk)

        def _on_think(chunk: str) -> None:
            if show_think:
                self.call_from_thread(self._grow_stream_think, chunk)

        return await asyncio.to_thread(
            self._core.reply, text, self._session, images=images,
            on_delta=_on_delta, on_think_delta=_on_think, register=register,
        )

    def _grow_stream_reply(self, chunk: str) -> None:
        """Append a streamed prose delta to the in-flow reply body (UI thread; via call_from_thread)."""
        self._stream_buf += chunk
        if self._stream_body is not None:
            self._stream_body.update(Text(self._stream_buf))  # default color; matches the final Markdown body
            self._scroll_history_end()

    def _grow_stream_think(self, chunk: str) -> None:
        """Append a streamed reasoning delta to the Thinking box (replaced by the final at completion)."""
        self._stream_think_buf += chunk
        box = self.query_one("#thinking", RichLog)
        box.clear()
        box.write(Text(self._stream_think_buf, style=f"italic {THINKING_COLOR}"))

    def _finalize_streamed_reply(self, state: EmotionState) -> None:
        """Turn the mounted streaming widget INTO the final reply — emoji label + Markdown body — and
        record it in the transcript. The same widget that grew stays; there is no second copy."""
        emoji = self._emoji.glyph(state)
        if self._stream_label is not None:
            self._stream_label.update(Text(f"{LILI_LABEL} {emoji}:", style=f"bold {LILI_COLOR}"))
        if self._stream_body is not None:
            self._stream_body.update(Markdown(state.reply))
        self.transcript.append(f"{LILI_LABEL} {emoji}: {state.reply}")
        self._stream_label = self._stream_body = None
        self._stream_buf = ""
        self._scroll_history_end()

    def _discard_streamed_reply(self) -> None:
        """Remove the (unfinished) streamed reply widget when the turn failed before finalizing."""
        for w in (self._stream_label, self._stream_body):
            if w is not None:
                w.remove()
        self._stream_label = self._stream_body = None
        self._stream_buf = ""

    async def _run_turn(
        self, text: str, *, hidden: bool = False, mirror_input: bool = False,
        images: list[dict] | None = None, display_text: str | None = None,
        already_shown: bool = False, register: str | None = None,
    ) -> None:
        """Run one model turn. A ``hidden`` turn (the idle nudge) suppresses the user
        line entirely — only Лілі's reply is shown — so she appears to speak first.
        ``mirror_input`` (keyboard turns only) also sends your typed line to Telegram.
        ``images`` (v0.22) attaches shared image blocks to the turn; ``display_text`` overrides the
        shown user line (e.g. an image marker). ``already_shown`` (v1.2 queued line) skips the user
        row — it was echoed on submit — while still mirroring to Telegram."""
        self._set_busy(True)
        if not hidden and not already_shown:
            self._say(USER_LABEL, display_text or text, USER_COLOR)
            if mirror_input and self._bridge:  # v0.13: your keyboard line → Telegram (not echoed inbox lines)
                mirror_user(self._outbox_path, text)
            if self._sound_on:
                self._sound.send()  # your message went out (never on a hidden nudge)
        self._render_status(busy=STATUS_BUSY)  # live tech status: working, not frozen
        # v1.2: with the buffer on, return focus to the input AFTER the user-row render (writing to
        # the history log can steal it) so you can type through the model wait below.
        if self._input_buffer:
            self.query_one("#prompt", ChatInput).focus()
        streamed = getattr(self._core, "stream_enabled", False) and not hidden
        try:
            assert self._session is not None
            # v5.1 (LUMI-340): an in-process turn's records say what started it — your turn from the terminal, or
            # her own spoken line (a hidden turn: the scheduled row that graduated it, else the idle nudge or
            # think) — or your line from the inbox, already shown (_drain_inbox names it). A remote turn's are set by
            # the server.
            now = usage_origin.current()
            with (usage_origin.usage_origin(now.origin or usage_origin.ORIGIN_IDLE, now.channel) if hidden
                  else usage_origin.usage_origin(usage_origin.ORIGIN_TURN, usage_origin.CHANNEL_TUI)):
                if streamed:
                    # v1.4: grows in place in the chat flow (+ v1.6.2: voice turns feed the speech pipeline)
                    state = await self._reply_streamed(text, images, register=register)
                else:
                    state = await asyncio.to_thread(self._core.reply, text, self._session, images=images,
                                                    register=register)
            if register == "voice" and self._voice_pipeline is not None and not streamed:
                self._voice_pipeline.feed_delta(state.reply)  # blocking turn — queue the whole reply
            self._connected = True
            self._last_reply = state.reply
            # Route the validated state through the renderer (logs the field) — the
            # status line then shows her current emotion + intensity.
            self._renderer.session_id = self._session.id
            self._renderer.turn = self._core.totals.turns
            self._renderer.render(state)
            compacted = getattr(self._core, "last_compaction", 0)
            if compacted:
                note = f"Compacted {compacted} earlier messages into a running summary."
                self._emit(note, Text(note, style=SYSTEM_COLOR))
            # Лілі's reasoning goes to the Thinking box only (not the chat);
            # the box shows just this turn's thinking, or clears if there was none.
            self._render_thinking(getattr(self._core, "last_thinking", None))
            if streamed and self._stream_body is not None:
                # The streamed reply widget is already in the flow — put any tool trace above it, then
                # finalize the SAME widget as the reply (emoji label + Markdown). No second copy.
                self._show_tool_trace(before=self._stream_label)
                self._finalize_streamed_reply(state)
            else:
                self._show_tool_trace()  # v0.19: the file tools she used this turn (dim, above the reply)
                # Her emotion shows as an emoji next to her name (v0.5), e.g. "Лілі 😄✨:".
                self._say_markdown(f"{LILI_LABEL} {self._emoji.glyph(state)}", state.reply, LILI_COLOR)
            # Mirror to the outbox for Telegram / the OLD local voicer daemon — but NOT a voice-mode
            # turn: the v1.6.2 SpeechPipeline already spoke it live, so mirroring would double-speak
            # (the outbox voicer would replay the same reply a second time via a separate synth).
            if (self._bridge or self._voice) and register != "voice":
                mirror_reply(self._outbox_path, state, getattr(self._core, "last_speech", None))
            if not hidden and self._sound_on:
                self._sound.receive()  # her reply arrived (suppressed for the idle nudge)
        except Exception as exc:  # noqa: BLE001 — never crash the loop on a model error
            # Log the REAL cause behind the generic line (→ .lumi/lumi.log) — usually an LLMError
            # (rate-limit/overload after retries). Without this the failure is silent and undiagnosable.
            _log.exception("reply failed (%s) — surfacing the unavailable line", type(exc).__name__)
            if streamed:
                self._discard_streamed_reply()  # drop the empty in-flow reply widget
            self._render_thinking(None)  # the failed turn has no thinking
            self._connected = False
            if isinstance(exc, (ServerUnavailable, ServerBusy)):  # v2.2 client mode: say what's wrong
                self._emit_server_error(exc)
            else:
                line = f"{ERROR_LINE}  ({type(exc).__name__})"  # a short hint; full traceback is in the log
                self._emit(line, Text(line, style=f"bold {ERROR_COLOR}"))
        finally:
            # Always closes the turn's speech pipeline — success OR error. A barge-in mutes the
            # pipeline for the REST of this turn (voice/stream_tts.SpeechPipeline.interrupt); only
            # finish_turn() lifts that mute for the next one. Skipping this on the error path left
            # every later voice reply silently un-queued after the first interruption (live bug).
            if register == "voice" and self._voice_pipeline is not None:
                self._voice_pipeline.finish_turn()
            self._set_busy(False)  # unlock + refocus the input — your turn again
            self._render_status()
            self._render_stats()
            self._drain_input_queue()  # v1.2: answer the next queued line (one turn each, FIFO)

    def _trim_logs(self) -> None:
        """Trim the state-dir logs to LOG_RETENTION_DAYS, off the UI thread (best-effort)."""
        from core.logtrim import LOG_RETENTION_DAYS, trim_lumi_logs
        self.run_worker(
            asyncio.to_thread(trim_lumi_logs, self._log_state_dir, LOG_RETENTION_DAYS),
            exclusive=False,
        )

    def _keep_input_live(self) -> None:
        """v1.2: while a turn is in flight (buffer on), keep the input **focused and repainting** —
        a busy reply thread contends for the main thread, so without a nudge a real terminal may not
        flush the typed characters. Re-focus if focus was stolen; force a repaint each tick. A no-op
        when idle (nothing running to starve the render)."""
        if not self._busy:
            return
        try:
            prompt = self.query_one("#prompt", ChatInput)
        except NoMatches:
            return
        if not prompt.has_focus:
            prompt.focus()
        prompt.refresh()

    def _drain_input_queue(self) -> None:
        """v1.2 (LUMI-182): kick off the drain — answer the queued lines one turn per message, in
        order, **never merged**. A single guarded loop handles both a chat line (its own `_run_turn`)
        and a queued command (no turn) uniformly, so the chain never stalls on a command. Off /
        empty / already draining → a no-op (a nested call from `_run_turn`'s finally is absorbed)."""
        if not self._input_buffer or self._draining or not self._input_queue:
            return
        self.run_worker(self._drain_loop(), exclusive=False)

    async def _drain_loop(self) -> None:
        """Pop and run each queued line to completion, in FIFO order, until the queue empties. Each
        line routes through `_handle_input_line(echoed=True)` — the user row was already shown on
        submit (LUMI-181); a chat line runs a full turn (serialized by `_busy`), a command runs
        inline. A line you type mid-drain is enqueued to the back and picked up here."""
        self._draining = True
        try:
            while self._input_buffer and self._input_queue and not self._busy:
                text = self._input_queue.popleft()
                await self._handle_input_line(text, echoed=True)
        finally:
            self._draining = False

    def _maybe_nudge(self) -> None:
        """Idle-timer tick: after a long silence, run a hidden nudge so Лілі speaks first.

        Off by default; gated on enablement, not-busy, an open session, and quiet
        hours; rate-limited to one nudge per idle gap (resets the activity stamp).
        """
        if (not self._nudge_enabled or self._busy or self._input_queue
                or self._session is None or not self._nudges):
            return
        now = self._core.clock()
        # Due on the later of real-input idle AND the nudge's own last fire — never writes
        # _last_activity, so the think can't starve it (and vice-versa).
        if not proactive_due(self._last_activity, self._last_nudge_ts, now,
                             self._idle_seconds, self._quiet_hours):
            return
        self._last_nudge_ts = now
        self._nudge_idx = pick_nudge_index(len(self._nudges), self._nudge_idx)
        opener = self._nudges[self._nudge_idx]
        self.run_worker(self._run_turn(opener, hidden=True), exclusive=False)

    def _maybe_think(self) -> None:
        """Idle-timer tick (v0.12): fire a proactive ``%think`` from her own state (B), or — every
        other fire, when ``nudges.md`` has ``%``-seeds — about a seed from that menu (A). The core
        ``tick_think`` gates on the idle interval / per-session cap / quiet hours; most thoughts are
        **silent** (recorded only), a fraction **graduate to spoken** and she speaks first."""
        if self._busy or self._input_queue or self._session is None or self._think_busy:
            return
        self._think_n += 1
        kind, topic = "think", None
        if self._think_seeds and self._think_n % 2 == 0:  # A: seed from the menu, alternating
            self._seed_idx = pick_nudge_index(len(self._think_seeds), self._seed_idx)
            parsed = parse_directive(self._think_seeds[self._seed_idx])
            if parsed is not None:
                kind, topic = parsed.name, parsed.topic
        self.run_worker(self._think_tick(kind, topic, self._think_n), exclusive=False)

    async def _think_tick(self, kind: str, topic: str | None, seed_n: int) -> None:
        """Run one proactive think off-thread; deliver it aloud only if it graduated to spoken."""
        self._think_busy = True
        try:
            now = self._core.clock()
            # Gate (inside tick_think) on the later of: real-input idle AND the think's own last
            # fire — so the think paces on its OWN interval and never touches _last_activity.
            anchor = max(self._last_activity, self._last_think_ts)
            with usage_origin.usage_origin(usage_origin.ORIGIN_IDLE):  # v5.1 (LUMI-340): the v0.12 idle think
                thought = await asyncio.to_thread(
                    self._core.tick_think, self._session, anchor, now,
                    rng_seed=seed_n, kind=kind, topic=topic,
                )
            self._render_stats()  # a think consumes tokens too — reflect its cost in the bar
            if thought is None:
                return  # not due / capped / off / nothing made — silent ones end here
            self._last_think_ts = now  # rate-limit the think only (never resets the nudge's idle)
            if thought.spoken:  # she speaks first, grounded in the thought (the hidden self-turn)
                from core.scheduler import spoken_seed

                await self._run_turn(spoken_seed(thought.text), hidden=True)
        finally:
            self._think_busy = False

    def register_tick(self, name: str, handler) -> None:
        """Register an ephemeral **code handler** on the fast tick service (v0.42 LUMI-168) — a zero-arg
        callback (no `Thought`, no model call). The seam v1.7 uses for `%update_state`; a no-op if the
        scheduler (and thus the tick service) is off."""
        if self._tick_service is not None:
            self._tick_service.register(name, handler)

    def _sched_tick(self) -> None:
        """Scheduler tick (v0.42): fire every schedule entry that's `due()` now, **in-process** via
        `run_directive`. Serialized (`_sched_busy`) so acts don't overlap on the model; skipped while a
        chat turn is busy. `due_now` stamps last-fired only for the entries it returns."""
        if (self._scheduler is None or self._busy or self._input_queue
                or self._session is None or self._sched_busy):
            return
        now = self._core.clock()
        entries = self._scheduler.due_now(now, last_input=self._last_activity)
        if entries:
            self.run_worker(self._run_scheduled(entries), exclusive=False)

    def _scheduled_text(self, entry) -> str:
        """The `%directive` text to fire for a schedule entry. A `seeds` row picks a **random** line from
        its file (a %directive menu, no immediate repeat — the migrated in-app A-menu; re-read each fire so
        edits to the file take effect live); otherwise `%{directive} {topic}`."""
        from core.scheduler import scheduled_text

        return scheduled_text(entry, self._sched_seed_idx, authored=self._authored)

    async def _run_scheduled(self, entries: list) -> None:
        """Run scheduled directives one at a time off-thread through the `%`-router. A directive records
        a `Thought` silently; an outward one (`%share`, a pushing `%brief`) reaches the outbox via its own
        tool. Placeholders in the topic resolve at fire time inside `run_directive`→`resolve`."""
        from core.scheduler import (  # loads only when the scheduler is on
            is_loud,
            speaks,
            spoken_seed,
        )

        self._sched_busy = True
        try:
            for entry in entries:
                if self._session is None:
                    break
                text = self._scheduled_text(entry)
                if not text:  # a seeds row whose file is empty/missing → nothing to fire
                    continue
                fired = parse_directive(text)  # the actual %name (from the picked seed, for a seeds row)
                fired_name = fired.name if fired else entry.directive
                # v0.42: surface the running scheduled act, same as a typed %directive (v0.33) — the
                # status line shows it, and a gated chat-log meta line (`✦ Лілі …`, LUMI_THOUGHT_SURFACE)
                # marks each fire in the transcript.
                self._render_status(busy=thought_status_label(fired_name))
                if self._thought_surface:
                    line = thought_meta_line(fired_name)
                    self._emit(line, Text(line, style=THINKING_COLOR))
                # An idle-muse (%think/%wonder) graduates a FRACTION of its loud fires to a spoken turn —
                # she speaks first (subsuming the v0.4 nudge). A genuine ~ratio random draw per fire (a
                # monotonic seed used to make the first ~20 all graduate — the every-15-min flood). v5.5.3: drawn
                # before the thought is made, so its record says it was spoken.
                spoken = speaks(entry, fired, lambda: random.randint(0, 99), self._thoughts_spoken_ratio)
                try:
                    # v5.1 (LUMI-340): the scheduled row is its calls' origin (its name, else its directive)
                    with usage_origin.usage_origin(usage_origin.schedule(entry.name or entry.directive)):
                        outcome = await asyncio.to_thread(self._core.run_directive, text, self._session, spoken=spoken)
                except Exception:  # noqa: BLE001 — a scheduled act must never crash the UI
                    _log.exception("scheduled directive failed: %s", fired_name)
                    continue
                if not (outcome.is_directive and outcome.thought is not None):
                    continue
                # v0.42: a scheduled muse surfaces only when it's "loud" — the row asks (`show = true`)
                # or the fired seed is open (a `%name!` line). A silent row (show=false, no `!`) is
                # recorded only (→ /thoughts + her next reply), never shown, never spoken.
                loud = is_loud(entry, outcome.mode)
                if spoken and self._session is not None:
                    with usage_origin.usage_origin(usage_origin.schedule(entry.name or entry.directive)):
                        await self._run_turn(spoken_seed(outcome.thought.text), hidden=True)
                # otherwise, if loud, show the 💭 line (the same a typed %catchup! shows)
                elif loud:
                    body = f"💭 {outcome.thought.text}"
                    self._emit(body, Markdown(body))
                    # v0.42: also deliver a shown thought to Telegram/voicer (LUMI_SCHED_SHOW_TO_OUTBOX) —
                    # a graduated thought already rides _run_turn → outbox; this covers the 💭 (non-spoken) ones.
                    if self._sched_show_to_outbox and self._outbox_path is not None:
                        mirror_thought(self._outbox_path, outcome.thought.text, outcome.thought.emotion,
                                       speech=getattr(self._core, "last_speech", None))
            self._render_stats()  # scheduled acts consume tokens too — reflect their cost
        finally:
            self._sched_busy = False
            self._render_status()  # clear the busy label back to the ready state

    def _poll_inbox(self) -> None:
        """Inbox tick (v0.13/v0.26): drain the `inbox` FIFO (Telegram → file, or dictation → file) on idle
        and run each line as a turn. Gated on bridge **or** dictation, not-busy, a session, no overlap."""
        if (not (self._bridge or self._dictation) or self._busy or self._input_queue
                or self._session is None or self._inbox_busy):
            return
        self.run_worker(self._drain_inbox(), exclusive=False)

    async def _drain_inbox(self) -> None:
        """Run each unread `inbox` line as a turn (shown tagged by source), advancing the pointer.

        A ``source="voice"`` record is a v0.26 dictated line (shown as **your** line); anything else is a
        v0.13 Telegram line. Either way the core runs it identically to a typed turn — it can't tell them
        apart (``source`` is reference only).
        """
        self._inbox_busy = True
        try:
            for rec in drain_inbox_records(self._inbox_path, self._inbox_pos):
                text = rec["text"]
                if rec.get("source") == "voice":
                    self._say(VOICE_LABEL, text, VOICE_COLOR)  # your dictated line
                else:
                    self._say(TELEGRAM_LABEL, text, TELEGRAM_COLOR)  # an incoming Telegram line
                self._last_activity = self._core.clock()  # a dictated / Telegram line is real activity
                channel = usage_origin.CHANNEL_TUI if rec.get("source") == "voice" else usage_origin.CHANNEL_TELEGRAM
                with usage_origin.usage_origin(usage_origin.ORIGIN_TURN, channel):  # your words, never her own seed
                    await self._run_turn(text, hidden=True)  # reply (the line was already shown)
        finally:
            self._inbox_busy = False

    # --- memory commands -------------------------------------------------



    # --- v1.6.2 (LUMI-202) voice mode: /mode-set + the in-TUI live loop ---------------------------

    async def _mode_set_command(self, text: str) -> None:
        """`/mode-set` shows the mode; `/mode-set voice` starts the live loop; `/mode-set text`
        stops it. Voice is additive — the keyboard and every slash command keep working."""
        arg = text[len("/mode-set"):].strip().lower()
        if not arg:
            body = (f"**Mode:** {self._mode} — `/mode-set text | voice` "
                    "(voice: the mic → Deepgram → Lili → ElevenLabs; headphones required)")
            self._emit(body, Markdown(body))
            return
        if arg == "voice" and self._remote:  # v2.2: the live voice loop needs the in-process core
            self._emit_not_yet("voice mode")
            return
        if arg not in ("text", "voice"):
            msg = "Unknown mode — `/mode-set text | voice`."
            self._emit(msg, Text(msg, style="yellow"))
            return
        if arg == self._mode:
            self._emit(f"Already in {arg} mode.", Text(f"Already in {arg} mode.", style="yellow"))
            return
        if arg == "voice":
            await self._start_voice_mode()
        else:
            await self._stop_voice_mode("Mode: text ✓")

    async def _start_voice_mode(self) -> None:
        """Bring the live loop up; ANY failure prints a readable line and stays in text mode."""
        if self._mode == "voice":
            return
        cfg = self._app_cfg
        missing = [name for name, val in (("DEEPGRAM_API_KEY", cfg.deepgram_api_key),
                                          ("ELEVENLABS_API_KEY", cfg.elevenlabs_api_key),
                                          ("LUMI_VOICE_ID", cfg.voice_id)) if not val]
        if missing:
            msg = f"Voice mode needs {', '.join(missing)} — staying in text mode."
            self._emit(msg, Text(msg, style="yellow"))
            return
        try:
            from voice.dictator import resolve_input_device, resolve_output_device
            from voice.live import VoiceLoop, open_audio
            from voice.stream_stt import DeepgramStream, build_deepgram_url
            from voice.stream_tts import ElevenLabsStreamTTS, SpeechPipeline

            url = build_deepgram_url(model=cfg.stt_model or "nova-3", lang=cfg.stt_lang,
                                     endpoint_ms=cfg.voice_endpoint_ms)
            self._voice_stream = await DeepgramStream(cfg.deepgram_api_key, url=url).open()
            tts = ElevenLabsStreamTTS(cfg.elevenlabs_api_key, cfg.voice_id, cfg.voice_model)

            def _current_emotion() -> str | None:
                # LUMI-204: her LAST validated emotion colors the delivery (the new turn's state
                # takes over the moment it validates — natural continuity while she's generating).
                state = getattr(self._core, "last_emotion", None)
                return state.emotion.value if state is not None else None

            self._voice_pipeline = SpeechPipeline(
                tts, first_clause_words=cfg.voice_first_clause_words,  # LUMI-203: earlier first audio
                emotion_supplier=_current_emotion,                     # LUMI-204: emotion in the voice
                # LUMI-206: the first audio chunk after mark_turn() completes the stage line
                # (called from the synth thread → marshal to the UI thread).
                on_first_audio=lambda ts: self.call_from_thread(self._note_voice_stages, ts),
            )
            self._voice_loop = VoiceLoop(
                stream=self._voice_stream, pipeline=self._voice_pipeline,
                on_utterance=lambda t: self.run_worker(self._voice_turn(t), exclusive=False),
                on_note=lambda line: self.call_later(self._emit, line, Text(line, style="dim")),
            )
            import sounddevice as sd  # lazy — the realtime extra; ImportError degrades below

            devices = list(sd.query_devices())
            mic_dev = resolve_input_device(cfg.stt_device, devices)
            out_dev = resolve_output_device(cfg.voice_out_device, devices)
            mic, spk = open_audio(asyncio.get_running_loop(), self._voice_stream,
                                  self._voice_pipeline, mic_device=mic_dev, out_device=out_dev,
                                  voice_loop=self._voice_loop)  # LUMI-206: the endpoint stamp
            mic.start()
            spk.start()
            self._voice_audio = (mic, spk)
            self._voice_workers = [
                self.run_worker(self._voice_pump(), exclusive=False),
                self.run_worker(self._voice_synth(), exclusive=False),
            ]
        except Exception as exc:  # noqa: BLE001 — no key/dep/device/WS → text mode, never a dead TUI
            _log.exception("voice mode failed to start (%s)", type(exc).__name__)
            await self._stop_voice_mode(f"Voice mode didn't start ({type(exc).__name__}) — text mode.")
            return
        self._mode = "voice"
        msg = "Mode: voice ✓ — speak (headphones!); /mode-set text — back to text."
        self._emit(msg, Markdown(msg))
        self._render_status()

    async def _stop_voice_mode(self, note: str | None = None) -> None:
        """Tear the loop down (idempotent) and fall back to text; ``note`` is the shown reason."""
        for worker in self._voice_workers:
            worker.cancel()
        self._voice_workers = []
        if self._voice_audio is not None:
            for dev in self._voice_audio:
                try:
                    dev.stop()
                    dev.close()
                except Exception:  # noqa: BLE001 — a half-open device must not block the fallback
                    pass
            self._voice_audio = None
        if self._voice_pipeline is not None:
            self._voice_pipeline.interrupt()  # silence anything still buffered
        if self._voice_stream is not None:
            try:
                await self._voice_stream.close()
            except Exception:  # noqa: BLE001
                pass
            self._voice_stream = None
        self._voice_loop = None
        self._voice_pipeline = None
        self._mode = "text"
        if note:
            self._emit(note, Text(note, style="yellow"))
        self._render_status()

    async def _voice_pump(self) -> None:
        """The Deepgram event pump with self-healing (LUMI-205): a dropped/closed socket reconnects
        with backoff up to LUMI_VOICE_RECONNECT times; only an exhausted outage degrades to text."""
        try:
            await self._voice_loop.pump_events_resilient(reconnect=self._app_cfg.voice_reconnect)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — unexpected (the resilient pump absorbs drops)
            _log.exception("voice pump dropped (%s)", type(exc).__name__)
            await self._stop_voice_mode(f"The voice link dropped ({type(exc).__name__}) — text mode.")
        else:  # the retries exhausted — the same graceful fallback as before
            await self._stop_voice_mode("The voice link closed — text mode.")

    async def _voice_synth(self) -> None:
        """The sentence → ElevenLabs pump (blocking reads in a thread; cancelled on stop)."""
        try:
            await self._voice_loop.synth_pump()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — TTS failures degrade the sound, never the TUI
            _log.exception("voice synth pump dropped (%s)", type(exc).__name__)

    async def _voice_turn(self, text: str) -> None:
        """One committed utterance → exactly ONE Core turn on the talking register. Serialized on
        the same single-turn mutex as every other input path (a spoken line while she is busy
        waits its turn — the barge-in already silenced the audio)."""
        waited = 0.0
        while self._busy and waited < 60.0:
            await asyncio.sleep(0.1)
            waited += 0.1
        if self._busy:  # a stuck turn — drop the utterance with a visible note, never deadlock
            self._emit("(voice: turn skipped — the previous one is still running)",
                       Text("(voice: turn skipped — the previous one is still running)", style="yellow"))
            return
        # LUMI-206: arm the stage stamps for THIS spoken turn (commit/endpoint were just recorded
        # by the VoiceLoop; llm-first lands on the first streamed delta, first-audio via mark_turn).
        commit = dict(self._voice_loop.last_commit or {}) if self._voice_loop else {}
        self._voice_stage = {"commit": commit.get("ts"), "endpoint_s": commit.get("endpoint_s"),
                             "llm_ts": None}
        if self._voice_pipeline is not None:
            self._voice_pipeline.mark_turn()
        await self._run_turn(text, register="voice")

    def _note_voice_stages(self, audio_ts: float) -> None:
        """LUMI-206 — one dim line per spoken turn: where its time went. Called (marshalled to the
        UI thread) when the turn's first audio chunk reaches the speaker buffer; needs the commit
        stamp + the first-delta stamp to say anything useful — missing pieces degrade to silence,
        never an error."""
        stage = self._voice_stage
        self._voice_stage = None  # one line per turn
        if not stage or stage.get("commit") is None or stage.get("llm_ts") is None:
            return
        llm_s = max(0.0, stage["llm_ts"] - stage["commit"])
        tts_s = max(0.0, audio_ts - stage["llm_ts"])
        total_s = max(0.0, audio_ts - stage["commit"])
        endpoint = stage.get("endpoint_s")
        record = {"endpoint_s": endpoint, "llm_s": llm_s, "tts_s": tts_s, "total_s": total_s}
        self._voice_stages.append(record)  # the /latency voice section aggregates these
        endpoint_part = f"endpoint {endpoint:.1f}s · " if endpoint is not None else ""
        line = f"voice: {endpoint_part}llm first {llm_s:.1f}s · tts first {tts_s:.1f}s = {total_s:.1f}s"
        self._emit(line, Text(line, style="dim"))



    async def _web_command(self, text: str) -> None:
        """``/web <query>`` (v0.27, aliases ``/search`` ``/w``) — fire **one** live web lookup; Лілі answers
        from it in her own voice. The sibling of ``/recall`` (reads her memory) — this reads the **web** for
        this turn, via the v0.27 ``web_lookup`` tool. Gated by ``LUMI_WEB_LOOKUP`` (+ ``GEMINI_API_KEY``)."""
        if not self._feature_on("web_lookup", self._web_lookup_enabled):
            where = " on the server — set it in its .env" if self._remote else ""
            self.notify(f"Web lookup is off{where} — LUMI_WEB_LOOKUP=on (+ GEMINI_API_KEY).",
                        severity="warning", timeout=3)
            return
        query = text.split(None, 1)[1].strip() if " " in text else ""
        if not query:
            self.notify("Look up what on the web? /web <query>", severity="warning", timeout=3)
            return
        self._last_activity = self._core.clock()  # a typed command resets the idle timer
        await self._run_turn(query, mirror_input=True)  # a normal turn — she looks it up + answers


    # --- session + prompt commands --------------------------------------
    async def _process_current_session(self) -> None:
        """End + summarize the active session (writes its summary + facts).

        Best-effort and run off the UI thread so it never blocks; shared by the
        `/new` command and quit. Shows the technical "saving" status while it runs.
        """
        if self._session is None:
            return
        self._render_status(busy="saving session…")
        try:
            await asyncio.to_thread(self._core.end_session, self._session)
        except Exception:  # noqa: BLE001 — never block on housekeeping
            pass

    async def _new_session(self) -> None:
        """Start a fresh session — `/new`. The previous session is summarized first."""
        self._busy = True
        try:
            await self._process_current_session()
            self._session = self._core.start_session()
            # Fresh session → fresh screen (memory is kept in the store).
            self.query_one("#history", VerticalScroll).remove_children()
            self._render_thinking(None)  # clear the Thinking box too
            self.transcript.clear()
            self._last_reply = None
            line = "── new session (previous saved) ──"
            self._emit(line, Text(line, style=f"bold {SYSTEM_COLOR}"))
            self._render_status()
            self._render_stats()
            if not self._remote:  # v2.2: the server re-snapshots on its own new session
                await self._refresh_world()  # re-snapshot ambient context for the new session
        finally:
            self._busy = False


    async def _apply_command_result(self, line: str, result: CommandResult) -> None:
        """Act on a command-layer result (v2.2): confirm first, run it as a turn, or show it."""
        if result.confirm is not None:  # e.g. /forget — nothing happened yet; ask, then re-run confirmed

            def _on_confirm(confirmed: bool | None) -> None:
                if confirmed:
                    try:
                        done = self._layer(line, confirmed=True)
                    except LLMError as exc:  # v2.2 client mode
                        self._emit_server_error(exc)
                        return
                    if done is not None:
                        self._show_command_result(done)
                else:
                    self._emit(CANCELLED_LINE, Text(CANCELLED_LINE, style=SYSTEM_COLOR))

            self.push_screen(ConfirmScreen(result.confirm), _on_confirm)
            return
        if result.turn is not None:  # e.g. /journal write — a request to her, run as a normal turn
            self._last_activity = self._core.clock()
            await self._run_turn(result.turn, mirror_input=True)
            return
        name = line.strip().split(" ", 1)[0]
        if name == "/latency" and result.kind == "meta":
            # the spoken turns' local stages; v2.6: in client mode, the client↔server time too
            local = [s for s in (self._voice_latency_line(), self._network_latency_line()) if s]
            if local:
                result = replace(result, text="\n".join([result.text, *local]))
        self._show_command_result(result)
        if name in ("/style", "/model", "/model-set"):
            self._render_status()  # the status bar shows the style / model / profile

    def _layer(self, line: str, *, confirmed: bool = False) -> CommandResult | None:
        """The command layer — in-process, or the server's (v2.2 client mode)."""
        if self._remote:
            return self._core.command(line, confirmed=confirmed)
        return run_command(self._core, self._session, line, confirmed=confirmed)

    def _post_server_event(self, event: str, data: dict) -> None:
        """The push listener's callback (its own thread) → a message for the UI thread. Never blocks;
        a push arriving while the app shuts down is dropped."""
        try:
            self.post_message(ServerEvent(event, data))
        except RuntimeError:  # the loop is already closed
            pass

    def on_server_event(self, message: ServerEvent) -> None:
        """v2.4: apply one push — the status line lives on ``state``; a surfaced thought shows as ``💭``
        (the same line an in-process open thought gets); the push channel's outage is said once. A push
        landing while the app shuts down is dropped (its widgets may already be gone)."""
        if not self.is_running:
            return
        try:
            self._apply_server_event(message.event, message.data)
        except NoMatches:  # torn down under us
            pass

    def _apply_server_event(self, event: str, data: dict) -> None:
        replayed = bool(data.get("replay"))  # v2.5: what happened while this window was away
        if replayed and not self._replaying:
            self._emit(REPLAY_NOTE, Text(REPLAY_NOTE, style=THINKING_COLOR))
        self._replaying = replayed
        if event == "state":
            if not self._busy:  # mid-turn the status shows the busy state; the turn's end re-renders it
                self._render_status()
            self._render_stats()
        elif event == "thought" and data.get("text"):
            body = f"💭 {data['text']}"
            self._emit(body, Markdown(body))
        elif event == "message" and data.get("text"):
            self._show_pushed_message(data)
        elif event == "_offline":
            self._connected = False
            self._emit(PUSHES_LOST, Text(PUSHES_LOST, style=SYSTEM_COLOR))
            self._render_status()
        elif event == "_online":
            self._connected = True
            self._emit(PUSHES_BACK, Text(PUSHES_BACK, style=SYSTEM_COLOR))
            self._render_status()
        elif event == "_auth":  # v2.6: the token was rejected — the listener stopped, no retries
            self._connected = False
            line = f"⚠ {data.get('detail') or 'the server rejected the token'} — no pushes until a restart"
            self._emit(line, Text(line, style=SYSTEM_COLOR))
            self._render_status()

    def _show_pushed_message(self, data: dict) -> None:
        """A conversation line the server produced (v2.5) — drawn as in-process: a Telegram or dictated line,
        your line from another window, her reply with the emotion emoji. (Own lines never arrive here.)"""
        text, source = data["text"], data.get("source")
        if data.get("role") == "user":
            if source == "telegram":
                self._say(TELEGRAM_LABEL, text, TELEGRAM_COLOR)
            elif source == "voice":
                self._say(VOICE_LABEL, text, VOICE_COLOR)
            else:
                self._say(USER_LABEL, text, USER_COLOR)
            return
        try:
            emotion = Emotion(data.get("emotion") or "calm")
        except ValueError:
            emotion = Emotion("calm")
        state = EmotionState(reply=text, emotion=emotion, intensity=float(data.get("intensity") or 0.5))
        self._say_markdown(f"{LILI_LABEL} {self._emoji.glyph(state)}", text, LILI_COLOR)

    def _emit_server_error(self, exc: Exception) -> None:
        """A client-mode server problem as one readable line (v2.2)."""
        self._connected = isinstance(exc, ServerBusy)  # busy is still connected; down/rejected is not
        line = f"⚠ {exc}"
        self._emit(line, Text(line, style=f"bold {ERROR_COLOR}"))
        self._render_status()

    def _emit_not_yet(self, feature: str) -> None:
        """A feature the v2.2 server doesn't host yet — said plainly, never a crash."""
        line = f"{feature}: {NOT_YET} (LUMI_SERVER=off runs the full in-process Lili)"
        self._emit(line, Text(line, style=SYSTEM_COLOR))

    def _announce_not_yet(self) -> None:
        self._emit_not_yet(", ".join(self._not_yet))

    def _show_command_result(self, result: CommandResult) -> None:
        """Show a result in the look its kind always had in the TUI (toast → a transient notice)."""
        if result.kind == "toast":
            self.notify(result.text, severity="warning", timeout=3)
            return
        self._emit(result.text, command_renderable(result))

    def _feature_on(self, name: str, local: bool) -> bool:
        """v2.6: in client mode a feature is on when the SERVER has it (its snapshot), not this client's .env —
        the server may be another machine; in-process the local flag decides, as before."""
        return bool(self._core.features.get(name)) if self._remote else local

    def _network_latency_line(self) -> str | None:
        """v2.6: the client↔server time for `/latency` in client mode — this window's wall time minus the
        server's own, per turn — or None (in-process, or before the first turn)."""
        if not self._remote:
            return None
        s = self._core.network_summary()
        if not s:
            return None
        return f"NETWORK client↔server: last {s['last']} ms · median {s['median']} ms /{s['n']} turns"

    def _voice_latency_line(self) -> str | None:
        """The spoken turns' median stages for `/latency` (v1.6.3 LUMI-206) — TUI-local, or None."""
        if not self._voice_stages:
            return None
        import statistics as _st

        def _vmed(key: str) -> float:
            vals = [r[key] for r in self._voice_stages if r.get(key) is not None]
            return _st.median(vals) if vals else 0.0

        return (
            f"voice /{len(self._voice_stages)} turns: endpoint {_vmed('endpoint_s'):.1f}s · "
            f"llm first {_vmed('llm_s'):.1f}s · tts first {_vmed('tts_s'):.1f}s  =  "
            f"{_vmed('total_s'):.1f}s"
        )

    def _last_tokens_line(self) -> str | None:
        """The last turn's token usage — in/out + cache + latency, or None (the command layer's format)."""
        return tokens_line(self._core.last_stats)



    # --- clipboard actions ----------------------------------------------
    def _copy(self, text: str) -> None:
        """Copy to the system clipboard — via pbcopy on macOS (reliable) and
        OSC-52 (for remote/other terminals)."""
        pbcopy = shutil.which("pbcopy")
        if pbcopy:
            try:
                subprocess.run([pbcopy], input=text.encode("utf-8"), check=False, timeout=5)
            except Exception:  # noqa: BLE001 — fall back to OSC-52
                pass
        self.copy_to_clipboard(text)

    def action_copy_reply(self) -> None:
        """Copy Лілі's last reply to the system clipboard."""
        if not self._last_reply:
            self.notify("No Lili reply to copy yet.", severity="warning")
            return
        self._copy(self._last_reply)
        self.notify("Copied Lili's last reply.")

    def action_copy_all(self) -> None:
        """Copy the whole conversation (plain text) to the system clipboard."""
        if not self.transcript:
            self.notify("Conversation is empty.", severity="warning")
            return
        self._copy("\n".join(self.transcript))
        self.notify(f"Copied the whole conversation ({len(self.transcript)} lines).")

    def action_clear(self) -> None:
        """Clear the on-screen history. Лілі still remembers (the store is kept)."""
        self.query_one("#history", VerticalScroll).remove_children()
        self.transcript.clear()
        self._last_reply = None
        self.notify("Screen cleared. Lili still remembers — history is kept.")

    def action_toggle_mouse(self) -> None:
        """Release/recapture the mouse so the terminal can select text natively.

        While released, drag-select + your terminal's copy works on the chat;
        Textual's mouse features (scroll, click) pause until you toggle back.
        """
        self._mouse_selection = not self._mouse_selection
        driver = self._driver
        if self._mouse_selection:
            if driver is not None and hasattr(driver, "_disable_mouse_support"):
                driver._disable_mouse_support()
            self.notify("Mouse select on — drag to select & copy. Ctrl+T to toggle back.")
        else:
            if driver is not None and hasattr(driver, "_enable_mouse_support"):
                driver._enable_mouse_support()
            self.notify("Mouse select off (normal mode).")
