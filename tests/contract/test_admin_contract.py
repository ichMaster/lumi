"""The admin panel's contract (ARCHITECTURE §Deployment — v2.10 LUMI-256, extended by v2.11 LUMI-263).

1. the admin token on every ``/api`` route (401 without it or with a wrong one);
2. no write path into a **data root** — every route is called over fixture instance folders, whose ``data/`` is
   fingerprinted unchanged (v2.11: the panel writes only ``settings.yaml`` / ``secrets.yaml`` / ``config-history/``);
3. no secret in any response **or in the audit log** — known secret values (the instances' ``secrets.yaml``, one
   planted into a log line, the admin token, and a value the panel itself sets) appear in no response body and not in
   ``audit.jsonl``;
4. an invalid value, a stale preview and an unconfirmed prod write never reach a file;
5. (v5.2) an incident's first red detail is redacted: a secret in a red check's detail never reaches the incidents;
6. (v5.2) the monitoring is read-only: the Docker seam issues **only GET** over a whole health run and sample;
7. (v5.2) no ``Env``, no ``Mounts``, no binds, no foreign label and no health-probe output of a container's inspect
   reaches ``/api/containers*``, ``/api/box``, ``/api/overview`` or the panel's container files;
8. (v5.2) no paid call but the button: a whole health run, the sampler and every GET route never call ``/v1/probe``
   and never send a POST to a server.
11. (v5.3) no secret in an alert: a secret in a red detail reaches no Telegram message, no line of the alert history,
    not the alert state, not ``/api/alerts`` or its history, and the owner's actions audit no secret.
12. (v5.3, LUMI-354) the back-test and the editor: no planted secret in a back-test answer (a log line carrying one)
    or in the editor's diff (a rule whose text is one); the editor writes ``alerts.yaml`` (and its audit line) and
    nothing else — never a data root — and a back-test writes nothing at all.
13. (v5.4, LUMI-357/358) the audit: no secret in an entry, its answer or an export; the watchers read Docker with GET
    only (``/events`` too), and no secret value reaches a watcher's entry or its cursor file (``audit-watch.json``) —
    a secret changed outside the panel is named, never shown; (LUMI-360) nor ``/api/events``' deploy and change rows
    or ``/api/settings/{instance}``'s ``outside`` marks (keys and times only).
14. (v5.5, LUMI-362) the models: the view names a provider's key as set or not, never its value; its GET reads only
    the instance's ``GET /v1/models`` (never a POST); a model switch on prod unconfirmed, without the provider's key
    or for a tier on another provider's client never reaches a file.
15. (v5.5, LUMI-363) the schedule: its GET reads only the instance's ``GET /v1/schedule`` (never a POST, never the
    turn lock); a row saved, reset or copied on prod unconfirmed, or an invalid row (an unquoted time, an unknown
    directive, a cron row in the form) never reaches a file; "run now" posts ``/v1/directive`` only from its button —
    never a data root, so the row's ``schedule.state`` is never stamped.
16. (v5.6, LUMI-368) her texts: a path outside the allowlist is a 404 before Docker or a file is asked; the release's
    text is one GET of the container's archive under ``/app/``; a text its loader refuses, a stale or an unconfirmed
    prod save never reaches a file; no text of hers in the audit.
"""

from __future__ import annotations

import hashlib
import re

import pytest
from fastapi.testclient import TestClient

from tests._admin_world import AUTH, all_secret_values, build_world

pytestmark = pytest.mark.usefixtures("roomy_admin_disk")  # the world's disk, never the host's (tests/conftest.py)

