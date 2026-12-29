"""Unit tests for the prod update script's pure helpers (LUMI-210) — no real git/uv/network."""

import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from scripts.prod_update import (
    backup_name,
    env_keys,
    example_aliases,
    main,
    new_unset_keys,
    pids_working_in,
    prod_processes,
    set_keys,
    stale_backups,
    valid_tag,
    yaml_set_keys,
)


@pytest.mark.parametrize("tag", ["v2.1.0", "v1.6.3", "v10.20.30", "v2.1.0-rc1", "v2.1.0-rc.2"])
def test_valid_tags(tag):
    assert valid_tag(tag)


@pytest.mark.parametrize("tag", ["", "2.1.0", "v2.1", "main", "v2.1.0;rm -rf /", "v2.1.0 ", "latest"])
def test_invalid_tags(tag):
    assert not valid_tag(tag)


def test_backup_name_is_sortable_and_labelled():
    assert backup_name(datetime(2026, 10, 4, 21, 5), "v2.1.0-rc1") == "data-20261004-2105-v2.1.0-rc1.tar.gz"
    assert backup_name(datetime(2026, 10, 4, 21, 5), None) == "data-20261004-2105-untagged.tar.gz"


EXAMPLE_OLD = """# comment line
ANTHROPIC_API_KEY=
# LUMI_MODEL=claude-haiku   # optional
# LUMI_STREAM=off
"""
EXAMPLE_NEW = EXAMPLE_OLD + """# LUMI_HOME=~/lumi/prod/data
# LUMI_ENV=dev
"""


def test_env_keys_reads_set_and_commented_names():
    assert env_keys(EXAMPLE_OLD) == {"ANTHROPIC_API_KEY", "LUMI_MODEL", "LUMI_STREAM"}


def test_set_keys_ignores_commented_names():
    assert set_keys("A=1\n# B=2\n  C = 3\n") == {"A", "C"}


def test_only_keys_new_in_the_release_and_unset_in_prod_are_flagged():
    prod_env = "ANTHROPIC_API_KEY=sk\nLUMI_ENV=prod\n"
    assert new_unset_keys(EXAMPLE_OLD, EXAMPLE_NEW, prod_env) == ["LUMI_HOME"]  # LUMI_ENV already set


def test_no_new_keys_no_warning():
    assert new_unset_keys(EXAMPLE_NEW, EXAMPLE_NEW, "") == []


def test_prod_processes_match_the_prod_venv_only(tmp_path):
    home = tmp_path / "prod"
    lines = [
        f"  101 {home}/app/.venv/bin/python -m tui",
        f"  102 {home}/app/.venv/bin/python -m telegram.inbound",
        "  103 /Users/me/development/lumi/.venv/bin/python -m tui",  # the DEV instance — not prod
        "  104 uv run --all-extras python -m tui",
    ]
    found = prod_processes(lines, home)
    assert len(found) == 2 and all("101" in f or "102" in f for f in found)


def test_bad_tag_refused_before_anything_runs(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["--tag", "main", "--home", str(tmp_path)])
    assert "not a release tag" in str(exc.value)


def test_missing_checkout_refused(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["--tag", "v2.1.0", "--home", str(tmp_path)])
    assert "not a git checkout" in str(exc.value)


def test_dry_run_changes_nothing(tmp_path, capsys, monkeypatch):
    home = tmp_path / "prod"
    (home / "app" / ".git").mkdir(parents=True)
    (home / "data").mkdir()

    class _R:
        def __init__(self, out=""):
            self.stdout, self.returncode = out, 0

    calls: list = []

    def fake_run(argv, **_):
        calls.append(argv)
        return _R("")  # no processes; describe → empty (untagged)

    monkeypatch.setattr("scripts.prod_update.subprocess.run", fake_run)
    main(["--tag", "v2.1.0", "--home", str(home), "--dry-run"])
    out = capsys.readouterr().out
    assert "dry run" in out and "checkout v2.1.0" in out
    assert not (home / "backups").exists()  # no backup taken
    assert all("checkout" not in a and "fetch" not in a and "sync" not in a for a in calls)
    assert sorted(p.name for p in Path(home).iterdir()) == ["app", "data"]


