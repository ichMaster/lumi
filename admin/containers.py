"""The container seam (v2.10, LUMI-255): status / start / stop / restart / logs of an instance's services.

One real implementation, :class:`DockerRunner`: the Docker Engine API over ``/var/run/docker.sock`` (stdlib
``http.client`` over a unix socket — no new dependency). Containers are found by their compose labels
(``com.docker.compose.project`` + ``…service``), never by a name built from a request; only the three known
services and the three actions exist. :func:`check_action` is the pure rule every action passes first — an action
on **prod** needs the typed confirmation ``prod``. Docker unreachable → ``unknown``, never an exception to the
caller of :meth:`DockerRunner.list`.

v5.2 (LUMI-347): :meth:`DockerRunner.sample` reads each container of a group — an instance's three services, or the
``box`` group (the panel's own container, compose project ``lumi-admin``) — with **GET requests only**: its inspect and
one stats sample (``stats?stream=false&one-shot=true``). :func:`reduce_inspect` and :func:`reduce_stats` build the
kept fields one by one, so a container's ``Env``, its ``Mounts``, its binds and any other label never leave this
module. The panel's own container is sampled, never acted on.
"""

from __future__ import annotations

import http.client
import io
import json
import socket
import struct
import tarfile
import urllib.parse
from datetime import UTC, datetime
from typing import Any, Protocol

from core.authored import BY_PATH, REPO_ROOT

SERVICES = ("server", "telegram-inbound", "telegram-outbound")
ACTIONS = ("start", "stop", "restart")
PROD_CONFIRM = "prod"
STOP_GRACE_S = 300  # the compose stop_grace_period: SIGTERM → her session close (summary + facts) → exit
CLEAN_EXITS = {0, 137, 143}  # a clean exit, SIGKILL after the grace, SIGTERM — all a stop, not a crash
LOG_TAIL_MAX = 2000
PANEL_PROJECT = "lumi-admin"  # deploy/admin/compose.yaml `name:` — the panel's own compose project
PANEL_SERVICE = "admin"
PANEL_GROUP = "box"  # the Containers view's group for the panel itself
STATS_TIMEOUT_S = 5.0
EVENTS = ("start", "stop", "die", "restart")  # v5.4: the container events the audit's docker watcher reads
EVENTS_MAX = 5000  # the most events one read keeps
APP_ROOT = "/app"  # v5.6: where an instance's image keeps the code (Dockerfile)
OVERLAY_MOUNT = "/settings/authored"  # v5.6: deploy/compose/compose.yaml — the instance's copies of her texts
OVERLAY_CODE = "core/authored.py"  # v5.6: the code that reads them — an image without it ignores the mount
RELEASE_FILE_MAX = 1_000_000
TEXTS_KEPT = 200  # the texts of past containers go once this many are kept


class Refused(Exception):
    """An action the panel never sends to Docker; ``str(exc)`` says why (and what to type, for prod)."""


def check_action(instance: str, service: str, action: str, confirm: str | None, *, instances: set[str]) -> None:
    """Raise :class:`Refused` unless the action is allowed: a known instance, service and action — and, on prod,
    the typed confirmation ``prod``. Pure: plain data in, nothing sent anywhere."""
    if instance not in instances:
        raise Refused(f"unknown instance {instance!r}")
    if service not in SERVICES:
        raise Refused(f"unknown service {service!r} — one of {', '.join(SERVICES)}")
    if action not in ACTIONS:
        raise Refused(f"unknown action {action!r} — one of {', '.join(ACTIONS)}")
    if instance == "prod" and (confirm or "").strip() != PROD_CONFIRM:
        raise Refused(f"{action} on prod needs the typed confirmation — type {PROD_CONFIRM!r}")


class ContainerRunner(Protocol):
    def list(self, instance: str) -> dict[str, dict]: ...
    def act(self, instance: str, service: str, action: str, confirm: str | None = None) -> dict: ...
    def logs(self, instance: str, service: str, tail: int = 200, *, since: int | None = None,
             until: int | None = None, timestamps: bool = False) -> list[str]: ...  # v5.3: since / until + timestamps;
    # the box group readable
    def groups(self) -> list[str]: ...  # v5.2: the instances, then the box (the panel itself)
    def sample(self, group: str) -> dict[str, dict]: ...  # v5.2: GET only — the reduced inspect + one stats sample
    def events(self, since: int, until: int) -> list[dict]: ...  # v5.4: GET only — the reduced container events
    def image(self, instance: str) -> dict: ...  # v5.6: the server's image name, whether it mounts the overlay
    def release_file(self, instance: str, path: str) -> str: ...  # v5.6: GET only — one of her texts in that image


