"""v5.2 LUMI-348 — the five new checks (deploy, archive, drift, room, voice), the outbound's failed sends in the
``telegram`` check, the thresholds, and their readers over fixture files (the deploy agent's ``state.json``, the
archives, the outbound log, the keys present). Pure checks over plain facts; fixture folders; an injected clock."""

from __future__ import annotations

import fcntl
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from admin import health as hl
from admin import readers as rd

pytestmark = pytest.mark.usefixtures("roomy_admin_disk")  # the world's disk, never the host's (tests/conftest.py)

TZ = timezone(timedelta(hours=2))
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=TZ)


def _f(instance: str = "prod", **kw) -> hl.Facts:
    return hl.Facts(instance=instance, **kw)


def _deploy(age_s=60, **state) -> dict:
    return {"age_s": age_s, "state": state}


# --- deploy ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("deploy, busy, status, words", [
    (None, None, hl.OFF, "no deploy agent"),
    (_deploy(60, last={"prod": {"ref": "v5.1.0", "result": "ok", "at": "x"}}), None, hl.GREEN, "v5.1.0: ok"),
    (_deploy(20 * 60), None, hl.AMBER, "last tick 20 min ago"),  # the timer ticks every 5 minutes
    (_deploy(60, last={"prod": {"ref": "v5.2.0", "result": "rolled back: smoke red", "at": "x"}}), None, hl.AMBER,
     "rolled back"),
    (_deploy(60), 31 * 60, hl.RED, "held for 31 min"),
    (_deploy(60), 5 * 60, hl.GREEN, "a deploy step is running"),
])
def test_the_deploy_check(deploy, busy, status, words):
    r = hl.check_deploy(_f(deploy=deploy, deploy_busy_s=busy))
    assert r.status == status and words in r.detail


def test_a_dev_commit_is_shown_short():
    sha = "6b80895" + "0" * 33
    r = hl.check_deploy(_f("dev", deploy=_deploy(60, last={"dev": {"ref": sha, "result": "ok"}})))
    assert "6b8089500000:" in r.detail and sha not in r.detail


# --- archive -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("instance, archive, status", [
    ("dev", None, hl.OFF),
    ("prod", None, hl.AMBER),
    ("prod", {"name": "data-20261120-0500-v5.1.0.tar.gz", "age_s": 7 * 3600, "size": 412_000_000}, hl.GREEN),
    ("prod", {"name": "data-20261020-0500-v5.0.0.tar.gz", "age_s": 31 * 86400, "size": 1}, hl.AMBER),
])
def test_the_archive_check(instance, archive, status):
    assert hl.check_archive(_f(instance, archive=archive)).status == status


# --- drift -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("instance, side, status, words", [
    ("prod", None, hl.OFF, "no deploy agent"),
    ("prod", {"current": "v5.1.0"}, hl.GREEN, "runs v5.1.0 — the newest"),
    ("prod", {"current": "v5.1.0", "waiting": "v5.2.0"}, hl.AMBER, "v5.2.0 waits for confirm"),
    ("dev", {"current": "a" * 40, "waiting": "main bbbbbbbbbbbb (CI red)"}, hl.AMBER, "CI red"),
    ("dev", {"current": "a" * 40, "waiting": "main bbbbbbbbbbbb (CI pending)"}, hl.GREEN, "CI pending"),
    ("dev", {"current": "a" * 40, "waiting": "main bbbbbbbbbbbb (behind what dev runs)"}, hl.AMBER, "behind"),
])
def test_the_drift_check(instance, side, status, words):
    deploy = None if side is None else _deploy(60, **{instance: side})
    r = hl.check_drift(_f(instance, deploy=deploy))
    assert r.status == status and words in r.detail


# --- room --------------------------------------------------------------------------------------------------------


def _room(last_observe=None, last_poll=None, space_on=True, agora=True):
    state = {"agora": {"last_observe": last_observe, "last_poll": last_poll}} if agora else {}
    return hl.room_facts(space_on, state, NOW)


def _ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


