"""v5.5 LUMI-363 — the panel's schedule view model: the marks, the words, what runs now and what fired, the missed and
the next firings, the form → the row → the override, the preview, a row run once. Pure; a fixed clock; no network."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from admin import schedule as sd
from core import schedule as sc
from core import settings as st

TZ = timezone(timedelta(hours=2))
NOW = datetime(2026, 11, 10, 15, 0, tzinfo=TZ)
AUTHORED = [
    {"name": "muse", "directive": "think", "idle": "15m"},
    {"name": "catchup", "directive": "catchup", "topic": "свіжі новини", "show": True, "between": "08:30-23:30",
     "every": "3h"},
    {"name": "touch", "directive": "prompt", "topic": "доброго ранку", "show": True, "at": "07:10", "enabled": False},
    {"name": "brief", "directive": "brief", "at": "08:00", "days": ["mon", "tue", "wed", "thu", "fri"]},
]


def _form(row: dict, **change) -> dict:
    """A row as the view hands it to the form, with the owner's ``change``."""
    form = {"name": row["name"], "directive": row.get("directive"), "seeds": row.get("seeds"),
            "topic": row.get("topic"), "show": bool(row.get("show", False)), "enabled": bool(row.get("enabled", True))}
    form |= sd.form_of(row)
    return form | change


def _running(rows: list[dict], fired: dict[str, str], next_due: dict[str, str] | None = None) -> dict:
    """The instance's ``GET /v1/schedule`` when it runs ``rows`` (``Scheduler.view``'s shape)."""
    entries = []
    for row in rows:
        entry = sd.entry_of(row)
        entries.append({"name": row["name"], "directive": entry.directive, "seeds": entry.seeds or None,
                        "topic": entry.topic or None, "seed_lines": None, "show": entry.show,
                        "enabled": entry.enabled, "trigger": sc.trigger_view(entry.trigger),
                        "last_fired": fired.get(row["name"]), "next_due": (next_due or {}).get(row["name"]),
                        "if_silent": entry.trigger.kind == "idle"})
    return {"now": "2026-11-10T15:00", "quiet_hours": [1, 8], "day_cap": 24, "fired_today": 3, "entries": entries}


def _view(overrides=(), running=None, error=None, state=None, lines=None, quiet=(1, 8)):
    return sd.view(instance="dev", authored=AUTHORED, overrides=list(overrides), settings=[], running=running,
                   error=error, state=state or {}, lines=lines or {}, now=NOW, quiet_hours=quiet, grace_s=90, tz=TZ,
                   hashes={"settings.yaml": "h"})


# --- the marks and the rows ------------------------------------------------------------------------------------------


def test_each_row_is_marked_authored_changed_here_or_added_here():
    overrides = [{"name": "catchup", "every": "2h"}, {"name": "extra", "directive": "think", "every": "1h"}]
    rows = {r["name"]: r for r in _view(overrides)["rows"]}
    assert rows["muse"]["mark"] == "authored"
    assert rows["catchup"]["mark"] == "changed here"
    assert rows["extra"]["mark"] == "added here"
    assert rows["catchup"]["words"] == "every 2 h between 08:30 and 23:30"  # the override merged over the authored
    assert rows["muse"]["words"] == "15 min after you go quiet" and rows["muse"]["if_silent"] is True


def test_a_row_carries_its_form_fields_and_an_invalid_one_its_problem():
    out = {r["name"]: r for r in _view([{"name": "muse", "idle": "soon"}])["rows"]}
    assert out["catchup"]["form"] == {"kind": "every", "every": "3h", "between": ["08:30", "23:30"], "idle": None,
                                      "at": None, "days": [], "cron": None}
    assert out["brief"]["form"]["days"] == ["mon", "tue", "wed", "thu", "fri"]
    assert out["muse"]["problems"] == ["idle: `soon` — a duration above zero, like 10m, 2h or 600s"]
    assert out["muse"]["words"] is None and out["muse"]["next"] == []
    assert "muse" not in [u["name"] for u in _view([{"name": "muse", "idle": "soon"}])["next_up"]]


def test_what_runs_now_is_joined_by_name_and_a_saved_change_waits_for_the_restart():
    running = _running(AUTHORED, {"catchup": "2026-11-10T08:30"}, {"catchup": "2026-11-10T17:30"})
    out = {r["name"]: r for r in _view(running=running)["rows"]}
    assert out["catchup"]["last_fired"] == "2026-11-10T08:30"
    assert out["catchup"]["next_due"] == "2026-11-10T17:30"
    assert out["catchup"]["pending"] is False
    changed = {r["name"]: r for r in _view([{"name": "catchup", "every": "2h"}], running=running)["rows"]}
    assert changed["catchup"]["pending"] is True  # the settings say 2 h, the server still runs 3 h
    assert changed["muse"]["pending"] is False


