"""v5.5 LUMI-361 — the admin panel's schedule math (``core/schedule.py``): a row's problems in words, the next
firings, the missed ones, the trigger in words.

Pinned: ``row_problems`` names a problem for every row the parser skips, and nothing for a row it takes — except the
three rows the parser takes that never fire as meant (an unknown directive, an unknown day, a cron field out of
range); ``next_firings`` equals what the real ``Scheduler.due_now`` fires, replayed minute by minute (quiet hours,
days, a window past midnight, both DST changes in Europe/Kyiv); ``missed_firings`` lists nothing in the quiet hours
(but an ``at``), nothing before the last firing, nothing for ``idle`` or a row never fired, and stays bounded. Pure —
an injected ``now``, no model, no network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from core.config import DEFAULT_SCHEDULE_PATH
from core.schedule import (
    ScheduleEntry,
    Trigger,
    _cron_match,
    _entry_from_row,
    merged_rows,
    missed_firings,
    next_due,
    next_firings,
    row_problems,
    save_state,
    trigger_words,
)
from core.scheduler import Scheduler
from core.thoughts import REGISTRY

KYIV = ZoneInfo("Europe/Kyiv")
MINUTE = timedelta(minutes=1)


# --- row_problems -------------------------------------------------------------------------------------------------
VALID = [
    {"directive": "think", "every": "10m"},
    {"directive": "think", "every": 600},
    {"directive": "think", "idle": "15m"},
    {"directive": "brief", "at": "07:10", "days": ["mon", "fri"]},
    {"directive": "catchup", "between": "08:30-23:30", "every": "3h"},
    {"directive": "think", "cron": "*/10 7-9 * * 1-5"},
    {"seeds": "core/think_seeds.md", "idle": "15m"},
    {"directive": "think!", "every": "1h"},
    {"directive": "think", "every": "366d"},  # the longest a duration may be
]

BROKEN = [  # (row, a phrase its problem names)
    ({}, "no directive"),
    ({"directive": "think"}, "no trigger"),
    ({"every": "10m"}, "no directive"),
    ({"directive": "think", "every": "10x"}, "every: `10x` — a duration above zero"),
    ({"directive": "think", "every": "0m"}, "every: `0m`"),
    ({"directive": "think", "idle": "abc"}, "idle: `abc`"),
    ({"directive": "think", "at": "25:00"}, "at: `25:00` — a time HH:MM"),
    ({"directive": "think", "at": 430}, "at: `430`"),  # YAML reads an unquoted 07:10 as 430
    ({"directive": "think", "between": "08:30-23:30"}, "between needs every"),
    ({"directive": "think", "between": "08:30-23:30", "every": "never"}, "every: `never`"),
    ({"directive": "think", "between": "0830", "every": "1h"}, "between: `0830` — a window HH:MM-HH:MM"),
    ({"directive": "think", "between": "08:30-24:30", "every": "1h"}, "between: `08:30-24:30`"),
    ({"directive": "think", "cron": "* * *"}, "cron: `* * *` — five fields"),
    # v5.5 review #2: past 366 days a duration overflowed the firing math (a 500, then a broken GET /v1/schedule)
    ({"directive": "think", "every": "inf"}, "every: `inf` — at most 366 days"),
    ({"directive": "think", "every": "1e400s"}, "every: `1e400s` — at most 366 days"),
    ({"directive": "think", "idle": "99999999999d"}, "idle: `99999999999d` — at most 366 days"),
    ({"directive": "think", "between": "08:30-23:30", "every": "367d"}, "every: `367d` — at most 366 days"),
    ({"directive": "think", "every": "nan"}, "every: `nan` — a duration above zero"),
    ({"directive": "think", "every": "-5m"}, "every: `-5m` — a duration above zero"),
    # v5.5 review #13: a seeds file outside the app (its lines served and sent to the model)
    ({"seeds": "/settings/secrets.yaml", "idle": "15m"}, "seeds: `/settings/secrets.yaml` — a file inside the app"),
    ({"seeds": "~/notes.md", "idle": "15m"}, "seeds: `~/notes.md` — a file inside the app"),
    ({"seeds": "core/../../settings/secrets.yaml", "idle": "15m"}, "its path relative and without `..`"),
    ({"seeds": "core\\..\\..\\x.md", "idle": "15m"}, "seeds: `core\\..\\..\\x.md`"),
]


@pytest.mark.parametrize("row", VALID)
def test_a_row_the_parser_takes_has_no_problem(row):
    assert _entry_from_row(row) is not None
    assert row_problems(row) == []
    assert row_problems(row, directives=REGISTRY) == []


@pytest.mark.parametrize(("row", "phrase"), BROKEN)
def test_a_row_the_parser_skips_names_its_problem(row, phrase):
    assert _entry_from_row(row) is None
    problems = row_problems(row, directives=REGISTRY)
    assert problems and any(phrase in p for p in problems), problems


def test_an_unknown_directive_is_named_with_hers():
    row = {"directive": "thinkk", "every": "10m"}
    assert _entry_from_row(row) is not None  # the parser takes it …
    assert row_problems(row) == []  # … no registry given → not checked
    (problem,) = row_problems(row, directives=REGISTRY)
    assert problem.startswith("directive `thinkk` is not one of hers — one of: ") and "think" in problem


def test_an_unknown_day_is_named_because_the_parser_drops_it():
    row = {"directive": "brief", "at": "07:10", "days": ["funday"]}
    assert _entry_from_row(row).trigger.days == ()  # dropped — it would fire every day
    assert row_problems(row) == ["days: `funday` — each one of mon, tue, wed, thu, fri, sat, sun"]
    assert row_problems({"directive": "brief", "at": "07:10", "days": 5}) == [
        "days: `5` — a list of day names, like [mon, wed, fri]"]


@pytest.mark.parametrize(("cron", "phrase"), [
    ("99 * * * *", "cron: minute `99` — out of 0–59"),
    ("0 24 * * *", "cron: hour `24` — out of 0–23"),
    ("0 9 * 13 *", "cron: month `13` — out of 1–12"),
    ("a * * * *", "cron: minute `a` — not a number"),
    ("*/x * * * *", "cron: minute `*/x` — not a number"),
    ("0 22-2 * * *", "cron: hour `22-2` — a range runs from the smaller value, like 2-22"),
])
def test_a_cron_field_out_of_range_is_named_because_it_never_fires(cron, phrase):
    row = {"directive": "think", "cron": cron}
    assert _entry_from_row(row) is not None  # the parser takes it …
    assert not any(_cron_match(cron, datetime(2026, 1, 1) + timedelta(minutes=m)) for m in range(0, 24 * 60, 7))
    assert row_problems(row) == [phrase]  # … and it never fires


def test_the_shipped_schedule_has_no_problem():
    rows = merged_rows(DEFAULT_SCHEDULE_PATH)
    assert rows
    assert {r.get("name"): row_problems(r, directives=REGISTRY) for r in rows} == {r.get("name"): [] for r in rows}


# --- trigger_words ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("row", "words"), [
    ({"every": "20m"}, "every 20 min"),
    ({"every": "90m"}, "every 1 h 30 min"),
    ({"idle": "15m"}, "15 min after you go quiet"),
    ({"at": "07:10"}, "at 07:10"),
    ({"at": "07:10", "days": ["fri", "mon", "wed"]}, "at 07:10 on Mon, Wed, Fri"),
    ({"between": "08:30-23:30", "every": "3h"}, "every 3 h between 08:30 and 23:30"),
    ({"cron": "0 9 * * 1"}, "cron 0 9 * * 1"),
])
def test_a_trigger_in_words(row, words):
    assert trigger_words(_entry_from_row({"directive": "think", **row}).trigger) == words


# --- next_firings = the scheduler's own firings, replayed minute by minute ----------------------------------------
def _clock(instant: datetime) -> datetime:
    """How the server's clock (``core.clock.system_clock``) shows an instant in Kyiv: a fixed offset per moment."""
    local = instant.astimezone(KYIV)
    return local.replace(tzinfo=timezone(local.utcoffset()))


