"""v2.11 LUMI-261 — the audit log (``admin/audit.py``) and the deploy-agent lock guard (``admin/guard.py``, the
v2.10 code review #4). ``tmp_path`` only; the agent is a subprocess holding the lock the way the real one does."""

from __future__ import annotations

import fcntl
import json
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from admin import edit as ed
from admin import guard as gd
from admin.audit import Audit

TZ = timezone(timedelta(hours=2))
SECRET = "tok-NEW-SECRET-wxyz9876"


def _clock():
    return datetime(2026, 11, 11, 17, 0, 5, tzinfo=TZ)


# --- the audit log -----------------------------------------------------------------------------------------------


def test_every_action_kind_is_one_line_newest_first(tmp_path):
    audit = Audit(tmp_path / "admin" / "audit.jsonl", clock=_clock)
    audit.record("restart", "prod", "server")
    audit.record("settings", "dev", "memory.window", changes={"memory.window": [40, 30]})
    audit.record("secret", "dev", "server.token", changes={"server.token": ed.SECRET_SHOWN})
    audit.record("rollback", "dev", "20261111-153012Z", changes={"memory.window": [30, 40]})
    audit.record("section", "dev", "schedule", changes={"schedule": "(section edited)"})
    audit.record("promote", "prod", "memory.window", result="refused: a change on prod needs the typed confirmation")
    rows = audit.read()
    assert [r["action"] for r in rows] == ["promote", "section", "rollback", "secret", "settings", "restart"]
    assert rows[0]["result"].startswith("refused:") and rows[-1]["result"] == "done"
    assert {k: v for k, v in rows[4].items() if k not in ("prev", "hash", "generation", "line")} == {
        "ts": "2026-11-11T17:00:05+02:00", "source": "panel", "action": "settings", "instance": "dev", "agent": None,
        "target": "memory.window", "changes": {"memory.window": [40, 30]}, "result": "done"}
    assert [r["action"] for r in audit.read(instance="prod")] == ["promote", "restart"]
    assert stat.S_IMODE(audit.path.stat().st_mode) == 0o600


def test_a_secret_change_is_logged_as_secret_and_a_stray_value_is_redacted(tmp_path):
    audit = Audit(tmp_path / "audit.jsonl", clock=_clock)
    audit.record("secret", "dev", "server.token", changes={"server.token": ed.SECRET_SHOWN})
    audit.record("restart", "dev", "server", result=f"failed: a careless error with {SECRET}",
                 redact=lambda text: text.replace(SECRET, "•••"))
    text = audit.path.read_text(encoding="utf-8")
    assert SECRET not in text and '"server.token": "(secret)"' in text and "•••" in text


def test_the_log_rotates_at_its_cap_and_reads_across_the_generations(tmp_path):
    audit = Audit(tmp_path / "audit.jsonl", clock=_clock, max_bytes=600)
    for n in range(12):
        audit.record("restart", "dev", f"server-{n}")
    assert (tmp_path / "audit.jsonl.1").exists() and audit.path.stat().st_size <= 600
    rows = audit.read(limit=5)
    assert [r["target"] for r in rows] == [f"server-{n}" for n in (11, 10, 9, 8, 7)]
    assert all(json.loads(line) for line in audit.path.read_text().splitlines())


# --- v5.4 LUMI-357: the sources, the chain, verify, the generations, the filters, the export ------------------------


def _chain(tmp_path, n=6, **kw):
    audit = Audit(tmp_path / "audit.jsonl", clock=_clock, **kw)
    for i in range(n):
        audit.record("restart", "dev" if i % 2 else "prod", f"server-{i}")
    return audit


def _lines(path):
    return path.read_text(encoding="utf-8").splitlines()


def _write(path, lines):
    path.write_text("".join(x + "\n" for x in lines), encoding="utf-8")


