"""The audit's watchers (v5.4, LUMI-358): the changes the panel didn't make, turned into audit entries.

Four read-only sources, read once a minute after each health run (``admin/__main__.py`` ``after_run``), each with its
cursor in the panel's own folder (``audit-watch.json``, written atomically, ``0600``):

- **agent** — the deploy agent's ``deploy.log`` (``/deploy`` mounted read-only), from an offset (a shorter file is
  read from its start). One entry when a step ends: ``deploy`` (its ref, tag, archive and smoke), ``confirm`` (prod,
  the tag), ``rollback`` (from → to, its smoke). An unfinished deploy waits for its outcome line in the cursor; the
  entry's ``ts`` is the log line's time. Each deploy or rollback also leaves a **window** (its first line → its
  outcome) that explains the containers' events inside it.
- **outside** — each instance's ``settings.yaml`` and ``secrets.yaml``: their SHA-256 against the last state the
  panel knew. A difference → one entry per file with its diff — ``{key: [old, new]}`` for a setting, ``{key:
  "(secret)"}`` for a secret, never its value. The known state keeps a setting's value and a secret's SHA-256 only.
  **The panel's own writes** update it inside the same lock as the file write (:meth:`Watchers.panel_write`), so a
  panel apply is never reported as outside; a file that can't be parsed → one ``failed: unreadable`` entry until it
  parses again.
  v5.6: each instance's copies of her authored texts (``authored/``) the same way — ``text changed``, its path and
  "added / changed / removed by hand"; the known state keeps each copy's SHA-256 only.
- **window** — each instance's ``data/actions.jsonl`` from an offset: one entry per line (``source: window``, the
  instance's agent, the line's own ``ts``, its path, size and the window's id).
- **docker** — Docker's container events (``start`` / ``stop`` / ``die`` / ``restart``) for the instances' compose
  projects, through :meth:`admin.containers.DockerRunner.events` (GET only, the compose labels only). An event a panel
  action explains (a ``panel`` entry on that service, or a settings write that restarts it, within ±60 s) or a
  deploy / rollback window (+ 2 minutes) explains is not recorded; ``die`` + ``stop`` is one ``stop``; ``restart``
  absorbs its own ``die`` / ``stop`` / ``start``; a ``start`` after a bare ``die`` carries ``after_exit``. A
  container's events within a minute of each other are read together, so the last minute waits for the next run.

**The first run seeds** every cursor at its source's current end: the history before v5.4 stays in the sources
themselves. :meth:`Watchers.run` never raises — a watcher's surprise is logged and that watcher skipped (its cursor
unmoved, so it tries again next minute).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import re
import threading
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from admin import edit as ed
from admin import logs as lg
from admin import readers as rd
from admin import texts as tx
from admin.audit import Audit
from admin.client import CLIENT_ID
from admin.registry import AdminConfig
from core import settings as st

log = logging.getLogger("lumi.admin.watchers")

WATCH_FILE = "audit-watch.json"
ACTIONS_LOG = "actions.jsonl"
READ_MAX = 1_000_000          # the most new bytes of one file one run reads (the rest waits for the next run)
PANEL_SPAN = timedelta(seconds=60)    # a panel entry this close to a container event explains it
DEPLOY_TAIL = timedelta(minutes=2)    # a deploy's window lasts this long after its outcome line
WAY_BACK = timedelta(minutes=4)       # a failed smoke's way back stops prod's server with a 300 s grace: its window
                                      # ends 6 minutes after the outcome line, DEPLOY_TAIL included (code review #5)
OPEN_MAX = timedelta(minutes=45)      # a deploy without its outcome line explains this long after its start at most
                                      # (the agent's unit allows a run 30 minutes; code review #3)
GAP_S = 60.0                  # a container's events less than this apart are one change
WINDOWS_KEEP = 20             # the newest deploy / rollback windows kept per instance
CMD_MAX = 200                 # a failed command, as an entry's result shows it
# panel actions that restart an instance's running services (admin/app.py write())
RESTARTING = frozenset(ed.WRITE_ACTIONS) - {"text keep"}  # keeping a drifted copy restarts nothing
FILE_ACTION = {ed.SETTINGS: "settings changed", ed.SECRETS: "secrets changed"}
TEXT_ACTION = "text changed"  # v5.6: a copy of one of her texts added, changed or removed by hand

_DEPLOYING = re.compile(r"^(\S+): deploying (\S+) as (\S+) \(was (.*), (\w+)\)$")
_ARCHIVED = re.compile(r"^(\S+): her data is archived → (.+)$")
_LIVE = re.compile(r"^(\S+): (\S+) is live — (?:the smoke is green|the smoke says: (.*))$")
_FAILED_SMOKE = re.compile(r"^(\S+): (\S+) failed the smoke — (.*) — back to (\S+) \((\w+)\)$")
_CONFIRMED = re.compile(r"^prod: the owner confirmed (\S+)$")
_ROLLING = re.compile(r"^(\S+): rolling back (\S+) \((\w+)\) → (\S+) \((\w+)\) \(by hand\)$")
_STEP_FAILED = re.compile(r"^(\S+): `(.+?)` failed: (.*)$", re.S)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def _when(text: Any) -> datetime | None:
    """A time; one without an offset in the panel's zone, never compared naive with an aware one (code review #6)."""
    try:
        when = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return when if when.tzinfo else when.astimezone()