# --- the Docker Engine API over a unix socket -------------------------------------------------------------------


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float) -> None:
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._path)
        self.sock = sock


class DockerAPI:
    """A minimal Docker Engine API client: one request per call, over the daemon's unix socket."""

    def __init__(self, socket_path: str = "/var/run/docker.sock", timeout: float = 10.0) -> None:
        self.socket_path = socket_path
        self.timeout = timeout

    def request(self, method: str, path: str, *, timeout: float | None = None) -> tuple[int, bytes]:
        conn = _UnixConnection(self.socket_path, timeout or self.timeout)
        try:
            conn.request(method, path, headers={"Host": "docker"})
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def json(self, path: str) -> Any:
        status, body = self.request("GET", path)
        if status != 200:
            raise OSError(f"docker GET {path} → {status}")
        return json.loads(body)


def demux_logs(raw: bytes) -> list[str]:
    """Docker's multiplexed log stream (8-byte frames: stream, 0, 0, 0, size big-endian) → text lines. A stream
    without frames (a TTY container) is read as plain text."""
    out: list[bytes] = []
    i = 0
    if len(raw) >= 8 and raw[0] in (0, 1, 2) and raw[1:4] == b"\0\0\0":
        while i + 8 <= len(raw):
            size = struct.unpack(">I", raw[i + 4:i + 8])[0]
            out.append(raw[i + 8:i + 8 + size])
            i += 8 + size
        text = b"".join(out)
    else:
        text = raw
    return text.decode("utf-8", errors="replace").splitlines()


def _state(inspect: dict) -> str:
    st = inspect.get("State") or {}
    status = st.get("Status")
    if status == "running":
        return "running"
    if status == "restarting" or st.get("Restarting"):
        return "restarting"
    if status in ("exited", "dead"):
        return "stopped" if st.get("ExitCode") in CLEAN_EXITS else "crashed"
    return "stopped" if status in ("created", "paused") else "unknown"


def _uptime(started_at: str | None, now: datetime) -> int | None:
    if not started_at or started_at.startswith("0001"):
        return None
    try:
        start = datetime.fromisoformat(started_at[:19] + "+00:00")
    except ValueError:
        return None
    return max(0, int((now - start).total_seconds()))


# --- v5.2: what a sample keeps (pure; built field by field — never Env, Mounts, binds or other labels) ------------


def docker_time(ts: Any) -> str | None:
    """A Docker timestamp (``2026-11-19T21:52:08.123456789Z``) → ISO seconds in UTC; the zero time → ``None``."""
    if not isinstance(ts, str) or not ts or ts.startswith("0001"):
        return None
    try:
        return datetime.fromisoformat(ts[:19] + "+00:00").isoformat(timespec="seconds")
    except ValueError:
        return None


def _ports(ins: dict) -> list[str]:
    bound = ((ins.get("NetworkSettings") or {}).get("Ports") or {})
    out = []
    for port, binds in sorted(bound.items()):
        for b in binds or []:
            if isinstance(b, dict):
                out.append(f"{b.get('HostIp') or '*'}:{b.get('HostPort')} → {port}")
    return out


