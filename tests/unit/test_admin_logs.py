"""v5.3 (LUMI-352): the log explorer — the parsers, the merge, the filters, the context, the regex bound, the follow.
Pure over plain text and temporary files; Docker is a fake runner. No network."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from admin import containers as ct
from admin import logs as lg
from admin import readers as rd
from core.logtrim import trim_log_days

TZ = timezone(timedelta(hours=2))
NOW = datetime(2026, 11, 10, 15, 0, tzinfo=TZ)
IDENT = lambda text: text  # noqa: E731

LUMI = """2026-11-10 14:00:00,001 INFO lumi.server: started
2026-11-10 14:05:00,002 ERROR lumi.brain: inbox turn failed — kettle
Traceback (most recent call last):
  File "brain.py", line 3, in run
ValueError: kettle
2026-11-10 14:06:00,003 WARNING lumi.llm: asking once more
"""


def _inst(tmp_path: Path, name: str) -> rd.Instance:
    (tmp_path / name / "data").mkdir(parents=True)
    return rd.Instance(name, tmp_path / name, "http://x", f"lumi-{name}")


# --- the parsers ----------------------------------------------------------------------------------------------------


def test_a_lumi_line_keeps_its_level_logger_and_folds_its_traceback():
    got = lg.parse_lumi(LUMI.splitlines(), "dev-lumi", TZ)
    assert [(e.level, e.logger, e.message) for e in got] == [
        ("INFO", "lumi.server", "started"), ("ERROR", "lumi.brain", "inbox turn failed — kettle"),
        ("WARNING", "lumi.llm", "asking once more")]
    assert got[1].traceback == ["Traceback (most recent call last):", '  File "brain.py", line 3, in run',
                                "ValueError: kettle"]
    assert got[1].when == datetime(2026, 11, 10, 14, 5, tzinfo=TZ)


def test_a_continuation_with_no_line_before_it_is_dropped():
    got = lg.parse_lumi(["  File \"x.py\", line 1", "2026-11-10 14:00:00 INFO lumi.x: one"], "dev-lumi", TZ)
    assert [e.message for e in got] == ["one"] and got[0].traceback == []


def test_a_mood_reading_is_one_entry_at_its_day():
    text = "\n\n===== 2026-11-09 =====\nРЕЗОЛЮЦІЯ: тиша\nТЕМА: calm\n\n===== 2026-11-10 =====\nРЕЗОЛЮЦІЯ: світло\n"
    got = lg.parse_mood(text, "dev-mood", TZ)
    assert [(e.when.date().isoformat(), e.message, e.traceback, e.logger) for e in got] == [
        ("2026-11-09", "РЕЗОЛЮЦІЯ: тиша", ["ТЕМА: calm"], "mood"), ("2026-11-10", "РЕЗОЛЮЦІЯ: світло", [], "mood")]


def test_a_docker_stamped_line_takes_dockers_time_and_a_lumi_lines_level():
    lines = ["2026-11-10T12:59:00.123456789Z 2026-11-10 14:59:00 ERROR lumi.server: boom",
             "2026-11-10T12:59:00.2Z Traceback (most recent call last):",
             "2026-11-10T12:59:00.3Z   File \"server.py\", line 9",
             "2026-11-10T12:59:00.4Z KeyError: 'x'",
             "2026-11-10T12:59:01Z INFO:     127.0.0.1 - \"GET /v1/health\" 200",
             "no stamp at all"]
    got = lg.parse_docker(lines, "dev-ctr", TZ, service="server")
    assert [(e.level, e.logger, e.message, e.service) for e in got] == [
        ("ERROR", "lumi.server", "boom", "server"), ("INFO", "uvicorn", '127.0.0.1 - "GET /v1/health" 200', "server")]
    assert got[0].when == datetime(2026, 11, 10, 14, 59, 0, 123456, tzinfo=TZ)
    assert got[0].traceback == ["Traceback (most recent call last):", '  File "server.py", line 9', "KeyError: 'x'"]
    assert got[1].traceback == ["no stamp at all"]


def test_v5_3_review_13_a_uvicorn_error_keeps_its_level_and_its_traceback_under_an_error_floor():
    lines = ["2026-11-10T12:59:00Z ERROR:    Exception in ASGI application",
             "2026-11-10T12:59:00Z Traceback (most recent call last):",
             "2026-11-10T12:59:00Z   File \"app.py\", line 3, in turn",
             "2026-11-10T12:59:00Z RuntimeError: boom",
             "2026-11-10T12:59:01Z WARNING:  Invalid HTTP request received.",
             "2026-11-10T12:59:02Z INFO:     Application startup complete.",
             "2026-11-10T12:59:03Z plain text that names ERROR: in its middle"]
    got = lg.parse_docker(lines, "dev-ctr", TZ, service="server")
    assert [(e.level, e.logger, e.message) for e in got] == [
        ("ERROR", "uvicorn", "Exception in ASGI application"), ("WARNING", "uvicorn", "Invalid HTTP request received."),
        ("INFO", "uvicorn", "Application startup complete."), (None, None, "plain text that names ERROR: in its middle")]
    assert got[0].traceback[-1] == "RuntimeError: boom"
    assert [e.message for e in got if lg.Filters(level="ERROR").eligible(e)] == ["Exception in ASGI application"]
    assert [e.message for e in got if lg.Filters(level="WARNING", logger="uvicorn").eligible(e)] == [
        "Exception in ASGI application", "Invalid HTTP request received."]


def test_a_deploy_log_line_parses_by_its_leading_time():
    got = lg.parse_deploy(["2026-11-10 14:30:00 dev: sha-abc is live", "  a wrapped line"], "box-deploy", TZ)
    assert [(e.message, e.logger, e.level, e.traceback) for e in got] == [
        ("dev: sha-abc is live", "deploy", "INFO", ["  a wrapped line"])]


def test_the_sources_are_each_instances_five_then_the_boxs_two(tmp_path):
    srcs = lg.sources([_inst(tmp_path, "prod"), _inst(tmp_path, "dev")], tmp_path / "deploy")
    assert list(srcs) == ["prod-lumi", "prod-mood", "prod-tg-in", "prod-tg-out", "prod-ctr", "dev-lumi", "dev-mood",
                          "dev-tg-in", "dev-tg-out", "dev-ctr", "box-panel", "box-deploy"]
    assert srcs["dev-tg-in"].path == tmp_path / "dev" / "data" / "telegram-inbound.log"
    assert srcs["box-deploy"].path == tmp_path / "deploy" / "deploy.log" and srcs["box-panel"].path is None
    listing = lg.source_list(srcs)
    assert [g["group"] for g in listing["groups"]] == ["prod", "dev", "box"] and listing["groups"][0]["prod"]
    with pytest.raises(lg.Refused, match="unknown source"):
        lg.resolve(srcs, "dev-lumi,../x")
    with pytest.raises(lg.Refused, match="at least one"):
        lg.resolve(srcs, " , ")


def test_a_file_source_reads_its_newest_bytes_and_says_it_was_cut(tmp_path):
    inst = _inst(tmp_path, "dev")
    line = "2026-11-10 14:00:00 INFO lumi.x: " + "y" * 60 + "\n"
    (inst.data / "lumi.log").write_text(line * 100, encoding="utf-8")
    src = lg.sources([inst], None)["dev-lumi"]
    entries, note = lg.read_source(src, ct.FakeRunner(["dev"]), since=NOW - timedelta(hours=1), tz=TZ,
                                   file_limit=1000)
    assert 0 < len(entries) < 100 and note == "searched the newest 1 KB of 9 KB"
    assert lg.read_source(lg.sources([inst], None)["dev-mood"], ct.FakeRunner(["dev"]), since=NOW, tz=TZ)[1] \
        == "not there"


def test_a_container_source_reads_each_service_with_stamps_since_the_range(tmp_path):
    runner = ct.FakeRunner(["dev"])
    runner.log_lines[("dev", "server")] = ["2026-11-10T11:00:00Z old", "2026-11-10T12:30:00Z new"]
    runner.log_lines[("dev", "telegram-inbound")] = ["2026-11-10T12:40:00Z inbound up"]
    src = lg.sources([_inst(tmp_path, "dev")], None)["dev-ctr"]
    entries, note = lg.read_source(src, runner, since=NOW - timedelta(hours=1), tz=TZ)
    assert [(e.service, e.message) for e in entries] == [("server", "new"), ("telegram-inbound", "inbound up")]
    assert note is None


# --- the query ------------------------------------------------------------------------------------------------------


def _entries(n: int, src: str, start: datetime, *, every: int = 60, word_at: set[int] = frozenset(),
             level: str = "INFO") -> list[lg.Entry]:
    return [lg.Entry(start + timedelta(seconds=i * every), src, f"line {i}" + (" kettle" if i in word_at else ""),
                     "ERROR" if i in word_at else level, "lumi.brain" if i % 2 else "lumi.server", seq=i)
            for i in range(n)]


def test_the_merge_orders_every_source_by_time():
    a = _entries(3, "dev-lumi", NOW - timedelta(minutes=10), every=120)
    b = _entries(3, "prod-lumi", NOW - timedelta(minutes=9), every=120)
    got = lg.merge([a, b], ["dev-lumi", "prod-lumi"])
    assert [(e.src, e.message) for e in got] == [("dev-lumi", "line 0"), ("prod-lumi", "line 0"),
                                                ("dev-lumi", "line 1"), ("prod-lumi", "line 1"),
                                                ("dev-lumi", "line 2"), ("prod-lumi", "line 2")]


def test_level_and_logger_filters():
    entries = _entries(6, "dev-lumi", NOW - timedelta(minutes=30), word_at={3})
    f = lg.Filters(level="ERROR")
    assert [e.message for e in entries if f.eligible(e)] == ["line 3 kettle"]
    f = lg.Filters(logger="lumi.brain")
    assert [e.message for e in entries if f.eligible(e)] == ["line 1", "line 3 kettle", "line 5"]
    assert lg.Filters(level="WARNING").eligible(lg.Entry(NOW, "x", "no level")) is False  # no level counts as INFO


def test_a_match_shows_two_lines_of_its_source_around_it_and_folds_the_rest():
    entries = _entries(20, "dev-lumi", NOW - timedelta(minutes=30), word_at={10})
    got = lg.select(entries, lg.Filters(test=lg.matcher("kettle", False)), start=NOW - timedelta(hours=1), end=NOW)
    rows = got["rows"]
    assert rows[0] == {"gap": 8} and rows[-1] == {"gap": 7}
    assert [r["entry"].message for r in rows[1:-1]] == ["line 8", "line 9", "line 10 kettle", "line 11", "line 12"]
    assert [r["match"] for r in rows[1:-1]] == [False, False, True, False, False] and got["matches"] == 1


def test_context_lines_come_from_the_matches_own_source():
    dev = _entries(5, "dev-lumi", NOW - timedelta(minutes=30), word_at={2})
    prod = _entries(5, "prod-lumi", NOW - timedelta(minutes=30) + timedelta(seconds=30))
    got = lg.select(lg.merge([dev, prod], ["dev-lumi", "prod-lumi"]), lg.Filters(test=lg.matcher("kettle", False)),
                    start=NOW - timedelta(hours=1), end=NOW)
    shown = [r["entry"] for r in got["rows"] if "entry" in r]
    assert {e.src for e in shown} == {"dev-lumi"} and len(shown) == 5


def test_without_a_pattern_the_newest_lines_of_the_window_and_the_more_flag():
    entries = _entries(30, "dev-lumi", NOW - timedelta(minutes=29))
    got = lg.select(entries, lg.Filters(), start=NOW - timedelta(minutes=10), end=NOW, limit=5)
    assert [r["entry"].message for r in got["rows"]] == [f"line {i}" for i in range(25, 30)] and got["more"]
    assert lg.select(entries, lg.Filters(), start=NOW - timedelta(hours=1), end=NOW, limit=50)["more"] is False


def test_the_matches_are_capped_with_the_more_flag():
    entries = _entries(40, "dev-lumi", NOW - timedelta(minutes=39), word_at=set(range(40)))
    got = lg.select(entries, lg.Filters(test=lg.matcher("kettle", False)), start=NOW - timedelta(hours=1), end=NOW,
                    matches_max=10)
    assert got["matches"] == 10 and got["more"]
    assert [r["entry"].message for r in got["rows"] if r.get("match")][0] == "line 30 kettle"  # the newest ten


def test_at_opens_the_lines_around_a_moment():
    entries = _entries(200, "dev-lumi", NOW - timedelta(minutes=200))
    got = lg.select(entries, lg.Filters(), start=NOW, end=NOW, at=NOW - timedelta(minutes=100, seconds=10))
    rows = got["rows"]
    marked = [r["entry"].message for r in rows if r["at"]]
    assert marked == ["line 100"] and len(rows) == 2 * lg.AT_SPAN + 1 and got["more"]


def test_the_window_named_or_from_to():
    assert lg.window("6h", "", "", NOW) == (NOW - timedelta(hours=6), NOW)
    assert lg.window("custom", "2026-11-10T10:00:00", "2026-11-10T11:00", NOW) == (
        datetime(2026, 11, 10, 10, tzinfo=TZ), datetime(2026, 11, 10, 11, tzinfo=TZ))
    assert lg.window("custom", "2026-01-01T00:00:00", "", NOW)[0] == NOW - lg.RANGE_MAX
    for bad in (("2d", "", ""), ("custom", "yesterday", ""), ("custom", "2026-11-10T12:00", "2026-11-10T11:00")):
        with pytest.raises(lg.Refused):
            lg.window(*bad, NOW)


# --- the regex bound ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("pattern, why", [
    ("(a+)+$", "repeated group"), ("(.*)*", "repeated group"), (r"(\w+\s?)*x", "repeated group"),
    ("(x+)*y", "repeated group"), (r"(a)\1", "backreference"), ("a" * 201, "longer than 200"),
    ("(unclosed", "not a valid regex"), (".*a.*b.*c.*d", "open repeat"),
    # v5.3 code review #1: shapes the old check let through, each backtracking for minutes on one long line
    (r"(.|\s)*x", "alternation inside a repeat"), ("(a|aa)*c", "alternation inside a repeat"),
    ("(?:a|a)+$", "alternation inside a repeat"), (".*.*x", "open repeat"), ("a.*b.*c", "open repeat"),
    (r"\w+\s\d+", "open repeat"), (r".*\d{1,8}\d{1,8}x", "short repeats"),
    (r"\d{1,8}\d{1,8}\d{1,8}\d{1,8}\d{1,8}x", "short repeats"),
])
def test_a_pathological_regex_is_refused_naming_why(pattern, why):
    with pytest.raises(lg.Refused, match=why):
        lg.matcher(pattern, True)


_ORDINARY = [r"inbox\s+turn", r"(\d{2}:){2}\d{2}", "kettle|teapot", r"ERROR.*kettle", r"(ab)+",
             r"lumi\.(brain|server)", r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}", r"[\s\S]*x", r"time(d)? ?out"]


@pytest.mark.parametrize("pattern", _ORDINARY)
def test_an_ordinary_regex_runs(pattern):
    assert lg.matcher(pattern, True) is not None


@pytest.mark.parametrize("pattern", _ORDINARY)
def test_every_pattern_the_check_lets_through_is_fast_on_its_worst_line(pattern):
    # v5.3 code review #1: whatever passes runs in bounded time on lines built to make it backtrack (a line is cut
    # to LINE_MAX first) — Python's re holds the GIL, so a slow one would stop the panel's every thread.
    # The thread's own CPU time: on a busy machine the wall clock also counts what others ran meanwhile.
    test = lg.matcher(pattern, True)
    for line in ("a" * 5000, " " * 5000, "1." * 2500, "ab" * 2500, "ERROR " * 900, "x1:" * 1700):
        started = time.thread_time()
        test(line)
        assert time.thread_time() - started < 0.25, (pattern, line[:6])


def test_a_one_megabyte_line_is_matched_in_bounded_time():
    test = lg.matcher(r"a.*c", True)
    line = "a" * 1_000_000
    started = time.monotonic()
    assert test(line) is False
    assert time.monotonic() - started < 1.0


def test_a_text_is_a_case_insensitive_substring_and_long_text_is_refused():
    test = lg.matcher("KeTTle", False)
    assert test("the kettle boiled") and not test("tea")
    assert lg.matcher("", False) is None
    with pytest.raises(lg.Refused):
        lg.matcher("x" * 201, False)


# --- the download and the follow ------------------------------------------------------------------------------------


def test_the_download_writes_each_line_and_its_traceback():
    e = lg.Entry(NOW, "dev-lumi", "boom", "ERROR", "lumi.brain", traceback=["Traceback …", "KeyError: x"])
    rows = lg.view_rows({"rows": [{"gap": 3}, {"entry": e, "match": True, "at": False}]}, IDENT)
    assert lg.as_text(rows) == ("… 3 lines hidden\n2026-11-10 15:00:00 ERROR dev-lumi lumi.brain: boom\n"
                                "    Traceback …\n    KeyError: x\n")


def test_the_follow_sends_new_lines_reopens_a_truncated_file_and_carries_a_continuation(tmp_path):
    inst = _inst(tmp_path, "dev")
    log = inst.data / "lumi.log"
    log.write_text("2026-11-10 14:59:00 INFO lumi.x: before\n", encoding="utf-8")
    follow = lg.Follower([lg.sources([inst], None)["dev-lumi"]], ct.FakeRunner(["dev"]), now=NOW)
    assert follow.poll() == []
    with log.open("a", encoding="utf-8") as fh:
        fh.write("2026-11-10 15:00:01 ERROR lumi.x: after\nTraceback (most recent call last):\n")
    got = follow.poll()
    assert [(e.message, e.traceback) for e in got] == [("after", ["Traceback (most recent call last):"])]
    with log.open("a", encoding="utf-8") as fh:
        fh.write("ValueError: x\n2026-11-10 15:00:02 INFO lumi.x: half")  # the last line not finished yet
    rows = lg.stream_rows(follow.poll(), lg.Filters(), IDENT)
    assert rows == [rows[0]] and rows[0]["cont"] and rows[0]["traceback"] == ["ValueError: x"]
    log.write_text("2026-11-10 15:00:03 INFO lumi.x: after the trim\n", encoding="utf-8")  # another, shorter file
    assert [e.message for e in follow.poll()] == ["after the trim"]
    with log.open("a", encoding="utf-8") as fh:  # …and followed from there on, no line twice
        fh.write("2026-11-10 15:00:04 INFO lumi.x: next\n")
    assert [e.message for e in follow.poll()] == ["next"]


def test_v5_9_2_the_follow_keeps_its_place_in_a_file_cut_to_its_last_days(tmp_path):
    """The instance trims its logs (core/logtrim.py): the lines already sent never come again, the new ones do."""
    inst = _inst(tmp_path, "dev")
    log = inst.data / "lumi.log"
    old = "".join(f"2026-10-{d:02d} 10:00:00 INFO lumi.x: old {d}\n" for d in range(1, 30))
    log.write_text(old + "2026-11-09 10:00:00 INFO lumi.x: kept\n", encoding="utf-8")
    follow = lg.Follower([lg.sources([inst], None)["dev-lumi"]], ct.FakeRunner(["dev"]), now=NOW)

    def add(text: str) -> None:
        with log.open("a", encoding="utf-8") as fh:
            fh.write(text)

    add("2026-11-10 15:00:01 INFO lumi.x: one\n2026-11-10 15:00:02 INFO lumi.x: ha")  # the last line not finished yet
    assert [e.message for e in follow.poll()] == ["one"]
    assert trim_log_days(log, today=NOW.date())
    assert follow.poll() == []  # shorter now, and nothing new
    add("lf\n2026-11-10 15:00:03 INFO lumi.x: two\n")
    assert [e.message for e in follow.poll()] == ["half", "two"]
    # cut and grown past the old place between two polls: the size alone doesn't show it
    log.write_text("2026-10-01 10:00:00 INFO lumi.x: x\n" + log.read_text(encoding="utf-8"), encoding="utf-8")
    follow = lg.Follower([lg.sources([inst], None)["dev-lumi"]], ct.FakeRunner(["dev"]), now=NOW)
    assert trim_log_days(log, today=NOW.date())
    add("2026-11-10 15:00:04 INFO lumi.x: three, and longer than what was cut from the start\n")
    assert [e.message for e in follow.poll()] == ["three, and longer than what was cut from the start"]


def test_v5_9_2_the_place_is_found_when_the_cut_took_a_part_of_the_mark(tmp_path):
    path = tmp_path / "quiet.log"
    path.write_text("2026-10-01 10:00:00 INFO a: old\n2026-11-10 15:00:00 INFO a: seen\n", encoding="utf-8")
    size = path.stat().st_size
    mark = lg.mark_before(path, size)
    assert mark == path.read_bytes()  # a quiet log: the mark reaches into the days that are cut
    with path.open("rb") as fh:
        assert lg.find_place(fh, size, mark) == size
    assert trim_log_days(path, today=NOW.date())
    with path.open("a", encoding="utf-8") as fh:
        fh.write("2026-11-10 15:00:01 INFO a: new\n")
    with path.open("rb") as fh:
        fh.seek(lg.find_place(fh, size, mark))
        assert fh.read() == b"2026-11-10 15:00:01 INFO a: new\n"
    path.write_text("another file\n", encoding="utf-8")
    with path.open("rb") as fh:
        assert lg.find_place(fh, size, mark) is None


def test_the_follow_reads_a_containers_new_lines_once(tmp_path):
    runner = ct.FakeRunner(["dev"])
    runner.log_lines[("dev", "server")] = ["2026-11-10T12:59:59Z before"]
    follow = lg.Follower([lg.sources([_inst(tmp_path, "dev")], None)["dev-ctr"]], runner, now=NOW)
    assert follow.poll() == []
    runner.log_lines[("dev", "server")] += ["2026-11-10T13:00:01.5Z one", "2026-11-10T13:00:01.5Z two"]
    assert [e.message for e in follow.poll()] == ["one", "two"]
    runner.log_lines[("dev", "server")] += ["2026-11-10T13:00:01.5Z three", "2026-11-10T13:00:02Z four"]
    assert [e.message for e in follow.poll()] == ["three", "four"]
    assert follow.poll() == []


def test_review_16_a_follow_from_the_pages_newest_second_reads_back_the_lines_written_before_it(tmp_path, monkeypatch):
    """The follower began at each file's size and at now: the lines written between the page's answer and the stream,
    or in a reconnect's wait, never came. With ``after`` it reads back from that second (its whole second again)."""
    inst = _inst(tmp_path, "dev")
    log = inst.data / "lumi.log"
    log.write_text("2026-11-10 14:59:59 INFO lumi.x: shown already\n2026-11-10 15:00:00 INFO lumi.x: same second\n"
                   "2026-11-10 15:00:20 ERROR lumi.x: in the gap\nTraceback: x\n", encoding="utf-8")
    runner = ct.FakeRunner(["dev"])
    runner.log_lines[("dev", "server")] = ["2026-11-10T12:59:59Z old", "2026-11-10T13:00:10Z gap line"]
    chosen = [lg.sources([inst], None)[sid] for sid in ("dev-lumi", "dev-ctr")]
    assert lg.Follower(chosen, runner, now=NOW + timedelta(seconds=30)).poll() == []  # without it: lost
    follow = lg.Follower(chosen, runner, now=NOW + timedelta(seconds=30), after=NOW)
    got = follow.poll()
    assert [(e.message, e.traceback) for e in got] == [("same second", []), ("gap line", []),
                                                       ("in the gap", ["Traceback: x"])]
    with log.open("a", encoding="utf-8") as fh:
        fh.write("2026-11-10 15:00:40 INFO lumi.x: next\n")
    assert [e.message for e in follow.poll()] == ["next"]  # then it follows as before

    log.write_text("2026-11-10 13:30:00 INFO lumi.x: too old\n2026-11-10 14:30:00 INFO lumi.x: within the hour\n",
                   encoding="utf-8")
    back = lg.Follower(chosen[:1], runner, now=NOW, after=NOW - timedelta(hours=3))  # read back an hour at most
    assert [e.message for e in back.poll()] == ["within the hour"]

    monkeypatch.setattr(lg.Follower, "BACK_READ", 75)  # the read back begins inside a traceback line
    log.write_text("2026-11-10 14:59:00 ERROR lumi.x: long ago\n  a traceback line\n  another traceback line\n"
                   "2026-11-10 15:00:05 INFO lumi.x: kept\n", encoding="utf-8")
    rows = lg.stream_rows(lg.Follower(chosen[:1], runner, now=NOW, after=NOW - timedelta(minutes=5)).poll(),
                          lg.Filters(), IDENT)
    assert [(r["message"], r.get("cont")) for r in rows] == [("kept", None)]  # no half line, no stray continuation


