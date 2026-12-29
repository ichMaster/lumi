"""The admin panel's FastAPI app (v2.10, LUMI-256; configure v2.11, LUMI-263): a JSON API + the static page.

Every ``/api`` route needs ``Authorization: Bearer <admin token>``; only ``/`` (the static page), ``/static/*`` and
``/healthz`` are open. The panel never runs the core and never writes a data root — it reads through
``admin/readers.py``, asks each server (``/v1/health``, ``/v1/state`` with its token), and drives containers through
the ``ContainerRunner`` seam, where a prod action needs the typed confirmation. No response carries a secret: the
log lines are redacted, and the server state is reduced to the fields the panel shows.

v2.11: the panel **writes** an instance's ``settings.yaml`` / ``secrets.yaml`` / ``config-history/`` through
``admin/edit.py`` (never ``data/``). Every write — and every service action — runs inside the deploy agent's lock
(``admin/guard.py``), needs ``prod`` typed on prod, restarts the instance's running services, and is audited
(``admin/audit.py``) whether it is done, refused or failed. Secrets are write-only.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import hmac
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from http.client import HTTPException as DockerProtocolError
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from admin import alerts as al
from admin import audit as au
from admin import client as cl
from admin import containers as ct
from admin import edit as ed
from admin import guard as gd
from admin import health as hl
from admin import history as hs
from admin import incidents as ic
from admin import logs as lg
from admin import models as md
from admin import pictures as pc
from admin import readers as rd
from admin import rules as rl
from admin import samples as sm
from admin import schedule as sd
from admin import texts as tx
from admin import usage as us
from admin import watchers as wt
from admin.alerts import Alerts
from admin.audit import AUDIT_FILE, Audit
from admin.registry import AdminConfig
from core import settings as st
from core.authored import BY_PATH as TEXTS
from core.authored import FOLDER as AUTHORED_FOLDER
from core.authored import normalize
from core.authored import tokens as text_tokens
from core.browse import BROWSE_MAX_PICTURE
from core.config import DEFAULT_SCHEDULE_PATH
from core.schedule import in_zone, load_state, merged_rows, row_problems
from core.scheduler import catch_up_occurrence

STATIC = Path(__file__).resolve().parent / "static"
READER = STATIC.parent.parent / "desktop" / "ui" / "reader.js"
INCIDENT_RANGES = {"30d": 30, "90d": 90}
FILE_UPLOAD_MAX = BROWSE_MAX_PICTURE  # v5.10: the largest file a server takes (core.actions: 10 MB)
FILE_DOWNLOAD_MAX = 50 * 1024 * 1024  # v5.10: and the largest it gives (server.app DOWNLOAD_MAX)
FILE_ASKED_MAX = 1000  # v5.10: characters of a refused action's path the audit keeps
FACT_ASKED_MAX = 600  # v5.8: characters of a refused fact's text the audit keeps (the server takes up to 500)
EVENT_HOURS_MAX = 168  # v5.2: /api/events looks back at most a week
LOG_STREAMS_MAX = 4  # v5.3: the live tails open at once
LOG_BEAT_S = 15.0  # v5.3: a comment on a quiet stream, so a proxy keeps it open
STATE_FIELDS = ("model", "provider", "profile", "mood", "theme", "session_id", "think_show", "stream_enabled")
BROWSER_MAX = 200  # v5.4: the most characters of a request's User-Agent an audit entry keeps
RUN_TIMEOUT_S = 300  # v5.5 review #11: a schedule row's Run now waits this long (a tool-using act runs past 90 s)
# v5.4 (LUMI-357): the client of the request being served — its address and browser — for its audit entry
_CLIENT: contextvars.ContextVar[dict | None] = contextvars.ContextVar("audit_client", default=None)


def _state_view(state: Any) -> dict[str, Any]:
    """The few fields of an instance's ``/v1/state`` the panel shows — never the whole payload."""
    if not isinstance(state, dict):
        return {}
    out = {k: state.get(k) for k in STATE_FIELDS}
    totals = state.get("totals") if isinstance(state.get("totals"), dict) else {}
    out["session_turns"] = totals.get("turns")
    return out


def _dict(payload: Any, key: str) -> dict:
    value = payload.get(key) if isinstance(payload, dict) else None
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise HTTPException(status_code=422, detail=f"{key} must be a mapping")
    return value


# v5.8 (LUMI-378): a correction of the facts → its audit entry
FACT_ENTRIES = {"add": "fact added", "correct": "fact corrected", "obsolete": "fact obsolete", "restore": "fact restored",
                "pin": "fact pinned", "unpin": "fact unpinned"}


def fact_changes(before: Any, after: Any) -> dict[str, Any]:
    """What the audit keeps of a correction made: ``text``, ``confidence`` and ``core`` — ``[old, new]`` where it changed,
    else the value (``core`` only when it changed or a new fact went into the identity core)."""
    before, after = before if isinstance(before, dict) else {}, after if isinstance(after, dict) else {}
    out = {k: [before[k], after.get(k)] if before and before.get(k) != after.get(k) else after.get(k)
           for k in ("text", "confidence", "core")}
    if not isinstance(out["core"], list) and (before or not out["core"]):
        del out["core"]
    return out


def fact_asked(asked: dict[str, Any]) -> dict[str, Any]:
    """What the audit keeps of a correction that was not made: what was asked, its texts cut."""
    def cut(value: Any) -> Any:  # a broken character would keep the entry out of the log (code review #19)
        return value if isinstance(value, bool | int | float) else str(value)[:FACT_ASKED_MAX].encode("utf-8", "replace").decode("utf-8")

    fact, text = asked.get("fact"), asked.get("text")
    out = {"text": [cut(fact), cut(text)] if fact and text and fact != text else cut(text or fact or "")}
    return out | {k: cut(asked[k]) for k in ("confidence", "core") if k in asked}


# v5.10 (LUMI-388): an action on her files, by the window's names; a refusal's status → the panel's
FILE_ACTIONS = ("rename", "trash", "restore")
FILE_REFUSED = {400: 422, 403: 403, 404: 404, 409: 409, 413: 413, 415: 415, 422: 422}


def file_target(path: str, to: str = "") -> str:
    """An action's target in the audit, as the window's lines have it: the path, or ``path → to``."""
    return (f"{path} → {to}" if to else path)[:FILE_ASKED_MAX].encode("utf-8", "replace").decode("utf-8")


def file_beside(folder: str, name: str) -> str:
    """The path of ``name`` in ``folder`` (``""``: the sandbox's root)."""
    return f"{folder.rstrip('/')}/{name}" if folder.strip("/ ") else name


def _str(payload: Any, key: str) -> str | None:
    value = payload.get(key) if isinstance(payload, dict) else None
    if value is not None and not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"{key} must be text")
    return value