def short_command(cmd: str) -> str:
    """A failed command as a result shows it: a compose call without its env and file arguments, cut."""
    if " compose " in cmd and "compose.yaml " in cmd:
        cmd = "docker compose " + cmd.split("compose.yaml ", 1)[1]
    return cmd if len(cmd) <= CMD_MAX else cmd[:CMD_MAX - 1] + "…"


def new_lines(path: Path, offset: int) -> tuple[list[tuple[str, int]], int, bool] | None:
    """The complete lines of ``path`` after ``offset``, at most :data:`READ_MAX` bytes, each with the offset after it,
    the offset after the last one, and whether the file was read from its start again (it is shorter than ``offset``:
    cut or replaced). ``None`` when the file can't be read; a missing file has no lines."""
    restarted = False
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            if size < offset:
                offset, restarted = 0, True
            f.seek(offset)
            data = f.read(READ_MAX)
    except FileNotFoundError:
        return [], 0, offset > 0
    except OSError:
        return None
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset, restarted
    out: list[tuple[str, int]] = []
    at = offset
    for raw in data[:end].split(b"\n"):
        at += len(raw) + 1
        out.append((raw.decode("utf-8", errors="replace"), at))
    return out, offset + end + 1, restarted


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


# --- outside: a file's state, never a secret value -----------------------------------------------------------------


def snapshot(text: str, name: str) -> dict[str, list] | None:
    """What the known state keeps of one settings file: a schema setting's value (``["v", value]``), a section's
    hash (``["s", sha]``), anything else — every secret, an unknown key — by its hash only (``["h", sha]``).
    ``None`` when the text doesn't parse."""
    flat, sections, error = ed._parsed(text, name)
    if error is not None:
        return None
    out: dict[str, list] = {}
    for key, value in flat.items():
        s = st.BY_KEY.get(key)
        if name == ed.SETTINGS and s is not None and not s.secret:
            out[key] = ["v", value]
        else:
            out[key] = ["h", _sha(json.dumps(value, ensure_ascii=False, default=str, sort_keys=True))]
    for sec, value in sections.items():
        out[sec] = ["s", _sha(json.dumps(value, ensure_ascii=False, default=str, sort_keys=True))]
    return out


def snapshot_diff(old: dict[str, list], new: dict[str, list], name: str) -> dict[str, Any]:
    """Two snapshots' difference, safe to log: ``{key: [old, new]}`` for a setting, ``"(secret)"`` for a secret (or
    anything in secrets.yaml), ``"(section edited)"``, ``"(not in the schema)"`` — the edit module's words."""
    out: dict[str, Any] = {}
    for key in sorted(set(old) | set(new)):
        a, b = old.get(key), new.get(key)
        if a == b:
            continue
        kinds = {x[0] for x in (a, b) if x is not None}
        s = st.BY_KEY.get(key)
        if kinds == {"v"}:
            out[key] = [a[1] if a else None, b[1] if b else None]
        elif "s" in kinds:
            out[key] = "(section edited)"
        elif name == ed.SECRETS or (s is not None and s.secret):
            out[key] = ed.SECRET_SHOWN
        else:
            out[key] = "(not in the schema)"
    return out


PANEL_WRITES = ed.WRITE_ACTIONS  # admin/app.py write()