def test_the_missed_firings_and_the_next_five_follow_the_scheduler():
    running = _running(AUTHORED, {"catchup": "2026-11-10T08:30"})
    view = _view(running=running)
    catchup = next(r for r in view["rows"] if r["name"] == "catchup")
    assert catchup["missed"] == ["2026-11-10T11:30", "2026-11-10T14:30"]  # 08:30 + 3 h, + 3 h; not yet 17:30
    assert view["missed"] == [{"name": "catchup", "at": ["2026-11-10T11:30", "2026-11-10T14:30"]}]
    last = datetime(2026, 11, 10, 8, 30, tzinfo=TZ)
    entry = sd.entry_of(AUTHORED[1])
    want = [w.strftime(sd.MINUTE) for w in sc.next_firings(NOW, last, entry.trigger, n=5, quiet_hours=(1, 8))]
    assert catchup["next"] == want and len(want) == 5
    # a disabled row has neither; an idle row never misses
    touch = next(r for r in view["rows"] if r["name"] == "touch")
    assert touch["missed"] == [] and touch["next"] == []
    assert next(r for r in view["rows"] if r["name"] == "muse")["missed"] == []


def test_next_up_lists_the_enabled_rows_by_their_next_firing():
    running = _running(AUTHORED, {"catchup": "2026-11-10T14:30"},
                       {"catchup": "2026-11-10T17:30", "muse": "2026-11-10T15:15", "brief": "2026-11-11T08:00"})
    up = _view(running=running)["next_up"]
    assert [u["name"] for u in up] == ["muse", "catchup", "brief"]  # the disabled `touch` isn't there
    assert up[0] == {"name": "muse", "at": "2026-11-10T15:15", "words": "15 min after you go quiet"}


def test_the_server_unreachable_reads_schedule_state_and_says_so():
    entry = sd.entry_of(AUTHORED[1])
    state = {entry.id: datetime(2026, 11, 10, 14, 30, 5, tzinfo=TZ).isoformat()}
    view = _view(running=None, error="unreachable", state=state)
    assert view["reachable"] is False and view["served"] is False and view["error"] == "unreachable"
    catchup = next(r for r in view["rows"] if r["name"] == "catchup")
    assert catchup["last_fired"] == "2026-11-10T14:30" and catchup["pending"] is None and catchup["next_due"] is None
    off = _view(running=None, error=None)  # its scheduler off: reachable, nothing served
    assert off["reachable"] is True and off["served"] is False


@pytest.mark.parametrize(("error", "enabled", "missed"), [
    (None, None, False),          # reachable, its scheduler not served: off
    ("unreachable", False, False),  # unreachable, its settings say off
    ("unreachable", True, True),    # unreachable, its settings say on: the missed ones, from schedule.state
    ("unreachable", None, True),    # unreachable, no such setting shown: the scheduler's default (on)
])
def test_with_the_scheduler_off_no_row_is_listed_as_missed(error, enabled, missed):
    """v5.5 review #7: with ``scheduler.enabled: false`` the view listed 11 missed firings from ``schedule.state``
    beside "the scheduler is off" — each one a paid Run now away. Nothing fires, so nothing is missed."""
    entry = sd.entry_of(AUTHORED[1])
    state = {entry.id: datetime(2026, 11, 10, 8, 30, 5, tzinfo=TZ).isoformat()}
    settings = [] if enabled is None else [{"key": "scheduler.enabled", "value": enabled}]
    view = sd.view(instance="dev", authored=AUTHORED, overrides=[], settings=settings, running=None, error=error,
                   state=state, lines={}, now=NOW, quiet_hours=(1, 8), grace_s=90, tz=TZ, hashes={})
    catchup = next(r for r in view["rows"] if r["name"] == "catchup")
    assert catchup["last_fired"] == "2026-11-10T08:30"  # the last firing is still said
    assert bool(catchup["missed"]) is missed and bool(view["missed"]) is missed
    assert catchup["next"]  # what would fire once it is on


def test_the_outcome_is_the_firing_line_at_or_after_the_last_firing(tmp_path):
    (tmp_path / "lumi.log").write_text(
        "2026-11-10 08:30:41,100 INFO lumi.schedule: fired catchup → shown\n"
        "2026-11-10 09:00:00,001 INFO lumi.thoughts: 2026-11-10T09:00 [think] a thought\n"
        "2026-11-10 11:30:02,500 INFO lumi.schedule: fired catchup → failed: LLMError\n"
        "2026-11-10 11:45:00,000 INFO lumi.schedule: fired muse → silent\n", encoding="utf-8")
    lines = sd.outcomes(tmp_path)
    assert lines["catchup"] == [("2026-11-10T08:30:41", "shown"), ("2026-11-10T11:30:02", "failed: LLMError")]
    assert sd.outcome_of(lines["catchup"], "2026-11-10T11:30") == {"at": "2026-11-10T11:30:02",
                                                                   "result": "failed: LLMError"}
    assert sd.outcome_of(lines["catchup"], "2026-11-10T14:30") is None  # its line isn't there (yet)
    assert sd.outcome_of(lines["catchup"], None) is None
    assert sd.outcomes(tmp_path / "missing") == {}
    running = _running(AUTHORED, {"catchup": "2026-11-10T11:30"})
    row = next(r for r in _view(running=running, lines=lines)["rows"] if r["name"] == "catchup")
    assert row["outcome"] == {"at": "2026-11-10T11:30:02", "result": "failed: LLMError"}


