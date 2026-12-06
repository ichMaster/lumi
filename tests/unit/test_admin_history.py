"""v5.2 LUMI-346 — the health history (``admin/history.py``): the minute rows kept 48 hours, the hourly rollup kept
90 days and closed once, uptime (a fixture day against a hand count), the 48-cell strip for each range. Fixture rows,
an injected clock; nothing but the panel's folder is touched."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest

from admin import history as hs

TZ = timezone(timedelta(hours=2))
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=TZ)


def _row(when: datetime, instance: str = "dev", **checks: str) -> dict:
    return {"ts": when.isoformat(timespec="seconds"), "instance": instance, "checks": checks,
            "details": {k: "" for k in checks}}


def _store(tmp_path, rows=(), rotated=()) -> hs.HealthStore:
    path = tmp_path / "health.jsonl"
    if rows:
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    if rotated:
        path.with_name("health.jsonl.1").write_text("".join(json.dumps(r) + "\n" for r in rotated), encoding="utf-8")
    return hs.HealthStore(path, clock=lambda: NOW)


def _fixture_day() -> list[dict]:
    """1430 runs over the last 24 hours (10 minutes missing): server off for an hour, red for 30 minutes, then
    green; mood amber for 100 minutes, then green."""
    rows = []
    for i in range(1440):
        if 700 <= i < 710:
            continue  # the panel was down: no row
        when = NOW - timedelta(minutes=1439 - i)
        server = "off" if i < 60 else "red" if i < 90 else "green"
        mood = "amber" if i < 100 else "green"
        rows.append(_row(when, server=server, mood=mood))
    return rows


def test_a_fixture_days_uptime_matches_a_hand_count(tmp_path):
    store = _store(tmp_path, _fixture_day())
    up = store.uptime("dev", timedelta(hours=24), NOW)
    # server: 1340 green of 1340 green + 30 red (60 off and 10 missing minutes excluded)
    assert up["checks"]["server"] == round(1340 / 1370, 6)
    assert up["checks"]["mood"] == 1.0  # amber counts as up
    assert up["instance"] == round((1430 - 30) / 1430, 6)  # the minutes with no red check among those with data
    assert store.uptime("prod", timedelta(hours=24), NOW) == {"instance": None, "checks": {}}


def test_the_same_day_through_the_hourly_rollup_gives_the_same_uptime(tmp_path):
    store = _store(tmp_path, _fixture_day())
    store.maintain(NOW)
    assert store.hours and all(r["minutes"] <= 60 for r in store.hours)
    up = store.uptime("dev", timedelta(days=7), NOW)
    assert up["checks"]["server"] == round(1340 / 1370, 6) and up["instance"] == round(1400 / 1430, 6)


def test_an_hour_is_closed_once_and_a_lost_state_writes_it_once_again(tmp_path):
    rows = [_row(NOW - timedelta(minutes=m), server="green") for m in range(1, 181)]
    store = _store(tmp_path, rows)
    assert store.close_hours(NOW) == 3
    hourly = (tmp_path / "health-hourly.jsonl").read_bytes()
    assert store.close_hours(NOW) == 0 and (tmp_path / "health-hourly.jsonl").read_bytes() == hourly
    (tmp_path / "health-state.json").unlink()  # the panel stopped between the rows and the state
    again = hs.HealthStore(tmp_path / "health.jsonl", clock=lambda: NOW)
    again.close_hours(NOW)
    assert (tmp_path / "health-hourly.jsonl").read_bytes() == hourly  # held once, not twice
    first = json.loads(hourly.decode().splitlines()[0])
    assert first["instance"] == "dev" and first["minutes"] == 60 and first["checks"]["server"] == {"green": 60}
    assert datetime.fromisoformat(first["hour"]).tzinfo == UTC


def test_the_current_hour_is_never_closed(tmp_path):
    store = _store(tmp_path, [_row(NOW - timedelta(minutes=m), server="red") for m in range(0, 30)])
    store.close_hours(NOW)
    assert all(datetime.fromisoformat(r["hour"]) < hs.hour_of(NOW) for r in store.hours)


def test_minute_rows_past_48_hours_go_and_the_rotated_file_is_folded_back(tmp_path):
    old = [_row(NOW - timedelta(hours=60) + timedelta(minutes=m), server="green") for m in range(3)]
    recent = [_row(NOW - timedelta(hours=47, minutes=m), server="red") for m in range(3)]
    probe = {"ts": (NOW - timedelta(minutes=5)).isoformat(), "instance": "dev", "probe": {"ok": True}}
    store = _store(tmp_path, [*recent, probe], rotated=old)
    store.maintain(NOW)
    kept = [json.loads(line) for line in (tmp_path / "health.jsonl").read_text().splitlines()]
    assert [r["ts"] for r in kept] == [r["ts"] for r in [*recent, probe]]
    assert not (tmp_path / "health.jsonl.1").exists()
    # the rotated rows were rolled up before they went: the 60-hour-old hour is in the hourly file
    assert any(r["checks"].get("server") == {"green": 3} for r in store.hours)
    assert all(m.when >= NOW - timedelta(hours=48) for m in store.minutes)


def test_hourly_rows_past_90_days_are_dropped(tmp_path):
    ancient = {"hour": (NOW - timedelta(days=91)).astimezone(UTC).replace(minute=0, second=0).isoformat(),
               "instance": "dev", "minutes": 60, "red": 0, "checks": {"server": {"green": 60}}}
    kept = {"hour": (NOW - timedelta(days=89)).astimezone(UTC).replace(minute=0, second=0).isoformat(),
            "instance": "dev", "minutes": 60, "red": 0, "checks": {"server": {"green": 60}}}
    (tmp_path / "health-hourly.jsonl").write_text(json.dumps(ancient) + "\n" + json.dumps(kept) + "\n")
    store = _store(tmp_path, [_row(NOW - timedelta(minutes=90), server="green")])
    store.maintain(NOW)
    hours = [r["hour"] for r in store.hours]
    assert ancient["hour"] not in hours and kept["hour"] in hours
    assert ancient["hour"] not in (tmp_path / "health-hourly.jsonl").read_text()


@pytest.mark.parametrize("range_name, width", [("24h", timedelta(minutes=30)), ("7d", timedelta(hours=3.5)),
                                                ("30d", timedelta(hours=15))])
def test_the_strip_has_48_cells_the_worst_state_and_empty_cells(tmp_path, range_name, width):
    span = hs.RANGES[range_name]
    start = NOW - span
    rows = [
        _row(start + width * 2 + timedelta(minutes=1), server="green"),
        _row(start + width * 2 + timedelta(minutes=2), server="red"),
        _row(start + width * 2 + timedelta(minutes=3), server="amber"),
        _row(NOW - timedelta(minutes=1), server="amber"),
    ]
    store = _store(tmp_path, [r for r in rows if datetime.fromisoformat(r["ts"]) >= NOW - timedelta(hours=48)])
    if range_name != "24h":  # the old cells come from the hourly rollup
        hour = hs.hour_of(datetime.fromisoformat(rows[0]["ts"]))
        store.hours = [{"hour": hour.isoformat(), "instance": "dev", "minutes": 3, "red": 1,
                        "checks": {"server": {"green": 1, "red": 1, "amber": 1}}}]
        (tmp_path / "health-state.json").write_text(json.dumps({"dev": hour.isoformat()}))
    cells = hs.strip(store.window("dev", span, NOW))["server"]
    assert len(cells) == hs.CELLS
    assert cells[-1] == "amber"  # the current minutes, not yet rolled up
    assert "red" in cells[1:3]  # the worst of green, red and amber
    assert cells.count(None) >= hs.CELLS - 3  # no data → an empty cell


def test_worst_and_check_uptime():
    assert hs.worst(["green", "off", "amber"]) == "amber" and hs.worst([]) is None
    assert hs.check_uptime({"off": 10}) is None and hs.check_uptime({"green": 3, "red": 1}) == 0.75


def test_recent_gives_the_last_minutes_of_a_check(tmp_path):
    store = _store(tmp_path, [_row(NOW - timedelta(minutes=m), server="red" if m < 2 else "green")
                              for m in range(100, -1, -1)])
    recent = store.recent("dev", "server")
    assert len(recent) == hs.RECENT and [s for _, s in recent[-2:]] == ["red", "red"]