@pytest.mark.parametrize("room, status", [
    (_room(space_on=False), hl.OFF),
    (_room(agora=False), hl.OFF),  # an older server: it doesn't say
    (_room(), hl.AMBER),  # the room hasn't called since the server started
    (_room(_ago(90), _ago(20)), hl.GREEN),  # the bridge polls: 20 minutes is fine
    (_room(_ago(90), _ago(31)), hl.AMBER),  # … 31 is past its 30
    (_room(_ago(120)), hl.GREEN),  # observes only: 2 hours is fine
    (_room(_ago(25 * 60)), hl.AMBER),  # … 25 hours is past its 24
])
def test_the_room_check_is_never_red(room, status):
    r = hl.check_room(_f(room=room))
    assert r.status == status and r.status != hl.RED


# --- voice -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("config, state, status, words", [
    ({"telegram_voice": False, "dictation": False}, None, hl.OFF, "off"),
    ({"tts_ready": True}, {"voice": {"enabled": True, "available": True}}, hl.GREEN, "ElevenLabs ready"),
    ({"tts_ready": True}, {"voice": {"enabled": True, "available": False}}, hl.AMBER, "without the ElevenLabs key"),
    ({"telegram_voice": True, "tts_ready": False}, None, hl.AMBER, "without the ElevenLabs key"),  # from settings
    ({"dictation": True, "stt_ready": False, "stt_provider": "deepgram"}, None, hl.AMBER, "without the deepgram key"),
    ({"dictation": True, "stt_ready": True, "stt_provider": "whisper"}, None, hl.GREEN, "dictation: whisper"),
])
def test_the_voice_check(config, state, status, words):
    r = hl.check_voice(_f(voice=hl.voice_facts(config, state)))
    assert r.status == status and words in r.detail


# --- the outbound's failed sends -----------------------------------------------------------------------------------


def _telegram(failures, outbox_pending=0) -> hl.CheckResult:
    facts = _f(bus={"bridge": True, "inbox_pending": 0, "outbox_pending": outbox_pending},
               services={"telegram-inbound": "running", "telegram-outbound": "running"},
               outbound=hl.outbound_facts(failures, NOW))
    return hl.check_telegram(facts)


