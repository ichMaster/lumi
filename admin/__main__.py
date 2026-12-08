"""``python -m admin`` — the admin panel (v2.10): the registry + token, the Docker runner, the health loop, uvicorn.

Refuses before anything runs — like the server — on a bad configuration (its token, its registry) or a bind
outside LAN / Tailscale / loopback (inside the image the wildcard is allowed; compose publishes on the LAN address).
"""

from __future__ import annotations

import os
import sys


def main() -> None:  # pragma: no cover - process glue (uvicorn, the real Docker socket); the app is tested directly
    from datetime import datetime

    from admin import health as hl
    from admin import readers as rd
    from admin import rules as rl
    from admin.alerts import Alerts, TelegramSender
    from admin.app import create_app
    from admin.containers import DockerRunner
    from admin.registry import load
    from admin.samples import Samples
    from admin.usage import Rollups
    from core.envguard import in_container
    from server.__main__ import bind_problem

    cfg = load()
    if problem := bind_problem(cfg.host, container=in_container()):
        raise SystemExit(f"Lumi admin — {problem}")
    runner = DockerRunner({i.name: i.project for i in cfg.instances})
    sender = TelegramSender(cfg.alerts.token, cfg.alerts.chat_id) if cfg.alerts.off_reason is None else None

    def redact(_name: str, text: str) -> str:  # every instance's secrets, as the audit does (a line may name either)
        for inst in cfg.instances:
            text = rd.redactor(inst)(text)
        return text

    rollups = Rollups(cfg.home, cfg.instances)  # v5.1: closes each finished day's usage after a health run
    samples = Samples(cfg.home, runner, cfg.instances)  # v5.2: the containers and the box, GET only

    def incident_of(name: str) -> str | None:  # v5.3: the instance's open incident, for the message's link
        inc = health.incidents.open.get(name)
        return inc.id if inc is not None else None

    def model_failures(name: str) -> int | None:  # v5.3: a model rule's "or N failures in 1 h"
        inst = cfg.instance(name)
        return rd.errors(inst, now=datetime.now().astimezone())["model_failures_1h"] if inst is not None else None

    # v5.3 (LUMI-353): the rules of ~/lumi/admin/alerts.yaml (absent: the v2.11 behaviour), the state and history
    # LUMI-354: the log / usage / schedule rules read the instances' folders and the usage rollups
    alerts = Alerts(cfg.alerts, sender, redact=redact, home=cfg.home, known=rl.Known.of(cfg), incident_of=incident_of,
                    samples=samples, model_failures=model_failures, panel_url=os.environ.get("LUMI_ADMIN_URL"),
                    instances=cfg.instances, rollups=rollups)

    def after_run(latest: dict) -> None:
        samples.run()  # never raises; first, so a container rule sees this minute's sample
        app.state.watchers.run()  # v5.4: the audit's four watchers — never raises
        try:
            for event in alerts.observe(latest):  # v5.2: each alert sent or held goes on its incident
                health.incidents.record_alert(event)
        finally:
            rollups.run()  # never raises

    health = hl.HealthRunner(list(cfg.instances), cfg.home / "health.jsonl",
                             services=lambda inst: runner.list(inst.name), on_run=after_run, redact=redact,
                             events=samples.events_for, agent_lock=cfg.agent_lock)
    app = create_app(cfg, runner, health, alerts=alerts, rollups=rollups, samples=samples)
    import uvicorn

    print(f"Lumi admin on {cfg.host}:{cfg.port} — instances: {', '.join(i.name for i in cfg.instances)}",
          file=sys.stderr, flush=True)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="warning")


if __name__ == "__main__":
    main()