def test_stale_backups_are_the_scripts_own_past_the_newest_two():
    own = ["data-20261228-1619-v5.9.1.tar.gz", "data-20261208-2348-v5.2.0.tar.gz", "data-20261225-2302-v5.9.0.tar.gz",
           "data-20261101-0900-untagged.tar.gz"]
    hand = ["data-20261020-0116-v2.1.1-premove.tar.gz", "notes.txt", "data-20260101-0000-v1.0.0.tar.gz.part"]
    assert stale_backups(own + hand) == ["data-20261101-0900-untagged.tar.gz", "data-20261208-2348-v5.2.0.tar.gz"]
    assert stale_backups(own[:2] + hand) == stale_backups([]) == []
    assert stale_backups(own, keep=0) == []  # a wrong number never empties the folder


def _prod_home(tmp_path, monkeypatch, broken: str = "") -> Path:
    """A prod home with four old backups; git, uv, ps and lsof are faked — ``broken`` names the step that fails."""
    home = tmp_path / "prod"
    (home / "app" / ".git").mkdir(parents=True)
    (home / "data").mkdir()
    (home / "data" / "store.db").write_bytes(b"her memory")
    (home / "backups").mkdir()
    for name in ("data-20261208-2348-v5.2.0.tar.gz", "data-20261209-2125-v5.3.1.tar.gz",
                 "data-20261225-2302-v5.9.0.tar.gz", "data-20261020-0116-v2.1.1-premove.tar.gz"):
        (home / "backups" / name).write_bytes(b"old")

    def fake_run(argv, check=False, **_):
        code = 1 if broken and broken in argv else 0
        if code and check:
            raise subprocess.CalledProcessError(code, argv)
        return subprocess.CompletedProcess(argv, code, "v5.9.1\n" if "describe" in argv else "", "")

    monkeypatch.setattr("scripts.prod_update.subprocess.run", fake_run)
    monkeypatch.setattr("scripts.prod_update._find_uv", lambda: "uv")
    return home


def test_an_update_keeps_the_newest_two_backups(tmp_path, capsys, monkeypatch):
    home = _prod_home(tmp_path, monkeypatch)
    main(["--tag", "v5.9.2", "--home", str(home)])
    left = sorted(p.name for p in (home / "backups").iterdir())
    assert left[:2] == ["data-20261020-0116-v2.1.1-premove.tar.gz", "data-20261225-2302-v5.9.0.tar.gz"]
    assert len(left) == 3 and left[2].endswith("-v5.9.1.tar.gz")  # the one just made
    out = capsys.readouterr().out
    assert out.count("old backup deleted") == 2 and "v5.2.0" in out and "v5.3.1" in out
    assert (home / "data" / "store.db").read_bytes() == b"her memory"


@pytest.mark.parametrize("broken", ["checkout", "sync"])
def test_an_update_that_failed_deletes_no_backup(tmp_path, monkeypatch, broken):
    home = _prod_home(tmp_path, monkeypatch, broken)
    with pytest.raises((SystemExit, subprocess.CalledProcessError)):
        main(["--tag", "v5.9.2", "--home", str(home)])
    assert len(list((home / "backups").iterdir())) == 5  # the four old ones and the new one