def create_app(cfg: AdminConfig, runner: ct.ContainerRunner, health: hl.HealthRunner, *,
               http: hl.Http = hl.urllib_http, post: hl.Http = hl.urllib_post,
               clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
               background: bool = True, proc: Path = Path("/proc"), audit: Audit | None = None,
               alerts: Alerts | None = None, rollups: us.Rollups | None = None,
               samples: sm.Samples | None = None, log_poll_s: float = 1.0,
               log_stream_max_s: float = 3600.0, watchers: wt.Watchers | None = None,
               raw: cl.Raw = hl.urllib_raw, file: cl.File = hl.urllib_file) -> FastAPI:
    audit = audit or Audit(cfg.home / AUDIT_FILE, clock=clock)
    # v5.4 (LUMI-358): the four watchers — run after each health run; the panel's own writes teach the outside one
    watchers = watchers or wt.Watchers(cfg, audit, runner, clock=clock, redact=lambda text: redact_logs(text))
    owner_api = cl.InstanceClient(http, raw, post, file)  # v5.7: an instance's owner routes, its token on this side only
    rollups = rollups or us.Rollups(cfg.home, cfg.instances, clock=clock)  # v5.1: the usage + tool rollups
    samples = samples or sm.Samples(cfg.home, runner, cfg.instances, clock=clock, proc=proc)  # v5.2: the containers
    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(health.loop()) if background else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()

    app = FastAPI(title="Lumi admin", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.samples = samples
    app.state.audit = audit  # v5.4: the stream the watchers and the tests write too
    if alerts is not None and alerts.audit is None:
        alerts.audit = audit  # v5.4 (LUMI-359): the change rules read the panel's audit
    app.state.watchers = watchers  # v5.4: `python -m admin` runs them after each health run

    def require_token(authorization: str = Header(default="")) -> None:
        scheme, _, given = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), cfg.token.encode()):
            raise HTTPException(status_code=401, detail="the admin token is missing or wrong")

    async def note_client(request: Request) -> None:
        """v5.4: the request's address and browser, for the audit entry an action writes. An ``async`` dependency, so
        the value is set in the request's own context and a sync route (run in a thread) sees it."""
        _CLIENT.set({"addr": request.client.host if request.client else None,
                     "browser": request.headers.get("user-agent", "")[:BROWSER_MAX]})

    guarded = [Depends(require_token), Depends(note_client)]

    def instance_or_404(name: str) -> rd.Instance:
        inst = cfg.instance(name)
        if inst is None:
            raise HTTPException(status_code=404, detail=f"unknown instance {name!r}")
        return inst

    # --- open ---------------------------------------------------------------------------------------------------

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/static/reader.js")
    def reader_js() -> FileResponse:
        """v5.9: her markdown's renderer — the window's own file, not a copy of it."""
        return FileResponse(READER, media_type="text/javascript")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # --- the API (the token on every route) ---------------------------------------------------------------------

    def alerts_status() -> dict:
        return alerts.status() if alerts is not None else {"on": False, "why": cfg.alerts.off_reason or "alerts are off",
                                                           "instances": list(cfg.alerts.instances), "last_sent": {}}

    @app.get("/api/overview", dependencies=guarded)
    def overview() -> dict:
        """v2.10 the instances side by side and the box; v5.1 adds what the shell's cards draw: each instance's latest
        checks (name, status, detail — no history), its server's port (for "can't reach" lines) and the alerts'
        on / off (v5.3: the firing alerts themselves are ``/api/alerts``'s)."""
        now = clock()
        out = []
        for inst in cfg.instances:
            status, body, ms = http(f"{inst.url}/v1/health", {})
            healthy = status == 200 and isinstance(body, dict)
            state: dict = {}
            token = rd.server_token(inst)
            if healthy and token:
                s_status, s_body, _ = http(f"{inst.url}/v1/state", {"Authorization": f"Bearer {token}"})
                state = _state_view(s_body) if s_status == 200 else {}
            services = runner.list(inst.name)
            server = services.get("server", {})
            usage = rd.usage(inst, now=now, days=1)
            out.append({
                "name": inst.name,
                "up": healthy and server.get("state") in ("running", None),
                "version": body.get("version") if healthy else None,
                "health_ms": round(ms) if healthy else None,
                "image": server.get("image"),
                "uptime_s": server.get("uptime_s"),
                "restarts": {name: info.get("restart_count") for name, info in services.items()},
                "services": {name: info.get("state") for name, info in services.items()},
                "state": state,
                "mood_today": rd.mood_today(inst, today=now.date().isoformat()),
                "turns_today": usage["turns_today"],
                "today": usage["today"],
                "latency": usage["latency"],
                "last_turn_age_s": usage["last_turn_age_s"],
                "errors": rd.errors(inst, now=now),
                "data_size": rd.data_size(inst),
                "port": urlsplit(inst.url).port,
                "checks": [{"name": r.name, "status": r.status, "detail": r.detail}
                           for r in health.latest.get(inst.name, [])],
            })
        status = alerts_status()
        running, total = samples.running()
        return {"now": now.isoformat(timespec="seconds"), "instances": out,
                "box": rd.box([i.root for i in cfg.instances], proc=proc) | {"running": running, "total": total},
                "alerts": {k: status.get(k) for k in ("on", "why", "instances")}}

    @app.get("/api/health", dependencies=guarded)
    def health_view(range: str = "24h") -> dict:  # noqa: A002 — the query's own name
        """v5.2: the latest checks with each one's strip and uptime over the range, and each instance's summary."""
        if range not in hs.RANGES:
            raise HTTPException(status_code=422, detail=f"range must be one of {', '.join(hs.RANGES)}")
        return health.snapshot(range)

    # --- v5.2: incidents (LUMI-346) ----------------------------------------------------------------------------------

    @app.get("/api/incidents", dependencies=guarded)
    def incidents(instance: str | None = None, range: str = "30d") -> dict:  # noqa: A002
        if instance:
            instance_or_404(instance)
        days = INCIDENT_RANGES.get(range)
        if days is None:
            raise HTTPException(status_code=422, detail=f"range must be one of {', '.join(INCIDENT_RANGES)}")
        return {"incidents": health.incidents.listing(instance=instance or None, days=days, now=clock()),
                "range": range}

    @app.get("/api/incidents/{incident_id}", dependencies=guarded)
    def incident(incident_id: str) -> dict:
        found = health.incidents.get(incident_id, clock())
        if found is None:
            raise HTTPException(status_code=404, detail=f"unknown incident {incident_id!r}")
        return found

    @app.get("/api/events", dependencies=guarded)
    def events(hours: int = 24) -> dict:
        """v5.2 (LUMI-350): the last ``hours``' incidents, container deaths and restarts, and alerts; v5.4 (LUMI-360) the
        deploys and the changes from the audit — newest first."""
        if not 1 <= hours <= EVENT_HOURS_MAX:
            raise HTTPException(status_code=422, detail=f"hours must be 1–{EVENT_HOURS_MAX}")
        now = clock()
        since = now - timedelta(hours=hours)
        changes = audit.entries(start=since, end=now, limit=au.READ_MAX)[0]  # v5.4: the deploys and the changes
        rows = ic.feed(health.incidents.all(), samples.events(since=since), since=since, now=now,
                       audit_entries=changes)
        return scrub({"hours": hours, "events": rows})

    # --- v5.2: the containers and the box (LUMI-347) -------------------------------------------------------------

    def sample_range_or_422(name: str) -> str:
        if name not in sm.RANGES:
            raise HTTPException(status_code=422, detail=f"range must be one of {', '.join(sm.RANGES)}")
        return name

    @app.get("/api/containers", dependencies=guarded)
    def containers() -> dict:
        return samples.containers_view(clock())

    @app.get("/api/containers/{group}/{service}", dependencies=guarded)
    def container(group: str, service: str, range: str = "24h") -> dict:  # noqa: A002 — the query's own name
        sample_range_or_422(range)
        found = samples.container_view(group, service, range, clock())
        if found is None:
            raise HTTPException(status_code=404, detail=f"unknown container {group}/{service}")
        return found

    @app.get("/api/box", dependencies=guarded)
    def box(range: str = "24h") -> dict:  # noqa: A002
        return samples.box_view(sample_range_or_422(range), clock())

    @app.get("/api/services", dependencies=guarded)
    def services() -> dict:
        return {inst.name: runner.list(inst.name) for inst in cfg.instances}

    def redact_all(text: str) -> str:
        for inst in cfg.instances:
            text = rd.redactor(inst)(text)
        return text

    def record(action: str, instance: str | None, target: str, result: str, changes: dict | None = None) -> None:
        """A panel entry: its client from the request, every secret — the instances' and the panel's own — out."""
        audit.record(action, instance, target, changes=changes, result=result, redact=redact_logs,
                     client=_CLIENT.get())

    @app.post("/api/services/{instance}/{service}/{action}", dependencies=guarded)
    def act(instance: str, service: str, action: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        instance_or_404(instance)
        confirm = _str(payload, "confirm")
        try:
            with gd.agent_lock(cfg.agent_lock):
                out = runner.act(instance, service, action, confirm)
        except (ct.Refused, gd.Busy) as exc:
            record(action, instance, service, f"refused: {exc}")
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except (OSError, ValueError, DockerProtocolError) as exc:  # code review #2: every Docker error
            record(action, instance, service, f"failed: docker: {exc}")
            raise HTTPException(status_code=502, detail=f"docker: {exc}") from None
        record(action, instance, service, "done")
        return out

    # --- v2.11: configure (every write audited, lock-guarded, prod confirmed) -----------------------------------

    def restart_running(instance: str, confirm: str | None) -> dict[str, str]:
        """Restart the instance's running services so they read the new files; a stopped one stays stopped. The files
        are already written here, so every Docker error is that service's ``failed: …`` — never an exception that
        would skip the audit line (code review #2)."""
        out: dict[str, str] = {}
        try:
            states = runner.list(instance)
        except Exception as exc:  # noqa: BLE001 — reported per service, never raised past the written files
            return {s: f"failed: docker: {exc}" for s in ct.SERVICES}
        for service in ct.SERVICES:
            state = (states.get(service) or {}).get("state")
            if state in (None, "unknown"):
                out[service] = "failed: Docker can't say whether it runs — restart it from Services"
                continue
            if state != "running":
                out[service] = "not running — reads the new settings when started"
                continue
            try:
                runner.act(instance, service, "restart", confirm)
                out[service] = "restarted"
            except Exception as exc:  # noqa: BLE001 — as above
                out[service] = f"failed: {exc}"
        return out

    def write(inst: rd.Instance, action: str, target: str, confirm: str | None,
              build: Callable[[], ed.Plan | tx.TextPlan], expect: dict | None) -> dict:
        """Confirm (prod) → the agent lock → plan → apply (history first) → restart → audit; a refusal is a 409."""
        try:
            ed.check_confirm(inst.name, confirm, f"this {action}")
            with gd.agent_lock(cfg.agent_lock):
                plan = build()
                if not plan.ok:
                    raise ed.EditError("; ".join(plan.public()["problems"]))
                with watchers.panel_write(inst):  # v5.4: an outside change first, then this write as known
                    result = plan.write(expect)
                restarted = restart_running(inst.name, confirm) if result["restart"] else {}
        except (ed.EditError, gd.Busy) as exc:
            record(action, inst.name, target, f"refused: {exc}")
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except OSError as exc:
            record(action, inst.name, target, f"failed: {exc.strerror or type(exc).__name__}")
            raise HTTPException(status_code=502, detail=f"the write failed: {exc.strerror or exc}") from None
        failed = {s: r for s, r in restarted.items() if r.startswith("failed")}
        record(action, inst.name, target, "done" + (f"; restart {failed}" if failed else ""), result["changes"])
        return result | {"restarted": restarted}

    # --- v5.2: the model probe (LUMI-348) — the panel's one paid call, behind the button that names it --------------

    def _text(value: Any) -> str | None:
        return str(value)[:120] if isinstance(value, str) and value else None

    @app.post("/api/health/{instance}/probe", dependencies=guarded)
    def probe(instance: str) -> dict:
        """One call to the instance's reply model through its server (``POST /v1/probe`` with its token, read here and
        never returned): a ``probe`` row in ``health.jsonl``, one audit line, the result. No typed confirmation — the
        button says it costs one call. A probe already running there → 409."""
        inst = instance_or_404(instance)
        token = rd.server_token(inst)
        if not token:
            raise HTTPException(status_code=409, detail=f"{inst.name} has no server.token to probe with")
        status, body, _ms = post(f"{inst.url.rstrip('/')}/v1/probe", {"Authorization": f"Bearer {token}"})
        if status == 409:
            raise HTTPException(status_code=409, detail=f"a probe is already running on {inst.name}")
        if status == 200 and isinstance(body, dict):
            ms = body.get("ms")
            result = {"ok": body.get("ok") is True, "model": _text(body.get("model")),
                      "ms": int(ms) if isinstance(ms, (int, float)) and not isinstance(ms, bool) else None,
                      "answer": redact_all(str(body.get("answer") or ""))[:80], "error": _text(body.get("error"))}
        else:
            result = {"ok": False, "model": None, "ms": None, "answer": "",
                      "error": f"HTTP {status}" if status else "unreachable"}
        stamp = clock().isoformat(timespec="seconds")
        health.store.add({"ts": stamp, "instance": inst.name,
                          "probe": {k: result[k] for k in ("ok", "model", "ms", "error")}})
        record("probe", inst.name, "model", "done" if result["ok"] else "failed")
        return result | {"ts": stamp}

    @app.get("/api/settings/{instance}", dependencies=guarded)
    def settings_view(instance: str) -> dict:
        inst = instance_or_404(instance)
        outside = wt.outside_marks(audit.entries(instance=inst.name, limit=au.READ_MAX)[0])  # v5.4: keys + times only
        return ed.view(inst.root) | {"instance": inst.name, "deploy_busy": gd.agent_busy(cfg.agent_lock),
                                     "outside": scrub(outside)}

    @app.post("/api/settings/{instance}/preview", dependencies=guarded)
    def settings_preview(instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        return ed.plan_settings(instance_or_404(instance).root, _dict(payload, "changes")).public()

    @app.post("/api/settings/{instance}/apply", dependencies=guarded)
    def settings_apply(instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        inst = instance_or_404(instance)
        changes = _dict(payload, "changes")
        return write(inst, "settings", ", ".join(changes), _str(payload, "confirm"),
                     lambda: ed.plan_settings(inst.root, changes), _dict(payload, "hashes"))

    @app.post("/api/secrets/{instance}", dependencies=guarded)
    def secret_set(instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        inst = instance_or_404(instance)
        key = _str(payload, "key") or ""
        value = None if payload.get("clear") is True else _str(payload, "value")
        if value is None and payload.get("clear") is not True:
            raise HTTPException(status_code=422, detail="give a value, or clear: true")
        out = write(inst, "secret clear" if value is None else "secret set", key, _str(payload, "confirm"),
                    lambda: ed.plan_secret(inst.root, key, value), _dict(payload, "hashes") or None)
        name = st.lookup(key).key  # the write succeeded, so the key is a known secret
        shown = next(s for g in ed.view(inst.root)["groups"] for s in g["settings"] if s["key"] == name)
        return out | {"secret": {"key": name, "set": shown["set"], "last4": shown["last4"]}}

    @app.get("/api/history/{instance}", dependencies=guarded)
    def history(instance: str, limit: int = Query(default=50, ge=1, le=200)) -> dict:
        return {"entries": ed.history(instance_or_404(instance).root, limit)}

    def rollback_or_404(inst: rd.Instance, ts: str) -> Callable[[], ed.Plan | tx.TextPlan]:
        """What builds the rollback's plan: the settings files' — or, v5.6, one of her texts'."""
        try:
            path = tx.entry_path(inst.root, ts)
            if path is None:
                ed.plan_rollback(inst.root, ts)
        except ed.EditError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        if path is None:
            return lambda: ed.plan_rollback(inst.root, ts)
        return text_build(inst, path, lambda release: tx.plan_rollback(inst.root, ts, release))

    @app.post("/api/history/{instance}/{ts}/preview", dependencies=guarded)
    def rollback_preview(instance: str, ts: str) -> dict:
        """What a rollback would do — the diff, and the later changes it also undoes (code review #1)."""
        build = rollback_or_404(instance_or_404(instance), ts)
        try:
            return scrub(build().public())
        except ed.EditError as exc:  # a text's: Docker can't give the release's
            raise HTTPException(status_code=409, detail=str(exc)) from None

    @app.post("/api/history/{instance}/{ts}/rollback", dependencies=guarded)
    def rollback(instance: str, ts: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        inst = instance_or_404(instance)
        return write(inst, "rollback", ts, _str(payload, "confirm"), rollback_or_404(inst, ts),
                     _dict(payload, "hashes") or None)

    def section_or_404(name: str) -> str:
        if name not in st.STRUCTURED:
            raise HTTPException(status_code=404, detail=f"unknown section {name!r}")
        return name

    @app.get("/api/sections/{instance}/{name}", dependencies=guarded)
    def section_view(instance: str, name: str) -> dict:
        inst, name = instance_or_404(instance), section_or_404(name)
        return {"name": name, "text": ed.section_text(inst.root, name), "merged": ed.merged_section(inst.root, name),
                "hashes": ed.hashes(ed.read_files(inst.root))}

    def section_build(root: Path, name: str, text: str | None) -> ed.Plan:
        """The section's plan; the schedule's rows checked as the form checks them (v5.5 review #3)."""
        plan = ed.plan_section(root, name, text)
        if name == "schedule" and not plan.problems:
            plan.problems += sd.section_problems(plan.new.settings)
        return plan

    @app.post("/api/sections/{instance}/{name}/preview", dependencies=guarded)
    def section_preview(instance: str, name: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        inst, name = instance_or_404(instance), section_or_404(name)
        return section_build(inst.root, name, _str(payload, "text")).public()

    @app.post("/api/sections/{instance}/{name}/apply", dependencies=guarded)
    def section_apply(instance: str, name: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        inst, name = instance_or_404(instance), section_or_404(name)
        text = _str(payload, "text")
        return write(inst, "section", name, _str(payload, "confirm"), lambda: section_build(inst.root, name, text),
                     _dict(payload, "hashes"))

    def pair() -> tuple[rd.Instance, rd.Instance]:
        dev, prod = cfg.instance("dev"), cfg.instance("prod")
        if dev is None or prod is None:
            raise HTTPException(status_code=404, detail="promote needs both dev and prod in the registry")
        return dev, prod

    def keys_of(payload: Any) -> list[str]:
        keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise HTTPException(status_code=422, detail="keys must be a list of setting names")
        return keys

    @app.get("/api/promote", dependencies=guarded)
    def promote_view() -> dict:
        dev, prod = pair()
        return {"differences": ed.promotable(dev.root, prod.root), "hashes": ed.hashes(ed.read_files(prod.root))}

    @app.post("/api/promote/preview", dependencies=guarded)
    def promote_preview(payload: dict = Body(default={})) -> dict:  # noqa: B008
        dev, prod = pair()
        return ed.plan_promote(dev.root, prod.root, keys_of(payload)).public()

    @app.post("/api/promote/apply", dependencies=guarded)
    def promote_apply(payload: dict = Body(default={})) -> dict:  # noqa: B008
        dev, prod = pair()
        keys = keys_of(payload)
        return write(prod, "promote", ", ".join(keys), _str(payload, "confirm"),
                     lambda: ed.plan_promote(dev.root, prod.root, keys), _dict(payload, "hashes"))

    # --- v5.4: the audit (LUMI-357) — one stream, its filters, its chain, its export ----------------------------------

    def audit_filters(source: str, instance: str, agent: str, action: str, result: str, start: str,
                      end: str, q: str) -> dict[str, Any]:
        """The query's filters; ``source`` and ``result`` may name several, comma-separated (v5.4 LUMI-360: the
        view's source chips, "refused or failed")."""
        sources = tuple(s.strip() for s in source.split(",") if s.strip())
        results = tuple(r.strip() for r in result.split(",") if r.strip())
        if any(s not in au.SOURCES for s in sources):
            raise HTTPException(status_code=422, detail=f"source must be one of {', '.join(au.SOURCES)}")
        if any(r not in au.RESULTS for r in results):
            raise HTTPException(status_code=422, detail=f"result must be one of {', '.join(au.RESULTS)}")
        if instance:
            instance_or_404(instance)
        now = clock()

        def when(text: str, name: str) -> datetime | None:
            """An ISO time (a naive one in the panel's zone); never clamped — the audit keeps months, not the
            log explorer's 10 days (code review #1)."""
            if not text:
                return None
            try:
                at = datetime.fromisoformat(text)
            except ValueError:
                raise HTTPException(status_code=422, detail=f"{name} is not a time: {text!r}") from None
            return at if at.tzinfo else at.replace(tzinfo=now.tzinfo)

        lo, hi = when(start, "from"), when(end, "to")
        if lo is not None and hi is not None and lo > hi:
            raise HTTPException(status_code=422, detail="from is after to")
        return {"source": sources or None, "instance": instance or None, "agent": agent or None,
                "action": action or None, "result": results or None, "start": lo, "end": hi, "q": q or None}

    @app.get("/api/audit", dependencies=guarded)
    def audit_view(instance: str = "", source: str = "", agent: str = "", action: str = "", result: str = "",
                   from_: str = Query(default="", alias="from"), to: str = "", q: str = "", before: str = "",
                   limit: int = Query(default=200, ge=1, le=au.READ_MAX)) -> dict:
        """The stream newest first, filtered, paged with ``before`` (an entry's hash); with the chain's banner."""
        f = audit_filters(source, instance, agent, action, result, from_, to, q)
        rows, more = audit.entries(**f, before=before or None, limit=limit)
        return scrub({"entries": rows, "more": more, "chain": audit.chain()})

    @app.post("/api/audit/verify", dependencies=guarded)
    def audit_verify() -> dict:
        """Walk the chain; the result is kept for the banner. Writes no audit line, so it never moves the head."""
        return scrub(audit.verify())

    def audit_export(kind: str, source: str, instance: str, agent: str, action: str, result: str, start: str,
                     end: str, q: str) -> PlainTextResponse:
        f = audit_filters(source, instance, agent, action, result, start, end, q)
        rows = scrub(audit.entries(**f, limit=au.EXPORT_MAX)[0])
        stamp = clock().strftime("%Y%m%d-%H%M%S")
        body = au.Audit.as_csv(rows) if kind == "csv" else au.Audit.as_jsonl(rows)
        media = "text/csv" if kind == "csv" else "application/x-ndjson"
        return PlainTextResponse(body, media_type=media, headers={
            "Content-Disposition": f'attachment; filename="lumi-audit-{stamp}.{kind}"'})

    @app.get("/api/audit.csv", dependencies=guarded)
    def audit_csv(instance: str = "", source: str = "", agent: str = "", action: str = "", result: str = "",
                  from_: str = Query(default="", alias="from"), to: str = "", q: str = "") -> PlainTextResponse:
        return audit_export("csv", source, instance, agent, action, result, from_, to, q)

    @app.get("/api/audit.jsonl", dependencies=guarded)
    def audit_jsonl(instance: str = "", source: str = "", agent: str = "", action: str = "", result: str = "",
                    from_: str = Query(default="", alias="from"), to: str = "", q: str = "") -> PlainTextResponse:
        return audit_export("jsonl", source, instance, agent, action, result, from_, to, q)

    # --- v5.3: the alert rules (LUMI-353) — the rules, the firing alerts, the history, the owner's actions -----------

    @app.get("/api/alerts", dependencies=guarded)
    def alerts_view() -> dict:
        view = alerts.view() if alerts is not None else alerts_status() | {"rules": [], "firing": [], "problem": None,
                                                                          "file": rl.FILE}
        return scrub(view | {"deploy_busy": gd.agent_busy(cfg.agent_lock)})  # a rule's text never carries a secret

    @app.get("/api/alerts/history", dependencies=guarded)
    def alerts_history(days: int = Query(default=30, ge=1, le=al.HISTORY_DAYS_MAX)) -> dict:
        entries = alerts.history(days) if alerts is not None else []
        return scrub({"days": days, "entries": entries})  # a rule's words never carry a secret (code review #19)

    def alerts_or_409() -> Alerts:
        if alerts is None:
            raise HTTPException(status_code=409, detail="the alert engine isn't running in this panel")
        return alerts

    def rule_target(view: dict) -> str:
        return f"{view.get('id') or view.get('rule')} — {view.get('words')}"

    @app.post("/api/alerts/firing/{firing_id}/ack", dependencies=guarded)
    def alert_ack(firing_id: str) -> dict:
        try:
            out = alerts_or_409().ack(firing_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no firing alert {firing_id!r}") from None
        scope = out.get("scope")
        record("alert ack", scope if cfg.instance(str(scope)) else None, f"{out['rule']} — {out['words']}", "done",
               {"firing": out["id"]})
        return out

    @app.post("/api/alerts/rules/{rule_id}/snooze", dependencies=guarded)
    def alert_snooze(rule_id: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        until = _str(payload, "until")
        if until not in al.SNOOZES:
            raise HTTPException(status_code=422, detail=f"until must be one of {', '.join(al.SNOOZES)}")
        try:
            out = alerts_or_409().snooze(rule_id, until)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no alert rule {rule_id!r}") from None
        record("alert snooze", None, rule_target(out), "done", {"until": out["snoozed_until"]})
        return scrub(out)

    def alert_mute(rule_id: str, muted: bool) -> dict:
        action = "alert mute" if muted else "alert unmute"
        try:
            out = alerts_or_409().mute(rule_id, muted)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no alert rule {rule_id!r}") from None
        except (al.Refused, OSError) as exc:
            found = alerts.rule(rule_id) if alerts is not None else None
            record(action, None, rule_target(found.view()) if found else rule_id, f"refused: {exc}")
            raise HTTPException(status_code=409, detail=str(exc)) from None
        record(action, None, rule_target(out), "done")
        return scrub(out)

    @app.post("/api/alerts/rules/{rule_id}/mute", dependencies=guarded)
    def alert_mute_on(rule_id: str) -> dict:
        return alert_mute(rule_id, True)

    @app.post("/api/alerts/rules/{rule_id}/unmute", dependencies=guarded)
    def alert_mute_off(rule_id: str) -> dict:
        return alert_mute(rule_id, False)

    @app.get("/api/usage", dependencies=guarded)
    def usage(instance: str, days: int = Query(default=7, ge=1, le=31)) -> dict:
        return rd.usage(instance_or_404(instance), now=clock(), days=days)

    # --- v5.1: the agent's usage and tools (LUMI-342) -------------------------------------------------------------

    def agent_or_404(agent_id: str) -> list[rd.Instance]:
        agent = cfg.agent(agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail=f"unknown agent {agent_id!r}")
        return [i for i in cfg.instances if i.name in agent.instances]

    def agent_instance_or_404(agent_id: str, name: str) -> list[rd.Instance]:
        insts = [i for i in agent_or_404(agent_id) if i.name == name]
        if not insts:
            raise HTTPException(status_code=404, detail=f"{name!r} doesn't run the agent {agent_id!r}")
        return insts

    def range_or_422(name: str) -> str:
        if name != "month" and name not in us.RANGES:
            raise HTTPException(status_code=422, detail=f"range must be one of {', '.join([*us.RANGES, 'month'])}")
        return name

    @app.get("/api/agents", dependencies=guarded)
    def agents() -> dict:
        return {"agents": [{"id": a.id, "name": a.name, "instances": list(a.instances)} for a in cfg.agent_list()]}

    @app.get("/api/agents/{agent}/usage", dependencies=guarded)
    def agent_usage(agent: str, range: str = "30d") -> dict:  # noqa: A002 — the query's own name
        insts = agent_or_404(agent)
        return us.usage_view(rollups, insts, range_name=range_or_422(range), keyed=us.keyed_providers(insts))

    @app.get("/api/agents/{agent}/usage.csv", dependencies=guarded)
    def agent_usage_csv(agent: str, range: str = "30d") -> PlainTextResponse:  # noqa: A002
        text = us.usage_csv(rollups, agent_or_404(agent), range_name=range_or_422(range))
        return PlainTextResponse(text, media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="{agent}-usage-{range}.csv"'})

    @app.get("/api/agents/{agent}/tools", dependencies=guarded)
    def agent_tools(agent: str, range: str = "30d", tool: str | None = None) -> dict:  # noqa: A002
        return us.tools_view(rollups, agent_or_404(agent), range_name=range_or_422(range), tool=tool)

    @app.get("/api/agents/{agent}/{instance}/usage", dependencies=guarded)
    def agent_instance_usage(agent: str, instance: str, range: str = "30d") -> dict:  # noqa: A002
        insts = agent_instance_or_404(agent, instance)
        return us.usage_view(rollups, insts, range_name=range_or_422(range), keyed=us.keyed_providers(insts))

    @app.get("/api/agents/{agent}/{instance}/tools", dependencies=guarded)
    def agent_instance_tools(agent: str, instance: str, range: str = "30d", tool: str | None = None) -> dict:  # noqa: A002
        return us.tools_view(rollups, agent_instance_or_404(agent, instance), range_name=range_or_422(range),
                             tool=tool)

    # --- v5.5: the models (LUMI-362) — what runs now beside what the settings say; a switch saved or until the restart

    def models_of(inst: rd.Instance) -> dict:
        """The Models view of one instance: its ``GET /v1/models`` (its token, read here and never returned), its
        settings as it would boot with them, its keys (set or not), whether its settings changed since its start."""
        answer = owner_api.get(inst, "/v1/models")
        running, error = answer.body, answer.why
        conf, problem = md.settings_config(inst.root)
        try:
            started = (runner.list(inst.name).get("server") or {}).get("started_at")
        except Exception:  # noqa: BLE001 — Docker unreadable: the start is unknown
            started = None
        return md.view(inst.name, running, conf, keys=md.keys_set(inst.root), problem=problem, error=error,
                       saved_since_start=md.saved_since_start(inst.root, started))

    def switch_args(payload: Any) -> dict[str, str | None]:
        return {k: _str(payload, k) for k in ("profile", "role", "provider", "model")}

    def switch_target(args: dict[str, str | None], alias: str | None = None) -> str:
        if args.get("profile"):
            return f"profile {args['profile']}"
        if alias:
            return f"reply {alias}"
        return f"{args.get('role') or '?'} {args.get('provider') or ''}:{args.get('model') or ''}".strip()

    @app.get("/api/agents/{agent}/{instance}/models", dependencies=guarded)
    def agent_models(agent: str, instance: str) -> dict:
        return scrub(models_of(agent_instance_or_404(agent, instance)[0]))

    @app.post("/api/agents/{agent}/{instance}/models/save", dependencies=guarded)
    def agent_models_save(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """A profile or one role's model saved as a v2.11 plan: prod's typed ``prod``, the history, the audit, the
        restart the instance needs. A provider without a key, an unknown profile or a role's wrong provider → 409."""
        inst = agent_instance_or_404(agent, instance)[0]
        args = switch_args(payload)

        def build() -> ed.Plan:
            conf, problem = md.settings_config(inst.root)
            if conf is None:
                raise ed.EditError(problem or "the settings can't be read")
            return ed.plan_settings(inst.root, md.save_changes(conf, md.keys_set(inst.root),
                                                               set_keys=md.profile_keys_set(inst.root), **args))

        # ``preview: true`` → the plan (every key it writes or takes back, the diff, the hashes): the dialog's diff
        return plan_or_write(inst, "model save", switch_target(args), payload, build)

    @app.post("/api/agents/{agent}/{instance}/models/now", dependencies=guarded)
    def agent_models_now(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """A switch until the restart: ``/model-set <profile>`` or ``/model <target>`` through the instance's ``POST
        /v1/command`` (its token, read here). The reply stack only — another role is a 422 ("only Save changes it");
        prod needs the typed ``prod``; a running turn's ``409 busy`` passes through. Audited as ``model now``."""
        inst = agent_instance_or_404(agent, instance)[0]
        args, alias = switch_args(payload), _str(payload, "alias")
        args["role"] = args["role"] or "reply"  # `{provider, model}` alone switches the reply
        target = switch_target(args, alias)
        try:
            ed.check_confirm(inst.name, _str(payload, "confirm"), "a model switch")
            conf, _problem = md.settings_config(inst.root)
            line = md.now_line(conf, md.keys_set(inst.root), alias=alias, **args)
        except md.ModelsError as exc:
            record("model now", inst.name, target, f"refused: {exc}")
            raise HTTPException(status_code=422, detail=str(exc)) from None
        except ed.EditError as exc:
            record("model now", inst.name, target, f"refused: {exc}")
            raise HTTPException(status_code=409, detail=str(exc)) from None
        token = rd.server_token(inst)
        if not token:
            record("model now", inst.name, target, "refused: no server.token")
            raise HTTPException(status_code=409, detail=f"{inst.name} has no server.token to switch with")
        status, body, _ms = post(f"{inst.url.rstrip('/')}/v1/command",
                                 {"Authorization": f"Bearer {token}", "X-Lumi-Client": "admin"}, body={"line": line})
        if status == 409:
            record("model now", inst.name, target, "refused: busy")
            raise HTTPException(status_code=409, detail=f"{inst.name} is busy — a turn is running; try again")
        if status != 200 or not isinstance(body, dict):
            why = f"HTTP {status}" if status else "unreachable"
            record("model now", inst.name, target, f"failed: {why}")
            raise HTTPException(status_code=502, detail=f"{inst.name} didn't take the switch ({why})")
        result = body.get("result") if isinstance(body.get("result"), dict) else {}
        text = redact_all(str(result.get("text") or ""))[:400]
        ok = body.get("handled") is True and result.get("kind") not in ("warning", "error")
        record("model now", inst.name, target, "done" if ok else f"failed: {text[:120]}")
        return {"ok": ok, "line": line, "kind": result.get("kind"), "text": text, "until": "the restart"}

    # --- v5.5: the schedule (LUMI-363) — her timetable as rows; one row changed as a plan, reset, copied, run once --

    def server_schedule(inst: rd.Instance) -> tuple[dict | None, str | None]:
        """The instance's own ``GET /v1/schedule`` (its token, read here and never returned): ``(answer, None)``;
        ``(None, None)`` when its scheduler is off (404 — reachable, nothing served); ``(None, why)`` otherwise."""
        answer = owner_api.get(inst, "/v1/schedule")
        return answer.body, None if answer.missing else answer.why

    def schedule_timing(inst: rd.Instance, running: dict | None) -> tuple[tuple[int, int] | None, int]:
        """The quiet hours the firings are computed with — the running scheduler's, else the settings' — and the
        grace before a due firing counts as missed: the scheduler's tick plus the minute its test reads."""
        conf, _problem = md.settings_config(inst.root)
        if running is not None:
            quiet = tuple(running["quiet_hours"]) if running.get("quiet_hours") else None
        else:
            quiet = conf.thoughts_quiet_hours if conf is not None else None
        tick_ms = conf.sched_tick_ms if conf is not None else 30000
        return quiet, int(tick_ms) // 1000 + 60

    def schedule_of(inst: rd.Instance) -> dict:
        running, error = server_schedule(inst)
        quiet, grace = schedule_timing(inst, running)
        state = {} if running is not None else load_state(inst.data / "schedule.state")
        return sd.view(instance=inst.name, authored=sd.authored_rows(), overrides=sd.instance_overrides(inst.root),
                       settings=sd.settings_items(ed.view(inst.root)), running=running, error=error, state=state,
                       lines=sd.outcomes(inst.data), now=clock(), quiet_hours=quiet, grace_s=grace, tz=sd.zone(),
                       hashes=ed.hashes(ed.read_files(inst.root)))

    def restart_catch_up(inst: rd.Instance, row: dict | None) -> str | None:
        """v5.5 review #10: the missed minute a save's restart fires ``row`` for at once — the scheduler's own
        catch-up rule (``catch_up_occurrence``) with the settings the restart boots with (on, its window, its quiet
        hours) and the last firing it starts from (``schedule.state`` under the row's id as saved) — as the box's
        minute; ``None`` when the restart wouldn't fire it."""
        entry = sd.entry_of(row) if row else None
        conf, _problem = md.settings_config(inst.root)
        if entry is None or not entry.enabled or conf is None or not conf.scheduler:
            return None
        tz = sd.zone()
        now = in_zone(clock(), tz) if tz else clock()
        last = sd.aware(load_state(inst.data / "schedule.state").get(entry.id), tz)
        occ = catch_up_occurrence(entry, now, last, catchup_h=conf.sched_catchup_h,
                                  quiet_hours=conf.thoughts_quiet_hours)
        return sd._minute(occ, tz) if occ else None

    def catch_up_note(name: str, minute: str | None) -> list[str]:
        if not minute:
            return []
        return [f"{name} fires once at the restart this save makes — the scheduler's catch-up for its missed "
                f"{minute[-5:]} (one paid act)"]

    def schedule_change(inst: rd.Instance, form: dict) -> tuple[dict, dict | None, list[dict], list[str]]:
        """The form → the row, the row as it merges, the instance's new overrides, every problem."""
        row, problems = sd.row_from_form(form)
        name = str(row.get("name") or "")
        authored = sd.authored_rows()
        base = next((r for r in authored if str(r.get("name") or "").strip() == name), None)
        overrides = sd.with_override(sd.instance_overrides(inst.root), name, sd.override_for(row, base))
        merged = sd.merged_row(name, authored, overrides) if name else None
        return row, merged, overrides, problems + sd.change_problems(row, merged)

    def sc_problems(row: dict) -> list[str]:
        return row_problems(row, directives=sd.directives())

    def row_or_404(inst: rd.Instance, name: str) -> dict:
        row = sd.merged_row(name, sd.authored_rows(), sd.instance_overrides(inst.root)) if name else None
        if row is None:
            raise HTTPException(status_code=404, detail=f"{inst.name} has no schedule row {name!r}")
        return row

    def section_plan(root: Path, overrides: list[dict], problems: list[str], notes: list[str] = ()) -> ed.Plan:
        plan = ed.plan_section(root, "schedule", sd.section_text(overrides))
        plan.problems[:0] = problems
        plan.notes += list(notes)
        return plan

    def plan_or_write(inst: rd.Instance, action: str, target: str, payload: dict,
                      build: Callable[[], ed.Plan | tx.TextPlan]) -> dict:
        """``preview: true`` → the plan as it would be written (its diff, problems, hashes) — nothing written, nothing
        audited; else the v2.11 write (prod's typed ``prod``, the lock, the history, the audit, the restart)."""
        if payload.get("preview") is True:
            try:
                return build().public()
            except ed.EditError as exc:  # a save the panel refuses (a models one): its reason, nothing written
                raise HTTPException(status_code=409, detail=str(exc)) from None
        return write(inst, action, target, _str(payload, "confirm"), build, _dict(payload, "hashes") or None)

    @app.get("/api/agents/{agent}/{instance}/schedule", dependencies=guarded)
    def agent_schedule(agent: str, instance: str) -> dict:
        return scrub(schedule_of(agent_instance_or_404(agent, instance)[0]))

    @app.post("/api/agents/{agent}/{instance}/schedule/preview", dependencies=guarded)
    def agent_schedule_preview(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """The form's row checked by the core's own parser, its next five firings, and the diff a save would write —
        nothing written."""
        inst = agent_instance_or_404(agent, instance)[0]
        row, merged, overrides, problems = schedule_change(inst, _dict(payload, "row"))
        running, _error = server_schedule(inst)
        quiet, _grace = schedule_timing(inst, running)
        tz = sd.zone()
        # the last firing the scheduler starts from after the save's restart: schedule.state under the row's id as
        # saved (directive, trigger, topic, seeds) — a changed trigger starts afresh, as the scheduler does
        entry = sd.entry_of(merged or row)
        last = load_state(inst.data / "schedule.state").get(entry.id) if entry is not None else None
        out = sd.preview(merged or row, problems, last_fired=sd.aware(last, tz), now=clock(), quiet_hours=quiet,
                         tz=tz)
        out["at_restart"] = None if problems else restart_catch_up(inst, merged or row)  # review #10
        plan = section_plan(inst.root, overrides, []).public()
        return scrub(out | {"diff": plan["diff"], "changes": plan["changes"], "hashes": plan["hashes"]})

    @app.post("/api/agents/{agent}/{instance}/schedule/save", dependencies=guarded)
    def agent_schedule_save(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """One row saved as a v2.11 plan over the instance's ``schedule:`` section: an invalid row refused with its
        reasons (409, nothing written), prod's typed ``prod``, the history, the audit, the restart it needs."""
        inst = agent_instance_or_404(agent, instance)[0]
        form = _dict(payload, "row")

        def build() -> ed.Plan:
            row, merged, overrides, problems = schedule_change(inst, form)
            fires = None if problems else restart_catch_up(inst, merged or row)  # the dialog says it (review #10)
            return section_plan(inst.root, overrides, problems, catch_up_note(str(row.get("name") or "?"), fires))

        return plan_or_write(inst, "schedule save", str(form.get("name") or "?").strip(), payload, build)

    @app.post("/api/agents/{agent}/{instance}/schedule/reset", dependencies=guarded)
    def agent_schedule_reset(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """A row back to the authored one: its override removed (a plan). An added row has no authored one — reset
        removes it, and says so."""
        inst = agent_instance_or_404(agent, instance)[0]
        name = (_str(payload, "name") or "").strip()
        row_or_404(inst, name)

        def build() -> ed.Plan:
            overrides = sd.instance_overrides(inst.root)
            mine = [r for r in overrides if str(r.get("name") or "").strip() == name]
            authored = any(str(r.get("name") or "").strip() == name for r in sd.authored_rows())
            problems = [] if mine else [f"{name} is the authored row already — nothing to reset"]
            notes = [] if authored or not mine else [f"{name} was added here — it has no authored row, so reset "
                                                     "removes it"]
            return section_plan(inst.root, sd.with_override(overrides, name, None), problems, notes)

        return plan_or_write(inst, "schedule reset", name, payload, build)

    @app.post("/api/agents/{agent}/{instance}/schedule/copy", dependencies=guarded)
    def agent_schedule_copy(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """A row copied from dev (the path's instance) to prod: dev's override of the name becomes prod's (dev without
        one → prod's removed) — a plan on prod, its typed ``prod``, audited."""
        src = agent_instance_or_404(agent, instance)[0]
        if src.name != "dev":
            raise HTTPException(status_code=422, detail="a row is copied from dev to prod — open it on dev")
        dst = agent_instance_or_404(agent, "prod")[0]
        name = (_str(payload, "name") or "").strip()
        row_or_404(src, name)

        def build() -> ed.Plan:
            mine = next((r for r in sd.instance_overrides(src.root) if str(r.get("name") or "").strip() == name), None)
            overrides = sd.with_override(sd.instance_overrides(dst.root), name, mine)
            merged = sd.merged_row(name, sd.authored_rows(), overrides)
            problems = sc_problems(merged) if merged is not None else []
            return section_plan(dst.root, overrides, problems)

        return plan_or_write(dst, "schedule copy", name, payload, build)

    @app.post("/api/agents/{agent}/{instance}/schedule/{name}/run", dependencies=guarded)
    def agent_schedule_run(agent: str, instance: str, name: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """**One paid call**: the row's line (as the scheduler would fire it) through the instance's ``POST
        /v1/directive`` with its token, once. Prod needs the typed ``prod``; a running turn's ``409 busy`` passes
        through; audited as ``schedule run``. A one-off — ``schedule.state`` is not stamped."""
        inst = agent_instance_or_404(agent, instance)[0]
        row = row_or_404(inst, name)
        try:
            ed.check_confirm(inst.name, _str(payload, "confirm"), "a run of a schedule row")
            problems = sc_problems(row)
            if problems:
                raise ed.EditError("; ".join(problems))
            line = sd.run_line(row, authored=inst.root / AUTHORED_FOLDER)
            if not line:
                raise ed.EditError(f"{name} has nothing to fire — its seeds file is empty or missing")
        except ed.EditError as exc:
            record("schedule run", inst.name, name, f"refused: {exc}")
            raise HTTPException(status_code=409, detail=str(exc)) from None
        token = rd.server_token(inst)
        if not token:
            record("schedule run", inst.name, name, "refused: no server.token")
            raise HTTPException(status_code=409, detail=f"{inst.name} has no server.token to run it with")
        status, body, ms = post(f"{inst.url.rstrip('/')}/v1/directive",
                                {"Authorization": f"Bearer {token}", "X-Lumi-Client": "admin"}, body={"line": line},
                                timeout=RUN_TIMEOUT_S)
        if status == 409:
            record("schedule run", inst.name, name, "refused: busy")
            raise HTTPException(status_code=409, detail=f"{inst.name} is busy — a turn is running; try again")
        if not status and ms >= RUN_TIMEOUT_S * 1000 * 0.95:  # no answer in time: the paid run may still be going
            record("schedule run", inst.name, name, f"failed: no answer in {RUN_TIMEOUT_S} s (may still be running)")
            raise HTTPException(status_code=504, detail=(
                f"{inst.name} gave no answer in {RUN_TIMEOUT_S} s — the run may still be going; wait for her thought "
                "before running it again"))
        if status != 200 or not isinstance(body, dict):
            why = f"HTTP {status}" if status else "unreachable"
            record("schedule run", inst.name, name, f"failed: {why}")
            raise HTTPException(status_code=502, detail=f"{inst.name} didn't run it ({why})")
        thought = body.get("thought") if isinstance(body.get("thought"), dict) else None
        ok = body.get("is_directive") is True
        record("schedule run", inst.name, name, ("done" if thought else "done: no thought") if ok
               else "failed: not a directive there")
        return scrub({"ok": ok, "line": line, "mode": body.get("mode"),
                      "thought": None if thought is None else {
                          "kind": thought.get("kind"), "emotion": thought.get("emotion"),
                          "text": str(thought.get("text") or "")[:2000]},
                      "stamped": False, "note": "a one-off run — the row's last firing (schedule.state) is unchanged"})

    # --- v5.6: her authored texts (LUMI-368) — an instance's own copy of an allowlisted file, never her data root ----

    def text_or_404(path: str | None) -> str:
        if path not in TEXTS:
            raise HTTPException(status_code=404, detail=f"{path!r} is not one of her editable texts")
        return path

    def image_of(inst: rd.Instance) -> tuple[dict | None, str | None]:
        """The instance's image — its name, whether its containers mount the overlay — or why Docker can't say."""
        try:
            return runner.image(inst.name), None
        except (OSError, ValueError, DockerProtocolError) as exc:
            return None, f"docker: {exc}"

    def release_of(inst: rd.Instance, path: str, image: dict | None) -> tx.Release | None:
        """The release's own text of ``path``, from the instance's image; ``None`` when Docker can't give it."""
        if image is None:
            return None
        try:
            return tx.Release(image["release"], runner.release_file(inst.name, path))
        except (OSError, ValueError, DockerProtocolError):
            return None

    def text_context(inst: rd.Instance) -> tuple[Any, str | None, list[dict]]:
        """The instance's configuration (or why it can't be read) and its merged schedule rows."""
        conf, problem = md.settings_config(inst.root)
        return conf, problem, merged_rows(DEFAULT_SCHEDULE_PATH, sd.instance_overrides(inst.root))

    def text_build(inst: rd.Instance, path: str, plan: Callable[[tx.Release], tx.TextPlan]
                   ) -> Callable[[], tx.TextPlan]:
        """A text's plan over the release's text, which Docker must give, settled for this instance."""
        def build() -> tx.TextPlan:
            image, _why = image_of(inst)
            release = release_of(inst, path, image)
            if release is None:
                raise ed.EditError(f"Docker can't give the release's {path} of {inst.name} — nothing is saved "
                                   "without it")
            conf, problem, rows = text_context(inst)
            return tx.settle(plan(release), conf, problem, rows, mounted=image["mounted"])
        return build

    @app.get("/api/agents/{agent}/{instance}/texts", dependencies=guarded)
    def agent_texts(agent: str, instance: str) -> dict:
        """Her editable texts on this instance: the release's or changed here, drifted, the size and its change since
        the release, whether the instance reads each now."""
        inst = agent_instance_or_404(agent, instance)[0]
        image, why = image_of(inst)
        conf, problem, rows = text_context(inst)
        return scrub({"instance": inst.name, "release": image and image["release"], "docker": why,
                      "mounted": image["mounted"] if image else None, "settings_problem": problem,
                      "deploy_busy": gd.agent_busy(cfg.agent_lock),
                      "files": [tx.row(inst.root, path, release_of(inst, path, image), conf, rows)
                                for path in TEXTS]})

    @app.get("/api/agents/{agent}/{instance}/texts/file", dependencies=guarded)
    def agent_text(agent: str, instance: str, path: str = "") -> dict:
        """One text: what the instance reads, its check, the differences (since the release; a drifted copy's two),
        its own history."""
        inst, path = agent_instance_or_404(agent, instance)[0], text_or_404(path)
        image, why = image_of(inst)
        conf, _problem, rows = text_context(inst)
        return scrub(tx.opened(inst.root, path, release_of(inst, path, image), conf, rows)
                     | {"instance": inst.name, "docker": why, "mounted": image["mounted"] if image else None})

    @app.post("/api/agents/{agent}/{instance}/texts/check", dependencies=guarded)
    def agent_text_check(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """The editor's live check: the file's own loader over a text not yet saved, its size and tokens — nothing
        written, nothing audited."""
        inst, path = agent_instance_or_404(agent, instance)[0], text_or_404(_str(payload, "path"))
        text = text_of(payload)
        release = release_of(inst, path, image_of(inst)[0])
        return scrub({"path": path, "check": tx.check(path, text).public(),
                      "same_as_release": None if release is None else text == release.text}
                     | tx.figures(text, release))

    def text_of(payload: dict) -> str:
        text = _str(payload, "text")
        if text is None:
            raise HTTPException(status_code=422, detail="give the text")
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:  # half of a surrogate pair: no file can hold it
            raise HTTPException(status_code=422, detail="the text isn't valid UTF-8") from None
        return normalize(text)

    @app.post("/api/agents/{agent}/{instance}/texts/save", dependencies=guarded)
    def agent_text_save(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """A new text for the instance, as a plan (``preview: true`` → the plan). ``merge: true`` — a drifted copy
        merged by hand: from now on compared with the release's text as it is now."""
        inst, path = agent_instance_or_404(agent, instance)[0], text_or_404(_str(payload, "path"))
        text, merged = text_of(payload), payload.get("merge") is True
        return scrub(plan_or_write(inst, "text save", path, payload, text_build(
            inst, path, lambda release: tx.plan_save(inst.root, path, text, release, merged=merged))))

    @app.post("/api/agents/{agent}/{instance}/texts/reset", dependencies=guarded)
    def agent_text_reset(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """Back to the release's text — also a drifted copy's "take the release"."""
        inst, path = agent_instance_or_404(agent, instance)[0], text_or_404(_str(payload, "path"))
        return scrub(plan_or_write(inst, "text reset", path, payload, text_build(
            inst, path, lambda release: tx.plan_reset(inst.root, path, release))))

    @app.post("/api/agents/{agent}/{instance}/texts/keep", dependencies=guarded)
    def agent_text_keep(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """A drifted copy kept: the text stays, nothing restarts, the drift mark goes."""
        inst, path = agent_instance_or_404(agent, instance)[0], text_or_404(_str(payload, "path"))
        return scrub(plan_or_write(inst, "text keep", path, payload, text_build(
            inst, path, lambda release: tx.plan_keep(inst.root, path, release))))

    @app.post("/api/agents/{agent}/{instance}/texts/copy", dependencies=guarded)
    def agent_text_copy(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """Dev's copy (the path's instance) to prod, with what it was made from — a plan on prod, its typed ``prod``."""
        src = agent_instance_or_404(agent, instance)[0]
        if src.name != "dev":
            raise HTTPException(status_code=422, detail="a text is copied from dev to prod — open it on dev")
        dst, path = agent_instance_or_404(agent, "prod")[0], text_or_404(_str(payload, "path"))
        return scrub(plan_or_write(dst, "text copy", path, payload, text_build(
            dst, path, lambda release: tx.plan_copy(src.root, dst.root, path, release))))

    @app.get("/api/agents/{agent}/{instance}/texts/patch", dependencies=guarded)
    def agent_text_patch(agent: str, instance: str, path: str = "") -> PlainTextResponse:
        """The release's text → the instance's copy, as a patch ``git apply`` takes in the repository."""
        inst, path = agent_instance_or_404(agent, instance)[0], text_or_404(path)
        release = release_of(inst, path, image_of(inst)[0])
        try:
            if release is None:
                raise ed.EditError(f"Docker can't give the release's {path} of {inst.name}")
            text = tx.patch(inst.root, path, release)
        except ed.EditError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        name = path.removeprefix("core/").replace("/", "-")
        return PlainTextResponse(redact_logs(text), media_type="text/x-diff", headers={
            "Content-Disposition": f'attachment; filename="{inst.name}-{name}.patch"'})

    # --- v5.6: the last turn's prompt (LUMI-370) ----------------------------------------------------------------------

    @app.get("/api/agents/{agent}/{instance}/prompt", dependencies=guarded)
    def agent_prompt(agent: str, instance: str) -> dict:
        """The instance's own ``GET /v1/prompt`` (its token, read here and never returned) with the turn priced by the
        panel's table and each section's estimated tokens; ``prompt: null`` before the first turn since its start.
        ``old`` — its server is older than v5.6 and doesn't serve it; ``error`` — it didn't answer."""
        inst = agent_instance_or_404(agent, instance)[0]
        out = {"instance": inst.name, "prompt": None, "cost": None, "old": False, "error": None, "started_at": None}
        answer = owner_api.get(inst, "/v1/prompt")
        if answer.body is None:
            return out | ({"old": True} if answer.missing else {"error": answer.why})
        prompt = answer.body.get("prompt")
        if not isinstance(prompt, dict):
            with contextlib.suppress(Exception):  # Docker unreadable: the start is unknown
                out["started_at"] = (runner.list(inst.name).get("server") or {}).get("started_at")
            return out
        spent = prompt.get("tokens")
        cost = us._model_cost({"model": prompt.get("model"), **spent}, rollups.ttl_of(inst))[0] if spent else None
        sections = [s | {"estimate": text_tokens(s["text"])} for s in prompt["sections"]]
        return scrub(out | {"prompt": prompt | {"sections": sections}, "cost": cost})

    # --- v5.7: her state and the conversation (LUMI-373) — the instance's own answers, its token kept here -----------

    @app.get("/api/agents/{agent}/{instance}/state", dependencies=guarded)
    def agent_state(agent: str, instance: str) -> dict:
        """What the State view draws: ``state`` (the last emotion and the theme of ``/v1/state``), ``today``
        (``/v1/today`` whole) and ``last`` — her newest reply and the owner's line it answered (``asked`` ``None`` when
        she spoke first), from ``/v1/history``; ``last`` ``None`` without one, ``old`` on a server without the
        history (its state is still shown); ``error`` — it didn't answer; ``today_error`` / ``last_error`` — that part
        alone didn't, so its absence is never read as "nothing yet"."""
        inst = agent_instance_or_404(agent, instance)[0]
        out = {"instance": inst.name, "old": False, "error": None, "state": None, "today": None, "last": None,
               "today_error": None, "last_error": None}
        state = owner_api.get(inst, "/v1/state")
        if state.body is None:
            return out | {"error": state.why}
        page, today = owner_api.get(inst, "/v1/history", [("limit", "10")]), owner_api.get(inst, "/v1/today")
        items = (page.body or {}).get("items") or []
        at = next((i for i, m in enumerate(items) if m.get("role") == "lili"), None)
        last = None
        if at is not None:
            asked = items[at + 1] if at + 1 < len(items) and not items[at].get("own") else None
            last = {"reply": items[at], "asked": asked if asked and asked.get("role") == "user" else None}
        return scrub(out | {"old": page.missing, "today": today.body, "last": last, "today_error": today.why,
                            "last_error": None if page.missing else page.why,
                            "state": {k: state.body.get(k) for k in ("last_emotion", "theme")}})

    def owner_page(agent: str, instance: str, path: str, params: list[tuple[str, str]]) -> dict:
        """One page an instance's own route answers: ``{instance, old, error, page}``; a refused question → 422 with the
        server's line; v5.9: so does what it doesn't give — 403, 404 (no such day or file, a feature that is off), 413,
        415 —, and ``old`` is only a server without the route."""
        inst = agent_instance_or_404(agent, instance)[0]
        answer = owner_api.get(inst, path, params)
        if answer.status in (400, 422):
            raise HTTPException(status_code=422, detail=redact_logs(answer.detail or "the server refused the question"))
        if answer.status in (403, 404, 413, 415) and not answer.old:
            raise HTTPException(status_code=answer.status, detail=redact_logs(answer.detail or answer.why))
        return scrub({"instance": inst.name, "old": answer.old, "error": None if answer.old else answer.why,
                      "page": answer.body})

    @app.get("/api/agents/{agent}/{instance}/history", dependencies=guarded)
    def agent_history(agent: str, instance: str, before: str = "", limit: int = 60, date: str = "",
                      channel: list[str] = Query(default=[]), q: str = "",  # noqa: B008
                      all_time: bool = Query(default=False, alias="all")) -> dict:
        """One page of the conversation, as ``GET /v1/history`` answers it (the server checks the question; its refusal
        → 422 with its own line), with ``old`` for a server older than v5.7 and ``error`` for one that didn't answer."""
        params = [("limit", str(limit)), *(("channel", c) for c in channel)]
        params += [(k, v) for k, v in (("before", before), ("date", date), ("q", q)) if v]
        return owner_page(agent, instance, "/v1/history", params + ([("all", "true")] if all_time else []))

    @app.get("/api/agents/{agent}/{instance}/thumb", dependencies=guarded)
    def agent_thumb(agent: str, instance: str, path: str) -> Response:
        """A picture's 320 px thumbnail from the instance's sandbox (``GET /v1/images/thumb``)."""
        return owner_picture(agent, instance, "/v1/images/thumb", path)

    def owner_picture(agent: str, instance: str, route: str, path: str, **bounds: Any) -> Response:
        inst = agent_instance_or_404(agent, instance)[0]
        status, data, media = owner_api.picture(inst, route, [("path", path)], **bounds)
        if status != 200:
            raise HTTPException(status_code=status if status in (400, 404, 413, 415) else 502,
                                detail=f"{inst.name} gave no picture")
        return Response(content=data, media_type=media, headers={"Cache-Control": "no-store",
                                                                 "X-Content-Type-Options": "nosniff"})

    # --- v5.9: her thoughts, pictures, journal and files (LUMI-383) — read, never written ----------------------------

    @app.get("/api/agents/{agent}/{instance}/thoughts", dependencies=guarded)
    def agent_thoughts(agent: str, instance: str, before: str = "", limit: int = 50, spoken: str = "", date: str = "",
                       kind: list[str] = Query(default=[])) -> dict:  # noqa: B008
        """One page of her thought stream (``GET /v1/thoughts``)."""
        params = [("limit", str(limit)), *(("kind", k) for k in kind)]
        return owner_page(agent, instance, "/v1/thoughts", params + [
            (k, v) for k, v in (("before", before), ("spoken", spoken), ("date", date)) if v])

    @app.get("/api/agents/{agent}/{instance}/images", dependencies=guarded)
    def agent_images(agent: str, instance: str, before: str = "", limit: int = 60, folder: str | None = None,
                     trash: bool = False) -> dict:
        """One page of her pictures or of the trash's (``GET /v1/images``), each with ``made`` (the model, the origin, the
        channel), ``sent`` (when she sent it to Telegram) and ``recorded`` (``admin/pictures.py``); ``recorded_from`` —
        since when the instance's ledger says anything. From a server before v5.9 the pictures come without these."""
        out = owner_page(agent, instance, "/v1/images", [("limit", str(limit)), *([("before", before)] if before else []), *(
            [("folder", folder)] if folder is not None else []), *([("trash", "true")] if trash else [])])
        if out["page"] is None:
            return out
        if "bytes" not in out["page"]:  # before v5.9: no trash (it answered with her pictures), no full time to match by
            return out | ({"old": True, "page": None} if trash else {})
        items, since = pc.described(agent_instance_or_404(agent, instance)[0].data, out["page"].get("items") or [])
        return out | {"page": out["page"] | {"items": items, "recorded_from": since}}

    @app.get("/api/agents/{agent}/{instance}/journal", dependencies=guarded)
    def agent_journal(agent: str, instance: str) -> dict:
        """Her journal's days (``GET /v1/journal``)."""
        return owner_page(agent, instance, "/v1/journal", [])

    @app.get("/api/agents/{agent}/{instance}/journal/{date}", dependencies=guarded)
    def agent_journal_day(agent: str, instance: str, date: str) -> dict:
        """One day of it: the stamp and the entries (``GET /v1/journal/<date>``)."""
        return owner_page(agent, instance, f"/v1/journal/{quote(date, safe='')}", [])

    @app.get("/api/agents/{agent}/{instance}/files", dependencies=guarded)
    def agent_files(agent: str, instance: str, path: str = "") -> dict:
        """A folder of her sandbox (``GET /v1/files``)."""
        return owner_page(agent, instance, "/v1/files", [("path", path)])

    @app.get("/api/agents/{agent}/{instance}/files/text", dependencies=guarded)
    def agent_file_text(agent: str, instance: str, path: str) -> dict:
        """A text file for the reader, at most 256 KB of it (``GET /v1/files/text``)."""
        return owner_page(agent, instance, "/v1/files/text", [("path", path)])

    @app.get("/api/agents/{agent}/{instance}/files/raw", dependencies=guarded)
    def agent_file_raw(agent: str, instance: str, path: str) -> Response:
        """A whole picture, as the server types it by its bytes (``GET /v1/files/raw``): never another kind of file."""
        return owner_picture(agent, instance, "/v1/files/raw", path, timeout=cl.PICTURE_TIMEOUT_S, limit=BROWSE_MAX_PICTURE)

    # --- v5.10: the window's actions on her files (LUMI-388) — the server decides and writes, the panel asks and audits -

    def file_refused(inst: rd.Instance, action: str, target: str, answer: cl.Answer) -> HTTPException:
        """An action that wasn't done → its audit entry and the answer for the page, with the server's own line."""
        def refuse(status: int, result: str, line: str) -> HTTPException:
            record(action, inst.name, target, result)
            return HTTPException(status_code=status, detail=redact_logs(line))

        if answer.status == 0:
            if not rd.server_token(inst):
                return refuse(502, "refused: no server.token", answer.why)
            if action == "download":
                return refuse(502, f"failed: {answer.detail or 'no answer'}",
                              f"{inst.name}: {answer.detail}" if answer.detail else f"{inst.name} didn't answer")
            return refuse(502, "failed: no answer, it may have been done",
                          f"{inst.name} didn't answer — it may have been done: look at the folder before trying again")
        if answer.old:
            return refuse(502, "refused: its server is older than v4.5", f"{inst.name}'s server is older than v4.5")
        line = answer.detail or answer.why
        if answer.status in FILE_REFUSED:
            return refuse(FILE_REFUSED[answer.status], f"refused: {line}", line)
        return refuse(502, f"failed: {line}", f"{inst.name}: {line}")

    def file_done(inst: rd.Instance, action: str, asked: str, answer: cl.Answer) -> dict:
        """What the server did → its audit entry and ``{instance, path, to | size}``; what it refused is raised."""
        if answer.body is None:
            raise file_refused(inst, action, asked, answer)
        done = {k: answer.body[k] for k in ("path", "to", "size") if k in answer.body}
        record(action, inst.name, file_target(str(done.get("path") or ""), str(done.get("to") or "")), "done",
               {"size": done["size"]} if "size" in done else {})
        return scrub({"instance": inst.name} | done)

    @app.post("/api/agents/{agent}/{instance}/files/upload", dependencies=guarded)
    async def agent_file_upload(agent: str, instance: str, request: Request, path: str = "", name: str = "") -> dict:
        """A file into a folder of her sandbox, its bytes as the body (``POST /v1/files/upload``) → ``{instance, path,
        size}``: a taken name gets ``(2)``. One over 10 MB is refused while it comes in; one that broke off isn't sent on."""
        inst = agent_instance_or_404(agent, instance)[0]
        asked = file_target(file_beside(path, name))
        data = bytearray()
        try:
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data) > FILE_UPLOAD_MAX:
                    raise file_refused(inst, "upload", asked, cl.Answer(413, detail="the file is larger than 10 MB"))
        except ClientDisconnect:
            record("upload", inst.name, asked, "failed: the upload broke off, nothing was sent on")
            raise HTTPException(status_code=400, detail="the upload broke off") from None
        answer = await run_in_threadpool(owner_api.post, inst, "/v1/files/upload", bytes(data), [("path", path), ("name", name)])
        return await run_in_threadpool(file_done, inst, "upload", asked, answer)

    @app.get("/api/agents/{agent}/{instance}/files/download", dependencies=guarded)
    def agent_file_download(agent: str, instance: str, path: str) -> Response:
        """Any file of her sandbox up to 50 MB, to save (``GET /v1/files/download``): whole or an error, and never a type a
        browser would open."""
        inst = agent_instance_or_404(agent, instance)[0]
        answer, data = owner_api.file(inst, "/v1/files/download", [("path", path)], limit=FILE_DOWNLOAD_MAX)
        if answer.status != 200:
            raise file_refused(inst, "download", file_target(path), answer)
        shown = path.strip().strip("/")  # as the server reads it
        record("download", inst.name, file_target(shown), "done", {"size": len(data)})
        name = quote(shown.rsplit("/", 1)[-1], safe="")
        return Response(content=data, media_type="application/octet-stream", headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
            "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    @app.post("/api/agents/{agent}/{instance}/files/{action}", dependencies=guarded)
    def agent_file_action(agent: str, instance: str, action: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """``rename {path, name}`` (within its folder, never over a taken name), ``trash {path}`` (into ``.trash/<day>/``,
        nothing deleted) or ``restore {path}`` (to where it came from) → ``{instance, path, to}``."""
        inst = agent_instance_or_404(agent, instance)[0]
        if action not in FILE_ACTIONS:
            raise HTTPException(status_code=404, detail="no such action")
        path, name = _str(payload, "path") or "", _str(payload, "name") or ""
        asked, to = {"path": path}, ""
        if action == "rename":
            asked["name"] = name
            to = file_beside(path.rstrip("/").rpartition("/")[0], name)
        return file_done(inst, action, file_target(path, to), owner_api.post(inst, f"/v1/files/{action}", asked))

    # --- v5.8: her memory (LUMI-378) — the summaries read, the facts read and corrected ------------------------------

    @app.get("/api/agents/{agent}/{instance}/summaries", dependencies=guarded)
    def agent_summaries(agent: str, instance: str, before: str = "", limit: int = 50,
                        tier: list[str] = Query(default=[]), since: str = "", until: str = "", q: str = "") -> dict:  # noqa: B008
        """One page of what she wrote down, every layer on one timeline (``GET /v1/summaries``)."""
        params = [("limit", str(limit)), *(("tier", t) for t in tier)]
        return owner_page(agent, instance, "/v1/summaries", params + [
            (k, v) for k, v in (("before", before), ("since", since), ("until", until), ("q", q)) if v])

    @app.get("/api/agents/{agent}/{instance}/facts", dependencies=guarded)
    def agent_facts(agent: str, instance: str, before: str = "", limit: int = 100, show: str = "all",
                    obsolete: bool = False, q: str = "") -> dict:
        """One page of the facts she keeps about the owner (``GET /v1/facts``)."""
        params = [("limit", str(limit)), ("show", show), ("obsolete", str(obsolete).lower())]
        return owner_page(agent, instance, "/v1/facts", params + [(k, v) for k, v in (("before", before), ("q", q)) if v])

    # --- v5.11: the review of the facts (LUMI-394) — the server's own; the panel asks, confirms and audits -------------

    def review_asked(agent: str, instance: str, entry: str, what: str, payload: dict) -> rd.Instance:
        """The instance of one of the review's writes: on prod each of them needs the typed ``prod`` — a review costs money, an
        apply and an undo change many facts at once."""
        inst = agent_instance_or_404(agent, instance)[0]
        try:
            ed.check_confirm(inst.name, _str(payload, "confirm"), what)
        except ed.EditError as exc:
            record(entry, inst.name, "facts", f"refused: {exc}")
            raise HTTPException(status_code=422, detail=str(exc)) from None
        return inst

    def review_done(inst: rd.Instance, entry: str, path: str, asked: dict, told: Callable[[dict], dict],
                    tried: dict[str, Any] | None = None) -> dict:
        """One of the review's writes on the instance, with its audit entry: ``told`` — what of the answer the audit keeps,
        ``tried`` — of a refusal. 409 — a turn or another review runs; 422 — what the server refuses with its line."""
        def refuse(status: int, result: str, line: str) -> HTTPException:
            record(entry, inst.name, "facts", result, tried)
            return HTTPException(status_code=status, detail=redact_logs(line))

        answer = owner_api.post(inst, path, asked)
        if answer.body is not None:
            record(entry, inst.name, "facts", "done", told(answer.body))
            return scrub({"instance": inst.name} | answer.body)
        if answer.status == 0:
            if not rd.server_token(inst):
                raise refuse(502, "refused: no server.token", answer.why)
            raise refuse(502, "failed: no answer, it may be done", f"{inst.name} didn't answer — look at the review before trying again")
        line = answer.detail or answer.why
        if answer.status == 409:
            raise refuse(409, f"refused: {line}", f"{inst.name} is busy — a turn is running; try again" if line == "busy" else line)
        if answer.old or line == "no such action":  # a server before v5.11 takes the start for a correction's name
            raise refuse(502, "refused: its server is older than v5.11", f"{inst.name}'s server is older than v5.11")
        if answer.status in (400, 404, 422):
            raise refuse(422, f"refused: {line}", line)
        raise refuse(502, f"failed: {line}", f"{inst.name}: {line}")

    @app.get("/api/agents/{agent}/{instance}/facts/review", dependencies=guarded)
    def agent_review(agent: str, instance: str) -> dict:
        """The review of the facts as the server has it (``GET /v1/facts/review``): its state, the proposal, what a new one
        would cost, the last applied one."""
        return owner_page(agent, instance, "/v1/facts/review", [])

    @app.post("/api/agents/{agent}/{instance}/facts/review", dependencies=guarded)
    def agent_review_start(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """Start a review: **several paid calls** on the instance's Anthropic key."""
        inst = review_asked(agent, instance, "facts review started", "a review of the facts", payload)

        def told(view: dict) -> dict:
            review = view.get("review") or {}
            return {k: review.get(k) for k in ("model", "facts", "calls")} | {"estimate": f"${review.get('estimate') or 0:.2f}"}

        return review_done(inst, "facts review started", "/v1/facts/review", {}, told)

    @app.post("/api/agents/{agent}/{instance}/facts/review/apply", dependencies=guarded)
    def agent_review_apply(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """Apply what is ticked: ``{id, drop, core, confirm}`` → ``{instance, obsolete, core, skipped, counts}``."""
        inst = review_asked(agent, instance, "facts review applied", "applying a review of the facts", payload)
        asked = {k: payload[k] for k in ("id", "drop", "core") if payload.get(k) is not None}
        tried = {f"ticked {k}": len(asked[k]) for k in ("drop", "core") if isinstance(asked.get(k), list)}

        def told(done: dict) -> dict:
            core = done.get("core")
            return ({"obsolete": done.get("obsolete"), "core": "as it was" if core is None else core}
                    | ({"skipped": len(done["skipped"])} if done.get("skipped") else {}))

        return review_done(inst, "facts review applied", "/v1/facts/review/apply", asked, told, tried)

    @app.post("/api/agents/{agent}/{instance}/facts/review/undo", dependencies=guarded)
    def agent_review_undo(agent: str, instance: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """Take the last applied review back: ``{confirm}`` → ``{instance, restored, skipped, counts}``."""
        inst = review_asked(agent, instance, "facts review undone", "undoing a review of the facts", payload)
        return review_done(inst, "facts review undone", "/v1/facts/review/undo", {},
                           lambda done: {"restored": done.get("restored")} | ({"skipped": len(done["skipped"])} if done.get("skipped") else {}))

    @app.post("/api/agents/{agent}/{instance}/facts/{action}", dependencies=guarded)
    def agent_fact_edit(agent: str, instance: str, action: str, payload: dict = Body(default={})) -> dict:  # noqa: B008
        """One correction (``POST /v1/facts/<action>``: ``add`` / ``correct`` / ``obsolete`` / ``restore`` / ``pin`` /
        ``unpin``) → ``{instance, before, after, counts}``. The server decides and writes; the panel passes its refusal on
        (a running turn → 409, only that; no such fact → 404, a bad correction → 422) and audits each one with both texts."""
        inst = agent_instance_or_404(agent, instance)[0]
        if action not in FACT_ENTRIES:
            raise HTTPException(status_code=404, detail="no such action")
        asked = {k: payload[k] for k in ("fact", "text", "confidence", "core") if payload.get(k) is not None}
        entry = FACT_ENTRIES[action]

        def refuse(status: int, result: str, line: str) -> HTTPException:
            record(entry, inst.name, "facts", result, fact_asked(asked))
            return HTTPException(status_code=status, detail=redact_logs(line))

        answer = owner_api.post(inst, f"/v1/facts/{action}", asked)
        if answer.body is not None:
            record(entry, inst.name, "facts", "done", fact_changes(answer.body.get("before"), answer.body.get("after")))
            return scrub({"instance": inst.name} | answer.body)
        if answer.status == 0:
            if not rd.server_token(inst):
                raise refuse(502, "refused: no server.token", answer.why)
            raise refuse(502, "failed: no answer, the fact may be changed",
                         f"{inst.name} didn't answer — look at the list before trying again")
        if answer.status == 409:
            raise refuse(409, "refused: busy", f"{inst.name} is busy — a turn is running; try again")
        if answer.missing and answer.detail in (None, "Not Found"):  # the route itself isn't there
            raise refuse(502, "refused: its server is older than v5.8", f"{inst.name}'s server is older than v5.8")
        line = answer.detail or answer.why
        if answer.status in (400, 404, 422):
            raise refuse(404 if answer.missing else 422, f"refused: {line}", line)
        raise refuse(502, f"failed: {line}", f"{inst.name}: {line}")

    # --- v5.3: the log explorer (LUMI-352) — every log on the box, merged, filtered, followed ---------------------

    log_sources = lg.sources(cfg.instances, cfg.agent_lock.parent if cfg.agent_lock else None)
    own_secrets = sorted({v for v in (cfg.token, cfg.alerts.token) if v and len(v) >= 4}, key=len, reverse=True)

    def redact_logs(text: str) -> str:
        """Every instance's secrets, and the panel's own (its token, the admin bot's) — its container's log is a
        source too."""
        text = redact_all(text)
        for value in own_secrets:
            text = text.replace(value, rd.REDACTED)
        return text
    streams = {"open": 0}  # the live tails open now (at most LOG_STREAMS_MAX)
    app.state.log_streams = streams

    def log_scope(src: str, level: str, logger: str, q: str, regex: bool) -> tuple[list[lg.Source], lg.Filters]:
        try:
            chosen = lg.resolve(log_sources, src)
            test = lg.matcher(q, regex)
            if test is not None:  # matched on the text as shown: a count never tells a secret (code review #12)
                test = (lambda raw: lambda line: raw(redact_logs(line)))(test)
            return chosen, lg.Filters(level=level.upper(), logger=logger.strip(), test=test)
        except lg.Refused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    def log_query(src: str, range_name: str, start: str, end: str, level: str, logger: str, q: str, regex: bool,
                  at: str, *, limit: int, matches_max: int) -> dict:
        chosen, f = log_scope(src, level, logger, q, regex)
        now = clock()
        try:
            lo, hi = lg.window(range_name, start, end, now)
            at_when = lg.window("custom", at, at, now)[0] if at else None
        except lg.Refused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        since = (at_when - lg.RANGES["1h"]) if at_when else lo
        until = (at_when + lg.RANGES["1h"]) if at_when else hi  # a container's read ends here (code review #14)
        found, notes = [], {}
        for s in chosen:
            entries, note = lg.read_source(s, runner, since=since, until=until, tz=now.tzinfo)
            found.append(entries)
            if note:
                notes[s.id] = note
        merged = lg.merge(found, [s.id for s in chosen])
        result = lg.select(merged, f, start=lo, end=hi, at=at_when, limit=limit, matches_max=matches_max)
        return {"sources": [s.id for s in chosen], "from": lo.isoformat(timespec="seconds"),
                "to": hi.isoformat(timespec="seconds"), "at": at_when.isoformat(timespec="seconds") if at_when
                else None, "rows": lg.view_rows(result, redact_logs), "matches": result["matches"],
                "more": result["more"], "notes": notes, "q": q, "regex": regex}

    @app.get("/api/logs/sources", dependencies=guarded)
    def logs_sources() -> dict:
        return lg.source_list(log_sources)

    @app.get("/api/logs", dependencies=guarded)
    def logs(src: str = "", range: str = "1h", from_: str = Query(default="", alias="from"),  # noqa: A002
             to: str = "", level: str = "", logger: str = "", q: str = "", regex: bool = False, at: str = "",
             instance: str = "", source: str = "lumi", tail: int = Query(default=200, ge=1, le=2000)) -> dict:
        if not src and instance:  # the v2.10 form: one source of one instance (kept for old callers)
            return logs_v2_10(instance, source, level, q, tail)
        return log_query(src, range, from_, to, level, logger, q, regex, at, limit=lg.LINES_MAX,
                         matches_max=lg.MATCH_MAX)

    @app.get("/api/logs.txt", dependencies=guarded)
    def logs_download(src: str = "", range: str = "1h", from_: str = Query(default="", alias="from"),  # noqa: A002
                      to: str = "", level: str = "", logger: str = "", q: str = "", regex: bool = False,
                      at: str = "") -> PlainTextResponse:
        out = log_query(src, range, from_, to, level, logger, q, regex, at, limit=lg.DOWNLOAD_MAX,
                        matches_max=lg.DOWNLOAD_MAX)
        stamp = clock().strftime("%Y%m%d-%H%M%S")
        return PlainTextResponse(lg.as_text(out["rows"]), headers={
            "Content-Disposition": f'attachment; filename="lumi-logs-{stamp}.txt"'})

    @app.get("/api/logs/stream", dependencies=guarded)
    async def logs_stream(request: Request, src: str = "", level: str = "", logger: str = "", q: str = "",
                          regex: bool = False, after: str = "") -> StreamingResponse:
        """The live tail: Server-Sent Events of the chosen sources' new lines, filtered here. A file is polled every
        ``log_poll_s``, the containers every second poll; a comment every :data:`LOG_BEAT_S` on a quiet stream; the
        stream ends after ``log_stream_max_s`` (the page opens it again) or when the client goes. ``after`` (the
        newest moment the page holds) makes the first poll begin there, so no line between two streams is lost
        (code review #16)."""
        chosen, f = log_scope(src, level, logger, q, regex)
        now = clock()
        try:
            back = lg.window("custom", after, after, now)[0] if after else None
        except lg.Refused as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        if streams["open"] >= LOG_STREAMS_MAX:
            raise HTTPException(status_code=429, detail=f"{LOG_STREAMS_MAX} live tails are open already")
        streams["open"] += 1
        follower = lg.Follower(chosen, runner, now=now, after=back)

        async def events():
            loop = asyncio.get_running_loop()
            started = beat = loop.time()
            tick = 0
            try:
                yield f": following {len(chosen)} sources\n\n"
                while loop.time() - started < log_stream_max_s:
                    if await request.is_disconnected():
                        break
                    entries = await asyncio.to_thread(follower.poll, containers=tick % 2 == 0)
                    rows = lg.stream_rows(entries, f, redact_logs)
                    if rows:
                        yield f"data: {json.dumps({'rows': rows}, ensure_ascii=False)}\n\n"
                        beat = loop.time()
                    elif loop.time() - beat >= LOG_BEAT_S:
                        yield ": beat\n\n"
                        beat = loop.time()
                    tick += 1
                    await asyncio.sleep(log_poll_s)
            finally:
                streams["open"] -= 1

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # --- v5.3: the back-test and the rule editor (LUMI-354) — alerts.yaml is the panel's own file: no typed prod and
    # no deploy lock (it changes no instance); each change is one audit line -------------------------------------------

    def scrub(obj: Any) -> Any:
        """Every secret out of an answer — the instances' and the panel's own (a token typed into a rule's text, a
        log line's detail)."""
        return json.loads(redact_logs(json.dumps(obj, ensure_ascii=False)))

    def rule_of(payload: dict) -> rl.Rule:
        engine = alerts_or_409()
        try:
            return rl.validate(payload.get("rule") if isinstance(payload, dict) else None, engine.known)
        except rl.RuleError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    def change_of(payload: dict) -> dict:
        if isinstance(payload, dict) and "delete" in payload:
            return {"delete": _str(payload, "delete") or ""}
        return {"rule": payload.get("rule") if isinstance(payload, dict) else None}

    @app.post("/api/alerts/backtest", dependencies=guarded)
    def alert_backtest(payload: dict = Body(default={})) -> dict:  # noqa: B008
        """How many times a rule would have fired in the last 7 days (replayed; nothing sent, nothing written)."""
        rule = rule_of(payload)
        return scrub(alerts_or_409().backtest(rule, health=health.store, note=redact_logs))

    @app.post("/api/alerts/rules/preview", dependencies=guarded)
    def alert_rules_preview(payload: dict = Body(default={})) -> dict:  # noqa: B008
        engine = alerts_or_409()
        try:
            return scrub(engine.preview(change_of(payload)))
        except rl.RuleError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no alert rule {payload.get('delete')!r}") from None
        except al.Refused as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None

    @app.post("/api/alerts/rules/apply", dependencies=guarded)
    def alert_rules_apply(payload: dict = Body(default={})) -> dict:  # noqa: B008
        engine = alerts_or_409()
        change = change_of(payload)
        action = "alert rule delete" if "delete" in change else "alert rule save"
        try:
            out = engine.apply(change, _str(payload, "hash") or "")
        except rl.RuleError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no alert rule {change.get('delete')!r}") from None
        except (al.Refused, OSError) as exc:
            target = change.get("delete") or str((change.get("rule") or {}).get("id", "?"))
            record(action, None, str(target), f"refused: {exc}")
            raise HTTPException(status_code=409, detail=str(exc)) from None
        record(action, None, f"{out['id']} — {out['words']}", "done")
        return scrub(engine.view() | {"applied": out, "deploy_busy": gd.agent_busy(cfg.agent_lock)})

    def alert_switch(rule_id: str, on: bool) -> dict:
        action = "alert rule on" if on else "alert rule off"
        try:
            out = alerts_or_409().switch(rule_id, on)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"no alert rule {rule_id!r}") from None
        except (al.Refused, OSError) as exc:
            found = alerts.rule(rule_id) if alerts is not None else None
            record(action, None, rule_target(found.view()) if found else rule_id, f"refused: {exc}")
            raise HTTPException(status_code=409, detail=str(exc)) from None
        record(action, None, rule_target(out), "done")
        return scrub(out)

    @app.post("/api/alerts/rules/{rule_id}/on", dependencies=guarded)
    def alert_rule_on(rule_id: str) -> dict:
        return alert_switch(rule_id, True)

    @app.post("/api/alerts/rules/{rule_id}/off", dependencies=guarded)
    def alert_rule_off(rule_id: str) -> dict:
        return alert_switch(rule_id, False)

    def logs_v2_10(instance: str, source: str, level: str, q: str, tail: int) -> dict:
        inst = instance_or_404(instance)
        if source.startswith("container:"):
            service = source.split(":", 1)[1]
            if service not in ct.SERVICES:
                raise HTTPException(status_code=404, detail=f"unknown service {service!r}")
            redact = rd.redactor(inst)
            lines = [redact(line) for line in runner.logs(inst.name, service, tail)]
            if q:
                lines = [line for line in lines if q.lower() in line.lower()]
            return {"source": source, "lines": [{"message": line} for line in lines]}
        if source not in rd.LOG_SOURCES:
            raise HTTPException(status_code=404, detail=f"unknown source {source!r}")
        return {"source": source, "lines": rd.log_tail(inst, source, level=level, q=q, tail=tail)}

    return app