def _replay(tmp_path, now, last, trigger, *, n, quiet=None, last_input=None, zone=False, days=20):
    """The real ``Scheduler.due_now`` ticked every minute from ``now`` (in Kyiv: real minutes, as the clock shows
    them); the first ``n`` firings."""
    entry = ScheduleEntry("think", trigger)
    state = tmp_path / "schedule.state"
    save_state(state, {entry.id: last.isoformat()} if last else {})
    sched = Scheduler([entry], state, day_cap=10**6, quiet_hours=quiet)
    fired = []
    for k in range(days * 24 * 60):
        t = _clock(now.astimezone(UTC) + k * MINUTE) if zone else now + k * MINUTE
        if sched.due_now(t, last_input=last_input or now):
            fired.append(t)
            if len(fired) == n:
                break
    return fired


T = datetime(2026, 11, 18, 10, 0)  # a Wednesday
CASES = [  # (trigger, now, last, quiet hours, last input)
    (Trigger("every", interval_s=1500), T, None, None, None),
    (Trigger("every", interval_s=7200), T.replace(hour=22), T.replace(hour=21, minute=30), (1, 8), None),
    (Trigger("idle", interval_s=900), T.replace(minute=5), None, None, T),
    (Trigger("at", at_hm=(7, 10), days=(0, 4)), T, None, None, None),  # Mondays and Fridays
    (Trigger("at", at_hm=(3, 0)), T, None, (1, 8), None),  # an at beats the quiet hours
    (Trigger("between", interval_s=2700, window=((22, 0), (2, 0))), T.replace(hour=21), None, None, None),
    (Trigger("between", interval_s=1200, window=((7, 0), (9, 0))), T, None, (0, 8), None),
    (Trigger("cron", cron="*/20 7-8 * * 1-5"), T.replace(day=20, hour=8, minute=30), None, None, None),
]