SET_SECRET = "tok-SET-BY-THE-PANEL-SECRET-4321"
# v5.5 (LUMI-363): a row the Schedule view's form adds
NEW_ROW = {"name": "night-muse", "directive": "think", "show": False, "enabled": True, "kind": "idle", "idle": "40m"}
CALLS = [
    ("GET", "/api/overview", None), ("GET", "/api/health", None), ("GET", "/api/services", None),
    ("POST", "/api/services/dev/server/restart", {}), ("POST", "/api/services/prod/server/restart", {}),
    ("POST", "/api/services/prod/server/restart", {"confirm": "prod"}),
    ("GET", "/api/usage?instance=prod", None), ("GET", "/api/usage?instance=dev&days=31", None),
    ("GET", "/api/logs?instance=prod&source=lumi", None), ("GET", "/api/logs?instance=dev&source=lumi", None),
    ("GET", "/api/logs?instance=dev&source=container:server", None),
    ("GET", "/api/logs?instance=prod&source=telegram-outbound&q=up", None),
    # v2.11 — "@dev" / "@prod" stand for that instance's current hashes (fetched just before the call)
    ("GET", "/api/settings/dev", None), ("GET", "/api/settings/prod", None),
    ("POST", "/api/settings/dev/preview", {"changes": {"memory.window": "30"}}),
    ("POST", "/api/settings/dev/apply", {"changes": {"memory.window": "30"}, "hashes": "@dev"}),
    ("POST", "/api/settings/prod/apply", {"changes": {"memory.window": "30"}, "hashes": "@prod"}),
    ("POST", "/api/secrets/dev", {"key": "telegram.token", "value": SET_SECRET}),
    ("POST", "/api/secrets/prod", {"key": "server.token", "value": SET_SECRET}),
    ("POST", "/api/secrets/dev", {"key": "providers.anthropic_api_key", "clear": True}),
    ("GET", "/api/history/dev", None), ("POST", "/api/history/dev/20990101-000000Z/rollback", {}),
    ("POST", "/api/history/dev/20990101-000000Z/preview", None),
    ("GET", "/api/sections/dev/schedule", None), ("GET", "/api/sections/prod/models", None),
    ("POST", "/api/sections/dev/schedule/preview", {"text": "- name: morning-brief\n  enabled: false\n"}),
    ("POST", "/api/sections/dev/schedule/apply", {"text": "- name: morning-brief\n  enabled: false\n",
                                                  "hashes": "@dev"}),
    ("GET", "/api/promote", None), ("POST", "/api/promote/preview", {"keys": ["memory.window", "server.token"]}),
    ("POST", "/api/promote/apply", {"keys": ["memory.window"], "hashes": "@prod"}),
    ("POST", "/api/promote/apply", {"keys": ["memory.window"], "hashes": "@prod", "confirm": "prod"}),
    ("GET", "/api/audit", None), ("GET", "/api/alerts", None),
    # v5.1 (LUMI-342) — the agent's usage and tools
    ("GET", "/api/agents", None), ("GET", "/api/agents/lili/usage?range=30d", None),
    ("GET", "/api/agents/lili/usage.csv?range=month", None), ("GET", "/api/agents/lili/tools?range=7d&tool=x", None),
    ("GET", "/api/agents/lili/prod/usage", None), ("GET", "/api/agents/lili/dev/tools", None),
    # v5.2 (LUMI-346) — the health history and the incidents
    ("GET", "/api/health?range=7d", None), ("GET", "/api/health?range=30d", None), ("GET", "/api/incidents", None),
    ("GET", "/api/incidents?instance=dev&range=90d", None), ("GET", "/api/incidents/dev-20990101-000000", None),
    # v5.2 (LUMI-347) — the containers and the box
    ("GET", "/api/containers", None), ("GET", "/api/containers/dev/server?range=7d", None),
    ("GET", "/api/containers/box/admin", None), ("GET", "/api/box", None), ("GET", "/api/box?range=7d", None),
    # v5.2 (LUMI-348) — the model probe: the panel's one paid call
    ("POST", "/api/health/dev/probe", None),
    # v5.2 (LUMI-350) — the last day's events
    ("GET", "/api/events", None), ("GET", "/api/events?hours=168", None),
    # v5.3 (LUMI-352) — the log explorer
    ("GET", "/api/logs/sources", None),
    ("GET", "/api/logs?src=prod-lumi,prod-mood,prod-tg-out,prod-ctr,dev-lumi,dev-ctr,box-panel,box-deploy&range=24h",
     None),
    ("GET", "/api/logs?src=prod-lumi,dev-lumi&range=24h&q=careless", None),
    ("GET", "/api/logs?src=dev-lumi&at=2026-11-10T14:10:00", None),
    ("GET", "/api/logs.txt?src=prod-lumi,dev-ctr&range=24h", None),
    ("GET", "/api/logs/stream?src=dev-lumi,dev-ctr", None),
    # v5.3 (LUMI-353) — the alert rules: the history and the owner's actions
    ("GET", "/api/alerts/history", None), ("GET", "/api/alerts/history?days=400", None),
    ("POST", "/api/alerts/firing/any-check-red.dev.20261110T1500/ack", None),
    ("POST", "/api/alerts/rules/any-check-red/snooze", {"until": "1h"}),
    ("POST", "/api/alerts/rules/any-check-red/mute", None), ("POST", "/api/alerts/rules/any-check-red/unmute", None),
    # v5.3 (LUMI-354) — the back-test and the rule editor
    ("POST", "/api/alerts/backtest", {"rule": {"id": "careless", "kind": "log", "scope": ["dev"], "level": "INFO",
                                               "text": "careless"}}),
    ("POST", "/api/alerts/rules/preview", {"rule": {"id": "x", "kind": "check", "scope": ["dev"]}}),
    ("POST", "/api/alerts/rules/apply", {"rule": {"id": "x", "kind": "check", "scope": ["dev"]}, "hash": "stale"}),
    ("POST", "/api/alerts/rules/any-check-red/off", None), ("POST", "/api/alerts/rules/any-check-red/on", None),
    # v5.5 (LUMI-362) — the models: the view, a profile saved (dev; prod unconfirmed), a switch now and a refused one
    ("GET", "/api/agents/lili/dev/models", None), ("GET", "/api/agents/lili/prod/models", None),
    ("POST", "/api/agents/lili/dev/models/save", {"profile": "anthropic"}),
    ("POST", "/api/agents/lili/prod/models/save", {"profile": "gemini"}),
    ("POST", "/api/agents/lili/dev/models/now", {"profile": "anthropic"}),
    ("POST", "/api/agents/lili/dev/models/now", {"role": "think", "provider": "anthropic", "model": "x"}),
    # v5.5 (LUMI-363) — the schedule: the view, a preview, a row saved (dev; prod unconfirmed), reset, copy, run now
    ("GET", "/api/agents/lili/dev/schedule", None), ("GET", "/api/agents/lili/prod/schedule", None),
    ("POST", "/api/agents/lili/dev/schedule/preview", {"row": NEW_ROW}),
    ("POST", "/api/agents/lili/dev/schedule/save", {"row": NEW_ROW, "preview": True}),
    ("POST", "/api/agents/lili/dev/schedule/save", {"row": NEW_ROW}),
    ("POST", "/api/agents/lili/prod/schedule/save", {"row": NEW_ROW}),
    ("POST", "/api/agents/lili/dev/schedule/reset", {"name": NEW_ROW["name"]}),
    ("POST", "/api/agents/lili/dev/schedule/copy", {"name": "catchup"}),
    ("POST", "/api/agents/lili/dev/schedule/catchup/run", {}),
    ("POST", "/api/agents/lili/prod/schedule/catchup/run", {}),
    # v5.6 (LUMI-368) — her texts: the list, one file, the check, a save (dev; prod unconfirmed), keep, copy, patch, reset
    ("GET", "/api/agents/lili/dev/texts", None), ("GET", "/api/agents/lili/prod/texts", None),
    ("GET", "/api/agents/lili/dev/texts/file?path=core/closeness.md", None),
    ("POST", "/api/agents/lili/dev/texts/check", {"path": "core/nudges.md", "text": "Просто тиша.\n"}),
    ("POST", "/api/agents/lili/dev/texts/save", {"path": "core/nudges.md", "text": "Просто тиша.\n", "preview": True}),
    ("POST", "/api/agents/lili/dev/texts/save", {"path": "core/nudges.md", "text": "Просто тиша.\n"}),
    ("POST", "/api/agents/lili/prod/texts/save", {"path": "core/nudges.md", "text": "Просто тиша.\n"}),
    ("POST", "/api/agents/lili/dev/texts/keep", {"path": "core/nudges.md"}),
    ("POST", "/api/agents/lili/dev/texts/copy", {"path": "core/nudges.md"}),
    ("GET", "/api/agents/lili/dev/texts/patch?path=core/nudges.md", None),
    ("POST", "/api/agents/lili/dev/texts/reset", {"path": "core/nudges.md"}),
    # v5.6 (LUMI-370) — the last turn's prompt
    ("GET", "/api/agents/lili/dev/prompt", None), ("GET", "/api/agents/lili/prod/prompt", None),
    # v5.7 (LUMI-373) — her state, the conversation, a picture's thumbnail
    ("GET", "/api/agents/lili/dev/state", None), ("GET", "/api/agents/lili/prod/state", None),
    ("GET", "/api/agents/lili/dev/history", None), ("GET", "/api/agents/lili/prod/history?q=x&all=true", None),
    ("GET", "/api/agents/lili/dev/thumb?path=art/window.png", None),
    # v5.8 (LUMI-378) — her memory: the summaries, the facts and a correction (an older server refuses it)
    ("GET", "/api/agents/lili/dev/summaries?tier=day&q=x", None), ("GET", "/api/agents/lili/prod/facts?show=core", None),
    ("GET", "/api/agents/lili/dev/facts", None),
    ("POST", "/api/agents/lili/dev/facts/correct", {"fact": "a", "text": SET_SECRET}),
    # v5.11 (LUMI-394) — the review of the facts: its view, the paid start, the apply and the undo (an older server refuses)
    ("GET", "/api/agents/lili/dev/facts/review", None), ("GET", "/api/agents/lili/prod/facts/review", None),
    ("POST", "/api/agents/lili/dev/facts/review", {}), ("POST", "/api/agents/lili/prod/facts/review", {"confirm": SET_SECRET}),
    ("POST", "/api/agents/lili/dev/facts/review/apply", {"id": SET_SECRET, "drop": [1]}),
    ("POST", "/api/agents/lili/dev/facts/review/undo", {}),
    ("POST", "/api/agents/lili/prod/facts/review/apply", {"id": "x", "drop": [1], "confirm": SET_SECRET}),
    ("POST", "/api/agents/lili/prod/facts/review/undo", {"confirm": SET_SECRET}),
    # v5.9 (LUMI-383) — her thoughts, pictures, journal and files, read-only
    ("GET", "/api/agents/lili/dev/thoughts?kind=think&spoken=true", None), ("GET", "/api/agents/lili/dev/images?trash=true", None),
    ("GET", "/api/agents/lili/dev/images", None), ("GET", "/api/agents/lili/dev/journal", None),
    ("GET", "/api/agents/lili/dev/journal/2026-12-01", None), ("GET", "/api/agents/lili/dev/files?path=notes", None),
    ("GET", "/api/agents/lili/dev/files/text?path=notes/a.md", None), ("GET", "/api/agents/lili/dev/files/raw?path=art/window.png", None),
    # v5.10 (LUMI-388) — the window's actions on her files, asked through the panel (an older server refuses them)
    ("POST", "/api/agents/lili/dev/files/upload?path=notes&name=a.md", None),
    ("GET", "/api/agents/lili/dev/files/download?path=notes/a.md", None),
    ("POST", "/api/agents/lili/dev/files/rename", {"path": "notes/a.md", "name": SET_SECRET}),
    ("POST", "/api/agents/lili/prod/files/trash", {"path": "notes/a.md"}),
    # v5.4 (LUMI-357) — the audit: its filters, its chain, its export (last, so the writes above are in it)
    ("GET", "/api/audit?source=panel&result=done&q=secret", None), ("GET", "/api/audit?instance=dev&limit=5", None),
    ("GET", "/api/audit?source=panel,outside&result=refused,failed", None), ("GET", "/api/events?hours=24", None),
    ("POST", "/api/audit/verify", None), ("GET", "/api/audit.csv", None), ("GET", "/api/audit.jsonl?instance=dev", None),
]


