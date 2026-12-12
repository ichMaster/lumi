"""v5.5 LUMI-362 — the panel's models (``admin/models.py``): what the settings say, resolved by ``core.config``'s own
precedence from the instance's files only; the stack the core would boot with them (``Core.model_roles``'s own);
running vs the settings with the reason a role differs; the keys named, never shown; the prices; the switch — the
settings a Save writes and the command a switch "now" sends, each refused with its reason. Fixture folders under
``tmp_path`` only; no network, no model call."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta

import pytest

from admin import models as md
from core import settings as st
from server.models import MODEL_ROLES, REPLY_STACK

GEMINI = "g-GEMINI-SECRET-0002xx"
ANTHROPIC = "sk-ant-ANTHROPIC-SECRET-0003"


def _folder(tmp_path, settings: str = "", secrets: str = ""):
    (tmp_path / st.SETTINGS_FILE).write_text(settings, encoding="utf-8")
    (tmp_path / st.SECRETS_FILE).write_text(secrets, encoding="utf-8")
    os.chmod(tmp_path / st.SECRETS_FILE, 0o600)
    return tmp_path


def _cfg(tmp_path, settings: str = "", secrets: str = ""):
    cfg, problem = md.settings_config(_folder(tmp_path, settings, secrets))
    assert problem is None
    return cfg


KEYS_GEMINI = {"gemini": True}
KEYS_ALL = {p: True for p in md.PROVIDER_KEYS}


# --- what the settings say ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("settings", [
    "",                                                                             # no model section: the defaults
    "model:\n  profile: gemini\n",                                                  # a profile boots the stack
    "model:\n  profile: anthropic\n  think: claude-haiku-4-5-20251001\n",           # a per-field key beats it
    "model:\n  provider: gemini\n  reply: gemini-2.5-pro\n  think: claude-sonnet-5\n",  # no profile, foreign engine
    "model:\n  profile: nope\n",                                                    # an unknown profile: env mode
])
def test_1_the_boot_stack_is_the_one_the_core_runs_from_the_same_settings(tmp_path, settings):
    from core.agent import build_core
    from core.llm import MockLLMClient
    from state.local_store import JsonRepository

    cfg = _cfg(tmp_path, settings)
    core = build_core(config=cfg, llm=MockLLMClient(), repository=JsonRepository(tmp_path / "s.json"))
    assert md.boot_stack(cfg) == core.model_roles()


def test_2_a_per_field_key_beats_the_profile_and_a_foreign_engine_has_no_tiers(tmp_path):
    (tmp_path / "a").mkdir()
    stack = md.boot_stack(_cfg(tmp_path / "a", "model:\n  profile: anthropic\n  think: claude-haiku-4-5-20251001\n"))
    assert stack["profile"] == "anthropic" and stack["reply"] == "claude-opus-4-8"
    assert stack["think"] == "claude-haiku-4-5-20251001"  # the expert's key, not the profile's sonnet
    (tmp_path / "b").mkdir()
    raw = md.boot_stack(_cfg(tmp_path / "b", "model:\n  provider: gemini\n  reply: gemini-2.5-pro\n"
                                             "  think: claude-sonnet-5\n"))
    assert raw["profile"] is None
    assert {raw[k] for k in ("think", "mood", "housekeeping", "voice")} == {"gemini-2.5-pro"}  # a Claude id never


def test_3_the_settings_are_read_from_the_files_never_the_panels_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LUMI_MODEL", "env-model-of-the-panel")
    monkeypatch.setenv("LUMI_MODEL_PROFILE", "openai")
    monkeypatch.setenv("LUMI_AGORA_MODEL", "env-room-model")
    cfg = _cfg(tmp_path, "model:\n  profile: gemini\n")
    assert cfg.model_profile == "gemini" and cfg.model == "gemini-3.1-pro-preview"
    assert cfg.agora_model == "gemini-2.5-flash"


def test_4_settings_that_would_stop_the_instance_are_a_problem_never_a_crash(tmp_path):
    cfg, problem = md.settings_config(_folder(tmp_path, "memory:\n  window: [oops\n"))
    assert cfg is None and problem
    out = md.view("dev", None, None, keys={}, problem=problem, error="unreachable")
    assert out["settings_problem"] == problem and out["reachable"] is False and out["error"] == "unreachable"
    assert [r["role"] for r in out["roles"]] == list(MODEL_ROLES)
    assert all(r["settings"] is None and r["running"] is None and not r["differs"] and r["options"] == []
               for r in out["roles"])
    assert out["profiles"] == [] and out["aliases"] == []


def test_5_every_role_saves_to_a_key_of_the_schema():
    assert set(md.ROLE_KEYS) == set(MODEL_ROLES)
    assert all(st.lookup(key) is not None for key in md.ROLE_KEYS.values())
    assert all(st.lookup(key) is not None and st.lookup(key).secret for key in md.PROVIDER_KEYS.values())


# --- running vs the settings ------------------------------------------------------------------------------------


def _running(cfg, **switch):
    """The instance's GET /v1/models answer: what the settings say, with a switch applied to the reply stack."""
    out = md.configured_roles(cfg)
    for r in out["roles"]:
        if r["role"] in switch:
            r["provider"], r["model"] = switch[r["role"]]
    if "profile" in switch:
        out["profile"] = switch["profile"]
    return out


