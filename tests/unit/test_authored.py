"""v5.6 (LUMI-366): her authored texts — the allowlist, an instance's own copy read instead of the code's file, and the
check each text must pass (its own loader's)."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import authored as au
from core.closeness import load_levels
from core.config import Config, load_config
from core.schedule import parse_schedule_yaml
from core.scheduler import Scheduler, scheduled_text

PATHS = [f.path for f in au.FILES]
WITH_FIELD = [f for f in au.FILES if f.config_field]


def shipped(path: str) -> str:
    return (au.REPO_ROOT / path).read_text(encoding="utf-8")


def copy(folder, path: str, text: str):
    target = folder / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


# --- the allowlist ---------------------------------------------------------------------------------------------------


def test_the_allowlist_is_the_owners_twelve():
    assert set(PATHS) == {
        "core/canon/lili.md", "core/inner_voice.md", "core/styles.md", "core/emoji.md", "core/natal.md",
        "core/closeness.md", "core/nudges.md", "core/think_seeds.md", "core/think_seeds2.md", "core/voice_tags.md",
        "core/agora_room.md", "core/agora_initiative.md"}
    assert all((au.REPO_ROOT / p).is_file() for p in PATHS)


@pytest.mark.parametrize("path", ["core/agent.py", "core/inner_voice_trace.md", "core/canon/lili_bak.md",
                                  "../secrets.yaml", "core/../secrets.yaml", "/etc/passwd", "core/schedule.yaml", ""])
def test_nothing_outside_the_allowlist(tmp_path, path):
    with pytest.raises(ValueError):
        au.resolve(path, tmp_path)
    with pytest.raises(ValueError):
        au.check(path, "text")


# --- the overlay -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("f", WITH_FIELD, ids=lambda f: f.path)
def test_an_instances_copy_is_read_instead_of_the_codes_file(tmp_path, f):
    def used() -> str:
        return str(getattr(load_config(load_env=False, settings_dir=tmp_path, environ={}), f.config_field))

    assert used() == str(au.REPO_ROOT / f.path)  # no copy
    target = copy(tmp_path / "authored", f.path, shipped(f.path) + "\n")
    assert used() == str(target)
    target.unlink()  # the folder stays, empty
    assert used() == str(au.REPO_ROOT / f.path)


def _broken_closeness() -> str:
    return shipped("core/closeness.md").split("## 5.")[0]


@pytest.mark.parametrize(("path", "data", "why"), [
    ("core/canon/lili.md", "канон".encode("cp1251"), "isn't valid UTF-8"),
    ("core/closeness.md", _broken_closeness().encode(), "no level 5"),
])
def test_a_copy_broken_by_hand_is_not_read_and_is_named_with_its_reason(tmp_path, path, data, why):
    """Code review #2: such a copy stopped the server at boot, which then restarted in a loop."""
    folder = tmp_path / "authored"
    copy(folder, path, "").write_bytes(data)
    cfg = load_config(load_env=False, settings_dir=tmp_path, environ={})
    assert getattr(cfg, au.BY_PATH[path].config_field) == au.REPO_ROOT / path
    (named, reason), = au.broken(cfg.authored_dir).items()
    assert named == path and why in reason
    copy(folder, path, shipped(path) + "\n")
    assert au.broken(folder) == {} == au.broken(None)


def test_a_copy_that_cant_be_read_is_not_read(tmp_path, monkeypatch):
    folder = tmp_path / "authored"
    target, real = copy(folder, "core/think_seeds.md", "%wonder про море\n"), Path.read_text

    def read_text(self, *a, **kw):
        if self == target:
            raise PermissionError(13, "Permission denied")
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", read_text)
    assert au.resolve_seeds("core/think_seeds.md", folder) == "core/think_seeds.md"
    assert au.broken(folder) == {"core/think_seeds.md": "it can't be read: Permission denied"}


def test_a_setting_that_names_the_releases_own_file_still_means_the_copy_isnt_read(tmp_path):
    """Code review #22: `persona.canon_path: core/canon/lili.md` was taken for no setting at all."""
    path = "core/canon/lili.md"
    copy(tmp_path / "authored", path, shipped(path) + "\n")
    (tmp_path / "settings.yaml").write_text(f"persona:\n  canon_path: {au.REPO_ROOT / path}\n", encoding="utf-8")
    cfg = load_config(load_env=False, settings_dir=tmp_path, environ={})
    assert cfg.canon_path == au.REPO_ROOT / path and "a setting names another file" in au.unread(path, cfg)
    assert au.unread("core/styles.md", cfg) is None


