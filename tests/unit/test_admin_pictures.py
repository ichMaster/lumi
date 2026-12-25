"""v5.9 LUMI-383 — ``admin/pictures.py``: how a picture was made and when she sent it, matched from the ledgers."""

from __future__ import annotations

import json

from admin.pictures import SENT_MAX, described


def _ledgers(tmp_path, images=(), tools=()):
    def write(name, rows):
        (tmp_path / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    write("media-ledger.jsonl", [{"ts": "2026-12-03T10:00:00+02:00", "service": "tts", "model": "v3", "outcome": "ok"}, *(
        {"service": "image", "model": m, "outcome": o, "origin": "turn", "channel": "window", "ts": ts} for ts, m, o in images)])
    write("tools.jsonl", [{"tool": "send_image", "outcome": o, "input": i, "ts": ts} for ts, i, o in tools])
    return tmp_path


def _pic(ts, path="art/a.png", **rest):
    return {"path": path, "ts": ts, **rest}


def _models(data, *pics):
    return [(p["made"] or {}).get("model") for p in described(data, pics)[0]]


def test_a_picture_and_the_record_that_ended_right_before_it(tmp_path):
    data = _ledgers(tmp_path, [("2026-12-05T10:00:03.900000+02:00", "one", "ok"), ("2026-12-05T10:00:06+02:00", "two", "ok"),
                               ("2026-12-05T10:00:30+02:00", "failed", "error:LLMError")])
    at = "2026-12-05T10:00:%02d+02:00"
    assert _models(data, _pic(at % 3), _pic(at % 5), _pic(at % 6), _pic(at % 11), _pic(at % 12), _pic(at % 2), _pic(at % 31)) == [
        "one", "one", "two", "two", None, None, None]  # the same second, later, two in a row, too late, before, a failure
    assert _models(data, _pic("2026-12-05T08:00:06+00:00")) == ["two"]  # another zone's words for the same moment
    got = described(data, [_pic(at % 6, folder="art")])[0][0]
    assert got["made"] == {"model": "two", "origin": "turn", "channel": "window"} and got["folder"] == "art"


def test_recorded_says_whether_the_ledger_reaches_that_far(tmp_path):
    data = _ledgers(tmp_path, [("2026-12-05T10:00:03+02:00", "one", "ok")])
    items, since = described(data, [_pic("2026-11-20T10:00:00+02:00"), _pic("2026-12-04T10:00:00+02:00"), _pic("bad"), _pic(None)])
    assert since == "2026-12-03T10:00:00+02:00"
    assert [(i["recorded"], i["made"], i["sent"]) for i in items] == [(False, None, []), (True, None, []), (False, None, []), (False, None, [])]
    empty = tmp_path / "empty"
    empty.mkdir()
    assert described(empty, [_pic("2026-12-05T10:00:03+02:00")]) == ([_pic("2026-12-05T10:00:03+02:00", made=None, sent=[], recorded=False)], None)


def test_what_she_sent_is_read_from_the_lines_that_name_it(tmp_path):
    day = "2026-12-05T1%d:00:00+02:00"
    data = _ledgers(tmp_path, tools=[
        (day % 0, "path=art/a.png caption=Дивись, path=art/z.png", "ok"), (day % 1, "caption=Кіт path=art/a b.png", "ok"),
        (day % 2, "path=art/no.png", "refused:sandbox"), (day % 3, "path=art/a.png caption=довгий підпис, обріз…", "ok"),
        (day % 4, "path=art/дуже-довга-наз…", "ok"), (day % 5, "path=art/old.png caption=\u2028рядок", "ok")])
    ts = "2026-12-05T09:00:00+02:00"
    got, _ = described(data, [_pic(ts), _pic(ts, "art/a b.png"), _pic(ts, "art/no.png"), _pic(ts, "art/z.png"),
                              _pic(ts, "art/дуже-довга-назва.png"), {**_pic(ts, ".trash/2026-12-06/old.png"), "from": "art/old.png"}])
    assert [i["sent"] for i in got] == [[day % 3, day % 0], [day % 1], [], [], [], [day % 5]]
    many = _ledgers(tmp_path, tools=[(f"2026-12-05T10:00:0{n}+02:00", "path=art/a.png", "ok") for n in range(8)])
    assert len(described(many, [_pic(ts)])[0][0]["sent"]) == SENT_MAX


def test_broken_lines_are_passed_over(tmp_path):
    data = _ledgers(tmp_path, [("2026-12-05T10:00:03+02:00", "one", "ok")])
    with (data / "media-ledger.jsonl").open("a", encoding="utf-8") as fh:
        fh.write('{"service": "image", broken\n["image"]\n{"service": "image", "outcome": "ok", "model": "x", "ts": "soon"}\n')
    assert _models(data, _pic("2026-12-05T10:00:04+02:00")) == ["one"]
