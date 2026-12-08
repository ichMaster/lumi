"""Alerts through a **dedicated admin bot** (v2.11, LUMI-262; its own BotFather token in the admin ``secrets.yaml``,
never her prod or dev bot) — since v5.3 (LUMI-353) **from rules** (:mod:`admin.rules`, ``alerts.yaml``).

After each health run :meth:`Alerts.observe` evaluates every rule that is on, per scope (:func:`admin.rules.scopes`)
— each kind's condition is :mod:`admin.evaluators`' (the same functions the back-test replays): ``check`` (the run's
results; for ``model`` also the model failures of the last hour; the box: its disk free), ``container`` (the v5.2
container events and minute samples; the box: the panel's container), and since LUMI-354 ``log`` (the instance's logs
followed by offset), ``usage`` (the ledgers and the rollups) and ``schedule`` (``schedule.state`` and the ledger's
``schedule:<row>`` calls). A **firing** per rule × scope opens when the condition has held for the rule's ``for_min``
minutes, stays while it holds and clears when it stops (the recovery).

**The delivery**, through :class:`TelegramSender` (which never raises and never logs the token):

- a firing's **failing** message names the instance, the detail (redacted, then capped — the v2.11 review #3 order),
  the rule's condition in words and its incident (``<panel URL>/#/server/incidents?id=<id>``, or the id alone without
  ``LUMI_ADMIN_URL``); the firings of one instance ready in one run go as **one** message;
- it is **held** — each reason once per firing, in this order — while the rule is muted ("rule muted"), snoozed
  ("snoozed until …"), when the instance's open incident already sent another rule's message ("grouped with «…» —
  same incident"), inside a non-critical rule's quiet hours (queued: every message held for them goes as **one**
  "held overnight" message when they end), or inside the rule's rate limit (it goes when the window ends if the
  firing still holds); a message Telegram refused is tried again on the next run;
- one **recovery** ("recovered after N min"), only after its failing message went out;
- a **reminder** every ``repeat_min`` while a sent firing holds and nobody acknowledged it.

**v5.4 (LUMI-359) — the ``change`` rules** have no firing: each run reads the audit entries written since the rule's
position (kept in the state; a new rule — or one switched on again — starts at the stream's end), keeps those that
change one of its instances (:func:`admin.evaluators.is_change`) and sends an instance's changes of the run as **one**
message (:func:`admin.evaluators.change_message`). Muted → dropped; snoozed → kept until the snooze ends; a non-critical
rule's quiet hours → into the morning's "held overnight" message; the rate limit → kept, sent as one when the window
ends; a refused send → tried again next run. No recovery, no reminder.

**The owner's actions:** :meth:`ack` (stops the reminders; the firing stays listed until it clears), :meth:`snooze`
(one rule, an hour or until 08:00), :meth:`mute` / :meth:`unmute` (the rule's ``muted`` in ``alerts.yaml``),
:meth:`switch` (its ``on``); **the editor** (LUMI-354): :meth:`preview` (a rule saved — added or replaced by its id —
or deleted: validated, the ``alerts.yaml`` diff and the file's hash) and :meth:`apply` (against that hash, written
atomically, the rules read again); the first write puts the default rule in the file with the change. A broken file
is refused until it is fixed by hand. :meth:`backtest` replays a rule over the last 7 days (sends and writes nothing).

**The stores** (the panel's own folder): ``alerts-state.json`` — the firings, the acknowledgements, the snoozes, the
rate windows, the held queue — rewritten atomically after each change, so a panel restart continues;
``alerts-history.jsonl`` — each message sent or held (rule, scope, incident, what, sent or why) and each
acknowledgement, kept :data:`HISTORY_KEEP`. One lock holds the engine's writes and the API's reads (the v5.2 review #4
lesson). :meth:`observe` still returns each event (``{ts, instance, what, sent, why, rule}``) for its incident.

With the default rule (no ``alerts.yaml``) the messages are v2.11's: one failing message per episode naming the red
checks, the 10-minute limit with the held message sent at the window's end, one recovery, prod only unless listed.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import os
import threading
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Protocol

from admin import evaluators as ev
from admin import logs as lg
from admin import readers as rd
from admin import rules as rl
from admin import usage as us
from admin.health import CheckResult
from admin.registry import AlertsConfig

DETAIL_MAX = 120
TELEGRAM_API = "https://api.telegram.org"
STATE_FILE = "alerts-state.json"
HISTORY_FILE = "alerts-history.jsonl"
HISTORY_KEEP = timedelta(days=400)
HISTORY_DAYS_MAX = 400
INCIDENT_KEEP = timedelta(days=2)
FRESH = ev.FRESH  # a container's minute row older than this says nothing about now
MORNING = time(8, 0)
SNOOZES = ("1h", "morning")
BATCH_MAX = 30  # the most lines one "held overnight" message lists
TELEGRAM_MAX = 4096  # Telegram refuses a longer message (counted in UTF-16 units)
FIT_MAX = 3900  # a longer message is cut here, at a line break, and the cut note added
CUT_NOTE = "\n… (cut — the rest is in the panel's alert history)"
CHANGES_KEEP = 200  # v5.4: the most changes kept waiting per change rule and instance (then counted)
_log = logging.getLogger("lumi.admin.alerts")


class Sender(Protocol):
    def send(self, text: str) -> bool: ...


Post = Callable[[str, bytes, float], int]  # (url, JSON body, timeout) → HTTP status


def _urllib_post(url: str, body: bytes, timeout: float) -> int:  # pragma: no cover - the real network
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — a fixed https host
        return resp.status


class TelegramSender:
    """``sendMessage`` to the one chat, as the admin bot. A failure is logged (without the token) and returns
    ``False`` — never raised."""

    def __init__(self, token: str, chat_id: int, *, post: Post = _urllib_post, timeout: float = 10.0) -> None:
        self._token = token
        self.chat_id = chat_id
        self.post = post
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"TelegramSender(chat_id={self.chat_id})"

    def send(self, text: str) -> bool:
        url = f"{TELEGRAM_API}/bot{self._token}/sendMessage"
        body = json.dumps({"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True},
                          ensure_ascii=False).encode("utf-8")
        try:
            status = self.post(url, body, self.timeout)
        except Exception as exc:  # noqa: BLE001 — an alert never breaks the health runner
            why = f"{type(exc).__name__}: {exc}".replace(self._token, "•••") if self._token else type(exc).__name__
            _log.warning("alert not sent — %s", why)
            return False
        if not 200 <= int(status) < 300:
            _log.warning("alert not sent — Telegram answered HTTP %s", status)
            return False
        return True


class FakeSender:
    """The tests' sender: keeps every text; ``fail`` makes sends return False."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.fail = False

    def send(self, text: str) -> bool:
        if self.fail:
            return False
        self.sent.append(text)
        return True