def test_6_the_same_stack_differs_nowhere(tmp_path):
    cfg = _cfg(tmp_path, "model:\n  profile: anthropic\n")
    out = md.view("dev", _running(cfg), cfg, keys=KEYS_ALL, saved_since_start=False)
    assert out["reachable"] is True and out["profile"] == {"running": "anthropic", "settings": "anthropic"}
    assert [r["role"] for r in out["roles"]] == list(MODEL_ROLES)
    assert not any(r["differs"] or r["why"] for r in out["roles"])
    assert [p["name"] for p in out["profiles"] if p["settings"]] == ["anthropic"]
    assert [p["name"] for p in out["profiles"] if p["running"]] == ["anthropic"]
    assert [r["role"] for r in out["roles"] if r["now_switch"]] == ["reply"]


@pytest.mark.parametrize(("saved", "why"), [(False, "runtime"), (True, "saved"), (None, "unknown")])
def test_7_a_differing_reply_says_whether_a_switch_or_a_saved_change_made_it(tmp_path, saved, why):
    cfg = _cfg(tmp_path, "model:\n  profile: anthropic\n")
    running = _running(cfg, reply=("gemini", "gemini-3.1-pro-preview"), profile=None)
    out = md.view("dev", running, cfg, keys=KEYS_ALL, saved_since_start=saved)
    by = {r["role"]: r for r in out["roles"]}
    assert by["reply"]["differs"] is True and by["reply"]["why"] == why
    assert by["reply"]["running"]["model"] == "gemini-3.1-pro-preview"
    assert by["reply"]["settings"]["model"] == "claude-opus-4-8"
    assert not any(by[r]["differs"] for r in MODEL_ROLES if r != "reply")


def test_8_outside_the_reply_stack_a_difference_is_always_a_saved_change(tmp_path):
    cfg = _cfg(tmp_path, "agora:\n  model: gemini-2.5-pro\n")
    running = _running(cfg, room=("gemini", "gemini-2.5-flash"))
    out = md.view("dev", running, cfg, keys=KEYS_ALL, saved_since_start=False)  # no command switches the room
    by = {r["role"]: r for r in out["roles"]}
    assert by["room"]["differs"] is True and by["room"]["why"] == "saved"
    assert "room" not in REPLY_STACK


def test_9_an_unreachable_instance_still_shows_what_its_settings_say(tmp_path):
    cfg = _cfg(tmp_path, "model:\n  profile: gemini\n")
    out = md.view("prod", None, cfg, keys=KEYS_GEMINI, error="HTTP 502")
    assert out["reachable"] is False and out["error"] == "HTTP 502"
    by = {r["role"]: r for r in out["roles"]}
    assert by["reply"]["running"] is None and by["reply"]["settings"]["model"] == "gemini-3.1-pro-preview"
    assert not any(r["differs"] for r in out["roles"])
    assert out["profile"] == {"running": None, "settings": "gemini"}


# --- the keys and the prices --------------------------------------------------------------------------------------


def test_10_a_key_is_named_as_set_or_not_never_shown(tmp_path):
    root = _folder(tmp_path, "model:\n  profile: gemini\n",
                   f"providers:\n  gemini_api_key: '{GEMINI}'\n  anthropic_api_key: '{ANTHROPIC}'\n"
                   "server:\n  token: 'tok-SERVER-SECRET-0009'\n")
    cfg, _ = md.settings_config(root)
    keys = md.keys_set(root)
    assert keys["gemini"] is True and keys["anthropic"] is True and keys["openai"] is False
    out = md.view("dev", _running(cfg), cfg, keys=keys, saved_since_start=False)
    raw = json.dumps(out)
    assert GEMINI not in raw and ANTHROPIC not in raw and "tok-SERVER-SECRET" not in raw
    assert out["keys"]["openai"] == {"set": False, "env": "OPENAI_API_KEY"}
    assert out["keys"]["gemini"] == {"set": True, "env": "GEMINI_API_KEY"}
    assert "google" not in out["keys"]  # the image provider's name for the Gemini key: one row
    openai = next(p for p in out["profiles"] if p["name"] == "openai")
    assert openai["key_set"] is False and openai["key_env"] == "OPENAI_API_KEY"


