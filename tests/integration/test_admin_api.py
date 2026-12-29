"""v2.10 LUMI-256 — the admin API over two fixture instances, a fake container runner and fake servers; v2.11
LUMI-263 — configure: settings, secrets, history, sections, promote, the audit, the deploy-agent lock."""

from __future__ import annotations

import asyncio
import fcntl
import http.client
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from admin import containers as ct
from tests._admin_world import AUTH, BOX_ZONE, SECRETS, build_world

pytestmark = pytest.mark.usefixtures("roomy_admin_disk")  # the world's disk, never the host's (tests/conftest.py)


@pytest.fixture
def world(tmp_path):
    app, cfg, runner, servers, health = build_world(tmp_path)
    return TestClient(app), runner, servers, health


def test_the_overview_shows_prod_and_dev_side_by_side(world):
    client, *_ = world
    data = client.get("/api/overview", headers=AUTH).json()
    by = {i["name"]: i for i in data["instances"]}
    assert set(by) == {"prod", "dev"}
    dev = by["dev"]
    assert dev["up"] is True and dev["version"] == "2.10.0"
    assert dev["state"]["model"] == "gemini-3.1-pro-preview" and dev["state"]["session_turns"] == 4
    assert "extra_field_never_forwarded" not in dev["state"]  # only the fields the panel shows
    assert dev["mood_today"] == {"present": True, "complete": True, "theme": "calm"}
    assert dev["turns_today"] == 2 and dev["today"]["calls"] == 3 and dev["today"]["cost"] > 0
    assert dev["latency"]["turn_median_ms"] is not None and dev["errors"]["errors_24h"] == 1
    assert dev["services"] == {"server": "running", "telegram-inbound": "running", "telegram-outbound": "running"}
    assert "box" in data


def test_v5_1_the_overview_answers_what_the_shells_cards_draw(world):
    client, runner, servers, health = world
    before = client.get("/api/overview", headers=AUTH).json()
    assert all(i["checks"] == [] for i in before["instances"])  # no health run yet → no checks, not an error
    assert before["alerts"]["on"] is False and "failing" not in before["alerts"]  # v5.3: /api/alerts has the firing
    health.run_once()
    servers.down.add("dev")
    runner.act("dev", "server", "stop")
    health.run_once()
    data = client.get("/api/overview", headers=AUTH).json()
    by = {i["name"]: i for i in data["instances"]}
    assert by["prod"]["port"] == 8765 and by["dev"]["port"] == 8766
    names = [c["name"] for c in by["dev"]["checks"]]
    assert names[:2] == ["server", "state"]
    assert all(set(c) == {"name", "status", "detail"} for c in by["dev"]["checks"])  # the history stays in /api/health
    assert {c["name"]: c["status"] for c in by["dev"]["checks"]}["server"] == "red"
    assert by["dev"]["up"] is False and by["dev"]["services"]["server"] == "stopped"
    assert set(data["alerts"]) == {"on", "why", "instances"}  # no last_sent, no token; v5.3: no failing list


def test_health_turns_red_when_a_server_stops_and_green_after(world):
    client, runner, servers, health = world
    health.run_once()
    servers.down.add("dev")
    runner.act("dev", "server", "stop")
    health.run_once()
    dev = {c["name"]: c for c in client.get("/api/health", headers=AUTH).json()["instances"]["dev"]}
    assert dev["server"]["status"] == "red" and dev["state"]["status"] == "red"
    servers.down.clear()
    runner.act("dev", "server", "start")
    health.run_once()
    dev = {c["name"]: c for c in client.get("/api/health", headers=AUTH).json()["instances"]["dev"]}
    assert dev["server"]["status"] == "green"
    assert [s for _, s in dev["server"]["history"]] == ["green", "red", "green"]


def test_a_stopped_dev_container_is_seen_and_started(world):
    client, runner, *_ = world
    runner.act("dev", "telegram-inbound", "stop")
    assert client.get("/api/services", headers=AUTH).json()["dev"]["telegram-inbound"]["state"] == "stopped"
    r = client.post("/api/services/dev/telegram-inbound/start", headers=AUTH, json={})
    assert r.status_code == 200 and r.json()["result"] == "done"
    assert client.get("/api/services", headers=AUTH).json()["dev"]["telegram-inbound"]["state"] == "running"


def test_a_prod_restart_needs_the_typed_confirmation(world):
    client, runner, *_ = world
    r = client.post("/api/services/prod/server/restart", headers=AUTH, json={})
    assert r.status_code == 409 and "type 'prod'" in r.json()["detail"]
    assert client.post("/api/services/prod/server/restart", headers=AUTH, json={"confirm": "yes"}).status_code == 409
    assert ("prod", "server", "restart") not in runner.calls
    r = client.post("/api/services/prod/server/restart", headers=AUTH, json={"confirm": "prod"})
    assert r.status_code == 200 and ("prod", "server", "restart") in runner.calls


@pytest.mark.parametrize("path, status", [
    ("/api/services/staging/server/restart", 404),
    ("/api/services/dev/store/restart", 409),
    ("/api/services/dev/server/kill", 409),
])
def test_unknown_targets_are_refused(world, path, status):
    client, runner, *_ = world
    assert client.post(path, headers=AUTH, json={}).status_code == status
    assert runner.calls == []


def test_usage_and_logs(world):
    client, *_ = world
    u = client.get("/api/usage?instance=prod&days=7", headers=AUTH).json()
    assert u["total"]["calls"] == 3 and u["per_kind"]["reply"]["calls"] == 2
    assert client.get("/api/usage?instance=nope", headers=AUTH).status_code == 404
    lines = client.get("/api/logs?instance=dev&source=lumi&level=ERROR", headers=AUTH).json()["lines"]
    assert [x["message"] for x in lines] == ["inbox turn failed"]
    out = client.get("/api/logs?instance=prod&source=telegram-outbound", headers=AUTH).json()["lines"]
    assert out[0]["message"] == "outbound up"
    cont = client.get("/api/logs?instance=dev&source=container:server", headers=AUTH).json()["lines"]
    assert cont[0]["message"] == "serving on 0.0.0.0:8766" and "•••" in cont[1]["message"]
    assert client.get("/api/logs?instance=dev&source=../x", headers=AUTH).status_code == 404
    assert client.get("/api/logs?instance=dev&source=container:db", headers=AUTH).status_code == 404


def test_the_page_and_healthz_are_open(world):
    client, *_ = world
    assert client.get("/healthz").json() == {"ok": True}
    page = client.get("/")
    assert page.status_code == 200 and "Lumi admin" in page.text
    assert client.get("/static/app.js").status_code == 200


# --- v2.11 LUMI-263: configure ---------------------------------------------------------------------------------------

NEW_TOKEN = "tok-DEV-ROTATED-SECRET-9876"


def _audit(client, **params):
    return client.get("/api/audit", headers=AUTH, params=params).json()["entries"]


def _file(tmp_path, instance, name="settings.yaml"):
    return (tmp_path / instance / name).read_text(encoding="utf-8")


@pytest.fixture
def conf(tmp_path):
    app, cfg, runner, servers, health = build_world(tmp_path)
    return TestClient(app), runner, cfg, tmp_path


def test_v5_4_a_panel_apply_then_an_outside_edit_are_two_entries_in_order_and_the_chain_holds(conf):
    """LUMI-358: the panel's apply is its own entry (never outside); an edit by hand after it is one outside entry
    with its diff; the chain verifies over both."""
    client, _runner, cfg, tmp_path = conf
    watchers = client.app.state.watchers
    watchers.run()  # the first run seeds
    pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": {"persona.think_show": "open"}}).json()
    r = client.post("/api/settings/dev/apply", headers=AUTH,
                    json={"changes": {"persona.think_show": "open"}, "hashes": pv["hashes"]})
    assert r.status_code == 200, r.text
    watchers.run()
    path = tmp_path / "dev" / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("think_show: open", "think_show: debug"), encoding="utf-8")
    watchers.run()
    watchers.run()
    got = list(reversed(client.get("/api/audit", headers=AUTH).json()["entries"]))
    assert [(e["source"], e["action"], e["instance"], e["changes"]) for e in got] == [
        ("panel", "settings", "dev", {"persona.think_show": [None, "open"]}),
        ("outside", "settings changed", "dev", {"persona.think_show": ["open", "debug"]})]
    verify = client.post("/api/audit/verify", headers=AUTH).json()
    assert verify["ok"] is True and verify["entries"] == 2 and verify["broken"] is None


def test_v5_4_review_1_the_audit_s_time_filter_reaches_past_the_log_explorer_s_ten_days(conf):
    """Code review #1: "30 days" answers 30 days (an entry 20 days old included), a past ``to`` answers nothing after
    it, a naive time reads in the panel's zone, from after to is refused — never clamped to the log keep."""
    from tests._admin_world import NOW

    client, _runner, _cfg, _tmp = conf
    audit = client.app.state.audit
    for days in (40, 20, 2):
        audit.record("settings", "dev", f"{days} days ago", ts=(NOW - timedelta(days=days)).isoformat(timespec="seconds"))

    def targets(**q: str) -> list[str]:
        r = client.get("/api/audit", headers=AUTH, params=q)
        assert r.status_code == 200, r.text
        return [e["target"] for e in r.json()["entries"]]

    assert targets(**{"from": (NOW - timedelta(days=30)).isoformat()}) == ["2 days ago", "20 days ago"]
    assert targets(to=(NOW - timedelta(days=15)).isoformat()) == ["20 days ago", "40 days ago"]
    assert targets(**{"from": (NOW - timedelta(days=45)).isoformat(), "to": (NOW - timedelta(days=30)).isoformat()}) \
        == ["40 days ago"]
    assert targets(**{"from": (NOW - timedelta(days=21)).replace(tzinfo=None).isoformat()}) == ["2 days ago",
                                                                                               "20 days ago"]
    csv_text = client.get("/api/audit.csv", headers=AUTH,
                          params={"from": (NOW - timedelta(days=30)).isoformat()}).text
    assert "20 days ago" in csv_text and "40 days ago" not in csv_text
    bad = client.get("/api/audit", headers=AUTH, params={"from": NOW.isoformat(),
                                                         "to": (NOW - timedelta(days=1)).isoformat()})
    assert bad.status_code == 422 and client.get("/api/audit?from=yesterday", headers=AUTH).status_code == 422


def test_v5_4_a_key_changed_outside_is_marked_in_settings_until_the_panel_writes_it_and_the_overview_lists_both(conf):
    """LUMI-360: an edit by hand marks its key in the settings answer (its time); the Overview's feed lists it and the
    panel's write; the panel writing that key again takes the mark away. The audit's filters take several sources."""
    client, _runner, _cfg, tmp_path = conf
    watchers = client.app.state.watchers
    watchers.run()  # the first run seeds

    def apply(value: str) -> None:
        changes = {"persona.think_show": value}
        pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": changes}).json()
        r = client.post("/api/settings/dev/apply", headers=AUTH, json={"changes": changes, "hashes": pv["hashes"]})
        assert r.status_code == 200, r.text

    apply("open")
    watchers.run()
    assert client.get("/api/settings/dev", headers=AUTH).json()["outside"] == {}
    path = tmp_path / "dev" / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("think_show: open", "think_show: debug"), encoding="utf-8")
    watchers.run()
    outside = client.get("/api/settings/dev", headers=AUTH).json()["outside"]
    assert list(outside) == ["persona.think_show"] and outside["persona.think_show"].startswith("2026-")
    assert client.get("/api/settings/prod", headers=AUTH).json()["outside"] == {}  # per instance
    rows = [r for r in client.get("/api/events?hours=24", headers=AUTH).json()["events"] if r["kind"] == "change"]
    assert [(r["source"], r["keys"]) for r in rows] == [("outside", ["persona.think_show"]),
                                                        ("panel", ["persona.think_show"])]
    apply("open")
    watchers.run()
    assert client.get("/api/settings/dev", headers=AUTH).json()["outside"] == {}  # the panel wrote it since
    pick = client.get("/api/audit?source=outside,agent", headers=AUTH).json()["entries"]
    assert [e["source"] for e in pick] == ["outside"]
    assert client.get("/api/audit?source=outside,nope", headers=AUTH).status_code == 422
    assert client.get("/api/audit?result=refused,maybe", headers=AUTH).status_code == 422


def test_a_dev_setting_is_previewed_applied_with_its_restart_and_rolled_back(conf):
    client, runner, cfg, tmp_path = conf
    view = client.get("/api/settings/dev", headers=AUTH).json()
    assert view["deploy_busy"] is False and view["instance"] == "dev"
    prev = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": {"persona.think_show": "open"}})
    pv = prev.json()
    assert pv["ok"] and pv["changes"] == {"persona.think_show": [None, "open"]} and "+  think_show: open" in pv["diff"]
    assert "think_show" not in _file(tmp_path, "dev")  # a preview writes nothing
    r = client.post("/api/settings/dev/apply", headers=AUTH,
                    json={"changes": {"persona.think_show": "open"}, "hashes": pv["hashes"]})
    assert r.status_code == 200, r.text
    assert r.json()["restarted"] == {s: "restarted" for s in ("server", "telegram-inbound", "telegram-outbound")}
    assert [c for c in runner.calls if c[0] == "dev"] == [("dev", s, "restart")
                                                           for s in ("server", "telegram-inbound", "telegram-outbound")]
    assert "think_show: open" in _file(tmp_path, "dev")
    [entry] = client.get("/api/history/dev", headers=AUTH).json()["entries"]
    back = client.post(f"/api/history/dev/{entry['ts']}/rollback", headers=AUTH, json={})
    assert back.status_code == 200 and "think_show" not in _file(tmp_path, "dev")
    assert [(a["action"], a["result"]) for a in _audit(client)] == [("rollback", "done"), ("settings", "done")]


def test_review_1_a_rollback_is_previewed_and_a_stale_one_refused(conf):
    client, runner, cfg, tmp_path = conf
    for change in ({"memory.window": "30"}, {"persona.think_show": "open"}):
        pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": change}).json()
        assert client.post("/api/settings/dev/apply", headers=AUTH,
                           json={"changes": change, "hashes": pv["hashes"]}).status_code == 200
    newer, older = client.get("/api/history/dev", headers=AUTH).json()["entries"]
    pv = client.post(f"/api/history/dev/{older['ts']}/preview", headers=AUTH).json()
    assert pv["ok"] and pv["changes"] == {"memory.window": [30, None], "persona.think_show": ["open", None]}
    assert newer["ts"] in pv["notes"][0] and "-  think_show: open" in pv["diff"]
    assert client.post("/api/history/dev/20990101-000000Z/preview", headers=AUTH).status_code == 404
    before = _file(tmp_path, "dev")
    pv2 = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": {"memory.window": "31"}}).json()
    client.post("/api/settings/dev/apply", headers=AUTH, json={"changes": {"memory.window": "31"},
                                                               "hashes": pv2["hashes"]})  # a change in between
    after = _file(tmp_path, "dev")
    r = client.post(f"/api/history/dev/{older['ts']}/rollback", headers=AUTH, json={"hashes": pv["hashes"]})
    assert r.status_code == 409 and "changed since this preview" in r.json()["detail"]
    assert _file(tmp_path, "dev") == after != before
    fresh = client.post(f"/api/history/dev/{older['ts']}/preview", headers=AUTH).json()
    r = client.post(f"/api/history/dev/{older['ts']}/rollback", headers=AUTH, json={"hashes": fresh["hashes"]})
    assert r.status_code == 200 and "window" not in _file(tmp_path, "dev") and "think_show" not in _file(tmp_path, "dev")


