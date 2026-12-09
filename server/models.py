"""The roles ``GET /v1/models`` reports (v5.5, LUMI-362) — one definition for the server's answer and the admin
panel's reading of an instance's settings. Pure: names only, never a key; no FastAPI, no model call."""

from __future__ import annotations

from typing import Any

from voice.stt import DEFAULT_STT_MODELS

# v5.5 (LUMI-362): the roles `GET /v1/models` reports, in order — the reply stack (the core's, switchable at runtime)
# first, then the roles the server's config fixes at the start.
MODEL_ROLES = ("reply", "think", "mood", "housekeeping", "voice_register", "tool_step", "room", "web_lookup",
               "pictures", "embeddings", "voice", "recognition")
REPLY_STACK = ("reply", "think", "mood", "housekeeping", "voice_register")


def models_answer(running: dict[str, Any], cfg: Any = None, *, room: bool = False, voice: bool = False,
                  dictation: bool = False) -> dict[str, Any]:
    """``GET /v1/models``: ``{profile, roles: [{role, provider, model, on}]}`` — the reply stack as the core runs it
    now (``Core.model_roles``), the other roles from ``cfg``, the config the server started with (``None`` → those
    roles unknown and off). ``room`` / ``voice`` / ``dictation``: whether the space, her voice and the recognizer are
    on. Names only — a key, a token or a secret is never part of it."""
    provider = running.get("provider")
    stack = {"reply": running.get("reply"), "think": running.get("think"), "mood": running.get("mood"),
             "housekeeping": running.get("housekeeping"), "voice_register": running.get("voice")}
    roles = [{"role": r, "provider": provider, "model": stack[r], "on": True} for r in REPLY_STACK]

    def role(name: str, prov: str | None, model: str | None, on: bool) -> None:
        roles.append({"role": name, "provider": prov or None, "model": model or None, "on": bool(on)})

    if cfg is None:
        for name in MODEL_ROLES[len(REPLY_STACK):]:
            role(name, None, None, False)
    else:
        stt = str(cfg.stt_provider or "").strip().lower()
        role("tool_step", "anthropic", cfg.model_tool_step, cfg.tool_step_routing)
        role("room", "gemini", cfg.agora_model, room)
        role("web_lookup", "gemini", cfg.web_lookup_model, cfg.web_lookup)
        role("pictures", cfg.image_provider, cfg.image_model, cfg.image)
        role("embeddings", cfg.embed_provider, cfg.embed_model, cfg.recall)
        role("voice", "elevenlabs", cfg.voice_model, voice)
        role("recognition", stt, cfg.stt_model or DEFAULT_STT_MODELS.get(stt), dictation)
    return {"profile": running.get("profile"), "roles": roles}