@pytest.fixture
def world(tmp_path):
    app, cfg, runner, servers, health = build_world(tmp_path)
    health.run_once()
    app.state.samples.run()
    return TestClient(app), app, cfg, tmp_path


def _fingerprint(root):
    return {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file()}


def _call(client, method, path, body, headers):
    if isinstance(body, dict) and isinstance(body.get("hashes"), str):
        name = body["hashes"].removeprefix("@")
        body = body | {"hashes": client.get(f"/api/settings/{name}", headers=AUTH).json()["hashes"]}
    return client.request(method, path, headers=headers, json=body)


def test_1_every_api_route_needs_the_token(world):
    client, app, *_ = world
    api_routes = {r.path for r in app.routes if getattr(r, "path", "").startswith("/api")}
    called = {path.split("?")[0] for _, path, _ in CALLS}
    templates = {"/api/services/{instance}/{service}/{action}": "/api/services/dev/server/restart",
                 "/api/settings/{instance}": "/api/settings/dev",
                 "/api/settings/{instance}/preview": "/api/settings/dev/preview",
                 "/api/settings/{instance}/apply": "/api/settings/dev/apply",
                 "/api/secrets/{instance}": "/api/secrets/dev", "/api/history/{instance}": "/api/history/dev",
                 "/api/history/{instance}/{ts}/rollback": "/api/history/dev/20990101-000000Z/rollback",
                 "/api/history/{instance}/{ts}/preview": "/api/history/dev/20990101-000000Z/preview",
                 "/api/sections/{instance}/{name}": "/api/sections/dev/schedule",
                 "/api/sections/{instance}/{name}/preview": "/api/sections/dev/schedule/preview",
                 "/api/sections/{instance}/{name}/apply": "/api/sections/dev/schedule/apply",
                 "/api/agents/{agent}/usage": "/api/agents/lili/usage",
                 "/api/agents/{agent}/usage.csv": "/api/agents/lili/usage.csv",
                 "/api/agents/{agent}/tools": "/api/agents/lili/tools",
                 "/api/agents/{agent}/{instance}/usage": "/api/agents/lili/prod/usage",
                 "/api/agents/{agent}/{instance}/tools": "/api/agents/lili/dev/tools",
                 "/api/agents/{agent}/{instance}/models": "/api/agents/lili/dev/models",
                 "/api/agents/{agent}/{instance}/models/save": "/api/agents/lili/dev/models/save",
                 "/api/agents/{agent}/{instance}/models/now": "/api/agents/lili/dev/models/now",
                 "/api/agents/{agent}/{instance}/schedule": "/api/agents/lili/dev/schedule",
                 "/api/agents/{agent}/{instance}/schedule/preview": "/api/agents/lili/dev/schedule/preview",
                 "/api/agents/{agent}/{instance}/schedule/save": "/api/agents/lili/dev/schedule/save",
                 "/api/agents/{agent}/{instance}/schedule/reset": "/api/agents/lili/dev/schedule/reset",
                 "/api/agents/{agent}/{instance}/schedule/copy": "/api/agents/lili/dev/schedule/copy",
                 "/api/agents/{agent}/{instance}/schedule/{name}/run": "/api/agents/lili/dev/schedule/catchup/run",
                 "/api/agents/{agent}/{instance}/texts": "/api/agents/lili/dev/texts",
                 **{f"/api/agents/{{agent}}/{{instance}}/{x}": f"/api/agents/lili/dev/{x}"
                    for x in ("prompt", "state", "history", "thumb", "summaries", "facts", "facts/review", "facts/review/apply",
                              "facts/review/undo", "thoughts", "images", "journal", "files", "files/text", "files/raw", "files/upload", "files/download")},
                 "/api/agents/{agent}/{instance}/files/{action}": "/api/agents/lili/dev/files/rename",
                 "/api/agents/{agent}/{instance}/journal/{date}": "/api/agents/lili/dev/journal/2026-12-01",
                 "/api/agents/{agent}/{instance}/facts/{action}": "/api/agents/lili/dev/facts/correct",
                 **{f"/api/agents/{{agent}}/{{instance}}/texts/{x}": f"/api/agents/lili/dev/texts/{x}"
                    for x in ("file", "check", "save", "reset", "keep", "copy", "patch")},
                 "/api/incidents/{incident_id}": "/api/incidents/dev-20990101-000000",
                 "/api/containers/{group}/{service}": "/api/containers/dev/server",
                 "/api/health/{instance}/probe": "/api/health/dev/probe",
                 "/api/alerts/firing/{firing_id}/ack": "/api/alerts/firing/any-check-red.dev.20261110T1500/ack",
                 "/api/alerts/rules/{rule_id}/snooze": "/api/alerts/rules/any-check-red/snooze",
                 "/api/alerts/rules/{rule_id}/mute": "/api/alerts/rules/any-check-red/mute",
                 "/api/alerts/rules/{rule_id}/unmute": "/api/alerts/rules/any-check-red/unmute",
                 "/api/alerts/rules/{rule_id}/on": "/api/alerts/rules/any-check-red/on",
                 "/api/alerts/rules/{rule_id}/off": "/api/alerts/rules/any-check-red/off"}
    assert {templates.get(r, r) for r in api_routes} <= called  # a new route must join CALLS (and this contract)
    for method, path, body in CALLS:
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic x"},
                        {"Authorization": AUTH["Authorization"] + "x"}):
            r = client.request(method, path, headers=headers, json=None if isinstance(body, dict) and
                               isinstance(body.get("hashes"), str) else body)
            assert r.status_code == 401, (method, path, headers)