def test_11_an_unreadable_secrets_file_means_no_key_is_set(tmp_path):
    root = _folder(tmp_path, "", "providers:\n  gemini_api_key: [oops\n")
    assert not any(md.keys_set(root).values())


def test_12_each_option_carries_its_price_or_none_when_no_row_matches():
    assert md.price("reply", "gemini", "gemini-2.5-flash") == {"input": 0.3, "output": 2.5, "per": "1M tokens"}
    assert md.price("reply", "openai", "a-model-with-no-row") is None  # never the file's default estimate
    assert md.price("pictures", "gemini", "gemini-2.5-flash-image")["per"] == "images"
    assert md.price("voice", "elevenlabs", "eleven_v3")["per"] == "chars"
    assert md.price("recognition", "deepgram", "nova-3")["per"] == "audio_s"
    assert md.price("embeddings", "local", "intfloat/multilingual-e5-small") is None
    web = md.price("web_lookup", "gemini", "gemini-2.5-flash")  # its tokens and the search fee per request
    assert web["input"] == 0.3 and web["search"] == {"usd": 0.035, "per": "requests", "size": 1.0}
    assert md.price("reply", "anthropic", None) is None


def test_13_options_stay_on_the_client_a_role_can_run_on(tmp_path):
    cfg = _cfg(tmp_path, "model:\n  profile: anthropic\n")
    out = md.view("dev", _running(cfg), cfg, keys={"anthropic": True}, saved_since_start=False)
    by = {r["role"]: r for r in out["roles"]}
    reply = {(o["provider"], o["model"]) for o in by["reply"]["options"]}
    assert ("gemini", "gemini-3.1-pro-preview") in reply and ("anthropic", "claude-opus-4-8") in reply
    assert {o["provider"] for o in by["think"]["options"]} == {"anthropic"}  # a tier: the reply's client only
    assert {o["provider"] for o in by["room"]["options"]} == {"gemini"}
    assert {o["provider"] for o in by["tool_step"]["options"]} <= {"anthropic"}
    gem = next(o for o in by["reply"]["options"] if o["provider"] == "gemini")
    assert gem["key_set"] is False and gem["key_env"] == "GEMINI_API_KEY"


# --- the switch -----------------------------------------------------------------------------------------------------


def test_14_a_save_writes_the_profile_or_the_roles_own_key(tmp_path):
    cfg = _cfg(tmp_path, "model:\n  profile: anthropic\n")
    assert md.save_changes(cfg, KEYS_ALL, profile="Gemini") == {"model.profile": "gemini"}
    assert md.save_changes(cfg, KEYS_ALL, role="reply", provider="anthropic", model="claude-sonnet-5") == {
        "model.reply": "claude-sonnet-5"}  # the reply's own key: the stack stays on its provider
    assert md.save_changes(cfg, KEYS_ALL, role="think", provider="anthropic", model="claude-haiku-4-5-20251001") == {
        "model.think": "claude-haiku-4-5-20251001"}
    assert md.save_changes(cfg, KEYS_ALL, role="room", model="gemini-2.5-pro") == {"agora.model": "gemini-2.5-pro"}


@pytest.mark.parametrize(("kw", "reason"), [
    ({"profile": "gemini"}, "no key — set GEMINI_API_KEY in Secrets"),
    ({"role": "reply", "provider": "openai", "model": "gpt-5.5"}, "no key — set OPENAI_API_KEY in Secrets"),
    ({"role": "room", "model": "gemini-2.5-pro"}, "no key — set GEMINI_API_KEY in Secrets"),
    ({"profile": "nope"}, "unknown profile 'nope'"),
    ({"role": "nope", "model": "m"}, "unknown role 'nope'"),
    ({"role": "think", "provider": "gemini", "model": "gemini-2.5-flash"},
     "think runs on the reply's client — choose a model from anthropic"),
    ({"role": "room", "provider": "openai", "model": "gpt-5.5"},
     "room has only that client — choose a model from gemini"),
    ({"role": "reply", "provider": "anthropic", "model": ""}, "choose a model for reply"),
])
def test_15_a_save_the_instance_couldnt_run_is_refused_with_its_reason(tmp_path, kw, reason):
    cfg = _cfg(tmp_path, "model:\n  profile: anthropic\n")
    with pytest.raises(md.ModelsError, match=reason):
        md.save_changes(cfg, {"anthropic": True}, **kw)


