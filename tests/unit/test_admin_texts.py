"""v5.6 LUMI-368 — the panel's plans over her authored texts: a copy and the release text it was made from, drift,
history and rollback, the patch, what the instance adds to a plan."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from admin import edit as ed
from admin import texts as tx
from admin.models import settings_config
from core.authored import BY_PATH, REPO_ROOT

NUDGES = "core/nudges.md"
SEEDS = "core/think_seeds.md"
OLD = tx.Release("v5.6.0", "один\nдва\nтри\n")
NEW = tx.Release("v5.7.0", "один\nдва з половиною\nтри\n")
MINE = "один\nдва\nтри мої\n"


def copy_of(root: Path, path: str = NUDGES) -> Path:
    return root / "authored" / path


def save(root: Path, text: str = MINE, release: tx.Release = OLD, **kw) -> dict:
    return tx.plan_save(root, NUDGES, text, release, **kw).write(None)


# --- a save --------------------------------------------------------------------------------------------------------


def test_a_first_save_makes_the_copy_and_keeps_the_release_it_was_made_from(tmp_path):
    plan = tx.plan_save(tmp_path, NUDGES, MINE.replace("\n", "\r\n"), OLD)
    shown = plan.public()
    assert shown["ok"] and shown["restart"] and shown["changes"] == {NUDGES: "+1 −1 lines"}
    assert "-три\n+три мої\n" in shown["diff"] and shown["check"]["found"] == "3 lines"
    assert (shown["size_change"], shown["size"]) == (len(" мої".encode()), len(MINE.encode()))
    out = plan.write(shown["hashes"])
    assert copy_of(tmp_path).read_bytes() == MINE.encode()  # the line ends only are made one
    assert tx.read_state(tmp_path, NUDGES) == tx.State(MINE, {"release": "v5.6.0", "text": OLD.text})
    [entry] = ed.history(tmp_path)
    assert entry["ts"] == out["ts"] and entry["files"] == [f"authored/{NUDGES}"] and entry["target"] == NUDGES
    assert (tmp_path / "config-history").stat().st_mode & 0o777 == 0o700


def test_a_second_save_keeps_the_base_and_one_equal_to_the_releases_removes_the_copy(tmp_path):
    save(tmp_path)
    save(tmp_path, "один\nще інше\n", NEW)  # the release moved meanwhile: the mark must stay
    state = tx.read_state(tmp_path, NUDGES)
    assert state.base["release"] == "v5.6.0" and tx.drifted(state, NEW)
    plan = tx.plan_save(tmp_path, NUDGES, NEW.text, NEW)
    assert plan.changes == {NUDGES: "+2 −1 lines, back to the release's"} and "equals the release's" in plan.notes[0]
    plan.write(None)
    assert not copy_of(tmp_path).exists() and not list((tmp_path / "authored" / ".release").rglob("*.json"))


@pytest.mark.parametrize("path, text, why", [
    (NUDGES, "", "empty"), (NUDGES, "# лише коментар\n", "nothing to pick from"),
    ("core/closeness.md", "\n".join(f"## {n}. рівень\nтекст" for n in range(1, 5)), "no level 5"),
    (NUDGES, "рядок \udcff\n", "UTF-8"), (NUDGES, "x" * 70_000, "at most 64 KB")])
def test_a_text_its_loader_refuses_is_never_written(tmp_path, path, text, why):
    plan = tx.plan_save(tmp_path, path, text, OLD)
    assert not plan.ok and why in "; ".join(plan.public()["problems"])
    with pytest.raises(ed.EditError):
        plan.write(None)
    assert list(tmp_path.iterdir()) == []


def test_an_unchanged_text_and_an_unknown_path_are_refused(tmp_path):
    save(tmp_path)
    assert tx.plan_save(tmp_path, NUDGES, MINE, OLD).problems == ["nothing changes — the text is already so"]
    for path in ("core/config.py", "../secrets.yaml", "core/inner_voice_trace.md"):
        with pytest.raises(ed.EditError):
            tx.plan_save(tmp_path, path, MINE, OLD)


def test_a_file_changed_since_the_preview_is_refused(tmp_path):
    plan = tx.plan_save(tmp_path, NUDGES, MINE, OLD)
    hashes = plan.public()["hashes"]
    copy_of(tmp_path).parent.mkdir(parents=True)
    copy_of(tmp_path).write_text("рукою\n", encoding="utf-8")
    for attempt, expect in ((plan, hashes), (tx.plan_save(tmp_path, NUDGES, MINE, OLD), hashes)):
        with pytest.raises(ed.Stale):
            attempt.write(expect)
    assert copy_of(tmp_path).read_text(encoding="utf-8") == "рукою\n" and ed.history(tmp_path) == []


# --- drift ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("how, copy, base", [
    ("take", None, None), ("keep", MINE, NEW), ("merge", "один\nдва з половиною\nтри мої\n", NEW)])
def test_a_new_release_text_is_drift_with_both_differences_and_each_way_out_clears_it(tmp_path, how, copy, base):
    save(tmp_path)
    conf, _ = settings_config(tmp_path)
    out = tx.opened(tmp_path, NUDGES, NEW, conf, [])
    assert out["drifted"] and out["state"] == "changed" and (out["base"], out["release"]) == ("v5.6.0", "v5.7.0")
    assert "+два з половиною\n" in out["release_changed"] and "мої" not in out["release_changed"]
    assert "+три мої\n" in out["yours_changed"] and "половиною" not in out["yours_changed"]
    plan = {"take": lambda: tx.plan_reset(tmp_path, NUDGES, NEW), "keep": lambda: tx.plan_keep(tmp_path, NUDGES, NEW),
            "merge": lambda: tx.plan_save(tmp_path, NUDGES, copy, NEW, merged=True)}[how]()
    assert plan.restart is (how != "keep")
    result = plan.write(None)
    if how == "keep":
        assert result["changes"] == {NUDGES: "kept, compared with v5.7.0 from now on"}
    state = tx.read_state(tmp_path, NUDGES)
    assert state.copy == copy and (state.base or {}).get("text") == (base and base.text)
    assert not tx.drifted(state, NEW)
    tx.plan_rollback(tmp_path, result["ts"], NEW).write(None)  # each can be taken back, the mark with it
    assert tx.drifted(tx.read_state(tmp_path, NUDGES), NEW)


def test_a_copy_made_by_hand_has_no_base_and_no_drift_until_it_is_kept(tmp_path):
    copy_of(tmp_path).parent.mkdir(parents=True)
    copy_of(tmp_path).write_text(MINE, encoding="utf-8")
    conf, _ = settings_config(tmp_path)
    out = tx.opened(tmp_path, NUDGES, NEW, conf, [])
    assert out["state"] == "changed" and not out["drifted"] and out["base"] is None
    assert "+три мої\n" in out["since_release"] and out["release_changed"] is None
    tx.plan_keep(tmp_path, NUDGES, NEW).write(None)
    assert tx.read_state(tmp_path, NUDGES).base["release"] == "v5.7.0"


def test_reset_and_keep_without_a_copy_are_refused(tmp_path):
    assert "nothing to reset" in tx.plan_reset(tmp_path, NUDGES, OLD).problems[0]
    assert "no copy to keep" in tx.plan_keep(tmp_path, NUDGES, OLD).problems[0]


def test_a_copy_that_isnt_utf8_or_whose_base_is_broken_is_shown_not_raised(tmp_path):
    save(tmp_path)
    copy_of(tmp_path).write_bytes("рядок ".encode() + b"\xff\n")
    (tmp_path / "authored" / ".release" / f"{NUDGES}.json").write_text("{", encoding="utf-8")
    conf, _ = settings_config(tmp_path)
    out = tx.opened(tmp_path, NUDGES, OLD, conf, [])
    assert out["check"]["problems"] == ["the text isn't valid UTF-8"] and out["base"] is None
    json.dumps(out, ensure_ascii=False).encode("utf-8")  # an answer can carry it
    ts = tx.plan_reset(tmp_path, NUDGES, OLD).write(None)["ts"]  # and it can be taken away
    assert "UTF-8" in tx.plan_rollback(tmp_path, ts, OLD).problems[0]


@pytest.mark.parametrize("merged", [False, True])
def test_a_release_that_landed_while_the_text_was_edited_refuses_the_save(tmp_path, merged):
    """Code review #1: the save took the new release's text as its base, so that release's change was undone with no
    drift mark. ``merged`` — the same with a merge begun over the release before."""
    if merged:
        save(tmp_path)
    began = tx.opened(tmp_path, NUDGES, OLD, settings_config(tmp_path)[0], [])["hashes"]
    assert set(began) == {"copy", "base", "release"}
    plan = tx.plan_save(tmp_path, NUDGES, "один\nдва\nтри, його правка\n", NEW, merged=merged)
    before = tx.read_state(tmp_path, NUDGES)
    with pytest.raises(ed.Stale, match="the release changed"):
        plan.write(began)
    assert tx.read_state(tmp_path, NUDGES) == before
    plan.write(plan.public()["hashes"])  # over the text the release has now it goes
    after = tx.opened(tmp_path, NUDGES, NEW, settings_config(tmp_path)[0], [])
    assert after["hashes"] == plan.public()["after"] and not after["drifted"]


def test_a_merge_whose_write_fails_halfway_keeps_the_drift_mark(tmp_path, monkeypatch):
    """Code review #4: the base went first, so a full disk left the old copy marked as merged."""
    save(tmp_path)
    real, copy = tx.st.write_atomic, copy_of(tmp_path)

    def full(path, text, *a, **kw):
        if Path(path) == copy:
            raise OSError(28, "No space left on device")
        return real(path, text, *a, **kw)

    monkeypatch.setattr(tx.st, "write_atomic", full)
    with pytest.raises(OSError):
        tx.plan_save(tmp_path, NUDGES, "один\nдва з половиною\nтри мої\n", NEW, merged=True).write(None)
    state = tx.read_state(tmp_path, NUDGES)
    assert state.copy == MINE and tx.drifted(state, NEW)