def test_a_stale_preview_and_an_invalid_value_are_refused_and_audited(conf):
    client, runner, cfg, tmp_path = conf
    before = _file(tmp_path, "dev")
    r = client.post("/api/settings/dev/apply", headers=AUTH, json={"changes": {"memory.window": "30"}, "hashes": {}})
    assert r.status_code == 409 and "changed since this preview" in r.json()["detail"]
    pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": {"memory.window": "0"}}).json()
    assert not pv["ok"] and "memory.window" in pv["problems"][0]
    r = client.post("/api/settings/dev/apply", headers=AUTH, json={"changes": {"memory.window": "0"},
                                                                  "hashes": pv["hashes"]})
    assert r.status_code == 409 and _file(tmp_path, "dev") == before and runner.calls == []
    assert [a["result"].split(":")[0] for a in _audit(client)] == ["refused", "refused"]


def test_prod_needs_the_confirmation_then_applies(conf):
    client, runner, cfg, tmp_path = conf
    before = _file(tmp_path, "prod")
    pv = client.post("/api/settings/prod/preview", headers=AUTH, json={"changes": {"memory.window": "30"}}).json()
    body = {"changes": {"memory.window": "30"}, "hashes": pv["hashes"]}
    for confirm in (None, "yes"):
        r = client.post("/api/settings/prod/apply", headers=AUTH, json=body | {"confirm": confirm})
        assert r.status_code == 409 and "type 'prod'" in r.json()["detail"]
    assert _file(tmp_path, "prod") == before and runner.calls == []
    r = client.post("/api/settings/prod/apply", headers=AUTH, json=body | {"confirm": "prod"})
    assert r.status_code == 200 and "window: 30" in _file(tmp_path, "prod")
    assert ("prod", "server", "restart") in runner.calls
    assert _audit(client, instance="prod")[0]["changes"] == {"memory.window": [None, 30]}


def test_a_stopped_service_is_not_started_by_an_apply(conf):
    client, runner, cfg, tmp_path = conf
    runner.act("dev", "telegram-inbound", "stop")
    pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": {"memory.window": "30"}}).json()
    r = client.post("/api/settings/dev/apply", headers=AUTH, json={"changes": {"memory.window": "30"},
                                                                  "hashes": pv["hashes"]})
    assert r.json()["restarted"]["telegram-inbound"].startswith("not running")
    assert runner.state[("dev", "telegram-inbound")] == "stopped"


def test_review_2_a_docker_error_after_the_write_is_reported_and_audited(conf, monkeypatch):
    client, runner, cfg, tmp_path = conf
    real_act = runner.act

    def flaky(instance, service, action, confirm=None):
        if service == "telegram-inbound":
            raise http.client.BadStatusLine("")  # not an OSError: it escaped before, after the files were written
        return real_act(instance, service, action, confirm)

    monkeypatch.setattr(runner, "act", flaky)
    pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": {"memory.window": "30"}}).json()
    r = client.post("/api/settings/dev/apply", headers=AUTH, json={"changes": {"memory.window": "30"},
                                                                  "hashes": pv["hashes"]})
    assert r.status_code == 200 and "window: 30" in _file(tmp_path, "dev")
    assert r.json()["restarted"]["telegram-inbound"].startswith("failed")
    assert r.json()["restarted"]["server"] == "restarted"
    [line] = _audit(client)
    assert line["result"].startswith("done; restart") and "telegram-inbound" in line["result"]
    assert line["changes"] == {"memory.window": [None, 30]}
    r = client.post("/api/services/dev/telegram-inbound/restart", headers=AUTH, json={})
    assert r.status_code == 502 and _audit(client)[0]["result"].startswith("failed: docker")

    monkeypatch.setattr(runner, "list", lambda instance: {s: {"state": "unknown"} for s in ct.SERVICES})
    pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": {"memory.window": "31"}}).json()
    r = client.post("/api/settings/dev/apply", headers=AUTH, json={"changes": {"memory.window": "31"},
                                                                  "hashes": pv["hashes"]})
    assert all(x.startswith("failed: Docker can't say") for x in r.json()["restarted"].values())
    assert _audit(client)[0]["result"].startswith("done; restart")


def test_a_secret_is_rotated_and_never_echoed(conf):
    client, runner, cfg, tmp_path = conf
    r = client.post("/api/secrets/dev", headers=AUTH, json={"key": "server.token", "value": NEW_TOKEN})
    assert r.status_code == 200 and NEW_TOKEN not in r.text
    assert r.json()["secret"] == {"key": "server.token", "set": True, "last4": "9876"}
    assert any("client" in n for n in r.json()["notes"])
    assert NEW_TOKEN in _file(tmp_path, "dev", "secrets.yaml")
    token = next(s for g in client.get("/api/settings/dev", headers=AUTH).json()["groups"] for s in g["settings"]
                 if s["key"] == "server.token")
    assert token["last4"] == "9876" and "value" not in token
    r = client.post("/api/secrets/dev", headers=AUTH, json={"key": "providers.anthropic_api_key", "clear": True})
    assert r.status_code == 200 and r.json()["secret"]["set"] is False
    assert client.post("/api/secrets/dev", headers=AUTH, json={"key": "server.token"}).status_code == 422
    assert client.post("/api/secrets/prod", headers=AUTH, json={"key": "server.token",
                                                                "value": NEW_TOKEN}).status_code == 409
    audit = (cfg.home / "audit.jsonl").read_text(encoding="utf-8")
    assert NEW_TOKEN not in audit and SECRETS["dev"]["server.token"] not in audit and '"(secret)"' in audit


def test_a_section_edit_and_a_promote(conf):
    client, runner, cfg, tmp_path = conf
    sec = client.get("/api/sections/dev/schedule", headers=AUTH).json()
    assert sec["text"] == "" and any(r["name"] == "morning-brief" for r in sec["merged"])
    text = "- name: morning-brief\n  enabled: false\n"
    pv = client.post("/api/sections/dev/schedule/preview", headers=AUTH, json={"text": text}).json()
    assert pv["ok"] and pv["changes"] == {"schedule": "(section edited)"}
    r = client.post("/api/sections/dev/schedule/apply", headers=AUTH, json={"text": text, "hashes": pv["hashes"]})
    assert r.status_code == 200
    merged = client.get("/api/sections/dev/schedule", headers=AUTH).json()["merged"]
    assert next(r for r in merged if r["name"] == "morning-brief")["enabled"] is False
    assert client.get("/api/sections/dev/crontab", headers=AUTH).status_code == 404
    bad = client.post("/api/sections/dev/schedule/preview", headers=AUTH, json={"text": "- name: x\n  at: 19:00\n"})
    assert not bad.json()["ok"]

    diffs = {d["key"] for d in client.get("/api/promote", headers=AUTH).json()["differences"]}
    assert "schedule" in diffs and "instance.env" not in diffs
    pv = client.post("/api/promote/preview", headers=AUTH, json={"keys": ["schedule"]}).json()
    assert pv["ok"] and pv["changes"] == {"schedule": "(section edited)"}
    body = {"keys": ["schedule"], "hashes": pv["hashes"]}
    assert client.post("/api/promote/apply", headers=AUTH, json=body).status_code == 409  # no confirmation
    r = client.post("/api/promote/apply", headers=AUTH, json=body | {"confirm": "prod"})
    assert r.status_code == 200 and "morning-brief" in _file(tmp_path, "prod")
    refused = client.post("/api/promote/preview", headers=AUTH, json={"keys": ["server.token"]}).json()
    assert not refused["ok"] and "never promoted" in refused["problems"][0]
    assert [a["action"] for a in _audit(client)][:3] == ["promote", "promote", "section"]


def test_every_action_is_refused_while_the_deploy_agent_holds_its_lock(conf):
    client, runner, cfg, tmp_path = conf
    pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": {"memory.window": "30"}}).json()
    before = _file(tmp_path, "dev")
    with open(cfg.agent_lock, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)  # the agent mid-deploy
        assert client.get("/api/alerts", headers=AUTH).json()["deploy_busy"] is True
        r = client.post("/api/settings/dev/apply", headers=AUTH, json={"changes": {"memory.window": "30"},
                                                                      "hashes": pv["hashes"]})
        assert r.status_code == 409 and "deploy step is running" in r.json()["detail"]
        r = client.post("/api/services/dev/server/restart", headers=AUTH, json={})
        assert r.status_code == 409 and "deploy step is running" in r.json()["detail"]
    assert _file(tmp_path, "dev") == before and runner.calls == []
    assert [a["result"].split(":")[0] for a in _audit(client)] == ["refused", "refused"]
    assert client.post("/api/services/dev/server/restart", headers=AUTH, json={}).status_code == 200
    assert _audit(client)[0] == _audit(client)[0] | {"action": "restart", "target": "server", "result": "done"}


def test_the_alerts_status_says_why_they_are_off(conf):
    client, *_ = conf
    status = client.get("/api/alerts", headers=AUTH).json()
    assert status["on"] is False and "chat_id" in status["why"]


# --- v5.1 (LUMI-342): the agent's usage and tools ----------------------------------------------------------------


def test_v5_1_the_agents_and_their_usage_and_tools(world):
    client, *_ = world
    assert client.get("/api/agents", headers=AUTH).json() == {
        "agents": [{"id": "lili", "name": "Lili", "instances": ["prod", "dev"]}]}
    usage = client.get("/api/agents/lili/usage?range=7d", headers=AUTH).json()
    assert usage["instances"] == ["prod", "dev"] and set(usage["by_instance"]) == {"prod", "dev"}
    assert usage["total"] > 0 and usage["turns"] == 4  # two owner replies today on each instance (the fixture)
    keyed = {p["provider"]: p["keyed"] for p in usage["providers"]}
    assert keyed == {"google": True}  # prod has a Gemini key; the fixture's calls are all Gemini
    assert client.get("/api/agents/lili/tools?range=30d", headers=AUTH).json()["tools"] == []
    one = client.get("/api/agents/lili/prod/usage?range=month", headers=AUTH).json()
    assert one["instances"] == ["prod"] and one["month"]["elapsed"] == 10
    csv = client.get("/api/agents/lili/usage.csv?range=7d", headers=AUTH)
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert csv.text.splitlines()[0].startswith("day,instance,provider")


@pytest.mark.parametrize("path, status", [
    ("/api/agents/ada/usage", 404), ("/api/agents/lili/staging/usage", 404), ("/api/agents/lili/usage?range=week", 422),
])
def test_v5_1_an_unknown_agent_instance_or_range_is_refused(world, path, status):
    client, *_ = world
    assert client.get(path, headers=AUTH).status_code == status


def test_v5_1_an_instance_outside_the_agent_is_a_404(tmp_path):
    from dataclasses import replace

    from admin.app import create_app
    from admin.registry import Agent

    app, cfg, runner, servers, health = build_world(tmp_path)
    cfg = replace(cfg, agents=(Agent("lili", "Lili", ("prod",)),))
    client = TestClient(create_app(cfg, runner, health, http=servers, background=False))
    assert client.get("/api/agents/lili/prod/tools", headers=AUTH).status_code == 200
    assert client.get("/api/agents/lili/dev/tools", headers=AUTH).status_code == 404


def test_v5_1_the_v2_10_usage_route_still_answers(world):
    client, *_ = world
    assert client.get("/api/usage?instance=prod", headers=AUTH).json()["turns_today"] == 2


def test_v5_2_a_stopped_dev_server_is_one_incident_and_each_health_range_answers(world):
    from datetime import timedelta

    from tests._admin_world import NOW

    client, runner, servers, health = world
    t = [NOW]
    health.clock = lambda: t[0]

    def run(n: int = 1) -> None:
        for _ in range(n):
            health.run_once()
            t[0] += timedelta(minutes=1)

    run()
    servers.down.add("dev")
    runner.act("dev", "server", "stop")
    run(7)
    servers.down.clear()
    runner.act("dev", "server", "start")
    run(6)
    listing = client.get("/api/incidents?instance=dev", headers=AUTH).json()
    [inc] = listing["incidents"]
    assert inc["duration_s"] == 7 * 60 and inc["checks"][0] == "server" and inc["ongoing"] is False
    assert client.get("/api/incidents?instance=prod&range=90d", headers=AUTH).json()["incidents"] == []
    one = client.get(f"/api/incidents/{inc['id']}", headers=AUTH).json()
    assert one["spans"]["server"][0][2] == "red" and one["first_detail"].startswith("down")
    for rng in ("24h", "7d", "30d"):
        data = client.get(f"/api/health?range={rng}", headers=AUTH).json()
        dev = {c["name"]: c for c in data["instances"]["dev"]}
        assert data["range"] == rng and len(dev["server"]["strip"]) == 48 and "red" in dev["server"]["strip"]
        assert dev["server"]["uptime"] == 0.5 and data["summary"]["dev"]["uptime"]["24h"] == 0.5
        assert data["summary"]["prod"]["uptime"]["24h"] == 1.0 and data["summary"]["dev"]["red"] == 0
    assert client.get("/api/health?range=1y", headers=AUTH).status_code == 422
    assert client.get("/api/incidents?range=7d", headers=AUTH).status_code == 422
    assert client.get("/api/incidents?instance=staging", headers=AUTH).status_code == 404
    assert client.get("/api/incidents/dev-nope", headers=AUTH).status_code == 404


def test_v5_2_an_oom_killed_server_is_one_incident_with_its_events_and_the_last_day_names_it(tmp_path):
    from datetime import datetime, timedelta

    from tests._admin_world import oom_incident_world

    client, _world, t = oom_incident_world(tmp_path)
    [inc] = client.get("/api/incidents?instance=dev", headers=AUTH).json()["incidents"]
    one = client.get(f"/api/incidents/{inc['id']}", headers=AUTH).json()
    die = [e for e in one["events"] if e.get("kind") == "container" and e["what"] == "die"]
    assert die and die[0]["oom"] is True and die[0]["exit_code"] == 137 and die[0]["service"] == "server"
    assert one["alerts"] == 1 and inc["ongoing"] is False

    feed = client.get("/api/events?hours=24", headers=AUTH)
    assert feed.status_code == 200 and not any(v in feed.text for s in SECRETS.values() for v in s.values())
    events = feed.json()["events"]
    stamps = [e["ts"] for e in events]
    assert [datetime.fromisoformat(s) for s in stamps] == sorted((datetime.fromisoformat(s) for s in stamps),
                                                                  reverse=True)  # the newest first
    kinds = {(e["kind"], e["what"]) for e in events}
    assert {("incident", "recovered"), ("container", "die"), ("container", "restart"), ("alert", "failing")} <= kinds
    assert all(e["instance"] == "dev" for e in events)
    [row] = [e for e in events if e["kind"] == "incident"]
    assert row["id"] == inc["id"] and row["checks"][0] == "server" and row["duration_s"] == inc["duration_s"]
    assert [e for e in events if e["what"] == "die"][0]["oom"] is True
    t[0] += timedelta(hours=30)
    assert client.get("/api/events?hours=24", headers=AUTH).json()["events"] == []  # a day later: nothing new
    assert client.get("/api/events?hours=0", headers=AUTH).status_code == 422
    assert client.get("/api/events?hours=169", headers=AUTH).status_code == 422