def test_15b_a_reply_on_another_provider_is_refused_since_its_tiers_would_run_on_the_wrong_client(tmp_path):
    """v5.5 review #1: a Save of the reply on Anthropic beside a Gemini profile wrote ``model.provider: anthropic``
    while think, mood and housekeeping kept their Gemini models — every call of theirs failed on Anthropic's client.
    Moving the stack is a profile's Save."""
    cfg = _cfg(tmp_path, "model:\n  profile: gemini\n")
    with pytest.raises(md.ModelsError, match="the reply runs on gemini with think, mood and housekeeping — save a "
                                             "profile to move the stack to anthropic"):
        md.save_changes(cfg, KEYS_ALL, role="reply", provider="anthropic", model="claude-opus-4-8")
    assert md.save_changes(cfg, KEYS_ALL, role="reply", provider="Gemini", model="gemini-2.5-pro") == {
        "model.reply": "gemini-2.5-pro"}


def test_15c_a_profile_save_takes_back_the_model_keys_the_settings_set_since_each_would_win_over_it(tmp_path):
    """v5.5 review #1: a ``model.provider`` / ``model.reply`` / tier key in settings.yaml wins over the profile, so a
    profile's Save that left them would run a mixed stack; the Save removes them (``None`` = the key taken out)."""
    root = _folder(tmp_path, "model:\n  profile: gemini\n  provider: anthropic\n  reply: claude-opus-4-8\n"
                             "  think: ''\nagora:\n  model: gemini-2.5-pro\n")
    assert md.profile_keys_set(root) == ["model.provider", "model.reply"]  # the empty think is unset; agora isn't one
    cfg, _ = md.settings_config(root)
    assert md.save_changes(cfg, KEYS_ALL, profile="anthropic", set_keys=md.profile_keys_set(root)) == {
        "model.profile": "anthropic", "model.provider": None, "model.reply": None}
    assert md.save_changes(cfg, KEYS_ALL, profile="anthropic", set_keys=["agora.model"]) == {
        "model.profile": "anthropic"}  # only the profile's keys are ever taken back
    assert md.profile_keys_set(tmp_path / "missing") == []  # no settings file: nothing set


def test_16_a_switch_now_is_the_command_the_instance_already_has(tmp_path):
    cfg = _cfg(tmp_path, "model:\n  profile: anthropic\n")
    assert md.now_line(cfg, KEYS_ALL, profile="Gemini") == "/model-set gemini"
    assert md.now_line(cfg, KEYS_ALL, alias="opus") == "/model opus"
    assert md.now_line(cfg, KEYS_ALL, role="reply", provider="Gemini", model="gemini-2.5-flash") == (
        "/model gemini:gemini-2.5-flash")
    assert md.now_line(cfg, KEYS_ALL, provider="openai", model="gpt-5.5") == "/model openai:gpt-5.5"  # the reply


@pytest.mark.parametrize(("kw", "reason"), [
    ({"role": "think", "provider": "anthropic", "model": "x"}, "only Save changes think — or switch the profile now"),
    ({"role": "room", "model": "gemini-2.5-pro"}, "only Save changes room$"),
    ({"profile": "gemini"}, "no key — set GEMINI_API_KEY in Secrets"),
    ({"alias": "gpt"}, "no key — set OPENAI_API_KEY in Secrets"),
    ({"role": "reply", "provider": "anthropic", "model": ""}, "choose the reply's provider and model"),
])
def test_17_a_switch_now_no_command_can_make_is_refused(tmp_path, kw, reason):
    cfg = _cfg(tmp_path, "model:\n  profile: anthropic\n")
    with pytest.raises(md.ModelsError, match=reason):
        md.now_line(cfg, {"anthropic": True}, **kw)


# --- saved since the server started ------------------------------------------------------------------------------


def test_18_a_settings_file_newer_than_the_servers_start_is_a_saved_change(tmp_path):
    root = _folder(tmp_path, "model:\n  profile: anthropic\n")
    mtime = (root / st.SETTINGS_FILE).stat().st_mtime
    before = datetime.fromtimestamp(mtime, UTC) - timedelta(minutes=5)
    after = datetime.fromtimestamp(mtime, UTC) + timedelta(minutes=5)
    assert md.saved_since_start(root, before.isoformat().replace("+00:00", "Z")) is True
    assert md.saved_since_start(root, after.isoformat()) is False
    assert md.saved_since_start(root, None) is None
    assert md.saved_since_start(root, "0001-01-01T00:00:00Z") is None  # Docker's zero time: never started
    assert md.saved_since_start(root, "not a time") is None
    assert md.saved_since_start(tmp_path / "missing", after.isoformat()) is None