def test_2_no_route_writes_into_a_data_root(world):
    client, _, cfg, _ = world
    before = {i.name: _fingerprint(i.data) for i in cfg.instances}
    for method, path, body in CALLS:
        _call(client, method, path, body, AUTH)
    assert {i.name: _fingerprint(i.data) for i in cfg.instances} == before


def test_2b_v5_10_her_files_change_only_on_the_server(tmp_path):
    """The panel has no way of its own into her sandbox: with a server that says "done" and does nothing, every file action
    leaves the data root byte for byte as it was."""
    from fastapi import FastAPI

    app, cfg, _runner, servers, _health = build_world(tmp_path)
    idle = FastAPI()
    asked = []

    @idle.api_route("/v1/files/{action}", methods=["GET", "POST"])
    def nothing(action: str) -> dict:
        asked.append(action)
        return {"path": "notes/a.md", "to": ".trash/2026-11-10/a.md", "size": 1}

    servers.apps["prod"] = TestClient(idle)
    data = cfg.instance("prod").data
    for rel in ("files/owner/notes/a.md", "files/owner/.trash/2026-11-09/b.md"):
        (data / rel).parent.mkdir(parents=True)
        (data / rel).write_text("її", encoding="utf-8")
    folders = {p for p in data.rglob("*")}
    before, client, url = _fingerprint(data), TestClient(app), "/api/agents/lili/prod/files/"
    for method, path, body in (("POST", "upload?path=notes&name=c.md", b"new"), ("GET", "download?path=notes/a.md", None),
                               ("POST", "rename", b'{"path": "notes/a.md", "name": "c.md"}'),
                               ("POST", "trash", b'{"path": "notes/a.md"}'),
                               ("POST", "restore", b'{"path": ".trash/2026-11-09/b.md"}')):
        r = client.request(method, url + path, headers=AUTH | {"Content-Type": "application/json"}, content=body)
        assert r.status_code == 200, (path, r.text)
    assert asked == ["upload", "download", "rename", "trash", "restore"]
    assert _fingerprint(data) == before and {p for p in data.rglob("*")} == folders


def test_3_no_secret_in_any_response_or_the_audit_log(world):
    client, _, cfg, _ = world
    secrets = all_secret_values() + [SET_SECRET]
    for method, path, body in CALLS + [("GET", "/", None), ("GET", "/healthz", None)]:
        r = _call(client, method, path, body, AUTH)
        leaked = [s for s in secrets if s in r.text]
        assert leaked == [], (method, path, leaked)
    assert SET_SECRET in (cfg.instance("dev").root / "secrets.yaml").read_text()  # the set really happened
    audit = (cfg.home / "audit.jsonl").read_text(encoding="utf-8")
    assert [s for s in secrets if s in audit] == [] and '"(secret)"' in audit


@pytest.mark.parametrize("path, body", [
    ("/api/settings/dev/apply", {"changes": {"memory.window": "0"}, "hashes": "@dev"}),
    ("/api/settings/dev/apply", {"changes": {"persona.think_show": "loud"}, "hashes": "@dev"}),
    ("/api/settings/dev/apply", {"changes": {"memory.window": "30"}, "hashes": {}}),
    ("/api/settings/prod/apply", {"changes": {"memory.window": "30"}, "hashes": "@prod"}),
    ("/api/settings/prod/apply", {"changes": {"memory.window": "30"}, "hashes": "@prod", "confirm": "yes"}),
    ("/api/secrets/prod", {"key": "server.token", "value": SET_SECRET}),
    ("/api/secrets/dev", {"key": "server.token", "value": " spaced "}),
    ("/api/sections/dev/schedule/apply", {"text": "- name: x\n  at: 19:00\n", "hashes": "@dev"}),
    ("/api/promote/apply", {"keys": ["memory.window"], "hashes": "@prod"}),
    ("/api/promote/apply", {"keys": ["server.token"], "hashes": "@prod", "confirm": "prod"}),
    ("/api/agents/lili/prod/models/save", {"profile": "gemini"}),  # v5.5: prod unconfirmed
    ("/api/agents/lili/dev/models/save", {"profile": "gemini"}),  # v5.5: dev has no Gemini key
    ("/api/agents/lili/dev/models/save", {"role": "think", "provider": "gemini", "model": "gemini-2.5-flash"}),
    ("/api/agents/lili/prod/schedule/save", {"row": NEW_ROW}),  # v5.5 LUMI-363: prod unconfirmed
    ("/api/agents/lili/prod/schedule/reset", {"name": "catchup"}),
    ("/api/agents/lili/dev/schedule/copy", {"name": "catchup"}),  # the write is prod's: unconfirmed
    ("/api/agents/lili/dev/schedule/save", {"row": NEW_ROW | {"kind": "at", "idle": None, "at": "25:00"}}),
    ("/api/agents/lili/dev/schedule/save", {"row": NEW_ROW | {"directive": "dance"}}),
    ("/api/agents/lili/dev/schedule/save", {"row": NEW_ROW | {"kind": "cron", "cron": "0 8 * * *"}}),
    ("/api/agents/lili/dev/schedule/save", {"row": NEW_ROW, "hashes": {"settings.yaml": "stale"}}),
    ("/api/agents/lili/prod/schedule/catchup/run", {}),  # a run on prod unconfirmed
    ("/api/agents/lili/prod/texts/save", {"path": "core/nudges.md", "text": "Тиша.\n"}),  # v5.6: prod unconfirmed
    ("/api/agents/lili/dev/texts/save", {"path": "core/closeness.md", "text": "## 1. далека\nстримано\n"}),
    ("/api/agents/lili/dev/texts/save", {"path": "core/nudges.md", "text": "Тиша.\n", "hashes": {"copy": "stale"}}),
    ("/api/agents/lili/dev/texts/reset", {"path": "core/nudges.md"}),  # the release's already
    ("/api/agents/lili/dev/texts/copy", {"path": "core/nudges.md", "confirm": "prod"}),  # dev has no copy
])
def test_4_an_invalid_stale_or_unconfirmed_write_never_reaches_a_file(world, path, body):
    client, _, cfg, _ = world
    before = {i.name: _fingerprint(i.root) for i in cfg.instances}
    r = _call(client, "POST", path, body, AUTH)
    assert r.status_code == 409, r.text
    assert {i.name: _fingerprint(i.root) for i in cfg.instances} == before