def test_v5_2_the_containers_and_the_box_over_the_fake_runner_with_stats(world):
    from tests._admin_world import docker_stats

    client, runner, _servers, _health = world
    samples = client.app.state.samples
    for cpu, system in ((1_000_000_000, 100_000_000_000), (1_600_000_000, 112_000_000_000)):
        runner.samples[("dev", "server")] = ct.reduce_stats(docker_stats(cpu, system))
        samples.run()
    data = client.get("/api/containers", headers=AUTH).json()
    assert [g["group"] for g in data["groups"]] == ["prod", "dev", "box"] and (data["running"], data["total"]) == (7, 7)
    dev = {c["service"]: c for c in data["groups"][1]["containers"]}
    assert set(dev) == set(ct.SERVICES) and dev["server"]["cpu"] == 20.0 and dev["server"]["mem"] == 150_000_000
    assert len(dev["server"]["spark"]["cpu"]) == 48 and dev["server"]["actions"] is True
    one = client.get("/api/containers/dev/server?range=7d", headers=AUTH).json()
    assert one["facts"]["restart_policy"] == "unless-stopped" and one["facts"]["oom_kills_30d"] == 0
    assert len(one["series"]["points"]) == 168
    assert set(one["series"]["points"][-1]) >= {"cpu", "mem", "limit", "rx", "tx", "rd", "wr"}
    assert client.get("/api/containers/box/admin", headers=AUTH).json()["actions"] is False
    for path in ("/api/containers/dev/nope", "/api/containers/staging/server", "/api/containers/box/server"):
        assert client.get(path, headers=AUTH).status_code == 404, path
    assert client.get("/api/containers/dev/server?range=30d", headers=AUTH).status_code == 422
    box = client.get("/api/box?range=24h", headers=AUTH).json()
    assert {"kernel", "cores", "running", "total", "load", "memory", "disks"} <= set(box["facts"])
    assert box["facts"]["running"] == 7 and len(box["series"]["points"]) == 96
    assert client.get("/api/box?range=1y", headers=AUTH).status_code == 422
    overview = client.get("/api/overview", headers=AUTH).json()["box"]
    assert overview["running"] == 7 and overview["total"] == 7 and overview["cores"] and "kernel" in overview
    runner.act("dev", "telegram-inbound", "stop")
    samples.run()
    assert client.get("/api/overview", headers=AUTH).json()["box"]["running"] == 6


def test_v5_2_the_probe_writes_its_row_and_its_audit_and_never_the_token(world):
    import json

    client, _runner, servers, health = world
    health.run_once()
    r = client.post("/api/health/dev/probe", headers=AUTH)
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and body["model"] == "gemini-3.1-pro-preview"
    assert body["ms"] == 4100 and body["answer"] == "Так, я тут." and body["error"] is None
    assert SECRETS["dev"]["server.token"] not in r.text and servers.posts == ["http://192.168.1.197:8766/v1/probe"]
    home = health.history_path.parent
    rows = [json.loads(line) for line in (home / "health.jsonl").read_text().splitlines()]
    probes = [row for row in rows if "probe" in row]
    assert probes == [{"ts": body["ts"], "instance": "dev",
                       "probe": {"ok": True, "model": "gemini-3.1-pro-preview", "ms": 4100, "error": None}}]
    audit = [json.loads(line) for line in (home / "audit.jsonl").read_text().splitlines()]
    assert (audit[-1]["action"], audit[-1]["instance"], audit[-1]["target"], audit[-1]["result"]) == \
        ("probe", "dev", "model", "done")
    servers.probe_fails.add("dev")
    failed = client.post("/api/health/dev/probe", headers=AUTH).json()
    assert failed["ok"] is False and failed["error"] == "LLMError"
    snap = client.get("/api/health", headers=AUTH).json()
    assert snap["probes"]["dev"]["ok"] is False and snap["probes"]["prod"] is None
    assert all(c["threshold"] for checks in snap["instances"].values() for c in checks)
    assert [c["name"] for c in snap["instances"]["dev"]][-5:] == ["deploy", "archive", "drift", "room", "voice"]
    servers.down.add("prod")
    assert client.post("/api/health/prod/probe", headers=AUTH).json()["error"] == "unreachable"
    assert client.post("/api/health/staging/probe", headers=AUTH).status_code == 404


# --- v5.3 (LUMI-352): the log explorer ------------------------------------------------------------------------------


def _dev_error_with_traceback(tmp_path_dev_data, runner):
    """An ERROR on dev with its traceback, in her log and in her server container's log."""
    with (tmp_path_dev_data / "lumi.log").open("a", encoding="utf-8") as fh:
        fh.write("2026-11-10 14:50:00,001 ERROR lumi.brain: the kettle tool broke\n"
                 "Traceback (most recent call last):\n  File \"tools.py\", line 7, in run\nKeyError: 'kettle'\n")
    runner.log_lines[("dev", "server")] += [
        "2026-11-10T12:50:00.5Z 2026-11-10 14:50:00 ERROR lumi.brain: the kettle tool broke",
        "2026-11-10T12:50:00.6Z Traceback (most recent call last):",
        "2026-11-10T12:50:00.7Z KeyError: 'kettle'"]


def test_v5_3_a_word_from_an_error_on_dev_is_found_across_both_instances_sources(world, tmp_path):
    client, runner, *_ = world
    _dev_error_with_traceback(tmp_path / "dev" / "data", runner)
    every = ",".join(f"{i}-{s}" for i in ("prod", "dev") for s in ("lumi", "mood", "tg-in", "tg-out", "ctr"))
    data = client.get(f"/api/logs?src={every},box-panel,box-deploy&range=24h&q=kettle", headers=AUTH).json()
    found = [r for r in data["rows"] if r.get("match")]
    assert [(r["src"], r["service"]) for r in found] == [("dev-lumi", None), ("dev-ctr", "server")]
    assert all(r["traceback"][-1] == "KeyError: 'kettle'" for r in found)
    assert data["matches"] == 2 and data["more"] is False and data["notes"]["prod-tg-in"] == "not there"
    regex = client.get("/api/logs?src=dev-lumi&range=24h&q=kett?le%5Cs%2Btool&regex=true", headers=AUTH).json()
    assert regex["matches"] == 1
    refused = client.get("/api/logs?src=dev-lumi&q=(a%2B)%2B&regex=true", headers=AUTH)
    assert refused.status_code == 422 and "repeated group" in refused.json()["detail"]
    assert client.get("/api/logs?src=dev-lumi,nope", headers=AUTH).status_code == 422
    assert client.get("/api/logs?src=dev-lumi&range=2d", headers=AUTH).status_code == 422


def test_v5_3_the_merged_view_the_box_and_a_deep_link(world):
    client, *_ = world
    data = client.get("/api/logs?src=box-panel,box-deploy,dev-ctr&range=24h", headers=AUTH).json()
    assert [(r["src"], r["message"].split(" ")[0]) for r in data["rows"]] == [
        ("box-deploy", "dev:"), ("box-deploy", "prod:"), ("box-panel", "Lumi"), ("dev-ctr", "serving"),
        ("dev-ctr", "oops")]
    assert data["rows"][-1]["message"] == "oops •••" and data["rows"][-1]["service"] == "server"
    at = client.get("/api/logs?src=dev-lumi,box-deploy&at=2026-11-10T14:30:10", headers=AUTH).json()
    assert [r["message"] for r in at["rows"] if r["at"]] == ["dev: sha-abc1234 is live — the smoke is green"]
    sources = client.get("/api/logs/sources", headers=AUTH).json()["groups"]
    assert [s["id"] for s in sources[2]["sources"]] == ["box-panel", "box-deploy"]
    assert next(s for s in sources[1]["sources"] if s["id"] == "dev-lumi")["present"] is True


def test_v5_3_the_download_is_the_filtered_lines(world, tmp_path):
    client, runner, *_ = world
    _dev_error_with_traceback(tmp_path / "dev" / "data", runner)
    r = client.get("/api/logs.txt?src=dev-lumi&range=24h&level=ERROR", headers=AUTH)
    assert r.status_code == 200 and r.headers["content-disposition"].startswith('attachment; filename="lumi-logs-')
    assert r.text.splitlines() == ["2026-11-10 14:00:00 ERROR dev-lumi lumi.brain: inbox turn failed",
                                   "2026-11-10 14:50:00 ERROR dev-lumi lumi.brain: the kettle tool broke",
                                   "    Traceback (most recent call last):", '      File "tools.py", line 7, in run',
                                   "    KeyError: 'kettle'"]


def test_v5_3_the_live_tail_sends_a_line_written_after_it_opened(world, tmp_path, monkeypatch):
    from admin import logs as lg

    client, *_ = world
    log, poll, wrote = tmp_path / "dev" / "data" / "lumi.log", lg.Follower.poll, []

    def written_first(self, **kw):  # the stream is open and hasn't read yet: no pause to get wrong on a busy computer
        if not wrote:
            wrote.append(True)
            with log.open("a", encoding="utf-8") as fh:
                fh.write(f"2026-11-10 15:00:05 ERROR lumi.brain: a fresh kettle {SECRETS['dev']['server.token']}\n")
                fh.write("2026-11-10 15:00:06 INFO lumi.brain: quiet\n")
        return poll(self, **kw)

    monkeypatch.setattr(lg.Follower, "poll", written_first)
    r = client.get("/api/logs/stream?src=dev-lumi&level=ERROR", headers=AUTH)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = [line for line in r.text.splitlines() if line.startswith("data: ")]
    import json as _json

    rows = [row for e in events for row in _json.loads(e[len("data: "):])["rows"]]
    assert [x["message"] for x in rows] == ["a fresh kettle •••"]


def test_v5_3_a_fifth_live_tail_is_refused(world):
    client, *_ = world
    client.app.state.log_streams["open"] = 4  # four tails open
    r = client.get("/api/logs/stream?src=dev-lumi", headers=AUTH)
    assert r.status_code == 429
    client.app.state.log_streams["open"] = 3
    assert client.get("/api/logs/stream?src=dev-lumi", headers=AUTH).status_code == 200
    assert client.app.state.log_streams["open"] == 3  # the stream that ended gave its place back


# --- v5.5 LUMI-362: the models — running beside the settings, a switch saved as a plan or sent now ----------------


@pytest.fixture
def models_world(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", BOX_ZONE)  # the box's zone, as compose sets it: the schedule's minutes are its
    app, cfg, runner, servers, health = build_world(tmp_path)
    return TestClient(app), runner, servers, tmp_path


def _server_started(runner, when: datetime) -> None:
    """The fake runner's server container started at ``when`` (Docker's ``started_at``)."""
    listed = runner.list
    runner.list = lambda name: {s: d | ({"started_at": when.isoformat()} if s == "server" else {})
                                for s, d in listed(name).items()}


def _as_the_settings_say(tmp_path, instance: str) -> dict:
    """The instance's ``GET /v1/models`` when it runs what its settings say."""
    from admin import models as md

    conf, problem = md.settings_config(tmp_path / instance)
    assert problem is None
    return md.configured_roles(conf)


def test_v5_5_the_models_view_marks_a_runtime_switch_and_never_shows_a_key(models_world):
    from tests._admin_world import all_secret_values

    client, runner, servers, tmp_path = models_world
    running = _as_the_settings_say(tmp_path, "dev")
    running["profile"] = "gemini"  # a /model-set gemini on the instance, after its start
    for role in running["roles"]:
        if role["role"] == "reply":
            role["provider"], role["model"] = "gemini", "gemini-3.1-pro-preview"
    servers.models["dev"] = running
    _server_started(runner, datetime.now(UTC) + timedelta(hours=1))  # the settings file is older than the start
    r = client.get("/api/agents/lili/dev/models", headers=AUTH)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["reachable"] is True and out["profile"] == {"running": "gemini", "settings": None}
    by = {x["role"]: x for x in out["roles"]}
    assert len(by) == 12 and by["reply"]["differs"] is True and by["reply"]["why"] == "runtime"
    assert by["reply"]["running"]["model"] == "gemini-3.1-pro-preview"
    assert not any(x["differs"] for x in out["roles"] if x["role"] != "reply")
    assert out["keys"]["anthropic"]["set"] is True and out["keys"]["gemini"] == {"set": False, "env": "GEMINI_API_KEY"}
    assert not any(v in r.text for v in all_secret_values())
    assert any(u.endswith(":8766/v1/models") for u in servers.urls) and servers.posts == []  # a read, never a POST
    prod = client.get("/api/agents/lili/prod/models", headers=AUTH).json()  # its server has no /v1/models here
    assert prod["reachable"] is False and prod["error"] == "HTTP 404"
    assert {x["role"]: x for x in prod["roles"]}["reply"]["settings"]["model"]  # the settings side still shown


def test_v5_5_a_profile_saved_is_a_plan_with_its_history_audit_and_restart_and_waits_for_the_restart(models_world):
    client, runner, servers, tmp_path = models_world
    servers.models["dev"] = _as_the_settings_say(tmp_path, "dev")
    _server_started(runner, datetime.now(UTC) - timedelta(hours=1))  # the save below is newer than the start
    r = client.post("/api/agents/lili/dev/models/save", headers=AUTH, json={"profile": "anthropic"})
    assert r.status_code == 200, r.text
    assert r.json()["changes"] == {"model.profile": [None, "anthropic"]}
    assert "profile: anthropic" in _file(tmp_path, "dev")
    assert ("dev", "server", "restart") in runner.calls
    assert len(client.get("/api/history/dev", headers=AUTH).json()["entries"]) == 1
    [entry] = _audit(client, instance="dev")
    assert (entry["action"], entry["result"], entry["changes"]) == (
        "model save", "done", {"model.profile": [None, "anthropic"]})
    out = client.get("/api/agents/lili/dev/models", headers=AUTH).json()
    assert out["profile"] == {"running": None, "settings": "anthropic"}
    waiting = [x for x in out["roles"] if x["differs"]]
    assert waiting and {x["why"] for x in waiting} == {"saved"}  # waiting for the restart
    r = client.post("/api/agents/lili/dev/models/save", headers=AUTH,
                    json={"role": "think", "provider": "anthropic", "model": "claude-haiku-4-5-20251001"})
    assert r.status_code == 200, r.text
    assert "think: claude-haiku-4-5-20251001" in _file(tmp_path, "dev")  # a role saves its own key


def test_v5_5_a_save_on_prod_needs_prod_and_a_provider_without_a_key_is_refused(models_world):
    client, runner, servers, tmp_path = models_world
    before = {n: _file(tmp_path, n) for n in ("prod", "dev")}
    r = client.post("/api/agents/lili/prod/models/save", headers=AUTH, json={"profile": "gemini"})
    assert r.status_code == 409 and "type 'prod'" in r.json()["detail"]
    r = client.post("/api/agents/lili/dev/models/save", headers=AUTH, json={"profile": "gemini"})
    assert r.status_code == 409 and r.json()["detail"] == "no key — set GEMINI_API_KEY in Secrets"
    assert {n: _file(tmp_path, n) for n in ("prod", "dev")} == before and runner.calls == []
    assert [(a["action"], a["result"].split(":")[0]) for a in _audit(client)] == [("model save", "refused")] * 2
    r = client.post("/api/agents/lili/prod/models/save", headers=AUTH, json={"profile": "gemini", "confirm": "prod"})
    assert r.status_code == 200, r.text
    assert "profile: gemini" in _file(tmp_path, "prod") and ("prod", "server", "restart") in runner.calls


def test_v5_5_a_saves_preview_is_the_routes_own_plan_and_a_profile_takes_back_the_keys_that_would_win(models_world):
    """v5.5 review #1: the dialog's diff is the route's plan (``preview: true``): a profile's Save takes back the
    ``model.*`` keys the settings set (each would win over the profile — a mixed stack), and a reply on another
    provider than its tiers' is refused with the reason, before anything is written or audited."""
    client, runner, servers, tmp_path = models_world
    path = tmp_path / "dev" / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "model:\n  provider: anthropic\n  reply: claude-opus-4-8\n"
                    "  think: claude-haiku-4-5-20251001\n", encoding="utf-8")
    before = {n: _file(tmp_path, n) for n in ("prod", "dev")}
    url = "/api/agents/lili/{}/models/save"
    r = client.post(url.format("dev"), headers=AUTH, json={"profile": "anthropic", "preview": True})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["ok"] is True and plan["changes"] == {
        "model.profile": [None, "anthropic"], "model.provider": ["anthropic", None],
        "model.reply": ["claude-opus-4-8", None], "model.think": ["claude-haiku-4-5-20251001", None]}
    r = client.post(url.format("prod"), headers=AUTH,  # a preview on prod: read-only, no typed "prod" needed
                    json={"role": "reply", "provider": "gemini", "model": "gemini-2.5-pro", "preview": True})
    assert r.status_code == 409 and r.json()["detail"] == (
        "the reply runs on anthropic with think, mood and housekeeping — save a profile to move the stack to gemini")
    assert {n: _file(tmp_path, n) for n in ("prod", "dev")} == before and runner.calls == [] and _audit(client) == []
    r = client.post(url.format("dev"), headers=AUTH, json={"profile": "anthropic", "hashes": plan["hashes"]})
    assert r.status_code == 200, r.text
    text = _file(tmp_path, "dev")
    assert "profile: anthropic" in text and not any(k in text for k in ("provider:", "reply:", "think:"))
    assert ("dev", "server", "restart") in runner.calls


