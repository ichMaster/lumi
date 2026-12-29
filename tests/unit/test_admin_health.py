"""v2.10 LUMI-254 — the health checks (pure, table-driven) and the every-minute runner.

A fake HTTP client records every URL (only /v1/health and /v1/state may appear — no paid call); fixture instance
folders; an injected clock. No network.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from admin import health as h
from admin import readers as rd

pytestmark = pytest.mark.usefixtures("roomy_admin_disk")  # the world's disk, never the host's (tests/conftest.py)

TZ = timezone(timedelta(hours=2))
NOW = datetime(2026, 11, 10, 15, 0, tzinfo=TZ)


def _f(**kw) -> h.Facts:
    base = dict(instance="dev", health={"ok": True, "env": "dev", "version": "2.10.0"}, health_ms=40.0,
                state_status=200, mood={"present": True, "complete": True, "theme": "calm"}, hour=15,
                last_call_age_s=300, model_failures_1h=0,
                services={"server": "running", "telegram-inbound": "running", "telegram-outbound": "running"},
                bus={"bridge": True, "inbox_pending": 0, "outbox_pending": 1},
                scheduler={"enabled": True, "age_s": 600}, disk_free=0.5, marker="dev",
                # v5.2 (LUMI-348): the deploy agent ticking, the room polling, her voice ready
                deploy={"age_s": 60, "state": {"dev": {"current": "a" * 40},
                                               "last": {"dev": {"ref": "a" * 40, "result": "ok"}}}},
                room={"known": True, "polls": True, "age_s": 60},
                voice={"voice_on": True, "voice_ready": True, "dictation": False})
    base.update(kw)
    return h.Facts(**base)


def _status(f: h.Facts, name: str) -> str:
    return next(r.status for r in h.evaluate(f) if r.name == name)


def test_all_green():
    got = {r.name: r.status for r in h.evaluate(_f())}
    assert got == {c: h.GREEN for c in h.CHECKS} | {"archive": h.OFF}  # v5.2: dev keeps no archives


@pytest.mark.parametrize("name, facts, want", [
    ("server", dict(health=None, health_error="unreachable"), h.RED),
    ("server", dict(health={"env": "prod", "version": "x"}), h.RED),
    ("server", dict(health_ms=2500.0), h.AMBER),
    ("state", dict(state_status=None), h.AMBER),
    ("state", dict(state_status=401), h.RED),
    ("state", dict(state_status=0), h.RED),
    ("mood", dict(mood={"present": True, "complete": False}), h.RED),
    ("mood", dict(mood={"present": False}, hour=9), h.AMBER),
    ("mood", dict(mood={"present": False}, hour=9, replied_today=True), h.AMBER),
    ("mood", dict(mood={"present": False}, hour=13, replied_today=True), h.RED),
    ("mood", dict(mood={"present": False}, hour=13), h.AMBER),  # v5.2 review #1: nobody spoke to her yet today
    ("model", dict(model_failures_1h=3), h.RED),
    ("model", dict(model_failures_1h=1), h.AMBER),
    ("model", dict(last_call_age_s=None), h.AMBER),
    ("model", dict(last_call_age_s=13 * 3600), h.AMBER),
    ("model", dict(services={"server": "stopped"}), h.OFF),
    ("telegram", dict(bus={"bridge": False}), h.OFF),
    ("telegram", dict(services={"server": "running", "telegram-inbound": "running",
                                "telegram-outbound": "stopped"}), h.RED),
    ("telegram", dict(bus={"bridge": True, "inbox_pending": 5, "outbox_pending": 0}), h.AMBER),
    ("telegram", dict(bus={"bridge": True, "inbox_pending": 0, "outbox_pending": 50}), h.RED),
    ("scheduler", dict(scheduler={"enabled": False}), h.OFF),
    ("scheduler", dict(scheduler={"enabled": True, "age_s": None}), h.AMBER),
    ("scheduler", dict(scheduler={"enabled": True, "age_s": 7 * 3600}), h.AMBER),
    ("scheduler", dict(scheduler={"enabled": True, "age_s": 25 * 3600}), h.RED),
    ("disk", dict(disk_free=0.08), h.AMBER),
    ("disk", dict(disk_free=0.03), h.RED),
    ("disk", dict(disk_free=None), h.AMBER),
    ("marker", dict(marker="prod"), h.RED),
    ("marker", dict(marker=None), h.AMBER),
])
def test_each_check(name, facts, want):
    assert _status(_f(**facts), name) == want


# --- the runner over fixture instances -----------------------------------------------------------------------


@pytest.fixture
def instances(tmp_path):
    out = []
    for name, port in (("prod", 8765), ("dev", 8766)):
        root = tmp_path / name
        (root / "data").mkdir(parents=True)
        (root / "secrets.yaml").write_text(f"server:\n  token: tok-{name}\n", encoding="utf-8")
        (root / "secrets.yaml").chmod(0o600)
        (root / "data" / "env-marker").write_text(f"{name}\n", encoding="utf-8")
        out.append(rd.Instance(name, root, f"http://192.168.1.197:{port}", f"lumi-{name}"))
    return out


class FakeHttp:
    def __init__(self):
        self.down: set[str] = set()
        self.urls: list[str] = []

    def __call__(self, url, headers):
        self.urls.append(url)
        port = url.split(":")[2].split("/")[0]
        env = {"8765": "prod", "8766": "dev"}[port]
        if env in self.down:
            return 0, None, 5000.0
        if url.endswith("/v1/state"):
            ok = headers.get("Authorization") == f"Bearer tok-{env}"
            return (200, {"model": "x"}, 30.0) if ok else (401, None, 30.0)
        return 200, {"ok": True, "env": env, "version": "2.10.0"}, 20.0


def test_a_stopped_server_turns_red_on_the_next_run_and_green_after(instances, tmp_path):
    http = FakeHttp()
    clock = iter(NOW + timedelta(minutes=i) for i in range(10))
    runner = h.HealthRunner(instances, tmp_path / "admin" / "health.jsonl", http=http, clock=lambda: next(clock))
    first = runner.run_once()
    assert {r.name: r.status for r in first["dev"]}["server"] == h.GREEN
    http.down.add("dev")
    second = runner.run_once()
    dev = {r.name: r.status for r in second["dev"]}
    assert dev["server"] == h.RED and dev["state"] == h.RED
    assert {r.name: r.status for r in second["prod"]}["server"] == h.GREEN  # the other instance is unaffected
    http.down.clear()
    assert {r.name: r.status for r in runner.run_once()["dev"]}["server"] == h.GREEN
    rows = [json.loads(line) for line in (tmp_path / "admin" / "health.jsonl").read_text().splitlines()]
    assert len(rows) == 6 and rows[3]["instance"] == "dev" and rows[3]["checks"]["server"] == h.RED
    history = runner.snapshot()["instances"]["dev"][0]["history"]
    assert [s for _, s in history] == [h.GREEN, h.RED, h.GREEN]


def test_the_checks_make_no_paid_call(instances, tmp_path):
    http = FakeHttp()
    h.HealthRunner(instances, tmp_path / "h.jsonl", http=http, clock=lambda: NOW).run_once()
    assert http.urls and all(u.endswith(("/v1/health", "/v1/state")) for u in http.urls)


def test_v5_2_the_history_keeps_48_hours_not_a_size_cap(instances, tmp_path):
    # v5.2 LUMI-346: the v2.10 rotation at 5 MB became a time bound — the rows of the last 48 hours stay
    path = tmp_path / "h.jsonl"
    times = iter([NOW - timedelta(hours=50), NOW])
    runner = h.HealthRunner(instances, path, http=FakeHttp(), clock=lambda: next(times))
    runner.run_once()
    runner.run_once()
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert {r["ts"] for r in rows} == {NOW.isoformat(timespec="seconds")} and len(rows) == 2
    assert not path.with_name("h.jsonl.1").exists()


def test_one_instance_failing_to_gather_never_stops_the_others(instances, tmp_path, monkeypatch):
    def boom(inst, now, **kw):
        if inst.name == "dev":
            raise RuntimeError("surprise")
        return h.Facts(instance=inst.name, health={"env": inst.name}, health_ms=1.0)

    monkeypatch.setattr(h, "gather", boom)
    out = h.HealthRunner(instances, tmp_path / "h.jsonl", http=FakeHttp(), clock=lambda: NOW).run_once()
    assert out["dev"][0].status == h.RED and "RuntimeError" in out["dev"][0].detail
    assert {r.name: r.status for r in out["prod"]}["server"] == h.GREEN


def test_the_server_token_never_reaches_the_snapshot_or_history(instances, tmp_path):
    runner = h.HealthRunner(instances, tmp_path / "h.jsonl", http=FakeHttp(), clock=lambda: NOW)
    runner.run_once()
    blob = json.dumps(runner.snapshot()) + (tmp_path / "h.jsonl").read_text()
    assert "tok-prod" not in blob and "tok-dev" not in blob



def test_review_2_retries_alone_keep_the_model_check_green_and_are_named():
    r = next(x for x in h.evaluate(_f(model_retries_1h=4)) if x.name == "model")
    assert r.status == h.GREEN and "4 recovered retries" in r.detail


def test_review_v5_2_1_an_idle_instance_after_noon_opens_no_incident(instances, tmp_path):
    # v5.2 code review #1: at 15:00 an instance nobody spoke to has no mood reading — amber, not red, so no incident;
    # once she has replied today without a reading the check turns red and the incident opens
    runner = h.HealthRunner(instances, tmp_path / "admin" / "health.jsonl", http=FakeHttp(), clock=lambda: NOW)
    mood = next(r for r in runner.run_once()["dev"] if r.name == "mood")
    assert mood.status == h.AMBER and mood.detail == "no reading yet today — no turn yet"
    assert "dev" not in runner.incidents.open
    dev = next(i for i in instances if i.name == "dev")
    (dev.data / "cache-log.jsonl").write_text(json.dumps({"ts": (NOW - timedelta(hours=1)).isoformat(),
                                                          "kind": "reply"}) + "\n", encoding="utf-8")
    mood = next(r for r in runner.run_once()["dev"] if r.name == "mood")
    assert mood.status == h.RED and mood.detail == "no reading yet today"
    assert runner.incidents.open["dev"].checks == ["mood"]


# --- v5.7 LUMI-373: the panel's GETs over a real local socket ----------------------------------------------------------


@pytest.fixture
def local_server():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    answers = {
        "/ok": (200, "application/json", b'{"a": 1}'),
        "/refused": (400, "application/json", b'{"detail": "date must be YYYY-MM-DD"}'),
        "/broken": (500, "text/plain", b"oops"),
        "/thumb": (200, "image/jpeg", b"\xff\xd8\xff" + b"0" * 10),
        "/svg": (200, "image/svg+xml", b"<svg/>"),
        "/huge": (200, "image/png", b"0" * (h.THUMB_MAX_BYTES + 1)),
        "/cut": (200, "image/png", b"0" * 54),
        "/empty": (200, "application/octet-stream", b""),
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            status, media, body = answers.get(self.path, (404, "application/json", b'{"detail": "Not Found"}'))
            self.send_response(status)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(body) + (100_000 if self.path == "/cut" else 0)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_v5_10_a_file_comes_whole_or_not_at_all(local_server):
    body = b"\xff\xd8\xff" + b"0" * 10
    assert h.urllib_file(local_server + "/thumb", {}, limit=13) == (200, body, None)
    assert h.urllib_file(local_server + "/svg", {}, limit=100) == (200, b"<svg/>", None)  # any kind: it is only saved
    assert h.urllib_file(local_server + "/empty", {}, limit=100) == (200, b"", None)
    assert h.urllib_file(local_server + "/thumb", {}, limit=12) == (0, b"", "the file is larger than the panel takes")
    assert h.urllib_file(local_server + "/cut", {}, limit=1000) == (0, b"", "the file didn't come whole")
    assert h.urllib_file(local_server + "/refused", {}, limit=9) == (400, b"", "date must be YYYY-MM-DD")
    assert h.urllib_file(local_server + "/broken", {}, limit=9) == (500, b"", None)
    assert h.urllib_file("http://127.0.0.1:9/thumb", {}, timeout=0.5, limit=9) == (0, b"", None)


def test_a_refusals_own_line_comes_with_its_status(local_server):
    assert h.urllib_http(local_server + "/ok", {})[:2] == (200, {"a": 1})
    assert h.urllib_http(local_server + "/refused", {})[:2] == (400, {"detail": "date must be YYYY-MM-DD"})
    assert h.urllib_http(local_server + "/broken", {})[:2] == (500, None)


def test_a_picture_is_one_of_the_picture_types_within_the_cap(local_server):
    assert h.urllib_raw(local_server + "/huge", {}, limit=h.THUMB_MAX_BYTES + 1)[0] == 200  # v5.9: a whole picture's cap
    assert h.urllib_raw(local_server + "/thumb", {}) == (200, b"\xff\xd8\xff" + b"0" * 10, "image/jpeg")
    for path, status in (("/svg", 0), ("/huge", 0), ("/cut", 0), ("/none", 404), ("/broken", 500)):
        assert h.urllib_raw(local_server + path, {}) == (status, b"", "")
    assert h.urllib_raw("http://127.0.0.1:9/thumb", {}, timeout=0.5) == (0, b"", "")