def test_5_v5_2_a_secret_in_a_red_detail_never_reaches_an_incident(world, monkeypatch):
    from admin import health as hl

    client, app, cfg, _ = world
    secret = all_secret_values()[0]  # prod's server token
    real = hl.evaluate

    def leaky(facts):
        out = real(facts)
        return [hl.CheckResult("server", hl.RED, f"down — {secret}") if r.name == "server" else r for r in out]

    monkeypatch.setattr(hl, "evaluate", leaky)
    runner = app.state.health
    runner.run_once()
    listing = client.get("/api/incidents", headers=AUTH)
    ids = [i["id"] for i in listing.json()["incidents"]]
    assert ids and secret not in listing.text
    for incident_id in ids:
        r = client.get(f"/api/incidents/{incident_id}", headers=AUTH)
        assert r.status_code == 200 and secret not in r.text and "•••" in r.text
    assert secret not in (cfg.home / "incidents-open.json").read_text(encoding="utf-8")


def _docker_world(tmp_path):
    """The world with the real runner over an in-memory Docker API (the seven containers, inspects with secrets)."""
    from admin import containers as ct
    from admin import health as hl
    from admin import samples as sm
    from admin.app import create_app
    from tests._admin_world import NOW, FakeDocker, redact_all, seven_containers

    _app, cfg, _runner, servers, _health = build_world(tmp_path)
    docker = FakeDocker()
    seven_containers(docker)
    docker.inspects["lumi-dev-server"]["State"]["Health"] = {"Status": "healthy", "Log": [{"Output": "PROBE-SECRET"}]}
    runner = ct.DockerRunner({i.name: i.project for i in cfg.instances}, docker)
    samples = sm.Samples(cfg.home, runner, cfg.instances, clock=lambda: NOW, proc=tmp_path / "no-proc")
    health = hl.HealthRunner(list(cfg.instances), cfg.home / "health.jsonl", http=servers,
                             services=lambda inst: runner.list(inst.name), clock=lambda: NOW,
                             redact=lambda _name, text: redact_all(cfg, text), events=samples.events_for,
                             on_run=lambda _latest: samples.run())
    app = create_app(cfg, runner, health, http=servers, post=servers.post, clock=lambda: NOW, background=False,
                     samples=samples)
    return TestClient(app), docker, health, cfg


def test_6_v5_2_the_monitoring_sends_docker_only_get_requests(tmp_path):
    client, docker, health, _cfg = _docker_world(tmp_path)
    health.run_once()  # the checks, then the sample (on_run)
    client.app.state.watchers.run()  # v5.4: the audit's watchers — the first run seeds, the second reads /events
    client.app.state.watchers.run()
    assert any(path.startswith("/events?") for _, path in docker.calls)
    docker.inspects["lumi-dev-server"]["State"].update(Status="exited", ExitCode=137, OOMKilled=True,
                                                         FinishedAt="2026-11-10T12:59:00Z")
    health.run_once()
    for path in ("/api/containers", "/api/containers/dev/server", "/api/box", "/api/overview", "/api/health"):
        assert client.get(path, headers=AUTH).status_code == 200, path
    assert docker.calls and {method for method, _ in docker.calls} == {"GET"}
    assert any("/stats?" in path for _, path in docker.calls)


def test_16_v5_6_a_release_text_is_one_docker_get_of_an_allowlisted_path_and_the_audit_keeps_no_text(tmp_path):
    from core.authored import BY_PATH, REPO_ROOT

    client, docker, _health, cfg = _docker_world(tmp_path)
    docker.files = {f"/app/{p}": (REPO_ROOT / p).read_bytes() for p in [*BY_PATH, "core/authored.py"]}
    for ins in docker.inspects.values():
        ins["Mounts"].append({"Source": "/home/ich/lumi/x/MOUNT-SECRET-0097", "Destination": "/settings/authored"})
    base = "/api/agents/lili/dev/texts"
    listing = client.get(base, headers=AUTH)
    assert listing.json()["release"] == "v5.1.0" and listing.json()["mounted"] is True
    assert "MOUNT-SECRET" not in listing.text and all(f["size"] for f in listing.json()["files"])
    archives = [p for _, p in docker.calls if "/archive?" in p]
    assert len(archives) == len(BY_PATH) + 1  # and one: whether the image's code reads the copies at all
    client.get(base, headers=AUTH)
    assert [p for _, p in docker.calls if "/archive?" in p] == archives  # an image's file never changes: read once
    assert {m for m, _ in docker.calls} == {"GET"}
    before = len(docker.calls)
    for path in ("core/config.py", "../secrets.yaml", "core/canon/../../secrets.yaml", "/etc/passwd",
                 "core/inner_voice_trace.md", ""):
        assert client.get(f"{base}/file", params={"path": path}, headers=AUTH).status_code == 404, path
        assert client.get(f"{base}/patch", params={"path": path}, headers=AUTH).status_code == 404, path
        for act in ("check", "save", "reset", "keep", "copy"):
            r = client.post(f"{base}/{act}", json={"path": path, "text": "x"}, headers=AUTH)
            assert r.status_code == 404, (act, path)
    assert len(docker.calls) == before  # nothing was asked of Docker
    r = client.post(f"{base}/save", json={"path": "core/nudges.md", "text": "ОСОБЛИВИЙ рядок\n"}, headers=AUTH)
    assert r.status_code == 200, r.text
    assert "ОСОБЛИВИЙ" not in (cfg.home / "audit.jsonl").read_text(encoding="utf-8")
    assert "ОСОБЛИВИЙ" not in "".join(p.read_text(encoding="utf-8") for p in cfg.home.glob("audit-watch*"))