def test_v5_4_each_line_carries_the_hash_of_the_line_before_and_the_head_the_last(tmp_path):
    import hashlib

    audit = _chain(tmp_path, 3)
    lines = _lines(audit.path)
    digest = [hashlib.sha256(x.encode("utf-8")).hexdigest() for x in lines]
    assert [json.loads(x)["prev"] for x in lines] == [None, digest[0], digest[1]]
    assert json.loads((tmp_path / "audit-head.json").read_text())["hash"] == digest[2]
    assert stat.S_IMODE((tmp_path / "audit-head.json").stat().st_mode) == 0o600
    again = Audit(audit.path, clock=_clock)  # a restarted panel chains on from the head
    again.record("stop", "dev", "server")
    assert json.loads(_lines(audit.path)[-1])["prev"] == digest[2]
    assert again.verify()["ok"] is True


def test_v5_4_the_sources_and_the_client_and_an_old_line_reads_as_panel(tmp_path):
    path = tmp_path / "audit.jsonl"
    legacy = {"ts": "2026-11-10T09:00:00+02:00", "action": "restart", "instance": "prod", "target": "server",
              "changes": {}, "result": "done"}
    _write(path, [json.dumps(legacy)])
    audit = Audit(path, clock=_clock)
    audit.record("restart", "dev", "server", client={"addr": "192.168.1.14", "browser": "Safari 18"})
    audit.record("upload", "prod", "notes/x.md", source="window", agent="lili", ts="2026-11-11T16:59:00+02:00")
    with pytest.raises(ValueError, match="unknown audit source"):
        audit.record("x", "dev", source="elsewhere")
    rows = audit.read()
    assert [(r["source"], r.get("agent"), r.get("client")) for r in rows] == [
        ("window", "lili", None), ("panel", None, {"addr": "192.168.1.14", "browser": "Safari 18"}),
        ("panel", None, None)]
    assert rows[0]["ts"] == "2026-11-11T16:59:00+02:00"  # a watcher's entry keeps its source's own time
    result = audit.verify()
    assert result["ok"] and result["entries"] == 3 and result["chained"] == 2 and result["since"] == legacy["ts"]


@pytest.mark.parametrize("damage, line", [
    ("edit", 4),        # line 3 edited → line 4 no longer follows it
    ("remove", 3),      # line 3 removed → the old line 4 (now 3) doesn't follow line 2
    ("insert", 3),      # an unchained line inserted after line 2
    ("insert_forged", 4),  # an inserted line with a right prev: the line after it no longer follows
    ("last", 6),        # the last line edited → it isn't the one the panel wrote (the head)
    ("legacy_last", 2),  # the line the chain is anchored to edited → the first chained line doesn't follow it
])
def test_v5_4_verify_names_the_first_line_that_doesnt_follow(tmp_path, damage, line):
    import hashlib

    path = tmp_path / "audit.jsonl"
    if damage == "legacy_last":
        _write(path, [json.dumps({"ts": "x", "action": "old", "result": "done"})])
    audit = _chain(tmp_path, 6 if damage != "legacy_last" else 2)
    assert audit.verify()["ok"] is True
    lines = _lines(path)
    if damage == "edit":
        lines[2] = lines[2].replace("server-2", "server-X")
    elif damage == "remove":
        del lines[2]
    elif damage == "insert":
        lines.insert(2, json.dumps({"ts": "x", "action": "planted", "result": "done"}))
    elif damage == "insert_forged":
        forged = {"ts": "x", "action": "planted", "result": "done",
                  "prev": hashlib.sha256(lines[1].encode()).hexdigest()}
        lines.insert(2, json.dumps(forged))
    elif damage == "last":
        lines[-1] = lines[-1].replace('"done"', '"refused: no"')
    else:
        lines[0] = lines[0].replace('"old"', '"older"')
    _write(path, lines)
    result = Audit(path, clock=_clock).verify()  # a fresh panel: the head comes from its file
    assert result["ok"] is False and result["broken"]["line"] == line and result["broken"]["generation"] == 0
    assert json.loads((tmp_path / "audit-head.json").read_text())["verify"]["ok"] is False  # the banner's state


