"""Log retention — trim_log_days keeps the last N days across the three log shapes, in place."""
import threading
import time
from datetime import date, datetime

from core import logtrim
from core.logtrim import LOG_FILES, trim_log_days, trim_lumi_logs

_TODAY = date(2026, 7, 20)


def test_trims_leading_date_lines_keeps_continuations(tmp_path):
    p = tmp_path / "lumi.log"
    p.write_text(
        "2026-07-01 10:00:00 INFO old line\n"
        "  a traceback continuation of the old line\n"
        "2026-07-19 10:00:00 INFO recent line\n"
        "  its continuation\n",
        encoding="utf-8",
    )
    assert trim_log_days(p, days=10, today=_TODAY) is True
    kept = p.read_text(encoding="utf-8")
    assert "old line" not in kept and "traceback continuation" not in kept  # dropped with its record
    assert "recent line" in kept and "its continuation" in kept            # kept with its record


def test_trims_mood_block_markers(tmp_path):
    p = tmp_path / "mood.log"
    p.write_text(
        "===== 2026-07-01 =====\n# старий гороскоп\n"
        "===== 2026-07-18 =====\n# свіжий гороскоп\n",
        encoding="utf-8",
    )
    trim_log_days(p, days=10, today=_TODAY)
    kept = p.read_text(encoding="utf-8")
    assert "старий" not in kept and "свіжий" in kept


def test_trims_jsonl_by_ts_field(tmp_path):
    p = tmp_path / "cache-log.jsonl"
    p.write_text(
        '{"ts": "2026-07-02T00:24:21+03:00", "kind": "old"}\n'
        '{"ts": "2026-07-20T00:24:21+03:00", "kind": "new"}\n',
        encoding="utf-8",
    )
    trim_log_days(p, days=10, today=_TODAY)
    kept = p.read_text(encoding="utf-8")
    assert '"old"' not in kept and '"new"' in kept


def test_noop_when_all_within_window_preserves_inode(tmp_path):
    p = tmp_path / "lumi.log"
    p.write_text("2026-07-19 10:00:00 INFO recent\n", encoding="utf-8")
    ino_before = p.stat().st_ino
    assert trim_log_days(p, days=10, today=_TODAY) is False  # nothing older → didn't rewrite
    assert p.stat().st_ino == ino_before                     # untouched


def test_in_place_rewrite_keeps_same_inode(tmp_path):
    # The rewrite truncates the SAME inode (not a rename) so a concurrent O_APPEND writer stays valid.
    p = tmp_path / "lumi.log"
    p.write_text("2026-07-01 10:00:00 INFO old\n2026-07-19 10:00:00 INFO new\n", encoding="utf-8")
    ino_before = p.stat().st_ino
    assert trim_log_days(p, days=10, today=_TODAY) is True
    assert p.stat().st_ino == ino_before


def test_missing_file_is_a_noop(tmp_path):
    assert trim_log_days(tmp_path / "nope.log", days=10, today=_TODAY) is False


def test_trim_lumi_logs_covers_the_known_logs(tmp_path):
    for name in LOG_FILES:
        (tmp_path / name).write_text("2026-07-01 10:00:00 x\n2026-07-19 10:00:00 y\n", encoding="utf-8")
    assert trim_lumi_logs(tmp_path, days=10) >= 0  # returns a count, never raises


# --- v5.9.2: the server trims too ------------------------------------------------------------------------------------
def test_the_logs_keep_ten_days_and_the_two_ledgers_keep_more(tmp_path):
    old, recent = "2026-07-01", "2026-07-19"
    names = ("lumi.log", "telegram-inbound.log", "telegram-outbound.log")
    for name in names:
        (tmp_path / name).write_text(f"{old} 10:00:00 x\n{recent} 10:00:00 y\n", encoding="utf-8")
    jsonl = ("cache-log.jsonl", "tool-log.jsonl", "media-ledger.jsonl", "tools.jsonl", "actions.jsonl", "outbox.jsonl",
             "inbox.jsonl", "usage-ledger.jsonl")
    ancient = "2025-01-01"
    for name in jsonl:
        (tmp_path / name).write_text("".join(f'{{"ts": "{d}T10:00:00+03:00"}}\n' for d in (ancient, old, recent)),
                                     encoding="utf-8")
    assert trim_lumi_logs(tmp_path, today=_TODAY) == 7
    days = {n: [d for d in (ancient, old, recent) if d in (tmp_path / n).read_text(encoding="utf-8")]
            for n in names + jsonl}
    assert all(days[n] == [recent] for n in names + ("cache-log.jsonl", "tool-log.jsonl"))
    assert days["media-ledger.jsonl"] == days["tools.jsonl"] == [old, recent]  # the Gallery and the History read them
    # the bus, the trash's record and the sessions' history are never touched
    assert all(days[n] == [ancient, old, recent] for n in ("actions.jsonl", "outbox.jsonl", "inbox.jsonl", "usage-ledger.jsonl"))
    assert trim_lumi_logs(tmp_path, today=_TODAY) == 0  # the second pass finds nothing to cut


def test_a_line_written_during_the_trim_is_kept(tmp_path, monkeypatch):
    p = tmp_path / "lumi.log"
    p.write_text("2026-07-01 10:00:00 INFO old\n2026-07-19 10:00:00 INFO new\n", encoding="utf-8")
    writer = p.open("a", encoding="utf-8")  # another process's handler, open all along
    real, wrote = logtrim._line_date, []

    def while_choosing(line):
        if not wrote:
            wrote.append(writer.write("2026-07-20 10:00:00 INFO meanwhile\n"))
            writer.flush()
        return real(line)

    monkeypatch.setattr(logtrim, "_line_date", while_choosing)
    assert trim_log_days(p, today=_TODAY) is True
    writer.write("2026-07-20 10:00:01 INFO after\n")
    writer.close()
    assert [x.rsplit(" ", 1)[1] for x in p.read_text(encoding="utf-8").splitlines()] == ["new", "meanwhile", "after"]


def test_a_file_without_a_dated_line_and_broken_bytes_are_left_as_they_are(tmp_path):
    p = tmp_path / "lumi.log"
    p.write_text("no date here\nnor here\n", encoding="utf-8")
    assert trim_log_days(p, today=_TODAY) is False and p.read_text(encoding="utf-8").count("\n") == 2
    p.write_bytes(b"2026-07-01 old\n2026-07-19 broken \xff\xfe bytes\n")
    assert trim_log_days(p, today=_TODAY) is True and p.read_bytes() == b"2026-07-19 broken \xff\xfe bytes\n"


def test_the_server_trims_at_start_and_again_and_stops(tmp_path):
    from server.__main__ import start_log_housekeeping

    p = tmp_path / "lumi.log"
    line = "2026-07-01 10:00:00 INFO old\n2026-07-19 10:00:00 INFO new\n"
    p.write_text(line, encoding="utf-8")

    def cut() -> bool:
        end = time.monotonic() + 5
        while "old" in p.read_text(encoding="utf-8") or not p.stat().st_size:
            if time.monotonic() > end:
                return False
            time.sleep(0.01)
        return True

    stop = start_log_housekeeping(tmp_path, lambda: datetime(2026, 7, 20, 12), every_s=0.02)
    try:
        assert cut()
        p.write_text(line, encoding="utf-8")
        assert cut()  # not only at start
    finally:
        stop()
    assert not any(t.name == "lumi-log-housekeeping" for t in threading.enumerate())
    p.write_text(line, encoding="utf-8")
    time.sleep(0.1)
    assert p.read_text(encoding="utf-8") == line  # stopped
