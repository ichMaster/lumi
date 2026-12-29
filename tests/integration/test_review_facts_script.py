"""v5.11 LUMI-395 — ``scripts/review_facts.py`` over a real server app (the mock model, no network): the same proposal and the
same result as the panel's button, which asks the same routes."""

from __future__ import annotations

import io

import httpx
import pytest

from core.llm import LLMError
from scripts import review_facts as rf
from tests._review_world import AUTH, NAMES, TOKEN, ReviewModel, review_client, wait_for

REVIEW = "/v1/facts/review"


def _run(http, *argv, answers=(), token=TOKEN, sleep=lambda s: None):
    """``(exit code, stdout, stderr, the questions asked)``."""
    out, err, asked, left = io.StringIO(), io.StringIO(), [], list(answers)

    def ask(question):
        asked.append(question)
        if not left:
            raise EOFError
        return left.pop(0)

    code = rf.main(list(argv), http=http, token=token, ask=ask, out=out, err=err, sleep=sleep)
    return code, out.getvalue(), err.getvalue(), asked


def _marks(repo):
    return [(f.fact, f.core, f.obsolete) for f in repo.facts("owner")]


def test_a_review_is_proposed_applied_and_undone(tmp_path):
    client, _core, repo = review_client(tmp_path)
    before = repo.facts("owner")
    code, out, _err, asked = _run(client, "propose", answers=["y"])
    assert code == 0 and asked == ["Start a review of the facts? [y/N] "]
    assert "claude-opus-5-6 reads 7 facts in 2 calls, about $0." in out and "nothing changes until you apply" in out
    assert "Duplicates (1)" in out and "  [3] любить чай\n         stays: [2] п'є чай\n         the same\n" in out
    assert "Irrelevant (1)" in out and "[4] болить голова" in out
    assert "Core facts: your call (2)" in out and "newer: [7] колись жив у Одесі\n         outdated: moved" in out
    assert "The new identity core (3)" in out and "    1. [6] закріплений рукою (pinned by you)\n    2. [7] колись жив у Одесі (new in her prompt)" in out
    assert repo.facts("owner") == before  # a proposal changes nothing
    shown = _run(client, "show")
    assert shown[0] == 0 and "Duplicates (1)" in shown[1]
    code, out, _err, _asked = _run(client, "apply", "--also", "1", answers=["yes"])
    assert code == 0 and "3 facts to mark obsolete, 3 in the core." in out and "Applied: 3 facts marked obsolete, 3 in the core." in out
    now = {name: (core, gone) for name, core, gone in _marks(repo)}
    assert [n for n in NAMES if now[n][1]] == ["живе у Луцьку", "любить чай", "болить голова"]
    assert [n for n, core, _gone in _marks(repo) if core] == ["закріплений рукою", "колись жив у Одесі", "п'є чай"]
    assert "Last applied " in _run(client, "show")[1]
    code, out, _err, _asked = _run(client, "undo", "--yes")
    assert code == 0 and "Undone: 6 facts as before the review." in out and repo.facts("owner") == before


def test_the_script_sends_what_the_page_ticks_by_itself(tmp_path):
    client, _core, _repo = review_client(tmp_path)
    _run(client, "propose", "--yes")
    p = client.get(REVIEW, headers=AUTH).json()["review"]["proposal"]
    assert rf.ticked(p, keep=[], also=[], core=True) == ([3, 4], [7, 2], 3)  # the core facts proposed to go are left out
    assert rf.ticked(p, keep=[3], also=[5, 5], core=True) == ([4, 5], [7, 2], 3)
    assert rf.ticked(p, keep=[3, 4], also=[], core=False) == ([], [], 0)
    assert rf.ticked(p | {"calls": [{"n": 7}]}, keep=[], also=[7], core=True) == ([3, 4, 7], [2], 2)  # what goes is in no core
    for more, line in ((("--keep", "9"), "--keep: 9 is in none"), (("--also", "3"), "--also: 3 is not in"),
                       (("--keep", "3,4", "--no-core"), "nothing is left to apply")):
        code, _out, err, asked = _run(client, "apply", *more, answers=["y"])
        assert code == 1 and line in err and not asked, more
    code, out, _err, _asked = _run(client, "apply", "--keep", "3", "--no-core", "--yes")
    assert code == 0 and "Applied: 1 fact marked obsolete, the core stayed as it was." in out


def test_no_answer_and_a_no_change_nothing(tmp_path):
    client, _core, repo = review_client(tmp_path)
    before = repo.facts("owner")
    for answers in ((), ("",), ("n",), ("prod",)):
        code, out, _err, _asked = _run(client, "propose", answers=answers)
        assert code == 1 and "Cancelled" in out and client.get(REVIEW, headers=AUTH).json()["state"] == "none"
    _run(client, "propose", "--yes")
    assert _run(client, "apply")[0] == 1 and repo.facts("owner") == before
    assert client.get(REVIEW, headers=AUTH).json()["state"] == "ready"