def outside_marks(entries: list[dict]) -> dict[str, str]:
    """v5.4 (LUMI-360): one instance's audit entries, newest first → ``{key: ts}`` — each key's newest change outside
    the panel, unless the panel wrote that key after it (the Settings view's "changed outside" mark). Keys and times
    only — never a value. Pure."""
    marks: dict[str, str] = {}
    written: set[str] = set()
    for e in entries:
        source, changes = e.get("source") or "panel", e.get("changes")
        if not isinstance(changes, dict):
            continue
        done = str(e.get("result") or "").split(":", 1)[0].split(";", 1)[0].strip() == "done"
        if source == "panel" and e.get("action") in PANEL_WRITES and done:
            written.update(str(k) for k in changes)
        elif source == "outside" and done:
            for key in changes:
                if str(key) not in written and str(key) not in marks and e.get("ts"):
                    marks[str(key)] = str(e["ts"])
    return marks


# --- docker: a container's events, read together ---------------------------------------------------------------------


def group_events(events: list[dict]) -> list[list[dict]]:
    """Per container (its project + service), in time order: the events less than :data:`GAP_S` apart."""
    by: dict[tuple[str, str], list[dict]] = {}
    for e in sorted(events, key=lambda e: e["time"]):
        by.setdefault((e["project"], e["service"]), []).append(e)
    groups: list[list[dict]] = []
    for evs in by.values():
        cur = [evs[0]]
        for e in evs[1:]:
            if e["time"] - cur[-1]["time"] < GAP_S:
                cur.append(e)
            else:
                groups.append(cur)
                cur = [e]
        groups.append(cur)
    return sorted(groups, key=lambda g: g[0]["time"])


def changes_of(group: list[dict]) -> list[dict]:
    """One container's group of events → its changes ``{time, action, changes}``: a ``restart`` absorbs the events
    before it, ``die`` + ``stop`` is one ``stop``, a ``start`` after a bare ``die`` carries ``after_exit``, and a bare
    ``die`` nothing follows is a ``stop`` with its ``exit_code``."""
    restarts = [i for i, e in enumerate(group) if e["action"] == "restart"]
    if restarts:
        last = restarts[-1]
        return [{"time": group[last]["time"], "action": "restart", "changes": {}}, *changes_of(group[last + 1:])]
    out: list[dict] = []
    died: dict | None = None
    for e in group:
        if e["action"] == "die":
            if died is not None:
                out.append({"time": died["time"], "action": "stop", "changes": {"exit_code": died.get("exit_code")}})
            died = e
        elif e["action"] == "stop":
            out.append({"time": e["time"], "action": "stop", "changes": {}})
            died = None
        elif e["action"] == "start":
            after = {"after_exit": died.get("exit_code")} if died is not None else {}
            out.append({"time": e["time"], "action": "start", "changes": after})
            died = None
    if died is not None:
        out.append({"time": died["time"], "action": "stop", "changes": {"exit_code": died.get("exit_code")}})
    return out


def _event_key(e: dict) -> str:
    return f"{e['project']}/{e['service']}/{e['action']}/{e['time']:.6f}"


def _key_time(key: str) -> float:
    try:
        return float(key.rsplit("/", 1)[1])
    except (IndexError, ValueError):
        return 0.0


# --- the runner ----------------------------------------------------------------------------------------------------