def test_7_v5_2_no_env_mounts_or_foreign_label_of_an_inspect_reaches_a_response(tmp_path):
    from tests._admin_world import BIND_SECRET, ENV_SECRET, LABEL_SECRET, MOUNT_SECRET

    client, _docker, health, cfg = _docker_world(tmp_path)
    health.run_once()
    health.run_once()
    never = [ENV_SECRET, "ENV-SECRET-0099", LABEL_SECRET, MOUNT_SECRET, "MOUNT-SECRET", BIND_SECRET, "BIND-SECRET",
             "PROBE-SECRET", '"Env"', '"Mounts"', '"Binds"', "com.example.note"]
    for path in ("/api/containers", "/api/containers/dev/server", "/api/containers/dev/server?range=7d",
                 "/api/containers/box/admin", "/api/box", "/api/box?range=7d", "/api/overview", "/api/services",
                 "/api/incidents"):
        r = client.get(path, headers=AUTH)
        assert r.status_code == 200 and [s for s in never if s in r.text] == [], path
    for f in cfg.home.rglob("*"):
        if f.is_file():
            text = f.read_text(encoding="utf-8", errors="replace")
            assert [s for s in never if s in text] == [], f


def test_8_v5_2_no_health_run_sample_or_get_route_calls_the_probe_or_posts_to_a_server(tmp_path):
    from tests._admin_world import build_world

    app, _cfg, _runner, servers, health = build_world(tmp_path)
    client = TestClient(app)
    health.run_once()
    app.state.samples.run()
    for method, path, body in CALLS:
        if method == "GET":
            _call(client, method, path, body, AUTH)
    health.run_once()
    assert servers.posts == []
    assert not [u for u in servers.urls if "/v1/probe" in u]
    # only the reads: the two of v2.10, v5.5's models and schedule views, v5.6's prompt, v5.7's day, conversation and
    # thumbnail, v5.8's summaries and facts, v5.11's review of them, v5.9's thoughts, pictures, journal and files, v5.10's download — each a GET that
    # never takes the turn lock and calls no model
    assert {u.rsplit("/v1/", 1)[1].split("?")[0] for u in servers.urls} == {"health", "state", "models", "schedule", "prompt",
                                                                            "today", "history", "images/thumb", "summaries",
                                                                            "facts", "facts/review", "thoughts", "images", "journal",
                                                                            "journal/2026-12-01", "files", "files/text",
                                                                            "files/raw", "files/download"}
    assert [u for u in servers.urls if u.endswith("/v1/prompt")]
    assert [u for u in servers.urls if u.endswith("/v1/schedule")]  # the schedule's GET really read it


def test_9_v5_3_no_secret_in_a_log_view_a_live_tail_or_a_download(tmp_path):
    """Every secret — each instance's, the panel's token and the admin bot's — planted in every kind of source never
    leaves the explorer: the view (with and without a pattern), the download, the live tail."""
    import threading
    import time

    from admin import containers as ct
    from tests._admin_world import ADMIN_TOKEN

    app, cfg, runner, _servers, _health = build_world(tmp_path)
    client = TestClient(app)
    secrets = all_secret_values()
    planted = " ".join(secrets)
    for inst in cfg.instances:
        with (inst.data / "lumi.log").open("a", encoding="utf-8") as fh:
            fh.write(f"2026-11-10 14:40:00 ERROR lumi.x: kettle {planted}\nTraceback: {planted}\n")
        (inst.data / "mood.log").write_text(f"===== 2026-11-10 =====\nкеттл {planted}\n{planted}\n", encoding="utf-8")
        runner.log_lines[(inst.name, "server")] = [f"2026-11-10T12:41:00Z kettle {planted}"]
    runner.log_lines[(ct.PANEL_GROUP, ct.PANEL_SERVICE)] = [f"2026-11-10T12:42:00Z kettle {ADMIN_TOKEN}"]
    with (cfg.agent_lock.parent / "deploy.log").open("a", encoding="utf-8") as fh:
        fh.write(f"2026-11-10 14:43:00 kettle {planted}\n")
    every = "prod-lumi,prod-mood,prod-ctr,dev-lumi,dev-mood,dev-ctr,box-panel,box-deploy"
    for path in (f"/api/logs?src={every}&range=24h", f"/api/logs?src={every}&range=24h&q=kettle",
                 f"/api/logs?src={every}&at=2026-11-10T14:41:00", f"/api/logs.txt?src={every}&range=24h&q=kettle"):
        r = client.get(path, headers=AUTH)
        assert r.status_code == 200 and "kettle" in r.text, path
        assert [s for s in secrets if s in r.text] == [], path

    def write_later():
        time.sleep(0.1)
        with (cfg.instance("dev").data / "lumi.log").open("a", encoding="utf-8") as fh:
            fh.write(f"2026-11-10 15:00:01 ERROR lumi.x: fresh {planted}\n  {planted}\n")

    threading.Thread(target=write_later).start()
    r = client.get("/api/logs/stream?src=dev-lumi", headers=AUTH)
    assert "fresh" in r.text and [s for s in secrets if s in r.text] == []


def test_9c_v5_3_review_16_the_stream_begins_at_the_pages_newest_second(tmp_path):
    """`after` makes the first poll read back from that second: a line written before the stream opened still comes;
    without it the stream begins at now; a moment that isn't a time is refused."""
    app, cfg, _runner, _servers, _health = build_world(tmp_path)
    client = TestClient(app)
    with (cfg.instance("dev").data / "lumi.log").open("a", encoding="utf-8") as fh:
        fh.write("2026-11-10 14:59:30 ERROR lumi.x: written in the gap\n")
    r = client.get("/api/logs/stream?src=dev-lumi", headers=AUTH)
    assert r.status_code == 200 and "written in the gap" not in r.text
    r = client.get("/api/logs/stream", params={"src": "dev-lumi", "after": "2026-11-10T14:59:00+02:00"}, headers=AUTH)
    assert r.status_code == 200 and "written in the gap" in r.text
    r = client.get("/api/logs/stream", params={"src": "dev-lumi", "after": "yesterday"}, headers=AUTH)
    assert r.status_code == 422