def test_a_backup_that_cannot_be_deleted_is_only_said(tmp_path, capsys, monkeypatch):
    home = _prod_home(tmp_path, monkeypatch)
    real = Path.unlink

    def refuse(self, *args, **kwargs):
        if "v5.2.0" in self.name:
            raise PermissionError(13, "denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse)
    main(["--tag", "v5.9.2", "--home", str(home)])
    assert "an old backup was not deleted" in capsys.readouterr().out
    left = {p.name for p in (home / "backups").iterdir()}
    assert "data-20261208-2348-v5.2.0.tar.gz" in left and "data-20261209-2125-v5.3.1.tar.gz" not in left


def test_pids_working_in_parses_lsof_cwd_output(tmp_path):
    app = tmp_path / "prod" / "app"
    out = (
        f"p101\nfcwd\nn{app}\n"
        f"p102\nfcwd\nn{app}/core\n"
        "p103\nfcwd\nn/Users/me/development/lumi\n"
        f"p104\nfcwd\nn{app}-old\n"  # a sibling dir with the same prefix — not inside app/
    )
    assert pids_working_in(out, app) == {"101", "102"}


def test_uv_run_children_are_caught_by_cwd(tmp_path):
    # Regression (found migrating prod, 2026-10-04): under `uv run` the python child shows in ps as the
    # resolved framework interpreter, NOT <home>/app/.venv/bin/python — matching argv alone missed a
    # running prod and would have backed up a live WAL store.
    home = tmp_path / "prod"
    lines = [
        "  201 uv run python -m tui",
        "  202 /opt/homebrew/Cellar/python@3.14/.../Python.app/Contents/MacOS/Python -m tui",
        "  203 /opt/homebrew/Cellar/python@3.14/.../Python.app/Contents/MacOS/Python -m tui",  # the dev one
    ]
    found = prod_processes(lines, home, cwd_pids={"201", "202"})
    assert [f.split()[0] for f in found] == ["201", "202"]


def test_a_shell_sitting_in_app_is_not_prod(tmp_path):
    # Regression (found deploying 2.1.1, 2026-10-04): terminals cd'd into ~/lumi/prod/app matched by cwd
    # and blocked the update; only python/uv processes can hold her data.
    home = tmp_path / "prod"
    lines = [
        "  301 -zsh",
        "  302 /bin/zsh -il",
        "  303 vim README.md",
        "  304 uv run python -m telegram.inbound",
        f"  305 {home}/app/.venv/bin/python3 -m telegram.inbound",
        "  306 /opt/homebrew/Cellar/python@3.14/3.14.7/Frameworks/Python.framework/Versions/3.14/Resources/"
        "Python.app/Contents/MacOS/Python -m tui",
    ]
    found = prod_processes(lines, home, cwd_pids={"301", "302", "303", "304", "305", "306"})
    assert [f.split()[0] for f in found] == ["304", "305", "306"]


# --- v2.9 (LUMI-245): the generated YAML examples replace .env.example -----------------------------------------

YAML_EXAMPLE = """# Lumi settings — GENERATED
memory:
  # Recent messages kept verbatim in context. · an integer ≥ 1 · env LUMI_MEMORY_WINDOW
  # window: 40
  # Inject the identity-core facts section. · env LUMI_FACTS
  # facts: true

server:
  # The client token. · env LUMI_SERVER_TOKEN
  # token:
"""


def test_env_keys_reads_the_env_names_of_a_yaml_example():
    assert env_keys(YAML_EXAMPLE) == {"LUMI_MEMORY_WINDOW", "LUMI_FACTS", "LUMI_SERVER_TOKEN"}


def test_example_aliases_pairs_each_key_with_its_env_name():
    assert example_aliases(YAML_EXAMPLE) == {
        "memory.window": "LUMI_MEMORY_WINDOW", "memory.facts": "LUMI_FACTS", "server.token": "LUMI_SERVER_TOKEN",
    }


def test_yaml_set_keys_names_only_the_uncommented_settings():
    instance = "memory:\n  window: 30\n  # facts: false\nserver:\n  token: t\n"
    assert yaml_set_keys(instance, example_aliases(YAML_EXAMPLE)) == {"LUMI_MEMORY_WINDOW", "LUMI_SERVER_TOKEN"}


def test_the_transition_release_compares_env_example_names_with_yaml_names():
    # the old tag has .env.example, the new one the YAML examples: only a truly new name is flagged
    old = "# LUMI_MEMORY_WINDOW=40\nANTHROPIC_API_KEY=\n"
    assert new_unset_keys(old, YAML_EXAMPLE, "LUMI_SERVER_TOKEN=x\n") == ["LUMI_FACTS"]


def test_the_real_examples_document_every_setting():
    from core.settings import SETTINGS

    root = Path(__file__).resolve().parents[2]
    text = (root / "settings.example.yaml").read_text(encoding="utf-8") + (
        root / "secrets.example.yaml").read_text(encoding="utf-8")
    assert env_keys(text) == {s.alias for s in SETTINGS}  # an old name (GOOGLE_API_KEY) is a note, not a setting
    assert set(example_aliases(text).values()) == {s.alias for s in SETTINGS}
