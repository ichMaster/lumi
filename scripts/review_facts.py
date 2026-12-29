"""v5.11 (LUMI-395) — the review of the facts from a terminal: what the button in the admin panel's Facts view does.

The review runs inside the instance's server (``/v1/facts/review``, ``core/facts_review.py``): Claude reads every current
fact about the owner and proposes, by numbers, the duplicates, the outdated and the irrelevant ones, and a new identity
core. Nothing changes until ``apply``; nothing is ever deleted, and ``undo`` takes the last applied review back. This
script only asks the server and prints what it says; the server keeps the proposal, so it can be started here and applied
in the panel, or the other way round.

The server's address and its token come from this checkout's settings, as for ``./lumi-cli`` (``server.host``,
``server.port``, ``server.token``).

Usage:
    uv run python scripts/review_facts.py propose             # says the cost and asks, starts it, waits, shows the proposal
    uv run python scripts/review_facts.py show                # how the review goes, or the proposal with its numbers
    uv run python scripts/review_facts.py apply               # all of the proposal, except the core facts it leaves to you
    uv run python scripts/review_facts.py apply --keep 3,14 --also 7   # not these; and this one of "Core facts: your call"
    uv run python scripts/review_facts.py apply --no-core     # mark the obsolete ones, the core stays as it is
    uv run python scripts/review_facts.py undo

**A paid run:** ``propose`` makes several calls to Claude on the instance's Anthropic key. Every command that changes
something asks first; ``--yes`` answers for you, but not on prod: there the word ``prod`` has to be typed.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # repo root on the path

import httpx  # noqa: E402

from core.config import load_config  # noqa: E402
from tui.remote import CLI_PREFIX, CLIENT_HEADER, server_url  # noqa: E402

REVIEW = "/v1/facts/review"
POLL_S = 4.0
LOST_POLLS = 10  # this many unanswered questions in a row while a review runs → stop waiting (the server may restart)
GONE = (("duplicates", "Duplicates"), ("outdated", "Outdated"), ("irrelevant", "Irrelevant"))


class Refused(Exception):
    """A readable line for stderr: what the server refused, or why it couldn't be asked."""


class Lost(Refused):
    """No answer from the server — it may answer the next question, and what was asked may be done."""


