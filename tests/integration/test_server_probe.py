"""v5.2 LUMI-348 — the server's ``POST /v1/probe`` (owner only, one at a time, never the turn lock) and
``/v1/state``'s ``agora`` (the room's last calls, on a server with the space on). The mock model — no paid call."""

from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from core.agent import Core
from core.llm import MockLLMClient
from server.app import create_app
from state.local_store import JsonRepository
from tests._agora_world import NOW, OWNER_AUTH, ROOM_AUTH, agora_client, make_core, make_space

TOKEN = "probe-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class HeldClient(MockLLMClient):
    """A reply that waits until the test lets it go."""

    def __init__(self, hold: threading.Event) -> None:
        super().__init__(replies="так")
        self.hold = hold
        self.entered = threading.Event()

    def reply(self, *a, **kw):
        self.entered.set()
        self.hold.wait(10)
        return super().reply(*a, **kw)


def _client(tmp_path, factory=None) -> TestClient:
    core = Core(llm=MockLLMClient(states={"reply": "так", "emotion": "calm", "intensity": 0.5}),
                repository=JsonRepository(tmp_path / "s.json"), canon="C", model="m", llm_factory=factory)
    return TestClient(create_app(core, token=TOKEN, env="dev", version="5.2.0"))


def test_the_probe_is_the_owners_and_answers_with_its_shape(tmp_path):
    client = _client(tmp_path)
    out = client.post("/v1/probe", headers=AUTH)
    assert out.status_code == 200 and set(out.json()) == {"ok", "model", "ms", "answer", "error"}
    assert out.json()["ok"] is True and out.json()["model"] == "m"
    assert client.post("/v1/probe").status_code == 401
    room = agora_client(tmp_path / "room")
    assert room.post("/v1/probe", headers=ROOM_AUTH).status_code == 403
    assert room.post("/v1/probe", headers=OWNER_AUTH).status_code == 200


def test_a_second_probe_while_one_runs_is_409(tmp_path):
    hold = threading.Event()
    held = HeldClient(hold)
    client = _client(tmp_path, factory=lambda _p, _m: held)
    first: dict = {}
    runner = threading.Thread(target=lambda: first.setdefault("r", client.post("/v1/probe", headers=AUTH)))
    runner.start()
    assert held.entered.wait(5)
    assert client.post("/v1/probe", headers=AUTH).status_code == 409
    hold.set()
    runner.join(10)
    assert first["r"].status_code == 200 and first["r"].json()["ok"] is True


def test_the_probe_answers_while_a_turn_holds_the_lock(tmp_path):
    client = _client(tmp_path)
    service = client.app.state.service
    assert service.lock.acquire(blocking=False)  # a turn is running
    try:
        assert client.post("/v1/probe", headers=AUTH).json()["ok"] is True
    finally:
        service.lock.release()


def test_state_carries_the_rooms_last_calls_only_with_the_space_on(tmp_path):
    off = _client(tmp_path / "off").get("/v1/state", headers=AUTH).json()
    assert "agora" not in off
    client = agora_client(tmp_path)
    assert client.get("/v1/state", headers=OWNER_AUTH).json()["agora"] == {"last_observe": None, "last_poll": None}
    line = {"id": "$1", "speaker": "Ада", "text": "Добрий ранок", "ts": "2026-11-16T08:00:00+02:00"}
    assert client.post("/v1/observe", json={"channel": "agora", "lines": [line]}, headers=ROOM_AUTH).status_code == 200
    assert client.get("/v1/initiative", headers=ROOM_AUTH).status_code == 200
    agora = client.get("/v1/state", headers=OWNER_AUTH).json()["agora"]
    assert agora == {"last_observe": NOW.isoformat(timespec="seconds"), "last_poll": NOW.isoformat(timespec="seconds")}


def test_after_a_restart_the_last_observe_falls_back_to_the_newest_stored_line(tmp_path):
    first = agora_client(tmp_path)
    line = {"id": "$1", "speaker": "Ада", "text": "Добрий ранок", "ts": "2026-11-16T07:55:00+02:00"}
    first.post("/v1/observe", json={"channel": "agora", "lines": [line]}, headers=ROOM_AUTH)
    again = agora_client(tmp_path / "again", core=make_core(tmp_path / "again"),
                         space=make_space(tmp_path))  # a new server over the same room store
    agora = again.get("/v1/state", headers=OWNER_AUTH).json()["agora"]
    assert agora["last_observe"] == "2026-11-16T07:55:00+02:00" and agora["last_poll"] is None