def reduce_inspect(ins: dict) -> dict[str, Any]:
    """The fields of an inspect the panel keeps (see the module doc)."""
    st = ins.get("State") or {}
    labels = (ins.get("Config") or {}).get("Labels") or {}
    health = st.get("Health") if isinstance(st.get("Health"), dict) else {}
    policy = ((ins.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name")
    return {"state": _state(ins), "health": health.get("Status") or None,
            "started_at": docker_time(st.get("StartedAt")), "finished_at": docker_time(st.get("FinishedAt")),
            "restart_count": ins.get("RestartCount"), "exit_code": st.get("ExitCode"),
            "oom_killed": bool(st.get("OOMKilled")), "image": labels.get("io.lumi.build"),
            "created": docker_time(ins.get("Created")), "restart_policy": policy or None, "ports": _ports(ins),
            "name": (ins.get("Name") or "").lstrip("/")}


def _int(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def reduce_stats(stats: dict) -> dict[str, Any]:
    """The cumulative counters of one stats sample: the CPU (the container's and the system's, the online CPUs), the
    memory used (the usage minus the page cache: ``inactive_file`` on cgroup v2, ``cache`` on v1) and its limit, the
    network and block I/O bytes."""
    cpu = stats.get("cpu_stats") or {}
    usage = cpu.get("cpu_usage") or {}
    online = _int(cpu.get("online_cpus")) or len(usage.get("percpu_usage") or []) or None
    mem = stats.get("memory_stats") or {}
    inner = mem.get("stats") or {}
    cache = _int(inner.get("inactive_file")) if "inactive_file" in inner else _int(inner.get("cache"))
    used = _int(mem.get("usage"))
    rx = tx = 0
    nets = stats.get("networks") or {}
    for net in nets.values():
        rx += _int((net or {}).get("rx_bytes")) or 0
        tx += _int((net or {}).get("tx_bytes")) or 0
    rd = wr = 0
    for row in (stats.get("blkio_stats") or {}).get("io_service_bytes_recursive") or []:
        op = str((row or {}).get("op", "")).lower()
        if op == "read":
            rd += _int(row.get("value")) or 0
        elif op == "write":
            wr += _int(row.get("value")) or 0
    return {"cpu_total": _int(usage.get("total_usage")), "cpu_system": _int(cpu.get("system_cpu_usage")),
            "cpu_online": online, "mem_used": None if used is None else max(0, used - (cache or 0)),
            "mem_limit": _int(mem.get("limit")), "net_rx": rx if nets else None, "net_tx": tx if nets else None,
            "blk_read": rd, "blk_write": wr}


def _exit(value: Any) -> int | None:
    text = str(value) if isinstance(value, str | int) and not isinstance(value, bool) else ""
    return int(text) if text.lstrip("-").isdigit() else None


def reduce_events(body: bytes) -> list[dict[str, Any]]:
    """v5.4 (LUMI-358): Docker's ``/events`` answer (one JSON object per line) → ``{time, action, project, service,
    exit_code}`` per container event of :data:`EVENTS` that carries both compose labels — no other attribute (no
    name, no image, no other label) leaves this function."""
    out: list[dict[str, Any]] = []
    for raw in body.splitlines():
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(ev, dict) or ev.get("Type") != "container" or ev.get("Action") not in EVENTS:
            continue
        attrs = (ev.get("Actor") or {}).get("Attributes") or {}
        project, service = attrs.get("com.docker.compose.project"), attrs.get("com.docker.compose.service")
        if not isinstance(project, str) or not isinstance(service, str):
            continue
        nano = ev.get("timeNano")
        when = nano / 1e9 if isinstance(nano, int) else ev.get("time")
        if not isinstance(when, int | float):
            continue
        out.append({"time": float(when), "action": ev["Action"], "project": project, "service": service,
                    "exit_code": _exit(attrs.get("exitCode"))})
        if len(out) >= EVENTS_MAX:
            break
    return out


def _only_file(archive: bytes) -> str:
    """v5.6: the one file of a container's archive answer (a tar), as text."""
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
            member = next((m for m in tar if m.isfile()), None)
            if member is None or member.size > RELEASE_FILE_MAX:
                raise OSError("the image's file can't be read")
            return tar.extractfile(member).read().decode("utf-8")
    except (tarfile.TarError, UnicodeDecodeError) as exc:
        raise OSError(f"the image's file can't be read: {type(exc).__name__}") from None


class DockerRunner:
    """The panel's runner: each instance's compose project → its three services, through :class:`DockerAPI`."""

    def __init__(self, projects: dict[str, str], api: DockerAPI | None = None, *, clock=lambda: datetime.now(UTC),
                 panel_project: str = PANEL_PROJECT):
        self.projects = projects  # instance → compose project (lumi-prod / lumi-dev)
        self.api = api or DockerAPI()
        self.clock = clock
        self.panel_project = panel_project
        self._texts: dict[tuple[str, str], str] = {}  # v5.6: (container id, path) → the image's text
        self._overlay: dict[str, bool] = {}  # v5.6: container id → whether its code reads her texts' copies

    def _found(self, project: str, services: tuple[str, ...]) -> dict[str, dict]:
        filters = urllib.parse.quote(json.dumps({"label": [f"com.docker.compose.project={project}"]}))
        out: dict[str, dict] = {}
        for c in self.api.json(f"/containers/json?all=1&filters={filters}"):
            labels = c.get("Labels") or {}
            if labels.get("com.docker.compose.project") != project:
                continue  # trust the labels we read, not only the filter
            service = labels.get("com.docker.compose.service")
            if service in services:
                out[service] = c
        return out

    def _containers(self, instance: str) -> dict[str, dict]:
        return self._found(self.projects[instance], SERVICES)

    def groups(self) -> list[str]:
        return [*self.projects, PANEL_GROUP]

    def _group(self, group: str) -> tuple[str, tuple[str, ...]] | None:
        if group == PANEL_GROUP:
            return self.panel_project, (PANEL_SERVICE,)
        return (self.projects[group], SERVICES) if group in self.projects else None

    def sample(self, group: str) -> dict[str, dict]:
        """v5.2: per container of the group, the reduced inspect plus (while it runs) one stats sample — GET only.
        Docker unreachable → every container ``unknown``; one failing → that one ``unknown``; never an exception."""
        spec = self._group(group)
        if spec is None:
            return {}
        project, services = spec
        try:
            found = self._found(project, services)
        except (OSError, ValueError, http.client.HTTPException):
            return {s: {"state": "unknown"} for s in services}
        out: dict[str, dict] = {}
        for service in services:
            c = found.get(service)
            if c is None:
                out[service] = {"state": "missing"}
                continue
            try:
                kept = reduce_inspect(self.api.json(f"/containers/{c['Id']}/json"))
            except (OSError, ValueError, http.client.HTTPException):
                out[service] = {"state": "unknown"}
                continue
            if kept["state"] == "running":
                try:
                    status, body = self.api.request("GET", f"/containers/{c['Id']}/stats?stream=false&one-shot=true",
                                                    timeout=STATS_TIMEOUT_S)
                    if status == 200:
                        kept |= reduce_stats(json.loads(body))
                except (OSError, ValueError, http.client.HTTPException):
                    pass  # the state without figures for this minute
            out[service] = kept
        return out

    def list(self, instance: str) -> dict[str, dict]:
        """Per service: state, started_at, uptime_s, restart_count, image tag — ``unknown`` when Docker can't say."""
        if instance not in self.projects:
            return {}
        try:
            found = self._containers(instance)
        except (OSError, ValueError, http.client.HTTPException):
            return {s: {"state": "unknown"} for s in SERVICES}
        now = self.clock()
        out: dict[str, dict] = {}
        for service in SERVICES:
            c = found.get(service)
            if c is None:
                out[service] = {"state": "missing"}
                continue
            try:
                ins = self.api.json(f"/containers/{c['Id']}/json")
            except (OSError, ValueError, http.client.HTTPException):
                out[service] = {"state": "unknown"}
                continue
            started = (ins.get("State") or {}).get("StartedAt")
            labels = (ins.get("Config") or {}).get("Labels") or {}
            out[service] = {"state": _state(ins), "started_at": started, "uptime_s": _uptime(started, now),
                            "restart_count": ins.get("RestartCount"), "image": labels.get("io.lumi.build"),
                            "name": (ins.get("Name") or "").lstrip("/")}
        return out

    def act(self, instance: str, service: str, action: str, confirm: str | None = None) -> dict:
        check_action(instance, service, action, confirm, instances=set(self.projects))
        c = self._containers(instance).get(service)
        if c is None:
            raise Refused(f"{instance}/{service} has no container to {action} (recreate it with compose)")
        grace = f"?t={STOP_GRACE_S}" if action in ("stop", "restart") else ""
        status, body = self.api.request("POST", f"/containers/{c['Id']}/{action}{grace}",
                                        timeout=STOP_GRACE_S + 30)
        if status not in (204, 304):
            raise OSError(f"docker {action} {instance}/{service} → {status}: {body[:200]!r}")
        return {"instance": instance, "service": service, "action": action,
                "result": "done" if status == 204 else "already so"}

    def logs(self, instance: str, service: str, tail: int = 200, *, since: int | None = None,
             until: int | None = None, timestamps: bool = False) -> list[str]:
        """A container's last ``tail`` log lines (GET only). v5.3 (LUMI-352): ``since`` (unix seconds) and Docker's own
        ``timestamps`` for the log explorer, and the ``box`` group — the panel's own container — readable too; ``until``
        ends the read, so an old range gets its own newest lines, not today's (code review #14)."""
        spec = self._group(instance)
        if spec is None or service not in spec[1]:
            return []
        try:
            c = self._found(*spec).get(service)
            if c is None:
                return []
            n = max(1, min(int(tail), LOG_TAIL_MAX))
            query = f"stdout=1&stderr=1&tail={n}" + ("&timestamps=1" if timestamps else "") + (
                f"&since={int(since)}" if since is not None else "") + (f"&until={int(until)}" if until is not None
                                                                       else "")
            status, body = self.api.request("GET", f"/containers/{c['Id']}/logs?{query}")
        except (OSError, ValueError, http.client.HTTPException):
            return []
        return demux_logs(body) if status == 200 else []


    def _server(self, instance: str) -> dict:
        c = self._containers(instance).get("server") if instance in self.projects else None
        if c is None:
            raise OSError(f"{instance} has no server container")
        return c

    def image(self, instance: str) -> dict:
        """v5.6 (LUMI-368): the instance's server container — its image's name (``v5.6.0``) and whether it mounts the
        overlay of her texts **and** its code reads it: an older compose file has no mount, and an older image ignores
        one (a rollback before v5.6 under the new compose file). An ``OSError`` when Docker can't say."""
        cid = self._server(instance)["Id"]
        ins = self.api.json(f"/containers/{cid}/json")
        labels = (ins.get("Config") or {}).get("Labels") or {}
        mounted = any((m or {}).get("Destination") == OVERLAY_MOUNT for m in ins.get("Mounts") or [])
        return {"release": str(labels.get("io.lumi.build") or "?"), "mounted": mounted and self._reads_overlay(cid)}

    def _reads_overlay(self, cid: str) -> bool:
        """Whether the container's code has the overlay (``core/authored.py``, v5.6) — one GET, kept per container."""
        if cid not in self._overlay:
            status, body = self.api.request("GET", "/containers/" + cid + "/archive?path="
                                                   + urllib.parse.quote(f"{APP_ROOT}/{OVERLAY_CODE}"))
            if status not in (200, 404):
                raise OSError(f"docker GET {OVERLAY_CODE} → {status}")
            self._overlay = dict(list(self._overlay.items())[-7:]) | {cid: status == 200}
        return self._overlay[cid]

    def release_file(self, instance: str, path: str) -> str:
        """v5.6 (LUMI-368): one of her authored texts as the instance's own image holds it — a GET of the container's
        archive, for a path of the allowlist only, kept per container (an image's file never changes)."""
        if path not in BY_PATH:
            raise ValueError(f"{path!r} is not one of her editable texts")
        cid = self._server(instance)["Id"]
        if (cid, path) not in self._texts:
            status, body = self.api.request("GET", f"/containers/{cid}/archive?path="
                                                   f"{urllib.parse.quote(f'{APP_ROOT}/{path}')}")
            if status != 200:
                raise OSError(f"docker GET {path} of {instance} → {status}")
            self._texts = {k: v for k, v in self._texts.items() if k[0] == cid or len(self._texts) < TEXTS_KEPT}
            self._texts[(cid, path)] = _only_file(body)
        return self._texts[(cid, path)]

    def events(self, since: int, until: int) -> list[dict]:
        """v5.4 (LUMI-358): the container events between ``since`` and ``until`` (unix seconds), reduced by
        :func:`reduce_events` — one GET; with ``until`` given Docker answers and closes instead of streaming. A refusal
        or an unreachable daemon raises ``OSError`` (the watcher tries again next minute)."""
        filters = urllib.parse.quote(json.dumps({"type": ["container"], "event": list(EVENTS)}))
        status, body = self.api.request("GET", f"/events?since={int(since)}&until={int(until)}&filters={filters}")
        if status != 200:
            raise OSError(f"docker GET /events → {status}")
        return reduce_events(body)


class FakeRunner:
    """An in-memory runner for tests and local runs: the three services per instance, start / stop / restart; v5.2
    the box group (the panel) and :meth:`sample` (the state, plus whatever a test puts in ``samples``)."""

    def __init__(self, instances: list[str]) -> None:
        self.instances = list(instances)
        self.state = {(i, s): "running" for i in instances for s in SERVICES}
        self.restarts = {(i, s): 0 for i in instances for s in SERVICES}
        self.calls: list[tuple[str, str, str]] = []
        self.log_lines: dict[tuple[str, str], list[str]] = {}
        self.samples: dict[tuple[str, str], dict] = {}  # (group, service) → fields merged into its sample
        self.images = {i: {"release": "test", "mounted": True} for i in instances}  # v5.6
        self.release_texts: dict[tuple[str, str], str] = {}  # v5.6: (instance, path) → its image's text (else this code's)
        self.docker_down = False  # v5.6: image() / release_file() raise, as an unreachable daemon does
        self.docker_events: list[dict] = []  # v5.4: {time, action, project, service, exit_code}, as Docker's are kept

    def image(self, instance: str) -> dict:
        if self.docker_down or instance not in self.images:
            raise OSError("no docker daemon")
        return dict(self.images[instance])

    def release_file(self, instance: str, path: str) -> str:
        self.image(instance)
        if path not in BY_PATH:
            raise ValueError(path)
        return self.release_texts.get((instance, path)) or (REPO_ROOT / path).read_text(encoding="utf-8")

    def groups(self) -> list[str]:
        return [*self.instances, PANEL_GROUP]

    def sample(self, group: str) -> dict[str, dict]:
        services = (PANEL_SERVICE,) if group == PANEL_GROUP else SERVICES if group in self.instances else ()
        out = {}
        for s in services:
            state = "running" if group == PANEL_GROUP else self.state[(group, s)]
            out[s] = {"state": state, "health": None, "started_at": None, "finished_at": None,
                      "restart_count": 0 if group == PANEL_GROUP else self.restarts[(group, s)], "exit_code": 0,
                      "oom_killed": False, "image": "test", "created": None, "restart_policy": "unless-stopped",
                      "ports": [], "name": f"lumi-{group}-{s}-1"} | self.samples.get((group, s), {})
        return out

    def list(self, instance: str) -> dict[str, dict]:
        if not any(i == instance for i, _ in self.state):
            return {}
        return {s: {"state": self.state[(instance, s)], "restart_count": self.restarts[(instance, s)],
                    "image": "test", "started_at": None, "uptime_s": None, "name": f"lumi-{instance}-{s}-1"}
                for s in SERVICES}

    def act(self, instance: str, service: str, action: str, confirm: str | None = None) -> dict:
        check_action(instance, service, action, confirm, instances={i for i, _ in self.state})
        self.calls.append((instance, service, action))
        self.state[(instance, service)] = "stopped" if action == "stop" else "running"
        if action == "restart":
            self.restarts[(instance, service)] += 1
        return {"instance": instance, "service": service, "action": action, "result": "done"}

    def logs(self, instance: str, service: str, tail: int = 200, *, since: int | None = None,
             until: int | None = None, timestamps: bool = False) -> list[str]:
        """The lines a test put in ``log_lines``: a line may start with Docker's stamp (``2026-…Z text``); without
        ``timestamps`` the stamp is taken off, ``since`` keeps the stamped lines at or after it and ``until`` those
        before it (as Docker does), then the newest ``tail``."""
        lines = self.log_lines.get((instance, service), [])
        out = []
        for line in lines:
            stamp, _, text = line.partition(" ")
            when = _stamp_s(stamp)
            if since is not None and when is not None and when < since:
                continue
            if until is not None and when is not None and when >= until:
                continue
            out.append(line if timestamps or when is None else text)
        return out[-tail:]

    def events(self, since: int, until: int) -> list[dict]:
        """v5.4: the events a test put in ``docker_events`` from ``since`` through the second ``until`` (as Docker
        does)."""
        return [dict(e) for e in self.docker_events if since <= e["time"] < until + 1]


def _stamp_s(text: str) -> int | None:
    """The whole unix seconds of a Docker log stamp (``2026-11-10T13:00:00.5Z``), or ``None``."""
    if not text.endswith("Z") or "T" not in text:
        return None
    try:
        return int(datetime.fromisoformat(text[:19] + "+00:00").timestamp())
    except ValueError:
        return None