def test_v5_5_a_switch_now_is_the_instances_own_command_until_the_restart_and_audited(models_world):
    client, runner, servers, tmp_path = models_world
    before = _file(tmp_path, "dev")
    r = client.post("/api/agents/lili/dev/models/now", headers=AUTH, json={"profile": "anthropic"})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "line": "/model-set anthropic", "kind": "info",
                        "text": "switched by /model-set anthropic", "until": "the restart"}
    assert client.post("/api/agents/lili/dev/models/now", headers=AUTH,
                       json={"provider": "anthropic", "model": "claude-sonnet-5"}).status_code == 200
    assert client.post("/api/agents/lili/dev/models/now", headers=AUTH, json={"alias": "opus"}).status_code == 200
    assert servers.commands == [("dev", {"line": "/model-set anthropic"}),
                                ("dev", {"line": "/model anthropic:claude-sonnet-5"}), ("dev", {"line": "/model opus"})]
    assert _file(tmp_path, "dev") == before and runner.calls == []  # nothing saved, nothing restarted
    assert [(a["action"], a["target"], a["result"]) for a in reversed(_audit(client, instance="dev"))] == [
        ("model now", "profile anthropic", "done"), ("model now", "reply anthropic:claude-sonnet-5", "done"),
        ("model now", "reply opus", "done")]


def test_v5_5_a_switch_now_is_refused_for_another_role_on_prod_unconfirmed_keyless_or_while_a_turn_runs(models_world):
    client, runner, servers, tmp_path = models_world
    url = "/api/agents/lili/{}/models/now"
    r = client.post(url.format("dev"), headers=AUTH,
                    json={"role": "think", "provider": "anthropic", "model": "claude-haiku-4-5-20251001"})
    assert r.status_code == 422 and r.json()["detail"] == "only Save changes think — or switch the profile now"
    r = client.post(url.format("prod"), headers=AUTH, json={"profile": "gemini"})
    assert r.status_code == 409 and "type 'prod'" in r.json()["detail"]
    r = client.post(url.format("dev"), headers=AUTH, json={"profile": "gemini"})
    assert r.status_code == 422 and r.json()["detail"] == "no key — set GEMINI_API_KEY in Secrets"
    servers.busy.add("dev")
    r = client.post(url.format("dev"), headers=AUTH, json={"profile": "anthropic"})
    assert r.status_code == 409 and "busy" in r.json()["detail"]
    assert servers.commands == []
    assert [a["result"].split(":")[0] for a in _audit(client)] == ["refused"] * 4
    r = client.post(url.format("prod"), headers=AUTH, json={"profile": "gemini", "confirm": "prod"})
    assert r.status_code == 200 and servers.commands == [("prod", {"line": "/model-set gemini"})]


def test_v5_5_the_models_of_an_instance_outside_the_agent_are_a_404(tmp_path):
    from dataclasses import replace

    from admin.app import create_app
    from admin.registry import Agent

    app, cfg, runner, servers, health = build_world(tmp_path)
    cfg = replace(cfg, agents=(Agent("lili", "Lili", ("prod",)),))
    client = TestClient(create_app(cfg, runner, health, http=servers, post=servers.post, background=False))
    assert client.get("/api/agents/lili/prod/models", headers=AUTH).status_code == 200
    for method, path in (("get", ""), ("post", "/save"), ("post", "/now")):
        kw = {} if method == "get" else {"json": {"profile": "anthropic"}}
        r = getattr(client, method)(f"/api/agents/lili/dev/models{path}", headers=AUTH, **kw)
        assert r.status_code == 404, path
    assert servers.commands == [] and "profile" not in _file(tmp_path, "dev")


# --- v5.5 LUMI-363: the schedule — the rows, a row saved as a plan, reset, copied to prod, run once ----------------


def _form(client, instance: str, name: str, **change) -> dict:
    """A row of the Schedule view as its form sends it, with the owner's ``change``."""
    view = client.get(f"/api/agents/lili/{instance}/schedule", headers=AUTH).json()
    row = next(r for r in view["rows"] if r["name"] == name)
    form = {"name": name, "directive": row["directive"], "seeds": row["seeds"], "topic": row["topic"],
            "show": row["show"], "enabled": row["enabled"]} | row["form"]
    return form | change


def _merged(tmp_path, instance: str, name: str) -> dict:
    """The row ``name`` as the instance would run it: its settings' ``schedule:`` over the authored file."""
    from core import schedule as sc
    from core import settings as st
    from core.config import DEFAULT_SCHEDULE_PATH

    sections = st.parse_mapping(_file(tmp_path, instance), "settings.yaml") or {}
    return next(r for r in sc.merged_rows(DEFAULT_SCHEDULE_PATH, sections.get("schedule") or [])
                if r.get("name") == name)


def test_v5_5_the_schedule_joins_what_runs_now_and_the_firing_line(models_world):
    from tests._admin_world import all_secret_values

    client, _runner, servers, tmp_path = models_world
    servers.schedules["dev"] = {"now": "2026-11-10T15:00", "quiet_hours": [1, 8], "day_cap": 24, "fired_today": 2,
                                "entries": [{"name": "catchup", "last_fired": "2026-11-10T14:30",
                                             "next_due": "2026-11-10T17:30"}]}
    with open(tmp_path / "dev" / "data" / "lumi.log", "a", encoding="utf-8") as f:
        f.write("2026-11-10 14:30:20,000 INFO lumi.schedule: fired catchup → shown\n")
    r = client.get("/api/agents/lili/dev/schedule", headers=AUTH)
    assert r.status_code == 200
    view = r.json()
    assert view["served"] is True and view["reachable"] is True and view["quiet_hours"] == [1, 8]
    catchup = next(r for r in view["rows"] if r["name"] == "catchup")
    assert catchup["mark"] == "authored" and catchup["last_fired"] == "2026-11-10T14:30"
    assert catchup["outcome"] == {"at": "2026-11-10T14:30:20", "result": "shown"}
    assert catchup["next_due"] == "2026-11-10T17:30" and catchup["next"][0] == "2026-11-10T17:30"
    assert [s["key"] for s in view["settings"]] == ["scheduler.enabled", "thoughts.quiet_hours", "scheduler.day_cap",
                                                   "thoughts.spoken_ratio"]
    assert view["hashes"] == client.get("/api/settings/dev", headers=AUTH).json()["hashes"]
    assert not any(v in r.text for v in all_secret_values())
    assert servers.posts == []  # a read: GET /v1/schedule only
    prod = client.get("/api/agents/lili/prod/schedule", headers=AUTH).json()  # its scheduler not served here
    assert prod["served"] is False and prod["reachable"] is True and prod["rows"]


def test_v5_5_a_row_edited_in_the_form_is_a_plan_the_scheduler_runs_after_the_restart(models_world):
    client, _runner, _servers, tmp_path = models_world
    form = _form(client, "dev", "catchup", every="2h", between=["09:00", "22:00"])
    preview = client.post("/api/agents/lili/dev/schedule/preview", headers=AUTH, json={"row": form}).json()
    assert preview["ok"] is True and preview["words"] == "every 2 h between 09:00 and 22:00"
    assert len(preview["next"]) == 5 and preview["next"][0] == "2026-11-10T15:00"
    assert "+  every: 2h" in preview["diff"] and preview["changes"] == {"schedule": "(section edited)"}
    assert "schedule:" not in _file(tmp_path, "dev")  # a preview writes nothing
    r = client.post("/api/agents/lili/dev/schedule/save", headers=AUTH, json={"row": form, "preview": True})
    assert r.status_code == 200 and r.json()["diff"] == preview["diff"] and "schedule:" not in _file(tmp_path, "dev")
    r = client.post("/api/agents/lili/dev/schedule/save", headers=AUTH, json={"row": form})
    assert r.status_code == 200, r.text
    assert r.json()["changes"] == {"schedule": "(section edited)"}
    assert r.json()["restarted"]["server"] == "restarted"  # the scheduler reads its rows at the start
    merged = _merged(tmp_path, "dev", "catchup")
    assert merged["every"] == "2h" and merged["between"] == "09:00-22:00" and merged["topic"]  # the rest authored
    row = next(x for x in client.get("/api/agents/lili/dev/schedule", headers=AUTH).json()["rows"]
               if x["name"] == "catchup")
    assert row["mark"] == "changed here" and row["words"] == "every 2 h between 09:00 and 22:00"
    assert client.get("/api/history/dev", headers=AUTH).json()["entries"][0]["changes"] == {
        "schedule": "(section edited)"}
    entry = _audit(client)[0]
    assert (entry["action"], entry["instance"], entry["target"], entry["result"]) == (
        "schedule save", "dev", "catchup", "done")


def test_v5_5_the_preview_starts_from_the_last_firing_the_scheduler_will_start_from(models_world):
    """schedule.state is keyed by the row's directive, trigger, topic and seeds: a row whose trigger stays keeps its
    last firing after the save's restart; a changed trigger starts afresh — the preview says the same."""
    import json

    from admin import schedule as sd

    client, _runner, _servers, tmp_path = models_world
    catchup = _form(client, "dev", "catchup")
    entry = sd.entry_of(sd.merged_row("catchup", sd.authored_rows(), []))
    (tmp_path / "dev" / "data" / "schedule.state").write_text(
        json.dumps({entry.id: "2026-11-10T14:30:00+02:00"}), encoding="utf-8")
    kept = client.post("/api/agents/lili/dev/schedule/preview", headers=AUTH,
                       json={"row": catchup | {"show": not catchup["show"]}}).json()
    assert kept["ok"] is True and kept["next"][0] == "2026-11-10T17:30"  # 14:30 + 3 h
    changed = client.post("/api/agents/lili/dev/schedule/preview", headers=AUTH,
                          json={"row": catchup | {"every": "2h"}}).json()
    assert changed["next"][0] == "2026-11-10T15:00"  # a new id: never fired, so due now


def test_v5_5_the_preview_and_the_save_say_the_restart_fires_a_row_whose_minute_it_missed(models_world):
    """Review #10: a save restarts the server and the scheduler's start-up catch-up fires an ``at`` row's most recent
    missed minute within ``scheduler.catchup_h`` — a paid act. The preview and the save's plan say so, by the
    scheduler's own rule; a minute still ahead, a window of 0 h or the scheduler off say nothing."""
    client, _runner, _servers, tmp_path = models_world  # NOW is 15:00 at the box; scheduler.enabled is true
    earlier = _form(client, "dev", "morning-brief", at="14:30")  # a new trigger, a new id: never fired
    preview = client.post("/api/agents/lili/dev/schedule/preview", headers=AUTH, json={"row": earlier}).json()
    assert preview["ok"] is True and preview["at_restart"] == "2026-11-10T14:30"
    plan = client.post("/api/agents/lili/dev/schedule/save", headers=AUTH,
                       json={"row": earlier, "preview": True}).json()
    assert any("morning-brief fires once at the restart" in n and "14:30" in n and "paid" in n
               for n in plan["notes"]), plan["notes"]
    later = _form(client, "dev", "morning-brief", at="16:00")  # its next minute is ahead: the live tick has it
    assert client.post("/api/agents/lili/dev/schedule/preview", headers=AUTH,
                       json={"row": later}).json()["at_restart"] is None
    plan = client.post("/api/agents/lili/dev/schedule/save", headers=AUTH, json={"row": later, "preview": True}).json()
    assert not any("fires once at the restart" in n for n in plan["notes"])
    for settings in ("scheduler:\n  enabled: true\n  catchup_h: 0\n", "scheduler:\n  enabled: false\n"):
        (tmp_path / "dev" / "settings.yaml").write_text(f"instance:\n  env: dev\nbridge:\n  enabled: true\n{settings}",
                                                       encoding="utf-8")
        assert client.post("/api/agents/lili/dev/schedule/preview", headers=AUTH,
                           json={"row": earlier}).json()["at_restart"] is None, settings


def test_v5_5_an_invalid_row_is_refused_with_its_reason_and_nothing_is_written(models_world):
    client, _runner, _servers, tmp_path = models_world
    before = _file(tmp_path, "dev")
    for change, reason in (({"every": "10x"}, "every: `10x`"), ({"directive": "dance"}, "directive `dance`"),
                           ({"kind": "cron"}, "kind: `cron`"),
                           # review #2: an infinite or a huge duration was a 500, then a broken server schedule
                           ({"every": "inf"}, "every: `inf` — at most 366 days"),
                           ({"every": "99999999999d"}, "every: `99999999999d` — at most 366 days")):
        form = _form(client, "dev", "catchup", **change)
        preview = client.post("/api/agents/lili/dev/schedule/preview", headers=AUTH, json={"row": form}).json()
        assert preview["ok"] is False and any(reason in p for p in preview["problems"]), preview
        r = client.post("/api/agents/lili/dev/schedule/save", headers=AUTH, json={"row": form})
        assert r.status_code == 409 and reason in r.json()["detail"]
    assert _file(tmp_path, "dev") == before
    assert {a["result"].split(":")[0] for a in _audit(client)} == {"refused"}