def test_9d_v5_4_no_secret_in_an_audit_entry_its_answer_or_an_export(tmp_path):
    """A panel entry passes every redactor before it is written — the instances' secrets and the panel's own token;
    a line that carries one anyway (written by hand, or by a source that forgot) never leaves in an answer or an
    export; the chain still verifies over the redacted lines."""
    app, cfg, _runner, _servers, _health = build_world(tmp_path)
    client = TestClient(app)
    secrets = all_secret_values()
    r = client.post("/api/services/dev/server/fly", headers=AUTH | {"User-Agent": "Safari 18 - Mac"}, json={})
    assert r.status_code == 409  # refused — and audited, with its client
    app.state.audit.record("hand", "dev", secrets[0], changes={"server.token": [secrets[1], secrets[-1]]},
                           source="outside")
    line = (cfg.home / "audit.jsonl").read_text(encoding="utf-8")
    assert secrets[0] in line  # the planted line really carries them
    for path in ("/api/audit", "/api/audit?source=outside", "/api/audit.csv", "/api/audit.jsonl?instance=dev"):
        r = client.get(path, headers=AUTH)
        assert r.status_code == 200 and [s for s in secrets if s in r.text] == [], path
    [panel] = client.get("/api/audit?source=panel", headers=AUTH).json()["entries"]
    assert panel["client"]["browser"] == "Safari 18 - Mac" and panel["client"]["addr"]
    assert client.post("/api/audit/verify", headers=AUTH).json()["ok"] is True


def test_9e_v5_4_no_secret_value_in_a_watchers_entry_or_its_cursor_file(tmp_path):
    """LUMI-358: a secret rotated outside the panel, a deploy line and a window action that carry one — the entries
    name the key, the rest is redacted, and the cursor file keeps a secret's hash only."""
    import json

    from tests._admin_world import SECRETS

    app, cfg, _runner, _servers, _health = build_world(tmp_path)
    client = TestClient(app)
    watchers = app.state.watchers
    watchers.run()  # seeds
    dev = cfg.instance("dev")
    rotated = "sk-ROTATED-OUTSIDE-SECRET-0077"
    path = dev.root / "secrets.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(SECRETS["dev"]["providers.anthropic_api_key"], rotated),
                    encoding="utf-8")
    token = SECRETS["dev"]["server.token"]
    with (cfg.agent_lock.parent / "deploy.log").open("a", encoding="utf-8") as fh:
        fh.write(f"2026-11-10 14:58:00 dev: deploying {token} as sha-x (was y, containers)\n"
                 f"2026-11-10 14:59:00 dev: `docker compose pull --quiet {token}` failed: {token}\n")
    with (dev.data / "actions.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": "2026-11-10T14:59:00+02:00", "action": "upload", "path": f"n/{token}.md"}) + "\n")
    watchers.run()
    entries = client.get("/api/audit", headers=AUTH).json()["entries"]
    assert {e["source"] for e in entries} == {"outside", "agent", "window"}
    assert next(e for e in entries if e["source"] == "outside")["changes"] == {"providers.anthropic_api_key":
                                                                               "(secret)"}
    never = [*all_secret_values(), rotated]
    texts = [(cfg.home / name).read_text(encoding="utf-8") for name in ("audit.jsonl", "audit-watch.json")]
    texts += [client.get(p, headers=AUTH).text for p in ("/api/audit", "/api/audit.csv", "/api/audit.jsonl")]
    for text in texts:
        assert [s for s in never if s in text] == [], text[:300]


def test_9f_v5_4_no_secret_in_the_overview_s_deploys_and_changes_or_the_settings_outside_marks(tmp_path):
    """LUMI-360: a secret rotated outside the panel, a setting changed outside it, a deploy whose ref carries a secret —
    ``/api/events`` tells the deploy and the changes, ``/api/settings/dev`` marks the keys, and no secret value (old or
    new) is in either answer."""
    from tests._admin_world import SECRETS

    app, cfg, _runner, _servers, _health = build_world(tmp_path)
    client = TestClient(app)
    watchers = app.state.watchers
    watchers.run()  # seeds
    dev = cfg.instance("dev")
    rotated = "sk-ROTATED-OUTSIDE-SECRET-0078"
    path = dev.root / "secrets.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(SECRETS["dev"]["providers.anthropic_api_key"], rotated),
                    encoding="utf-8")
    with (dev.root / "settings.yaml").open("a", encoding="utf-8") as fh:
        fh.write("think_show: debug\n")
    token = SECRETS["dev"]["server.token"]
    with (cfg.agent_lock.parent / "deploy.log").open("a", encoding="utf-8") as fh:  # the world's clock is 15:00
        fh.write(f"2026-11-10 14:58:00 dev: deploying {token} as sha-x (was y, containers)\n"
                 f"2026-11-10 14:59:00 dev: `docker compose pull --quiet {token}` failed: {token}\n")
    watchers.run()
    events = client.get("/api/events?hours=24", headers=AUTH)
    view = client.get("/api/settings/dev", headers=AUTH)
    assert events.status_code == 200 and view.status_code == 200
    rows = events.json()["events"]
    assert {(r["kind"], r["source"]) for r in rows} >= {("deploy", "agent"), ("change", "outside")}
    assert next(r for r in rows if r["kind"] == "deploy")["result"] == "failed"
    outside = view.json()["outside"]
    assert set(outside) == {"providers.anthropic_api_key", "think_show"}
    never = [*all_secret_values(), rotated]
    for text in (events.text, view.text):
        assert [s for s in never if s in text] == [], text[:300]


def test_9b_v5_3_review_12_a_search_never_matches_inside_a_secret(tmp_path):
    """The search runs on the text as shown, so its count can't answer "does a line hold sk-…" a character at a time;
    the redacted mark itself is searchable."""
    app, cfg, runner, _servers, _health = build_world(tmp_path)
    client = TestClient(app)
    secret = max(all_secret_values(), key=len)
    with (cfg.instance("dev").data / "lumi.log").open("a", encoding="utf-8") as fh:
        fh.write(f"2026-11-10 14:40:00 ERROR lumi.x: kettle {secret}\n")
    for q in (secret, secret[:6], secret[-6:]):
        for regex in (False, True):
            r = client.get("/api/logs", params={"src": "dev-lumi", "range": "24h",
                                                "q": re.escape(q) if regex else q, "regex": regex}, headers=AUTH)
            assert r.status_code == 200 and r.json()["matches"] == 0, (q, regex)
    r = client.get("/api/logs", params={"src": "dev-lumi", "range": "24h", "q": "kettle •••"}, headers=AUTH)
    assert r.json()["matches"] == 1


