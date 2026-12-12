"""The panel's models (v5.5, LUMI-362): which model each role of an instance runs **now** beside what its settings
say, the profiles and the aliases, the providers' keys (set or not — never a value) and each option's price; and the
switch — a profile or one role's model, saved as a v2.11 plan or applied now until the restart.

**What runs now** is the instance's own ``GET /v1/models`` (read with its token inside the panel's process). **What the
settings say** is :func:`core.config.load_config` over the instance's folder with an empty environment — the precedence
the instance boots with (a per-field ``model.*`` key beats the profile), never the panel's own environment — and the
stack the core would run from it (:func:`boot_stack`, ``Core._model_for``'s routing). The view model is pure over
those inputs; the routes in ``admin/app.py`` gather them.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from admin import edit as ed
from core import settings as st
from core import usage
from server.models import MODEL_ROLES, REPLY_STACK, models_answer

# The secret each provider needs (its setting key); a provider absent here needs none (local, whisper).
PROVIDER_KEYS = {
    "anthropic": "providers.anthropic_api_key", "openai": "providers.openai_api_key",
    "deepseek": "providers.deepseek_api_key", "minimax": "providers.minimax_api_key",
    "gemini": "providers.gemini_api_key", "google": "providers.gemini_api_key",
    "voyage": "providers.voyage_api_key", "elevenlabs": "voice.elevenlabs_api_key",
    "deepgram": "dictation.deepgram_api_key",
}

# The setting a Save of one role writes (the reply also writes ``model.provider``).
ROLE_KEYS = {
    "reply": "model.reply", "think": "model.think", "mood": "model.mood", "housekeeping": "model.housekeeping",
    "voice_register": "model.voice", "tool_step": "model.tool_step", "room": "agora.model", "web_lookup": "web.model",
    "pictures": "image.model", "embeddings": "recall.embed_model", "voice": "voice.model",
    "recognition": "dictation.stt_model",
}

# The roles whose provider a Save can't change: the tiers run on the reply's client; the tool step routes only on
# Anthropic; the room and the web lookup are Gemini clients.
FIXED_PROVIDER = {"tool_step": "anthropic", "room": "gemini", "web_lookup": "gemini"}
TIERS = ("think", "mood", "housekeeping", "voice_register")
# The paid unit each non-token role is priced by (core/pricing.yaml `units:`).
UNIT_SERVICE = {"pictures": "image", "voice": "tts", "recognition": "stt"}


class ModelsError(ed.EditError):
    """A switch the panel refuses — the reason, readable (an :class:`admin.edit.EditError`, so a Save refused here is
    the plan's refusal: a 409 and an audit line)."""


# --- reading ----------------------------------------------------------------------------------------------------


def settings_config(root: Path) -> tuple[Any, str | None]:
    """``(Config, None)`` — what the instance's files say, read with an empty environment — or ``(None, problem)``
    when its settings would stop it at start."""
    from core.config import load_config

    try:
        return load_config(load_env=False, settings_dir=Path(root), environ={}), None
    except st.SettingsError as exc:
        return None, str(exc).removeprefix("Lumi settings — ")
    except (OSError, ValueError) as exc:
        return None, f"the settings can't be read: {exc}"


# The keys a profile fills (core/config.py): set in settings.yaml, each one wins over the profile (v5.5 review #1).
PROFILE_KEYS = ("model.provider", "model.reply", "model.think", "model.mood", "model.housekeeping", "model.voice")


def profile_keys_set(root: Path) -> list[str]:
    """The model keys the instance's ``settings.yaml`` sets itself — each one wins over the profile."""
    try:
        flat = st.flatten(st.parse_mapping(ed.read_files(Path(root)).settings, st.SETTINGS_FILE) or {})
    except (st.SettingsError, OSError):
        return []
    return [k for k in PROFILE_KEYS if flat.get(k) not in (None, "")]


def keys_set(root: Path) -> dict[str, bool]:
    """Per provider whether the instance's ``secrets.yaml`` holds its key — never the value."""
    try:
        flat = st.flatten(st.parse_mapping(ed.read_files(Path(root)).secrets, st.SECRETS_FILE) or {})
    except (st.SettingsError, OSError):
        flat = {}
    return {p: bool(str(flat.get(k) or "").strip()) for p, k in PROVIDER_KEYS.items()}


def key_env(provider: str) -> str | None:
    """The name a provider's key goes by in the Secrets editor (``OPENAI_API_KEY``)."""
    key = PROVIDER_KEYS.get((provider or "").lower())
    setting = st.lookup(key) if key else None
    return setting.alias if setting is not None else None


def needs_key(provider: str | None) -> bool:
    return (provider or "").lower() in PROVIDER_KEYS


def boot_stack(cfg: Any) -> dict[str, Any]:
    """The reply stack a core built from ``cfg`` runs at start — ``Core.model_roles``'s shape. A startup profile is
    active only when it names a known profile; without one, on a provider other than Anthropic every tier is the
    reply model (``Core._model_for``'s provider guard)."""
    name = (cfg.model_profile or "").strip().lower()
    profile = name if name in {k.lower() for k in cfg.model_profiles} else None
    reply = cfg.model
    routed = profile is not None or not cfg.provider or cfg.provider == "anthropic"

    def tier(model: str) -> str:
        return (model or reply) if routed else reply

    voice = (cfg.model_voice or cfg.model_think or reply) if routed else reply
    return {"profile": profile, "provider": cfg.provider, "reply": reply, "think": tier(cfg.model_think),
            "mood": tier(cfg.model_mood), "housekeeping": tier(cfg.model_housekeeping), "voice": voice}


def configured_roles(cfg: Any) -> dict[str, Any]:
    """What the settings say, in ``GET /v1/models``'s shape: the boot stack and the start config's other roles."""
    stt = (cfg.stt_provider or "").strip().lower()
    stt_key = {"deepgram": cfg.deepgram_api_key, "elevenlabs": cfg.elevenlabs_api_key}.get(stt, "")
    dictation = stt == "whisper" or (stt in ("deepgram", "elevenlabs") and bool(stt_key))
    return models_answer(boot_stack(cfg), cfg, room=bool(cfg.agora), voice=bool(cfg.telegram_voice),
                         dictation=dictation)


# --- prices -----------------------------------------------------------------------------------------------------


def price(role: str, provider: str | None, model: str | None) -> dict[str, Any] | None:
    """An option's price from ``core/pricing.yaml``: tokens (USD per 1M input / output) for a model role — the web
    lookup's with its search fee (``search``) — the paid unit for pictures / the voice / the recognition; ``None`` when
    no row matches ("not priced" — the file's ``default`` estimate is never shown as a model's price)."""
    if not model:
        return None
    service = UNIT_SERVICE.get(role)
    if service is not None:
        prov = "google" if service == "image" and (provider or "") == "gemini" else (provider or "")
        return _unit(usage.unit_price(prov, service, model, mode="stream" if service == "stt" else ""))  # it streams
    if role == "embeddings":
        return None  # no embedding prices in core/pricing.yaml
    p = usage.pricing_for(model)
    if p is usage._DEFAULT_PRICING:  # noqa: SLF001 — the default only stands in for a model with no row
        return None
    out: dict[str, Any] = {"input": p.input, "output": p.output, "per": "1M tokens"}
    if role == "web_lookup":  # Grounding with Google Search: a fee per request on top of the tokens
        out["search"] = _unit(usage.unit_price("google", "search", model))
    return out


def _unit(row: Any) -> dict[str, Any] | None:
    return None if row is None else {"usd": row.usd, "per": row.per, "size": row.size}


# --- the view model -----------------------------------------------------------------------------------------------


def _pair(entry: dict | None) -> tuple[str | None, str | None]:
    return (entry or {}).get("provider"), (entry or {}).get("model")


def options(cfg: Any, role: str, current: list[tuple[str | None, str | None]], keys: dict[str, bool]
            ) -> list[dict[str, Any]]:
    """The models a role can be switched to: for the reply stack every model of the profiles and the aliases (a tier
    only its provider's); the tool step's Claude ones, the room's and the web lookup's Gemini ones; for the rest the
    models it has now. Each with its price and whether its provider's key is set."""
    seen: list[tuple[str, str]] = []

    def add(provider: str | None, model: str | None) -> None:
        if provider and model and (provider, model) not in seen:
            seen.append((provider, model))

    if role in REPLY_STACK or role in FIXED_PROVIDER:
        for p in cfg.model_profiles.values():
            for m in (p.reply, p.think, p.mood, p.housekeeping, p.voice):
                add(p.provider, m)
        for provider, model in cfg.model_aliases.values():
            add(provider, model)
    for provider, model in current:
        add(provider, model)
    fixed = FIXED_PROVIDER.get(role) or (cfg.provider if role in TIERS else None)
    out = []
    for provider, model in seen:
        if fixed and provider != fixed:
            continue
        out.append({"provider": provider, "model": model, "price": price(role, provider, model),
                    "key_set": (not needs_key(provider)) or keys.get(provider, False), "key_env": key_env(provider)})
    return out


def view(instance: str, running: dict | None, cfg: Any, *, keys: dict[str, bool], problem: str | None = None,
         error: str | None = None, saved_since_start: bool | None = None) -> dict[str, Any]:
    """The Models view of one instance. ``running`` is its ``GET /v1/models`` answer (``None`` when it couldn't be
    read — ``error`` says why); ``cfg`` what its settings say (``None`` with ``problem``); ``saved_since_start``
    whether its ``settings.yaml`` changed after its server started (``None`` unknown).

    A role whose running model differs from the settings is marked ``why``: ``saved`` — the settings changed and the
    restart applies them (always so outside the reply stack, which no command switches), ``runtime`` — a ``/model-set``
    or ``/model`` switch lasting until the restart, ``unknown`` when the server's start can't be told."""
    conf = configured_roles(cfg) if cfg is not None else None
    run_roles = {r["role"]: r for r in (running or {}).get("roles") or [] if isinstance(r, dict)}
    conf_roles = {r["role"]: r for r in (conf or {}).get("roles") or []}
    roles = []
    for role in MODEL_ROLES:
        now, says = run_roles.get(role), conf_roles.get(role)
        differs = now is not None and says is not None and _pair(now) != _pair(says)
        why = None
        if differs:
            if role not in REPLY_STACK or saved_since_start:
                why = "saved"
            else:
                why = "runtime" if saved_since_start is False else "unknown"
        current = [_pair(now), _pair(says)]
        roles.append({"role": role, "key": ROLE_KEYS[role], "now_switch": role == "reply",
                      "running": _entry(now), "settings": _entry(says), "differs": differs, "why": why,
                      "options": options(cfg, role, current, keys) if cfg is not None else []})
    profiles, aliases, active = [], [], None
    if cfg is not None:
        active = (cfg.model_profile or "").strip().lower() or None
        for name, p in sorted(cfg.model_profiles.items()):
            profiles.append({"name": name, "provider": p.provider, "reply": p.reply, "think": p.think,
                             "mood": p.mood, "housekeeping": p.housekeeping, "voice": p.voice or p.think,
                             "settings": name == active, "running": name == (running or {}).get("profile"),
                             "key_set": (not needs_key(p.provider)) or keys.get(p.provider, False),
                             "key_env": key_env(p.provider)})
        aliases = [{"alias": a, "provider": prov, "model": m} for a, (prov, m) in sorted(cfg.model_aliases.items())]
    providers = sorted({p for p in PROVIDER_KEYS if p != "google"})
    return {"instance": instance, "reachable": running is not None, "error": error, "settings_problem": problem,
            "profile": {"running": (running or {}).get("profile"), "settings": active},
            "roles": roles, "profiles": profiles, "aliases": aliases,
            "keys": {p: {"set": keys.get(p, False), "env": key_env(p)} for p in providers}}


def _entry(role: dict | None) -> dict[str, Any] | None:
    if role is None:
        return None
    return {"provider": role.get("provider"), "model": role.get("model"), "on": bool(role.get("on"))}


def saved_since_start(root: Path, started_at: str | None) -> bool | None:
    """Whether the instance's ``settings.yaml`` changed after its server started (``None`` when either is unknown)."""
    if not started_at:
        return None
    try:
        started = datetime.fromisoformat(str(started_at).replace("Z", "+00:00"))
        mtime = (Path(root) / st.SETTINGS_FILE).stat().st_mtime
    except (OSError, ValueError):
        return None
    if started.tzinfo is None or started.year < 2000:  # Docker's zero time: never started
        return None
    return mtime > started.timestamp()


# --- the switch -----------------------------------------------------------------------------------------------------


def _refuse_keyless(provider: str | None, keys: dict[str, bool]) -> None:
    if needs_key(provider) and not keys.get((provider or "").lower(), False):
        raise ModelsError(f"no key — set {key_env(provider) or provider} in Secrets")


def save_changes(cfg: Any, keys: dict[str, bool], *, profile: str | None = None, role: str | None = None,
                 provider: str | None = None, model: str | None = None, set_keys: list[str] | tuple = ()
                 ) -> dict[str, Any]:
    """The settings a Save writes: a profile → ``model.profile``, and the model keys the settings set (``set_keys``)
    taken back, since each would win over it; a role → its key. The reply stays on the stack's provider — think,
    mood, housekeeping and voice run on its client, so another provider is the profile's change (v5.5 review #1: a
    reply on Anthropic beside Gemini tiers failed every call of theirs). Refused, with the reason: an unknown profile
    or role, a provider without a key, a provider the role can't run on."""
    if profile is not None:
        name = profile.strip().lower()
        p = cfg.model_profiles.get(name)
        if p is None:
            raise ModelsError(f"unknown profile {profile!r} — one of {', '.join(sorted(cfg.model_profiles))}")
        _refuse_keyless(p.provider, keys)
        return {"model.profile": name} | {k: None for k in set_keys if k in PROFILE_KEYS}
    if role not in ROLE_KEYS:
        raise ModelsError(f"unknown role {role!r} — one of {', '.join(MODEL_ROLES)}")
    model = (model or "").strip()
    provider = (provider or "").strip().lower()
    if not model:
        raise ModelsError(f"choose a model for {role}")
    if role == "reply":
        if not provider:
            raise ModelsError("choose the reply's provider")
        _refuse_keyless(provider, keys)
        if provider != (cfg.provider or "").lower():
            raise ModelsError(f"the reply runs on {cfg.provider} with think, mood and housekeeping — save a profile "
                              f"to move the stack to {provider}")
        return {"model.reply": model}
    fixed = FIXED_PROVIDER.get(role) or (cfg.provider if role in TIERS else None)
    if fixed and provider and provider != fixed:
        why = "runs on the reply's client" if role in TIERS else "has only that client"
        raise ModelsError(f"{role} {why} — choose a model from {fixed}")
    _refuse_keyless(provider or fixed, keys)
    return {ROLE_KEYS[role]: model}


def now_line(cfg: Any, keys: dict[str, bool], *, profile: str | None = None, role: str | None = None,
             provider: str | None = None, model: str | None = None, alias: str | None = None) -> str:
    """The command a switch "now, until the restart" sends: ``/model-set <profile>``, or ``/model <alias>`` /
    ``/model <provider>:<model>`` for the reply (the role a switch now names when it names none). Another role →
    refused: only a Save changes it."""
    role = role or "reply"
    if profile is not None:
        name = profile.strip().lower()
        p = cfg.model_profiles.get(name) if cfg is not None else None
        if p is not None:
            _refuse_keyless(p.provider, keys)
        return f"/model-set {name}"
    if alias is not None:
        target = cfg.model_aliases.get(alias.strip().lower()) if cfg is not None else None
        if target is not None:
            _refuse_keyless(target[0], keys)
        return f"/model {alias.strip()}"
    if role != "reply":
        hint = " — or switch the profile now" if role in TIERS else ""
        raise ModelsError(f"only Save changes {role}{hint}")
    provider = (provider or "").strip().lower()
    model = (model or "").strip()
    if not provider or not model:
        raise ModelsError("choose the reply's provider and model")
    _refuse_keyless(provider, keys)
    return f"/model {provider}:{model}"