@pytest.mark.parametrize(("trigger", "now", "last", "quiet", "last_input"), CASES)
def test_the_next_five_firings_are_the_schedulers_own(tmp_path, trigger, now, last, quiet, last_input):
    expected = _replay(tmp_path, now, last, trigger, n=5, quiet=quiet, last_input=last_input)
    got = next_firings(now, last, trigger, quiet_hours=quiet, last_input=last_input)
    assert len(got) == 5 and got == expected
    assert got[0] == next_due(now, last, trigger, quiet_hours=quiet, last_input=last_input)


SPRING = datetime(2026, 3, 29, 1, 0, tzinfo=UTC)  # Kyiv: 03:00 EET → 04:00 EEST at 01:00 UTC
AUTUMN = datetime(2026, 10, 25, 1, 0, tzinfo=UTC)  # Kyiv: 04:00 EEST → 03:00 EET at 01:00 UTC
DST_CASES = [  # (trigger, now (UTC), last (UTC) or None, quiet hours)
    (Trigger("every", interval_s=3600), SPRING - timedelta(minutes=75), SPRING - timedelta(minutes=90), None),
    (Trigger("at", at_hm=(3, 30)), SPRING - timedelta(hours=14), None, None),  # 03:30 doesn't exist on the 29th
    (Trigger("at", at_hm=(8, 0)), SPRING - timedelta(hours=14), None, None),  # the 29th's 08:00 is +03:00
    (Trigger("between", interval_s=1800, window=((2, 0), (5, 0))), SPRING - timedelta(hours=2), None, None),
    (Trigger("at", at_hm=(3, 30)), AUTUMN - timedelta(hours=14), None, None),  # 03:30 comes twice on the 25th
    (Trigger("every", interval_s=3600), AUTUMN - timedelta(minutes=150), AUTUMN - timedelta(minutes=170), (5, 7)),
    (Trigger("cron", cron="0 * * * *"), AUTUMN - timedelta(hours=2), None, None),
]