def test_a_path_setting_wins_over_the_copy(tmp_path):
    for path in PATHS:
        copy(tmp_path / "authored", path, shipped(path) + "\n")
    (tmp_path / "settings.yaml").write_text(
        "persona:\n  canon_path: /x/canon.md\n  inner_voice_file: /x/iv.md\n  styles_path: /x/st.md\n"
        "  emoji_path: /x/em.md\nmood:\n  natal_path: /x/na.md\ncloseness:\n  path: /x/cl.md\n"
        "nudge:\n  path: /x/nu.md\nthoughts:\n  seeds_path: /x/se.md\n", encoding="utf-8")
    cfg = load_config(load_env=False, settings_dir=tmp_path, environ={})
    assert [str(p) for p in (cfg.canon_path, cfg.inner_voice_path, cfg.styles_path, cfg.emoji_path, cfg.natal_path,
                             cfg.closeness_path, cfg.nudge_path, cfg.think_seeds_path)] == [
        "/x/canon.md", "/x/iv.md", "/x/st.md", "/x/em.md", "/x/na.md", "/x/cl.md", "/x/nu.md", "/x/se.md"]
    assert au.unread("core/canon/lili.md", cfg) == "a setting names another file: /x/canon.md"


def test_a_process_without_settings_files_has_no_overlay():
    cfg = load_config(load_env=False)
    assert cfg.authored_dir is None and Config().authored_dir is None
    for f in WITH_FIELD:
        assert getattr(cfg, f.config_field) == getattr(Config(), f.config_field) == au.REPO_ROOT / f.path


@pytest.mark.parametrize("path", ["core/think_seeds.md", "core/think_seeds2.md"])
def test_a_seeds_row_fires_and_shows_the_copys_lines(tmp_path, path):
    folder = tmp_path / "authored"
    copy(folder, path, "%wonder про море\n")
    (entry,) = parse_schedule_yaml(f"schedule:\n  - {{name: muse, seeds: {path}, every: 1h}}")
    assert scheduled_text(entry, {}, authored=folder) == "%wonder про море"
    assert scheduled_text(entry, {}, authored=tmp_path / "none") != "%wonder про море"
    view = Scheduler([entry], tmp_path / "s.state", authored=folder).view(
        datetime(2026, 12, 24, 12, 0))
    assert view["entries"][0]["seed_lines"] == ["%wonder про море"]
    # a row's own file outside the allowlist is read as written
    own = copy(tmp_path, "mine.md", "%think про дощ\n")
    assert scheduled_text(replace(entry, seeds=str(own)), {}, authored=folder) == "%think про дощ"


# --- the checks ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", PATHS)
def test_every_shipped_text_passes_its_own_check(path):
    text = shipped(path)
    c = au.check(path, text)
    assert c.problems == [] and c.warnings == [] and c.found
    assert au.normalize(text) == text


def _without(path: str, start: str) -> str:
    return "\n".join(line for line in shipped(path).splitlines() if not line.startswith(start))


@pytest.mark.parametrize(("path", "text", "says"), [
    ("core/canon/lili.md", " \n", "empty"),
    ("core/canon/lili.md", "а" * 40_000, "at most 64 KB"),
    ("core/canon/lili.md", "Я\0", "NUL"),
    ("core/inner_voice.md", "Подумай перед відповіддю.", "<think>"),
    ("core/closeness.md", _without("core/closeness.md", "## 5."), "no level 5"),
    ("core/closeness.md", shipped("core/closeness.md") + "\n## 6. Шоста\nтекст\n", "unknown level 6"),
    ("core/emoji.md", _without("core/emoji.md", "doubt"), "no emoji for doubt"),
    ("core/natal.md", "Сонце в Раку", "birth date"),
    ("core/natal.md", "Сонце в Раку", "cycle anchor"),
    ("core/natal.md", "# лише коментар", "only comment lines"),
    ("core/styles.md", "# лише коментар", "no style left"),
    ("core/styles.md", "## тепла\nтекст\n\n## мега\n= тепла, нема-такої\n", "`нема-такої`"),
    ("core/think_seeds.md", "%think про дощ\nпросто рядок\n", "`просто рядок`"),
    ("core/think_seeds2.md", "%dance полька\n", "not a directive of hers"),
    ("core/think_seeds.md", "# лише коментар\n", "nothing to pick from"),
    ("core/nudges.md", "# лише коментар\n", "nothing to pick from"),
    ("core/voice_tags.md", "Говори тепло.", "no tag left"),
    ("core/agora_room.md", "# лише коментар", "no rule"),
])
def test_a_broken_text_is_refused_with_its_reason(path, text, says):
    c = au.check(path, text)
    assert not c.ok and any(says in p for p in c.problems), c.problems