def test_the_view_lists_her_directives_the_placeholders_and_the_form_kinds():
    view = _view()
    assert {"think", "catchup", "prompt"} <= set(view["directives"])
    assert "recent" in view["placeholders"] and view["kinds"] == ["every", "idle", "at"]
    assert view["hashes"] == {"settings.yaml": "h"}


def test_the_scheduler_settings_are_the_four_that_exist_in_their_order():
    groups = {"groups": [{"settings": [{"key": k, "value": i} for i, k in enumerate(reversed(sd.SETTINGS_KEYS))]
                          + [{"key": "scheduler.tick_ms", "value": 1}]}]}
    assert [s["key"] for s in sd.settings_items(groups)] == list(sd.SETTINGS_KEYS)


# --- the form → the row → the override ---------------------------------------------------------------------------


@pytest.mark.parametrize("row", AUTHORED, ids=lambda r: r["name"])
def test_an_unchanged_form_writes_no_override(row):
    """Every authored row through the form and back is itself: its override names only the row, so it's removed."""
    form_row, problems = sd.row_from_form(_form(row))
    assert problems == []
    override = sd.override_for(form_row, row)
    assert override == {"name": row["name"]}
    assert sd.with_override([{"name": row["name"], "every": "1h"}, {"name": "x", "idle": "1h"}], row["name"],
                            override) == [{"name": "x", "idle": "1h"}]


def test_a_changed_field_and_the_same_kind_write_only_what_differs():
    row, _ = sd.row_from_form(_form(AUTHORED[1], every="2h", topic=""))
    assert sd.override_for(row, AUTHORED[1]) == {"name": "catchup", "topic": "", "every": "2h"}
    merged = sd.merged_row("catchup", AUTHORED, [sd.override_for(row, AUTHORED[1])])
    entry = sd.entry_of(merged)
    assert entry.trigger.interval_s == 7200 and entry.trigger.window == ((8, 30), (23, 30)) and not entry.topic


def test_another_kind_names_the_new_trigger_whole_and_drops_the_authored_one():
    row, _ = sd.row_from_form(_form(AUTHORED[3], kind="every", every="6h", at=None, days=[]))
    override = sd.override_for(row, AUTHORED[3])
    assert override == {"name": "brief", "every": "6h"}
    merged = sd.merged_row("brief", AUTHORED, [override])
    assert sc._kind(merged) == "every" and "days" not in merged and "at" not in merged
    assert sd.change_problems(row, merged) == []


def test_an_authored_window_can_t_be_dropped_by_an_override_and_says_so():
    row, _ = sd.row_from_form(_form(AUTHORED[1], between=None))
    merged = sd.merged_row("catchup", AUTHORED, [sd.override_for(row, AUTHORED[1])])
    problems = sd.change_problems(row, merged)
    assert len(problems) == 1 and "between" in problems[0]


def test_a_new_row_is_written_whole():
    row, problems = sd.row_from_form({"name": "night", "directive": "think", "topic": "", "show": False,
                                      "enabled": True, "kind": "at", "at": "23:00", "days": ["sat", "sun"]})
    assert problems == []
    assert sd.override_for(row, None) == {"name": "night", "directive": "think", "show": False, "enabled": True,
                                          "at": "23:00", "days": ["sat", "sun"]}


@pytest.mark.parametrize(("change", "reason"), [
    ({"every": "10x"}, "every: `10x` — a duration above zero"),
    ({"directive": "dance"}, "directive `dance` is not one of hers"),
    ({"every": ""}, "every: `` — a duration above zero"),
    ({"between": ["8:30", "25:00"]}, "between: `8:30-25:00` — a window HH:MM-HH:MM"),
])
def test_an_invalid_row_is_refused_with_its_reason(change, reason):
    row, problems = sd.row_from_form(_form(AUTHORED[1], **change))
    merged = sd.merged_row("catchup", AUTHORED, [sd.override_for(row, AUTHORED[1])])
    found = problems + sd.change_problems(row, merged)
    assert any(p.startswith(reason) for p in found), found