def _unreadable(monkeypatch, path: Path) -> None:
    real = tx.read_copy

    def read_copy(root, name):
        if root / "authored" / name == path and path.exists():
            raise PermissionError(13, "Permission denied")
        return real(root, name)

    monkeypatch.setattr(tx, "read_copy", read_copy)


def test_one_unreadable_copy_is_a_state_of_its_own_and_can_be_taken_away(tmp_path, monkeypatch):
    """Code review #5: it answered 500 for all twelve files."""
    save(tmp_path)
    _unreadable(monkeypatch, copy_of(tmp_path))
    conf, _ = settings_config(tmp_path)
    out = tx.opened(tmp_path, NUDGES, OLD, conf, [])
    assert (out["state"], out["broken"], out["text"]) == ("unreadable", "it can't be read", OLD.text)
    assert tx.row(tmp_path, SEEDS, OLD, conf, [])["broken"] is None  # the others as before
    plan = tx.plan_reset(tmp_path, NUDGES, OLD)
    assert plan.ok and plan.changes == {NUDGES: "the unreadable copy removed, back to the release's"}
    plan.write(plan.public()["hashes"])
    assert not copy_of(tmp_path).exists() and tx.read_state(tmp_path, NUDGES) == tx.State()


def test_a_copy_broken_by_hand_says_that_it_isnt_used(tmp_path):
    path = "core/closeness.md"
    copy_of(tmp_path, path).parent.mkdir(parents=True)
    copy_of(tmp_path, path).write_text("## 1. один\nтекст\n", encoding="utf-8")
    release = tx.Release("v5.6.0", (REPO_ROOT / path).read_text(encoding="utf-8"))
    row = tx.row(tmp_path, path, release, settings_config(tmp_path)[0], [])
    assert row["state"] == "changed" and "no level 2" in row["broken"]