def _fail(minutes_ago: float, reason: str = "Timed out") -> dict:
    return {"ts": (NOW - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds"), "reason": reason}


def test_one_passing_send_failure_is_amber_never_red():
    r = _telegram([_fail(40)], outbox_pending=2)
    assert r.status == hl.AMBER and "Timed out" in r.detail


def test_ten_minutes_of_failures_with_the_outbox_waiting_is_red():
    streak = [_fail(m) for m in range(11, -1, -1)]  # one a minute, 11 minutes ago to now
    assert _telegram(streak, outbox_pending=3).status == hl.RED
    assert _telegram(streak, outbox_pending=0).status == hl.AMBER  # the outbox moved: they went through
    gapped = [_fail(40), _fail(33), _fail(1), _fail(0)]  # a pause of 32 minutes: not one streak
    assert _telegram(gapped, outbox_pending=3).status == hl.AMBER
    stale = [_fail(m) for m in range(30, 15, -1)]  # a streak that ended 16 minutes ago
    assert _telegram(stale, outbox_pending=3).status == hl.AMBER


# --- the thresholds and the order ----------------------------------------------------------------------------------


def test_thirteen_checks_in_the_designs_order_each_with_its_threshold():
    results = hl.evaluate(_f())
    assert tuple(r.name for r in results) == hl.CHECKS and len(hl.CHECKS) == 13
    assert set(hl.THRESHOLDS) == set(hl.CHECKS) and all(hl.THRESHOLDS.values())
    assert "amber < 10 % free · red < 5 %" in hl.THRESHOLDS["disk"] and "30 min" in hl.THRESHOLDS["deploy"]


# --- the readers ---------------------------------------------------------------------------------------------------


def _inst(tmp_path, name="prod") -> rd.Instance:
    root = tmp_path / name
    (root / "data").mkdir(parents=True)
    return rd.Instance(name, root, "http://127.0.0.1:1", f"lumi-{name}")


def test_the_deploy_agents_state_beside_its_lock(tmp_path):
    lock = tmp_path / "deploy" / "agent.lock"
    assert rd.deploy_state(None, now=NOW) is None and rd.deploy_state(lock, now=NOW) is None  # no agent here
    lock.parent.mkdir()
    lock.write_text("")
    state = {"prod": {"current": "v5.1.0", "waiting": "v5.2.0"}, "last": {"prod": {"ref": "v5.1.0", "result": "ok"}}}
    (lock.parent / "state.json").write_text(json.dumps(state))
    os.utime(lock.parent / "state.json", (NOW.timestamp() - 600, NOW.timestamp() - 600))
    got = rd.deploy_state(lock, now=NOW)
    assert got == {"age_s": 600, "state": state}


def test_the_newest_archive(tmp_path):
    inst = _inst(tmp_path)
    assert rd.newest_archive(inst, now=NOW) is None
    backups = inst.root / "backups"
    backups.mkdir()
    for name, days in (("data-20261020-0500-v5.0.0.tar.gz", 31), ("data-20261119-0500-v5.1.0.tar.gz", 1)):
        (backups / name).write_bytes(b"x" * 10)
        when = NOW.timestamp() - days * 86400
        os.utime(backups / name, (when, when))
    (backups / "notes.txt").write_text("not an archive")
    got = rd.newest_archive(inst, now=NOW)
    assert got == {"name": "data-20261119-0500-v5.1.0.tar.gz", "age_s": 86400, "size": 10}


def test_the_outbound_failures_are_read_redacted_and_bounded_to_the_hour(tmp_path):
    inst = _inst(tmp_path)
    (inst.root / "secrets.yaml").write_text("telegram:\n  token: '999:BOT-SECRET-TOKEN'\n")
    lines = [
        "2026-11-20 10:30:00 ERROR lumi.telegram.outbound: send failed (ids 1..2, retrying): too old",
        "2026-11-20 11:58:00 ERROR lumi.telegram.outbound: send failed (ids 3..3, retrying): "
        "HTTPError https://api.telegram.org/bot999:BOT-SECRET-TOKEN/sendMessage",
        "2026-11-20 11:59:00 INFO lumi.telegram.outbound: sent id=4",
    ]
    (inst.data / "telegram-outbound.log").write_text("\n".join(lines) + "\n")
    got = rd.outbound_failures(inst, now=NOW)
    assert len(got) == 1 and got[0]["ts"].startswith("2026-11-20T11:58:00")
    assert "BOT-SECRET-TOKEN" not in got[0]["reason"] and rd.REDACTED in got[0]["reason"]


def test_the_voice_config_reads_presence_only(tmp_path):
    inst = _inst(tmp_path)
    (inst.root / "settings.yaml").write_text("telegram:\n  voice: true\nvoice:\n  voice_id: abc\n"
                                             "dictation:\n  enabled: true\n  stt_provider: deepgram\n")
    (inst.root / "secrets.yaml").write_text("voice:\n  elevenlabs_api_key: 'el-KEY-VALUE-123'\n")
    got = rd.voice_config(inst)
    assert got == {"telegram_voice": True, "tts_ready": True, "dictation": True, "stt_provider": "deepgram",
                   "stt_ready": False}
    assert "el-KEY-VALUE-123" not in json.dumps(got)


# --- the runner: the lock held across runs ------------------------------------------------------------------------


def test_the_lock_held_past_30_minutes_across_runs_turns_deploy_red(tmp_path):
    lock = tmp_path / "deploy" / "agent.lock"
    lock.parent.mkdir()
    lock.write_text("")
    (lock.parent / "state.json").write_text(json.dumps({"prod": {"current": "v5.1.0"}}))
    now = [NOW]
    runner = hl.HealthRunner([], tmp_path / "admin" / "health.jsonl", clock=lambda: now[0], agent_lock=lock)
    assert runner._deploy(now[0])[1] is None  # free
    fd = os.open(lock, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # the agent's step
        assert runner._deploy(now[0])[1] == 0
        now[0] += timedelta(minutes=31)
        deploy, busy = runner._deploy(now[0])
        assert busy == 31 * 60 and hl.check_deploy(_f(deploy=deploy, deploy_busy_s=busy)).status == hl.RED
    finally:
        os.close(fd)
    assert runner._deploy(now[0])[1] is None  # released: the count starts again