def test_v5_5_advanced_yaml_is_refused_a_row_the_form_would_refuse_and_writes_nothing(models_world):
    """v5.5 review #3: the section editor (Advanced · YAML) checks every row it names, merged over the authored row
    of its name, as the form does — a null ``days`` (which stopped the server's boot), an infinite duration, an
    unknown directive, a cron out of range, an unnamed row (never used) are refused with their reasons."""
    client, runner, _servers, tmp_path = models_world
    before = _file(tmp_path, "dev")
    for text, reason in (
            ("- name: muse-silent\n  every: inf\n", "muse-silent: every: `inf` — at most 366 days"),
            ("- name: night\n  directive: dance\n  every: 1h\n", "night: directive `dance` is not one of hers"),
            ("- name: night\n  directive: think\n  cron: '99 * * * *'\n", "night: cron: minute `99` — out of 0–59"),
            ("- directive: think\n  every: 1h\n", "schedule row 1 needs a name")):  # the settings' own check
        pv = client.post("/api/sections/dev/schedule/preview", headers=AUTH, json={"text": text}).json()
        assert pv["ok"] is False and any(reason in p for p in pv["problems"]), (text, pv["problems"])
        r = client.post("/api/sections/dev/schedule/apply", headers=AUTH, json={"text": text})
        assert r.status_code == 409 and reason in r.json()["detail"]
    assert _file(tmp_path, "dev") == before and runner.calls == []
    text = "- name: journal\n  days:\n"  # null days: an authored ``at`` row keeps firing every day — now fine
    pv = client.post("/api/sections/dev/schedule/preview", headers=AUTH, json={"text": text}).json()
    assert pv["ok"] is True, pv["problems"]
    r = client.post("/api/sections/dev/schedule/apply", headers=AUTH, json={"text": text, "hashes": pv["hashes"]})
    assert r.status_code == 200, r.text
    view = client.get("/api/agents/lili/dev/schedule", headers=AUTH)
    assert view.status_code == 200 and any(x["name"] == "journal" for x in view.json()["rows"])


def test_v5_5_a_prod_row_needs_prod_then_a_reset_takes_it_back_to_the_authored_one(models_world):
    client, _runner, _servers, tmp_path = models_world
    form = _form(client, "prod", "morning-touch", at="07:30", enabled=True)
    before = _file(tmp_path, "prod")
    r = client.post("/api/agents/lili/prod/schedule/save", headers=AUTH, json={"row": form})
    assert r.status_code == 409 and "type 'prod'" in r.json()["detail"] and _file(tmp_path, "prod") == before
    r = client.post("/api/agents/lili/prod/schedule/save", headers=AUTH, json={"row": form, "confirm": "prod"})
    assert r.status_code == 200 and _merged(tmp_path, "prod", "morning-touch")["at"] == "07:30"
    r = client.post("/api/agents/lili/prod/schedule/reset", headers=AUTH, json={"name": "morning-touch"})
    assert r.status_code == 409  # prod: the typed confirmation again
    r = client.post("/api/agents/lili/prod/schedule/reset", headers=AUTH,
                    json={"name": "morning-touch", "preview": True})
    assert r.status_code == 200 and "-  at: 07:30" in r.json()["diff"].replace("'", "")  # the diff, nothing written
    r = client.post("/api/agents/lili/prod/schedule/reset", headers=AUTH,
                    json={"name": "morning-touch", "confirm": "prod"})
    assert r.status_code == 200
    assert "schedule:" not in _file(tmp_path, "prod")  # gone from the instance's overrides
    row = next(x for x in client.get("/api/agents/lili/prod/schedule", headers=AUTH).json()["rows"]
               if x["name"] == "morning-touch")
    assert row["mark"] == "authored"
    r = client.post("/api/agents/lili/prod/schedule/reset", headers=AUTH,
                    json={"name": "morning-touch", "confirm": "prod"})
    assert r.status_code == 409 and "nothing to reset" in r.json()["detail"]
    assert client.post("/api/agents/lili/prod/schedule/reset", headers=AUTH,
                       json={"name": "no-such-row", "confirm": "prod"}).status_code == 404


def test_v5_5_a_row_added_here_and_reset_is_removed_and_says_so(models_world):
    client, _runner, _servers, _tmp_path = models_world
    form = {"name": "night-muse", "directive": "think", "topic": "", "show": False, "enabled": True, "kind": "idle",
            "idle": "40m"}
    assert client.post("/api/agents/lili/dev/schedule/save", headers=AUTH, json={"row": form}).status_code == 200
    row = next(x for x in client.get("/api/agents/lili/dev/schedule", headers=AUTH).json()["rows"]
               if x["name"] == "night-muse")
    assert row["mark"] == "added here" and row["words"] == "40 min after you go quiet"
    r = client.post("/api/agents/lili/dev/schedule/reset", headers=AUTH, json={"name": "night-muse"})
    assert r.status_code == 200 and any("removes it" in n for n in r.json()["notes"])
    names = [x["name"] for x in client.get("/api/agents/lili/dev/schedule", headers=AUTH).json()["rows"]]
    assert "night-muse" not in names


def test_v5_5_a_row_copied_from_dev_puts_dev_s_change_on_prod(models_world):
    client, _runner, _servers, tmp_path = models_world
    form = _form(client, "dev", "catchup", every="4h")
    assert client.post("/api/agents/lili/dev/schedule/save", headers=AUTH, json={"row": form}).status_code == 200
    r = client.post("/api/agents/lili/dev/schedule/copy", headers=AUTH, json={"name": "catchup"})
    assert r.status_code == 409 and "type 'prod'" in r.json()["detail"]  # the write is prod's
    assert "schedule:" not in _file(tmp_path, "prod")
    r = client.post("/api/agents/lili/dev/schedule/copy", headers=AUTH, json={"name": "catchup", "confirm": "prod"})
    assert r.status_code == 200 and _merged(tmp_path, "prod", "catchup")["every"] == "4h"
    entry = _audit(client)[0]
    assert (entry["action"], entry["instance"], entry["target"], entry["result"]) == (
        "schedule copy", "prod", "catchup", "done")
    assert client.post("/api/agents/lili/prod/schedule/copy", headers=AUTH,
                       json={"name": "catchup", "confirm": "prod"}).status_code == 422  # from dev only