# --- copy, history, rollback ------------------------------------------------------------------------------------------


def test_devs_copy_goes_to_prod_with_its_base(tmp_path):
    dev, prod = tmp_path / "dev", tmp_path / "prod"
    dev.mkdir(), prod.mkdir()
    assert "no copy to take to prod" in tx.plan_copy(dev, prod, NUDGES, OLD).problems[0]
    save(dev, release=NEW)
    tx.plan_copy(dev, prod, NUDGES, OLD).write(None)
    assert tx.read_state(prod, NUDGES) == tx.read_state(dev, NUDGES)
    assert ed.history(prod)[0]["action"] == "text copy" and len(ed.history(dev)) == 1
    same = tx.plan_copy(dev, prod, NUDGES, tx.Release("v5.8.0", MINE))  # prod's release holds it already
    assert same.new == tx.State() and "needs no copy" in same.notes[0]


def test_a_rollback_restores_the_text_and_its_base_and_the_first_copys_removes_it(tmp_path):
    clock = iter(datetime(2026, 12, 24, 20, 0, tzinfo=UTC) + timedelta(minutes=i) for i in range(9))
    first = tx.plan_save(tmp_path, NUDGES, MINE, OLD).write(None, clock=lambda: next(clock))["ts"]
    second = tx.plan_save(tmp_path, NUDGES, "інше\n", OLD).write(None, clock=lambda: next(clock))["ts"]
    assert tx.entry_path(tmp_path, first) == NUDGES
    plan = tx.plan_rollback(tmp_path, first, OLD)
    assert plan.new == tx.State() and plan.of == first
    assert second in plan.notes[0] and "the same text" in plan.notes[0]  # the later change goes too: said
    tx.plan_rollback(tmp_path, second, OLD).write(None, clock=lambda: next(clock))
    assert tx.read_state(tmp_path, NUDGES).copy == MINE
    plan.old = tx.read_state(tmp_path, NUDGES)
    plan.write(None, clock=lambda: next(clock))
    assert not copy_of(tmp_path).exists() and ed.history(tmp_path)[0]["of"] == first


