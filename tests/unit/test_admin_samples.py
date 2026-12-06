"""v5.2 LUMI-347 — the containers and the box (``admin/samples.py``, ``admin/containers.py`` ``sample``): the stats
parsing (cgroup v1 and v2), the deltas, the events from two samples, the box over fixture ``/proc``, the stores (48
hours / 90 days, an hour closed once), Docker unreachable → ``unknown``. Fixture Docker JSON, an injected clock;
nothing but the panel's folder is touched."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

from admin import containers as ct
from admin import incidents as ic
from admin import readers as rd
from admin import samples as sm
from tests._admin_world import FakeDocker, docker_stats, seven_containers

TZ = timezone(timedelta(hours=2))
NOW = datetime(2026, 11, 10, 15, 0, tzinfo=TZ)


def _clocked(tmp_path, runner, start=NOW):
    now = [start]
    samples = sm.Samples(tmp_path / "admin", runner, [], clock=lambda: now[0], proc=tmp_path / "no-proc")
    return samples, now


# --- the figures -----------------------------------------------------------------------------------------------------


def test_stats_of_cgroup_v2_and_v1_match_a_hand_count():
    v2 = ct.reduce_stats(docker_stats(1_000_000_000, 100_000_000_000, mem=200_000_000, inactive=50_000_000,
                                      rx=1000, tx=2000, rd=300, wr=400))
    assert v2 == {"cpu_total": 1_000_000_000, "cpu_system": 100_000_000_000, "cpu_online": 4,
                  "mem_used": 150_000_000, "mem_limit": 1_000_000_000, "net_rx": 1000, "net_tx": 2000,
                  "blk_read": 300, "blk_write": 400}
    v1 = ct.reduce_stats({
        "cpu_stats": {"cpu_usage": {"total_usage": 7, "percpu_usage": [3, 4]}, "system_cpu_usage": 70},
        "memory_stats": {"usage": 300_000_000, "limit": 2_000_000_000, "stats": {"cache": 100_000_000}},
        "networks": {"eth0": {"rx_bytes": 10, "tx_bytes": 20}, "eth1": {"rx_bytes": 1, "tx_bytes": 2}},
        "blkio_stats": {"io_service_bytes_recursive": [{"op": "Read", "value": 10}, {"op": "Write", "value": 20},
                                                       {"op": "Total", "value": 30}]}})
    assert v1["cpu_online"] == 2 and v1["mem_used"] == 200_000_000 and v1["mem_limit"] == 2_000_000_000
    assert (v1["net_rx"], v1["net_tx"], v1["blk_read"], v1["blk_write"]) == (11, 22, 10, 20)
    prev = ct.reduce_stats(docker_stats(1_000_000_000, 100_000_000_000))
    cur = ct.reduce_stats(docker_stats(1_600_000_000, 112_000_000_000))
    assert sm.cpu_percent(prev, cur) == 20.0  # 0.6 s of 12 s of the system, on 4 CPUs


def test_the_first_sample_has_no_figures_and_a_reset_counter_never_goes_negative():
    first = ct.reduce_stats(docker_stats(1_000, 100_000, rx=5000))
    row = sm.container_minute(NOW, "dev", "server", None, first | {"state": "running"})
    assert row["cpu"] is None and row["rx"] is None and row["mem"] == 150_000_000
    restarted = ct.reduce_stats(docker_stats(10, 200_000, rx=1200, tx=2500, rd=0, wr=0))
    row = sm.container_minute(NOW, "dev", "server", first, restarted | {"state": "running"})
    assert row["cpu"] is None  # the container's counter went down: no figure, never a negative one
    assert row["rx"] == 1200 and row["tx"] == 500 and row["rd"] == 0 and row["wr"] == 0


def test_two_samples_name_a_death_an_oom_kill_a_start_a_restart_and_a_health_change():
    prev = {"state": "running", "started_at": "2026-11-10T12:00:00+00:00", "finished_at": None, "restart_count": 0,
            "health": "healthy", "exit_code": 0, "oom_killed": False}
    cur = {"state": "running", "started_at": "2026-11-10T12:58:10+00:00", "finished_at": "2026-11-10T12:58:00+00:00",
           "restart_count": 1, "health": "starting", "exit_code": 137, "oom_killed": True}
    events = sm.events_between("dev", "server", prev, cur, NOW)
    assert [e["what"] for e in events] == ["die", "start", "restart", "health"]
    die = events[0]
    assert die["exit_code"] == 137 and die["oom"] is True and die["ts"] == "2026-11-10T12:58:00+00:00"
    assert events[2]["count"] == 1 and events[3]["status"] == "starting"
    assert sm.events_between("dev", "server", None, cur, NOW) == []  # the first sample: nothing to compare
    assert sm.events_between("dev", "server", prev, {"state": "unknown"}, NOW) == []
    assert sm.events_between("dev", "server", prev, prev, NOW) == []


def test_the_box_over_fixture_proc_and_statvfs(tmp_path, monkeypatch):
    proc = tmp_path / "proc"
    (proc / "sys" / "kernel").mkdir(parents=True)
    (proc / "uptime").write_text("3600.5 100.0\n")
    (proc / "loadavg").write_text("0.50 0.40 0.30 1/200 999\n")
    (proc / "meminfo").write_text("MemTotal:        8000 kB\nMemFree:  100 kB\nMemAvailable:    6000 kB\n")
    (proc / "sys" / "kernel" / "osrelease").write_text("6.8.0-49-generic\n")
    (proc / "cpuinfo").write_text("".join(f"processor\t: {i}\nmodel name\t: x\n\n" for i in range(4)))
    monkeypatch.setattr(rd.os, "statvfs", lambda _p: SimpleNamespace(f_blocks=1000, f_frsize=4096, f_bavail=250))
    box = rd.box([tmp_path / "prod"], proc=proc)
    assert box["uptime_s"] == 3600 and box["load"] == [0.5, 0.4, 0.3] and box["kernel"] == "6.8.0-49-generic"
    assert box["memory"] == {"total": 8_192_000, "available": 6_144_000} and box["cores"] == 4
    assert box["disks"] == {str(tmp_path / "prod"): {"total": 4_096_000, "free": 1_024_000}}
    row = sm.host_minute(NOW, box, running=6, total=7)
    assert row["mem"] == 2_048_000 and row["disk_free"] == 1_024_000 and row["running"] == 6 and row["total"] == 7


# --- the sampler and its stores ------------------------------------------------------------------------------------


def _minute(when, group="dev", service="server", **fields):
    return {"ts": when.isoformat(timespec="seconds"), "group": group, "service": service} | fields


def test_minutes_are_kept_48_hours_and_an_hour_is_closed_once(tmp_path):
    folder = tmp_path / "admin" / sm.DIR
    folder.mkdir(parents=True)
    hour = sm.hour_of(NOW) - timedelta(hours=1)  # the last closed hour: 60 minutes of known figures
    rows = [_minute(hour + timedelta(minutes=m), cpu=float(m + 1), mem=1000 + m, limit=5000, rx=10, tx=1, rd=2, wr=3)
            for m in range(60)]
    old = [_minute(NOW - timedelta(hours=60), cpu=1.0)]
    current = [_minute(NOW, cpu=9.0)]  # NOW is on the hour: the current hour's first minute
    ancient = {"hour": (NOW - timedelta(days=91)).astimezone(UTC).replace(minute=0, second=0).isoformat(),
               "group": "dev", "service": "server", "samples": 60, "cpu": [1, 1, 1]}
    (folder / sm.MINUTES_FILE).write_text("".join(json.dumps(r) + "\n" for r in old + rows + current))
    (folder / sm.HOURLY_FILE).write_text(json.dumps(ancient) + "\n")
    samples, _ = _clocked(tmp_path, ct.FakeRunner(["dev"]))
    samples.maintain(NOW)
    hourly = [json.loads(line) for line in (folder / sm.HOURLY_FILE).read_text().splitlines()]
    assert ancient["hour"] not in [h["hour"] for h in hourly]  # past 90 days: gone
    closed = next(h for h in hourly if h["hour"] == hour.isoformat())
    # 60 CPU figures 1..60: p5 = the 4th, the median the 31st, p95 the 57th (rounded ranks)
    assert closed["cpu"] == [4.0, 31.0, 57.0] and closed["mem"] == 1059 and closed["limit"] == 5000
    assert closed["rx"] == 600 and closed["wr"] == 180 and closed["samples"] == 60
    assert all(h["hour"] != sm.hour_of(NOW).isoformat() for h in hourly)  # the current hour: never closed
    kept = [json.loads(line) for line in (folder / sm.MINUTES_FILE).read_text().splitlines()]
    assert len(kept) == 61 and old[0]["ts"] not in [k["ts"] for k in kept]
    before = (folder / sm.HOURLY_FILE).read_bytes()
    samples.maintain(NOW)
    (folder / sm.STATE_FILE).unlink()  # the panel stopped between the rollup and its state
    sm.Samples(tmp_path / "admin", ct.FakeRunner(["dev"]), [], clock=lambda: NOW).maintain(NOW)
    assert (folder / sm.HOURLY_FILE).read_bytes() == before  # held once, not twice


def test_a_run_samples_each_container_and_the_host_and_counts_the_cpu_from_deltas(tmp_path):
    runner = ct.FakeRunner(["prod", "dev"])
    samples, now = _clocked(tmp_path, runner)
    runner.samples[("dev", "server")] = ct.reduce_stats(docker_stats(1_000_000_000, 100_000_000_000))
    samples.run()
    now[0] += timedelta(minutes=1)
    runner.samples[("dev", "server")] = ct.reduce_stats(docker_stats(1_600_000_000, 112_000_000_000))
    samples.run()
    rows = [json.loads(line) for line in (tmp_path / "admin" / sm.DIR / sm.MINUTES_FILE).read_text().splitlines()]
    assert len(rows) == 2 * (7 + 1)  # seven containers and the host, twice
    dev = [r for r in rows if (r["group"], r.get("service")) == ("dev", "server")]
    assert dev[0]["cpu"] is None and dev[1]["cpu"] == 20.0 and dev[1]["mem"] == 150_000_000
    host = [r for r in rows if r["group"] == sm.HOST]
    assert host[-1]["running"] == 7 and host[-1]["total"] == 7
    view = samples.containers_view(now[0])
    assert [g["group"] for g in view["groups"]] == ["prod", "dev", "box"]
    box = view["groups"][2]["containers"]
    assert [c["service"] for c in box] == ["admin"] and box[0]["actions"] is False  # sampled, never acted on
    server = next(c for c in view["groups"][1]["containers"] if c["service"] == "server")
    assert server["cpu"] == 20.0 and len(server["spark"]["cpu"]) == sm.SPARK_POINTS


def test_an_oom_kill_is_a_die_event_on_the_incident_open_on_its_instance(tmp_path):
    runner = ct.FakeRunner(["prod", "dev"])
    samples, now = _clocked(tmp_path, runner)
    store = ic.Incidents(tmp_path / "admin", clock=lambda: now[0], events=samples.events_for)
    samples.run()
    store.observe("dev", now[0], {"server": ("red", "down — connection refused")})
    now[0] += timedelta(minutes=1)
    runner.samples[("dev", "server")] = {"state": "crashed", "exit_code": 137, "oom_killed": True,
                                         "finished_at": (now[0] - timedelta(seconds=20)).isoformat()}
    runner.samples[("box", "admin")] = {"finished_at": now[0].isoformat()}  # the panel's own: no instance's
    samples.run()
    store.observe("dev", now[0], {"server": ("red", "down — connection refused")})
    full = store.get(store.open["dev"].id, now[0])
    containers = [e for e in full["events"] if e["kind"] == "container"]
    assert [(e["service"], e["what"], e["exit_code"], e["oom"]) for e in containers] == [("server", "die", 137, True)]
    events = [json.loads(line) for line in (tmp_path / "admin" / sm.EVENTS_FILE).read_text().splitlines()]
    assert {e["group"] for e in events} == {"dev", "box"}


def test_container_events_past_400_days_are_dropped(tmp_path):
    (tmp_path / "admin").mkdir()
    old = {"ts": (NOW - timedelta(days=401)).isoformat(), "kind": "container", "group": "dev", "what": "start"}
    new = {"ts": (NOW - timedelta(days=399)).isoformat(), "kind": "container", "group": "dev", "what": "start"}
    (tmp_path / "admin" / sm.EVENTS_FILE).write_text(json.dumps(old) + "\n" + json.dumps(new) + "\n")
    samples, _ = _clocked(tmp_path, ct.FakeRunner(["dev"]))
    samples.maintain(NOW)
    assert [e["ts"] for e in samples.events()] == [new["ts"]]


def test_the_series_has_its_points_and_its_gaps(tmp_path):
    runner = ct.FakeRunner(["dev"])
    samples, now = _clocked(tmp_path, runner, start=NOW - timedelta(minutes=2))
    for i in range(3):
        runner.samples[("dev", "server")] = ct.reduce_stats(docker_stats(1_000_000_000 + i * 600_000_000,
                                                                         100_000_000_000 + i * 12_000_000_000))
        samples.run()
        now[0] += timedelta(minutes=1)
    day = samples.series("dev", "server", "24h", NOW)
    assert len(day["points"]) == 96 and day["step_s"] == 900
    assert day["points"][-1]["cpu"] == [20.0, 20.0, 20.0] and day["points"][0] is None  # no data → a gap
    week = samples.series("dev", "server", "7d", NOW)
    assert len(week["points"]) == 168 and week["points"][-1]["cpu"] == [20.0, 20.0, 20.0]
    host = samples.series(sm.HOST, None, "24h", NOW)
    assert host["points"][-1]["running"] == 4


# --- the runner: GET only, and Docker away ---------------------------------------------------------------------


def test_the_runner_samples_the_seven_containers_with_get_only():
    docker = FakeDocker()
    seven_containers(docker)
    runner = ct.DockerRunner({"prod": "lumi-prod", "dev": "lumi-dev"}, docker)
    found = {group: runner.sample(group) for group in runner.groups()}
    assert sorted(found) == ["box", "dev", "prod"] and len(found["box"]) == 1
    server = found["prod"]["server"]
    assert server["state"] == "running" and server["image"] == "v5.1.0" and server["mem_used"] == 150_000_000
    assert server["started_at"] == "2026-11-10T12:00:00+00:00" and server["finished_at"] is None
    assert server["ports"] == ["192.168.1.197:8765 → 8765/tcp"] and server["restart_policy"] == "unless-stopped"
    assert {m for m, _ in docker.calls} == {"GET"}
    assert any("stats?stream=false&one-shot=true" in p for _, p in docker.calls)


def test_docker_unreachable_or_one_container_failing_is_unknown(tmp_path):
    docker = FakeDocker()
    seven_containers(docker)
    docker.broken.add("lumi-dev-telegram-inbound")  # listed, but its inspect fails
    docker.inspects["lumi-dev-telegram-outbound"]["State"]["Status"] = "exited"  # stopped: no stats asked
    runner = ct.DockerRunner({"prod": "lumi-prod", "dev": "lumi-dev"}, docker)
    dev = runner.sample("dev")
    assert dev["telegram-inbound"] == {"state": "unknown"} and dev["server"]["state"] == "running"
    assert "cpu_total" not in dev["telegram-outbound"]
    docker.down = True
    assert runner.sample("prod") == {s: {"state": "unknown"} for s in ct.SERVICES}
    samples, _ = _clocked(tmp_path, runner)
    samples.run()  # never raises
    rows = [json.loads(line) for line in (tmp_path / "admin" / sm.DIR / sm.MINUTES_FILE).read_text().splitlines()]
    assert {r["state"] for r in rows if r["group"] != sm.HOST} == {"unknown"} and samples.events() == []
