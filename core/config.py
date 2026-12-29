"""Configuration and secrets.

Config is explicit and switchable (ARCHITECTURE §Configuration and secrets):
the active model id, the canon path, and the memory window live here, never
hardcoded in the core. v2.9: an instance's settings live in ``settings.yaml`` and
its secrets in ``secrets.yaml`` (``0600``), described by one schema
(``core/settings.py``); the process environment still wins, ``.env`` is a
deprecated layer for one release — never committed, never in code.

v0.1 has one backend — Anthropic Claude Haiku. More models become switchable
in v0.9 behind the same ``LLMClient`` seam, so ``provider`` is reserved here.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from core.closeness import ClosenessTuning
from core.embedder import DEFAULT_LOCAL_MODEL
from core.memory import (
    DAY_DAYS,
    MAX_DAY_ROWS,
    MAX_WEEK_ROWS,
    RECENT_SUMMARIES,
    SESSION_DAYS,
    SESSION_FORMAT_DEFAULT,
    SESSION_FORMATS,
    WEEK_DAYS,
)
from core.thoughts import (
    THOUGHT_MAX_CHARS,
    THOUGHTS_CAP,
    THOUGHTS_INTERVAL_S,
    THOUGHTS_MAX_LINES,
    THOUGHTS_SPOKEN_RATIO,
    THOUGHTS_WINDOW_H,
)
from core.worldcontext import DEFAULT_WEATHER_URL

# Repo root = the parent of this ``core/`` package.
_REPO_ROOT = Path(__file__).resolve().parent.parent

# A current Claude Haiku model id (the only model to start; more in v0.9).
DEFAULT_MODEL = "claude-haiku-4-5-20251001"

# v0.37 LUMI-148: friendly aliases for the `/model` runtime toggle — alias → (provider, model). Read
# from config (not hard-coded in the TUI/core) and overridable via LUMI_MODEL_ALIASES
# ("opus=anthropic:claude-opus-4-8,gpt-5.5=openai:gpt-5.5"). The model ids are still verified per provider.
DEFAULT_MODEL_ALIASES: dict[str, tuple[str, str]] = {
    "opus": ("anthropic", "claude-opus-4-8"),
    "sonnet": ("anthropic", "claude-sonnet-5"),
    "haiku": ("anthropic", "claude-haiku-4-5-20251001"),
    "gpt-5.5": ("openai", "gpt-5.5"),
    "gpt": ("openai", "gpt-5.5"),
    "deepseek": ("deepseek", "deepseek-chat"),
    "gemini": ("gemini", "gemini-3.1-pro-preview"),  # v0.39 — verified id (gemini-3.1-pro 404s)
}


def _parse_model_aliases(raw: str, base: dict[str, tuple[str, str]] | None = None) -> dict[str, tuple[str, str]]:
    """Parse ``LUMI_MODEL_ALIASES`` (``alias=provider:model,…``) merged onto ``base`` (default: the
    code defaults). Malformed entries are skipped (never raise); an empty value yields the base
    unchanged."""
    out = dict(DEFAULT_MODEL_ALIASES if base is None else base)
    for item in (raw or "").split(","):
        item = item.strip()
        if not item or "=" not in item:
            continue
        alias, target = item.split("=", 1)
        alias = alias.strip().lower()
        if ":" not in target:
            continue
        provider, model = target.split(":", 1)
        if alias and provider.strip() and model.strip():
            out[alias] = (provider.strip().lower(), model.strip())
    return out


# v0.41 LUMI-160: a model PROFILE — one provider-homogeneous set {reply, think, mood, housekeeping}
# switched as a whole by /model-set (the v0.40 tier vars generalized per provider). One `provider`
# field per profile is the structural homogeneity rule: cross-provider mixing is deferred (it would
# make the router pick a *client*, not just a model id).
class ModelProfile(NamedTuple):
    provider: str
    reply: str
    think: str
    mood: str
    housekeeping: str
    # v1.6.2 LUMI-199: the TALKING register — the voice-mode reply tier (fast, prose-first; the
    # chain-WS probes measured gemini-2.5-flash as the floor that holds the persona). Optional in
    # models.yaml / LUMI_MODEL_PROFILES; "" → the profile's think tier at resolution.
    voice: str = ""


# The three authored default sets — frontier reply, balanced think/mood, cheapest housekeeping,
# and the voice talking-register tier (v1.6.2).
DEFAULT_MODEL_PROFILES: dict[str, ModelProfile] = {
    "anthropic": ModelProfile("anthropic", "claude-opus-4-8", "claude-sonnet-5",
                              "claude-sonnet-5", "claude-haiku-4-5-20251001", "claude-sonnet-5"),
    "openai": ModelProfile("openai", "gpt-5.5", "gpt-5.5-mini", "gpt-5.5-mini", "gpt-5.5-nano",
                           "gpt-5.5-mini"),
    "gemini": ModelProfile("gemini", "gemini-3.1-pro-preview", "gemini-2.5-flash",
                           "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-flash"),
}


_WARNED_TOML: set[str] = set()


def _load_models_file(path: Path) -> tuple[dict[str, tuple[str, str]], dict[str, ModelProfile]]:
    """Load ``core/models.yaml`` (v0.41 LUMI-165; YAML since v2.9) — THE editable file for new model releases:
    ``aliases`` (the /model shortcuts) + ``profiles.*`` (one set per family). Both merge over the
    code defaults; a missing file or a malformed entry is skipped (never fatal — the defaults hold).
    A ``.toml`` path (the pre-v2.9 format) still parses for this one release, with a warning."""
    import tomllib

    import yaml

    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:  # missing/unreadable → the defaults hold
        return {}, {}
    try:
        if path.suffix == ".toml":
            if str(path) not in _WARNED_TOML:
                _WARNED_TOML.add(str(path))
                import logging

                logging.getLogger("lumi.config").warning(
                    "%s is TOML — deprecated since v2.9; core/models.yaml is the format now", path)
            data = tomllib.loads(text)
        else:
            data = yaml.safe_load(text) or {}
    except (ValueError, yaml.YAMLError):  # a bad file → the defaults hold, never fatal
        return {}, {}
    return _models_from_data(data if isinstance(data, dict) else {})


def _models_from_data(data: dict, base: dict[str, ModelProfile] | None = None, warnings: list[str] | None = None
                      ) -> tuple[dict[str, tuple[str, str]], dict[str, ModelProfile]]:
    """``aliases`` + ``profiles`` from a parsed models mapping. With ``base`` (v2.9, an instance's settings.yaml
    ``models:`` section), a profile's fields merge over the base profile of the same name; a new profile missing a
    field is skipped with a line in ``warnings`` (code review #11)."""
    aliases: dict[str, tuple[str, str]] = {}
    profiles: dict[str, ModelProfile] = {}
    raw_aliases = data.get("aliases", {})
    if isinstance(raw_aliases, dict):
        for name, target in raw_aliases.items():
            if isinstance(target, str) and ":" in target:
                provider, model = target.split(":", 1)
                if provider.strip() and model.strip():
                    aliases[str(name).strip().lower()] = (provider.strip().lower(), model.strip())
    raw_profiles = data.get("profiles", {})
    if isinstance(raw_profiles, dict):
        for name, block in raw_profiles.items():
            if not isinstance(block, dict):
                continue
            key = str(name).strip().lower()
            if base and key in base:  # v2.9: an instance's fields over the authored profile
                block = base[key]._asdict() | {k: v for k, v in block.items() if v is not None}
            fields = [str(block.get(k, "")).strip()
                      for k in ("provider", "reply", "think", "mood", "housekeeping")]
            if all(fields):
                voice = str(block.get("voice", "") or "").strip()  # v1.6.2: optional talking-register tier
                profiles[key] = ModelProfile(fields[0].lower(), *fields[1:], voice)
            elif warnings is not None:
                missing = [k for k, v in zip(("provider", "reply", "think", "mood", "housekeeping"), fields,
                                             strict=True) if not v]
                warnings.append(f"settings.yaml models.profiles.{key} is a new profile missing {', '.join(missing)} "
                                "— ignored (a new profile needs provider, reply, think, mood and housekeeping)")
    return aliases, profiles


def merged_models(section: dict | None, path: Path | None = None
                  ) -> tuple[dict[str, tuple[str, str]], dict[str, ModelProfile]]:
    """The aliases + profiles an instance gets before the env vars: the code defaults ← ``core/models.yaml`` ← its
    settings.yaml ``models:`` ``section`` (v2.11 — the admin panel shows them; ``load_config``'s merge order)."""
    file_aliases, file_profiles = _load_models_file(Path(path) if path else DEFAULT_MODELS_PATH)
    base = dict(DEFAULT_MODEL_PROFILES) | file_profiles
    inst_aliases, inst_profiles = _models_from_data(dict(section or {}), base=base)
    return file_aliases | inst_aliases, base | inst_profiles


def _parse_model_profiles(raw: str, base: dict[str, ModelProfile] | None = None) -> dict[str, ModelProfile]:
    """Parse ``LUMI_MODEL_PROFILES`` (``name=provider:reply,think,mood,housekeeping;…``) merged onto
    ``base`` (default: the code defaults). Entries are ``;``-separated (the tier list needs the
    comma); malformed entries are skipped (never raise); an empty value yields the base unchanged."""
    out = dict(DEFAULT_MODEL_PROFILES if base is None else base)
    for item in (raw or "").split(";"):
        item = item.strip()
        if not item or "=" not in item:
            continue
        name, target = item.split("=", 1)
        name = name.strip().lower()
        if ":" not in target:
            continue
        provider, tiers = target.split(":", 1)
        parts = [p.strip() for p in tiers.split(",")]
        # 4 parts = the v0.41 shape; an optional 5th (v1.6.2) is the voice talking-register tier.
        if name and provider.strip() and len(parts) in (4, 5) and all(parts):
            out[name] = ModelProfile(provider.strip().lower(), *parts)
    return out

# v0.41 LUMI-165: the editable model-profiles file (one [profile] block per family).
DEFAULT_MODELS_PATH = _REPO_ROOT / "core" / "models.yaml"

# Default canon path (config-referenced — never hardcoded in the core).
DEFAULT_CANON_PATH = _REPO_ROOT / "core" / "canon" / "lili.md"

# v0.38 Inner Voice: the editable three-voice think-phase instruction (replaces REASONING_DIRECTIVE
# when LUMI_INNER_VOICE is on). v1.1: the same file now carries retrospective → voices → arbiter
# (the arbiter picks the reply's intent). Config-referenced; off → the hardcoded directive.
DEFAULT_INNER_VOICE_PATH = _REPO_ROOT / "core" / "inner_voice.md"
# v2.7.1: her voice-tag palette — in her prompt only while a voice speaks her replies on a model that performs tags
DEFAULT_VOICE_TAGS_PATH = _REPO_ROOT / "core" / "voice_tags.md"

# v5.6: the Agora room's rule and her initiative there (v3.2 / v3.4) — read by the server's space
DEFAULT_AGORA_ROOM_PATH = _REPO_ROOT / "core" / "agora_room.md"
DEFAULT_AGORA_INITIATIVE_PATH = _REPO_ROOT / "core" / "agora_initiative.md"

# Answer styles (overlays); editable like the canon. Optional.
DEFAULT_STYLES_PATH = _REPO_ROOT / "core" / "styles.md"

# Idle-nudge openers (v0.4); editable. Optional.
DEFAULT_NUDGE_PATH = _REPO_ROOT / "core" / "nudges.md"
# v0.12 proactive-think seeds (%think {topic}) — separate file from the v0.4 nudge openers.
DEFAULT_THINK_SEEDS_PATH = _REPO_ROOT / "core" / "think_seeds.md"

# v2.1 the DATA ROOT — every mutable-state default below derives from it. ``LUMI_HOME`` moves it (a prod
# instance keeps her memory outside the checkout); unset → this in-repo ``.lumi``, exactly as before.
# Authored files (canon, styles, schedule.yaml, models.yaml, faces …) are CODE and stay repo-relative.
DEFAULT_DATA_ROOT = _REPO_ROOT / ".lumi"
# v2.1 the running version — the checkout's VERSION file (shown in the LUMI_ENV status badge).
DEFAULT_VERSION_PATH = _REPO_ROOT / "VERSION"


def read_version(path: Path = DEFAULT_VERSION_PATH) -> str | None:
    """The checkout's version string (stripped), or ``None`` when the file is missing/unreadable/empty."""
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


# v0.42 thought scheduler — the authored schedule + the module's own last-fired state (not a bus).
DEFAULT_SCHEDULE_PATH = _REPO_ROOT / "core" / "schedule.yaml"
DEFAULT_SCHEDULE_STATE_PATH = DEFAULT_DATA_ROOT / "schedule.state"

# Emotion→emoji map (v0.5); editable. Optional (built-in default in core/emoji.py).
DEFAULT_EMOJI_PATH = _REPO_ROOT / "core" / "emoji.md"

# Лілі's natal snapshot (v0.6 mood); editable. Empty file → mood off.
DEFAULT_NATAL_PATH = _REPO_ROOT / "core" / "natal.md"

# Лілі's authored closeness levels (v0.10); editable like styles.
DEFAULT_CLOSENESS_PATH = _REPO_ROOT / "core" / "closeness.md"

# Face image packs + theme manifest (v0.7 + v0.11 themes); the viewer renders from here.
DEFAULT_FACES_DIR = _REPO_ROOT / "viewer" / "faces"
DEFAULT_FILES_DIR = DEFAULT_DATA_ROOT / "files"  # v0.19 file-tool sandbox root (per-user subdirs)
# v0.28 journal root — a DEDICATED per-user diary store, a sibling of (and OUTSIDE) the file sandbox, so
# the raw file tools can never reach/modify it; only the journal tool writes there.
DEFAULT_JOURNAL_DIR = DEFAULT_DATA_ROOT / "journal"

# Local store file (gitignored runtime data, not source). user_id-keyed in v0.2.
DEFAULT_STORE_PATH = DEFAULT_DATA_ROOT / "store.json"

# v0.13 bridge file bus (gitignored runtime data): the TUI reads inbox, writes outbox.
DEFAULT_INBOX_PATH = DEFAULT_DATA_ROOT / "inbox.jsonl"
DEFAULT_OUTBOX_PATH = DEFAULT_DATA_ROOT / "outbox.jsonl"
# v0.26 dictation: the TUI flips this on the listen key; the dictator reads it (on/off).
DEFAULT_LISTEN_FLAG = DEFAULT_DATA_ROOT / "listen.flag"

# Rolling window: how many recent messages are kept verbatim in context. Older
# messages of the current session are folded into a running digest (compaction),
# in batches of DEFAULT_COMPACTION_BATCH — so the verbatim tail floats between
# memory_window and memory_window + batch.
DEFAULT_MEMORY_WINDOW = 40
DEFAULT_COMPACTION_BATCH = 20

# Model output cap. Extended thinking (Opus 4.8 / Sonnet 4.6) is adaptive and
# off by default; `effort` tunes its depth when on (None → the API default).
DEFAULT_MAX_TOKENS = 4096
DEFAULT_THINKING = False
DEFAULT_EFFORT: str | None = None

# Valid effort levels (Anthropic adaptive thinking). xhigh/max are Opus-tier.
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
_TRUTHY = {"1", "true", "on", "yes", "y"}


def _parse_quiet_hours(raw: str | None) -> tuple[int, int] | None:
    """Parse an ``"HH-HH"`` hour range (e.g. ``"23-7"``) → ``(start, end)``; anything else → None.

    So ``off`` / ``none`` / empty / malformed all mean "no quiet hours".
    """
    if not raw or "-" not in raw:
        return None
    try:
        a, b = (int(x) for x in raw.split("-", 1))
        return (a, b)
    except ValueError:
        return None


def _parse_probability(raw: str | None) -> float:
    """Parse a 0..1 probability. ``on``/``yes``/``true``/``y``/``1`` → 1.0; a number → clamped to
    [0, 1]; ``off`` / empty / junk → 0.0 — so the old ``on``/``off`` boolean still works."""
    if not raw:
        return 0.0
    s = raw.strip().lower()
    if s in _TRUTHY:
        return 1.0
    try:
        return max(0.0, min(1.0, float(s)))
    except ValueError:
        return 0.0


def _parse_id_list(raw: str | None) -> tuple[int, ...]:
    """Parse a comma-separated list of integer ids (e.g. the Telegram allowlist); ignore junk."""
    if not raw:
        return ()
    out: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            try:
                out.append(int(part))
            except ValueError:
                continue
    return tuple(out)


def _csv(value: str | None, default: str) -> str:
    """A comma list in canonical form (v2.9: spaces around the commas and empty items dropped — every consumer
    splits and strips anyway, so a ``.env`` and a YAML list load to the same value). Unset/blank → ``default``."""
    items = [part.strip() for part in (value or "").split(",") if part.strip()]
    return ",".join(items) if items else default


def _parse_bool(value: str | None) -> bool:
    return value is not None and value.strip().lower() in _TRUTHY


def _parse_duration_s(value: str | None) -> int | None:
    """Parse a duration into whole seconds: ``5h`` / ``30m`` / ``300s`` / a bare number (seconds).
    ``None``/blank/invalid → ``None`` (the caller falls back to its own default)."""
    if not value:
        return None
    s = value.strip().lower()
    try:
        if s.endswith("h"):
            return int(float(s[:-1]) * 3600)
        if s.endswith("m"):
            return int(float(s[:-1]) * 60)
        return int(float(s[:-1] if s.endswith("s") else s))
    except ValueError:
        return None


@dataclass(frozen=True)
class Config:
    """Resolved runtime configuration.

    ``api_key`` is read from the environment, not stored in the repo. The core
    reads it from here; only ``AnthropicClient`` ever uses it (v0.1).
    """

    provider: str = "anthropic"
    model: str = DEFAULT_MODEL
    # v0.37 LUMI-148: `/model` runtime-toggle aliases (alias → (provider, model)); from LUMI_MODEL_ALIASES.
    model_aliases: dict[str, tuple[str, str]] = field(default_factory=lambda: dict(DEFAULT_MODEL_ALIASES))
    # v0.41 LUMI-160: named per-provider tier sets for /model-set; from LUMI_MODEL_PROFILES.
    model_profiles: dict[str, ModelProfile] = field(default_factory=lambda: dict(DEFAULT_MODEL_PROFILES))
    # v0.41 LUMI-164: the profile activated at startup (LUMI_MODEL_PROFILE); "" → raw env-var mode.
    model_profile: str = ""
    # v0.40 LUMI-155: per-operation model routing — route internal ops to cheaper Claude tiers while
    # the visible reply stays on `model`. Each unset ("") → that op runs on `model` (byte-identical).
    # The tier vars name CLAUDE ids: routing applies only while the active provider is "anthropic"
    # (on a foreign engine — gpt-5.5 / gemini — every call falls back to `model`).
    model_think: str = ""         # LUMI_MODEL_THINK — the think path (kind="think")
    model_mood: str = ""          # LUMI_MODEL_MOOD — the daily mood call (kind="mood")
    model_housekeeping: str = ""  # LUMI_MODEL_HOUSEKEEPING — session-start / session-close / compaction
    model_voice: str = ""         # LUMI_MODEL_VOICE — the v1.6.2 talking register (voice-mode reply tier)
    # v0.40 LUMI-158 (Layer 2, gated, Anthropic-only): per-step routing inside the tool-loop —
    # continuation rounds dig on the step tier, the first round + the visible terminal stay on the
    # call's model (R2 two-pass). Coherence risk with mixed tiers → off by default, A/B before enabling.
    tool_step_routing: bool = False  # LUMI_TOOL_STEP_ROUTING
    model_tool_step: str = ""        # LUMI_MODEL_TOOL_STEP — the digging tier (a Claude id)
    canon_path: Path = DEFAULT_CANON_PATH
    # v0.38 Inner Voice: load core/inner_voice.md as the think directive (off → REASONING_DIRECTIVE).
    inner_voice: bool = False
    inner_voice_path: Path = DEFAULT_INNER_VOICE_PATH
    styles_path: Path = DEFAULT_STYLES_PATH
    # v5.6: the instance's own copies of her authored texts (`authored/` beside its settings files; None → none is
    # looked for). The paths here and below already point at a copy when there is one (core/authored.py).
    authored_dir: Path | None = None
    authored_named: tuple[str, ...] = ()  # the texts a path setting names (persona.canon_path …): no copy is read
    voice_tags_path: Path = DEFAULT_VOICE_TAGS_PATH
    agora_room_path: Path = DEFAULT_AGORA_ROOM_PATH
    agora_initiative_path: Path = DEFAULT_AGORA_INITIATIVE_PATH
    data_root: Path = DEFAULT_DATA_ROOT  # v2.1 LUMI_HOME — where every mutable-state default lives
    env: str | None = None               # v2.1 LUMI_ENV — prod | dev | … (None → no status badge)
    log_level: str = "INFO"              # v2.9 LUMI_LOG_LEVEL — the Telegram daemons' log level
    allow_dirty_prod: bool = False       # v2.9 LUMI_ALLOW_DIRTY_PROD — the env guard's prod emergency hatch
    app_version: str | None = None       # v2.1 the checkout's VERSION (shown in the badge)
    server_host: str = "127.0.0.1"       # v2.2 LUMI_SERVER_HOST — the server binds here (localhost by default)
    server_port: int = 8765              # v2.2 LUMI_SERVER_PORT — one port per instance (prod/dev)
    server_token: str = ""               # v2.2 LUMI_SERVER_TOKEN — the client token (required to serve; never logged)
    server: bool = False                 # v2.2 LUMI_SERVER — the TUI runs as a CLIENT of that server (no core in-process)
    # v3 Agora — matrix-agora's room as a space of her own (agora.* in settings.yaml; off by default)
    agora: bool = False                  # LUMI_AGORA — off → the room's routes are absent
    agora_token: str = field(default="", repr=False)  # LUMI_AGORA_TOKEN — the room's scoped token (never logged)
    agora_model: str = "gemini-2.5-flash"  # LUMI_AGORA_MODEL — the room's own Gemini client
    agora_timeout_s: int = 20            # LUMI_AGORA_TIMEOUT_S — a room turn's budget (→ 504)
    agora_window: int = 40               # LUMI_AGORA_WINDOW — the room's latest lines in its prompt
    agora_private_names: tuple[str, ...] = ()  # LUMI_AGORA_PRIVATE_NAMES — v3.2's name guard
    agora_max_turns_per_hour: int = 20   # LUMI_AGORA_MAX_TURNS_PER_HOUR — v3.3's cap (→ 429)
    agora_today_lines: int = 20          # LUMI_AGORA_TODAY_LINES — v3.2's «Агора сьогодні»
    agora_today_digest_words: int = 150  # LUMI_AGORA_TODAY_DIGEST_WORDS — v3.2's running digest
    agora_gist_words: int = 40           # LUMI_AGORA_GIST_WORDS — v3.2's day gist
    agora_initiative: bool = False       # LUMI_AGORA_INITIATIVE — v3.4: her initiative (off → every poll is none)
    agora_store_path: Path = DEFAULT_DATA_ROOT / "spaces.sqlite"  # the room's own store (follows the data root)
    store_path: Path = DEFAULT_STORE_PATH
    memory_window: int = DEFAULT_MEMORY_WINDOW
    compaction_batch: int = DEFAULT_COMPACTION_BATCH
    # Short-memory recall: 3 date-based windows + the /memory quick-view count + row caps.
    recent_summaries: int = RECENT_SUMMARIES
    session_days: int = SESSION_DAYS
    session_detail_n: int | None = None       # v0.35: how many recent sessions to add (None = all; 0 = none; N = last N)
    session_format: str = SESSION_FORMAT_DEFAULT  # v0.35: "summary" (full) or "gist" (one line) per added session
    day_days: int = DAY_DAYS
    week_days: int = WEEK_DAYS
    max_day_rows: int = MAX_DAY_ROWS
    max_week_rows: int = MAX_WEEK_ROWS
    memory_index: bool = False      # v0.34: day/week digests as a one-line dated index (LUMI_MEMORY_INDEX)
    max_tokens: int = DEFAULT_MAX_TOKENS
    thinking: bool = DEFAULT_THINKING
    effort: str | None = DEFAULT_EFFORT
    # Pre-answer reasoning. ON (default) → unchanged. OFF → drop the reasoning directive from the prompt
    # AND, on Gemini, send thinkingConfig.thinkingBudget=0 (2.5-flash/lite think by default; omitting the
    # config ≠ off). Distinct from LUMI_THINKING (which only surfaces the native thought summary).
    reasoning: bool = True
    # v1.4 (LUMI-188): stream the reply's prose as it generates (TUI renders incrementally; the voicer
    # speaks sentence-by-sentence). OFF (default) → today's blocking turn, byte-identical. Anthropic/Gemini
    # stream token-by-token; other providers emit the whole reply once. Emotion is validated at completion.
    stream: bool = False
    # v1.5 (LUMI-192): queue the post-turn persist (closeness + appends + recall index) on a single
    # ordered background worker, so reply() returns the instant the emotion validates. Drained at the
    # next prompt-build / session close / exit. OFF (default) → today's synchronous path, byte-identical.
    async_post: bool = False
    # v1.5 (LUMI-193): the storage backend behind the Repository seam. "json" (default) → the untouched
    # JSON store; "sqlite" → messages + closeness in <store>.db (O(1) INSERT per turn, indexed reads),
    # the light aggregates staying in store.json. First open adopts an existing store's messages.
    store_backend: str = "json"
    # v0.38 Inner Voice: how the think monologue is surfaced — debug (operator-visible box, default) /
    # open (surfaced as her inner voice) / off (hidden). It is logged (never persisted to long-term memory).
    think_show: str = "debug"
    # v0.4 ambient context — all off unless configured (graceful degradation).
    location: str | None = None
    lat: float | None = None
    lon: float | None = None
    weather_url: str = DEFAULT_WEATHER_URL
    news_url: str | None = None
    news_cap: int = 3
    # v0.4 idle nudge — off by default.
    idle_nudge: bool = False
    idle_seconds: int = 240
    nudge_path: Path = DEFAULT_NUDGE_PATH
    think_seeds_path: Path = DEFAULT_THINK_SEEDS_PATH  # v0.12 proactive-think seed menu (%think …)
    # v0.42 thought scheduler — an in-TUI module (no daemon, no bus). Off → today's idle timer unchanged.
    scheduler: bool = False                                  # LUMI_SCHEDULER
    schedule_path: Path = DEFAULT_SCHEDULE_PATH              # LUMI_SCHEDULE_PATH
    schedule_state_path: Path = DEFAULT_SCHEDULE_STATE_PATH  # the module's last-fired state (not a bus)
    # v2.9: an instance's schedule rows (settings.yaml `schedule:`), merged over the authored file by name
    schedule_overrides: tuple = ()
    sched_tick_ms: int = 30000                               # LUMI_SCHED_TICK_MS — scheduler eval interval
    sched_tick_fast_ms: int = 60000                          # LUMI_SCHED_TICK_FAST_MS — the ephemeral tick
    sched_catchup_h: int = 6                                 # LUMI_SCHED_CATCHUP_H — startup catch-up window
    sched_day_cap: int = 24                                  # LUMI_SCHED_DAY_CAP — global thoughts/day
    sched_show_to_outbox: bool = False                       # LUMI_SCHED_SHOW_TO_OUTBOX — shown thoughts → Telegram/voicer
    quiet_hours: tuple[int, int] | None = None  # the v0.4 idle nudge's quiet window
    thoughts_quiet_hours: tuple[int, int] | None = None  # the v0.12 proactive-think's (independent)
    # v0.7.x TUI send/receive sound — off by default; toggled at runtime (Ctrl+S).
    sound: bool = False
    # v1.2 non-blocking input & message buffer (TUI) — off by default. On: the input box stays
    # editable during a turn; a submit-while-busy is queued (FIFO) + echoed, one reply per message.
    input_buffer: bool = False
    emoji_path: Path = DEFAULT_EMOJI_PATH
    # v0.6 mood of the day — on by default.
    mood: bool = True
    natal_path: Path = DEFAULT_NATAL_PATH
    closeness_path: Path = DEFAULT_CLOSENESS_PATH
    faces_dir: Path = DEFAULT_FACES_DIR  # v0.11 face packs + themes.md
    closeness: bool = True  # v0.10 relationship level on/off
    closeness_tuning: ClosenessTuning = field(default_factory=ClosenessTuning)
    intent: bool = False  # v1.1: persist+replay the arbiter's chosen style (on/off)
    facts_enabled: bool = True      # LUMI_FACTS master switch: on → inject the `## Про Віталія` static
    #                                 facts section (the skill-curated identity-core); off → no section.
    facts_core_max: int = 0         # v0.36: identity-core injection cap (0 → all core facts)
    facts_review_model: str = "claude-opus-5-6"  # v5.11: the review of the facts, always on Anthropic
    recall_scope: str = "messages"  # v0.36: default scope the recall tool searches when omitted
    prompt_cache: bool = True       # v0.15: mark the stable prompt prefix as a cache breakpoint
    prompt_cache_ttl: str = "5m"    # cache lifetime: 5m (default) or 1h (keeps it warm across thinks)
    gemini_explicit_cache: bool = False  # v1.3: explicit cachedContents on Gemini (TTL from prompt_cache_ttl)
    gemini_cache_ttl_s: int | None = None  # v1.3: explicit-cache lifetime override in seconds (Gemini takes any duration; None → prompt_cache_ttl's 5m/1h)
    usage_report: bool = True       # write per-session token usage + cost report to .lumi/ on session close
    cache_monitor: bool = False     # log each model call's cache behaviour → .lumi/cache-report.md (per channel)
    # v0.19 local file tool (read-only half) — off by default; sandboxed, untrusted, bounded.
    file_tool: bool = False         # enable the file tools at all (LUMI_FILE_TOOL)
    files_dir: Path = DEFAULT_FILES_DIR  # sandbox root (per-user subdirs under it)
    file_read_lines: int = 200      # default / max lines returned by one read_file call
    file_read_max_total: int = 2000  # max total lines one turn may read across all read_file calls
    file_read_max_chars: int = 8000  # v0.40: per-result char cap on read_file/read_around (long lines)
    file_find_max: int = 50         # max matches find_in_file returns
    file_write_max: int = 65536     # max bytes of one create_file/append_file write (v0.20)
    file_copy_max: int = 5 * 1024 * 1024  # max source bytes for one copy_file (v0.29; separate from write)
    file_search_max_files: int = 200  # v0.32 search_files: max files scanned/returned
    file_search_max_lines: int = 100  # v0.32 search_files: max matching lines returned
    file_search_max_chars: int = 4000  # v0.32 search_files: total output char budget
    file_around_max_k: int = 50     # v0.32 read_around: max K lines each side of the anchor
    file_date_max_days: int = 366   # v0.32 list_files after/before range-span cap (days)
    tool_max_steps: int = 8         # max tool calls per turn (the bounded tool-loop cap)
    file_tool_trace: bool = False   # show the file tools used each turn (TUI trace + .lumi/tool-log.jsonl)
    # v0.21 Wikipedia tool — custom wiki_search/wiki_read on the v0.19 tool-loop. Off by default.
    wiki: bool = False              # enable the Wikipedia tool (LUMI_WIKI)
    wiki_lang: str = "uk,en"        # language edition(s), comma-separated; first with a hit wins
    wiki_base_url: str = ""         # override the host (default https://{lang}.wikipedia.org)
    wiki_max_chars: int = 1500      # extract size cap for one wiki_read
    wiki_max_calls: int = 4         # per-turn wiki call cap (the wiring enforces it)
    # v0.25 Guardian news tool — custom news_search/news_read on the v0.19 tool-loop. Off by default.
    # Distinct from the v0.4 AMBIENT news (LUMI_NEWS_URL/_CAP above) — fresh namespace, no collision.
    news_tool: bool = False         # enable the news tool (LUMI_NEWS_TOOL)
    news_api_key: str = ""          # the Guardian developer key (LUMI_NEWS_API_KEY)
    news_api_url: str = "https://content.guardianapis.com"  # API base (override for tests/mirror)
    news_sections: str = "world,politics,business,technology,science,environment,culture,sport"  # topic allowlist
    news_max_results: int = 8       # candidates per news_search
    news_max_chars: int = 3000      # body size cap for one news_read
    news_max_calls: int = 4         # per-turn news call cap (the wiring enforces it)
    news_days: int = 7              # default recency window for a search (from-date)
    # v0.27 web lookup — custom web_lookup (Gemini + Google Search grounding) on the v0.19 tool-loop.
    # Off by default; PAID — reuses GEMINI_API_KEY (no new key), same key generate_image uses.
    web_lookup: bool = False        # enable the web lookup tool (+ /web command) (LUMI_WEB_LOOKUP)
    web_lookup_model: str = "gemini-2.5-flash"  # the Gemini grounding model (LUMI_WEB_LOOKUP_MODEL)
    web_lookup_max_calls: int = 2   # per-turn grounded-call cap (paid — keep small)
    web_lookup_max_chars: int = 2000  # cap on the answer length folded into the reply
    # v0.28 journal tool — Лілі's day-summary diary (journal_write/read/list) on the v0.19 tool-loop.
    # Local; reuses the file sandbox; code auto-stamps mood (v0.6) + biorhythms (v0.8) + forecast. Off by default.
    journal: bool = False           # enable the journal tools (+ /journal command) (LUMI_JOURNAL)
    journal_dir: Path = DEFAULT_JOURNAL_DIR  # DEDICATED journal root (per-user subdirs); OUTSIDE the file sandbox
    journal_max_chars: int = 4000   # cap on a single journal_write body
    # v0.22 local image tool I: vision — view_image on the v0.19 tool-loop + shared-image input. Off by default.
    image: bool = False             # enable vision (view_image + shared-image input) (LUMI_IMAGE)
    vision_max: int = 4             # max images viewed/attached per turn (the wiring enforces it)
    image_max_bytes: int = 5_242_880  # max size of one viewed image (≈5 MB)
    # v0.23 local image tool II: generation — generate_image (text → PNG). Needs GEMINI_API_KEY (paid).
    image_provider: str = "gemini"  # generation backend (LUMI_IMAGE_PROVIDER)
    image_model: str = "gemini-2.5-flash-image"  # generation model (LUMI_IMAGE_MODEL)
    image_size: int = 768           # generated PNG size hint (LUMI_IMAGE_SIZE)
    image_max_gen: int = 2          # max generations per turn (paid; the wiring enforces it)
    image_show: str = "path,viewer,telegram"  # display targets for a generated PNG (LUMI_IMAGE_SHOW)
    # v0.16 semantic recall (RAG) — off by default (the whole feature: index + /recall).
    recall: bool = False
    embed_provider: str = "local"   # local (private, default) | voyage | openai
    embed_model: str = DEFAULT_LOCAL_MODEL
    embed_api_key: str = field(default="", repr=False)  # cloud embedder key — secret, never logged
    recall_k: int = 5               # /recall (v0.16) top-K results
    embed_max_chars: int = 2000     # cap per message before embedding (local model ~512 tok; Voyage ~32k → raise it)
    # v0.17 automatic per-turn RAG — off by default (off → behaves like v0.16: index + /recall only).
    rag: bool = False
    rag_k: int = 4                  # top-K relevant past moments injected per turn
    rag_floor: float = 0.3          # cosine relevance floor — weaker matches aren't injected
    facts_rag: bool = False         # v0.36: per-turn fact-RAG push (`# Релевантні факти`, non-core)
    facts_rag_k: int = 4            # v0.36: top-K relevant non-core facts pushed per turn
    rag_max_chars: int = 1200       # the recall block's total char budget (spend recall tokens carefully)
    rag_w: int = 2                  # context-expansion window: ±W neighbour messages around each hit
    rag_snippet_chars: int = 240    # per-line cap for each recalled moment (longer → more context, more tokens)
    # v0.30 chunking — index a long message as several chunks (off → one vector per message, v0.16/0.17).
    rag_chunk: bool = False
    rag_chunk_chars: int = 800      # target chunk (passage) size in chars
    rag_chunk_overlap: int = 120    # overlap between adjacent chunks (a boundary sentence reachable from either side)
    rag_chunk_threshold: int = 1200  # only chunk messages longer than this; shorter stay one chunk
    rag_chunk_w: int = 1            # ± adjacent chunks of the same message injected around a hit (passage width)
    # v0.31 recall tool — model-callable memory search on the v0.19 loop (off → auto-RAG only, v0.17).
    recall_tool: bool = False       # LUMI_RECALL_TOOL (needs LUMI_RECALL + the embedder)
    recall_tool_k: int = 5          # how many past moments the recall tool returns
    recall_tool_max_calls: int = 3  # per-turn recall-tool call cap
    # v0.31 date tool — fetch raw verbatim messages by date (no meaning search), off by default.
    date_tool: bool = False          # LUMI_DATE_TOOL
    date_tool_max_chars: int = 4000  # total char budget for the messages returned
    date_tool_max_days: int = 14     # max days a messages_between range may span
    date_tool_max_calls: int = 3     # per-turn date-tool call cap
    thoughts: bool = True  # v0.12 thought-stream on/off
    thoughts_window_h: int = THOUGHTS_WINDOW_H  # v0.12 prompt feedback window (hours)
    thoughts_max_lines: int = THOUGHTS_MAX_LINES  # v0.12 max thought lines injected into the prompt
    thought_max_chars: int = THOUGHT_MAX_CHARS  # v0.12 hard per-thought length cap (0 = off; %prompt exempt)
    thoughts_interval_s: int = THOUGHTS_INTERVAL_S  # v0.12 idle before a proactive %think
    thoughts_cap: int = THOUGHTS_CAP  # v0.12 proactive thinks per session
    thoughts_spoken_ratio: float = THOUGHTS_SPOKEN_RATIO  # v0.12 fraction that graduate to spoken
    thoughts_show: str = "hidden"  # v0.12 /thoughts policy: hidden / admin / off
    thoughts_context: str = "lean"  # v0.12 thought prompt: lean (seeds) / full (whole backdrop)
    thought_tools: bool = False  # v0.33 master gate: tool-using thoughts (the think-path tool-loop)
    thought_journal: bool = False  # v0.33 %journal directive (a day-summary via the v0.28 journal tool)
    thought_wiki: bool = False  # v0.33 %lookup/%learn directives (the v0.21 wiki tool)
    thought_news: bool = False  # v0.33 %catchup/%brief directives (the v0.25 news tool)
    thought_web: bool = False  # v0.33 %search/%events directives (the v0.27 web_lookup tool)
    thought_prompt: bool = False  # v0.33 %prompt directive (owner-only; the topic is the instruction)
    thought_image: bool = False  # v0.33 %gaze/%imagine/%share directives (the v0.22-24 image tools)
    thought_imagine_cap: int = 1  # v0.33 %imagine paid sub-cap (think-loop steps)
    thought_surface: bool = False  # v0.33 surface a running directive as a chat-log meta line (TUI)
    # v0.13 bridge: the TUI reads inbox / writes outbox (the file bus to the Telegram daemons). Off by default.
    bridge: bool = False
    inbox_path: Path = DEFAULT_INBOX_PATH
    outbox_path: Path = DEFAULT_OUTBOX_PATH
    # v0.13 Telegram daemons (separate processes; the token is a secret — never logged/committed).
    telegram_token: str = ""
    telegram_allowlist: tuple[int, ...] = ()  # the owner's id(s); only these are served
    telegram_flush_s: int = 2  # daemon 1: inbound buffer flush cadence
    telegram_batch: int = 5  # daemon 2: max records consolidated per Telegram message (N)
    telegram_catchup_h: int = 24  # daemon 2: skip outbox records older than this on restart
    telegram_photo: float = 0.0  # daemon 2: probability 0..1 of sending the face photo (0=never, 1=always)
    telegram_voice: bool = False  # daemon 2: send replies as VOICE messages (needs the LUMI_VOICE_* key/id)
    telegram_stt: bool = False  # daemon 1: transcribe inbound Telegram VOICE messages via the /voice STT adapter
    # v0.14 local voice (the voicer reads the outbox; the key is a secret — never logged/committed).
    voice: bool = False  # the TUI writes the outbox for the voicer (like bridge); off by default
    elevenlabs_api_key: str = ""
    voice_id: str = ""  # the ElevenLabs voice to speak in
    voice_model: str = "eleven_multilingual_v2"  # ElevenLabs model (multilingual for Ukrainian)
    # On EVERY start, skip the replies missed while the voicer was off (speak only new ones).
    # Off (default) = resume — voice the backlog that piled up while it was stopped.
    voice_skip_missed: bool = False
    # v1.4 (LUMI-190): the voicer speaks each reply sentence-by-sentence (lower time-to-first-audio).
    # Off (default) → one synth+play per whole reply, byte-identical to before. The outbox record is
    # unchanged either way (Telegram unaffected).
    voice_sentences: bool = False
    # v0.26 local dictation (STT) — the mirror of the voicer: mic → inbox. Off by default.
    dictation: bool = False  # the TUI drains inbox + shows the listen toggle (like bridge); the dictator runs
    stt_provider: str = "deepgram"  # deepgram / elevenlabs (Scribe) / whisper (offline)
    stt_model: str = ""  # override the STT model ("" → the provider default, e.g. deepgram nova-3)
    stt_lang: str = "uk"  # recognition language
    stt_device: str = ""  # mic for the dictator: a device index ("4") or a name substring ("MacBook Pro
    #                       Microphone"); "" → the system default input (e.g. AirPods — often unreliable)
    listen_flag_path: Path = DEFAULT_LISTEN_FLAG  # the on/off signal the TUI writes, the dictator reads
    # v1.6.2 LUMI-200: the streaming-STT endpointing window (ms of silence before Deepgram ends the
    # turn). 500 is the live-tuned default — 300 cut the owner off mid-phrase.
    voice_endpoint_ms: int = 500
    # v1.6.2 (post-LUMI-202 fix): the SPEAKER device for voice mode — an index ("2") or a name
    # substring ("AirPods"/"Headphones"); "" → the system default OUTPUT, which is NOT always
    # headphones even when they're connected (live: audio came out the laptop speakers). Mirrors
    # stt_device's resolution (index-or-substring, resolved against sd.query_devices()).
    voice_out_device: str = ""
    # v1.6.3 LUMI-203: the first spoken chunk of a turn may cut at a clause boundary / after this
    # many complete words (earlier first audio — the probes measured ~0.3–0.65 s in the wait for
    # the full first sentence). 0 → off (whole sentences only, the v1.6.2 behavior).
    voice_first_clause_words: int = 8
    # v1.6.3 LUMI-205: reconnect attempts (exponential backoff) before a dropped Deepgram socket
    # degrades voice mode to text. 0 → the v1.6.2 behavior (any drop falls straight to text).
    voice_reconnect: int = 3
    # v1.6.2 LUMI-202: the interaction mode at startup — "text" (today's TUI, byte-identical) or
    # "voice" (the live loop starts on mount). /mode-set switches at runtime; text is the fallback.
    mode_set: str = "text"
    deepgram_api_key: str = ""  # cloud STT key (secret — never logged); Whisper needs none
    # v0.8 biorhythms — computed cycles merged into the mood. On by default (with the mood).
    biorhythms: bool = True
    # v0.8 hormonal (menstrual) cycle — a phased body rhythm merged into the mood. On by default.
    cycle: bool = True
    # v0.7 emotion-face signal — a one-word file the viewer polls (None → derive from store).
    face_signal: Path | None = None
    # v0.7 viewer: relax the face to calm after this many seconds of an unchanged signal (0 = off).
    face_idle: float = 120.0
    api_key: str | None = field(default=None, repr=False)
    # v0.18 more models — other providers behind the same LLMClient seam, selected by `provider`.
    # Only the ACTIVE provider's key is required; secrets are never logged.
    openai_api_key: str = field(default="", repr=False)
    deepseek_api_key: str = field(default="", repr=False)
    minimax_api_key: str = field(default="", repr=False)
    gemini_api_key: str = field(default="", repr=False)  # v0.39 Gemini engine (shared with image/web gen)
    llm_base_url: str = ""  # override base_url for an OpenAI-compatible / local server (Ollama, LM Studio)
    # v0.37 — OpenAI Responses API for reasoning models (GPT-5 / o-series): tools + effort + a think-box.
    # auto (default) routes reasoning ids through it; on/off force it. The reasoning-summary granularity
    # (auto|concise|detailed|off) — "off" if your org isn't verified for summaries (reasoning still runs).
    openai_responses: str = "auto"
    openai_reasoning_summary: str = "auto"


def load_config(*, load_env: bool = True, settings_dir: Path | None = None,
                environ: Mapping[str, str] | None = None) -> Config:
    """Build a :class:`Config` from the instance's settings (v2.9: ``settings.yaml`` + ``secrets.yaml``).

    Precedence, weakest → strongest (``core/settings.py``): the built-in default < ``.env`` (deprecated, warned)
    < ``settings.yaml`` / ``secrets.yaml`` < the process environment (a ``LUMI_*`` variable still wins).

    ``load_env=False`` reads the process environment only (the hermetic tests); an explicit ``settings_dir``
    reads that folder's files even then. A wrong value in a settings file raises
    :class:`core.settings.SettingsError` (a readable ``SystemExit``) naming the key and the allowed values.

    ``environ`` (v5.5) stands in for the process environment — ``{}`` with ``load_env=False`` and a ``settings_dir``
    reads an instance's files alone (the admin panel: what an instance's settings say, never the panel's own env).
    """
    from core import authored as _authored
    from core import settings as _settings

    _res = _settings.resolve(os.environ if environ is None else environ, folder=settings_dir,
                             load_files=load_env or settings_dir is not None)
    if load_env:
        _settings.export(_res)  # what load_dotenv() did: the SDKs, the probes and direct readers see the files
        _settings.warn_once(_res)
    _get = _res.get

    # v5.6: her authored texts — a path setting, else the instance's own copy, else the file of this code
    authored_dir = _res.folder / _authored.FOLDER if _res.folder is not None else None
    if authored_dir is not None and not authored_dir.is_dir():
        authored_dir = None  # no folder — no copies

    authored_named: list[str] = []

    def _text_path(path: str, named: str | None = None) -> Path:
        if named:
            authored_named.append(path)
            return Path(named)
        return _authored.resolve(path, authored_dir)

    canon_path = _text_path("core/canon/lili.md", _get("LUMI_CANON_PATH"))
    inner_voice_path = _text_path("core/inner_voice.md", _get("LUMI_INNER_VOICE_FILE"))
    styles_path = _text_path("core/styles.md", _get("LUMI_STYLES_PATH"))

    # v2.1 the data root: LUMI_HOME → every mutable default below derives from it; unset → the in-repo
    # .lumi (the DEFAULT_* constants, byte-identical). A per-path env still wins over the root.
    home_env = (_get("LUMI_HOME") or "").strip()
    data_root = Path(home_env).expanduser() if home_env else DEFAULT_DATA_ROOT

    store_env = _get("LUMI_STORE_PATH")
    store_path = Path(store_env) if store_env else data_root / "store.json"

    window_env = _get("LUMI_MEMORY_WINDOW")
    memory_window = int(window_env) if window_env else DEFAULT_MEMORY_WINDOW

    batch_env = _get("LUMI_COMPACTION_BATCH")
    compaction_batch = int(batch_env) if batch_env else DEFAULT_COMPACTION_BATCH

    recent_env = _get("LUMI_RECENT_SUMMARIES")
    recent_summaries = int(recent_env) if recent_env else RECENT_SUMMARIES
    session_days = int(sd) if (sd := _get("LUMI_SESSION_DAYS")) else SESSION_DAYS
    session_detail_n = int(sdn) if (sdn := _get("LUMI_SESSION_DETAIL_N")) else None  # v0.35: unset → all
    session_format = (_get("LUMI_SESSION_FORMAT") or SESSION_FORMAT_DEFAULT).strip().lower()
    if session_format not in SESSION_FORMATS:  # unknown → the safe default (full summary)
        session_format = SESSION_FORMAT_DEFAULT
    day_days = int(dd) if (dd := _get("LUMI_DAY_DAYS")) else DAY_DAYS
    week_days = int(wd) if (wd := _get("LUMI_WEEK_DAYS")) else WEEK_DAYS
    max_day_rows = int(mdr) if (mdr := _get("LUMI_MAX_DAY_ROWS")) else MAX_DAY_ROWS
    max_week_rows = int(mwr) if (mwr := _get("LUMI_MAX_WEEK_ROWS")) else MAX_WEEK_ROWS
    memory_index = (_get("LUMI_MEMORY_INDEX") or "off").strip().lower() in _TRUTHY  # v0.34

    # v0.10 closeness engine knobs (defaults from ClosenessTuning; each overridable via .env).
    _ct = ClosenessTuning()
    # The daily mood-shift strength is a 0..1 scale (on/off accepted): unset → full (1.0); set
    # parses via _parse_probability so "off"/0 disables it. (Unlike the floats above, 0.0 here is
    # a meaningful "off", so we can't use `… or default`.)
    _ms = _get("LUMI_CLOSENESS_MOOD_SHIFT")
    closeness_tuning = ClosenessTuning(
        baseline=float(_get("LUMI_CLOSENESS_BASELINE") or _ct.baseline),
        decay_retained=float(_get("LUMI_CLOSENESS_DECAY") or _ct.decay_retained),
        w_pos=float(_get("LUMI_CLOSENESS_W_POS") or _ct.w_pos),
        w_neg=float(_get("LUMI_CLOSENESS_W_NEG") or _ct.w_neg),
        delta_scale=float(_get("LUMI_CLOSENESS_DELTA") or _ct.delta_scale),
        inertia=float(_get("LUMI_CLOSENESS_INERTIA") or _ct.inertia),
        drift_rate=float(_get("LUMI_CLOSENESS_DRIFT") or _ct.drift_rate),
        mood_shift_scale=_parse_probability(_ms) if _ms is not None else _ct.mood_shift_scale,
    )

    max_tokens_env = _get("LUMI_MAX_TOKENS")
    max_tokens = int(max_tokens_env) if max_tokens_env else DEFAULT_MAX_TOKENS

    thinking = _parse_bool(_get("LUMI_THINKING"))
    reasoning = (_get("LUMI_REASONING") or "on").strip().lower() in _TRUTHY  # on by default
    stream = (_get("LUMI_STREAM") or "off").strip().lower() in _TRUTHY  # v1.4 (LUMI-188), off by default
    async_post = (_get("LUMI_ASYNC_POST") or "off").strip().lower() in _TRUTHY  # v1.5 (LUMI-192)
    store_backend = (_get("LUMI_STORE_BACKEND") or "json").strip().lower()  # v1.5 (LUMI-193)
    if store_backend not in ("json", "sqlite"):
        store_backend = "json"  # unknown value → the safe default, never a crash

    effort_env = _get("LUMI_EFFORT")
    effort = effort_env.strip().lower() if effort_env and effort_env.strip() else DEFAULT_EFFORT

    _think_show = (_get("LUMI_THINK_SHOW") or "debug").strip().lower()
    think_show = _think_show if _think_show in ("debug", "open", "off") else "debug"

    def _float(name: str) -> float | None:
        raw = _get(name)
        try:
            return float(raw) if raw else None
        except ValueError:
            return None

    news_cap_env = _get("LUMI_NEWS_CAP")

    idle_seconds_env = _get("LUMI_IDLE_SECONDS")
    # Quiet hours: the nudge's (LUMI_QUIET_HOURS) and the proactive-think's
    # (LUMI_THOUGHTS_QUIET_HOURS) are independent. The think inherits the nudge's when its own
    # var is UNSET; set it to "off" (or any non-range) to give the think no quiet hours at all.
    quiet_hours = _parse_quiet_hours(_get("LUMI_QUIET_HOURS"))  # e.g. "23-7"
    thoughts_quiet_env = _get("LUMI_THOUGHTS_QUIET_HOURS")
    thoughts_quiet_hours = quiet_hours if thoughts_quiet_env is None else _parse_quiet_hours(thoughts_quiet_env)

    # v0.16 semantic recall: the embedder provider + its (cloud-only) key. local → no key.
    embed_provider = (_get("LUMI_EMBED_PROVIDER") or "local").strip().lower()
    embed_key = {
        "voyage": _get("VOYAGE_API_KEY"),
        "openai": _get("OPENAI_API_KEY"),
    }.get(embed_provider) or ""
    # The model defaults per provider (a Voyage/OpenAI model name, not the local e5 one) unless set.
    _embed_default_model = {"voyage": "voyage-3", "openai": "text-embedding-3-small"}.get(
        embed_provider, DEFAULT_LOCAL_MODEL
    )
    embed_model = (_get("LUMI_EMBED_MODEL") or _embed_default_model).strip()

    # v0.41 LUMI-164: LUMI_MODEL_PROFILE boots the whole model stack from a named profile — one line
    # instead of five. Explicitly set LUMI_PROVIDER/LUMI_MODEL/LUMI_MODEL_* vars WIN over the profile
    # field (expert overrides); an unknown/unset name → pure env-var mode, byte-identical.
    # Merge order (weakest → strongest): code defaults ← core/models.yaml ← the instance's settings.yaml
    # `models:` section (v2.9, by name) ← the env vars — so a new model release is one edit in models.yaml.
    _models_path = Path(_get("LUMI_MODELS_FILE") or DEFAULT_MODELS_PATH)
    _file_aliases, _file_profiles = _load_models_file(_models_path)
    _base_profiles = dict(DEFAULT_MODEL_PROFILES) | _file_profiles
    _model_warnings: list[str] = []
    _inst_aliases, _inst_profiles = _models_from_data(_res.sections.get("models") or {}, base=_base_profiles,
                                                      warnings=_model_warnings)
    if _model_warnings and load_env:
        _settings.warn_messages(_model_warnings)
    _file_aliases = _file_aliases | _inst_aliases
    _base_profiles = _base_profiles | _inst_profiles
    _profiles = _parse_model_profiles(_get("LUMI_MODEL_PROFILES", ""), base=_base_profiles)
    _profile_name = (_get("LUMI_MODEL_PROFILE") or "").strip().lower()
    _prof = _profiles.get(_profile_name)

    return Config(
        provider=_get("LUMI_PROVIDER") or (_prof.provider if _prof else "anthropic"),
        model=_get("LUMI_MODEL") or (_prof.reply if _prof else DEFAULT_MODEL),
        model_think=(_get("LUMI_MODEL_THINK") or "").strip() or (_prof.think if _prof else ""),
        model_mood=(_get("LUMI_MODEL_MOOD") or "").strip() or (_prof.mood if _prof else ""),
        model_housekeeping=(_get("LUMI_MODEL_HOUSEKEEPING") or "").strip()
        or (_prof.housekeeping if _prof else ""),
        # v1.6.2 LUMI-199: the talking register — env wins, then the profile's voice tier, then its
        # think tier (a profile without `voice` still resolves to a sensible fast model).
        model_voice=(_get("LUMI_MODEL_VOICE") or "").strip()
        or (_prof.voice if _prof else "") or (_prof.think if _prof else ""),
        tool_step_routing=(_get("LUMI_TOOL_STEP_ROUTING") or "off").strip().lower() in _TRUTHY,
        model_tool_step=(_get("LUMI_MODEL_TOOL_STEP") or "").strip(),
        model_aliases=_parse_model_aliases(
            _get("LUMI_MODEL_ALIASES", ""), base=dict(DEFAULT_MODEL_ALIASES) | _file_aliases
        ),
        model_profiles=_profiles,
        model_profile=_profile_name if _prof else "",
        canon_path=canon_path,
        inner_voice=(_get("LUMI_INNER_VOICE") or "off").strip().lower() in _TRUTHY,  # off by default
        inner_voice_path=inner_voice_path,
        styles_path=styles_path,
        data_root=data_root,
        env=(_get("LUMI_ENV") or "").strip().lower() or None,  # v2.1: unset/blank → no badge
        log_level=(_get("LUMI_LOG_LEVEL") or "INFO").strip().upper(),  # v2.9 (was read by telegram/ directly)
        allow_dirty_prod=_parse_bool(_get("LUMI_ALLOW_DIRTY_PROD")),  # v2.9 (the env guard also checks the env)
        app_version=read_version(),
        server_host=(_get("LUMI_SERVER_HOST") or "127.0.0.1").strip(),  # v2.2
        server_port=int(_get("LUMI_SERVER_PORT") or 8765),
        server_token=(_get("LUMI_SERVER_TOKEN") or "").strip(),
        server=(_get("LUMI_SERVER") or "off").strip().lower() in _TRUTHY,  # v2.2 client mode, off by default
        agora=_parse_bool(_get("LUMI_AGORA")),  # v3: off by default
        agora_token=(_get("LUMI_AGORA_TOKEN") or "").strip(),
        agora_model=(_get("LUMI_AGORA_MODEL") or "gemini-2.5-flash").strip(),
        agora_timeout_s=max(1, int(_get("LUMI_AGORA_TIMEOUT_S") or 20)),
        agora_window=max(1, int(_get("LUMI_AGORA_WINDOW") or 40)),
        agora_private_names=tuple(n for n in _csv(_get("LUMI_AGORA_PRIVATE_NAMES"), "").split(",") if n),
        agora_max_turns_per_hour=max(0, int(_get("LUMI_AGORA_MAX_TURNS_PER_HOUR") or 20)),
        agora_today_lines=max(0, int(_get("LUMI_AGORA_TODAY_LINES") or 20)),
        agora_today_digest_words=max(0, int(_get("LUMI_AGORA_TODAY_DIGEST_WORDS") or 150)),
        agora_gist_words=max(0, int(_get("LUMI_AGORA_GIST_WORDS") or 40)),
        agora_initiative=_parse_bool(_get("LUMI_AGORA_INITIATIVE")),  # v3.4: off by default
        agora_store_path=data_root / "spaces.sqlite",
        store_path=store_path,
        memory_window=memory_window,
        compaction_batch=compaction_batch,
        recent_summaries=recent_summaries,
        session_days=session_days,
        session_detail_n=session_detail_n,
        session_format=session_format,
        day_days=day_days,
        week_days=week_days,
        max_day_rows=max_day_rows,
        max_week_rows=max_week_rows,
        memory_index=memory_index,
        max_tokens=max_tokens,
        thinking=thinking,
        reasoning=reasoning,
        stream=stream,
        async_post=async_post,
        store_backend=store_backend,
        effort=effort,
        think_show=think_show,
        location=_get("LUMI_LOCATION") or None,
        lat=_float("LUMI_LAT"),
        lon=_float("LUMI_LON"),
        weather_url=_get("LUMI_WEATHER_URL") or DEFAULT_WEATHER_URL,
        news_url=_get("LUMI_NEWS_URL") or None,
        news_cap=int(news_cap_env) if news_cap_env else 3,
        idle_nudge=_parse_bool(_get("LUMI_IDLE_NUDGE")),
        sound=_parse_bool(_get("LUMI_SOUND")),
        input_buffer=_parse_bool(_get("LUMI_INPUT_BUFFER")),  # v1.2, off by default
        idle_seconds=int(idle_seconds_env) if idle_seconds_env else 240,
        nudge_path=_text_path("core/nudges.md", _get("LUMI_NUDGE_PATH")),
        think_seeds_path=_text_path("core/think_seeds.md", _get("LUMI_THINK_SEEDS_PATH")),
        scheduler=_parse_bool(_get("LUMI_SCHEDULER")),
        schedule_path=Path(sp) if (sp := _get("LUMI_SCHEDULE_PATH")) else DEFAULT_SCHEDULE_PATH,
        schedule_state_path=data_root / "schedule.state",  # v2.1: follows the data root (no per-path env)
        schedule_overrides=tuple(_res.sections.get("schedule") or ()),  # v2.9: settings.yaml `schedule:`
        sched_tick_ms=int(_get("LUMI_SCHED_TICK_MS") or 30000),
        sched_tick_fast_ms=int(_get("LUMI_SCHED_TICK_FAST_MS") or 60000),
        sched_catchup_h=int(_get("LUMI_SCHED_CATCHUP_H") or 6),
        sched_day_cap=int(_get("LUMI_SCHED_DAY_CAP") or 24),
        sched_show_to_outbox=_parse_bool(_get("LUMI_SCHED_SHOW_TO_OUTBOX")),
        quiet_hours=quiet_hours,
        thoughts_quiet_hours=thoughts_quiet_hours,
        emoji_path=_text_path("core/emoji.md", _get("LUMI_EMOJI_PATH")),
        mood=(_get("LUMI_MOOD") or "on").strip().lower() in _TRUTHY,  # on by default
        biorhythms=(_get("LUMI_BIORHYTHMS") or "on").strip().lower() in _TRUTHY,  # on by default
        cycle=(_get("LUMI_CYCLE") or "on").strip().lower() in _TRUTHY,  # on by default
        natal_path=_text_path("core/natal.md", _get("LUMI_NATAL_PATH")),
        closeness_path=_text_path("core/closeness.md", _get("LUMI_CLOSENESS_PATH")),
        authored_dir=authored_dir,
        authored_named=tuple(authored_named),
        voice_tags_path=_text_path("core/voice_tags.md"),
        agora_room_path=_text_path("core/agora_room.md"),
        agora_initiative_path=_text_path("core/agora_initiative.md"),
        faces_dir=Path(fd) if (fd := _get("LUMI_FACES_DIR")) else DEFAULT_FACES_DIR,
        closeness=(_get("LUMI_CLOSENESS") or "on").strip().lower() in _TRUTHY,  # on by default
        intent=_parse_bool(_get("LUMI_INTENT")),  # v1.1, off by default
        facts_enabled=(_get("LUMI_FACTS") or "on").strip().lower() in _TRUTHY,  # master switch, on by default
        prompt_cache=(_get("LUMI_PROMPT_CACHE") or "on").strip().lower() in _TRUTHY,  # v0.15, on by default
        prompt_cache_ttl="1h" if (_get("LUMI_PROMPT_CACHE_TTL") or "5m").strip().lower() == "1h" else "5m",
        gemini_explicit_cache=_parse_bool(_get("LUMI_GEMINI_EXPLICIT_CACHE")),  # v1.3, off by default
        gemini_cache_ttl_s=_parse_duration_s(_get("LUMI_GEMINI_CACHE_TTL")),  # v1.3, e.g. "5h"; None → prompt_cache_ttl
        usage_report=(_get("LUMI_USAGE_REPORT") or "on").strip().lower() in _TRUTHY,  # on by default
        cache_monitor=(_get("LUMI_CACHE_MONITOR") or "off").strip().lower() in _TRUTHY,  # off by default
        file_tool=(_get("LUMI_FILE_TOOL") or "off").strip().lower() in _TRUTHY,  # off by default
        files_dir=Path(_get("LUMI_FILES_DIR")) if _get("LUMI_FILES_DIR") else data_root / "files",
        file_read_lines=int(_get("LUMI_FILE_READ_LINES") or 200),
        file_read_max_total=int(_get("LUMI_FILE_READ_MAX_TOTAL") or 2000),
        file_read_max_chars=int(_get("LUMI_FILE_READ_MAX_CHARS") or 8000),
        file_find_max=int(_get("LUMI_FILE_FIND_MAX") or 50),
        file_write_max=int(_get("LUMI_FILE_WRITE_MAX") or 65536),
        file_copy_max=int(_get("LUMI_FILE_COPY_MAX") or 5 * 1024 * 1024),
        file_search_max_files=int(_get("LUMI_FILE_SEARCH_MAX_FILES") or 200),
        file_search_max_lines=int(_get("LUMI_FILE_SEARCH_MAX_LINES") or 100),
        file_search_max_chars=int(_get("LUMI_FILE_SEARCH_MAX_CHARS") or 4000),
        file_around_max_k=int(_get("LUMI_FILE_AROUND_MAX_K") or 50),
        file_date_max_days=int(_get("LUMI_FILE_DATE_MAX_DAYS") or 366),
        tool_max_steps=int(_get("LUMI_TOOL_MAX_STEPS") or 8),
        file_tool_trace=(_get("LUMI_FILE_TOOL_TRACE") or "off").strip().lower() in _TRUTHY,  # off by default
        wiki=(_get("LUMI_WIKI") or "off").strip().lower() in _TRUTHY,  # off by default
        wiki_lang=_csv(_get("LUMI_WIKI_LANG"), "uk,en"),
        wiki_base_url=_get("LUMI_WIKI_BASE_URL") or "",
        wiki_max_chars=int(_get("LUMI_WIKI_MAX_CHARS") or 1500),
        wiki_max_calls=int(_get("LUMI_WIKI_MAX_CALLS") or 4),
        news_tool=(_get("LUMI_NEWS_TOOL") or "off").strip().lower() in _TRUTHY,  # off by default
        news_api_key=_get("LUMI_NEWS_API_KEY") or "",
        news_api_url=_get("LUMI_NEWS_API_URL") or "https://content.guardianapis.com",
        news_sections=_csv(_get("LUMI_NEWS_SECTIONS"),
                           "world,politics,business,technology,science,environment,culture,sport"),
        news_max_results=int(_get("LUMI_NEWS_MAX_RESULTS") or 8),
        news_max_chars=int(_get("LUMI_NEWS_MAX_CHARS") or 3000),
        news_max_calls=int(_get("LUMI_NEWS_MAX_CALLS") or 4),
        news_days=int(_get("LUMI_NEWS_DAYS") or 7),
        web_lookup=(_get("LUMI_WEB_LOOKUP") or "off").strip().lower() in _TRUTHY,  # v0.27, off by default
        web_lookup_model=_get("LUMI_WEB_LOOKUP_MODEL") or "gemini-2.5-flash",
        web_lookup_max_calls=int(_get("LUMI_WEB_LOOKUP_MAX_CALLS") or 2),
        web_lookup_max_chars=int(_get("LUMI_WEB_LOOKUP_MAX_CHARS") or 2000),
        journal=(_get("LUMI_JOURNAL") or "off").strip().lower() in _TRUTHY,  # v0.28, off by default
        journal_dir=Path(jd) if (jd := _get("LUMI_JOURNAL_DIR")) else data_root / "journal",
        journal_max_chars=int(_get("LUMI_JOURNAL_MAX_CHARS") or 4000),
        image=(_get("LUMI_IMAGE") or "off").strip().lower() in _TRUTHY,  # off by default
        vision_max=int(_get("LUMI_VISION_MAX") or 4),
        image_max_bytes=int(_get("LUMI_IMAGE_MAX_BYTES") or 5_242_880),
        image_provider=_get("LUMI_IMAGE_PROVIDER") or "gemini",
        image_model=_get("LUMI_IMAGE_MODEL") or "gemini-2.5-flash-image",
        image_size=int(_get("LUMI_IMAGE_SIZE") or 768),
        image_max_gen=int(_get("LUMI_IMAGE_MAX_GEN") or 2),
        image_show=_csv(_get("LUMI_IMAGE_SHOW"), "path,viewer,telegram"),
        recall=(_get("LUMI_RECALL") or "off").strip().lower() in _TRUTHY,  # v0.16, off by default
        embed_provider=embed_provider,
        embed_model=embed_model,
        embed_api_key=embed_key,
        recall_k=int(_get("LUMI_RECALL_K") or 5),
        embed_max_chars=int(_get("LUMI_EMBED_MAX_CHARS") or 2000),
        rag=(_get("LUMI_RAG") or "off").strip().lower() in _TRUTHY,  # v0.17, off by default
        rag_k=int(_get("LUMI_RAG_K") or 4),
        rag_floor=float(_get("LUMI_RAG_FLOOR") or 0.3),
        facts_rag=(_get("LUMI_FACTS_RAG") or "off").strip().lower() in _TRUTHY,  # v0.36, off
        facts_rag_k=int(_get("LUMI_FACTS_RAG_K") or 4),
        rag_max_chars=int(_get("LUMI_RAG_MAX_CHARS") or 1200),
        rag_w=int(_get("LUMI_RAG_W") or 2),
        rag_snippet_chars=int(_get("LUMI_RAG_SNIPPET_CHARS") or 240),
        rag_chunk=(_get("LUMI_RAG_CHUNK") or "off").strip().lower() in _TRUTHY,  # v0.30, off by default
        rag_chunk_chars=int(_get("LUMI_RAG_CHUNK_CHARS") or 800),
        rag_chunk_overlap=int(_get("LUMI_RAG_CHUNK_OVERLAP") or 120),
        rag_chunk_threshold=int(_get("LUMI_RAG_CHUNK_THRESHOLD") or 1200),
        rag_chunk_w=int(_get("LUMI_RAG_CHUNK_W") or 1),
        recall_tool=(_get("LUMI_RECALL_TOOL") or "off").strip().lower() in _TRUTHY,  # v0.31, off
        recall_tool_k=int(_get("LUMI_RECALL_TOOL_K") or 5),
        recall_tool_max_calls=int(_get("LUMI_RECALL_TOOL_MAX_CALLS") or 3),
        date_tool=(_get("LUMI_DATE_TOOL") or "off").strip().lower() in _TRUTHY,  # v0.31, off
        date_tool_max_chars=int(_get("LUMI_DATE_TOOL_MAX_CHARS") or 4000),
        date_tool_max_days=int(_get("LUMI_DATE_TOOL_MAX_DAYS") or 14),
        date_tool_max_calls=int(_get("LUMI_DATE_TOOL_MAX_CALLS") or 3),
        facts_core_max=int(_get("LUMI_FACTS_CORE_MAX") or 0),
        facts_review_model=(_get("LUMI_FACTS_REVIEW_MODEL") or "claude-opus-5-6").strip(),
        recall_scope=(
            (_get("LUMI_RECALL_SCOPE") or "messages").strip().lower()
            if (_get("LUMI_RECALL_SCOPE") or "messages").strip().lower() in ("messages", "facts", "all")
            else "messages"
        ),
        thoughts=(_get("LUMI_THOUGHTS") or "on").strip().lower() in _TRUTHY,  # v0.12, on by default
        thoughts_window_h=int(_get("LUMI_THOUGHTS_WINDOW_H") or THOUGHTS_WINDOW_H),
        thoughts_max_lines=int(_get("LUMI_THOUGHTS_MAX_LINES") or THOUGHTS_MAX_LINES),
        thought_max_chars=int(_get("LUMI_THOUGHT_MAX_CHARS") or THOUGHT_MAX_CHARS),
        thoughts_interval_s=int(_get("LUMI_THOUGHTS_INTERVAL_S") or THOUGHTS_INTERVAL_S),
        thoughts_cap=int(_get("LUMI_THOUGHTS_CAP") or THOUGHTS_CAP),
        thoughts_spoken_ratio=float(_get("LUMI_THOUGHTS_SPOKEN_RATIO") or THOUGHTS_SPOKEN_RATIO),
        thoughts_show=(_get("LUMI_THOUGHTS_SHOW") or "hidden").strip().lower(),
        thoughts_context=(_get("LUMI_THOUGHTS_CONTEXT") or "lean").strip().lower(),
        thought_tools=(_get("LUMI_THOUGHT_TOOLS") or "off").strip().lower() in _TRUTHY,  # v0.33, off
        thought_journal=(_get("LUMI_THOUGHT_JOURNAL") or "off").strip().lower() in _TRUTHY,  # v0.33
        thought_wiki=(_get("LUMI_THOUGHT_WIKI") or "off").strip().lower() in _TRUTHY,  # v0.33
        thought_news=(_get("LUMI_THOUGHT_NEWS") or "off").strip().lower() in _TRUTHY,  # v0.33
        thought_web=(_get("LUMI_THOUGHT_WEB") or "off").strip().lower() in _TRUTHY,  # v0.33
        thought_prompt=(_get("LUMI_THOUGHT_PROMPT") or "off").strip().lower() in _TRUTHY,  # v0.33
        thought_image=(_get("LUMI_THOUGHT_IMAGE") or "off").strip().lower() in _TRUTHY,  # v0.33
        thought_imagine_cap=int(_get("LUMI_THOUGHT_IMAGINE_CAP") or 1),  # v0.33 %imagine paid sub-cap
        thought_surface=(_get("LUMI_THOUGHT_SURFACE") or "off").strip().lower() in _TRUTHY,  # v0.33
        bridge=(_get("LUMI_BRIDGE") or "off").strip().lower() in _TRUTHY,  # v0.13, off by default
        inbox_path=Path(ib) if (ib := _get("LUMI_INBOX_PATH")) else data_root / "inbox.jsonl",
        outbox_path=Path(ob) if (ob := _get("LUMI_OUTBOX_PATH")) else data_root / "outbox.jsonl",
        telegram_token=(_get("LUMI_TELEGRAM_TOKEN") or "").strip(),
        telegram_allowlist=_parse_id_list(_get("LUMI_TELEGRAM_ALLOWLIST")),
        telegram_flush_s=int(_get("LUMI_TELEGRAM_FLUSH_S") or 2),
        telegram_batch=int(_get("LUMI_TELEGRAM_BATCH") or 5),
        telegram_catchup_h=int(_get("LUMI_TELEGRAM_CATCHUP_H") or 24),
        telegram_photo=_parse_probability(_get("LUMI_TELEGRAM_PHOTO")),
        telegram_voice=(_get("LUMI_TELEGRAM_VOICE") or "off").strip().lower() in _TRUTHY,
        telegram_stt=(_get("LUMI_TELEGRAM_STT") or "off").strip().lower() in _TRUTHY,  # v0.26.x, off by default
        voice=(_get("LUMI_VOICE") or "off").strip().lower() in _TRUTHY,
        elevenlabs_api_key=(_get("ELEVENLABS_API_KEY") or "").strip(),
        voice_id=(_get("LUMI_VOICE_ID") or "").strip(),
        voice_model=(_get("LUMI_VOICE_MODEL") or "eleven_multilingual_v2").strip(),
        voice_skip_missed=(_get("LUMI_VOICE_SKIP_MISSED") or "off").strip().lower() in _TRUTHY,
        voice_sentences=(_get("LUMI_VOICE_SENTENCES") or "off").strip().lower() in _TRUTHY,  # v1.4

        dictation=(_get("LUMI_DICTATION") or "off").strip().lower() in _TRUTHY,  # v0.26, off by default
        stt_provider=(_get("LUMI_STT_PROVIDER") or "deepgram").strip().lower(),
        stt_model=(_get("LUMI_STT_MODEL") or "").strip(),
        stt_lang=(_get("LUMI_STT_LANG") or "uk").strip(),
        stt_device=(_get("LUMI_STT_DEVICE") or "").strip(),
        listen_flag_path=Path(lf) if (lf := _get("LUMI_LISTEN_FLAG")) else data_root / "listen.flag",
        voice_endpoint_ms=int(_get("LUMI_VOICE_ENDPOINT_MS") or 500),
        voice_out_device=(_get("LUMI_VOICE_OUT_DEVICE") or "").strip(),
        voice_first_clause_words=int(_get("LUMI_VOICE_FIRST_CLAUSE_WORDS") or 8),
        voice_reconnect=int(_get("LUMI_VOICE_RECONNECT") or 3),
        mode_set=(lambda m: m if m in ("text", "voice") else "text")(
            (_get("LUMI_MODE_SET") or "text").strip().lower()),
        deepgram_api_key=(_get("DEEPGRAM_API_KEY") or "").strip(),
        closeness_tuning=closeness_tuning,
        face_signal=Path(face_env) if (face_env := _get("LUMI_FACE_SIGNAL")) else None,
        face_idle=float(idle_env) if (idle_env := _get("LUMI_FACE_IDLE_SECONDS")) else 120.0,
        api_key=_get("ANTHROPIC_API_KEY"),
        openai_api_key=(_get("OPENAI_API_KEY") or "").strip(),
        deepseek_api_key=(_get("DEEPSEEK_API_KEY") or "").strip(),
        gemini_api_key=(_get("GEMINI_API_KEY") or "").strip(),
        minimax_api_key=(_get("MINIMAX_API_KEY") or "").strip(),
        llm_base_url=(_get("LUMI_LLM_BASE_URL") or "").strip(),
        openai_responses=(_get("LUMI_OPENAI_RESPONSES") or "auto").strip().lower(),
        openai_reasoning_summary=(_get("LUMI_OPENAI_SUMMARY") or "auto").strip().lower(),
    )