def test_a_settings_entry_is_no_text_and_an_unknown_one_is_refused(tmp_path):
    ts = ed.plan_settings(tmp_path, {"persona.think_show": "open"}).write(None)["ts"]
    assert tx.entry_path(tmp_path, ts) is None
    with pytest.raises(ed.EditError):
        tx.plan_rollback(tmp_path, ts, OLD)
    for bad in ("", "../x", "20990101-000000Z"):
        with pytest.raises(ed.EditError):
            tx.entry_path(tmp_path, bad)


def test_the_history_drops_a_texts_kept_copy_with_its_entry(tmp_path):
    for i in range(4):
        tx.plan_save(tmp_path, NUDGES, f"рядок {i}\n", OLD).write(None, keep=2)
    names = [p.name for p in (tmp_path / "config-history").iterdir()]
    assert len(names) == 4 and sum(n.endswith("authored__core__nudges.md.json") for n in names) == 2


# --- the patch -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(BY_PATH))
def test_the_patch_applies_with_git_onto_the_releases_file(tmp_path, path):
    release = tx.Release("test", (REPO_ROOT / path).read_text(encoding="utf-8"))
    changed = release.text.rstrip("\n") + "\n# додано\u2028в панелі\x0cтут"  # no final newline, odd separators
    root, repo = tmp_path / "inst", tmp_path / "repo"
    tx._write_state(root, path, tx.State(changed, tx._base_of(release)))
    (repo / path).parent.mkdir(parents=True)
    (repo / path).write_text(release.text, encoding="utf-8", newline="")
    done = subprocess.run(["git", "apply", "--verbose", "-"], cwd=repo, input=tx.patch(root, path, release).encode(),
                          capture_output=True)
    assert done.returncode == 0, done.stderr.decode()
    assert (repo / path).read_bytes() == changed.encode()


def test_a_release_text_has_no_patch(tmp_path):
    with pytest.raises(ed.EditError):
        tx.patch(tmp_path, NUDGES, OLD)


# --- what the instance adds to a plan -------------------------------------------------------------------------------------


def settled(tmp_path, settings: str, path: str = NUDGES, text: str = MINE, rows=(), mounted: bool = True):
    (tmp_path / "settings.yaml").write_text(settings, encoding="utf-8")
    conf, problem = settings_config(tmp_path)
    release = tx.Release("test", (REPO_ROOT / path).read_text(encoding="utf-8"))
    return tx.settle(tx.plan_save(tmp_path, path, text, release), conf, problem, list(rows), mounted=mounted)


def test_an_instance_that_doesnt_read_the_text_now_isnt_restarted(tmp_path):
    off = settled(tmp_path, "nudge:\n  enabled: false\n")
    assert off.ok and not off.restart and "nudge.enabled" in off.notes[-1]
    assert settled(tmp_path, "nudge:\n  enabled: true\n").restart


def test_a_seeds_file_a_row_names_is_read_again_at_each_firing(tmp_path):
    plan = settled(tmp_path, "scheduler:\n  enabled: true\n", SEEDS, "%think тиша\n",
                   [{"name": "x", "seeds": SEEDS, "enabled": True}])
    assert plan.ok and not plan.restart and "at each firing" in plan.notes[-1]
    assert settled(tmp_path, "scheduler:\n  enabled: false\nthoughts:\n  enabled: true\n", SEEDS,
                   "%think тиша\n").restart


def test_a_container_without_the_overlay_or_unreadable_settings_refuse_a_text(tmp_path):
    assert "deploy v5.6" in settled(tmp_path, "", mounted=False).problems[0]
    assert "a restart would stop it" in settled(tmp_path, "memory:\n  window: zero\n").problems[0]


def test_every_text_of_the_running_code_passes_its_own_check_and_makes_a_row(tmp_path):
    conf, _ = settings_config(tmp_path)
    for path in BY_PATH:
        release = tx.Release("test", (REPO_ROOT / path).read_text(encoding="utf-8"))
        assert tx.check(path, release.text).ok, path
        row = tx.row(tmp_path, path, release, conf, [])
        assert row["state"] == "release" and not row["drifted"] and row["size_change"] == row["tokens_change"] == 0
        assert tx.row(tmp_path, path, None, conf, [])["size"] is None  # Docker down: no figure, no crash