def test_prod_asks_for_its_name_whatever_yes_says(tmp_path):
    client, _core, repo = review_client(tmp_path, env="prod")
    before = repo.facts("owner")
    for command in ("propose", "apply", "undo"):
        for answer in ("y", "yes", ""):
            code, _out, _err, asked = _run(client, command, "--yes", answers=[answer])
            assert code == 1 and asked and asked[0].endswith("on prod? Type prod to confirm: "), command
        assert command == "undo" or repo.facts("owner") == before
        assert _run(client, command, "--yes", answers=["prod"])[0] == 0
    assert repo.facts("owner") == before


def test_a_review_that_failed_says_why(tmp_path):
    client, _core, _repo = review_client(tmp_path, llm=ReviewModel("not json", "still not", "no"))
    code, out, _err, _asked = _run(client, "propose", "--yes")
    assert code == 1 and "failed: " in out and "Nothing was changed" in out
    assert "there is no proposal to apply" in _run(client, "apply", "--yes")[2]
    assert "no applied review to undo" in _run(client, "undo", "--yes")[2]


def test_a_refusal_is_one_line(tmp_path):
    client, _core, _repo = review_client(tmp_path, llm=LLMError("no Anthropic key"))
    code, _out, err, _asked = _run(client, "propose", "--yes")
    assert code == 1 and "no Anthropic key" in err and "\n" not in err.strip()
    assert "rejected the token" in _run(client, "show", token="wrong")[2]


def _server(handler):
    return httpx.Client(base_url="http://box:8766", transport=httpx.MockTransport(handler))


def test_an_older_server_a_running_turn_and_a_stranger_on_the_port():
    for answer, line in ((httpx.Response(405, json={"detail": "Method Not Allowed"}), "older than v5.11"),
                         (httpx.Response(404, json={"detail": "Not Found"}), "older than v5.11"),
                         (httpx.Response(409, json={"detail": "busy"}), "in the middle of a turn"),
                         (httpx.Response(409, json={"detail": "a review is running already"}), "a review is running already"),
                         (httpx.Response(200, text="<html>"), "not as a Lumi server"), (httpx.Response(500, json=[]), "server error 500")):
        assert line in _run(_server(lambda request, answer=answer: answer), "show")[2]

    def refuse(request):
        raise httpx.ConnectError("refused")
    assert "no answer from the server at http://box:8766" in _run(_server(refuse), "show")[2]


def test_a_write_without_an_answer_may_be_done(tmp_path):  # code review
    client, _core, _repo = review_client(tmp_path)
    _run(client, "propose", "--yes")

    def answer(request):
        res = client.request(request.method, request.url.path, content=request.content, headers=dict(request.headers))
        if request.method == "POST":
            raise httpx.ReadTimeout("slow")
        return httpx.Response(res.status_code, json=res.json())
    code, _out, err, _asked = _run(_server(answer), "apply", "--yes")
    assert code == 1 and "it may be done, show says how it is" in err and "Last applied " in _run(client, "show")[1]


def test_it_waits_through_a_lost_answer_and_stops_asking_after_ten(tmp_path):
    client, _core, _repo = review_client(tmp_path)
    client.post(REVIEW, headers=AUTH)
    ready = wait_for(client, "ready")
    running = ready | {"state": "running", "next": None, "review": {k: v for k, v in ready["review"].items() if k != "proposal"} | {"done": 1}}
    script = [running, running, None, ready]
    slept = []

    def answer(request):
        assert request.headers["X-Lumi-Client"].startswith("cli-")
        view = script.pop(0) if script else None
        if view is None:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json=view)
    code, out, _err, asked = _run(_server(answer), "propose", sleep=slept.append)
    assert code == 0 and not asked and out.startswith("A review is running already.\n1 of 2 calls done, $")  # it is joined, not started
    assert "Duplicates (1)" in out and slept == [rf.POLL_S, rf.POLL_S]
    script[:] = [running]
    code, _out, err, _asked = _run(_server(answer), "propose", sleep=slept.append)
    assert code == 1 and "show says later how the review went" in err


def test_the_numbers_are_read_and_a_word_is_refused(capsys):
    assert rf.numbers("3, 14 7") == [3, 14, 7]
    with pytest.raises(SystemExit):
        rf.main(["apply", "--keep", "three"], http=_server(lambda r: httpx.Response(500)))
    assert "numbers from the proposal" in capsys.readouterr().err