def test_v5_8_a_text_with_a_line_separator_is_one_line_of_the_log(tmp_path):  # code review #1
    audit = Audit(tmp_path / "audit.jsonl", clock=_clock)
    texts = ["перший\u2028другий", "a\u2029b\x85c\x0bd", "рядок\nі ще"]
    for text in texts:
        audit.record("fact added", "prod", "facts", result="refused: busy", changes={"text": text})
    again = Audit(audit.path, clock=_clock)
    again.record("restart", "dev", "server")
    assert again.verify()["ok"] is True and [e["changes"].get("text") for e in again.read()] == [None, *reversed(texts)]


def test_v5_4_a_line_put_back_as_it_was_verifies_again(tmp_path):
    audit = _chain(tmp_path, 4)
    lines = _lines(audit.path)
    original = lines[1]
    _write(audit.path, [lines[0], original.replace("server-1", "server-9"), *lines[2:]])
    assert audit.verify()["ok"] is False
    _write(audit.path, lines)
    assert audit.verify()["ok"] is True


def test_v5_4_a_head_one_line_behind_moves_on_and_a_lost_head_reads_the_last_line(tmp_path):
    audit = _chain(tmp_path, 3)
    head = tmp_path / "audit-head.json"
    lines = _lines(audit.path)
    import hashlib

    head.write_text(json.dumps({"hash": hashlib.sha256(lines[1].encode()).hexdigest()}))  # the panel stopped mid-way
    assert Audit(audit.path, clock=_clock).verify()["ok"] is True
    head.unlink()
    assert Audit(audit.path, clock=_clock).verify()["ok"] is True


def test_v5_4_twelve_generations_keep_the_chain_and_the_thirteenth_goes(tmp_path):
    audit = Audit(tmp_path / "audit.jsonl", clock=_clock, max_bytes=400)
    for n in range(80):
        audit.record("restart", "dev", f"server-{n:02d}")
    kept = sorted(p.name for p in tmp_path.glob("audit.jsonl*"))
    assert kept == sorted(["audit.jsonl"] + [f"audit.jsonl.{n}" for n in range(1, 12)])
    result = audit.verify()
    assert result["ok"] is True and result["entries"] < 80  # the oldest generations were dropped
    oldest = _lines(tmp_path / "audit.jsonl.11")[0]
    assert result["since"] == json.loads(oldest)["ts"] and json.loads(oldest)["prev"]  # its predecessor rotated out
    first_new = _lines(audit.path)[0]  # the chain crosses the cut
    import hashlib

    assert json.loads(first_new)["prev"] == hashlib.sha256(_lines(tmp_path / "audit.jsonl.1")[-1].encode()).hexdigest()
    lines = _lines(tmp_path / "audit.jsonl.5")
    lines[0] = lines[0].replace("server-", "SERVER-")
    _write(tmp_path / "audit.jsonl.5", lines)
    broken = audit.verify()["broken"]
    following = (5, 2) if len(lines) > 1 else (4, 1)  # the line after the edited one, in its generation or the next
    assert (broken["generation"], broken["line"]) == following and broken["after"] == {"generation": 5, "line": 1}


