"""The panel's editor of her authored texts (v5.6, LUMI-368): an instance's own copy of a file in ``authored/<path>``,
made, checked, compared with the release and taken back.

**A copy and its base.** Beside a copy the panel keeps the release's text it was made from, with that release's name
(``authored/.release/<path>.json``). The release's file moving away from the base is **drift**: both differences are
then shown (base → release, base → copy) and the owner takes the release, keeps the copy or merges by hand.

**A change is a plan** (:class:`TextPlan`), handled like :class:`admin.edit.Plan` by the panel's one write path: checked
by the text's own loader (:func:`core.authored.check`), previewed as a diff, refused when the files changed since the
preview, written with the previous copy and base kept in the same ``config-history/``, rolled back from it. The data
root is never touched.

The release's text comes from the instance's own image (:meth:`admin.containers.DockerRunner.release_file`); the panel's
image may be another version.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from admin import edit as ed
from core import authored as au
from core import settings as st

BASES = ".release"  # beside the copies: what each was made from
SEEDS = ("core/think_seeds.md", "core/think_seeds2.md")


@dataclass(frozen=True)
class Release:
    """The instance's running image's text of one file and that image's name (``v5.6.0``)."""

    name: str
    text: str


@dataclass(frozen=True)
class State:
    """One file of one instance: its copy (``None`` — the release's is read) and the base ``{release, text}``.
    ``unreadable`` — a copy is there and the panel can't read it (another user's file): its text isn't known."""

    copy: str | None = None
    base: Mapping[str, str] | None = None
    unreadable: bool = False


def folder(root: Path) -> Path:
    return Path(root) / au.FOLDER


def _copy_path(root: Path, path: str) -> Path:
    return folder(root) / path


def _base_path(root: Path, path: str) -> Path:
    return folder(root) / BASES / f"{path}.json"


def _known(path: str) -> str:
    if path not in au.BY_PATH:
        raise ed.EditError(f"{path!r} is not one of her editable texts")
    return path


def read_copy(root: Path, path: str) -> str | None:
    """The copy's text; bytes that aren't UTF-8 (a hand edit) come back as they are and fail the check."""
    try:
        return _copy_path(root, path).read_bytes().decode("utf-8", errors="surrogateescape")
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


