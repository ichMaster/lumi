"""The thought scheduler (v0.42 LUMI-167) — her clock, host-neutral since v2.5 (was ``tui/scheduler.py``).

The clock that decides **when** a directive fires — a module of the brain's process (the in-process TUI, or
the server from v2.5), **no daemon, no bus**. It owns the schedule + the last-fired ``schedule.state`` and,
on a tick, picks the entries that are :func:`core.schedule.due` (applying the quiet-hours veto + per-day
caps), then the host runs each **directly** through ``Core.run_directive`` (the ``%``-router, not the reply
path). On startup a **catch-up pass** fires fixed-time entries missed while the brain was down (within a
window).

The planning here is **pure and stateful-but-testable** (no Textual, no timers, no model), and so are the act
decisions both hosts share (:func:`scheduled_text`, :func:`is_loud`, :func:`spoken_seed`, :func:`speaks`):
a host's glue is just ``tick → scheduler.due_now() → run_directive`` off its own thread. See
features/THOUGHT_SCHEDULER.md.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, time, timedelta
from pathlib import Path

from core.authored import resolve_seeds
from core.nudge import _in_quiet_hours, load_nudges, pick_nudge_index
from core.schedule import (
    ScheduleEntry,
    _cron_match,
    due,
    last_fired_of,
    load_state,
    next_due,
    save_state,
    trigger_view,
)
from core.thoughts import ParsedDirective, directive_mode, should_graduate

_log = logging.getLogger("lumi.scheduler")

# The idle-muse family that can graduate to a spoken self-turn (she speaks first) — the v0.42 LUMI-169
# subsuming of the v0.4 idle nudge. Other directives surface silently (a Thought) or via their own tool.
_SPOKEN_DIRECTIVES = ("think", "wonder")


def graduates(directive: str, seed_n: int, ratio: float) -> bool:
    """Whether a scheduled idle-muse fire graduates to a spoken turn (~``ratio`` of the time,
    deterministic per ``seed_n`` — the migrated nudge behavior)."""
    return directive in _SPOKEN_DIRECTIVES and should_graduate(seed_n, ratio)


def scheduled_text(entry: ScheduleEntry, seed_idx: dict[str, int], *, authored: Path | None = None) -> str:
    """The ``%directive`` text to fire for a schedule entry. A ``seeds`` row picks a **random** line from its
    file (a %directive menu, no immediate repeat — ``seed_idx`` remembers each row's last pick; the file is
    re-read each fire so edits take effect live); otherwise ``%{directive} {topic}``. ``""`` when a seeds
    file is empty or missing (nothing to fire). ``authored`` (v5.6) — the instance's own copies of her texts."""
    if entry.seeds:
        lines = load_nudges(resolve_seeds(entry.seeds, authored))  # skips comments/blanks; each line is a %directive
        if not lines:
            return ""
        idx = pick_nudge_index(len(lines), seed_idx.get(entry.id, -1))
        seed_idx[entry.id] = idx
        return lines[idx]
    return f"%{entry.directive}" + (f" {entry.topic}" if entry.topic else "")


def is_loud(entry: ScheduleEntry, mode: str | None) -> bool:
    """Does a scheduled act surface? Only when the row asks (``show = true``) or the fired seed is open (a
    ``%name!`` line). A silent act is recorded only (→ ``/thoughts`` + her next reply)."""
    return entry.show or mode == "open"


def speaks(entry: ScheduleEntry, fired: ParsedDirective | None, draw: Callable[[], int], ratio: float) -> bool:
    """Whether this fire becomes a spoken turn: it is loud and it graduates. Decided **before** the thought is made
    (v5.5.3), so the record says it was spoken. ``draw`` (0..99) is asked only for a loud fire."""
    if fired is None or not is_loud(entry, directive_mode(fired, is_owner=True)):
        return False
    return graduates(fired.name, draw(), ratio)