def test_the_live_tail_filters_on_the_panels_side():
    entries = [lg.Entry(NOW, "dev-lumi", "kettle", "ERROR", "lumi.brain"), lg.Entry(NOW, "dev-lumi", "tea", "INFO")]
    rows = lg.stream_rows(entries, lg.Filters(level="WARNING", test=lg.matcher("kettle", False)), IDENT)
    assert [(r["message"], r["match"]) for r in rows] == [("kettle", True)]


def test_the_docker_runner_asks_for_stamps_and_since_with_a_get(tmp_path):
    from tests._admin_world import FakeDocker, seven_containers

    docker = FakeDocker()
    seven_containers(docker)
    docker.logs["lumi-admin-admin"] = b"2026-11-10T12:58:00Z Lumi admin on 0.0.0.0:8767\n"
    runner = ct.DockerRunner({"prod": "lumi-prod", "dev": "lumi-dev"}, docker)
    assert runner.logs(ct.PANEL_GROUP, ct.PANEL_SERVICE, 50, since=1700000000, timestamps=True) == [
        "2026-11-10T12:58:00Z Lumi admin on 0.0.0.0:8767"]
    assert runner.logs(ct.PANEL_GROUP, "server") == [] and runner.logs("nope", "server") == []
    log_calls = [path for method, path in docker.calls if "/logs?" in path]
    assert log_calls == ["/containers/lumi-admin-admin/logs?stdout=1&stderr=1&tail=50&timestamps=1&since=1700000000"]
    assert {m for m, _ in docker.calls} == {"GET"}
    runner.logs(ct.PANEL_GROUP, ct.PANEL_SERVICE, 50, since=1700000000, until=1700003600, timestamps=True)
    assert [p for m, p in docker.calls if "/logs?" in p][-1].endswith("&since=1700000000&until=1700003600")  # review #14