def read_state(root: Path, path: str) -> State:
    _known(path)
    try:
        base = json.loads(_base_path(root, path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        base = None
    if not isinstance(base, dict) or not isinstance(base.get("text"), str):
        base = None
    base = base and {"release": str(base.get("release") or "?"), "text": base["text"]}
    try:
        return State(read_copy(root, path), base)
    except OSError:  # one file nobody can read never takes the other eleven away
        return State(None, base, unreadable=True)


def _sha(text: str | None) -> str:
    return "none" if text is None else hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def hashes(state: State, release: Release | None) -> dict[str, str]:
    """What an edit was made over: the copy, its base and the release's text — a release that lands while a text is
    edited or merged changes the last one, and the save is refused instead of taking it for merged."""
    return {"copy": "unreadable" if state.unreadable else _sha(state.copy),
            "base": _sha(state.base["text"] if state.base else None), "release": _sha(release and release.text)}


def shown(text: str) -> str:
    """A text safe to put in an answer (a byte that isn't UTF-8 as ``?``)."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


# --- differences -----------------------------------------------------------------------------------------------------


def _lines(text: str) -> list[str]:
    """The lines as git counts them — ended by ``\\n`` only (``splitlines`` ends one at a form feed or U+2028 too)."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def diff(a: str, b: str, a_name: str, b_name: str) -> str:
    """A unified diff ``git apply`` reads, a last line without its line end marked as git marks it."""
    out = []
    for line in difflib.unified_diff(_lines(a), _lines(b), a_name, b_name):
        out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out)


def line_counts(a: str, b: str) -> tuple[int, int]:
    plus = minus = 0
    for line in list(difflib.unified_diff(_lines(a), _lines(b), n=0))[2:]:
        plus += line.startswith("+")
        minus += line.startswith("-")
    return plus, minus


def words(a: str, b: str) -> str:
    plus, minus = line_counts(a, b)
    return f"+{plus} −{minus} lines"


def drifted(state: State, release: Release | None) -> bool:
    return bool(state.copy is not None and state.base is not None and release is not None
                and state.base["text"] != release.text)


# --- plans -----------------------------------------------------------------------------------------------------------


def check(path: str, text: str) -> au.Check:
    """The text's own loader's check, a text that can't be UTF-8 refused before it."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return au.Check(problems=["the text isn't valid UTF-8"])
    return au.check(path, text)


@dataclass
class TextPlan:
    """A change to one file of one instance, not yet written: ``old`` (as read) → ``new``."""

    action: str
    root: Path
    path: str
    release: Release
    old: State
    new: State
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    of: str | None = None       # the history entry a rollback restores
    needs_restart: bool = True  # whether the instance has to restart to read a changed copy

    @property
    def ok(self) -> bool:
        return not self.problems

    def _read(self, state: State) -> str:
        return state.copy if state.copy is not None else self.release.text

    @property
    def changes(self) -> dict[str, str]:
        if self.old.copy != self.new.copy:
            what = words(self._read(self.old), self._read(self.new))
            if self.new.copy is None:
                what += ", back to the release's"
            return {self.path: what}
        if self.old.unreadable:
            return {self.path: "the unreadable copy removed, back to the release's"}
        if self.old != self.new and self.new.base is not None:
            return {self.path: f"kept, compared with {self.new.base['release']} from now on"}
        return {}

    @property
    def restart(self) -> bool:
        return self.needs_restart and self.old.copy != self.new.copy

    def public(self) -> dict[str, Any]:
        after = self._read(self.new)
        return {"ok": self.ok, "action": self.action, "target": self.path, "problems": self.problems,
                "notes": self.notes, "changes": self.changes, "hashes": hashes(self.old, self.release),
                "after": hashes(self.new, self.release), "restart": self.restart,
                "diff": shown(diff(self._read(self.old), after, f"{self.path} (now)", f"{self.path} (after)")),
                "check": check(self.path, after).public()} | figures(after, self.release)

    def write(self, expect: Mapping[str, str] | None, *, clock: Callable[[], datetime] = ed.utc_now,
              keep: int = ed.HISTORY_KEEP) -> dict[str, Any]:
        """Write it, the previous state in ``config-history/`` first (see :func:`admin.edit.Plan.write`)."""
        if self.problems:
            raise ed.EditError("; ".join(self.problems))
        with ed.LOCK:
            if (expect is not None and dict(expect) != hashes(self.old, self.release)) or read_state(
                    self.root, self.path) != self.old:
                raise ed.Stale("the text or the release changed since this preview — reload and try again; nothing was "
                               "written")
            changes = self.changes
            manifest = {"action": self.action, "target": self.path, "files": [f"{au.FOLDER}/{self.path}"],
                        "changes": changes} | ({"of": self.of} if self.of else {})
            ts = ed.keep_history(self.root, manifest, {history_name(self.path): _dump(self.old)}, clock=clock,
                                 keep=keep)
            _write_state(self.root, self.path, self.new)
        return {"ts": ts, "changes": changes, "restart": self.restart, "notes": self.notes}


def _dump(state: State) -> str:
    return json.dumps({"copy": state.copy, "base": dict(state.base) if state.base else None})  # ASCII: any byte kept


def _write_state(root: Path, path: str, new: State) -> None:
    """A first copy after its base, the copy gone before its base: a copy never stands without what it was made from. A
    copy that is already there changes before its base, so a write that fails between them leaves the drift marked."""
    copy, base = _copy_path(root, path), _base_path(root, path)
    if new.copy is None:
        copy.unlink(missing_ok=True)
        base.unlink(missing_ok=True)
        return
    old = read_state(root, path)

    def write_base() -> None:
        if new.base is None:
            base.unlink(missing_ok=True)
        elif new.base != old.base:
            base.parent.mkdir(parents=True, exist_ok=True)
            st.write_atomic(base, json.dumps(dict(new.base), ensure_ascii=False))

    first = old.copy is None and not old.unreadable
    if first:
        write_base()
    if old.copy != new.copy:
        copy.parent.mkdir(parents=True, exist_ok=True)
        st.write_atomic(copy, new.copy)
    if not first:
        write_base()


def _finish(plan: TextPlan) -> TextPlan:
    if plan.new.copy is not None and plan.new.copy != plan.old.copy:
        plan.problems += check(plan.path, plan.new.copy).problems
    if not plan.problems and plan.old == plan.new:
        plan.problems.append("nothing changes — the text is already so")
    return plan


def _base_of(release: Release) -> dict[str, str]:
    return {"release": release.name, "text": release.text}


def plan_save(root: Path, path: str, text: str, release: Release, *, merged: bool = False) -> TextPlan:
    """A new text for the instance. The base stays what the copy was made from; the first copy, one without a base and
    a merge by hand (``merged``) take the release's as it is now. A text equal to the release's needs no copy."""
    old = read_state(root, _known(path))
    text = au.normalize(text)
    plan = TextPlan("text save", Path(root), path, release, old, old)
    if text == release.text:
        plan.new = State()
        if old.copy is not None:
            plan.notes.append("the text equals the release's — the copy is removed and the release's is read")
    else:
        plan.new = State(text, old.base if old.copy is not None and old.base is not None and not merged
                         else _base_of(release))
    return _finish(plan)


def plan_reset(root: Path, path: str, release: Release) -> TextPlan:
    """Back to the release's text: the copy and its base removed (also "take the release" of a drifted copy)."""
    old = read_state(root, _known(path))
    plan = TextPlan("text reset", Path(root), path, release, old, State())
    if old.copy is None and not old.unreadable:
        plan.problems.append(f"{path} is the release's already — nothing to reset")
        return plan
    return _finish(plan)


def plan_keep(root: Path, path: str, release: Release) -> TextPlan:
    """The copy stays and from now on is compared with the release's text as it is now (the drift mark cleared)."""
    old = read_state(root, _known(path))
    plan = TextPlan("text keep", Path(root), path, release, old, old)
    if old.copy is None:
        plan.problems.append(f"{path} is the release's — there is no copy to keep")
        return plan
    plan.new = State(old.copy, _base_of(release))
    return _finish(plan)


def plan_copy(source: Path, target: Path, path: str, release: Release) -> TextPlan:
    """The source instance's copy and base for the target (dev → prod); ``release`` is the target's."""
    src, old = read_state(source, _known(path)), read_state(target, path)
    plan = TextPlan("text copy", Path(target), path, release, old, old)
    if src.copy is None:
        plan.problems.append(f"dev reads the release's {path} — there is no copy to take to prod")
        return plan
    if src.copy == release.text:
        plan.new = State()
        plan.notes.append("dev's text equals prod's release — prod needs no copy and reads the release's")
    else:
        plan.new = State(src.copy, src.base or _base_of(release))
    return _finish(plan)


def settle(plan: TextPlan, conf: Any, problem: str | None, rows: list[dict], *, mounted: bool) -> TextPlan:
    """What the instance itself adds to a plan that changes the text it reads: a container without the overlay or
    settings that would stop its start refuse it; a text it doesn't read now, or reads again at each firing, needs no
    restart — and the plan says so. ``conf`` / ``problem`` — :func:`admin.models.settings_config`'s answer."""
    if plan.old.copy == plan.new.copy:
        return plan
    if plan.new.copy is not None and not mounted:
        plan.problems.append("the instance's containers don't read her texts from here yet — deploy v5.6 or newer to "
                             "it first")
    if conf is None:
        plan.problems.append(f"the instance's settings can't be read, so a restart would stop it — {problem}")
        return plan
    if (why := au.unread(plan.path, conf, rows)) is not None:
        plan.needs_restart = False
        plan.notes.append(f"this instance doesn't read the file now ({why}) — nothing is restarted")
    elif plan.path in SEEDS and conf.scheduler:
        plan.needs_restart = False
        plan.notes.append("the schedule reads its seeds again at each firing — nothing is restarted")
    return plan


# --- history ---------------------------------------------------------------------------------------------------------


def history_name(path: str) -> str:
    return ed.TEXT_PREFIX + path.replace("/", "__") + ".json"


def entry_path(root: Path, ts: str) -> str | None:
    """The text a history entry changed, or ``None`` when it is a settings entry."""
    entry = ed.history_entry(root, ts)
    files = entry.get("files") or []
    path = str(files[0]).removeprefix(f"{au.FOLDER}/") if files else ""
    return path if files and str(files[0]) == f"{au.FOLDER}/{path}" and path in au.BY_PATH else None


def plan_rollback(root: Path, ts: str, release: Release) -> TextPlan:
    """The text as it was before history entry ``ts`` — its copy and base, or no copy at all."""
    path = entry_path(root, ts)
    if path is None:
        raise ed.EditError(f"history entry {ts} changed no text of hers")
    try:
        kept = json.loads((Path(root) / ed.HISTORY_DIR / f"{ts}-{history_name(path)}").read_text(encoding="utf-8"))
        back = State(kept["copy"], kept["base"])
    except (OSError, ValueError, KeyError, TypeError):
        raise ed.EditError(f"history entry {ts} is missing its copy of {path}") from None
    plan = TextPlan("rollback", Path(root), path, release, read_state(root, path), back, of=ts)
    plan.notes += ed.later_changes(root, ts, [f"{au.FOLDER}/{path}"], "text")
    return _finish(plan)


# --- the view --------------------------------------------------------------------------------------------------------


def figures(text: str, release: Release | None) -> dict[str, Any]:
    """A text's size and estimated tokens, and their change since the release (``None`` when it can't be read)."""
    size, tokens = len(text.encode("utf-8", "surrogateescape")), au.tokens(text)
    if release is None:
        return {"size": size, "tokens": tokens, "size_change": None, "tokens_change": None}
    return {"size": size, "tokens": tokens, "size_change": size - len(release.text.encode("utf-8")),
            "tokens_change": tokens - au.tokens(release.text)}


def row(root: Path, path: str, release: Release | None, conf: Any, rows: list[dict]) -> dict[str, Any]:
    """One line of the file list. ``conf`` — the instance's configuration (``None``: unreadable settings)."""
    state = read_state(root, path)
    text = state.copy if state.copy is not None else release.text if release is not None else None
    empty = {"size": None, "tokens": None, "size_change": None, "tokens_change": None}
    broken = None  # why a copy that is there isn't used (core.authored.broken): the release's text is read instead
    if state.unreadable:
        broken = "it can't be read"
    elif state.copy is not None:
        broken = "; ".join(check(path, state.copy).problems) or None
    return {"path": path, "use": au.BY_PATH[path].use,
            "state": "unreadable" if state.unreadable else "release" if state.copy is None else "changed",
            "drifted": drifted(state, release), "broken": broken,
            "unread": au.unread(path, conf, rows) if conf is not None else None,
            } | (figures(text, release) if text is not None else empty)


def opened(root: Path, path: str, release: Release | None, conf: Any, rows: list[dict]) -> dict[str, Any]:
    """One file for the editor: its line of the list, the text read now, its check, the differences, its history."""
    state = read_state(root, path)
    out = row(root, path, release, conf, rows)
    text = state.copy if state.copy is not None else release.text if release is not None else None
    base = state.base
    out |= {"text": shown(text) if text is not None else None, "hashes": hashes(state, release),
            "check": check(path, text).public() if text is not None else None,
            "base": base["release"] if base else None, "release": release.name if release is not None else None,
            "since_release": None, "release_changed": None, "yours_changed": None,
            "history": [e for e in ed.history(root, ed.HISTORY_KEEP)
                        if (e.get("files") or []) == [f"{au.FOLDER}/{path}"]][:20]}
    if release is not None and state.copy is not None:
        out["since_release"] = shown(diff(release.text, state.copy, f"{path} ({release.name})", f"{path} (here)"))
    if drifted(state, release):
        out["release_changed"] = diff(base["text"], release.text, f"{path} ({base['release']})",
                                      f"{path} ({release.name})")
        out["yours_changed"] = shown(diff(base["text"], state.copy, f"{path} ({base['release']})", f"{path} (here)"))
    return out


def patch(root: Path, path: str, release: Release) -> str:
    """The release's text → the copy, as ``git apply`` takes it in the repository."""
    state = read_state(root, _known(path))
    if state.copy is None:
        raise ed.EditError(f"{path} is the release's — there is no change to download")
    return shown(diff(release.text, state.copy, f"a/{path}", f"b/{path}"))


# --- the outside watcher -----------------------------------------------------------------------------------------------


def copies(root: Path) -> dict[str, str]:
    """The SHA-256 of each copy the instance has."""
    out = {}
    for f in au.FILES:
        try:
            text = read_copy(root, f.path)
        except OSError:  # there, but not readable by the panel
            out[f.path] = "unreadable"
            continue
        if text is not None:
            out[f.path] = _sha(text)
    return out


def outside_changes(old: Mapping[str, str], new: Mapping[str, str]) -> dict[str, str]:
    """What was done to the copies by hand between two :func:`copies`: ``{path: "added by hand"}``."""
    out = {}
    for path in sorted(set(old) | set(new)):
        if old.get(path) != new.get(path):
            out[path] = ("added" if path not in old else "removed" if path not in new else "changed") + " by hand"
    return out