def test_v5_4_the_filters_paging_and_the_exports(tmp_path):
    audit = Audit(tmp_path / "audit.jsonl", clock=_clock)
    audit.record("restart", "prod", "server")
    audit.record("settings changed", "dev", "settings.yaml", changes={"memory.window": [40, 30]}, source="outside",
                 ts="2026-11-11T12:00:00+02:00")
    audit.record("upload", "prod", "notes/a.md", source="window", agent="lili")
    audit.record("promote", "prod", "memory.window", result="refused: needs prod")
    audit.record("deploy", "prod", "v5.4.0", source="agent", result="failed: the smoke says: health")
    pick = lambda **f: [r["action"] for r in audit.entries(**f)[0]]  # noqa: E731
    assert pick(source="panel") == ["promote", "restart"]
    assert pick(instance="dev") == ["settings changed"] and pick(agent="lili") == ["upload"]
    assert pick(result="refused") == ["promote"] and pick(result="failed") == ["deploy"]
    assert pick(action="upload") == ["upload"] and pick(q="MEMORY.WINDOW") == ["promote", "settings changed"]
    # v5.4 LUMI-360: several sources (the view's chips) and "refused or failed"
    assert pick(source=("outside", "window")) == ["upload", "settings changed"]
    assert pick(result=("refused", "failed")) == ["deploy", "promote"]
    assert pick(source=("panel", "agent"), result=("refused", "failed"), instance="prod") == ["deploy", "promote"]
    assert pick(start=datetime(2026, 11, 11, 13, 0, tzinfo=TZ)) == ["deploy", "promote", "upload", "restart"]
    assert pick(end=datetime(2026, 11, 11, 13, 0, tzinfo=TZ)) == ["settings changed"]
    first, more = audit.entries(limit=2)
    assert [r["action"] for r in first] == ["deploy", "promote"] and more
    rest, more = audit.entries(before=first[-1]["hash"], limit=10)
    assert [r["action"] for r in rest] == ["upload", "settings changed", "restart"] and not more
    assert (first[0]["generation"], first[0]["line"]) == (0, 5)
    rows = audit.entries()[0]
    csv_text = Audit.as_csv(rows)
    assert csv_text.splitlines()[0] == "ts,source,instance,agent,action,target,result,changes,client,hash"
    assert '"{""memory.window"": [40, 30]}"' in csv_text and len(csv_text.splitlines()) == 6
    jl = [json.loads(x) for x in Audit.as_jsonl(rows).splitlines()]
    assert [r["action"] for r in jl] == [r["action"] for r in rows] and "line" not in jl[0] and jl[0]["hash"]


# --- the agent lock guard -----------------------------------------------------------------------------------------

_HOLDER = """
import fcntl, sys, time
f = open(sys.argv[1], "w")
fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
print("locked", flush=True)
sys.stdin.read()
"""


def test_busy_while_the_agent_holds_its_lock_and_free_after(tmp_path):
    lock = tmp_path / "agent.lock"
    lock.write_text("")
    agent = subprocess.Popen([sys.executable, "-c", _HOLDER, str(lock)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    try:
        assert agent.stdout.readline().strip() == "locked"
        assert gd.agent_busy(lock) is True
        with pytest.raises(gd.Busy, match="deploy step is running"):
            with gd.agent_lock(lock):
                raise AssertionError("the body must not run")  # pragma: no cover
    finally:
        agent.stdin.close()
        agent.wait(timeout=10)
    assert gd.agent_busy(lock) is False


def test_a_missing_lock_guards_nothing(tmp_path):
    assert gd.agent_busy(tmp_path / "nope.lock") is False and gd.agent_busy(None) is False


def test_the_agent_cant_start_while_a_panel_action_holds_the_lock(tmp_path):
    lock = tmp_path / "agent.lock"
    lock.write_text("")
    lock.chmod(0o444)  # mounted read-only into the panel: flock needs no write access
    with gd.agent_lock(lock):
        with open(lock) as other:  # the agent's own open — another open file description
            with pytest.raises(OSError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with open(lock) as other:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)  # released with the action


def test_an_unreadable_lock_fails_closed(tmp_path):
    lock = tmp_path / "agent.lock"
    lock.write_text("")
    lock.chmod(0)
    try:
        if not _readable_by_us(lock):
            with pytest.raises(gd.Busy, match="can't read"):
                with gd.agent_lock(lock):
                    pass  # pragma: no cover
    finally:
        lock.chmod(0o600)


def _readable_by_us(path) -> bool:
    try:
        open(path).close()
    except OSError:
        return False
    return True  # root reads anything: nothing to prove there