def spoken_seed(thought: str) -> str:
    """The hidden self-turn that makes her speak first, grounded in the thought she just had (a graduated
    idle muse)."""
    return (f"(ти щойно подумала: «{thought}» — напиши йому перша, "
            "коротко поділись цим або почни з цього розмову)")


class TickService:
    """The fast in-TUI tick (v0.42 LUMI-168) — for **ephemeral code handlers**, not model directives.

    A registered handler is a **zero-arg callback** doing silent bookkeeping (**no `Thought`, no model
    call**) — the home of the future `%update_state` (v1.7 needs / v1.9 inner-life: a split-invariant
    advance-to-`now`). Fire-and-forget: a handler exception is swallowed (never breaks the UI); a backlog
    **collapses to one run** (a re-entrant tick is skipped, never queued); a missed tick is a **no-op**
    (nothing runs while the TUI is closed — the work is idempotent advance-to-`now`, so a gap is harmless).

    v1.7 just calls :meth:`register` with its callback — this ships the mechanism + the seam.
    """

    def __init__(self) -> None:
        self._handlers: dict[str, Callable[[], None]] = {}
        self._running = False

    def register(self, name: str, handler: Callable[[], None]) -> None:
        """Register (or replace) a code handler by name — a zero-arg callback, not a model directive."""
        self._handlers[name] = handler

    def tick(self) -> None:
        """Run every registered handler once. Re-entrant ticks are dropped (a backlog collapses to one);
        a handler that raises is logged and swallowed."""
        if self._running:
            return  # a slow handler is still running → drop this tick (no queue, no pile-up)
        self._running = True
        try:
            for name, handler in list(self._handlers.items()):
                try:
                    handler()
                except Exception:  # noqa: BLE001 — an ephemeral tick must never crash the UI
                    _log.exception("tick handler %r failed", name)
        finally:
            self._running = False


def _quiet_vetoed(now: datetime, entry: ScheduleEntry, quiet_hours: tuple[int, int] | None) -> bool:
    """Quiet hours suppress every trigger **except** an explicit ``at:`` the owner set (an alarm beats
    quiet hours; a periodic glance doesn't)."""
    if not quiet_hours or not _in_quiet_hours(now, quiet_hours):
        return False
    return entry.trigger.kind != "at"


def _at_matches(entry: ScheduleEntry, minute: datetime) -> bool:
    """Does a fixed-time (``at``/``cron``) entry's raw pattern match this minute (ignoring last-fired)?"""
    t = entry.trigger
    if t.kind == "at":
        if t.at_hm is None or (minute.hour, minute.minute) != t.at_hm:
            return False
        return not t.days or minute.weekday() in t.days
    if t.kind == "cron":
        return _cron_match(t.cron, minute)
    return False


def _most_recent_occurrence(entry: ScheduleEntry, now: datetime, window_start: datetime) -> datetime | None:
    """Scan minutes back from ``now`` to ``window_start``; the most-recent matching minute, or None."""
    minute = now.replace(second=0, microsecond=0)
    while minute >= window_start:
        if _at_matches(entry, minute):
            return minute
        minute -= timedelta(minutes=1)
    return None


def catch_up_occurrence(entry: ScheduleEntry, now: datetime, last_fired: datetime | None, *, catchup_h: int,
                        quiet_hours: tuple[int, int] | None) -> datetime | None:
    """The missed minute the startup catch-up fires ``entry`` for at ``now`` — a fixed-time (``at``/``cron``) entry's
    most recent scheduled minute within the last ``catchup_h`` hours, not fired at or after it, and not vetoed by the
    quiet hours — else ``None``. Pure; the day caps are the caller's. :meth:`Scheduler.catch_up` fires by it, and the
    admin panel's preview says by it that a save's restart fires a row at once (v5.5 review #10)."""
    if entry.trigger.kind not in ("at", "cron"):
        return None
    occ = _most_recent_occurrence(entry, now, now - timedelta(hours=max(0, catchup_h)))
    if occ is None or (last_fired is not None and occ <= last_fired):
        return None  # nothing due in the window, or already fired at/after it
    if _quiet_vetoed(now, entry, quiet_hours):
        return None
    return occ