@pytest.mark.parametrize(("trigger", "now", "last", "quiet"), DST_CASES)
def test_the_next_firings_across_a_dst_change_in_kyiv(tmp_path, trigger, now, last, quiet):
    now, last = _clock(now), _clock(last) if last else None
    expected = _replay(tmp_path, now, last, trigger, n=5, quiet=quiet, zone=True)
    got = next_firings(now, last, trigger, quiet_hours=quiet, tz=KYIV)
    assert len(expected) == 5
    assert [g.isoformat() for g in got] == [e.isoformat() for e in expected]


def test_the_autumn_change_fires_a_repeated_at_twice_and_the_spring_one_skips_it():
    autumn = next_firings(_clock(AUTUMN - timedelta(hours=14)), None, Trigger("at", at_hm=(3, 30)), n=3, tz=KYIV)
    assert [g.isoformat() for g in autumn] == ["2026-10-25T03:30:00+03:00", "2026-10-25T03:30:00+02:00",
                                               "2026-10-26T03:30:00+02:00"]
    spring = next_firings(_clock(SPRING - timedelta(hours=14)), None, Trigger("at", at_hm=(3, 30)), n=2, tz=KYIV)
    assert [g.isoformat() for g in spring] == ["2026-03-30T03:30:00+03:00", "2026-03-31T03:30:00+03:00"]


def test_without_a_zone_the_firings_keep_nows_offset_as_next_due_does():
    now = _clock(SPRING - timedelta(hours=14))  # +02:00
    trig = Trigger("at", at_hm=(8, 0))
    assert next_firings(now, None, trig, n=1) == [next_due(now, None, trig)]
    assert next_firings(now, None, trig, n=1)[0].isoformat() == "2026-03-29T08:00:00+02:00"  # one hour off …
    assert next_firings(now, None, trig, n=1, tz=KYIV)[0].isoformat() == "2026-03-29T08:00:00+03:00"  # … exact


def test_no_firing_comes_back_empty_and_n_bounds_the_list():
    assert next_firings(T, None, Trigger("at")) == []  # an at without its time
    assert len(next_firings(T, None, Trigger("every", interval_s=60), n=3)) == 3
    assert next_firings(T, None, Trigger("every", interval_s=60), n=0) == []


# --- missed_firings -----------------------------------------------------------------------------------------------
def test_the_due_times_since_the_last_firing_that_did_not_fire():
    trig = Trigger("between", interval_s=3 * 3600, window=((8, 30), (23, 30)))
    assert missed_firings(T.replace(hour=17), T.replace(hour=8, minute=30), trig, grace_s=60) == [
        T.replace(hour=11, minute=30), T.replace(hour=14, minute=30)]


def test_none_inside_the_quiet_hours_but_an_at():
    every = missed_firings(T.replace(hour=9), T.replace(day=17, hour=23), Trigger("every", interval_s=3600),
                           grace_s=300, quiet_hours=(1, 8))
    assert every == [T.replace(hour=0), T.replace(hour=8)]  # 01:00–07:59 are quiet
    at = missed_firings(T.replace(hour=9), T.replace(day=16, hour=3), Trigger("at", at_hm=(3, 0)), grace_s=60,
                        quiet_hours=(1, 8), lookback_h=48)
    assert at == [T.replace(day=17, hour=3), T.replace(hour=3)]  # an at beats them


def test_idle_never_misses_and_a_row_never_fired_has_none():
    assert missed_firings(T, T - timedelta(days=1), Trigger("idle", interval_s=900), grace_s=60) == []
    assert missed_firings(T, None, Trigger("every", interval_s=600), grace_s=60) == []


def test_a_firing_just_due_is_not_missed_yet():
    trig, last = Trigger("every", interval_s=600), T
    assert missed_firings(T + timedelta(minutes=10, seconds=30), last, trig, grace_s=60) == []
    assert missed_firings(T + timedelta(minutes=11, seconds=30), last, trig, grace_s=60) == [T + timedelta(minutes=10)]