class Watchers:
    """The four watchers over ``cfg``'s instances, writing to ``audit``; their cursors in ``audit-watch.json``."""

    def __init__(self, cfg: AdminConfig, audit: Audit, runner: Any, *,
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 redact: Callable[[str], str] | None = None, deploy_dir: Path | None = None) -> None:
        self.cfg = cfg
        self.audit = audit
        self.runner = runner
        self.clock = clock
        self.redact = redact
        self.deploy_dir = deploy_dir if deploy_dir is not None else (cfg.agent_lock.parent if cfg.agent_lock
                                                                    else None)
        self.path = Path(cfg.home) / WATCH_FILE
        self.lock = threading.RLock()  # the outside watcher's check and the panel's own writes, one at a time
        self._state: dict[str, Any] | None = None

    # --- the state ------------------------------------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        if self._state is None:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            self._state = data if isinstance(data, dict) else {}
        return self._state

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        st.write_private(self.path, json.dumps(self.state(), ensure_ascii=False, default=str))

    def _record(self, action: str, instance: str | None, target: str, *, source: str, ts: str,
                changes: dict | None = None, result: str = "done", agent: str | None = None,
                client: dict | None = None) -> None:
        self.audit.record(action, instance, target, changes=changes, result=result, redact=self.redact,
                          source=source, agent=agent, client=client, ts=ts)

    def run(self) -> None:
        """One pass of every watcher; never raises. Each step saves its state after every entry it writes, so a step
        that fails half-way drops what it changed since (code review #2): the next step and the next run read the
        last state saved whole and write nothing twice."""
        for name, step in (("agent", self._agent), ("outside", self._outside), ("window", self._actions),
                           ("docker", self._docker)):
            try:
                with self.lock:
                    step()
                    self._save()
            except Exception:  # noqa: BLE001 — a watcher's surprise never stops the panel's health loop
                with self.lock:
                    self._state = None
                log.warning("the %s watcher was skipped this minute", name, exc_info=True)

    # --- agent: the deploy agent's log ------------------------------------------------------------------------------

    def _agent(self) -> None:
        if self.deploy_dir is None:
            return
        path = self.deploy_dir / lg.DEPLOY_LOG
        cur = self.state().get("agent")
        if not isinstance(cur, dict):
            self.state()["agent"] = {"offset": _size(path), "open": {}, "windows": {}}
            return
        read = new_lines(path, int(cur.get("offset") or 0))
        if read is None:
            return
        lines, offset, restarted = read
        if restarted:  # the file was cut or replaced: nothing open survives it
            cur["open"] = {}
        tz = self.clock().tzinfo
        message: list[str] = []  # a message with its continuation lines (a failed command's output), folded
        ts = None
        prev = 0 if restarted else int(cur.get("offset") or 0)
        for raw, end in lines:
            start, prev = prev, end
            m = lg._DEPLOY_LINE.match(raw.rstrip())
            when = lg._local(m[1], m[2], tz) if m else None
            if m is None or when is None:
                if ts is not None and raw.strip():
                    message.append(raw.rstrip())
                continue
            if ts is not None:
                self._agent_line(cur, "\n".join(message), ts)
                cur["offset"] = start  # the message before this line is done: saved with what it changed
                self._save()
            message, ts = [m[3]], _iso(when)
        if ts is not None:
            self._agent_line(cur, "\n".join(message), ts)
        cur["offset"] = offset

    def _deploy_window(self, cur: dict, instance: str, start: str, end: str | None) -> None:
        windows = cur.setdefault("windows", {}).setdefault(instance, [])
        for w in windows:
            if w[0] == start:
                w[1] = end
                return
        windows.append([start, end])
        del windows[:-WINDOWS_KEEP]

    def _close(self, cur: dict, instance: str, ts: str, result: str, *, way_back: bool = False) -> None:
        item = cur["open"].pop(instance)
        end = _when(ts)
        self._deploy_window(cur, instance, item["start"], _iso(end + WAY_BACK) if way_back and end else ts)
        if item["kind"] == "deploy":
            changes = {"from": item.get("from"), "to": item["ref"], "tag": item.get("tag")}
            if item.get("archive"):
                changes["archive"] = item["archive"]
            self._record("deploy", instance, item["ref"], source="agent", ts=ts, changes=changes, result=result)
        else:
            self._record("rollback", instance, item["to"], source="agent", ts=ts,
                         changes={"from": item.get("from"), "to": item["to"]}, result=result)

    def _agent_line(self, cur: dict, message: str, ts: str) -> None:
        known = {i.name for i in self.cfg.instances}
        opened = cur.setdefault("open", {})
        if m := _CONFIRMED.match(message):
            self._record("confirm", "prod", m[1], source="agent", ts=ts)
            return
        if (m := _DEPLOYING.match(message)) and m[1] in known:
            if m[1] in opened:
                self._close(cur, m[1], ts, "failed: no outcome in the deploy log")
            opened[m[1]] = {"kind": "deploy", "ref": m[2], "tag": m[3],
                            "from": None if m[4] == "None" else m[4], "start": ts}
            self._deploy_window(cur, m[1], ts, None)
            return
        if (m := _ROLLING.match(message)) and m[1] in known:
            if m[1] in opened:
                self._close(cur, m[1], ts, "failed: no outcome in the deploy log")
            opened[m[1]] = {"kind": "rollback", "from": m[2], "to": m[4], "start": ts}
            self._deploy_window(cur, m[1], ts, None)
            return
        if (m := _ARCHIVED.match(message)) and m[1] in opened and opened[m[1]]["kind"] == "deploy":
            opened[m[1]]["archive"] = m[2].strip()
            return
        if (m := _FAILED_SMOKE.match(message)) and m[1] in opened and opened[m[1]]["kind"] == "deploy":
            self._close(cur, m[1], ts, f"failed: {m[3]} — back to {m[4]}", way_back=True)
            return
        if (m := _LIVE.match(message)) and m[1] in opened:
            item = opened[m[1]]
            if item["kind"] == "deploy" and item["ref"] != m[2]:
                return
            self._close(cur, m[1], ts, "done" if m[3] is None else f"failed: {m[3]}")
            return
        if (m := _STEP_FAILED.match(message)) and m[1] in opened and opened[m[1]]["kind"] == "deploy":
            cmd = m[2]
            if " pull" in cmd or "— not deploying" in m[3]:  # the steps after which no outcome line comes
                self._close(cur, m[1], ts, f"failed: {short_command(cmd)} failed")

    # --- outside: the settings files ------------------------------------------------------------------------------

    def _outside(self) -> None:
        for inst in self.cfg.instances:
            self._check(inst)

    def _check(self, inst: rd.Instance) -> None:
        known = self.state().setdefault("outside", {})
        files = ed.read_files(inst.root)
        if inst.name not in known:
            known[inst.name] = self._known_of(inst, files)
            return
        now = _iso(self.clock())
        self._check_texts(inst, known[inst.name], now)
        for name in ed.FILES:
            text = files.text(name)
            was = known[inst.name].get(name) or {}
            digest = _sha(text)
            if was.get("sha") == digest:
                continue
            snap = snapshot(text, name)
            if snap is None:
                if not was.get("unreadable"):
                    self._record(FILE_ACTION[name], inst.name, name, source="outside", ts=now,
                                 result="failed: unreadable")
                known[inst.name][name] = {"sha": digest, "snap": was.get("snap") or {}, "unreadable": True}
                self._save()
                continue
            changes = snapshot_diff(was.get("snap") or {}, snap, name)
            self._record(FILE_ACTION[name], inst.name, name, source="outside", ts=now, changes=changes)
            known[inst.name][name] = {"sha": digest, "snap": snap}
            self._save()

    def _check_texts(self, inst: rd.Instance, known: dict[str, Any], now: str) -> None:
        """v5.6: the instance's copies of her texts (``authored/``), one entry per file touched by hand. A state kept
        by an older panel has none: the copies as they are now become the known ones."""
        found = tx.copies(inst.root)
        for path, what in tx.outside_changes(known.setdefault("texts", found), found).items():
            self._record(TEXT_ACTION, inst.name, path, source="outside", ts=now, changes={path: what},
                         agent=self._agent_of(inst.name))
            known["texts"] = {k: v for k, v in {**known["texts"], path: found.get(path)}.items() if v}
            self._save()

    @staticmethod
    def _known_of(inst: rd.Instance, files: ed.Files) -> dict[str, Any]:
        out: dict[str, Any] = {"texts": tx.copies(inst.root)}
        for name in ed.FILES:
            text = files.text(name)
            snap = snapshot(text, name)
            out[name] = {"sha": _sha(text), "snap": snap or {}} | ({"unreadable": True} if snap is None else {})
        return out

    def learn(self, inst: rd.Instance) -> None:
        """The files as the panel itself just wrote them become the known state."""
        with self.lock:
            self.state().setdefault("outside", {})[inst.name] = self._known_of(inst, ed.read_files(inst.root))
            self._save()

    @contextlib.contextmanager
    def panel_write(self, inst: rd.Instance) -> Iterator[None]:
        """Around the panel's own write of ``inst``'s files: an outside change already there is recorded first, then
        the write runs and its result becomes the known state — all under the watcher's lock, so the minute's check
        never sees the panel's write as an outside one. A refused write (an edit error: nothing written) teaches
        nothing; the watcher's own trouble never fails the write."""
        with self.lock:
            with contextlib.suppress(Exception):
                self._check(inst)
                self._save()
            try:
                yield
            except ed.EditError:
                raise
            except BaseException:
                self._learn_quietly(inst)
                raise
            self._learn_quietly(inst)

    def _learn_quietly(self, inst: rd.Instance) -> None:
        try:
            self.learn(inst)
        except Exception:  # noqa: BLE001 — logged; the panel's write already happened
            log.warning("the outside watcher could not learn %s's files", inst.name, exc_info=True)

    # --- window: the owner's actions in the window -------------------------------------------------------------------

    def _agent_of(self, instance: str) -> str | None:
        return next((a.id for a in self.cfg.agent_list() if instance in a.instances), None)

    def _actions(self) -> None:
        cursors = self.state().setdefault("window", {})
        for inst in self.cfg.instances:
            path = inst.data / ACTIONS_LOG
            if inst.name not in cursors:
                cursors[inst.name] = _size(path)
                continue
            read = new_lines(path, int(cursors[inst.name] or 0))
            if read is None:
                continue
            lines, offset, restarted = read
            if restarted:  # shorter than its cursor: her data restored from an archive — the restore is the event,
                cursors[inst.name] = _size(path)  # not its old actions (a missing file: 0, its new lines are new)
                continue
            agent = self._agent_of(inst.name)
            for raw, end in lines:
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(line, dict) or not isinstance(line.get("action"), str):
                    continue
                if line.get("client") == CLIENT_ID:  # v5.8: the panel's own write — its entry is there already
                    continue
                target = str(line.get("path") or "") + (f" → {line['to']}" if line.get("to") else "")
                changes = {"size": line["size"]} if isinstance(line.get("size"), int) else {}
                client = {"app": str(line["client"])} if line.get("client") else None
                self._record(line["action"], inst.name, target, source="window", agent=agent, changes=changes,
                             client=client, ts=str(line.get("ts") or _iso(self.clock())))
                cursors[inst.name] = end
                self._save()
            cursors[inst.name] = offset

    # --- docker: the containers' events ----------------------------------------------------------------------------

    def _explained(self, instance: str, service: str, when: datetime, panel: list[dict]) -> bool:
        """A panel action on that service (or a write that restarts it) within ±60 s, or a deploy / rollback window
        of that instance (+ 2 minutes; one without its outcome line lasts 45 minutes from its start, never longer —
        an interrupted rollback or a killed agent hides nothing after that)."""
        for entry in panel:
            at = _when(entry.get("ts"))
            if at is None or entry.get("instance") != instance or abs(at - when) > PANEL_SPAN:
                continue
            if entry.get("target") == service or entry.get("action") in RESTARTING:
                return True
        windows = ((self.state().get("agent") or {}).get("windows") or {}).get(instance) or []
        for start, end in windows:
            lo = _when(start)
            if lo is None:
                continue
            hi = _when(end) + DEPLOY_TAIL if end and _when(end) else lo + OPEN_MAX
            if lo <= when <= hi:
                return True
        return False

    def _docker(self) -> None:
        events_of = getattr(self.runner, "events", None)
        if events_of is None:
            return
        now = self.clock()
        until = int(now.timestamp())
        cur = self.state().get("docker")
        if not isinstance(cur, dict):
            self.state()["docker"] = {"since": until, "done": []}
            return
        since = int(cur.get("since") or until)
        projects = {i.project: i.name for i in self.cfg.instances}
        events = [e for e in events_of(since, until) if e.get("project") in projects]
        done = set(cur.get("done") or [])
        deferred: float | None = None
        ready: list[list[dict]] = []
        for group in group_events(events):
            if group[-1]["time"] >= until - GAP_S:  # more of this container's events may still come
                deferred = group[0]["time"] if deferred is None else min(deferred, group[0]["time"])
            elif not any(_event_key(e) in done for e in group):
                ready.append(group)
        panel: list[dict] = []
        if ready:
            lo = datetime.fromtimestamp(ready[0][0]["time"], now.tzinfo) - PANEL_SPAN
            hi = datetime.fromtimestamp(max(g[-1]["time"] for g in ready), now.tzinfo) + PANEL_SPAN
            panel = self.audit.entries(source="panel", start=lo, end=hi)[0]
        for group in ready:
            instance, service = projects[group[0]["project"]], group[0]["service"]
            for change in changes_of(group):
                when = datetime.fromtimestamp(change["time"], now.tzinfo)
                if not self._explained(instance, service, when, panel):
                    self._record(change["action"], instance, service, source="docker", ts=_iso(when),
                                 changes=change["changes"])
            done.update(_event_key(e) for e in group)
            cur["done"] = sorted(done)  # this container's group is written: saved, never written again
            self._save()
        next_since = math.floor(deferred) if deferred is not None else until
        cur["since"] = next_since
        cur["done"] = sorted(k for k in done if _key_time(k) >= next_since)
