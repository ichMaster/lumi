"""v5.3 LUMI-353 — the alert rules end to end: a fixture health run and container sample → the rules → the fake
sender → the alert history and the incident's events, and the owner's actions over the API (each one audit line).
No network, no Docker, no Telegram; the clock injected."""

from __future__ import annotations

from datetime import timedelta

from tests._admin_world import AUTH, PANEL_URL, alerts_world

RULES = """rules:
  - {id: any-check-red, kind: check, scope: [prod, dev], severity: critical}
  - {id: restart, kind: container, scope: [prod, dev], event: restart_or_oom, severity: critical, repeat_min: 30}
"""


def test_a_health_run_fires_the_rules_sends_one_message_and_lands_in_the_history_and_the_incident(tmp_path):
    client, alerts, sender, (cfg, runner, servers, health), t, run = alerts_world(tmp_path, RULES)
    run()  # all green; the first sample
    assert sender.sent == []
    died = (t[0] - timedelta(seconds=4)).isoformat(timespec="seconds")
    servers.down.add("dev")
    runner.samples[("dev", "server")] = {"state": "exited", "finished_at": died, "exit_code": 137, "oom_killed": True}
    run()
    incident = health.incidents.open["dev"].id
    [message] = sender.sent
    assert message.startswith("⚠ Lumi dev failing: server (") and "«any check red»; server OOM killed (exit 137) — " \
        "«a restart or an OOM kill»" in message  # two rules, one instance, one run: one message
    assert message.endswith(f"\n{PANEL_URL}/#/server/incidents?id={incident}")

    view = client.get("/api/alerts", headers=AUTH).json()
    assert view["on"] is True and view["failing"] == ["dev"] and view["problem"] is None
    assert [(f["rule"], f["incident"], f["sent"]) for f in view["firing"]] == [
        ("any-check-red", incident, True), ("restart", incident, True)]
    assert [(r["id"], r["words"], r["last_fired"]["scope"]) for r in view["rules"]] == [
        ("any-check-red", "any check red", "dev"), ("restart", "a restart or an OOM kill", "dev")]

    restart = next(f for f in view["firing"] if f["rule"] == "restart")
    r = client.post(f"/api/alerts/firing/{restart['id']}/ack", headers=AUTH)
    assert r.status_code == 200 and r.json()["acked"]
    r = client.post("/api/alerts/rules/restart/snooze", headers=AUTH, json={"until": "1h"})
    assert r.status_code == 200 and r.json()["snoozed_until"]
    assert client.post("/api/alerts/rules/restart/snooze", headers=AUTH, json={"until": "a week"}).status_code == 422
    assert client.post("/api/alerts/rules/nope/mute", headers=AUTH).status_code == 404
    assert client.post("/api/alerts/firing/nope/ack", headers=AUTH).status_code == 404
    assert client.post("/api/alerts/rules/any-check-red/mute", headers=AUTH).json()["muted"] is True
    assert client.post("/api/alerts/rules/any-check-red/unmute", headers=AUTH).json()["muted"] is False
    audit = client.get("/api/audit", headers=AUTH).json()["entries"]
    assert [(e["action"], e["target"]) for e in audit][:4] == [
        ("alert unmute", "any-check-red — any check red"), ("alert mute", "any-check-red — any check red"),
        ("alert snooze", "restart — a restart or an OOM kill"), ("alert ack", "restart — a restart or an OOM kill")]
    assert audit[3]["instance"] == "dev"

    servers.down.clear()
    runner.samples[("dev", "server")] = {"state": "running", "finished_at": died, "exit_code": 137,
                                         "oom_killed": True, "started_at": t[0].isoformat(timespec="seconds")}
    run(12)
    assert sender.sent[1:] == ["✓ Lumi dev recovered after 1 min — «any check red»",
                               "✓ Lumi dev recovered after 10 min — «a restart or an OOM kill»"]

    history = client.get("/api/alerts/history?days=30", headers=AUTH).json()["entries"]
    assert [(h["rule"], h["what"], h["sent"], h["incident"]) for h in reversed(history)] == [
        ("any-check-red", "failing", True, incident), ("restart", "failing", True, incident),
        ("any-check-red", "recovered", True, incident), ("restart", "recovered", True, incident)]
    assert next(h for h in history if h["rule"] == "restart")["ack"]  # its acknowledgement joined

    events = client.get(f"/api/incidents/{incident}", headers=AUTH).json()["events"]
    alerts_on_it = [(e["rule"], e["what"]) for e in events if e.get("kind") == "alert"]
    assert ("any-check-red", "failing") in alerts_on_it and ("restart", "failing") in alerts_on_it
    assert ("any-check-red", "recovered") in alerts_on_it


def test_no_alerts_yaml_is_v2_11_through_the_whole_loop(tmp_path):
    client, alerts, sender, (cfg, runner, servers, health), t, run = alerts_world(tmp_path)
    servers.down.add("prod")
    run(3)
    servers.down.clear()
    run()
    assert [m[:22] for m in sender.sent] == ["⚠ Lumi prod failing: s", "✓ Lumi prod recovered "]
    assert "«any check red»" in sender.sent[0] and not (cfg.home / "alerts.yaml").exists()
    servers.down.add("prod")  # again inside the 10 minutes: held, then sent when the window ends
    run(6)  # 15:04–15:09: the first message went at 15:00
    assert len(sender.sent) == 2
    run(1)
    assert len(sender.sent) == 3 and sender.sent[2].startswith("⚠ Lumi prod failing")