class Refused(Exception):
    """An owner action the engine won't take; ``str(exc)`` says why (the route answers 409)."""


class Stale(Refused):
    """``alerts.yaml`` changed since the editor's preview (the route answers 409: preview again)."""


def held_rate(minutes: int) -> str:
    return f"held — rate limit: one failing message per rule and instance per {minutes} minutes"


HELD_RATE = held_rate(rl.DEFAULT_RATE_MIN)
NOT_SENT = "not sent — Telegram refused it or couldn't be reached"
HELD_MUTED = "held — rule muted"


@dataclass
class _Outgoing:
    """A message of one run, sent once the engine's lock is let go; ``done(ok)`` records the result under it."""

    instance: str
    text: str
    done: Callable[[bool], None]


@dataclass
class Firing:
    """One rule × scope whose condition holds (see the module doc). Times are ISO strings."""

    id: str
    rule: str
    scope: str
    since: str
    detail: str = ""
    incident: str | None = None
    sent: bool = False             # its failing message (or the quiet-hours batch) went out
    last_sent: str | None = None   # that message or the last reminder
    acked: str | None = None
    queued: bool = False           # waiting in the quiet-hours queue
    noted: list[str] = field(default_factory=list)  # the held / refused reasons already reported


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def _when(ts: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.astimezone()


def _duration(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return "under a minute"
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min"


def _short(text: str) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= DETAIL_MAX else text[:DETAIL_MAX - 1] + "…"


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _fit(text: str) -> str:
    """A message Telegram takes: past ``FIT_MAX`` UTF-16 units it is cut at the last line break, a note added."""
    if _units(text) <= FIT_MAX:
        return text
    head = text.encode("utf-16-le")[:2 * FIT_MAX].decode("utf-16-le", errors="ignore")
    cut = head.rfind("\n")
    return (head[:cut] if cut > FIT_MAX // 2 else head) + CUT_NOTE


def _hhmm(ts: str | datetime | None, now: datetime) -> str:
    when = _when(ts) if not isinstance(ts, datetime) else ts
    if when is None:
        return "?"
    when = when.astimezone(now.tzinfo)
    return when.strftime("%H:%M") if when.date() == now.date() else when.strftime("%m-%d %H:%M")


def _held_quiet(rule: rl.Rule) -> str:
    return f"held — quiet hours {rl.clock_range(rule.quiet)}, sent as one message when they end"


def _held_snoozed(until: str, now: datetime) -> str:
    """A snooze lasts at most until the next 08:00, so its time alone names it (the same words all along)."""
    when = _when(until)
    return f"held — snoozed until {when.astimezone(now.tzinfo).strftime('%H:%M') if when else '?'}"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def morning_after(now: datetime) -> datetime:
    """The next 08:00 (today's if it hasn't come yet)."""
    today = now.replace(hour=MORNING.hour, minute=MORNING.minute, second=0, microsecond=0)
    return today if now < today else today + timedelta(days=1)


class _Run:
    """One run's reads, made once and shared by its rules (the clock read once)."""

    def __init__(self, engine: Alerts, now: datetime) -> None:
        self.engine = engine
        self.now = now
        self._index: ev.RowIndex | None = None
        self._events: list[dict] | None = None
        self._spends: dict[str, list[ev.Spend]] = {}
        self._schedules: dict[str, tuple[dict, list[dict]] | None] = {}
        self._logs: dict[str, list[lg.Entry] | None] = {}

    def index(self) -> ev.RowIndex:
        if self._index is None:
            self._index = ev.RowIndex(self.engine.samples.minutes if self.engine.samples is not None else [])
        return self._index

    def box(self) -> list[CheckResult] | None:
        """The box's disk check from the newest fresh host sample (the v5.2 box reader's figure)."""
        return ev.box_results(self.index(), self.now) if self.engine.samples is not None else None

    def events(self) -> list[dict]:
        if self._events is None:
            self._events = self.engine._container_events(self.now)
        return self._events

    def spends(self, inst: rd.Instance) -> list[ev.Spend]:
        """The instance's ledger records of today and the last hour, priced."""
        if inst.name not in self._spends:
            since = min(self.now.date(), (self.now - timedelta(hours=1)).date()).isoformat()
            ttl = self.engine.rollups.ttl_of(inst) if self.engine.rollups is not None else "5m"
            self._spends[inst.name] = ev.read_spends(inst, since, ttl, self.now.tzinfo)
        return self._spends[inst.name]

    def schedule(self, name: str) -> tuple[dict, list[dict]] | None:
        """``(schedule.state, the ledger's schedule:<row> calls)`` of an instance whose scheduler is on."""
        if name not in self._schedules:
            inst = self.engine.instances.get(name)
            if inst is None or not ev.scheduler_on(inst, self.now):
                self._schedules[name] = None
            else:
                tails = self.engine._origin_tails
                tail = tails.setdefault(name, ev.OriginTail(inst.data / us.CACHE_LOG, self.now.tzinfo))
                self._schedules[name] = (ev.schedule_state(inst), tail.poll(self.now))
        return self._schedules[name]

    def scheduler_off(self, name: str) -> bool:
        """A known instance whose scheduler is off (or unreadable): its ``schedule`` rules have nothing to watch."""
        return name in self.engine.instances and self.schedule(name) is None

    def log_entries(self, name: str) -> list[lg.Entry] | None:
        """The instance's log lines its log rules may count (their lowest level, their longest window)."""
        if name not in self._logs:
            inst = self.engine.instances.get(name)
            rules = [r for r in self.engine.rules if r.on and r.kind == "log" and name in r.scope]
            if inst is None or not rules:
                self._logs[name] = None
            else:
                tail = self.engine._log_tails.get(name)
                if tail is None:
                    tail = self.engine._log_tails[name] = ev.LogTail(ev.log_sources([inst], name),
                                                                     self.now.tzinfo)
                keep = timedelta(minutes=max(r.fields["window_min"] for r in rules))
                level = min((r.fields["level"] for r in rules), key=lg.LEVELS.index)
                self._logs[name] = tail.poll(self.now, keep, level)
        return self._logs[name]

    def forget(self) -> None:
        """Drop the followers of the instances no rule reads any more."""
        engine = self.engine
        logs = {s for r in engine.rules if r.on and r.kind == "log" for s in r.scope}
        for name in [n for n in engine._log_tails if n not in logs]:
            engine._log_tails.pop(name)
        sched = {s for r in engine.rules if r.on and r.kind == "schedule" for s in rl.scopes(r, engine.known)}
        for name in [n for n in engine._origin_tails if n not in sched]:
            engine._origin_tails.pop(name)


class Alerts:
    """The rule engine over the health runs and the delivery (the clock injected; pure but for the sender and the
    panel's own files when ``home`` is given)."""

    def __init__(self, cfg: AlertsConfig, sender: Sender | None, *,
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 redact: Callable[[str, str], str] | None = None, home: Path | None = None,
                 known: rl.Known | None = None, incident_of: Callable[[str], str | None] | None = None,
                 samples: Any = None, model_failures: Callable[[str], int | None] | None = None,
                 panel_url: str | None = None, instances: Iterable[rd.Instance] = (),
                 rollups: us.Rollups | None = None, audit: Any = None) -> None:
        self.cfg = cfg
        self.sender = sender
        self.clock = clock
        self.redact = redact
        self.home = Path(home) if home is not None else None
        self.known = known or rl.Known()
        self.incident_of = incident_of
        self.samples = samples  # admin.samples.Samples — the container events and minute rows
        self.model_failures = model_failures
        self.panel_url = (panel_url or "").strip().rstrip("/") or None
        self.instances = {i.name: i for i in instances}  # v5.3 (LUMI-354): the log / usage / schedule rules' data
        self.rollups = rollups
        self.audit = audit  # v5.4: admin.audit.Audit — the change rules' stream (create_app hands the panel's in)
        self._log_tails: dict[str, ev.LogTail] = {}        # instance → its log rules' lines, followed by offset
        self._origin_tails: dict[str, ev.OriginTail] = {}  # instance → its ledger's schedule:<row> calls
        self._past: dict[str, tuple[str, dict[str, float]]] = {}  # usage scope → (today, the month's earlier days)
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()  # one run at a time: its sends happen outside ``_lock`` (code review #10)
        self._out: list[_Outgoing] = []
        self.rules: list[rl.Rule] = []
        self.problem: str | None = None
        self.firings: dict[str, Firing] = {}       # "<rule>|<scope>" → its firing
        self.holding: dict[str, str] = {}          # "<rule>|<scope>" → since when its condition holds
        self.rate: dict[str, str] = {}             # "<rule>|<scope>" → its last failing message
        self.snoozes: dict[str, str] = {}          # rule → until
        self.held: list[dict] = []                 # the quiet-hours queue
        self.incident_sent: dict[str, dict] = {}   # incident → the rule whose message went out for it
        self.last_fired: dict[str, dict] = {}      # rule → {ts, scope}
        self.last_sent: dict[str, str] = {}        # instance → its last message
        self.change_at: dict[str, str] = {}        # v5.4: change rule → the hash of the last audit entry it read
        self.changes: dict[str, dict] = {}         # v5.4: "<rule>|<scope>" → {since, texts, extra, noted} not yet sent
        self.batch_noted = False
        self._saved = ""
        self._pruned: str | None = None
        self._read: str | None = None  # alerts.yaml's text as the rules in memory were read from it
        self.reload()
        self._load_state()

    # --- the rules ---------------------------------------------------------------------------------------------------

    @property
    def on(self) -> bool:
        return self.sender is not None and self.cfg.off_reason is None

    def reload(self) -> None:
        """Read ``alerts.yaml`` again (at start, after every edit, and whenever its text changed)."""
        with self._lock:
            self._read = self._seen_text()
            self.rules, self.problem = rl.load(self.home, self.known, self.cfg)
            if self.problem:
                _log.warning("%s", self.problem)

    def _seen_text(self) -> str | None:
        try:
            return self._text()
        except (OSError, UnicodeDecodeError):
            return "\0unreadable"  # rl.load names the problem

    def _fresh(self) -> None:
        """A hand edit of ``alerts.yaml`` is read before the rules are used or written (code review #5): a broken file
        fixed by hand is used at once, and a mute or a switch never writes the rules in memory over the edit."""
        if self.home is not None and self._seen_text() != self._read:
            self.reload()

    def rule(self, rule_id: str) -> rl.Rule | None:
        return next((r for r in self.rules if r.id == rule_id), None)

    # --- the state ---------------------------------------------------------------------------------------------------

    def _state(self) -> dict:
        return {"firings": {k: asdict(f) for k, f in self.firings.items()}, "holding": self.holding,
                "rate": self.rate, "snoozes": self.snoozes, "held": self.held, "incident_sent": self.incident_sent,
                "last_fired": self.last_fired, "last_sent": self.last_sent, "batch_noted": self.batch_noted,
                "change_at": self.change_at, "changes": self.changes}

    def _load_state(self) -> None:
        if self.home is None:
            return
        try:
            data = json.loads((self.home / STATE_FILE).read_text(encoding="utf-8"))
            firings = {k: Firing(**v) for k, v in (data.get("firings") or {}).items()}
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, AttributeError):
            _log.warning("%s is unreadable — the alerts start from nothing", STATE_FILE)
            return
        self.firings = firings
        for name in ("holding", "rate", "snoozes", "incident_sent", "last_fired", "last_sent", "change_at", "changes"):
            value = data.get(name)
            if isinstance(value, dict):
                setattr(self, name, value)
        self.held = [h for h in data.get("held") or [] if isinstance(h, dict)]
        self.batch_noted = bool(data.get("batch_noted"))
        self._saved = json.dumps(self._state(), sort_keys=True, ensure_ascii=False)

    def _save(self) -> None:
        if self.home is None:
            return
        text = json.dumps(self._state(), sort_keys=True, ensure_ascii=False)
        if text == self._saved:
            return
        try:
            _write_atomic(self.home / STATE_FILE, text + "\n")
            self._saved = text
        except OSError:
            _log.warning("the alert state could not be saved")

    # --- the history -------------------------------------------------------------------------------------------------

    def _append_history(self, rows: list[dict]) -> None:
        if self.home is None or not rows:
            return
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            with (self.home / HISTORY_FILE).open("a", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            _log.warning("the alert history could not be written")

    def _read_history(self) -> list[dict]:
        if self.home is None:
            return []
        try:
            lines = (self.home / HISTORY_FILE).read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                out.append(row)
        return out

    def _prune_history(self, now: datetime) -> None:
        """At most once a day: drop the lines older than :data:`HISTORY_KEEP`."""
        day = now.date().isoformat()
        if self.home is None or self._pruned == day:
            return
        self._pruned = day
        rows = self._read_history()
        floor = now - HISTORY_KEEP
        kept = [r for r in rows if (_when(r.get("ts")) or now) >= floor]
        if len(kept) != len(rows):
            try:
                _write_atomic(self.home / HISTORY_FILE, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept))
            except OSError:
                _log.warning("the alert history could not be trimmed")

    def history(self, days: int = 30) -> list[dict]:
        """The messages sent or held in the last ``days``, newest first, each with its acknowledgement."""
        with self._lock:
            now = self.clock()
            rows = self._read_history()
        acks = {r.get("firing"): r.get("ts") for r in rows if r.get("what") == "ack"}
        floor = now - timedelta(days=max(1, min(days, HISTORY_DAYS_MAX)))
        out = [r | {"ack": acks.get(r.get("firing"))} for r in rows
               if r.get("what") != "ack" and (_when(r.get("ts")) or floor) >= floor]
        return sorted(out, key=lambda r: str(r.get("ts")))[::-1]  # newest first, a run's lines last-written first

    # --- the evaluators ------------------------------------------------------------------------------------------------

    def _clean(self, instance: str, text: str) -> str:
        return self.redact(instance, text) if self.redact is not None else text

    def _note(self, scope: str) -> Callable[[str], str]:
        """A detail's text: redacted, then capped — a cut secret can't be found (v2.11 review #3)."""
        return lambda text: _short(self._clean(scope, text))

    def _check(self, rule: rl.Rule, scope: str, latest: dict[str, list[CheckResult]],
               run: _Run) -> tuple[bool, str] | None:
        results = run.box() if scope == rl.BOX else latest.get(scope)
        if results is None:
            return None  # no run for it (or no fresh box sample): nothing changes (as v2.11)
        failures = None
        if rule.fields.get("failures") and self.model_failures is not None:
            try:
                failures = self.model_failures(scope)
            except Exception:  # noqa: BLE001 — a reader's surprise never stops the alerts
                failures = None
        return ev.check_condition(rule.fields, results, failures, self._note(scope))

    def _container(self, rule: rl.Rule, scope: str, run: _Run) -> tuple[bool, str] | None:
        if self.samples is None:
            return None
        latest = run.index().latest(scope, run.now) if rule.fields["event"] in ("memory", "cpu") else {}
        return ev.container_condition(rule.fields, scope, run.now, run.events(), latest)

    def _log(self, rule: rl.Rule, scope: str, run: _Run) -> tuple[bool, str] | None:
        entries = run.log_entries(scope)
        if entries is None:
            return None
        matches = ev.log_matches(rule.fields, entries)
        return ev.log_condition(rule.fields, matches, [e.when for e in matches], run.now, self._note(scope))

    def _usage(self, rule: rl.Rule, scope: str, run: _Run) -> tuple[bool, str] | None:
        insts = self._usage_instances(scope)
        if not insts:
            return None
        items = [s for inst in insts for s in run.spends(inst)]
        past = self._month_past(scope, insts, run.now) if rule.fields["measure"] == "forecast_month" else {}
        return ev.usage_condition(rule.fields, ev.Series(items, past), run.now)

    def _usage_instances(self, scope: str) -> list[rd.Instance]:
        names = self.known.agents.get(scope) or (scope,)
        return [self.instances[n] for n in names if n in self.instances]

    def _month_past(self, scope: str, insts: list[rd.Instance], now: datetime) -> dict[str, float]:
        """The month's earlier days' cost (the rollups), read once a day per scope."""
        today = now.date()
        cached = self._past.get(scope)
        if cached is None or cached[0] != today.isoformat():
            cached = (today.isoformat(), ev.day_totals(self.rollups, insts, today.replace(day=1),
                                                       today - timedelta(days=1)))
            self._past[scope] = cached
        return cached[1]

    def _schedule(self, rule: rl.Rule, scope: str, run: _Run) -> tuple[bool, str] | None:
        found = run.schedule(scope)
        if found is None:
            return None
        state, calls = found
        tz = run.now.tzinfo
        firings = sorted(ev.state_firings(state, rule.fields["row"], tz)
                         + ev.origin_firings(calls, rule.fields["row"], tz))
        return ev.schedule_condition(rule.fields, firings, run.now)

    def _evaluate(self, rule: rl.Rule, scope: str, latest: dict[str, list[CheckResult]],
                  run: _Run) -> tuple[bool, str] | None:
        try:
            if rule.kind == "check":
                return self._check(rule, scope, latest, run)
            if rule.kind == "container":
                return self._container(rule, scope, run)
            if rule.kind == "log":
                return self._log(rule, scope, run)
            if rule.kind == "usage":
                return self._usage(rule, scope, run)
            return self._schedule(rule, scope, run)
        except Exception:  # noqa: BLE001 — one rule's surprise never stops the others
            _log.warning("the alert rule %s could not be evaluated on %s", rule.id, scope, exc_info=True)
            return None

    # --- the run -----------------------------------------------------------------------------------------------------

    def _link(self, incident: str | None) -> str:
        if not incident:
            return ""
        return f"{self.panel_url}/#/server/incidents?id={incident}" if self.panel_url else f"incident {incident}"

    def _incident(self, scope: str) -> str | None:
        if self.incident_of is None or scope == rl.BOX:
            return None
        try:
            return self.incident_of(scope)
        except Exception:  # noqa: BLE001 — as above
            return None

    def _queue(self, instance: str, text: str, done: Callable[[bool], None]) -> None:
        """A message to send after the run lets the lock go — a send may block 10 s, and the routes wait on the lock
        (code review #10). ``instance`` is "" for the overnight batch."""
        self._out.append(_Outgoing(instance, _fit(self._clean(instance, text)), done))

    def _deliver(self, out: list[_Outgoing]) -> list[tuple[_Outgoing, bool]]:
        """Send each message (outside the lock); a sender's surprise is a refusal."""
        results = []
        for item in out:
            try:
                ok = self.sender is not None and bool(self.sender.send(item.text))
            except Exception:  # noqa: BLE001 — an alert never breaks the health runner
                ok = False
            results.append((item, ok))
        return results

    def _snoozed(self, rule_id: str, now: datetime) -> str | None:
        until = self.snoozes.get(rule_id)
        return until if until and (_when(until) or now) > now else None

    def _grouped(self, rule: rl.Rule, firing: Firing) -> str | None:
        """The words of the alert this firing's incident was already told by — only while that incident is still the
        instance's open one, and never a critical rule behind a non-critical one (code review #3)."""
        first = self.incident_sent.get(firing.incident or "")
        if not first or first.get("rule") == rule.id or self._incident(firing.scope) != firing.incident:
            return None
        lead = first.get("severity") or getattr(self.rule(str(first.get("rule"))), "severity", None)
        if rule.severity == "critical" and lead != "critical":
            return None
        return str(first.get("words"))

    def _hold(self, rule: rl.Rule, firing: Firing, now: datetime) -> tuple[str, str] | None:
        """Why this firing's failing message can't go now (the reason, its words), or ``None``."""
        if rule.muted:
            return "muted", HELD_MUTED
        if until := self._snoozed(rule.id, now):
            return "snoozed", _held_snoozed(until, now)
        if (words := self._grouped(rule, firing)) is not None:
            return "grouped", f"held — grouped with «{words}» — same incident"
        if rule.severity != "critical" and rl.in_window(rule.quiet, now):
            return "quiet_hours", _held_quiet(rule)
        last = _when(self.rate.get(f"{rule.id}|{firing.scope}"))
        if rule.rate_limit_min and last is not None and now - last < timedelta(minutes=rule.rate_limit_min):
            return "rate_limit", held_rate(rule.rate_limit_min)
        return None

    def observe(self, latest: dict[str, list[CheckResult]]) -> list[dict]:
        """Evaluate the rules over one health run and deliver what it calls for. Returns the events for the incidents:
        each message sent, and each reason a message was held or refused (once per firing)."""
        if not self.on:
            return []
        with self._run_lock:
            return self._observe(latest)

    def _observe(self, latest: dict[str, list[CheckResult]]) -> list[dict]:
        with self._lock:
            self._fresh()
            now = self.clock()
            stamp = _iso(now)
            events: list[dict] = []
            lines: list[dict] = []

            def note(rule: rl.Rule, firing: Firing, what: str, sent: bool, why: str | None, reason: str | None,
                     *, event: bool = True) -> None:
                if not sent:
                    if f"{what}: {why}" in firing.noted:
                        return
                    firing.noted.append(f"{what}: {why}")
                lines.append({"ts": stamp, "firing": firing.id, "rule": rule.id, "words": rule.words,
                              "severity": rule.severity, "scope": firing.scope, "incident": firing.incident,
                              "what": what, "sent": sent, "why": why, "reason": reason})
                if event:
                    events.append({"ts": stamp, "instance": firing.scope, "what": what, "sent": sent, "why": why,
                                   "rule": rule.id})

            run = _Run(self, now)
            recovered: list[tuple[rl.Rule, Firing]] = []
            seen: set[str] = set()
            for rule in self.rules:
                if not rule.on or not rule.evaluated or rule.kind == "change":
                    continue  # a change rule has no firing: _read_changes below
                for scope in rl.scopes(rule, self.known):
                    key = f"{rule.id}|{scope}"
                    if rule.kind == "schedule" and run.scheduler_off(scope):
                        continue  # switched off: its firing clears without a recovery, as a rule switched off does
                        # (code review #9 — it stayed, "no data", with its reminders, for ever)
                    result = self._evaluate(rule, scope, latest, run)
                    if result is None:
                        if key in self.firings or key in self.holding:
                            seen.add(key)  # no data this run: it stays as it was
                        continue
                    seen.add(key)
                    holds, detail = result
                    if not holds:
                        self.holding.pop(key, None)
                        firing = self.firings.pop(key, None)
                        if firing is not None:
                            recovered.append((rule, firing))
                        continue
                    since = self.holding.setdefault(key, stamp)
                    if now - (_when(since) or now) < timedelta(minutes=rule.fields.get("for_min") or 0):
                        continue
                    firing = self.firings.get(key)
                    if firing is None:
                        start = _when(since) or now
                        firing = Firing(id=f"{rule.id}.{scope}.{start.strftime('%Y%m%dT%H%M')}", rule=rule.id,
                                        scope=scope, since=since)
                        self.firings[key] = firing
                        self.last_fired[rule.id] = {"ts": stamp, "scope": scope}
                    firing.detail = detail
                    firing.incident = firing.incident or self._incident(scope)
            for key in [k for k in self.firings if k not in seen]:  # a rule gone, off or no longer scoped
                gone = self.firings.pop(key)
                self.held = [h for h in self.held if h.get("firing") != gone.id]
            for key in [k for k in self.holding if k not in seen]:
                self.holding.pop(key, None)
            run.forget()
            self._read_changes(stamp)

            self._out = []
            self._deliver_batch(now, stamp, lines, events)
            for rule, firing in recovered:
                self._recover(rule, firing, now, note)
            self._deliver_failing(now, note)
            self._deliver_reminders(now, stamp, note)
            self._deliver_changes(now, stamp, lines)
            out, self._out = self._out, []
        results = self._deliver(out)  # the lock let go: the routes answer while Telegram is slow or down
        with self._lock:
            for item, ok in results:
                if ok and item.instance:
                    self.last_sent[item.instance] = stamp
                item.done(ok)
            self._tidy(now)
            self._save()
            self._append_history(lines)
            self._prune_history(now)
            return events

    def _container_events(self, now: datetime) -> list[dict]:
        if self.samples is None:
            return []
        span = max([r.fields.get("window_min") or 0 for r in self.rules if r.kind == "container"] + [1])
        try:
            return self.samples.events(since=now - timedelta(minutes=span))
        except Exception:  # noqa: BLE001 — a reader's surprise never stops the alerts
            return []

    # --- v5.4 (LUMI-359): the change rules ------------------------------------------------------------------------

    def _read_changes(self, stamp: str) -> None:
        """Each change rule reads the audit from its position: the matching entries wait in ``changes`` per instance."""
        rules = [r for r in self.rules if r.kind == "change"]
        ids = {r.id for r in rules if r.on}
        for rule_id in [k for k in self.change_at if k not in ids]:  # gone or off: starts at the end when back
            self.change_at.pop(rule_id)
        for key in [k for k in self.changes if k.split("|", 1)[0] not in ids]:
            self.changes.pop(key)
        if self.audit is None:
            return
        for rule in rules:
            if not rule.on:
                continue
            at = self.change_at.get(rule.id)
            try:
                newer, head, found = self.audit.after(at)
            except Exception:  # noqa: BLE001 — a reader's surprise never stops the alerts
                _log.warning("the audit could not be read for the change rule %s", rule.id, exc_info=True)
                continue
            if head is not None:
                self.change_at[rule.id] = head
            if at is not None and not found:
                _log.warning("the change rule %s lost its place in the audit — it reads on from the end", rule.id)
            for entry in newer:
                scope = entry.get("instance")
                if scope not in rule.scope or not ev.is_change(entry, rule.fields["sources"]):
                    continue
                pending = self.changes.setdefault(f"{rule.id}|{scope}",
                                                  {"since": entry.get("ts"), "texts": [], "extra": 0, "noted": []})
                if len(pending["texts"]) < CHANGES_KEEP:
                    pending["texts"].append(ev.change_text(entry))
                else:
                    pending["extra"] += 1
                self.last_fired[rule.id] = {"ts": stamp, "scope": scope}

    def _deliver_changes(self, now: datetime, stamp: str, lines: list[dict]) -> None:
        """Each instance's waiting changes as one message — or held, as any rule's message is (see the module doc)."""
        for key, pending in list(self.changes.items()):
            rule_id, scope = key.split("|", 1)
            rule = self.rule(rule_id)
            texts = [*pending.get("texts", []),
                     *([f"… and {pending['extra']} more (the panel's audit)"] if pending.get("extra") else [])]
            if rule is None or not texts:
                self.changes.pop(key, None)
                continue

            def note(sent: bool, why: str | None, reason: str | None, *, rule: rl.Rule = rule, scope: str = scope,
                     pending: dict = pending, texts: list[str] = texts) -> None:
                if not sent and reason in pending["noted"]:
                    return
                if not sent and reason:
                    pending["noted"].append(reason)
                lines.append({"ts": stamp, "firing": None, "rule": rule.id, "words": rule.words,
                              "severity": rule.severity, "scope": scope, "incident": None, "what": "change",
                              "sent": sent, "why": why, "reason": reason,
                              "detail": _short(self._clean(scope, "; ".join(texts)))})

            if rule.muted:
                note(False, HELD_MUTED, "muted")
                self.changes.pop(key, None)  # a muted rule's change is dropped, never sent later
                continue
            if until := self._snoozed(rule.id, now):
                note(False, _held_snoozed(until, now), "snoozed")
                continue
            if rule.severity != "critical" and rl.in_window(rule.quiet, now):
                self.held.append({"change": True, "firing": None, "key": key, "rule": rule.id, "words": rule.words,
                                  "scope": scope, "since": pending.get("since"), "incident": None, "ended": None,
                                  "detail": "; ".join(texts)})
                note(False, _held_quiet(rule), "quiet_hours")
                self.changes.pop(key, None)
                continue
            last = _when(self.rate.get(key))
            if rule.rate_limit_min and last is not None and now - last < timedelta(minutes=rule.rate_limit_min):
                note(False, f"held — rate limit: one change message per rule and instance per "
                            f"{rule.rate_limit_min} minutes, the rest sent as one when it ends", "rate_limit")
                continue

            def done(ok: bool, *, key: str = key, note: Callable[..., None] = note) -> None:
                if ok:
                    self.rate[key] = stamp
                    self.changes.pop(key, None)
                    note(True, None, None)
                else:
                    note(False, NOT_SENT, "refused")

            self._queue(scope, ev.change_message(scope, texts), done)

    def _recover(self, rule: rl.Rule, firing: Firing, now: datetime, note: Callable[..., None]) -> None:
        for entry in self.held:  # waiting for the morning: it says "recovered" there instead
            if entry.get("firing") == firing.id:
                entry["ended"] = _iso(now)
        if not firing.sent:
            return  # no recovery without a failing message (v2.11)
        # code review #8: a muted rule sends no recovery; inside a non-critical rule's quiet hours it goes in the
        # morning's "held overnight" message (a snoozed rule's recovery still goes: the snooze holds the failing ones)
        if rule.muted:
            note(rule, firing, "recovered", False, HELD_MUTED, "muted")
            return
        if rule.severity != "critical" and rl.in_window(rule.quiet, now):
            self.held.append({"firing": firing.id, "key": f"{rule.id}|{firing.scope}", "rule": rule.id,
                              "words": rule.words, "scope": firing.scope, "since": firing.since,
                              "detail": firing.detail, "incident": firing.incident, "ended": _iso(now)})
            note(rule, firing, "recovered", False, _held_quiet(rule), "quiet_hours")
            return
        took = _duration(now - (_when(firing.since) or now))

        def done(ok: bool) -> None:
            note(rule, firing, "recovered", ok, None if ok else NOT_SENT, None if ok else "refused")

        self._queue(firing.scope, f"✓ Lumi {firing.scope} recovered after {took} — «{rule.words}»", done)

    def _deliver_failing(self, now: datetime, note: Callable[..., None]) -> None:
        ready: dict[str, list[tuple[rl.Rule, Firing]]] = {}
        for key, firing in self.firings.items():
            rule = self.rule(firing.rule)
            if rule is None or firing.sent or firing.queued:
                continue
            firing.incident = firing.incident or self._incident(firing.scope)
            hold = self._hold(rule, firing, now)
            if hold is not None:
                reason, why = hold
                if reason == "quiet_hours":
                    firing.queued = True
                    self.held.append({"firing": firing.id, "key": key, "rule": rule.id, "words": rule.words,
                                      "scope": firing.scope, "since": firing.since, "detail": firing.detail,
                                      "incident": firing.incident, "ended": None})
                note(rule, firing, "failing", False, why, reason)
                continue
            ready.setdefault(firing.scope, []).append((rule, firing))
        for scope, items in ready.items():
            parts = [f"{f.detail} — «{r.words}»" if f.detail else f"«{r.words}»" for r, f in items]
            incident = next((f.incident for _, f in items if f.incident), None)
            link = self._link(incident)
            text = f"⚠ Lumi {scope} failing: " + "; ".join(parts) + (f"\n{link}" if link else "")
            self._queue(scope, text, self._failing_done(items, incident, now, note))

    def _failing_done(self, items: list[tuple[rl.Rule, Firing]], incident: str | None, now: datetime,
                      note: Callable[..., None]) -> Callable[[bool], None]:
        def done(ok: bool) -> None:
            for rule, firing in items:
                if ok:
                    firing.sent, firing.last_sent = True, _iso(now)
                    self.rate[f"{rule.id}|{firing.scope}"] = _iso(now)
                    note(rule, firing, "failing", True, None, None)
                else:
                    note(rule, firing, "failing", False, NOT_SENT, "refused")
            if ok and incident and incident not in self.incident_sent:
                lead = items[0][0]
                critical = any(r.severity == "critical" for r, _ in items)  # what may be grouped behind it
                self.incident_sent[incident] = {"rule": lead.id, "words": lead.words, "ts": _iso(now),
                                                "severity": "critical" if critical else lead.severity}

        return done

    def _deliver_batch(self, now: datetime, stamp: str, lines: list[dict], events: list[dict]) -> None:
        """The messages held for quiet hours that have ended go as one — a muted rule's are dropped (it is never sent),
        a snoozed rule's wait for the snooze's end (code review #8)."""
        due = []
        for entry in list(self.held):
            rule = self.rule(str(entry.get("rule")))
            if rule is not None and rule.muted:
                self.held.remove(entry)
                firing = self.firings.get(str(entry.get("key")))
                if firing is not None and firing.id == entry.get("firing"):
                    firing.queued = False  # unmuted while it still holds: its failing message goes then
                lines.append(self._batch_line(entry, stamp, False) | {"why": HELD_MUTED, "reason": "muted"})
                continue
            if rule is not None and self._snoozed(rule.id, now):
                continue
            if rule is None or rule.severity == "critical" or not rl.in_window(rule.quiet, now):
                due.append(entry)
        if not due:
            return
        rows = []
        for entry in due:
            if entry.get("change"):  # v5.4: a change held for the quiet hours — what changed, no state
                rows.append(f"· {entry.get('scope')} {_hhmm(entry.get('since'), now)}: 🔧 {entry.get('detail')}")
                continue
            state = (f"recovered after {_duration((_when(entry['ended']) or now) - (_when(entry.get('since')) or now))}"
                     if entry.get("ended") else "still failing")
            link = self._link(entry.get("incident"))
            detail = f"{entry.get('detail')} — " if entry.get("detail") else ""
            rows.append(f"· {entry.get('scope')} {_hhmm(entry.get('since'), now)}: {detail}«{entry.get('words')}» — "
                        f"{state}" + (f" — {link}" if link else ""))
        if len(rows) > BATCH_MAX:
            rows = [*rows[:BATCH_MAX], f"… and {len(rows) - BATCH_MAX} more (the panel's alert history)"]
        text = "⏸ Lumi — held overnight:\n" + "\n".join(rows)
        self._queue("", text, lambda ok: self._batch_done(ok, due, stamp, lines, events))

    def _batch_done(self, ok: bool, due: list[dict], stamp: str, lines: list[dict], events: list[dict]) -> None:
        if not ok:
            if not self.batch_noted:
                self.batch_noted = True
                for entry in due:
                    lines.append(self._batch_line(entry, stamp, False))
            return
        self.batch_noted = False
        for entry in due:
            if entry not in self.held:
                continue
            self.held.remove(entry)
            firing = self.firings.get(str(entry.get("key")))
            live = firing is not None and firing.id == entry.get("firing")
            if live:
                firing.sent, firing.queued, firing.last_sent = True, False, stamp
                self.rate[str(entry.get("key"))] = stamp
                self.last_sent[firing.scope] = stamp
                events.append({"ts": stamp, "instance": firing.scope, "what": "quiet-hours batch", "sent": True,
                               "why": None, "rule": entry.get("rule")})
            lines.append(self._batch_line(entry, stamp, True))

    @staticmethod
    def _batch_line(entry: dict, stamp: str, sent: bool) -> dict:
        return {"ts": stamp, "firing": entry.get("firing"), "rule": entry.get("rule"), "words": entry.get("words"),
                "scope": entry.get("scope"), "incident": entry.get("incident"), "what": "quiet-hours batch",
                "sent": sent, "why": None if sent else NOT_SENT, "reason": None if sent else "refused"}

    def _deliver_reminders(self, now: datetime, stamp: str, note: Callable[..., None]) -> None:
        for firing in self.firings.values():
            rule = self.rule(firing.rule)
            if rule is None or not rule.repeat_min or not firing.sent or firing.acked:
                continue
            if rule.kind == "schedule" and rule.fields.get("between") and not rl.in_window(rule.fields["between"], now):
                continue  # its condition says nothing outside the window: no reminder there either (code review #9)
            last = _when(firing.last_sent) or now
            if now - last < timedelta(minutes=rule.repeat_min):
                continue
            hold = None
            if rule.muted:
                hold = ("muted", HELD_MUTED)
            elif until := self._snoozed(rule.id, now):
                hold = ("snoozed", _held_snoozed(until, now))
            elif rule.severity != "critical" and rl.in_window(rule.quiet, now):
                hold = ("quiet_hours", f"held — quiet hours {rl.clock_range(rule.quiet)}")
            if hold is not None:
                note(rule, firing, "reminder", False, hold[1], hold[0], event=False)
                continue
            took = _duration(now - (_when(firing.since) or now))
            link = self._link(firing.incident)
            text = (f"🔁 Lumi {firing.scope} still failing since {_hhmm(firing.since, now)} ({took}): "
                    + (f"{firing.detail} — " if firing.detail else "") + f"«{rule.words}»"
                    + (f"\n{link}" if link else ""))
            self._queue(firing.scope, text, self._reminder_done(rule, firing, stamp, note))

    @staticmethod
    def _reminder_done(rule: rl.Rule, firing: Firing, stamp: str, note: Callable[..., None]) -> Callable[[bool], None]:
        def done(ok: bool) -> None:
            if ok:
                firing.last_sent = stamp
            note(rule, firing, "reminder", ok, None if ok else NOT_SENT, None if ok else "refused", event=ok)

        return done

    def _tidy(self, now: datetime) -> None:
        self.snoozes = {r: u for r, u in self.snoozes.items() if (_when(u) or now) > now}
        floor = now - INCIDENT_KEEP
        self.incident_sent = {i: s for i, s in self.incident_sent.items() if (_when(s.get("ts")) or now) >= floor}

    # --- the owner's actions -----------------------------------------------------------------------------------------

    def _firing_of(self, firing_id: str) -> Firing:
        found = next((f for f in self.firings.values() if f.id == firing_id), None)
        if found is None:
            raise KeyError(firing_id)
        return found

    def _rule_of(self, rule_id: str) -> rl.Rule:
        found = self.rule(rule_id)
        if found is None:
            raise KeyError(rule_id)
        return found

    def ack(self, firing_id: str) -> dict:
        """Stop a firing's reminders (it stays listed until it clears). :class:`KeyError` for an unknown firing."""
        with self._lock:
            firing = self._firing_of(firing_id)
            rule = self._rule_of(firing.rule)
            if firing.acked is None:
                now = self.clock()
                firing.acked = _iso(now)
                self._save()
                self._append_history([{"ts": firing.acked, "firing": firing.id, "rule": rule.id,
                                       "words": rule.words, "scope": firing.scope, "what": "ack"}])
            return self._firing_view(firing, self.clock())

    def snooze(self, rule_id: str, until: str) -> dict:
        """Hold one rule's messages for an hour (``1h``) or until 08:00 (``morning``)."""
        if until not in SNOOZES:
            raise ValueError(f"until must be one of {', '.join(SNOOZES)}")
        with self._lock:
            self._fresh()
            rule = self._rule_of(rule_id)
            now = self.clock()
            end = now + timedelta(hours=1) if until == "1h" else morning_after(now)
            self.snoozes[rule.id] = _iso(end)
            self._save()
            return self._rule_view(rule, now)

    def _writable(self, what: str) -> None:
        if self.problem:
            raise Refused(f"{self.problem.split(' — the default')[0]} — fix the file before {what}")

    def _set(self, rule_id: str, what: str, **change: Any) -> dict:
        """One rule's field in ``alerts.yaml`` (the defaults written out with it the first time)."""
        with self._lock:
            self._fresh()
            rule = self._rule_of(rule_id)
            self._writable(what)
            if any(getattr(rule, k) != v for k, v in change.items()):
                rules = [replace(r, **change) if r.id == rule.id else r for r in self.rules]
                if self.home is not None:
                    rl.save(self.home, rules)
                self.rules = rules
            return self._rule_view(self._rule_of(rule_id), self.clock())

    def mute(self, rule_id: str, muted: bool = True) -> dict:
        """Keep a rule evaluated and recorded but never sent (``muted`` in ``alerts.yaml``), or send it again."""
        return self._set(rule_id, "muting a rule", muted=muted)

    def unmute(self, rule_id: str) -> dict:
        return self.mute(rule_id, False)

    def switch(self, rule_id: str, on: bool) -> dict:
        """Turn a rule on or off (``on`` in ``alerts.yaml``); an off rule isn't evaluated and its firing clears."""
        return self._set(rule_id, "turning a rule on or off", on=on)

    # --- the editor (LUMI-354) -----------------------------------------------------------------------------------------

    def _text(self) -> str | None:
        if self.home is None:
            return None
        try:
            return (self.home / rl.FILE).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    @staticmethod
    def file_hash(text: str | None) -> str:
        """The hash an apply is checked against (an absent file has its own)."""
        return hashlib.sha256(("\0absent" if text is None else text).encode("utf-8")).hexdigest()

    def _change(self, change: dict) -> tuple[list[rl.Rule], str, rl.Rule]:
        """The rules after one change — ``{"rule": {…}}`` saves (adds, or replaces the rule with its id) and
        ``{"delete": id}`` deletes — its action and its rule. :class:`admin.rules.RuleError` (the route's 422),
        :class:`KeyError` (an unknown id to delete), :class:`Refused` (a broken file)."""
        if not isinstance(change, dict) or ("rule" in change) == ("delete" in change):
            raise rl.RuleError("give a rule to save (rule: {…}) or an id to delete (delete: id)")
        self._writable("editing the rules")
        if "delete" in change:
            old = self._rule_of(str(change["delete"]))
            return [r for r in self.rules if r.id != old.id], "delete", old
        rule = rl.validate(change["rule"], self.known)
        known = self.rule(rule.id) is not None
        rules = [rule if r.id == rule.id else r for r in self.rules] if known else [*self.rules, rule]
        return rules, "save", rule

    def preview(self, change: dict) -> dict:
        """A change's ``alerts.yaml`` diff and the file's hash; nothing is written."""
        with self._lock:
            self._fresh()
            text = self._text()
            rules, action, rule = self._change(change)
            after = rl.dump(rules)
            diff = "".join(difflib.unified_diff((text or "").splitlines(keepends=True), after.splitlines(keepends=True),
                                                fromfile=rl.FILE if text is not None else f"{rl.FILE} (absent)",
                                                tofile=rl.FILE))
            return {"action": action, "id": rule.id, "words": rule.words,
                    "rule": rule.view() if action == "save" else None,
                    "new": action == "save" and self.rule(rule.id) is None, "changed": (text or "") != after,
                    "diff": diff, "hash": self.file_hash(text), "first_write": text is None}

    def apply(self, change: dict, expected: str) -> dict:
        """Write a previewed change — refused (:class:`Stale`) when the file changed since its hash — atomically, and
        read the rules again. Returns the change's action, id and words."""
        with self._lock:
            if self.home is None:
                raise Refused("the alert rules have no folder on this panel")
            if self.file_hash(self._text()) != expected:
                raise Stale(f"{rl.FILE} changed since the preview — preview again")
            self._fresh()
            rules, action, rule = self._change(change)
            rl.save(self.home, rules)
            self.reload()
            return {"action": action, "id": rule.id, "words": rule.words}

    # --- the back-test (LUMI-354) --------------------------------------------------------------------------------------

    def backtest(self, rule: rl.Rule, *, health: Any = None, note: Callable[[str], str] | None = None) -> dict:
        """How many times ``rule`` would have fired in the last 7 days, replayed over the stored data (nothing sent,
        nothing written); each detail from the data redacted (``note``, else the engine's redaction), then capped."""
        clean = note or (lambda text: self._clean("", text))
        stores = ev.Stores(instances=list(self.instances.values()), known=self.known, health=health,
                           samples=self.samples, rollups=self.rollups, audit=self.audit)
        return ev.backtest(rule, stores, self.clock(), lambda text: _short(clean(text)))

    # --- the views ---------------------------------------------------------------------------------------------------

    def _rule_view(self, rule: rl.Rule, now: datetime) -> dict:
        return rule.view() | {"snoozed_until": self._snoozed(rule.id, now), "last_fired": self.last_fired.get(rule.id)}

    def _firing_view(self, firing: Firing, now: datetime) -> dict:
        rule = self.rule(firing.rule)
        since = _when(firing.since)
        return {"id": firing.id, "rule": firing.rule, "words": rule.words if rule else firing.rule,
                "severity": rule.severity if rule else None, "scope": firing.scope, "since": firing.since,
                "duration_s": int((now - since).total_seconds()) if since else None, "detail": firing.detail,
                "incident": firing.incident, "sent": firing.sent, "last_sent": firing.last_sent,
                "acked": firing.acked, "queued": firing.queued, "snoozed_until": self._snoozed(firing.rule, now),
                "muted": bool(rule and rule.muted)}

    def status(self) -> dict:
        """On / off (and why), the instances ``admin.yaml`` names, the last message times. (The v2.11 ``failing`` list
        is gone since LUMI-356: the page reads the firing alerts of :meth:`view`.)"""
        with self._lock:
            return {"on": self.on, "why": None if self.on else (self.cfg.off_reason or "alerts are off"),
                    "instances": list(self.cfg.instances), "last_sent": dict(self.last_sent)}

    def view(self) -> dict:
        """``GET /api/alerts``: the status, the rules with their words and last firing, the firing alerts with their
        acknowledgement and snooze, and the file's problem."""
        with self._lock:
            self._fresh()
            now = self.clock()
            return self.status() | {
                "rules": [self._rule_view(r, now) for r in self.rules],
                "firing": [self._firing_view(f, now) for f in sorted(self.firings.values(), key=lambda f: f.since)],
                "problem": self.problem, "file": rl.FILE}