class Api:
    """The review's routes on one server."""

    def __init__(self, http: httpx.Client, token: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {token}", CLIENT_HEADER: CLI_PREFIX + uuid.uuid4().hex[:12]}

    def ask(self, method: str, path: str, body: dict | None = None) -> dict[str, Any]:
        try:
            res = self._http.request(method, path, json=body, headers=self._headers)
        except httpx.TransportError as exc:
            raise Lost(f"no answer from the server at {self._http.base_url} ({type(exc).__name__})") from None
        try:
            answer = res.json()
        except ValueError:
            raise Refused(f"{self._http.base_url} answered, but not as a Lumi server (HTTP {res.status_code})") from None
        if res.status_code < 400:
            return answer
        why = answer.get("detail") if isinstance(answer, dict) else None
        if res.status_code == 401:
            raise Refused(f"the server at {self._http.base_url} rejected the token — check server.token")
        if res.status_code == 405 or (res.status_code == 404 and why in (None, "Not Found", "no such action")):
            raise Refused("the server is older than v5.11 — it has no review of the facts")
        if why == "busy":
            raise Refused("she is in the middle of a turn — try again in a moment")
        raise Refused(why if isinstance(why, str) else f"server error {res.status_code}")

    def view(self) -> dict[str, Any]:
        return self.ask("GET", REVIEW)

    def env(self) -> str:
        return str(self.ask("GET", "/v1/health").get("env") or "")


# --- what is printed (pure) --------------------------------------------------------------------------------------------
def usd(x: float) -> str:
    return f"${x:.2f}"


def facts(n: int) -> str:
    return "1 fact" if n == 1 else f"{n} facts"


def proposal_lines(review: dict[str, Any]) -> list[str]:
    """The proposal with the numbers ``--keep`` and ``--also`` take."""
    p, out = review["proposal"], []

    def section(title: str, note: str, rows: list[str], n: int) -> None:
        out.extend(["", f"{title} ({n}){note}", *rows])

    def row(x: dict[str, Any], verb: str) -> list[str]:
        why = f"{x['kind']}: {x['why']}" if x.get("kind") else x["why"]
        stays = [f"         {verb} [{x['other']['n']}] {x['other']['text']}"] if x.get("other") else []
        return [f"  [{x['n']}] {x['text']}", *stays, *([f"         {why}"] if why else [])]

    if p["calls"]:
        section("Core facts: your call", " — in her prompt now or pinned by you; they stay unless --also names them",
                [s for x in p["calls"] for s in row(x, "newer:" if x["kind"] == "outdated" else "stays:")], len(p["calls"]))
    for key, title in GONE:
        if p[key]:
            section(title, " — become obsolete unless --keep names them",
                    [s for x in p[key] for s in row(x, "newer:" if key == "outdated" else "stays:")], len(p[key]))
    if not any(p[key] for key, _ in GONE) and not p["calls"]:
        out.extend(["", "It found nothing to mark obsolete."])
    if p["core"]:
        section("The new identity core", " — in her prompt in every turn, in this order",
                [f"  {i:>3}. [{x['n']}] {x['text']}" + (" (pinned by you)" if x["pinned"] else "") + ("" if x["held"] else " (new in her prompt)")
                 for i, x in enumerate(p["core"], 1)], len(p["core"]))
        if p["leaves"]:
            section("Leave her prompt", " — they stay current, she can still recall them",
                    [f"  [{x['n']}] {x['text']}" for x in p["leaves"]], len(p["leaves"]))
    else:
        out.extend(["", "It proposed no new core: the core stays as it is."])
    if review.get("ignored"):
        out.extend(["", f"Left out: {review['ignored']} of its lines named facts that don't fit."])
    return out


def view_lines(view: dict[str, Any]) -> list[str]:
    """How the review goes, the proposal when one waits, and the last applied one."""
    state, r, last, out = view["state"], view["review"], view["last"], []
    spent = f"{usd(r['usage']['cost'])} spent" if r else ""
    if state == "running":
        out.append(f"{r['model']} is reading {facts(r['facts'])} since {r['started']}: {r['done']} of {r['calls']} calls done, {spent}")
    elif state == "failed":
        out.append(f"The review of {r['finished'] or r['started']} failed: {r['error']}. Nothing was changed, {spent}.")
    elif state == "ready":
        out.append(f"Proposed {r['finished']} by {r['model']} from {facts(r['facts'])}: {spent}, {usd(r['estimate'])} estimated.")
        out.extend(proposal_lines(r))
    elif state == "none" and not last:
        out.append("No review yet: propose starts one.")
    if last:
        core = "the core stayed as it was" if last["core"] is None else f"{last['core']} in the core"
        out.extend([*([""] if out else []), f"Last applied {last['ts']}: {facts(last['obsolete'])} marked obsolete, {core}. undo takes it back."])
        out.extend(f"  changed meanwhile, stayed as it was: {text}" for text in last["skipped"])
    return out


def numbers(text: str) -> list[int]:
    """``"3, 14"`` → ``[3, 14]``."""
    try:
        return [int(x) for x in text.replace(",", " ").split()]
    except ValueError:
        raise argparse.ArgumentTypeError(f"numbers from the proposal, like 3,14 — not {text!r}") from None


def ticked(proposal: dict[str, Any], *, keep: list[int], also: list[int], core: bool) -> tuple[list[int], list[int], int]:
    """``(drop, core, how many the core will have)`` as the page ticks them: the three lists without ``keep``, the core facts
    ``also`` names, and the new core without the pinned ones (they stay by themselves) and without what is dropped."""
    gone = [x["n"] for key, _ in GONE for x in proposal[key]]
    calls = {x["n"] for x in proposal["calls"]}
    if wrong := [n for n in keep if n not in gone]:
        raise Refused(f"--keep: {wrong[0]} is in none of the lists to mark obsolete")
    if wrong := [n for n in also if n not in calls]:
        raise Refused(f"--also: {wrong[0]} is not in \"Core facts: your call\"")
    drop = [n for n in gone if n not in keep] + list(dict.fromkeys(also))
    chosen = [x["n"] for x in proposal["core"] if not x["pinned"] and x["n"] not in drop] if core else []
    return drop, chosen, len(chosen) + sum(x["pinned"] for x in proposal["core"]) if chosen else 0


# --- the commands --------------------------------------------------------------------------------------------------------
class Run:
    """One command against one server: what it prints, whom it asks."""

    def __init__(self, api: Api, *, ask: Callable[[str], str], say: Callable[[str], None], sleep: Callable[[float], None],
                 yes: bool = False) -> None:
        self.api, self._ask, self.say, self._sleep, self._yes = api, ask, say, sleep, yes
        self.wrote = False  # a write was sent: without its answer nobody knows here whether it is done

    def write(self, path: str, body: dict | None = None) -> dict[str, Any]:
        self.wrote = True
        return self.api.ask("POST", path, body)

    def sure(self, what: str) -> bool:
        """The owner's yes: on prod the typed word, whatever ``--yes`` says."""
        prod = self.api.env() == "prod"
        if self._yes and not prod:
            return True
        try:
            answer = self._ask(f"{what} on prod? Type prod to confirm: " if prod else f"{what}? [y/N] ").strip()
        except EOFError:
            answer = ""
        if answer == "prod" if prod else answer.lower() in ("y", "yes"):
            return True
        self.say("Cancelled, nothing was changed.")
        return False

    def show(self) -> int:
        for line in view_lines(self.api.view()):
            self.say(line)
        return 0

    def propose(self) -> int:
        view = self.api.view()
        if view["state"] == "running":
            self.say("A review is running already.")
        else:
            nxt = view["next"]
            if not nxt["facts"]:
                raise Refused("there are no facts to review")
            self.say(f"{nxt['model']} reads {facts(nxt['facts'])} in {nxt['calls']} calls, about {usd(nxt['cost'])} on this instance's "
                     "Anthropic key (a rough estimate). It takes some minutes; she answers meanwhile, and nothing changes until you apply it.")
            if view["state"] == "ready":
                self.say("The proposal that waits now is replaced by the new one.")
            if not self.sure("Start a review of the facts"):
                return 1
            self.write(REVIEW)
        view = self.wait()
        for line in view_lines(view):
            self.say(line)
        return 1 if view["state"] == "failed" else 0

    def wait(self) -> dict[str, Any]:
        """The view once the review has ended; the progress is said when it changes."""
        told, lost = -1, 0
        while True:
            try:
                view, lost = self.api.view(), 0
            except Lost as exc:
                lost += 1
                if lost >= LOST_POLLS:
                    raise Refused(f"{exc}; show says later how the review went") from None
                self._sleep(POLL_S)
                continue
            if view["state"] != "running":
                return view
            r = view["review"]
            if r["done"] != told:
                told = r["done"]
                self.say(f"{told} of {r['calls']} calls done, {usd(r['usage']['cost'])} spent")
            self._sleep(POLL_S)

    def apply(self, *, keep: list[int], also: list[int], core: bool) -> int:
        view = self.api.view()
        if view["state"] != "ready":
            raise Refused("there is no proposal to apply — propose starts a review")
        drop, chosen, size = ticked(view["review"]["proposal"], keep=keep, also=also, core=core)
        if not drop and not chosen:
            raise Refused("nothing is left to apply")
        self.say(f"{facts(len(drop))} to mark obsolete, " + (f"{size} in the core." if chosen else "the core stays as it is."))
        if not self.sure("Apply the review of the facts"):
            return 1
        done = self.write(f"{REVIEW}/apply", {"id": view["review"]["id"], "drop": drop} | ({"core": chosen} if chosen else {}))
        self.say(f"Applied: {facts(done['obsolete'])} marked obsolete, "
                 + ("the core stayed as it was" if done["core"] is None else f"{done['core']} in the core") + ". undo takes it back.")
        self._skipped(done)
        return 0

    def undo(self) -> int:
        last = self.api.view()["last"]
        if not last:
            raise Refused("no applied review to undo")
        self.say(f"The review applied {last['ts']}: {facts(last['obsolete'])} marked obsolete.")
        if not self.sure("Undo the last review"):
            return 1
        done = self.write(f"{REVIEW}/undo")
        self.say(f"Undone: {facts(done['restored'])} as before the review.")
        self._skipped(done)
        return 0

    def _skipped(self, done: dict[str, Any]) -> None:
        for text in done["skipped"]:
            self.say(f"  changed meanwhile, stayed as it was: {text}")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="review_facts.py", description="Review the facts she keeps about you: propose, show, apply, undo.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sure = argparse.ArgumentParser(add_help=False)
    sure.add_argument("--yes", action="store_true", help="don't ask (prod asks for its typed name anyway)")
    sub.add_parser("propose", parents=[sure], help="start a review (paid: its cost is said first), wait for it and show the proposal")
    sub.add_parser("show", help="how the review goes, or its proposal")
    put = sub.add_parser("apply", parents=[sure], help="apply the proposal that waits")
    put.add_argument("--keep", type=numbers, default=[], metavar="N,N", help="facts of the proposal that stay current")
    put.add_argument("--also", type=numbers, default=[], metavar="N,N", help='facts of "Core facts: your call" to mark obsolete too')
    put.add_argument("--no-core", action="store_true", help="the identity core stays as it is")
    sub.add_parser("undo", parents=[sure], help="take the last applied review back")
    return p


def main(argv: list[str] | None = None, *, http: httpx.Client | None = None, token: str = "", ask: Callable[[str], str] = input,
         out=None, err=None, sleep: Callable[[float], None] = time.sleep) -> int:
    """Run one command; returns the exit code. A test passes its own ``http`` client and ``token``."""
    out, err = out or sys.stdout, err or sys.stderr
    args = _parser().parse_args(argv)
    if http is None:
        cfg = load_config()
        if not cfg.server_token:
            print("server.token is not set (secrets.yaml, or LUMI_SERVER_TOKEN)", file=err)
            return 1
        http, token = httpx.Client(base_url=server_url(cfg), timeout=httpx.Timeout(60.0, connect=3.0)), cfg.server_token
    run = Run(Api(http, token), ask=ask, say=lambda line: print(line, file=out, flush=True), sleep=sleep, yes=getattr(args, "yes", False))
    try:
        if args.cmd == "apply":
            return run.apply(keep=args.keep, also=args.also, core=not args.no_core)
        return getattr(run, args.cmd)()
    except Refused as exc:
        print(f"{exc}; it may be done, show says how it is" if isinstance(exc, Lost) and run.wrote else str(exc), file=err)
        return 1
    except KeyboardInterrupt:
        print("Stopped here. A review that runs goes on in the server: show says how it went.", file=err)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