@pytest.mark.parametrize(("form", "reason"), [
    ({"kind": "cron", "cron": "0 9 * * 1"}, "kind: `cron` — every, idle or at"),
    ({"kind": ""}, "kind: `—` — every, idle or at"),
    ({"name": ""}, "name: give the row a name"),
    ({"name": "a\nb"}, "name: one line"),
])
def test_the_form_refuses_what_it_doesn_t_offer(form, reason):
    _row, problems = sd.row_from_form({"name": "x", "directive": "think", "kind": "every", "every": "1h"} | form)
    assert any(p.startswith(reason) for p in problems), problems


def test_the_section_text_keeps_every_time_a_string_the_settings_check_takes():
    rows = [{"name": "late", "directive": "think", "at": "19:00", "days": []},
            {"name": "win", "directive": "think", "between": "09:00-22:00", "every": "2h"}]
    text = sd.section_text(rows)
    data = st.parse_yaml(text, "the schedule section")
    assert data[0]["at"] == "19:00" and data[1]["between"] == "09:00-22:00"
    assert sd.section_text([]) == ""


# --- the preview --------------------------------------------------------------------------------------------------


def test_the_preview_is_the_scheduler_s_next_five_and_an_invalid_row_has_none():
    row, _ = sd.row_from_form(_form(AUTHORED[1], every="2h"))
    merged = sd.merged_row("catchup", AUTHORED, [sd.override_for(row, AUTHORED[1])])
    last = datetime(2026, 11, 10, 14, 30, tzinfo=TZ)
    out = sd.preview(merged, [], last_fired=last, now=NOW, quiet_hours=(1, 8), tz=TZ)
    want = sc.next_firings(NOW, last, sd.entry_of(merged).trigger, n=5, quiet_hours=(1, 8))
    assert out["ok"] is True and out["next"] == [w.strftime(sd.MINUTE) for w in want]
    assert out["next"][0] == "2026-11-10T16:30" and out["words"] == "every 2 h between 08:30 and 23:30"
    bad = sd.preview(merged, ["every: `x` — …"], last_fired=None, now=NOW, quiet_hours=None, tz=TZ)
    assert bad == {"ok": False, "problems": ["every: `x` — …"], "words": None, "next": [], "row": merged}


def test_the_preview_in_the_box_s_zone_crosses_a_dst_change():
    kyiv = ZoneInfo("Europe/Kyiv")
    row = {"name": "brief", "directive": "brief", "at": "08:00"}
    now = datetime(2027, 3, 26, 12, 0, tzinfo=kyiv)  # the change is on Sunday the 28th
    out = sd.preview(row, [], last_fired=None, now=now, quiet_hours=None, tz=kyiv)
    assert out["next"] == ["2027-03-27T08:00", "2027-03-28T08:00", "2027-03-29T08:00", "2027-03-30T08:00",
                           "2027-03-31T08:00"]


def test_a_server_minute_is_read_in_the_box_s_zone():
    kyiv = ZoneInfo("Europe/Kyiv")
    assert sd.aware("2027-03-29T08:00", kyiv).utcoffset() == timedelta(hours=3)
    assert sd.aware("2027-03-27T08:00", kyiv).utcoffset() == timedelta(hours=2)
    assert sd.aware("2026-11-10T08:00:00+02:00", None).utcoffset() == timedelta(hours=2)
    assert sd.aware(None, kyiv) is None and sd.aware("junk", kyiv) is None


def test_the_zone_is_the_container_s_tz(monkeypatch):
    monkeypatch.delenv("TZ", raising=False)
    assert sd.zone() is None
    monkeypatch.setenv("TZ", "Europe/Kyiv")
    assert sd.zone() == ZoneInfo("Europe/Kyiv")
    monkeypatch.setenv("TZ", "Nowhere/Atlantis")
    assert sd.zone() is None


# --- run now ------------------------------------------------------------------------------------------------------


def test_run_now_sends_the_line_the_scheduler_would_a_shown_row_in_its_open_form(tmp_path, monkeypatch):
    assert sd.run_line(AUTHORED[1]) == "%catchup! свіжі новини"  # shown → open
    assert sd.run_line(AUTHORED[0]) == "%think"  # silent
    monkeypatch.chdir(tmp_path)  # a seeds path is relative to the app's folder (review #13)
    seeds = tmp_path / "seeds.md"
    seeds.write_text("%wonder! про море\n", encoding="utf-8")
    assert sd.run_line({"name": "s", "seeds": "seeds.md", "idle": "1h", "show": True}) == "%wonder! про море"
    assert sd.run_line({"name": "s", "seeds": str(seeds), "idle": "1h", "show": True}) == ""  # absolute: skipped
    seeds.write_text("# nothing\n", encoding="utf-8")
    assert sd.run_line({"name": "s", "seeds": "seeds.md", "idle": "1h"}) == ""
    assert sd.run_line({"name": "bad", "directive": "think"}) == ""  # no trigger: the scheduler skips it