def test_a_level_written_twice_is_refused_and_a_byte_order_mark_goes():
    """Code review #23: the second one won without a word; the mark hid the first heading from the loader."""
    text = shipped("core/closeness.md")
    twice = text + "\n## 3. ще раз\nінший текст\n"
    assert "level 3 is there more than once" in "; ".join(au.check("core/closeness.md", twice).problems)
    assert au.check("core/closeness.md", text).problems == [] and au.normalize("\ufeff" + text) == text


def test_the_missing_level_really_is_missing_for_the_loader(tmp_path):
    four = copy(tmp_path, "c.md", _without("core/closeness.md", "## 5."))
    assert sorted(load_levels(four)) == [1, 2, 3, 4]


def test_an_unknown_placeholder_is_a_warning_and_comments_are_not_read():
    c = au.check("core/think_seeds.md", "# {topic} — про що\n%think {recent}\n%think {vibe}\n")
    assert c.ok and c.warnings == ["unknown placeholder {vibe} — it stays as written"] and c.found == "2 lines"
    assert au.check("core/canon/lili.md", "# Я {vibe}\n").warnings  # in the canon a `#` line is a heading


def test_tokens_and_line_ends():
    assert au.tokens("а" * 280) == 100 and au.tokens("") == 0
    assert au.normalize("a\r\nb\rc") == "a\nb\nc" and au.normalize("a\n\n") == "a\n\n"


# --- is it read? -----------------------------------------------------------------------------------------------------


def _cfg(**kw):
    return Config(**kw)


@pytest.mark.parametrize(("path", "cfg", "says"), [
    ("core/canon/lili.md", _cfg(), None),
    ("core/inner_voice.md", _cfg(inner_voice=False), "persona.inner_voice is off"),
    ("core/inner_voice.md", _cfg(inner_voice=True, reasoning=False), "model.reasoning is off"),
    ("core/inner_voice.md", _cfg(inner_voice=True, reasoning=True), None),
    ("core/natal.md", _cfg(mood=False, biorhythms=False, cycle=False), "mood.enabled is off"),
    ("core/natal.md", _cfg(mood=False, biorhythms=True, cycle=False), None),  # code review #21: they read its dates
    ("core/natal.md", _cfg(mood=False, biorhythms=False, cycle=True), None),
    ("core/voice_tags.md", _cfg(telegram_voice=True, voice_model="eleven_multilingual_v2"), "doesn't perform tags"),
    ("core/voice_tags.md", _cfg(telegram_voice=True, voice_model="eleven_v4_turbo"), None),
    ("core/nudges.md", _cfg(idle_nudge=True, scheduler=True), "the scheduler runs instead"),
    ("core/nudges.md", _cfg(idle_nudge=True, scheduler=False), None),
    ("core/think_seeds.md", _cfg(scheduler=True), "no schedule row"),
    ("core/think_seeds.md", _cfg(scheduler=False, thoughts=True), None),
    ("core/think_seeds2.md", _cfg(scheduler=False), "scheduler.enabled is off"),
    ("core/agora_room.md", _cfg(agora=False), "agora.enabled is off"),
    ("core/agora_initiative.md", _cfg(agora=True, agora_initiative=False), "agora.initiative is off"),
])
def test_whether_an_instance_reads_a_text(path, cfg, says):
    why = au.unread(path, cfg)
    assert (why is None) if says is None else (why is not None and says in why), why


def test_a_seeds_text_is_read_through_the_rows_that_are_on():
    cfg = _cfg(scheduler=True, think_seeds_path="/x/other.md")  # the setting is for the idle think only
    row = {"name": "muse", "seeds": "core/think_seeds.md"}
    assert au.unread("core/think_seeds.md", cfg, [row]) is None
    assert "no schedule row" in au.unread("core/think_seeds.md", cfg, [row | {"enabled": False}])


# --- the readers -----------------------------------------------------------------------------------------------------


def test_the_brain_and_the_panels_run_now_use_the_copies(tmp_path):
    from admin.schedule import run_line
    from server.brain import BrainHost

    folder = tmp_path / "authored"
    copy(folder, "core/think_seeds.md", "%wonder про море\n")
    assert run_line({"name": "s", "seeds": "core/think_seeds.md", "idle": "1h"}, authored=folder) == "%wonder про море"
    service = SimpleNamespace(core=SimpleNamespace(clock=lambda: None), schedule_view=None)
    cfg = Config(scheduler=True, authored_dir=folder, schedule_state_path=tmp_path / "s.state")
    host = BrainHost(service, cfg, clock=lambda: datetime(2026, 12, 24, 12, 0))
    assert host._authored == folder and host._scheduler._authored == folder