def test_10b_v5_3_review_14_an_old_range_and_logs_around_read_their_own_container_lines(tmp_path):
    """Docker takes the tail first: without the range's end an old window got the newest 2,000 lines, all after it."""
    from admin import containers as ct

    app, cfg, runner, _servers, _health = build_world(tmp_path)
    client = TestClient(app)
    old = ["2026-11-08T08:30:00Z kettle from two days ago"]
    new = [f"2026-11-10T12:{m:02d}:{s:02d}Z today {m} {s}" for m in range(50) for s in range(0, 60, 1)][:ct.LOG_TAIL_MAX
                                                                                                         + 500]
    runner.log_lines[("dev", "server")] = old + new
    r = client.get("/api/logs", params={"src": "dev-ctr", "range": "custom", "from": "2026-11-08T10:00",
                                        "to": "2026-11-08T11:00"},
                   headers=AUTH)
    assert r.status_code == 200 and "kettle from two days ago" in r.text and "today" not in r.text
    r = client.get("/api/logs", params={"src": "dev-ctr", "at": "2026-11-08T10:31:00"}, headers=AUTH)
    assert r.status_code == 200 and "kettle from two days ago" in r.text


def test_10_v5_3_the_explorer_sends_docker_only_get_requests(tmp_path):
    client, docker, _health, _cfg = _docker_world(tmp_path)
    docker.logs["lumi-dev-server"] = b"2026-11-10T12:59:00Z serving\n"
    for path in ("/api/logs?src=dev-ctr,prod-ctr,box-panel&range=6h", "/api/logs.txt?src=dev-ctr&range=1h",
                 "/api/logs?src=dev-ctr&at=2026-11-10T14:59:00"):
        assert client.get(path, headers=AUTH).status_code == 200, path
    assert any("/logs?" in path for _, path in docker.calls)
    assert {method for method, _ in docker.calls} == {"GET"}


def test_11_v5_3_no_secret_in_an_alert_message_the_history_the_state_or_the_views(tmp_path, monkeypatch):
    """Every instance's secret in a red check's detail, placed where the cap would cut it: redacted before the cap,
    so no message, history line, state file, view or audit line carries one."""
    from admin import alerts as al
    from admin import health as hl
    from tests._admin_world import SECRETS, alerts_world

    client, _alerts, sender, (cfg, *_), _t, run = alerts_world(tmp_path)
    planted = [v for s in SECRETS.values() for v in s.values()]
    real = hl.evaluate

    def leaky(facts):
        out = real(facts)
        detail = "down — " + "x" * 90 + " " + " ".join(planted)
        return [hl.CheckResult("server", hl.RED, detail) if r.name == "server" else r for r in out]

    monkeypatch.setattr(hl, "evaluate", leaky)
    run(2)
    assert len(sender.sent) == 2 and all("«any check red»" in m for m in sender.sent)  # prod and dev
    texts = ["\n".join(sender.sent), (cfg.home / al.HISTORY_FILE).read_text(encoding="utf-8"),
             (cfg.home / al.STATE_FILE).read_text(encoding="utf-8")]
    view = client.get("/api/alerts", headers=AUTH)
    firing = view.json()["firing"]
    assert len(firing) == 2 and all(f["detail"].startswith("server (down — xx") for f in firing)
    texts += [view.text, client.get("/api/alerts/history", headers=AUTH).text]
    texts += [client.post(f"/api/alerts/firing/{f['id']}/ack", headers=AUTH).text for f in firing]
    texts.append(client.post("/api/alerts/rules/any-check-red/snooze", headers=AUTH, json={"until": "morning"}).text)
    texts.append(client.post("/api/alerts/rules/any-check-red/mute", headers=AUTH).text)
    texts.append((cfg.home / "audit.jsonl").read_text(encoding="utf-8"))
    for text in texts:
        assert [s for s in all_secret_values() if s in text] == [], text[:300]



def test_12_v5_3_the_backtest_and_the_editor_carry_no_secret_and_write_only_alerts_yaml(tmp_path):
    from tests._admin_world import SECRETS, alerts_world

    client, _alerts, sender, (cfg, *_), _t, run = alerts_world(tmp_path)
    run()
    dev_token = SECRETS["dev"]["server.token"]  # dev's lumi.log carries it in an INFO line at 14:10
    data = {i.name: _fingerprint(i.root) for i in cfg.instances}
    home = _fingerprint(cfg.home)

    careless = {"id": "careless", "kind": "log", "scope": ["dev"], "level": "INFO", "text": "careless"}
    bt = client.post("/api/alerts/backtest", headers=AUTH, json={"rule": careless})
    assert bt.status_code == 200 and bt.json()["fired"] == 1 and "a careless line with" in bt.text
    assert _fingerprint(cfg.home) == home and sender.sent == []  # a back-test writes nothing, sends nothing

    planted = careless | {"id": "planted", "text": dev_token}  # a secret typed into a rule's text
    texts = [bt.text]
    for path, body in (("/api/alerts/backtest", {"rule": planted}), ("/api/alerts/rules/preview", {"rule": planted})):
        texts.append(client.post(path, headers=AUTH, json=body).text)
    preview = client.post("/api/alerts/rules/preview", headers=AUTH, json={"rule": planted}).json()
    r = client.post("/api/alerts/rules/apply", headers=AUTH, json={"rule": planted, "hash": preview["hash"]})
    assert r.status_code == 200
    texts += [r.text, client.get("/api/alerts", headers=AUTH).text,
              client.post("/api/alerts/rules/planted/off", headers=AUTH).text,
              (cfg.home / "audit.jsonl").read_text(encoding="utf-8")]
    for text in texts:
        assert [s for s in all_secret_values() if s in text] == [], text[:300]

    changed = {k for k in set(home) | set(_fingerprint(cfg.home)) if home.get(k) != _fingerprint(cfg.home).get(k)}
    assert changed == {"alerts.yaml", "audit.jsonl", "audit-head.json"}  # the editor's one file, its audit lines and
    # the audit's head (v5.4)

    import json

    from admin import alerts as al
    from tests._admin_world import NOW

    with (cfg.home / al.HISTORY_FILE).open("a", encoding="utf-8") as fh:  # the rule's words, as a firing records them
        fh.write(json.dumps({"ts": NOW.isoformat(), "firing": "planted.dev.1", "rule": "planted",
                             "words": f"INFO containing «{dev_token}»", "scope": "dev", "what": "failing",
                             "sent": True, "why": None}) + "\n")
    r = client.get("/api/alerts/history?days=30", headers=AUTH)  # code review #19
    assert r.status_code == 200 and "planted.dev.1" in r.text
    assert [s for s in all_secret_values() if s in r.text] == []
    assert {i.name: _fingerprint(i.root) for i in cfg.instances} == data  # never an instance's folder