SEED_LINES_MAX = 50  # v4.4: a seeds row's menu, as the window shows it
SEED_LINE_CHARS = 300


def _seed_lines(entry: ScheduleEntry, authored: Path | None = None) -> list[str] | None:
    """v4.4 LUMI-320: a seeds row's ``%directive`` lines, read the way a fire reads them (``load_nudges``) — at most
    :data:`SEED_LINES_MAX`, each cut at :data:`SEED_LINE_CHARS`; ``[]`` for a missing file, ``None`` for a plain row."""
    if not entry.seeds:
        return None
    lines = load_nudges(resolve_seeds(entry.seeds, authored))[:SEED_LINES_MAX]
    return [line if len(line) <= SEED_LINE_CHARS else line[: SEED_LINE_CHARS - 1] + "…" for line in lines]


def _minute(when: datetime | None, now: datetime) -> str | None:
    """A moment as the server's local minute ``YYYY-MM-DDTHH:MM`` (in ``now``'s zone), or ``None``."""
    if when is None:
        return None
    if when.tzinfo is not None and now.tzinfo is not None:
        when = when.astimezone(now.tzinfo)
    return when.strftime("%Y-%m-%dT%H:%M")


class Scheduler:
    """Holds the schedule + last-fired state and decides which entries fire on a tick.

    ``day_cap`` is the global daily cap; ``per_dir_cap`` the per-directive daily cap (both restraint,
    counted in memory and reset at local midnight — a restart resets them, which is fine: the catch-up
    cap handles downtime). ``quiet_hours`` vetoes non-``at`` triggers inside the window.
    """

    def __init__(
        self,
        entries: list[ScheduleEntry],
        state_path: str | Path,
        *,
        day_cap: int = 24,
        per_dir_cap: int | None = None,
        quiet_hours: tuple[int, int] | None = None,
        authored: Path | None = None,
    ) -> None:
        self._authored = authored  # v5.6: the instance's own copies of her texts (the seeds files a row names)
        self._all = list(entries)  # v4.4: every entry, enabled or not, for the window's view
        self._entries = [e for e in entries if e.enabled]
        self._state_path = Path(state_path)
        self._state: dict[str, str] = load_state(state_path)
        self._day_cap = max(0, day_cap)
        self._per_dir_cap = self._day_cap if per_dir_cap is None else max(0, per_dir_cap)
        self._quiet_hours = quiet_hours
        self._day: str | None = None
        self._day_count = 0
        self._per_dir: dict[str, int] = {}

    # --- day-cap bookkeeping (in-memory) ----------------------------------------------------------
    def _roll_day(self, now: datetime) -> None:
        today = now.date().isoformat()
        if today != self._day:
            self._day, self._day_count, self._per_dir = today, 0, {}

    def _capped(self, entry: ScheduleEntry) -> bool:
        return (self._day_count >= self._day_cap
                or self._per_dir.get(entry.directive, 0) >= self._per_dir_cap)

    def _stamp(self, entry: ScheduleEntry, now: datetime) -> None:
        self._state[entry.id] = now.isoformat()
        self._day_count += 1
        self._per_dir[entry.directive] = self._per_dir.get(entry.directive, 0) + 1
        save_state(self._state_path, self._state)

    # --- the tick ---------------------------------------------------------------------------------
    def due_now(self, now: datetime, *, last_input: datetime | None = None) -> list[ScheduleEntry]:
        """The entries to fire at ``now`` — evaluates :func:`due`, vetoes quiet hours, honours the caps,
        and **stamps** each fired entry (last-fired + counts). Pure of Textual; safe to call each tick."""
        self._roll_day(now)
        fires: list[ScheduleEntry] = []
        for entry in self._entries:
            if not due(now, last_fired_of(self._state, entry), entry.trigger, last_input=last_input):
                continue
            if _quiet_vetoed(now, entry, self._quiet_hours):
                continue
            if self._capped(entry):
                _log.debug("scheduler: %s capped for %s", entry.directive, self._day)
                continue
            self._stamp(entry, now)
            fires.append(entry)
        return fires

    # --- v4.4 LUMI-315: the window's view (read-only) ----------------------------------------------
    def view(self, now: datetime, *, last_input: datetime | None = None) -> dict:
        """Every entry with its rule, its last firing and its next due time, by the rules :meth:`due_now` fires by:
        ``{now, quiet_hours, day_cap, fired_today, entries:[{name, directive, seeds, topic, seed_lines, show, enabled,
        trigger, last_fired, next_due, if_silent}]}`` — v4.4 LUMI-320: ``topic`` raw (its placeholders fill in when it
        fires) and a seeds row's menu (:func:`_seed_lines`).

        ``next_due`` is :func:`core.schedule.next_due` (the quiet hours, ``at`` beating them), moved past local
        midnight when today's day cap or the directive's own cap is reached; ``None`` for a disabled entry. ``idle``
        is "if silent": new input moves it. Times are the server's local minutes (``YYYY-MM-DDTHH:MM``).

        Read-only: no stamp, no count, no file — copies of the state and the counts, taken whole."""
        today = now.date().isoformat()
        counting = self._day == today  # yesterday's counts are 0 today (the next tick rolls them)
        fired = self._day_count if counting else 0
        per_dir = dict(self._per_dir) if counting else {}
        state = dict(self._state)
        midnight = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=now.tzinfo)
        entries: list[dict] = []
        for entry in self._all:
            last = last_fired_of(state, entry)
            when = None
            if entry.enabled:
                when = next_due(now, last, entry.trigger, last_input=last_input, quiet_hours=self._quiet_hours)
                capped = fired >= self._day_cap or per_dir.get(entry.directive, 0) >= self._per_dir_cap
                if when is not None and capped and when < midnight:
                    when = next_due(midnight, last, entry.trigger, last_input=last_input,
                                    quiet_hours=self._quiet_hours)
            entries.append({
                "name": entry.name or None, "directive": entry.directive, "seeds": entry.seeds or None,
                "topic": entry.topic or None, "seed_lines": _seed_lines(entry, self._authored),
                "show": entry.show, "enabled": entry.enabled, "trigger": trigger_view(entry.trigger),
                "last_fired": _minute(last, now), "next_due": _minute(when, now),
                "if_silent": entry.trigger.kind == "idle",
            })
        return {"now": _minute(now, now), "quiet_hours": list(self._quiet_hours) if self._quiet_hours else None,
                "day_cap": self._day_cap, "fired_today": fired, "entries": entries}

    # --- startup catch-up -------------------------------------------------------------------------
    def catch_up(self, now: datetime, *, catchup_h: int = 6) -> list[ScheduleEntry]:
        """Fire fixed-time (``at``/``cron``) entries whose most-recent scheduled minute within the last
        ``catchup_h`` was **missed** while the TUI was closed. Only the most-recent occurrence fires
        (never a backlog); older-than-window is skipped. Live triggers (``every``/``idle``/``between``)
        are handled by the normal tick, so they're excluded here. The rule is :func:`catch_up_occurrence`'s
        (the admin panel's preview asks it too); the day caps are this scheduler's."""
        self._roll_day(now)
        fires: list[ScheduleEntry] = []
        for entry in self._entries:
            occ = catch_up_occurrence(entry, now, last_fired_of(self._state, entry), catchup_h=catchup_h,
                                      quiet_hours=self._quiet_hours)
            if occ is None or self._capped(entry):
                continue
            self._stamp(entry, now)  # fire once, now (stamped so the live tick won't re-fire this minute)
            fires.append(entry)
        return fires

