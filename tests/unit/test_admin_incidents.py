"""v5.2 LUMI-346 — incidents (``admin/incidents.py``): the builder over fixture runs (open, close, a flap, two checks,
a panel restart mid-incident, a gap), the alerts recorded (sent and held), the 400-day bound, the listing. Fixture
runs, an injected clock; nothing but the panel's folder is touched."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from admin import alerts as al
from admin import incidents as ic
from admin.health import GREEN, RED, CheckResult
from admin.registry import AlertsConfig

TZ = timezone(timedelta(hours=2))
T0 = datetime(2026, 11, 19, 21, 52, tzinfo=TZ)


def _res(**checks: str) -> dict[str, tuple[str, str]]:
    return {name: (status, "down — connection refused" if status == "red" else "") for name, status in checks.items()}


def _feed(store: ic.Incidents, runs: list[dict], start: datetime = T0, instance: str = "dev") -> list[ic.Incident]:
    closed = []
    for i, results in enumerate(runs):
        out = store.observe(instance, start + timedelta(minutes=i), results)
        if out is not None:
            closed.append(out)
    return closed


GREEN_RUN = _res(server="green", state="green")
RED_RUN = _res(server="red", state="green")


def test_stopping_and_restarting_devs_server_is_one_incident_with_its_duration(tmp_path):
    store = ic.Incidents(tmp_path)
    closed = _feed(store, [GREEN_RUN] + [RED_RUN] * 7 + [GREEN_RUN] * 6)
    assert len(closed) == 1
    inc = closed[0]
    assert inc.start == (T0 + timedelta(minutes=1)).isoformat() and inc.end == (T0 + timedelta(minutes=8)).isoformat()
    assert inc.duration_s() == 7 * 60 and inc.checks == ["server"] and inc.flaps == 0
    assert inc.first_detail == "down — connection refused"
    assert inc.spans["server"] == [[inc.start, inc.end, "red"]]
    assert "dev" not in store.open and len(store.all()) == 1


def test_an_ended_incident_waits_five_minutes_before_it_is_closed(tmp_path):
    store = ic.Incidents(tmp_path)
    _feed(store, [RED_RUN] * 2 + [GREEN_RUN] * 3)
    pending = store.open["dev"]
    assert pending.end is not None and not pending.ongoing  # recovered, but a red now would reopen it
    assert store.listing(instance=None, days=30, now=T0 + timedelta(minutes=5))[0]["ongoing"] is False


def test_a_flap_is_one_incident_and_a_red_after_six_green_minutes_is_a_second(tmp_path):
    store = ic.Incidents(tmp_path)
    flap = _feed(store, [RED_RUN] * 3 + [GREEN_RUN] * 2 + [RED_RUN] * 2 + [GREEN_RUN] * 6)
    assert len(flap) == 1 and flap[0].flaps == 1 and flap[0].duration_s() == 7 * 60
    assert [s[2] for s in flap[0].spans["server"]] == ["red", "red"]  # two red spans on one lane
    again = ic.Incidents(tmp_path / "two")
    closed = _feed(again, [RED_RUN] * 2 + [GREEN_RUN] * 6 + [RED_RUN] * 2 + [GREEN_RUN] * 6)
    assert len(closed) == 2 and all(c.flaps == 0 for c in closed)


def test_two_checks_their_order_and_their_amber_spans(tmp_path):
    store = ic.Incidents(tmp_path)
    runs = [_res(server="red", state="amber"), _res(server="red", state="red"), _res(server="green", state="red"),
            _res(server="green", state="green")] + [GREEN_RUN] * 5
    [inc] = _feed(store, runs)
    assert inc.checks == ["server", "state"]
    assert [s[2] for s in inc.spans["state"]] == ["amber", "red"]
    assert inc.spans["state"][0][1] == inc.spans["state"][1][0]  # the amber span ends where the red one starts
    assert all(span[1] is not None for spans in inc.spans.values() for span in spans)


def test_a_panel_restart_in_the_middle_continues_the_incident(tmp_path):
    first = ic.Incidents(tmp_path)
    _feed(first, [RED_RUN] * 3)
    opened = first.open["dev"].id
    second = ic.Incidents(tmp_path)  # the panel restarted
    closed = _feed(second, [RED_RUN] * 2 + [GREEN_RUN] * 6, start=T0 + timedelta(minutes=4))
    assert len(closed) == 1 and closed[0].id == opened and closed[0].duration_s() == 6 * 60


def test_a_gap_longer_than_a_restart_ends_it_at_the_last_red_minute(tmp_path):
    first = ic.Incidents(tmp_path)
    _feed(first, [RED_RUN] * 3)
    second = ic.Incidents(tmp_path)
    later = T0 + timedelta(minutes=40)
    closed = second.observe("dev", later, RED_RUN)
    assert closed is not None and closed.end == (T0 + timedelta(minutes=2)).isoformat()
    assert second.open["dev"].start == later.isoformat()  # the red now is a new incident


def test_alerts_are_recorded_on_the_open_incident(tmp_path):
    store = ic.Incidents(tmp_path)
    store.observe("prod", T0, RED_RUN)
    assert store.record_alert({"ts": T0.isoformat(), "instance": "prod", "what": "failing", "sent": True,
                               "why": None})
    assert not store.record_alert({"ts": T0.isoformat(), "instance": "dev", "what": "failing", "sent": True})
    full = store.get(store.open["prod"].id, T0)
    assert full["alerts"] == 1 and full["events"][0]["kind"] == "alert"
    assert "alert" in (tmp_path / ic.OPEN_FILE).read_text()  # kept across a restart


def test_the_alert_events_sent_and_held_once_per_episode():
    now = [T0]
    sender = al.FakeSender()
    alerts = al.Alerts(AlertsConfig(chat_id=1, instances=("prod",), token="t"), sender, clock=lambda: now[0])

    def run(status: str) -> list[dict]:
        return alerts.observe({"prod": [CheckResult("server", status, "down" if status == RED else "")]})

    assert run(RED)[0] | {"ts": ""} == {"ts": "", "instance": "prod", "what": "failing", "sent": True, "why": None,
                                        "rule": "any-check-red"}  # v5.3: the rule
    now[0] += timedelta(minutes=1)
    assert run(RED) == []  # inside the episode nothing more
    now[0] += timedelta(minutes=1)
    assert run(GREEN)[0]["what"] == "recovered"
    now[0] += timedelta(minutes=1)
    held = run(RED)  # a new episode inside the rate limit: held, said once
    assert held[0]["sent"] is False and held[0]["why"] == al.HELD_RATE
    now[0] += timedelta(minutes=1)
    assert run(RED) == []
    sender.fail = True
    now[0] += timedelta(minutes=20)
    refused = run(RED)
    assert refused[0]["why"] == al.NOT_SENT
    now[0] += timedelta(minutes=1)
    assert run(RED) == []  # the refusal is said once too


def test_alerts_off_report_nothing():
    alerts = al.Alerts(AlertsConfig(), None, clock=lambda: T0)
    assert alerts.observe({"prod": [CheckResult("server", RED, "x")]}) == []


def test_incidents_past_400_days_are_dropped(tmp_path):
    ancient = ic.Incident(id="dev-x", instance="dev", start=(T0 - timedelta(days=402)).isoformat(),
                          end=(T0 - timedelta(days=401)).isoformat(), checks=["server"])
    recent = ic.Incident(id="dev-y", instance="dev", start=(T0 - timedelta(days=399)).isoformat(),
                         end=(T0 - timedelta(days=399)).isoformat(), checks=["server"])
    (tmp_path / ic.CLOSED_FILE).write_text("".join(json.dumps(ic.asdict(i)) + "\n" for i in (ancient, recent)))
    store = ic.Incidents(tmp_path)
    _feed(store, [RED_RUN] + [GREEN_RUN] * 6)
    ids = [i.id for i in store.all()]
    assert "dev-x" not in ids and "dev-y" in ids and len(ids) == 2


def test_the_listing_open_first_then_newest_filtered_by_instance_and_range(tmp_path):
    store = ic.Incidents(tmp_path)
    _feed(store, [RED_RUN] + [GREEN_RUN] * 6, start=T0 - timedelta(days=40))
    _feed(store, [RED_RUN] + [GREEN_RUN] * 6, start=T0 - timedelta(days=2))
    _feed(store, [RED_RUN] * 2, start=T0, instance="prod")
    now = T0 + timedelta(minutes=2)
    rows = store.listing(instance=None, days=30, now=now)
    assert [r["instance"] for r in rows] == ["prod", "dev"] and rows[0]["ongoing"] and rows[0]["end"] is None
    assert len(store.listing(instance=None, days=90, now=now)) == 3
    assert [r["instance"] for r in store.listing(instance="dev", days=90, now=now)] == ["dev", "dev"]
    assert set(rows[0]) >= {"id", "start", "duration_s", "checks", "first_detail", "alerts"}
    assert store.get("nope", now) is None


def test_the_reader_joins_the_container_events_inside_the_incident(tmp_path):
    seen = []

    def events(instance, start, end):
        seen.append((instance, start, end))
        return [{"ts": start.isoformat(), "kind": "container", "what": "die", "exit_code": 137, "oom": True}]

    store = ic.Incidents(tmp_path, clock=lambda: T0 + timedelta(minutes=9), events=events)
    _feed(store, [RED_RUN] * 2 + [GREEN_RUN] * 6)
    inc = store.all()[0]
    full = store.get(inc.id, T0 + timedelta(minutes=9))
    assert full["events"][0]["oom"] is True and seen[-1][0] == "dev"


# --- v5.4 LUMI-360: the deploys and the changes on the Overview's "Last 24 hours" ------------------------------------


def _audit(ts: datetime, source: str, action: str, target: str = "", changes: dict | None = None,
           result: str = "done", instance: str = "dev") -> dict:
    return {"ts": ts.isoformat(timespec="seconds"), "source": source, "action": action, "instance": instance,
            "agent": None, "target": target, "changes": changes or {}, "result": result, "prev": "x"}


def test_v5_4_the_feed_tells_the_deploys_and_the_changes_and_never_a_value():
    t = T0 - timedelta(hours=3)
    entries = [
        _audit(t, "agent", "deploy", "sha-6b80895", {"from": "sha-1c2e004", "to": "sha-6b80895", "tag": "sha-6b80895",
                                                     "archive": "data.tar.gz"}),
        _audit(t + timedelta(minutes=1), "agent", "confirm", "v5.4.0", instance="prod"),
        _audit(t + timedelta(minutes=2), "agent", "deploy", "v5.4.0", {"from": "v5.3.1", "to": "v5.4.0"},
               "failed: smoke red — back to v5.3.1", instance="prod"),
        _audit(t + timedelta(minutes=3), "outside", "settings changed", "settings.yaml",
               {"thoughts.quiet_hours": ["1-8", "1-7"]}),
        _audit(t + timedelta(minutes=4), "outside", "secrets changed", "secrets.yaml", {"ANTHROPIC_API_KEY": "(secret)"}),
        _audit(t + timedelta(minutes=5), "panel", "settings", "a, b", {f"k{i}": [i, i + 1] for i in range(10)}),
        _audit(t + timedelta(minutes=6), "panel", "settings", "c", {"c": [1, 2]}, "refused: busy"),  # not a change
        _audit(t + timedelta(minutes=7), "panel", "restart", "server"),  # a service action: the container rows tell it
        _audit(t + timedelta(minutes=8), "docker", "stop", "server", {"exit_code": 137}),
        _audit(t + timedelta(minutes=9), "docker", "start", "server", {"after_exit": 137}),  # after a crash: not told
        _audit(t + timedelta(minutes=10), "docker", "restart", "server"),  # a container row already
        _audit(t + timedelta(minutes=11), "window", "rename", "notes/a.md → notes/b.md"),  # her files: not the feed's
        _audit(T0 - timedelta(hours=30), "agent", "deploy", "old"),  # outside the window
    ]
    rows = ic.feed([], [], since=T0 - timedelta(hours=24), now=T0, audit_entries=entries)
    kinds = [(r["kind"], r["source"], r["what"]) for r in rows]
    assert kinds == [("change", "docker", "stop"), ("change", "panel", "settings"), ("change", "outside", "secrets changed"),
                     ("change", "outside", "settings changed"), ("deploy", "agent", "deploy"),
                     ("deploy", "agent", "confirm"), ("deploy", "agent", "deploy")]  # newest first
    stop, panel, secret, outside, failed, confirm, deploy = rows
    assert deploy["instance"] == "dev" and deploy["target"] == "sha-6b80895" and deploy["tag"] == "sha-6b80895"
    assert deploy["from"] == "sha-1c2e004" and deploy["result"] == "done" and deploy["detail"] is None
    assert failed["instance"] == "prod" and failed["result"] == "failed" and "back to v5.3.1" in failed["detail"]
    assert confirm["target"] == "v5.4.0" and confirm["result"] == "done"
    assert outside["keys"] == ["thoughts.quiet_hours"] and outside["target"] == "settings.yaml" and outside["more"] == 0
    assert secret["keys"] == ["ANTHROPIC_API_KEY"]
    assert panel["keys"] == [f"k{i}" for i in range(ic.FEED_KEYS)] and panel["more"] == 2  # eight named, the rest counted
    assert stop["service"] == "server" and stop["exit_code"] == 137
    text = json.dumps(rows)
    assert "1-8" not in text and "1-7" not in text and "(secret)" not in text  # the keys, never a value


def test_v5_4_the_feed_without_audit_entries_is_as_before():
    assert ic.feed([], [], since=T0 - timedelta(hours=24), now=T0) == []