def test_never_before_the_last_firing_and_bounded():
    trig = Trigger("every", interval_s=60)
    got = missed_firings(T, T - timedelta(days=10), trig, grace_s=0)
    assert len(got) == 12 and all(g >= T - timedelta(hours=24) for g in got)
    cadence = missed_firings(T.replace(day=21, hour=17), T.replace(hour=8, minute=30),
                             Trigger("every", interval_s=3 * 3600), grace_s=60, cap=50)
    assert len(cadence) == 8 and all(g.minute == 30 and g > T.replace(day=20, hour=17) for g in cadence)
    assert all(g > T for g in missed_firings(T + timedelta(hours=1), T, trig, grace_s=0, cap=100))


def test_missed_firings_across_a_dst_change_are_the_schedulers_own(tmp_path):
    trig = Trigger("every", interval_s=3600)
    last = _clock(SPRING - timedelta(minutes=90))  # 01:30 +02:00
    now = _clock(SPRING + timedelta(hours=3))  # 07:00 +03:00
    expected = _replay(tmp_path, last + MINUTE, last, trig, n=4, zone=True)
    assert [m.isoformat() for m in missed_firings(now, last, trig, grace_s=60, tz=KYIV)] == [
        e.isoformat() for e in expected]


def test_the_longest_duration_still_has_its_firings_and_no_row_can_overflow_them():
    """v5.5 review #2: ``next_due`` / ``next_firings`` / ``missed_firings`` over the longest duration allowed stay
    datetimes (``99999999999d`` overflowed them: a permanent 500 on the server's schedule and the panel's)."""
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    trig = _entry_from_row({"directive": "think", "every": "366d"}).trigger
    assert trig.interval_s == 366 * 86400
    last = now - timedelta(days=1)
    assert next_firings(now, last, trig, n=2, tz=ZoneInfo("Europe/Kyiv")) == []  # beyond the horizon: none, no error
    assert next_due(now, last, trig) is None or next_due(now, last, trig) > now
    assert missed_firings(now, last, trig, grace_s=600) == []
    for raw in ("inf", "1e400s", "99999999999d", "367d"):
        assert _entry_from_row({"directive": "think", "every": raw}) is None


def test_days_left_empty_or_one_name_is_read_and_a_row_that_cant_be_read_never_stops_the_boot(monkeypatch, caplog):
    """v5.5 review #3: ``days:`` left empty is YAML's null — ``row.get("days", [])`` gave ``None`` and iterating it
    raised in ``load_schedule``, which the server calls at boot unguarded. Now null (or anything not a list) is no
    day, one name is a list of one, and a row whose parse raises is skipped with a warning."""
    import core.schedule as sc

    null = _entry_from_row({"name": "journal", "directive": "journal", "at": "00:30", "days": None})
    assert null is not None and null.trigger.days == ()  # every day
    assert row_problems({"directive": "journal", "at": "00:30", "days": None}) == []
    one = _entry_from_row({"directive": "brief", "at": "07:10", "days": "Mon"})
    assert one.trigger.days == (0,) and row_problems({"directive": "brief", "at": "07:10", "days": "Mon"}) == []
    odd = {"directive": "brief", "at": "07:10", "days": 5}
    assert _entry_from_row(odd).trigger.days == () and row_problems(odd) == [
        "days: `5` — a list of day names, like [mon, wed, fri]"]
    entries = sc.parse_schedule_yaml("schedule:\n  - name: journal\n    directive: journal\n    at: '00:30'\n"
                                     "    days:\n")
    assert [e.name for e in entries] == ["journal"]

    real = sc._entry_from_row

    def flaky(row):
        if row.get("name") == "bad":
            raise TypeError("a row no rule foresaw")
        return real(row)

    monkeypatch.setattr(sc, "_entry_from_row", flaky)
    with caplog.at_level("WARNING", logger="lumi.schedule"):
        entries = sc._entries([{"name": "bad", "directive": "think", "every": "1h"},
                               {"name": "good", "directive": "think", "every": "1h"}])
    assert [e.name for e in entries] == ["good"]
    assert "schedule row 'bad' can't be read (TypeError) — skipped" in caplog.text
