"""The health checks + the every-minute runner (v2.10, LUMI-254).

Each check is a pure function of the gathered :class:`Facts` → a :class:`CheckResult` (``green`` / ``amber`` /
``red``, or ``off`` when the feature is off). The facts come from the read-only readers (``admin/readers.py``), two
HTTP probes of the instance's server (``GET /v1/health``, ``GET /v1/state`` with its token) and the container
states. **No paid call**: the model is judged from the ledgers only. The runner appends one row per instance per run
to ``health.jsonl`` in the panel's own folder (never a data root).

v5.2 (LUMI-346): the rows go through :class:`admin.history.HealthStore` (48 hours of minutes, 90 days of hourly
rollups, uptime, the 48-cell strip) and each run steps the instance's incident (:class:`admin.incidents.Incidents`).

v5.2 (LUMI-348): five checks join the eight — ``deploy`` (the deploy agent: its tick, its last deploy, its lock),
``archive`` (prod's newest data archive), ``drift`` (the image an instance runs against the newest waiting one),
``room`` (when the Agora room last called) and ``voice`` (a voice feature on without its key — presence only); the
``telegram`` check adds the outbound's failed sends. Each check carries its threshold as text (:data:`THRESHOLDS`,
built from the constants). The one paid call — the model probe — is the panel's button only (``POST
/api/health/<instance>/probe`` → the server's ``POST /v1/probe``, :func:`urllib_post`); nothing here calls it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from typing import Any

from admin import guard as gd
from admin import history as hs
from admin import readers as rd
from admin.incidents import Incidents

_log = logging.getLogger("lumi.admin.health")

GREEN, AMBER, RED, OFF = "green", "amber", "red", "off"

SERVER_SLOW_MS = 2000            # /v1/health slower than this → amber
MOOD_DUE_HOUR = 12               # no mood reading yet: amber before noon; after → red if she replied today
MODEL_FAILS_AMBER = 1            # model failures / timeouts in the last hour
MODEL_FAILS_RED = 3
MODEL_STALE_S = 12 * 3600        # the last recorded model call older than this (while the server runs) → amber
BUS_PENDING_AMBER = 3            # inbox / outbox records waiting
BUS_PENDING_RED = 20
SCHED_AMBER_S = 6 * 3600         # the newest scheduled firing older than this → amber
SCHED_RED_S = 24 * 3600
DISK_AMBER = 0.10                # free space below this fraction → amber
DISK_RED = 0.05
OUTBOUND_RED_S = 10 * 60         # v5.2: sends failing this long with the outbox stuck → red
OUTBOUND_RECENT_S = 2 * 60       # … the newest failure no older than this (the failures go on now)
OUTBOUND_GAP_S = 5 * 60          # … and no pause longer than this between two failures (one streak)
DEPLOY_TICK_AMBER_S = 15 * 60    # v5.2: the agent's state.json older than this → amber (its timer ticks every 5 min)
DEPLOY_LOCK_RED_S = 30 * 60      # the agent's lock held longer than this → red (longer than a deploy can take)
ARCHIVE_AMBER_S = 30 * 86400     # v5.2: prod's newest data archive older than this (or none) → amber
ROOM_POLL_AMBER_S = 30 * 60      # v5.2: the room quiet this long while its bridge polls the initiative → amber
ROOM_OBSERVE_AMBER_S = 24 * 3600  # … on the observes alone
CHECKS = ("server", "state", "mood", "model", "telegram", "scheduler", "disk", "marker",
          "deploy", "archive", "drift", "room", "voice")  # v5.2: + the five (the design's thirteen)
ARCHIVED_INSTANCE = "prod"       # the deploy agent archives prod's data before each deploy; dev keeps none


def _pct_text(fraction: float) -> str:
    return f"{round(fraction * 100)} %"


# v5.2: each check's threshold, as the Health view shows it beside the check — built from the constants above
THRESHOLDS = {
    "server": f"red if no answer · amber > {SERVER_SLOW_MS / 1000:g} s",
    "state": "red if /v1/state is unreadable",
    "mood": f"amber until today's reading · red if incomplete, or none after {MOOD_DUE_HOUR}:00 "
            "though she replied today",
    "model": f"amber ≥ {MODEL_FAILS_AMBER} failure / h or no call in {MODEL_STALE_S // 3600} h · "
             f"red ≥ {MODEL_FAILS_RED} / h",
    "telegram": f"red if a daemon is down, > {BUS_PENDING_RED} waiting or sends failing {OUTBOUND_RED_S // 60} min · "
                f"amber > {BUS_PENDING_AMBER} waiting or a failed send in 1 h",
    "scheduler": f"amber > {SCHED_AMBER_S // 3600} h · red > {SCHED_RED_S // 3600} h",
    "disk": f"amber < {_pct_text(DISK_AMBER)} free · red < {_pct_text(DISK_RED)}",
    "marker": "red on a mismatch · amber if missing",
    "deploy": f"amber if the tick is > {DEPLOY_TICK_AMBER_S // 60} min old or the last deploy failed · "
              f"red if the lock is held > {DEPLOY_LOCK_RED_S // 60} min",
    "archive": f"amber if none or > {ARCHIVE_AMBER_S // 86400} d old",
    "drift": "amber when a release waits for confirm, or main's CI failed",
    "room": f"amber if silent > {ROOM_POLL_AMBER_S // 60} min while polling, > {ROOM_OBSERVE_AMBER_S // 3600} h "
            "otherwise · never red",
    "voice": "amber when a voice feature is on without its key",
}

# (url, headers) → (HTTP status or 0, parsed JSON or None, elapsed ms)
Http = Callable[[str, dict], tuple[int, Any, float]]


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    detail: str = ""


@dataclass
class Facts:
    """Everything the checks read, gathered once per instance per run."""

    instance: str
    health: dict | None = None
    health_ms: float | None = None
    health_error: str = ""
    state_status: int | None = None   # None → no token to ask with
    mood: dict = field(default_factory=dict)
    hour: int = 0
    replied_today: bool = False  # v5.2 review #1: she answered a turn today (a turn or a start computes the mood)
    last_call_age_s: int | None = None
    model_failures_1h: int = 0
    model_retries_1h: int = 0
    services: dict = field(default_factory=dict)   # service → state (running / stopped / …)
    bus: dict = field(default_factory=dict)
    scheduler: dict = field(default_factory=dict)
    disk_free: float | None = None
    marker: str | None = None
    # v5.2 (LUMI-348)
    outbound: dict = field(default_factory=dict)   # the outbound's failed sends: count, streak_s, last_age_s, …
    deploy: dict | None = None     # the deploy agent's state.json {age_s, state}; None → no agent on this box
    deploy_busy_s: int | None = None  # how long the agent's lock has been held (None → free)
    archive: dict | None = None    # the newest data archive {name, age_s, size}
    room: dict | None = None       # {known, age_s, polls}; None → the space is off
    voice: dict = field(default_factory=dict)  # {voice_on, voice_ready, dictation, stt_ready, provider}


# --- the checks (pure) ------------------------------------------------------------------------------------------


def check_server(f: Facts) -> CheckResult:
    if f.health is None:
        return CheckResult("server", RED, f"down — {f.health_error or 'no answer'}")
    if f.health.get("env") != f.instance:
        return CheckResult("server", RED, f"answers as {f.health.get('env')!r}, not {f.instance!r}")
    detail = f"v{f.health.get('version') or '?'} · {round(f.health_ms or 0)} ms"
    return CheckResult("server", AMBER if (f.health_ms or 0) > SERVER_SLOW_MS else GREEN, detail)


def check_state(f: Facts) -> CheckResult:
    if f.state_status is None:
        return CheckResult("state", AMBER, "no server.token in the instance's secrets.yaml to ask with")
    if f.state_status == 200:
        return CheckResult("state", GREEN, "readable")
    return CheckResult("state", RED, f"/v1/state → {f.state_status or 'no answer'}")


def check_mood(f: Facts) -> CheckResult:
    if f.mood.get("present") and f.mood.get("complete"):
        return CheckResult("mood", GREEN, f"complete · {f.mood.get('theme') or 'no theme'}")
    if f.mood.get("present"):
        return CheckResult("mood", RED, "today's reading is incomplete")
    if not f.replied_today:  # v5.2 review #1: only a turn (or a start) computes it — nobody has asked for it yet
        return CheckResult("mood", AMBER, "no reading yet today — no turn yet")
    return CheckResult("mood", AMBER if f.hour < MOOD_DUE_HOUR else RED, "no reading yet today")


def check_model(f: Facts) -> CheckResult:
    if f.services.get("server") not in (None, "running"):
        return CheckResult("model", OFF, "the server isn't running")
    fails = f.model_failures_1h
    if fails >= MODEL_FAILS_RED:
        return CheckResult("model", RED, f"{fails} failures / timeouts in the last hour")
    if f.last_call_age_s is None:
        return CheckResult("model", AMBER, "no model call recorded")
    age = f"last call {f.last_call_age_s // 60} min ago"
    if f.model_retries_1h:
        age += f" · {f.model_retries_1h} recovered retr{'y' if f.model_retries_1h == 1 else 'ies'} in the last hour"
    if fails >= MODEL_FAILS_AMBER:
        return CheckResult("model", AMBER, f"{fails} failure(s) in the last hour · {age}")
    return CheckResult("model", AMBER if f.last_call_age_s > MODEL_STALE_S else GREEN, age)


def check_telegram(f: Facts) -> CheckResult:
    if not f.bus.get("bridge"):
        return CheckResult("telegram", OFF, "the bridge is off")
    down = [s for s in ("telegram-inbound", "telegram-outbound") if f.services.get(s) != "running"]
    if down:
        return CheckResult("telegram", RED, ", ".join(f"{s} {f.services.get(s) or 'unknown'}" for s in down))
    waiting = max(f.bus.get("inbox_pending") or 0, f.bus.get("outbox_pending") or 0)
    detail = f"inbox {f.bus.get('inbox_pending')} · outbox {f.bus.get('outbox_pending')} waiting"
    if waiting > BUS_PENDING_RED:
        return CheckResult("telegram", RED, detail)
    out = f.outbound
    if out.get("count"):  # v5.2: the outbound's failed sends in the last hour
        failing = f"{detail} · last send failed {out.get('last_at')}: {out.get('last_reason') or 'no reason given'}"
        stuck = (f.bus.get("outbox_pending") or 0) > 0
        if stuck and (out.get("streak_s") or 0) >= OUTBOUND_RED_S and (out.get("last_age_s") or 0) <= \
                OUTBOUND_RECENT_S:
            return CheckResult("telegram", RED, f"sends failing for {out['streak_s'] // 60} min · {failing}")
        return CheckResult("telegram", AMBER, failing)
    return CheckResult("telegram", AMBER if waiting > BUS_PENDING_AMBER else GREEN, detail)


def check_scheduler(f: Facts) -> CheckResult:
    if not f.scheduler.get("enabled"):
        return CheckResult("scheduler", OFF, "the scheduler is off")
    age = f.scheduler.get("age_s")
    if age is None:
        return CheckResult("scheduler", AMBER, "no firing recorded")
    status = RED if age > SCHED_RED_S else AMBER if age > SCHED_AMBER_S else GREEN
    return CheckResult("scheduler", status, f"last firing {age // 60} min ago")


def check_disk(f: Facts) -> CheckResult:
    if f.disk_free is None:
        return CheckResult("disk", AMBER, "unknown")
    status = RED if f.disk_free < DISK_RED else AMBER if f.disk_free < DISK_AMBER else GREEN
    return CheckResult("disk", status, f"{round(f.disk_free * 100)} % free")


def check_marker(f: Facts) -> CheckResult:
    if f.marker is None:
        return CheckResult("marker", AMBER, "the data root has no env-marker")
    if f.marker != f.instance:
        return CheckResult("marker", RED, f"marked {f.marker!r}, not {f.instance!r}")
    return CheckResult("marker", GREEN, f.marker)


_SHA = re.compile(r"[0-9a-f]{40}")


def _ref(ref: Any) -> str:
    """A deploy ref as the page shows it: a release tag as it is, a commit as its first 12 characters."""
    text = str(ref or "?")
    return text[:12] if _SHA.fullmatch(text) else text


def _ago(seconds: int) -> str:
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds < 2 * 86400:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400} d"


def check_deploy(f: Facts) -> CheckResult:
    """v5.2: the deploy agent — its last tick (state.json's age), the instance's last deploy, its lock."""
    if f.deploy is None:
        return CheckResult("deploy", OFF, "no deploy agent on this box")
    if f.deploy_busy_s is not None and f.deploy_busy_s > DEPLOY_LOCK_RED_S:
        return CheckResult("deploy", RED, f"the agent's lock held for {f.deploy_busy_s // 60} min")
    state = f.deploy.get("state") or {}
    last = (state.get("last") or {}).get(f.instance) if isinstance(state.get("last"), dict) else None
    age = int(f.deploy.get("age_s") or 0)
    detail = f"last tick {_ago(age)} ago"
    if isinstance(last, dict):
        detail += f" · last deploy {_ref(last.get('ref'))}: {last.get('result') or '?'}"
    if f.deploy_busy_s is not None:
        detail += " · a deploy step is running"
    failed = isinstance(last, dict) and last.get("result") != "ok"
    return CheckResult("deploy", AMBER if age > DEPLOY_TICK_AMBER_S or failed else GREEN, detail)


def check_archive(f: Facts) -> CheckResult:
    """v5.2: prod's newest data archive (the agent archives before each deploy); dev keeps none."""
    if f.instance != ARCHIVED_INSTANCE:
        return CheckResult("archive", OFF, f"{f.instance} keeps no archives")
    if f.archive is None:
        return CheckResult("archive", AMBER, "no data archive in backups/")
    age = int(f.archive.get("age_s") or 0)
    size = f.archive.get("size") or 0
    detail = f"newest {f.archive.get('name')} · {_ago(age)} ago · {size / 1_000_000:.0f} MB"
    return CheckResult("archive", AMBER if age > ARCHIVE_AMBER_S else GREEN, detail)


def check_drift(f: Facts) -> CheckResult:
    """v5.2: the image the instance runs against the newest one waiting — a release waiting for ``confirm`` (prod),
    ``main`` not deployed (dev: its CI failed, or it is behind what dev runs; green while its CI is pending)."""
    if f.deploy is None:
        return CheckResult("drift", OFF, "no deploy agent on this box")
    side = (f.deploy.get("state") or {}).get(f.instance) or {}
    current = _ref(side.get("current")) if side.get("current") else "?"
    waiting = side.get("waiting")
    if not waiting:
        return CheckResult("drift", GREEN, f"runs {current} — the newest")
    waiting = str(waiting)
    if not waiting.startswith("main "):  # a release, waiting for the owner's confirm
        return CheckResult("drift", AMBER, f"runs {current} · {waiting} waits for confirm")
    pending = "(CI pending)" in waiting or "(CI none)" in waiting
    return CheckResult("drift", GREEN if pending else AMBER, f"runs {current} · {waiting}")


def check_room(f: Facts) -> CheckResult:
    """v5.2: when the Agora room last called — never red (the room never blocks her)."""
    if f.room is None:
        return CheckResult("room", OFF, "the room is off")
    if not f.room.get("known"):
        return CheckResult("room", OFF, "the server doesn't say when the room called")
    age, polls = f.room.get("age_s"), bool(f.room.get("polls"))
    limit = ROOM_POLL_AMBER_S if polls else ROOM_OBSERVE_AMBER_S
    how = "the bridge polls" if polls else "observes only"
    if age is None:
        return CheckResult("room", AMBER, "the room hasn't called since the server started")
    return CheckResult("room", AMBER if age > limit else GREEN, f"last call {_ago(age)} ago · {how}")


def check_voice(f: Facts) -> CheckResult:
    """v5.2: a voice feature on needs its key — her voice the ElevenLabs key and a voice id, dictation its
    recognizer's key. Presence only: a key's value is never read."""
    v = f.voice
    if not v.get("voice_on") and not v.get("dictation"):
        return CheckResult("voice", OFF, "her voice and dictation are off")
    missing = []
    if v.get("voice_on") and not v.get("voice_ready"):
        missing.append("her voice is on without the ElevenLabs key and a voice id")
    if v.get("dictation") and not v.get("stt_ready"):
        missing.append(f"dictation is on without the {v.get('provider') or 'recognizer'} key")
    if missing:
        return CheckResult("voice", AMBER, " · ".join(missing))
    parts = (["her voice: ElevenLabs ready"] if v.get("voice_on") else []) + \
        ([f"dictation: {v.get('provider')} ready"] if v.get("dictation") else [])
    return CheckResult("voice", GREEN, " · ".join(parts))


_CHECKS = (check_server, check_state, check_mood, check_model, check_telegram, check_scheduler, check_disk,
           check_marker, check_deploy, check_archive, check_drift, check_room, check_voice)


def evaluate(f: Facts) -> list[CheckResult]:
    return [check(f) for check in _CHECKS]


# --- gathering the facts ----------------------------------------------------------------------------------------


HTTP_MAX_BYTES = 8_000_000  # v5.6: her prompt is up to 1 MB of text, more as JSON; v5.7: a page of 100 long messages
REFUSAL_MAX_BYTES = 10_000  # v5.7: a refusal's body (its "detail" line)
THUMB_MAX_BYTES = 1_000_000  # v5.7: a thumbnail
PICTURE_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")  # what a server gives as a picture


def _json_or_none(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        return None


def urllib_http(url: str, headers: dict, *, timeout: float = 5.0) -> tuple[int, Any, float]:
    """A GET with a short timeout → ``(status, json or None, elapsed ms)``; any failure → status 0. v5.7: a refusal's
    own JSON body (``{"detail": …}``) comes with its status."""
    start = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
            body = resp.read(HTTP_MAX_BYTES)
            status = resp.status
    except urllib.error.HTTPError as exc:
        with exc, contextlib.suppress(OSError):
            return exc.code, _json_or_none(exc.read(REFUSAL_MAX_BYTES)), (time.monotonic() - start) * 1000
        return exc.code, None, (time.monotonic() - start) * 1000
    except (OSError, ValueError):
        return 0, None, (time.monotonic() - start) * 1000
    return status, _json_or_none(body), (time.monotonic() - start) * 1000


def urllib_raw(url: str, headers: dict, *, timeout: float = 5.0, limit: int = THUMB_MAX_BYTES) -> tuple[int, bytes, str]:
    """v5.7: a GET of a picture → ``(status, bytes, media type)``; any failure, another type or one over ``limit`` bytes
    (v5.9: a whole picture is larger than a thumbnail), and one that came shorter than it said → no bytes (status 0 when
    nothing usable came)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
            media = resp.headers.get_content_type()
            data, whole = resp.read(limit + 1), resp.headers.get("Content-Length") or ""
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, b"", ""
    except (OSError, ValueError):
        return 0, b"", ""
    cut = whole.isdigit() and len(data) < min(int(whole), limit)  # the connection ended before the picture did
    return (200, data, media) if media in PICTURE_TYPES and len(data) <= limit and not cut else (0, b"", "")


def urllib_file(url: str, headers: dict, *, timeout: float = 20.0, limit: int) -> tuple[int, bytes, str | None]:
    """v5.10: a GET of any file → ``(200, bytes, None)``; a refusal → its status and its own line; no answer, a file over
    ``limit`` bytes and one that came shorter than it said → status 0 and why, never a part of it."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
            data, whole = resp.read(limit + 1), resp.headers.get("Content-Length") or ""
    except urllib.error.HTTPError as exc:
        said = None
        with exc, contextlib.suppress(OSError):
            said = _json_or_none(exc.read(REFUSAL_MAX_BYTES))
        detail = said.get("detail") if isinstance(said, dict) else None
        return exc.code, b"", detail if isinstance(detail, str) else None
    except (OSError, ValueError, HTTPException):
        return 0, b"", None
    if len(data) > limit:
        return 0, b"", "the file is larger than the panel takes"
    if whole.isdigit() and len(data) < int(whole):
        return 0, b"", "the file didn't come whole"
    return 200, data, None


def urllib_post(url: str, headers: dict, *, timeout: float = 90.0, body: Any = None) -> tuple[int, Any, float]:
    """v5.2: a POST → ``(status, json or None, elapsed ms)``; any failure → status 0. The model probe sends no body;
    v5.5's switch "now" sends ``body`` as JSON (``POST /v1/command``). v5.8: a refusal's own JSON body (``{"detail": …}``)
    comes with its status, as in :func:`urllib_http`. v5.10: ``bytes`` go as they are (an upload)."""
    start = time.monotonic()
    try:
        raw = isinstance(body, bytes)
        data = b"" if body is None else body if raw else json.dumps(body).encode("utf-8")
        if body is not None:
            headers = {**headers, "Content-Type": "application/octet-stream" if raw else "application/json"}
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(100_000)
            status = resp.status
    except urllib.error.HTTPError as exc:
        with exc, contextlib.suppress(OSError):
            return exc.code, _json_or_none(exc.read(REFUSAL_MAX_BYTES)), (time.monotonic() - start) * 1000
        return exc.code, None, (time.monotonic() - start) * 1000
    except (OSError, ValueError):
        return 0, None, (time.monotonic() - start) * 1000
    return status, _json_or_none(body), (time.monotonic() - start) * 1000


def _when(ts: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.astimezone()


def outbound_facts(failures: list[dict], now: datetime) -> dict[str, Any]:
    """The outbound's failed sends (oldest first) → ``{count, streak_s, last_age_s, last_at, last_reason}``: the
    streak is the newest run of failures with no pause longer than :data:`OUTBOUND_GAP_S`."""
    whens = [(w, f) for f in failures if (w := _when(f.get("ts"))) is not None]
    if not whens:
        return {"count": 0}
    last_when, last = whens[-1]
    start = last_when
    for when, _f in reversed(whens[:-1]):
        if (start - when).total_seconds() > OUTBOUND_GAP_S:
            break
        start = when
    return {"count": len(whens), "streak_s": int((last_when - start).total_seconds()),
            "last_age_s": max(0, int((now - last_when).total_seconds())), "last_at": last_when.strftime("%H:%M"),
            "last_reason": last.get("reason") or ""}


def room_facts(space_on: bool, state: Any, now: datetime) -> dict[str, Any] | None:
    """v5.2: the room's last call from ``/v1/state``'s ``agora`` — ``None`` while the space is off."""
    if not space_on:
        return None
    agora = state.get("agora") if isinstance(state, dict) else None
    if not isinstance(agora, dict):
        return {"known": False}
    poll, observe = _when(agora.get("last_poll")), _when(agora.get("last_observe"))
    last = max([w for w in (poll, observe) if w is not None], default=None)
    return {"known": True, "polls": poll is not None,
            "age_s": max(0, int((now - last).total_seconds())) if last is not None else None}


def voice_facts(config: dict, state: Any) -> dict[str, Any]:
    """v5.2: the voice features on and ready — her voice from ``/v1/state``'s ``voice`` (its switch and whether the
    server can voice her), else the instance's settings; dictation from its settings (presence of the key only)."""
    voice = state.get("voice") if isinstance(state, dict) else None
    if isinstance(voice, dict):
        voice_on, voice_ready = bool(voice.get("enabled")), bool(voice.get("available"))
    else:
        voice_on, voice_ready = bool(config.get("telegram_voice")), bool(config.get("tts_ready"))
    return {"voice_on": voice_on, "voice_ready": voice_ready, "dictation": bool(config.get("dictation")),
            "stt_ready": bool(config.get("stt_ready")), "provider": config.get("stt_provider")}


def gather(inst: rd.Instance, now: datetime, *, http: Http, services: Callable[[rd.Instance], dict],
           deploy: dict | None = None, deploy_busy_s: int | None = None) -> Facts:
    """The facts for one instance: two probes of its server (no model call), the readers, its containers; v5.2 the
    deploy agent's state (read once per run by the runner), the archive, the outbound's failures, the room, the
    voice."""
    base = inst.url.rstrip("/")
    status, body, ms = http(f"{base}/v1/health", {})
    f = Facts(instance=inst.name, hour=now.hour)
    if status == 200 and isinstance(body, dict):
        f.health, f.health_ms = body, ms
    else:
        f.health_error = f"HTTP {status}" if status else "unreachable"
    token = rd.server_token(inst)
    state: Any = None
    if token:
        f.state_status, state, _ = http(f"{base}/v1/state", {"Authorization": f"Bearer {token}"})
        state = state if f.state_status == 200 else None
    f.mood = rd.mood_today(inst, today=now.date().isoformat())
    f.replied_today = rd.replied_today(inst, now=now)
    u = rd.errors(inst, now=now)
    f.model_failures_1h = u["model_failures_1h"]
    f.model_retries_1h = u.get("model_retries_1h", 0)
    f.last_call_age_s = rd._last_call_age(inst, now)
    f.services = {name: info.get("state") for name, info in (services(inst) or {}).items()}
    f.bus = rd.bus(inst)
    f.scheduler = rd.scheduler(inst, now=now)
    disks = rd.box([inst.root])["disks"]
    disk = disks.get(str(inst.root))
    f.disk_free = disk["free"] / disk["total"] if disk and disk["total"] else None
    f.marker = rd.marker(inst)
    f.outbound = outbound_facts(rd.outbound_failures(inst, now=now), now)
    f.deploy, f.deploy_busy_s = deploy, deploy_busy_s
    f.archive = rd.newest_archive(inst, now=now) if inst.name == ARCHIVED_INSTANCE else None
    f.room = room_facts(isinstance(f.health, dict) and "agora" in f.health, state, now)
    f.voice = voice_facts(rd.voice_config(inst), state)
    return f


# --- the runner -------------------------------------------------------------------------------------------------


class HealthRunner:
    """Evaluate every instance's checks (every minute in :meth:`loop`); keep the history (``health.jsonl`` + the hourly
    rollups) and the incidents in the panel's folder."""

    def __init__(self, instances: list[rd.Instance], history_path: Path, *, http: Http = urllib_http,
                 services: Callable[[rd.Instance], dict] = lambda inst: {},
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 on_run: Callable[[dict[str, list[CheckResult]]], object] | None = None,
                 redact: Callable[[str, str], str] | None = None,
                 events: Callable[[str, datetime, datetime], list[dict]] | None = None,
                 agent_lock: Path | str | None = None) -> None:
        self.instances = instances
        self.agent_lock = agent_lock  # v5.2: the deploy agent's lock; its state.json lies beside it
        self._busy_since: datetime | None = None  # since when the agent's lock has been held (across runs)
        self.on_run = on_run  # v2.11: the alerts look at every run's results
        self.history_path = Path(history_path)
        self.http = http
        self.services = services
        self.clock = clock
        self.redact = redact  # (instance, text) → text: an incident's first red detail is redacted
        self.store = hs.HealthStore(self.history_path, clock=clock)
        self.incidents = Incidents(self.history_path.parent, clock=clock, events=events)
        self.latest: dict[str, list[CheckResult]] = {}
        self.last_run: str | None = None

    def _clean(self, instance: str, text: str) -> str:
        return self.redact(instance, text) if self.redact is not None and text else text

    def _deploy(self, now: datetime) -> tuple[dict | None, int | None]:
        """The deploy agent's state (once per run) and how long its lock has been held — ``(None, None)`` with no
        agent on this box."""
        try:
            deploy = rd.deploy_state(self.agent_lock, now=now)
        except Exception:  # noqa: BLE001 — a reader's surprise is "no agent", never a failed run
            deploy = None
        if deploy is None:
            self._busy_since = None
            return None, None
        if gd.agent_busy(self.agent_lock):
            self._busy_since = self._busy_since or now
            return deploy, int((now - self._busy_since).total_seconds())
        self._busy_since = None
        return deploy, None

    def run_once(self) -> dict[str, list[CheckResult]]:
        now = self.clock()
        deploy, busy_s = self._deploy(now)
        for inst in self.instances:
            try:
                results = evaluate(gather(inst, now, http=self.http, services=self.services, deploy=deploy,
                                          deploy_busy_s=busy_s))
            except Exception as exc:  # noqa: BLE001 — one instance's surprise never stops the others' checks
                results = [CheckResult("server", RED, f"the checks failed: {type(exc).__name__}")]
            self.latest[inst.name] = results
            self.store.add({"ts": now.isoformat(timespec="seconds"), "instance": inst.name,
                            "checks": {r.name: r.status for r in results},
                            "details": {r.name: r.detail for r in results}})
            self.incidents.observe(inst.name, now, {
                r.name: (r.status, self._clean(inst.name, r.detail) if r.status == RED else "") for r in results})
        self.store.maintain(now)
        self.last_run = now.isoformat(timespec="seconds")
        if self.on_run is not None:
            try:
                self.on_run(self.latest)
            except Exception:  # noqa: BLE001 — an alert problem never stops the checks
                _log.warning("the alert hook failed", exc_info=False)
        return self.latest

    def snapshot(self, range_name: str = "24h") -> dict[str, Any]:
        """The latest results with, per check, its recent minutes (``history``), its 48-cell ``strip`` and its
        ``uptime`` over the range; per instance a ``summary`` (the checks per state and the uptime over 24 h, 7 d and
        30 d). The figures end at the last run."""
        now = (datetime.fromisoformat(self.last_run) if self.last_run else None) or self.clock()
        span = hs.RANGES[range_name]
        instances: dict[str, list] = {}
        summary: dict[str, dict] = {}
        for name, results in self.latest.items():
            window = self.store.window(name, span, now)
            per, _minutes, _red = hs.counts_of(window)
            strips = hs.strip(window)
            instances[name] = [asdict(r) | {"threshold": THRESHOLDS.get(r.name, ""),
                                            "history": self.store.recent(name, r.name),
                                            "strip": strips.get(r.name, [None] * hs.CELLS),
                                            "uptime": hs.check_uptime(per.get(r.name, {}))} for r in results]
            summary[name] = {s: sum(1 for r in results if r.status == s) for s in hs.STATES} | {
                "uptime": {k: self.store.uptime(name, v, now)["instance"] for k, v in hs.RANGES.items()}}
        probes = {name: self.store.probes.get(name) for name in self.latest}  # v5.2: each one's last probe
        return {"last_run": self.last_run, "range": range_name, "instances": instances, "summary": summary,
                "probes": probes}

    async def loop(self, interval: float = 60.0) -> None:
        while True:
            await asyncio.to_thread(self.run_once)
            await asyncio.sleep(interval)