def test_v5_5_run_now_fires_the_row_once_through_its_server_and_never_stamps_its_last_firing(models_world):
    client, _runner, servers, tmp_path = models_world
    state = tmp_path / "dev" / "data" / "schedule.state"
    before = state.read_bytes()
    r = client.post("/api/agents/lili/dev/schedule/catchup/run", headers=AUTH, json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ok"] is True and out["line"].startswith("%catchup! ") and out["mode"] == "open"
    assert out["thought"] == {"kind": "catchup", "emotion": "calm", "text": "Тиха думка про новини."}
    assert out["stamped"] is False
    assert servers.directives == [("dev", {"line": out["line"]})]
    assert state.read_bytes() == before
    entry = _audit(client)[0]
    assert (entry["action"], entry["target"], entry["result"]) == ("schedule run", "catchup", "done")
    # prod: the typed confirmation; busy passes through; an unknown row is a 404 — none of them reaches the server
    assert client.post("/api/agents/lili/prod/schedule/catchup/run", headers=AUTH, json={}).status_code == 409
    servers.busy.add("dev")
    r = client.post("/api/agents/lili/dev/schedule/catchup/run", headers=AUTH, json={})
    assert r.status_code == 409 and "busy" in r.json()["detail"]
    assert client.post("/api/agents/lili/dev/schedule/nope/run", headers=AUTH, json={}).status_code == 404
    assert len(servers.directives) == 1
    servers.busy.clear()
    r = client.post("/api/agents/lili/prod/schedule/catchup/run", headers=AUTH, json={"confirm": "prod"})
    assert r.status_code == 200 and servers.directives[-1][0] == "prod"


def test_v5_5_run_now_waits_300_s_and_a_run_with_no_answer_in_time_may_still_be_going(models_world):
    """v5.5 review #11: the run used ``post``'s default 90 s; a tool-using act ran past it, the panel said "failed"
    while the paid run went on, and a retry paid again. Now it waits 300 s and a timeout says it may still be going."""
    client, _runner, servers, _tmp = models_world
    servers.slow.add("dev")
    r = client.post("/api/agents/lili/dev/schedule/catchup/run", headers=AUTH, json={})
    assert servers.timeouts[-1] == 300
    assert r.status_code == 504 and r.json()["detail"] == (
        "dev gave no answer in 300 s — the run may still be going; wait for her thought before running it again")
    entry = _audit(client)[0]
    assert (entry["action"], entry["result"]) == ("schedule run", "failed: no answer in 300 s (may still be running)")
    servers.slow.clear()
    servers.down.add("dev")  # refused at once: unreachable, not a timeout
    r = client.post("/api/agents/lili/dev/schedule/catchup/run", headers=AUTH, json={})
    assert r.status_code == 502 and r.json()["detail"] == "dev didn't run it (unreachable)"


# --- v5.6 LUMI-368: her texts — an instance's own copy as a plan, rolled back, drifted, copied to prod -------------


TEXTS = "/api/agents/lili/{}/texts"


def _text_post(client, action: str, path: str, instance: str = "dev", **body):
    return client.post(f"{TEXTS.format(instance)}/{action}", headers=AUTH, json={"path": path} | body)


def _text_file(client, path: str, instance: str = "dev") -> dict:
    r = client.get(f"{TEXTS.format(instance)}/file", headers=AUTH, params={"path": path})
    assert r.status_code == 200, r.text
    return r.json()


def test_v5_6_a_text_edited_here_is_what_the_instance_loads_and_its_rollback_gives_the_releases_back(conf):
    from core.config import load_config

    client, runner, _cfg, tmp_path = conf
    path, root = "core/closeness.md", tmp_path / "dev"
    client.app.state.watchers.run()
    opened = _text_file(client, path)
    assert opened["state"] == "release" and opened["check"]["found"] == "5 levels" and opened["history"] == []
    text = opened["text"].rstrip("\n") + "\nІ ще один рядок.\n"
    live = _text_post(client, "check", path, text=text).json()
    assert live["check"]["ok"] and live["size_change"] > 0 and live["same_as_release"] is False
    plan = _text_post(client, "save", path, text=text, preview=True).json()
    assert plan["ok"] and plan["restart"] and "+І ще один рядок." in plan["diff"]
    assert not (root / "authored").exists() and _audit(client) == []  # a check and a preview write nothing
    r = _text_post(client, "save", path, text=text, hashes=plan["hashes"])
    assert r.status_code == 200, r.text
    assert r.json()["restarted"]["server"] == "restarted" and ("dev", "server", "restart") in runner.calls
    loaded = load_config(load_env=False, settings_dir=root, environ={})
    assert loaded.closeness_path == root / "authored" / path
    assert loaded.closeness_path.read_text(encoding="utf-8") == text
    [entry] = _audit(client)
    assert (entry["action"], entry["target"], entry["result"]) == ("text save", path, "done")
    assert entry["changes"] == {path: "+1 −0 lines"} and "ще один" not in json.dumps(entry, ensure_ascii=False)
    [item] = client.get("/api/history/dev", headers=AUTH).json()["entries"]
    assert item["files"] == [f"authored/{path}"] and _text_file(client, path)["history"] == [item]
    row = next(f for f in client.get(TEXTS.format("dev"), headers=AUTH).json()["files"] if f["path"] == path)
    assert row["state"] == "changed" and row["tokens_change"] > 0 and not row["drifted"]
    back = client.post(f"/api/history/dev/{item['ts']}/preview", headers=AUTH).json()
    assert back["ok"] and "-І ще один рядок." in back["diff"]
    r = client.post(f"/api/history/dev/{item['ts']}/rollback", headers=AUTH, json={"hashes": back["hashes"]})
    assert r.status_code == 200, r.text
    assert not (root / "authored" / path).exists()
    again = load_config(load_env=False, settings_dir=root, environ={}).closeness_path
    assert again.read_text(encoding="utf-8") == opened["text"]
    client.app.state.watchers.run()
    assert _audit(client, source="outside") == []  # neither the save nor the rollback was made by hand


def test_v5_6_half_a_character_is_refused_not_a_server_error(conf):
    """v5.6 code review #20: a lone surrogate can't be stored; it answered 500."""
    client, _runner, _cfg, _tmp = conf
    for action in ("check", "save"):
        r = client.post(f"{TEXTS.format('dev')}/{action}", headers=AUTH | {"Content-Type": "application/json"},
                        content='{"path": "core/nudges.md", "text": "рядок \\ud83c"}')
        assert (r.status_code, r.json()["detail"]) == (422, "the text isn't valid UTF-8"), action


def test_v5_6_one_unreadable_copy_leaves_the_other_files_as_they_were(conf, monkeypatch):
    """v5.6 code review #5: the whole view answered 500."""
    from admin import texts as tx

    client, _runner, _cfg, tmp_path = conf
    copy = tmp_path / "dev" / "authored" / "core" / "nudges.md"
    copy.parent.mkdir(parents=True)
    copy.write_text("рядок\n", encoding="utf-8")
    real = tx.read_copy

    def read_copy(root, name):
        if name == "core/nudges.md" and copy.exists():
            raise PermissionError(13, "Permission denied")
        return real(root, name)

    monkeypatch.setattr(tx, "read_copy", read_copy)
    listing = client.get(TEXTS.format("dev"), headers=AUTH)
    assert listing.status_code == 200
    states = {f["path"]: f["state"] for f in listing.json()["files"]}
    assert states.pop("core/nudges.md") == "unreadable" and set(states.values()) == {"release"}
    assert _text_file(client, "core/nudges.md")["broken"] == "it can't be read"
    assert _text_post(client, "reset", "core/nudges.md").status_code == 200 and not copy.exists()


def test_v5_6_a_refused_text_says_why_and_is_audited(conf):
    client, runner, cfg, tmp_path = conf
    path = "core/closeness.md"
    four = _text_file(client, path)["text"].split("## 5.")[0]
    r = _text_post(client, "save", path, text=four)
    assert r.status_code == 409 and "no level 5" in r.json()["detail"]
    plan = _text_post(client, "save", path, text=four, preview=True)
    assert plan.status_code == 200 and plan.json()["ok"] is False  # the dialog shows the reason, nothing raised
    r = _text_post(client, "save", "core/nudges.md", "prod", text="Тиша.\n")
    assert r.status_code == 409 and "prod" in r.json()["detail"]
    runner.images["dev"]["mounted"] = False
    r = _text_post(client, "save", "core/nudges.md", text="Тиша.\n")
    assert r.status_code == 409 and "deploy v5.6" in r.json()["detail"]
    assert client.get(TEXTS.format("dev"), headers=AUTH).json()["mounted"] is False
    runner.docker_down = True
    r = _text_post(client, "save", "core/nudges.md", text="Тиша.\n")
    assert r.status_code == 409 and "nothing is saved without it" in r.json()["detail"]
    listing = client.get(TEXTS.format("dev"), headers=AUTH).json()
    assert "docker" in listing["docker"] and listing["release"] is None and len(listing["files"]) == 12
    assert _text_file(client, path)["text"] is None  # said, not guessed from the panel's own image
    assert client.get(f"{TEXTS.format('dev')}/patch", headers=AUTH, params={"path": path}).status_code == 409
    assert _text_post(client, "save", path).status_code == 422  # no text at all
    assert not any((tmp_path / i / "authored").exists() for i in ("dev", "prod")) and runner.calls == []
    assert [e["result"].split(":")[0] for e in _audit(client)] == ["refused"] * 4


def test_v5_6_a_release_that_moves_under_a_copy_is_drift_then_kept_merged_or_taken(conf):
    client, runner, _cfg, _tmp = conf
    path = "core/nudges.md"
    assert _text_post(client, "save", path, text="Один.\nДва.\n").status_code == 200
    n = len(runner.calls)
    runner.images["dev"]["release"] = "v5.7.0"
    runner.release_texts[("dev", path)] = "Новий рядок випуску.\n"
    out = _text_file(client, path)
    assert out["drifted"] and (out["base"], out["release"]) == ("test", "v5.7.0")
    assert "+Новий рядок випуску." in out["release_changed"] and "+Один." in out["yours_changed"]
    assert _text_post(client, "keep", path).json()["restarted"] == {} and len(runner.calls) == n  # nothing restarts
    assert not _text_file(client, path)["drifted"]
    runner.release_texts[("dev", path)] = "Ще новіший.\n"
    assert _text_post(client, "save", path, text="Один.\nЩе новіший.\n", merge=True).status_code == 200
    out = _text_file(client, path)
    assert not out["drifted"] and out["state"] == "changed"
    patch = client.get(f"{TEXTS.format('dev')}/patch", headers=AUTH, params={"path": path})
    assert patch.text.startswith(f"--- a/{path}\n+++ b/{path}\n") and "+Один." in patch.text
    assert 'filename="dev-nudges.md.patch"' in patch.headers["content-disposition"]
    assert _text_post(client, "reset", path).status_code == 200
    assert _text_file(client, path)["state"] == "release"
    assert [e["action"] for e in reversed(_audit(client))] == ["text save", "text keep", "text save", "text reset"]


def test_v5_6_devs_text_is_copied_to_prod_with_the_typed_prod(conf):
    client, runner, _cfg, tmp_path = conf
    path = "core/styles.md"
    text = _text_file(client, path)["text"] + "\n"
    assert _text_post(client, "save", path, text=text).status_code == 200
    assert _text_post(client, "copy", path, "prod").status_code == 422  # it starts on dev
    assert _text_post(client, "copy", path).status_code == 409
    plan = _text_post(client, "copy", path, preview=True).json()
    r = _text_post(client, "copy", path, confirm="prod", hashes=plan["hashes"])
    assert r.status_code == 200, r.text
    assert (tmp_path / "prod" / "authored" / path).read_text(encoding="utf-8") == text
    assert ("prod", "server", "restart") in runner.calls
    [entry] = _audit(client, instance="prod", result="done")
    assert (entry["action"], entry["target"]) == ("text copy", path)


def test_v5_6_the_prompt_is_the_instances_own_priced_by_the_panel_with_no_secret_in_it(models_world):
    """LUMI-370: the whole text of every section as the instance served it, the turn's price from the panel's table, each
    section's estimated tokens; a secret typed into a message is redacted; one GET, nothing else."""
    from admin import usage as us
    from core.authored import tokens
    from tests._admin_world import SECRETS, all_secret_values, prompt_answer

    client, _runner, servers, _tmp = models_world
    served = servers.prompts["dev"] = prompt_answer()
    served["messages"][0]["text"] = f"мій ключ {SECRETS['dev']['server.token']}"
    servers.urls.clear()
    r = client.get("/api/agents/lili/dev/prompt", headers=AUTH)
    assert r.status_code == 200
    got = r.json()
    assert (got["instance"], got["old"], got["error"], got["started_at"]) == ("dev", False, None, None)
    sections = got["prompt"]["sections"]
    assert [(s["name"], s["cached"], s["text"]) for s in sections] == [(s["name"], s["cached"], s["text"])
                                                                      for s in served["sections"]]
    assert [s["estimate"] for s in sections] == [tokens(s["text"]) for s in served["sections"]]
    p = us.pricing_for("claude-haiku-4-5")
    expected = (1200 * p.input + 500 * p.output + 20000 * p.cache_read + 300 * p.cache_write("5m")) / 1_000_000
    assert got["cost"] == pytest.approx(expected) and expected > 0
    assert not any(v in r.text for v in all_secret_values()) and got["prompt"]["messages"][0]["text"].startswith("мій ключ")
    assert [u.rsplit("/v1/", 1)[1] for u in servers.urls] == ["prompt"] and servers.posts == []


def test_v5_6_the_prompt_says_no_turn_yet_an_older_server_and_an_unreachable_one(models_world):
    client, runner, servers, _tmp = models_world
    url = "/api/agents/lili/dev/prompt"
    assert client.get(url, headers=AUTH).json()["old"] is True  # its server has no such route
    servers.prompts["dev"] = None  # served, no turn since the start
    _server_started(runner, datetime(2026, 11, 10, 14, 0, tzinfo=UTC))
    got = client.get(url, headers=AUTH).json()
    assert (got["prompt"], got["old"], got["error"], got["started_at"]) == (None, False, None, "2026-11-10T14:00:00+00:00")

    def unreadable(name):
        raise RuntimeError("no docker")
    runner.list = unreadable  # Docker unreadable: the start unknown, the view still answers
    assert client.get(url, headers=AUTH).json()["started_at"] is None
    from tests._admin_world import prompt_answer
    servers.prompts["dev"] = prompt_answer(status="running", tokens=None, model=None, latency_ms=None)
    got = client.get(url, headers=AUTH).json()
    assert got["cost"] is None and got["prompt"]["status"] == "running"  # no figures until the call ends
    servers.down.add("dev")
    got = client.get(url, headers=AUTH).json()
    assert (got["prompt"], got["error"]) == (None, "unreachable")
    assert client.get("/api/agents/lili/nope/prompt", headers=AUTH).status_code == 404


# --- v5.7 LUMI-373: her state, the conversation, a thumbnail — over a real server with a fixture conversation --------


@pytest.fixture
def her_world(tmp_path):
    from tests._admin_world import build_world, lili_server

    app, _cfg, _runner, servers, _health = build_world(tmp_path)
    servers.apps["prod"] = lili_server(tmp_path, "prod")
    return TestClient(app), servers


def test_v5_7_the_state_is_the_servers_own_day_with_her_last_reply(her_world):
    from tests._admin_world import SECRETS, all_secret_values

    client, servers = her_world
    r = client.get("/api/agents/lili/prod/state", headers=AUTH)
    assert r.status_code == 200
    got = r.json()
    assert (got["instance"], got["old"], got["error"]) == ("prod", False, None)
    direct = servers.apps["prod"].get("/v1/today", headers={"Authorization": f"Bearer {SECRETS['prod']['server.token']}"})
    assert got["today"] == direct.json()  # what the window reads at the same moment
    assert got["today"]["mood"]["resolution"] == "Тиха зосередженість." and got["today"]["mood"]["made_at"]
    assert (got["last"]["reply"]["text"], got["last"]["reply"]["emotion"]) == ("Тихо. Я думала про тебе.", "tender")
    assert (got["last"]["asked"]["text"], got["last"]["asked"]["channel"]) == ("Як пройшов твій день?", "window")
    assert set(got["state"]) == {"last_emotion", "theme"} and servers.posts == []
    assert not any(v in r.text for v in all_secret_values())


def test_v5_7_a_part_that_didnt_answer_is_named_never_read_as_nothing_yet(her_world, monkeypatch):
    from admin.client import Answer, InstanceClient

    client, _servers = her_world
    get = InstanceClient.get
    for lost, kept, part in (("/v1/today", "/v1/history", "today"), ("/v1/history", "/v1/today", "last")):
        monkeypatch.setattr(InstanceClient, "get", lambda self, inst, path, params=(), lost=lost: (
            Answer(500, why="HTTP 500") if path == lost else get(self, inst, path, params)))
        got = client.get("/api/agents/lili/prod/state", headers=AUTH).json()
        other = "last" if part == "today" else "today"
        assert (got[part], got[f"{part}_error"], got[f"{other}_error"]) == (None, "HTTP 500", None) and got[other], kept
        assert got["error"] is None and got["old"] is False


def test_v5_7_the_state_of_a_turn_she_started_and_of_no_turn_at_all(tmp_path):
    from core.scheduler import spoken_seed
    from tests._admin_world import build_world, lili_server

    app, _cfg, _runner, servers, _health = build_world(tmp_path)
    client = TestClient(app)
    servers.apps["prod"] = lili_server(tmp_path, "prod", [{"ago": 9, "asked": "привіт", "reply": "Привіт."},
                                                          {"ago": 3, "asked": spoken_seed("тиша"), "reply": "Слухай…"}])
    last = client.get("/api/agents/lili/prod/state", headers=AUTH).json()["last"]
    assert last["reply"]["text"] == "Слухай…" and last["reply"]["own"] is True and last["asked"] is None
    servers.apps["dev"] = lili_server(tmp_path, "dev", [], mood=False)
    got = client.get("/api/agents/lili/dev/state", headers=AUTH).json()
    assert got["last"] is None and got["today"]["mood"] is None and got["today"]["closeness"]["level"]


def test_v5_7_the_history_pages_back_finds_a_word_and_lists_a_replys_tools(her_world):
    from tests._admin_world import all_secret_values

    client, servers = her_world
    url = "/api/agents/lili/prod/history"

    def page(query=""):
        r = client.get(url + query, headers=AUTH)
        assert r.status_code == 200 and not any(v in r.text for v in all_secret_values())
        return r.json()["page"]

    seen, cursor = [], ""
    while cursor is not None:
        got = page(f"?limit=2&before={cursor}")
        seen += got["items"]
        cursor = got["next"]
    assert len(seen) == 9 and len({i["when"][:10] for i in seen}) == 3  # 5 turns, the hidden seed left out
    [found] = page("?q=ПТАХИ")["items"]
    assert [t["outcome"] for t in found["tools"]] == ["ok", "error:TimeoutError", "ok", "not_found", "ok"]
    assert [i["channel"] for i in page("?channel=telegram")["items"]] == ["telegram", "telegram"]
    assert page("?q=кит")["search"] == {"matches": 0, "messages": 9, "days": 30}
    refused = client.get(url + "?date=25.12.2026", headers=AUTH)
    assert refused.status_code == 422 and "YYYY-MM-DD" in refused.json()["detail"]


def test_v5_7_a_thumbnail_comes_through_the_panel(her_world):
    client, servers = her_world
    url = "/api/agents/lili/prod/thumb?path="
    r = client.get(url + "art/window.png", headers=AUTH)
    assert (r.status_code, r.headers["content-type"], r.headers["x-content-type-options"]) == (200, "image/jpeg", "nosniff")
    assert r.content[:3] == b"\xff\xd8\xff"
    assert client.get(url + "art/none.png", headers=AUTH).status_code == 404
    assert client.get(url + "../store.json", headers=AUTH).status_code == 400
    assert client.get("/api/agents/lili/nope/thumb?path=x", headers=AUTH).status_code == 404


def test_v5_7_an_older_an_unreachable_and_a_tokenless_server_say_so(her_world, tmp_path):
    client, servers = her_world
    base = "/api/agents/lili/dev/"  # dev has no real server here: the fake one is older than v5.7
    old = client.get(base + "state", headers=AUTH).json()
    assert old["old"] is True and old["error"] is None and old["state"]["theme"] == "calm" and old["last"] is None
    assert client.get(base + "history", headers=AUTH).json() == {"instance": "dev", "old": True, "error": None, "page": None}
    servers.down.add("dev")
    assert client.get(base + "state", headers=AUTH).json()["error"] == "unreachable"
    assert client.get(base + "history", headers=AUTH).json()["error"] == "unreachable"
    assert client.get(base + "thumb?path=a.png", headers=AUTH).status_code == 502
    (tmp_path / "dev" / "secrets.yaml").unlink()
    assert client.get(base + "history", headers=AUTH).json()["error"] == "dev has no server.token"


# --- v5.8 LUMI-378: her memory — the summaries, the facts and a correction in the audit, over a real server ----------


def _entries(tmp_path) -> list[dict]:
    path = tmp_path / "admin" / "audit.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line] if path.exists() else []


def test_v5_8_the_summaries_and_the_facts_are_the_servers_own_pages(her_world):
    from tests._admin_world import SECRETS, all_secret_values

    client, servers = her_world
    token = {"Authorization": f"Bearer {SECRETS['prod']['server.token']}"}
    for panel, query in (("summaries", ""), ("summaries", "?tier=day&tier=week&limit=1"), ("facts", ""),
                         ("facts", "?show=core&obsolete=true&q=чай")):
        r = client.get(f"/api/agents/lili/prod/{panel}{query}", headers=AUTH)
        got = r.json()
        assert (r.status_code, got["instance"], got["old"], got["error"]) == (200, "prod", False, None)
        assert got["page"] == servers.apps["prod"].get(f"/v1/{panel}{query}", headers=token).json() and got["page"]["items"]
        assert not any(v in r.text for v in all_secret_values())
    page = client.get("/api/agents/lili/prod/summaries", headers=AUTH).json()["page"]
    assert {i["tier"] for i in page["items"]} == {"session", "digest", "day", "week", "facts", "room"}
    facts = client.get("/api/agents/lili/prod/facts?show=core", headers=AUTH).json()["page"]
    assert [f["in_prompt"] for f in facts["items"]] == [True, True, False]
    for bad in ("summaries?since=20.11.2026", "summaries?tier=dream", "facts?show=mine", "facts?limit=0"):
        refused = client.get(f"/api/agents/lili/prod/{bad}", headers=AUTH)
        assert refused.status_code == 422 and refused.json()["detail"], bad


def test_v5_8_a_correction_is_one_audit_entry_with_both_texts(her_world, tmp_path):
    client, _servers = her_world
    url = "/api/agents/lili/prod/facts/"

    def edit(action, **body):
        return client.post(url + action, headers=AUTH, json=body)

    done = edit("correct", fact="працює вночі", text="працює вранці й удень", confidence=0.9)
    assert done.status_code == 200 and set(done.json()) == {"instance", "before", "after", "counts"}
    assert done.json()["before"]["text"] == "працює вночі" and done.json()["counts"]["obsolete"] == 2
    assert edit("add", text="грає на гітарі", confidence=0.7, core=True).status_code == 200
    assert edit("unpin", fact="любить дощ").status_code == 200
    assert edit("pin", fact="ходить пішки").status_code == 200
    assert edit("obsolete", fact="живе з котом").status_code == 200
    assert edit("restore", fact="живе з котом").status_code == 200
    got = [(e["source"], e["action"], e["instance"], e["target"], e["result"], e["changes"]) for e in _entries(tmp_path)]
    assert got == [("panel", action, "prod", "facts", "done", changes) for action, changes in (
        ("fact corrected", {"text": ["працює вночі", "працює вранці й удень"], "confidence": [0.6, 0.9]}),
        ("fact added", {"text": "грає на гітарі", "confidence": 0.7, "core": True}),
        ("fact unpinned", {"text": "любить дощ", "confidence": 0.8, "core": [True, False]}),
        ("fact pinned", {"text": "ходить пішки", "confidence": 0.55, "core": [False, True]}),
        ("fact obsolete", {"text": "живе з котом", "confidence": 0.7}),
        ("fact restored", {"text": "живе з котом", "confidence": 0.7}))]
    lines = (tmp_path / "server-prod" / "actions.jsonl").read_text(encoding="utf-8")
    assert lines.count('"action": "fact-') == 6 and "гітарі" not in lines and '"client": "admin"' in lines
    kept = client.get("/api/agents/lili/prod/facts?obsolete=true", headers=AUTH).json()["page"]["items"]
    assert {"працює вночі", "працює вранці"} <= {f["text"] for f in kept if f["obsolete"]}


def test_v5_8_a_refused_and_a_failed_correction_are_in_the_audit_with_the_reason(her_world, tmp_path):
    from tests._admin_world import SECRETS, all_secret_values

    client, servers = her_world
    prod, dev = "/api/agents/lili/prod/facts/", "/api/agents/lili/dev/facts/"
    before = client.get("/api/agents/lili/prod/facts?obsolete=true", headers=AUTH).json()["page"]
    secret = SECRETS["prod"]["server.token"]

    def refused(url, status, **body):
        r = client.post(url, headers=AUTH, json=body)
        assert r.status_code == status and not any(v in r.text for v in all_secret_values()), r.text
        return r.json()["detail"], _entries(tmp_path)[-1]

    line, entry = refused(prod + "correct", 422, fact="любить дощ", text="п'є чай, не каву")
    assert line == "she already keeps this fact"
    assert (entry["result"], entry["changes"]) == (f"refused: {line}", {"text": ["любить дощ", "п'є чай, не каву"]})
    line, entry = refused(prod + "obsolete", 404, fact=f"нема {secret}")
    assert "no such fact" in line and entry["changes"] == {"text": "нема •••"} and entry["action"] == "fact obsolete"
    line, entry = refused(prod + "add", 422, text="х" * 5000)
    assert "at most 500" in line and len(entry["changes"]["text"]) == 600
    line, entry = refused(prod + "add", 422, text="факт", confidence="багато")
    assert entry["result"].startswith("refused: ") and entry["changes"]["confidence"] == "багато"
    line, entry = refused(prod + "add", 422, text="х" * 501 + "\u2028")  # a soft line break, as a browser pastes it
    assert client.post("/api/audit/verify", headers=AUTH).json()["ok"] is True  # code review #1
    broken = {"Content-Type": "application/json", **AUTH}
    r = client.post(prod + "add", headers=broken, content=b'{"text": "\\ud83d hi"}')  # half of an emoji (code review #19)
    entry = _entries(tmp_path)[-1]
    assert (r.status_code, r.json()["detail"]) == (422, "the text has a broken character") and entry["changes"] == {"text": "? hi"}
    servers.busy.add("prod")
    line, entry = refused(prod + "pin", 409, fact="працює вночі")
    assert line == "prod is busy — a turn is running; try again" and entry["result"] == "refused: busy"
    servers.busy.clear()
    servers.slow.add("prod")  # no answer within the time asked: it may have been written
    line, entry = refused(prod + "pin", 502, fact="працює вночі")
    assert "didn't answer" in line and entry["result"] == "failed: no answer, the fact may be changed"
    assert servers.timeouts[-1] == 20.0
    servers.slow.clear()
    assert client.get("/api/agents/lili/prod/facts?obsolete=true", headers=AUTH).json()["page"] == before
    line, entry = refused(dev + "add", 502, text="факт")  # dev here is a server older than v5.8
    assert line == "dev's server is older than v5.8" and entry["result"] == "refused: its server is older than v5.8"
    (tmp_path / "dev" / "secrets.yaml").unlink()
    line, entry = refused(dev + "add", 502, text="факт")
    assert line == "dev has no server.token" and entry["result"] == "refused: no server.token"
    count = len(_entries(tmp_path))
    assert client.post(prod + "delete", headers=AUTH, json={"fact": "любить дощ"}).status_code == 404
    assert len(_entries(tmp_path)) == count  # no such action: nothing was asked of her server


def test_v5_8_a_server_that_couldnt_write_is_a_failure_with_its_own_line(her_world, tmp_path, monkeypatch):
    from core.agent import Core

    client, _servers = her_world
    monkeypatch.setattr(Core, "edit_fact", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    r = client.post("/api/agents/lili/prod/facts/pin", headers=AUTH, json={"fact": "працює вночі"})
    assert r.status_code == 502 and "nothing is changed" in r.json()["detail"]
    assert _entries(tmp_path)[-1]["result"] == "failed: the facts could not be written — nothing is changed"


def test_v5_8_an_older_and_an_unreachable_server_say_so_for_the_memory(her_world):
    client, servers = her_world
    for view in ("summaries", "facts"):
        url = f"/api/agents/lili/dev/{view}"
        assert client.get(url, headers=AUTH).json() == {"instance": "dev", "old": True, "error": None, "page": None}
        servers.down.add("dev")
        assert client.get(url, headers=AUTH).json()["error"] == "unreachable"
        servers.down.clear()
        assert client.get(f"/api/agents/lili/nope/{view}", headers=AUTH).status_code == 404


def test_v5_8_a_posts_refusal_keeps_its_line():
    """``urllib_post`` over a real socket: a refusal's JSON body comes with its status, a dropped answer is status 0."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from admin.health import urllib_post

    sent = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            sent.append((self.headers["Content-Type"], self.rfile.read(int(self.headers["Content-Length"]))))
            if self.path == "/drop":
                return
            self.send_response(400 if self.path == "/no" else 502)
            self.end_headers()
            self.wfile.write('{"detail": "вже є"}'.encode() if self.path == "/no" else b"<html>")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        assert urllib_post(base + "/no", {}, body={})[:2] == (400, {"detail": "вже є"})
        assert urllib_post(base + "/html", {}, body={})[:2] == (502, None)
        assert urllib_post(base + "/drop", {}, body={})[:2] == (0, None)
        assert sent == [("application/json", b"{}")] * 3
        assert urllib_post(base + "/no", {}, body=b"\x89PNG\x00")[:2] == (400, {"detail": "вже є"})  # v5.10: an upload
        assert sent[3:] == [("application/octet-stream", b"\x89PNG\x00")]
    finally:
        server.shutdown()
        server.server_close()


# --- v5.10 LUMI-388: the window's actions on her files through the panel — over a real server ------------------------

FILES = "/api/agents/lili/prod/files/"


def _sandbox(tmp_path):
    root = tmp_path / "server-prod" / "files" / "owner"
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _server_lines(tmp_path) -> list[dict]:  # the ones after the fixture's own
    text = (tmp_path / "server-prod" / "actions.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.split("\n") if line][1:]


def _upload(client, data: bytes, **params):
    return client.post(FILES + "upload", params=params, headers=AUTH, content=data)


@pytest.mark.parametrize("name", ["дощ і сніг.md", "a#b?c%20d&e=f+g.md", """лапки "так" і 'ні'.md""", "крапка; кома.txt"])
def test_v5_10_a_file_goes_the_whole_way_and_both_records_say_so(her_world, tmp_path, name):
    client, servers = her_world
    text, before = "її нотатка\n".encode(), _sandbox(tmp_path)
    size, day = len(text), "2026-11-10"
    twin = f"{name.rpartition('.')[0]} (2).{name.rpartition('.')[2]}"
    assert _upload(client, text, path="notes", name=name).json() == {"instance": "prod", "path": f"notes/{name}", "size": size}
    again = _upload(client, b"other", path="notes", name=name)
    assert again.json() == {"instance": "prod", "path": f"notes/{twin}", "size": 5}  # never over a taken name
    got = client.get(FILES + "download", params={"path": f"notes/{name}"}, headers=AUTH)
    assert (got.status_code, got.content, got.headers["content-type"]) == (200, text, "application/octet-stream")
    assert got.headers["content-disposition"] == f"attachment; filename*=UTF-8''{quote(name, safe='')}"
    assert (got.headers["x-content-type-options"], got.headers["cache-control"]) == ("nosniff", "no-store")

    def act(action, **body):
        r = client.post(FILES + action, headers=AUTH, json=body)
        assert r.status_code == 200, r.text
        return r.json()

    new = f"нова {name}"
    assert act("rename", path=f"notes/{name}", name=new) == {"instance": "prod", "path": f"notes/{name}", "to": f"notes/{new}"}
    gone = act("trash", path=f"notes/{new}")["to"]
    assert gone == f".trash/{day}/{new}" and _sandbox(tmp_path)[gone] == text
    assert act("restore", path=gone)["to"] == f"notes/{new}"
    assert _sandbox(tmp_path) == before | {f"notes/{new}": text, f"notes/{twin}": b"other"}
    steps = [("upload", f"notes/{name}", None, size), ("upload", f"notes/{twin}", None, 5), ("download", f"notes/{name}", None, size),
             ("rename", f"notes/{name}", f"notes/{new}", None), ("trash", f"notes/{new}", gone, None),
             ("restore", gone, f"notes/{new}", None)]
    assert [(e["action"], e["path"], e.get("to"), e.get("size"), e["client"], e["origin"]) for e in _server_lines(tmp_path)] == [
        (*step, "admin", "admin") for step in steps]
    assert [(e["source"], e["action"], e["instance"], e["target"], e["result"], e["changes"]) for e in _entries(tmp_path)] == [
        ("panel", action, "prod", f"{path} → {to}" if to else path, "done", {} if n is None else {"size": n})
        for action, path, to, n in steps]
    assert "нотатка" not in (tmp_path / "admin" / "audit.jsonl").read_text(encoding="utf-8")
    assert client.post("/api/audit/verify", headers=AUTH).json()["ok"] is True


def test_v5_10_the_window_watcher_doesnt_tell_the_panels_actions_again(her_world, tmp_path):
    client, _servers = her_world
    watchers, log = client.app.state.watchers, tmp_path / "prod" / "data" / "actions.jsonl"
    log.unlink(missing_ok=True)
    watchers.run()
    count = len(_entries(tmp_path))
    client.post(FILES + "trash", headers=AUTH, json={"path": "readme.txt"})
    log.write_bytes(b"".join((tmp_path / "server-prod" / "actions.jsonl").read_bytes().splitlines(keepends=True)[1:]))
    watchers.run()
    assert [(e["source"], e["action"]) for e in _entries(tmp_path)[count:]] == [("panel", "trash")]


def test_v5_10_a_refused_action_changes_nothing_and_is_in_the_audit_with_the_servers_line(her_world, tmp_path):
    from tests._admin_world import all_secret_values

    client, servers = her_world
    before, secret = _sandbox(tmp_path), SECRETS["prod"]["server.token"]

    def refused(r, status, result, target):
        entry = _entries(tmp_path)[-1]
        assert (r.status_code, entry["result"], entry["target"]) == (status, result, target), (r.text, entry)
        assert not any(v in r.text for v in all_secret_values()) and entry["source"] == "panel"
        return r.json()["detail"]

    def act(action, **body):
        return client.post(FILES + action, headers=AUTH, json=body)

    assert "already exists" in refused(act("rename", path="notes/birds.md", name="дощ.md"), 409,
                                       "refused: 'notes/дощ.md' already exists", "notes/birds.md → notes/дощ.md")
    for name in ("", "../x.md", "a/b.md", ".hidden", "a\0b.md"):
        assert act("rename", path="notes/birds.md", name=name).status_code == 422, name
    for path in ("../store.json", "/etc/passwd", "notes/../../store.json", "a\0b", "", "."):
        for action in ("trash", "restore"):
            assert act(action, path=path).status_code == 422, (action, path)
        assert client.get(FILES + "download", params={"path": path}, headers=AUTH).status_code in (404, 422), path
        if path.strip("."):  # an upload's folder is read from the sandbox's root: "/etc/passwd" is no folder there
            assert _upload(client, b"x", path=path, name="x.md").status_code in (404, 422), path
    assert _entries(tmp_path)[-2]["target"] == "." and _entries(tmp_path)[-2]["result"].startswith("refused: ")
    refused(act("trash", path="/etc/passwd"), 422, _entries(tmp_path)[-1]["result"], "/etc/passwd")
    refused(act("trash", path="notes/none.md"), 404, "refused: no such file or folder: 'notes/none.md'", "notes/none.md")
    refused(act("trash", path=f"notes/{secret}.md"), 404, "refused: no such file or folder: 'notes/•••.md'", "notes/•••.md")
    refused(act("trash", path=".trash/2026-11-09/lost.png"), 409, "refused: already in the trash", ".trash/2026-11-09/lost.png")
    refused(act("restore", path="notes/birds.md"), 422, "refused: only an item in the trash can be restored", "notes/birds.md")
    refused(_upload(client, b"MZ\x00\x01", path="", name="a.exe"), 415, "refused: not a picture or a text file: 'a.exe'", "a.exe")
    refused(_upload(client, b"a" * (1024 * 1024 + 1), path="notes", name="big.txt"), 413, "refused: 'big.txt' is larger than 1 MB",
            "notes/big.txt")
    refused(_upload(client, b"x", path="nowhere", name="x.md"), 404, "refused: no such folder: 'nowhere'", "nowhere/x.md")
    posts = len(servers.posts)
    refused(_upload(client, b"\x89PNG\r\n\x1a\n" + b"0" * (10 * 1024 * 1024), path="art", name="big.png"), 413,
            "refused: the file is larger than 10 MB", "art/big.png")
    assert len(servers.posts) == posts  # nothing was sent on
    refused(act("trash", path="н" * 5000), 404, _entries(tmp_path)[-1]["result"], "н" * 1000)
    refused(client.get(FILES + "download", params={"path": "notes"}, headers=AUTH), 404, "refused: no such file: 'notes'", "notes")
    assert client.post(FILES + "trash", headers=AUTH | {"Content-Type": "application/json"},
                       content=b'{"path": "\\ud83d.md"}').status_code == 422  # half of an emoji
    assert _entries(tmp_path)[-1]["target"] == "?.md"
    count = len(_entries(tmp_path))
    assert act("delete", path="notes/birds.md").status_code == 404 and act("trash", path=["a"]).status_code == 422
    assert len(_entries(tmp_path)) == count and _sandbox(tmp_path) == before and _server_lines(tmp_path) == []
    assert client.post("/api/audit/verify", headers=AUTH).json()["ok"] is True


def test_v5_10_a_running_turn_doesnt_hold_a_file_action(her_world, tmp_path):
    client, servers = her_world
    with servers.apps["prod"].app.state.service.lock:  # her turn is running
        assert _upload(client, b"x", path="", name="x.md").status_code == 200
        assert client.post(FILES + "trash", headers=AUTH, json={"path": "readme.txt"}).status_code == 200
    assert "x.md" in _sandbox(tmp_path) and "readme.txt" not in _sandbox(tmp_path)


def test_v5_10_no_answer_an_older_server_and_no_token_are_told_apart(her_world, tmp_path):
    client, servers = her_world
    dev = "/api/agents/lili/dev/files/"

    def failed(r, line, result):
        assert (r.status_code, r.json()["detail"], _entries(tmp_path)[-1]["result"]) == (502, line, result)

    lost = "prod didn't answer — it may have been done: look at the folder before trying again"
    servers.slow.add("prod")
    failed(_upload(client, b"x", path="", name="x.md"), lost, "failed: no answer, it may have been done")
    failed(client.post(FILES + "trash", headers=AUTH, json={"path": "readme.txt"}), lost, "failed: no answer, it may have been done")
    assert servers.timeouts[-2:] == [20.0, 20.0]
    servers.slow.clear()
    servers.down.add("prod")
    failed(client.get(FILES + "download?path=readme.txt", headers=AUTH), "prod didn't answer", "failed: no answer")
    servers.down.clear()
    old, result = "dev's server is older than v4.5", "refused: its server is older than v4.5"
    failed(client.post(dev + "upload?name=x.md", headers=AUTH, content=b"x"), old, result)
    failed(client.post(dev + "restore", headers=AUTH, json={"path": ".trash/a/b"}), old, result)
    failed(client.get(dev + "download?path=a", headers=AUTH), old, result)
    (tmp_path / "dev" / "secrets.yaml").unlink()
    failed(client.post(dev + "trash", headers=AUTH, json={"path": "a"}), "dev has no server.token", "refused: no server.token")
    failed(client.get(dev + "download?path=a", headers=AUTH), "dev has no server.token", "refused: no server.token")
    assert client.post("/api/agents/lili/nope/files/trash", headers=AUTH, json={"path": "a"}).status_code == 404


def test_v5_10_a_download_that_didnt_come_whole_is_an_error(her_world, tmp_path):
    client, servers = her_world
    servers.cut.add("prod")
    r = client.get(FILES + "download?path=readme.txt", headers=AUTH)
    assert (r.status_code, r.json()["detail"]) == (502, "prod: the file didn't come whole")
    assert _entries(tmp_path)[-1]["result"] == "failed: the file didn't come whole"


def test_v5_10_an_upload_that_breaks_off_sends_nothing_on(her_world, tmp_path):
    client, servers = her_world
    before, sent = _sandbox(tmp_path), []
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": FILES + "upload", "raw_path": (FILES + "upload").encode(), "query_string": b"path=notes&name=x.md",
             "headers": [(b"authorization", AUTH["Authorization"].encode()), (b"content-length", b"100")],
             "client": ("127.0.0.1", 1), "server": ("testserver", 80), "root_path": ""}
    parts = [{"type": "http.request", "body": b"half", "more_body": True}, {"type": "http.disconnect"}]

    async def receive():
        return parts.pop(0) if len(parts) > 1 else parts[0]

    async def send(message):
        sent.append(message)

    asyncio.run(client.app(scope, receive, send))
    assert _entries(tmp_path)[-1]["result"] == "failed: the upload broke off, nothing was sent on"
    assert _entries(tmp_path)[-1]["target"] == "notes/x.md" and servers.posts == [] and _sandbox(tmp_path) == before


# --- v5.9 LUMI-383: her thoughts, pictures, journal and files through the panel — over a real server -----------------


def _her(client, view, name="prod", **params):
    return client.get(f"/api/agents/lili/{name}/{view}", params=params, headers=AUTH)


def test_v5_9_the_four_views_read_the_servers_own_answers(her_world):
    from tests._admin_world import HER_JOURNAL, HER_NOTE, all_secret_values

    client, servers = her_world
    page = _her(client, "thoughts", kind=["think", "brief"], spoken="true", limit=1).json()["page"]
    assert [(i["when"], i["kind"], i["seeds"]) for i in page["items"]] == [("2026-11-10T12:15", "think", ["mood", "closeness"])]
    assert page["stats"]["total"] == 2 and page["kind_counts"] == {"think": 3, "wonder": 1, "brief": 1} and page["next"]
    older = _her(client, "thoughts", kind=["think", "brief"], spoken="true", limit=1, before=page["next"]).json()["page"]
    assert [i["kind"] for i in older["items"]] == ["brief"] and older["next"] is None
    assert [i["when"][:10] for i in _her(client, "thoughts", date="2026-11-09").json()["page"]["items"]] == ["2026-11-09", "2026-11-08"]
    days = _her(client, "journal").json()["page"]["days"]
    assert [(d["date"], d["mood"]) for d in days] == [("2026-11-10", "Тиха зосередженість."), ("2026-11-08", None), ("2026-10-31", None)]
    day = _her(client, "journal/2026-11-10").json()["page"]
    assert day["stamp"]["forecast"] == "Повільний день." and day["markdown"] == HER_JOURNAL["2026-11-10"]
    assert [(e["name"], e["kind"]) for e in _her(client, "files").json()["page"]["entries"] if not e["name"].startswith(".")] == [
        ("art", "dir"), ("notes", "dir"), ("plan.json", "file"), ("readme.txt", "file")]
    assert _her(client, "files/text", path="notes/дощ.md").json()["page"]["text"] == HER_NOTE
    raw = _her(client, "files/raw", path="art/window.png")
    assert raw.status_code == 200 and raw.headers["content-type"] == "image/png" and raw.content.startswith(b"\x89PNG")
    assert raw.headers["x-content-type-options"] == "nosniff" and raw.headers["cache-control"] == "no-store"
    assert servers.posts == [] and not any(s in raw.text for s in all_secret_values())


def test_v5_9_a_picture_says_how_it_was_made_as_far_as_it_is_recorded(her_world):
    client, _servers = her_world
    page = _her(client, "images").json()["page"]
    assert page["recorded_from"] == "2026-11-06T15:00:00+02:00" and page["total"] == 3
    got = {i["path"]: (i["made"], i["sent"], i["recorded"]) for i in page["items"]}
    assert got["art/window.png"] == ({"model": "gemini-2.5-flash-image", "origin": "turn", "channel": "telegram"}, ["2026-11-10T14:41:00+02:00"], True)
    assert got["art/night.png"] == (None, [], True) and got["art/june.png"] == (None, [], False)
    trash = _her(client, "images", trash="true").json()["page"]
    assert [(i["path"], i["from"], i["trashed"]) for i in trash["items"]] == [(".trash/2026-11-09/lost.png", "art/lost.png", "2026-11-09T10:00:00+02:00")]
    assert _her(client, "images", folder="notes").json()["page"]["items"] == []


def test_v5_10_a_picture_renamed_and_brought_back_from_the_panel_keeps_its_model_and_sendings(her_world, tmp_path):
    client, _servers = her_world

    def known(path, **params):
        # the panel reads the same record the server wrote: the fixture keeps the two apart
        (tmp_path / "prod" / "data" / "actions.jsonl").write_bytes((tmp_path / "server-prod" / "actions.jsonl").read_bytes())
        item = next(i for i in _her(client, "images", **params).json()["page"]["items"] if i["path"] == path)
        return item["made"] and item["made"]["model"], item["sent"], item["recorded"]

    def act(action, **body):
        r = client.post(FILES + action, headers=AUTH, json=body)
        assert r.status_code == 200, r.text
        return r.json()["to"]

    was = known("art/window.png")
    assert was == ("gemini-2.5-flash-image", ["2026-11-10T14:41:00+02:00"], True)
    new = act("rename", path="art/window.png", name="вікно.png")
    assert known(new) == was
    gone = act("trash", path=new)
    assert known(gone, trash="true") == was
    assert known(act("restore", path=gone)) == was


def test_v5_9_review_a_server_before_v5_9_has_no_trash_to_show(her_world, monkeypatch):
    """v5.8 doesn't know ``trash=true`` and answers with her pictures: never shown as thrown away."""
    from admin.client import InstanceClient

    client, _servers = her_world
    get = InstanceClient.get

    def v58(self, inst, path, params=(), **kw):
        answer = get(self, inst, path, [p for p in params if p[0] != "trash"], **kw)
        answer.body.pop("bytes")
        for item in answer.body["items"]:
            item.pop("ts")
        return answer

    monkeypatch.setattr(InstanceClient, "get", v58)
    page = _her(client, "images").json()["page"]
    assert page["total"] == 3 and not any({"made", "sent", "recorded"} & set(i) for i in page["items"])
    assert _her(client, "images", trash="true").json() == {"instance": "prod", "old": True, "error": None, "page": None}


def test_v5_9_a_thing_that_isnt_there_an_older_server_and_no_answer_are_three_answers(her_world):
    client, servers = her_world
    for view, params, status, line in (
            ("journal/2026-01-01", {}, 404, "2026-01-01"), ("journal/soon", {}, 422, "YYYY-MM-DD"), ("files", {"path": "nope"}, 404, "nope"),
            ("files", {"path": "../.."}, 422, ""), ("files/text", {"path": "art/window.png"}, 415, "art/window.png"),
            ("thoughts", {"limit": 0}, 422, ""), ("images", {"before": "%%"}, 422, ""), ("thoughts", {"spoken": "maybe"}, 422, "")):
        r = _her(client, view, **params)
        assert r.status_code == status and line in r.json()["detail"], (view, params, r.text)
    for path, status in (("readme.txt", 415), ("art/none.png", 404), ("../x.png", 400)):
        r = _her(client, "files/raw", path=path)
        assert r.status_code == status and r.json()["detail"] == "prod gave no picture"
    for view in ("thoughts", "images", "journal", "journal/2026-11-10", "files", "files/text"):
        assert _her(client, view, "dev", path="a.md").json() == {"instance": "dev", "old": True, "error": None, "page": None}, view
    servers.down.add("dev")
    assert _her(client, "journal", "dev").json()["error"] == "unreachable" and _her(client, "files/raw", "dev", path="a.png").status_code == 502
    for view in ("thoughts", "images", "journal", "files"):
        assert _her(client, view, "nope").status_code == 404
        assert client.get(f"/api/agents/lili/prod/{view}").status_code == 401


def test_v5_9_a_view_that_is_off_or_not_the_owners_says_so_in_the_servers_words(her_world, monkeypatch):
    import server.app as sa

    client, _servers = her_world
    monkeypatch.setattr(sa, "thoughts_served", lambda core: False)
    assert (_her(client, "thoughts").status_code, _her(client, "thoughts").json()["detail"]) == (404, "thoughts are not served")
    monkeypatch.setattr(sa, "may_read_journal", lambda user: False)
    assert (_her(client, "journal").status_code, _her(client, "journal").json()["detail"]) == (403, "the journal is the owner's")


def test_v5_9_nothing_is_written_by_the_four_views(her_world, tmp_path):
    client, _servers = her_world

    def snapshot():
        kept = [p for top in ("server-prod", "prod", "dev") for p in (tmp_path / top).rglob("*") if p.is_file() and "thumbs" not in p.parts]
        return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in kept}

    before = snapshot()
    for view, params in (("thoughts", {}), ("images", {}), ("images", {"trash": "true"}), ("journal", {}), ("journal/2026-11-10", {}),
                         ("files", {"path": "notes"}), ("files/text", {"path": "notes/дощ.md"}), ("files/raw", {"path": "art/june.png"}),
                         ("thumb", {"path": ".trash/2026-11-09/lost.png"})):
        assert _her(client, view, **params).status_code == 200, view
    assert snapshot() == before


# --- v5.11 LUMI-394: the review of the facts through the panel to a real server ------------------------------------------------
def _reviewed(client, state: str) -> dict:
    import time

    until = time.monotonic() + 10
    while (page := client.get("/api/agents/lili/prod/facts/review", headers=AUTH).json()["page"])["state"] != state:
        assert time.monotonic() < until, page
        time.sleep(0.01)
    return page


def test_v5_11_a_review_is_started_applied_and_undone_with_its_audit(her_world, tmp_path):
    client, servers = her_world
    url, facts = "/api/agents/lili/prod/facts/review", "/api/agents/lili/prod/facts?show=core"
    before = client.get(facts, headers=AUTH).json()["page"]
    asked = client.post(url, headers=AUTH, json={})
    assert asked.status_code == 422 and "type 'prod'" in asked.json()["detail"]
    assert _reviewed(client, "none")["next"]["facts"] == 5
    started = client.post(url, headers=AUTH, json={"confirm": "prod"})
    assert started.status_code == 200 and started.json()["state"] == "running" and started.json()["instance"] == "prod"
    page = _reviewed(client, "ready")
    done = client.post(f"{url}/apply", headers=AUTH, json={"id": page["review"]["id"], "drop": [3, 4], "core": [5, 2], "more": "x", "confirm": "prod"})
    assert done.status_code == 200 and (done.json()["obsolete"], done.json()["core"], done.json()["skipped"]) == (2, 2, [])
    assert [f["text"] for f in client.get(facts, headers=AUTH).json()["page"]["items"]] == ["ходить пішки", "любить дощ"]
    undone = client.post(f"{url}/undo", headers=AUTH, json={"confirm": "prod"})
    assert undone.status_code == 200 and undone.json()["counts"]["obsolete"] == 1
    assert client.get(facts, headers=AUTH).json()["page"] == before
    entries = [(e["action"], e["instance"], e["target"], e["result"].split(":")[0], e.get("changes")) for e in _entries(tmp_path)]
    estimate = f"${page['review']['estimate']:.2f}"
    assert entries[1:] == [
        ("facts review started", "prod", "facts", "done", {"model": "claude-opus-5-6", "facts": 5, "calls": 2, "estimate": estimate}),
        ("facts review applied", "prod", "facts", "done", {"obsolete": 2, "core": 2}),
        ("facts review undone", "prod", "facts", "done", {"restored": 4})]
    assert entries[0][:4] == ("facts review started", "prod", "facts", "refused")
    assert client.post("/api/audit/verify", headers=AUTH).json()["ok"] is True


def test_v5_11_a_refused_review_says_why_and_is_in_the_audit(her_world, tmp_path):
    client, servers = her_world
    url = "/api/agents/lili/prod/facts/review"

    def refused(path, status, **body):
        r = client.post(path, headers=AUTH, json=body)
        assert r.status_code == status, r.text
        return r.json()["detail"], _entries(tmp_path)[-1]

    for path, entry_name in (("/apply", "facts review applied"), ("/undo", "facts review undone")):  # every write on prod
        line, entry = refused(f"{url}{path}", 422, id="x", drop=[3])
        assert "type 'prod'" in line and (entry["action"], entry["result"]) == (entry_name, f"refused: {line}")
    line, entry = refused(f"{url}/undo", 422, confirm="prod")
    assert line == "no applied review to undo" and entry["result"] == f"refused: {line}"
    client.post(url, headers=AUTH, json={"confirm": "prod"})
    review = _reviewed(client, "ready")["review"]["id"]
    line, entry = refused(f"{url}/apply", 422, id="another", drop=[3], confirm="prod")
    assert "no longer the current one" in line and entry["changes"] == {"ticked drop": 1}
    line, _entry = refused(f"{url}/apply", 422, id=review, drop=["3"], confirm="prod")
    assert line
    servers.busy.add("prod")
    line, entry = refused(f"{url}/apply", 409, id=review, drop=[3], core=[5], confirm="prod")
    assert line == "prod is busy — a turn is running; try again" and entry["result"] == "refused: busy"
    assert entry["changes"] == {"ticked drop": 1, "ticked core": 1}
    servers.busy.clear()
    servers.slow.add("prod")
    line, entry = refused(f"{url}/apply", 502, id=review, drop=[3], confirm="prod")
    assert "didn't answer" in line and entry["result"] == "failed: no answer, it may be done"
    servers.slow.clear()
    for path in ("", "/apply", "/undo"):  # dev here is a server older than v5.11
        line, entry = refused(f"/api/agents/lili/dev/facts/review{path}", 502, id="x")
        assert line == "dev's server is older than v5.11" and entry["result"] == "refused: its server is older than v5.11"
    assert client.get("/api/agents/lili/dev/facts/review", headers=AUTH).json()["old"] is True


def test_v5_11_a_server_with_the_corrections_alone_is_an_older_one(her_world, tmp_path, monkeypatch):
    """v5.8 … v5.10: the path is there for POST alone — a GET is its 405, a start a correction it doesn't know."""
    from admin.client import Answer, InstanceClient

    client, _servers = her_world
    monkeypatch.setattr(InstanceClient, "get", lambda *a, **k: Answer(405, why="HTTP 405", detail="Method Not Allowed"))
    monkeypatch.setattr(InstanceClient, "post", lambda *a, **k: Answer(404, why="HTTP 404", detail="no such action"))
    assert client.get("/api/agents/lili/prod/facts/review", headers=AUTH).json() == {
        "instance": "prod", "old": True, "error": None, "page": None}
    r = client.post("/api/agents/lili/prod/facts/review", headers=AUTH, json={"confirm": "prod"})
    assert r.status_code == 502 and r.json()["detail"] == "prod's server is older than v5.11"
