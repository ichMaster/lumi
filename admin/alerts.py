"""Alerts through a **dedicated admin bot** (v2.11, LUMI-262; its own BotFather token in the admin ``secrets.yaml``,
never her prod or dev bot) — since v5.3 (LUMI-353) **from rules** (:mod:`admin.rules`, ``alerts.yaml``).

After each health run :meth:`Alerts.observe` evaluates every rule that is on, per scope (an instance, or the box).
This version evaluates ``check`` (the run's results; for ``model`` also the model failures of the last hour) and
``container`` (the v5.2 container events and minute samples); a ``log``, ``usage`` or ``schedule`` rule is kept and
listed but evaluates once LUMI-354 lands. A **firing** per rule × scope opens when the condition has held for the
rule's ``for_min`` minutes, stays while it holds and clears when it stops (the recovery).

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

**The owner's actions:** :meth:`ack` (stops the reminders; the firing stays listed until it clears), :meth:`snooze`
(one rule, an hour or until 08:00), :meth:`mute` / :meth:`unmute` (the rule's ``muted`` in ``alerts.yaml``).

**The stores** (the panel's own folder): ``alerts-state.json`` — the firings, the acknowledgements, the snoozes, the
rate windows, the held queue — rewritten atomically after each change, so a panel restart continues;
``alerts-history.jsonl`` — each message sent or held (rule, scope, incident, what, sent or why) and each
acknowledgement, kept :data:`HISTORY_KEEP`. One lock holds the engine's writes and the API's reads (the v5.2 review #4
lesson). :meth:`observe` still returns each event (``{ts, instance, what, sent, why, rule}``) for its incident.

With the default rule (no ``alerts.yaml``) the messages are v2.11's: one failing message per episode naming the red
checks, the 10-minute limit with the held message sent at the window's end, one recovery, prod only unless listed.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Protocol

from admin import containers as ct
from admin import rules as rl
from admin.health import AMBER, RED, CheckResult
from admin.registry import AlertsConfig

DETAIL_MAX = 120
TELEGRAM_API = "https://api.telegram.org"
STATE_FILE = "alerts-state.json"
HISTORY_FILE = "alerts-history.jsonl"
HISTORY_KEEP = timedelta(days=400)
HISTORY_DAYS_MAX = 400
INCIDENT_KEEP = timedelta(days=2)
FRESH = timedelta(minutes=2)  # a container's minute row older than this says nothing about now
MORNING = time(8, 0)
SNOOZES = ("1h", "morning")
BATCH_MAX = 30  # the most lines one "held overnight" message lists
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


def held_rate(minutes: int) -> str:
    return f"held — rate limit: one failing message per rule and instance per {minutes} minutes"


HELD_RATE = held_rate(rl.DEFAULT_RATE_MIN)
NOT_SENT = "not sent — Telegram refused it or couldn't be reached"
HELD_MUTED = "held — rule muted"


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


def _hhmm(ts: str | datetime | None, now: datetime) -> str:
    when = _when(ts) if not isinstance(ts, datetime) else ts
    if when is None:
        return "?"
    when = when.astimezone(now.tzinfo)
    return when.strftime("%H:%M") if when.date() == now.date() else when.strftime("%m-%d %H:%M")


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


class Alerts:
    """The rule engine over the health runs and the delivery (the clock injected; pure but for the sender and the
    panel's own files when ``home`` is given)."""

    def __init__(self, cfg: AlertsConfig, sender: Sender | None, *,
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 redact: Callable[[str, str], str] | None = None, home: Path | None = None,
                 known: rl.Known | None = None, incident_of: Callable[[str], str | None] | None = None,
                 samples: Any = None, model_failures: Callable[[str], int | None] | None = None,
                 panel_url: str | None = None) -> None:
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
        self._lock = threading.RLock()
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
        self.batch_noted = False
        self._saved = ""
        self._pruned: str | None = None
        self.reload()
        self._load_state()

    # --- the rules ---------------------------------------------------------------------------------------------------

    @property
    def on(self) -> bool:
        return self.sender is not None and self.cfg.off_reason is None

    def reload(self) -> None:
        """Read ``alerts.yaml`` again (at start and after every edit)."""
        with self._lock:
            self.rules, self.problem = rl.load(self.home, self.known, self.cfg)
            if self.problem:
                _log.warning("%s", self.problem)

    def rule(self, rule_id: str) -> rl.Rule | None:
        return next((r for r in self.rules if r.id == rule_id), None)

    # --- the state ---------------------------------------------------------------------------------------------------

    def _state(self) -> dict:
        return {"firings": {k: asdict(f) for k, f in self.firings.items()}, "holding": self.holding,
                "rate": self.rate, "snoozes": self.snoozes, "held": self.held, "incident_sent": self.incident_sent,
                "last_fired": self.last_fired, "last_sent": self.last_sent, "batch_noted": self.batch_noted}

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
        for name in ("holding", "rate", "snoozes", "incident_sent", "last_fired", "last_sent"):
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

    def _check(self, rule: rl.Rule, scope: str, latest: dict[str, list[CheckResult]]) -> tuple[bool, str] | None:
        results = latest.get(scope)
        if results is None:
            return None  # no run for it: nothing changes (as v2.11)
        f = rule.fields
        statuses = (RED,) if f["turns"] == "red" else (AMBER, RED)
        hit = [r for r in results if r.status in statuses and (f["check"] == rl.ANY or r.name == f["check"])]
        parts = [f"{r.name} ({_short(self._clean(scope, r.detail))})" if r.detail else r.name
                 for r in hit]  # redacted before the cap: a cut secret can't be found (review #3)
        if f.get("failures") and self.model_failures is not None:
            try:
                failures = self.model_failures(scope)
            except Exception:  # noqa: BLE001 — a reader's surprise never stops the alerts
                failures = None
            if failures is not None and failures >= f["failures"]:
                parts.append(f"{failures} model failures in the last hour")
        return bool(parts), ", ".join(parts)

    def _container(self, rule: rl.Rule, scope: str, now: datetime, events: list[dict]) -> tuple[bool, str] | None:
        if self.samples is None:
            return None
        f = rule.fields
        event, services = f["event"], set(f.get("services") or ())

        def mine(service: Any) -> bool:
            return not services or service in services

        if event in ("memory", "cpu"):
            parts = []
            latest: dict[str, dict] = {}
            for row in self.samples.minutes:
                if row.get("group") == scope and mine(row.get("service")):
                    latest[str(row.get("service"))] = row
            for service, row in latest.items():
                when = _when(row.get("ts"))
                if when is None or now - when > FRESH:
                    continue
                if event == "memory":
                    mem, limit = row.get("mem"), row.get("limit")
                    if not isinstance(mem, int | float) or not isinstance(limit, int | float) or limit <= 0:
                        continue
                    value = mem / limit * 100
                    if value > f["percent"]:
                        parts.append(f"{service} memory {value:.0f} % of the limit")
                else:
                    value = row.get("cpu")
                    if isinstance(value, int | float) and value > f["percent"]:
                        parts.append(f"{service} CPU {value:.0f} %")
            return bool(parts), ", ".join(parts)
        floor = now - timedelta(minutes=f["window_min"])
        recent = [e for e in events if e.get("group") == scope and mine(e.get("service"))
                  and (_when(e.get("ts")) or floor) > floor]
        if event == "restarts":
            counts: dict[str, int] = {}
            for e in recent:
                if e.get("what") == "restart":
                    counts[str(e.get("service"))] = counts.get(str(e.get("service")), 0) + 1
            parts = [f"{s}: {n} restarts in {f['window_min']} min" for s, n in counts.items() if n >= f["count"]]
            return bool(parts), ", ".join(parts)
        parts = []
        for e in recent:
            service, what = e.get("service"), e.get("what")
            oom = what == "die" and bool(e.get("oom"))
            if event in ("restart_or_oom", "oom") and oom:
                parts.append(f"{service} OOM killed (exit {e.get('exit_code')})")
            elif event == "restart_or_oom" and what == "restart":
                parts.append(f"{service} restarted")
            elif event == "exit_nonzero" and what == "die" and e.get("exit_code") not in (None, *ct.CLEAN_EXITS):
                parts.append(f"{service} exited with {e.get('exit_code')}")
        return bool(parts), ", ".join(dict.fromkeys(parts))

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

    def _send(self, instance: str, text: str, now: datetime) -> bool:
        text = self._clean(instance, text)
        ok = self.sender is not None and self.sender.send(text)
        if ok:
            self.last_sent[instance] = _iso(now)
        return ok

    def _snoozed(self, rule_id: str, now: datetime) -> str | None:
        until = self.snoozes.get(rule_id)
        return until if until and (_when(until) or now) > now else None

    def _hold(self, rule: rl.Rule, firing: Firing, now: datetime) -> tuple[str, str] | None:
        """Why this firing's failing message can't go now (the reason, its words), or ``None``."""
        if rule.muted:
            return "muted", HELD_MUTED
        if until := self._snoozed(rule.id, now):
            return "snoozed", _held_snoozed(until, now)
        first = self.incident_sent.get(firing.incident or "")
        if first and first.get("rule") != rule.id:
            return "grouped", f"held — grouped with «{first.get('words')}» — same incident"
        if rule.severity != "critical" and rl.in_window(rule.quiet, now):
            return "quiet_hours", (f"held — quiet hours {rl.clock_range(rule.quiet)}, sent as one message when "
                                   "they end")
        last = _when(self.rate.get(f"{rule.id}|{firing.scope}"))
        if rule.rate_limit_min and last is not None and now - last < timedelta(minutes=rule.rate_limit_min):
            return "rate_limit", held_rate(rule.rate_limit_min)
        return None

    def observe(self, latest: dict[str, list[CheckResult]]) -> list[dict]:
        """Evaluate the rules over one health run and deliver what it calls for. Returns the events for the incidents:
        each message sent, and each reason a message was held or refused (once per firing)."""
        if not self.on:
            return []
        with self._lock:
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

            container_events: list[dict] | None = None
            recovered: list[tuple[rl.Rule, Firing]] = []
            seen: set[str] = set()
            for rule in self.rules:
                if not rule.on or not rule.evaluated:
                    continue
                for scope in rule.scope:
                    key = f"{rule.id}|{scope}"
                    if rule.kind == "check":
                        result = self._check(rule, scope, latest)
                    else:
                        if container_events is None:
                            container_events = self._container_events(now)
                        result = self._container(rule, scope, now, container_events)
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

            self._deliver_batch(now, stamp, lines, events)
            for rule, firing in recovered:
                self._recover(rule, firing, now, note)
            self._deliver_failing(now, note)
            self._deliver_reminders(now, stamp, note)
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

    def _recover(self, rule: rl.Rule, firing: Firing, now: datetime, note: Callable[..., None]) -> None:
        for entry in self.held:  # waiting for the morning: it says "recovered" there instead
            if entry.get("firing") == firing.id:
                entry["ended"] = _iso(now)
        if not firing.sent:
            return  # no recovery without a failing message (v2.11)
        took = _duration(now - (_when(firing.since) or now))
        sent = self._send(firing.scope, f"✓ Lumi {firing.scope} recovered after {took} — «{rule.words}»", now)
        note(rule, firing, "recovered", sent, None if sent else NOT_SENT, None if sent else "refused")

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
            ok = self._send(scope, text, now)
            for rule, firing in items:
                if ok:
                    firing.sent, firing.last_sent = True, _iso(now)
                    self.rate[f"{rule.id}|{firing.scope}"] = _iso(now)
                    note(rule, firing, "failing", True, None, None)
                else:
                    note(rule, firing, "failing", False, NOT_SENT, "refused")
            if ok and incident and incident not in self.incident_sent:
                rule = items[0][0]
                self.incident_sent[incident] = {"rule": rule.id, "words": rule.words, "ts": _iso(now)}

    def _deliver_batch(self, now: datetime, stamp: str, lines: list[dict], events: list[dict]) -> None:
        """The messages held for quiet hours that have ended go as one."""
        due = []
        for entry in self.held:
            rule = self.rule(str(entry.get("rule")))
            if rule is None or rule.severity == "critical" or not rl.in_window(rule.quiet, now):
                due.append(entry)
        if not due:
            return
        rows = []
        for entry in due:
            state = (f"recovered after {_duration((_when(entry['ended']) or now) - (_when(entry.get('since')) or now))}"
                     if entry.get("ended") else "still failing")
            link = self._link(entry.get("incident"))
            detail = f"{entry.get('detail')} — " if entry.get("detail") else ""
            rows.append(f"· {entry.get('scope')} {_hhmm(entry.get('since'), now)}: {detail}«{entry.get('words')}» — "
                        f"{state}" + (f" — {link}" if link else ""))
        if len(rows) > BATCH_MAX:
            rows = [*rows[:BATCH_MAX], f"… and {len(rows) - BATCH_MAX} more (the panel's alert history)"]
        text = "⏸ Lumi — held overnight:\n" + "\n".join(rows)
        ok = self.sender is not None and self.sender.send(self._clean("", text))
        if not ok:
            if not self.batch_noted:
                self.batch_noted = True
                for entry in due:
                    lines.append(self._batch_line(entry, stamp, False))
            return
        self.batch_noted = False
        for entry in due:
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
            ok = self._send(firing.scope, text, now)
            if ok:
                firing.last_sent = stamp
            note(rule, firing, "reminder", ok, None if ok else NOT_SENT, None if ok else "refused", event=ok)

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
            rule = self._rule_of(rule_id)
            now = self.clock()
            end = now + timedelta(hours=1) if until == "1h" else morning_after(now)
            self.snoozes[rule.id] = _iso(end)
            self._save()
            return self._rule_view(rule, now)

    def mute(self, rule_id: str, muted: bool = True) -> dict:
        """Keep a rule evaluated and recorded but never sent (``muted`` in ``alerts.yaml``), or send it again."""
        with self._lock:
            rule = self._rule_of(rule_id)
            if self.problem:
                raise Refused(f"{self.problem.split(' — the default')[0]} — fix the file before muting a rule")
            if rule.muted != muted:
                rules = [rl.Rule(**{**r.__dict__, "muted": muted}) if r.id == rule.id else r for r in self.rules]
                if self.home is not None:
                    rl.save(self.home, rules)
                self.rules = rules
            return self._rule_view(self._rule_of(rule_id), self.clock())

    def unmute(self, rule_id: str) -> dict:
        return self.mute(rule_id, False)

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
        """For the page's strip and the overview: on / off (and why), the instances watched, who's failing, the last
        message times."""
        with self._lock:
            return {"on": self.on, "why": None if self.on else (self.cfg.off_reason or "alerts are off"),
                    "instances": list(self.cfg.instances),
                    "failing": sorted({f.scope for f in self.firings.values()}),
                    "last_sent": dict(self.last_sent)}

    def view(self) -> dict:
        """``GET /api/alerts``: the status, the rules with their words and last firing, the firing alerts with their
        acknowledgement and snooze, and the file's problem."""
        with self._lock:
            now = self.clock()
            return self.status() | {
                "rules": [self._rule_view(r, now) for r in self.rules],
                "firing": [self._firing_view(f, now) for f in sorted(self.firings.values(), key=lambda f: f.since)],
                "problem": self.problem, "file": rl.FILE}
