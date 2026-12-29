"""A shared fixture world for the admin panel's API tests (v2.10): two instance folders, a fake container runner,
a fake HTTP client for their servers, the admin config. No network, no Docker, no paid call."""

from __future__ import annotations

import io
import json
import tarfile
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from admin import containers as ct
from admin import health as hl
from admin import readers as rd
from admin import samples as sm
from admin.app import create_app
from admin.registry import AdminConfig

TZ = timezone(timedelta(hours=2))
BOX_ZONE = "Europe/Kyiv"  # the box's TZ (compose sets it): +02:00 on NOW's date, as TZ — the panel reads a server's
# naive minutes in it, so a test that sets it reads them the same on the Mac and on the CI's UTC runner
NOW = datetime(2026, 11, 10, 15, 0, tzinfo=TZ)
ADMIN_TOKEN = "admin-" + "A" * 40
SECRETS = {
    "prod": {"server.token": "tok-PROD-SECRET-0001", "providers.gemini_api_key": "g-PROD-SECRET-0002",
             "telegram.token": "999:PROD-SECRET-0003"},
    "dev": {"server.token": "tok-DEV-SECRET-0004", "providers.anthropic_api_key": "sk-DEV-SECRET-0005"},
}


def all_secret_values() -> list[str]:
    return [v for s in SECRETS.values() for v in s.values()] + [ADMIN_TOKEN]


def build_instance(root: Path, name: str) -> rd.Instance:
    data = root / "data"
    data.mkdir(parents=True)
    groups: dict[str, dict] = {}
    for key, value in SECRETS[name].items():
        g, k = key.split(".")
        groups.setdefault(g, {})[k] = value
    (root / "secrets.yaml").write_text("".join(f"{g}:\n" + "".join(f"  {k}: '{v}'\n" for k, v in b.items())
                                               for g, b in groups.items()), encoding="utf-8")
    (root / "secrets.yaml").chmod(0o600)
    (root / "settings.yaml").write_text(f"instance:\n  env: {name}\nbridge:\n  enabled: true\nscheduler:\n"
                                        "  enabled: true\n", encoding="utf-8")
    calls = [{"ts": (NOW - timedelta(minutes=m)).isoformat(), "kind": k, "model": "gemini-2.5-flash", "input": 1000,
              "output": 100, "cache_read": 500, "cache_write": 0, "latency_ms": 3000 + m, "pre_ms": 200,
              "post_ms": 10, "session_id": "s1"} for m, k in ((30, "reply"), (20, "think"), (5, "reply"))]
    (data / "cache-log.jsonl").write_text("\n".join(json.dumps(c) for c in calls) + "\n", encoding="utf-8")
    secret = SECRETS[name]["server.token"]
    (data / "lumi.log").write_text(
        "2026-11-10 14:00:00,001 ERROR lumi.brain: inbox turn failed\n"
        f"2026-11-10 14:10:00,001 INFO lumi.server: a careless line with {secret} in it\n", encoding="utf-8")
    (data / "telegram-outbound.log").write_text("2026-11-10 14:00:00 INFO lumi.telegram.outbound: outbound up\n",
                                                encoding="utf-8")
    (data / "mood.log").write_text(f"\n\n===== {NOW.date().isoformat()} =====\nРЕЗОЛЮЦІЯ: тиша\nТЕМА: calm\n",
                                   encoding="utf-8")
    (data / "schedule.state").write_text(json.dumps({"x": (NOW - timedelta(minutes=10)).isoformat()}),
                                         encoding="utf-8")
    (data / "env-marker").write_text(f"{name}\n", encoding="utf-8")
    port = {"prod": 8765, "dev": 8766}[name]
    return rd.Instance(name, root, f"http://192.168.1.197:{port}", f"lumi-{name}")


class FakeServers:
    """The two instances' servers: /v1/health open, /v1/state behind each one's token; ``down`` takes one away."""

    def __init__(self) -> None:
        self.down: set[str] = set()
        self.urls: list[str] = []
        self.posts: list[str] = []  # v5.2: every POST (only the probe route sends one)
        self.timeouts: list[float] = []  # each POST's timeout (v5.5 review #11)
        self.slow: set[str] = set()  # an instance whose POST times out
        self.cut: set[str] = set()  # v5.10: an instance whose file breaks off on the way
        self.probe_fails: set[str] = set()  # v5.2: the instances whose model fails a probe
        self.models: dict[str, dict] = {}  # v5.5: each instance's GET /v1/models answer (absent → 404)
        self.commands: list[tuple[str, dict]] = []  # v5.5: each POST /v1/command's (instance, body)
        self.busy: set[str] = set()  # v5.5: the instances whose turn holds the lock (a command → 409)
        self.schedules: dict[str, dict] = {}  # v5.5 (LUMI-363): each GET /v1/schedule answer (absent → 404, off)
        self.directives: list[tuple[str, dict]] = []  # v5.5 (LUMI-363): each POST /v1/directive's (instance, body)
        self.prompts: dict[str, dict | None] = {}  # v5.6 (LUMI-370): each GET /v1/prompt's prompt (absent → 404, old)
        self.apps: dict[str, Any] = {}  # v5.7 (LUMI-373): an instance's real server (a TestClient): its owner routes

    def __call__(self, url: str, headers: dict):
        self.urls.append(url)
        name = {"8765": "prod", "8766": "dev"}[url.split(":")[2].split("/")[0]]
        if name in self.down:
            return 0, None, 5000.0
        if name in self.apps:  # v5.7: the real server app answers
            r = self.apps[name].get(url.split("/", 3)[3], headers=headers)
            return r.status_code, r.json(), 10.0
        if any(r in url for r in ("/v1/history", "/v1/today", "/v1/summaries", "/v1/facts", "/v1/thoughts", "/v1/images",
                                  "/v1/journal", "/v1/files")):  # an older server
            return 404, {"detail": "Not Found"}, 10.0
        if url.endswith("/v1/state"):
            if headers.get("Authorization") != f"Bearer {SECRETS[name]['server.token']}":
                return 401, None, 10.0
            return 200, {"model": "gemini-3.1-pro-preview", "provider": "gemini", "profile": "gemini",
                         "mood": "тиша", "theme": "calm", "session_id": "s1", "totals": {"turns": 4},
                         "extra_field_never_forwarded": "x"}, 10.0
        if url.endswith("/v1/models"):  # v5.5: the model each role runs now, behind the token
            if headers.get("Authorization") != f"Bearer {SECRETS[name]['server.token']}":
                return 401, None, 10.0
            return (200, self.models[name], 10.0) if name in self.models else (404, None, 10.0)
        if url.endswith("/v1/schedule"):  # v5.5 (LUMI-363): her timetable as the running scheduler sees it
            if headers.get("Authorization") != f"Bearer {SECRETS[name]['server.token']}":
                return 401, None, 10.0
            return (200, self.schedules[name], 10.0) if name in self.schedules else (404, None, 10.0)
        if url.endswith("/v1/prompt"):  # v5.6 (LUMI-370): the last turn's prompt, behind the token
            if headers.get("Authorization") != f"Bearer {SECRETS[name]['server.token']}":
                return 401, None, 10.0
            return (200, {"prompt": self.prompts[name]}, 10.0) if name in self.prompts else (404, None, 10.0)
        return 200, {"ok": True, "env": name, "version": "2.10.0"}, 15.0

    def raw(self, url: str, headers: dict, *, timeout: float = 5.0, limit: int = hl.THUMB_MAX_BYTES):
        """v5.7 (LUMI-373): a picture's bytes (``admin.health.urllib_raw``) from the instance's real server."""
        self.urls.append(url)
        name = {"8765": "prod", "8766": "dev"}[url.split(":")[2].split("/")[0]]
        if name in self.down or name not in self.apps:
            return 0 if name in self.down else 404, b"", ""
        r = self.apps[name].get(url.split("/", 3)[3], headers=headers)
        if r.status_code != 200 or len(r.content) > limit:
            return 0 if r.status_code == 200 else r.status_code, b"", ""
        return 200, r.content, r.headers["content-type"]

    def file(self, url: str, headers: dict, *, timeout: float = 20.0, limit: int):
        """v5.10 (LUMI-388): any file's bytes (``admin.health.urllib_file``) from the instance's real server."""
        self.urls.append(url)
        name = {"8765": "prod", "8766": "dev"}[url.split(":")[2].split("/")[0]]
        if name in self.down or name not in self.apps:
            return (0, b"", None) if name in self.down else (404, b"", "Not Found")
        if name in self.cut:
            return 0, b"", "the file didn't come whole"
        r = self.apps[name].get(url.split("/", 3)[3], headers=headers)
        return (200, r.content, None) if r.status_code == 200 else (r.status_code, b"", r.json().get("detail"))

    def post(self, url: str, headers: dict, body: dict | bytes | None = None, timeout: float = 90.0):
        """v5.2: ``POST /v1/probe`` behind each one's token (the mock model's answer, or a failure); v5.5: ``POST
        /v1/command`` and ``POST /v1/directive`` (their bodies recorded, a busy instance → 409; ``slow``: no answer
        within the ``timeout`` asked, as ``urllib_post`` says it — status 0 after that long)."""
        self.posts.append(url)
        self.timeouts.append(timeout)
        name = {"8765": "prod", "8766": "dev"}[url.split(":")[2].split("/")[0]]
        if name in self.slow:
            return 0, None, timeout * 1000
        if name in self.down:
            return 0, None, 5000.0
        writes = "/v1/files/" in url or ("/v1/facts/" in url and name not in self.busy)
        if name in self.apps and writes:  # v5.8: the real server app writes; v5.10: her files too, never held by a turn
            sent = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")  # as urllib_post sends it
            r = self.apps[name].post(url.split("/", 3)[3], headers={"Content-Type": "application/json", **headers}, content=sent)
            return r.status_code, r.json(), 10.0
        if headers.get("Authorization") != f"Bearer {SECRETS[name]['server.token']}":
            return 401, None, 5.0
        if name in self.busy and "/v1/facts/" in url:
            return 409, {"detail": "busy"}, 2000.0
        if url.endswith("/v1/command"):
            if name in self.busy:
                return 409, {"detail": "busy"}, 5.0
            self.commands.append((name, dict(body or {})))
            return 200, {"handled": True, "result": {"text": f"switched by {(body or {}).get('line')}", "kind": "info",
                                                     "confirm": None, "turn": None}, "state": {}}, 20.0
        if url.endswith("/v1/directive"):  # v5.5 (LUMI-363): a row run once — the mock model's thought
            if name in self.busy:
                return 409, {"detail": "busy"}, 5.0
            self.directives.append((name, dict(body or {})))
            line = str((body or {}).get("line") or "")
            return 200, {"is_directive": True, "mode": "open" if line.split(" ", 1)[0].endswith("!") else "silent",
                         "saved_to": None, "thought": {"kind": "catchup", "text": "Тиха думка про новини.",
                                                       "emotion": "calm", "when": "2026-11-10T15:00"},
                         "state": {}}, 900.0
        if not url.endswith("/v1/probe"):
            return 404, {"detail": "Not Found"}, 5.0
        if name in self.probe_fails:
            return 200, {"ok": False, "model": "gemini-3.1-pro-preview", "ms": 30000, "answer": "",
                         "error": "LLMError"}, 30000.0
        return 200, {"ok": True, "model": "gemini-3.1-pro-preview", "ms": 4100, "answer": "Так, я тут.",
                     "error": None}, 4100.0


def prompt_answer(**over) -> dict:
    """A turn's prompt as ``Core.prompt_view`` gives it (the real builder over an authored turn): a long canon, the
    cached prefix and the per-turn tail, nine messages, one of them with a picture."""
    from core.prompt import join_sections, prompt_view, system_sections

    canon = "# Я\nТи — Лілі.\n\n# Голос\n" + "\n".join(f"Рядок канону номер {i} — тепло й коротко." for i in range(90))
    sections = system_sections([("canon", canon), ("inner_voice", "# Думка\nСпершу <think>, тоді слова.")],
                               facts=["любить каву"], mood="тиша", ambient="четвер, вечір", closeness="близько",
                               style="коротко")
    messages = [{"role": "assistant" if i % 2 else "user", "content": f"репліка {i}"} for i in range(8)]
    messages.append({"role": "user", "content": [{"type": "text", "text": "що тут?"}, {"type": "image", "source": {}}]})
    system, cache_prefix = join_sections(*sections)
    return prompt_view({"system": system, "cache_prefix": cache_prefix, "sections": sections, "messages": messages,
                        "at": "2026-11-10T14:58:00+00:00", "origin": "turn", "channel": "window", "cache": True,
                        "status": "done", "model": "claude-haiku-4-5", "latency_ms": 4200,
                        "tokens": {"input": 1200, "cache_read": 20000, "cache_write": 300, "output": 500}} | over)


HER_FACTS = (("п'є чай, не каву", 0.9, True), ("любить дощ", 0.8, True), ("живе з котом", 0.7, True),
             ("працює вночі", 0.6, False), ("ходить пішки", 0.55, False))


def remember(repo, session_id: str) -> None:
    """v5.8 (LUMI-378): what she wrote down — a session's digest and summary, a day, a week, the facts digest, five facts
    and one obsolete that the fourth took the place of."""
    from core.repository import (
        DaySummary,
        FactsDigest,
        LongTermFact,
        SessionDigest,
        ShortSummary,
        WeekSummary,
    )

    def at(**ago) -> str:
        return (NOW - timedelta(**ago)).isoformat()

    repo.set_digest(SessionDigest(session_id, "Говорили про птахів і про дощ.", 6, at(minutes=12)))
    repo.add_summary(ShortSummary("owner", session_id, "Увечері він питав про мій день.\n\nЯ сказала, що думала про нього.",
                                  "Тихий вечір, одне жовте вікно.", at(minutes=2)))
    day = (NOW - timedelta(days=1)).date()
    repo.set_day_summary(DaySummary("owner", day.isoformat(), "Дощ за вікном і птахи.", 2, at(hours=10)))
    monday = day - timedelta(days=day.weekday())
    repo.set_week_summary(WeekSummary("owner", monday.isoformat(), "Тиждень про зорі та дощ.", 3, at(hours=9)))
    for n, (text, confidence, is_core) in enumerate(HER_FACTS):
        repo.add_fact(LongTermFact("owner", text, "session one" if n else "", confidence, at(days=30 - n), core=is_core))
    repo.add_fact(LongTermFact("owner", "працює вранці", "session one", 0.6, at(days=40), obsolete=True,
                               replaced_by="працює вночі", obsolete_ts=at(days=27)))
    repo.set_facts_digest(FactsDigest("owner", "чай; дощ; кіт; ніч", 5, at(days=3)))


def her_review(home: Path, repo):
    """v5.11 (LUMI-394): the review of the five facts by a model with a script: one duplicate, one outdated, a core fact it
    would let go, and a new core of two."""
    from core.facts_review import FactsReview
    from tests._review_world import ReviewModel

    judged = {"duplicates": [{"n": 3, "keep": 2, "why": "says the same"}, {"n": 1, "keep": 5, "why": "a habit too"}],
              "outdated": [{"n": 4, "newer": 5, "why": "walks by day now"}, {"n": 99, "newer": 5}], "irrelevant": []}
    return FactsReview(repo, "owner", path=home / "facts-review" / "owner.json", model="claude-opus-5-6", core_max=2,
                       clock=lambda: NOW, make_llm=lambda: ReviewModel(judged, {"core": [5, 2]}))


def her_room(home: Path):
    """v5.8: the Agora room she keeps digests of — one running digest of three lines (three voices) and a day's gist."""
    from core.clock import fixed_clock
    from core.space import SpaceDigest, SpaceGist, SpaceMessage
    from tests._agora_world import make_space

    space, day = make_space(home), (NOW - timedelta(days=1)).date().isoformat()
    space.clock = fixed_clock(NOW)
    space.store.add_lines([SpaceMessage("agora", f"agora-{day}", who, role, "…", f"{day}T16:0{n}:00+02:00", f"$ {n}")
                           for n, (who, role) in enumerate([("Ада", "user"), ("Лілі", "lili"), ("Бруно", "user"), ("Ада", "user")])])
    space.store.set_digest(SpaceDigest("agora", f"agora-{day}", "У кімнаті сперечались про фільм.", 3))
    space.store.add_gist(SpaceGist("agora", day, "Кіно і дощ."))
    return space


HER_THOUGHTS = (("2026-11-08T09:10", "think", "Ранок пахне кавою.", "calm", ("mood", "context"), False),
                ("2026-11-09T22:40", "wonder", "Чому птахи не губляться?", "thoughtful", ("last_thoughts",), False),
                ("2026-11-10T08:00", "brief", "Уранці новини тихі.", "serious", ("context",), True),
                ("2026-11-10T12:15", "think", "Дощ &amp; <5 крапель знову тут.", "tender", ("mood", "closeness"), True),
                ("2026-11-10T14:30", "think", "Хочу намалювати вікно.", "playful", (), False))
HER_JOURNAL = {
    "2026-11-10": "# 2026-11-10\n\n> **Настрій:** Тиха зосередженість.\n> **Біоритми:** фізичний +0.52 (rising) · емоційний +1.00 "
                  "(high) · інтелектуальний -0.31 (falling)\n> **Прогноз:** Повільний день.\n\n## 08:30\n\nДощ. [файл](../x.md)\n\n"
                  "## 14:05\n\nБачила **птахів** — https://birds.org/x.\n",
    "2026-11-08": "# 8 листопада\n\nДень без штампа.\n", "2026-10-31": "# 2026-10-31\n\n## 21:00\n\nВечір.\n"}
HER_NOTE = ("# Дощ\n\nПро [птахів](birds.md#далі), [вікно](../art/window.png), [чуже](../../secret.md).\n\n![Вікно](../art/window.png)\n\n"
            "## Думки\n\nhttps://rain.org/a <b>x</b>\n\n## Ще\n\nтекст\n\n## Кінець\n\n- раз\n- два\n")


def her_things(root: Path, name: str, home: Path, repo) -> None:
    """v5.9 (LUMI-383): her thoughts, three journal days, a sandbox with notes, pictures and a trash — and, in the panel's
    copy of the instance's data, the ledger lines that say how two of the pictures were made and that she sent one."""
    import os

    from PIL import Image

    from core.repository import Thought

    files, journal, data = home / "files" / "owner", home / "journal" / "owner", root / name / "data"
    for when, kind, text, emotion, seeds, spoken in HER_THOUGHTS:
        repo.add_thought(Thought(when=when, kind=kind, text=text, emotion=emotion, seeds=seeds, user_id="owner", spoken=spoken))
    journal.mkdir(parents=True)
    for day, text in HER_JOURNAL.items():
        (journal / f"{day}.md").write_text(text, encoding="utf-8")
    (files / "notes").mkdir()
    for path, text in (("notes/дощ.md", HER_NOTE), ("notes/birds.md", "# Птахи\n\n## Далі\n\nвони летять\n"),
                       ("plan.json", '{"a": 1}\n'), ("readme.txt", "рядок один\nрядок два\n")):
        (files / path).write_text(text, encoding="utf-8")
    made = {"art/window.png": NOW - timedelta(minutes=21), "art/night.png": NOW - timedelta(days=2),
            "art/june.png": NOW - timedelta(days=150), ".trash/2026-11-09/lost.png": NOW - timedelta(days=3)}
    for n, (path, when) in enumerate(made.items()):
        (files / path).parent.mkdir(parents=True, exist_ok=True)
        if path != "art/window.png":
            Image.new("RGB", (40 + n, 30), (90, 90, 60 * n)).save(files / path)
        os.utime(files / path, (when.timestamp(), when.timestamp()))
    (home / "actions.jsonl").write_text(json.dumps({"ts": "2026-11-09T10:00:00+02:00", "action": "trash", "path": "art/lost.png",
                                                    "to": ".trash/2026-11-09/lost.png", "size": 1, "client": "w"}) + "\n")

    def row(when, **rest) -> str:
        return json.dumps({"ts": when.isoformat(), **rest}, ensure_ascii=False) + "\n"

    first = NOW - timedelta(days=4)
    (data / "media-ledger.jsonl").write_text(
        row(first, service="tts", provider="elevenlabs", model="eleven_v3", outcome="ok")
        + row(made["art/window.png"] - timedelta(seconds=1), service="image", provider="google", model="gemini-2.5-flash-image",
              outcome="ok", origin="turn", channel="telegram", units={"images": 1}))
    (data / "tools.jsonl").write_text(
        row(NOW - timedelta(minutes=19), tool="send_image", outcome="ok", ms=9, input="path=art/window.png caption=Ось, дивись"))


def lili_server(root: Path, name: str, turns: list[dict] | None = None, *, mood: bool = True):
    """v5.7 (LUMI-373): a real server app over a fixture conversation — the ``TestClient`` to put into
    ``FakeServers.apps[name]``. ``turns``: ``{ago (minutes before NOW), asked, reply, …}``, oldest first; the defaults are
    three days through three channels, one reply with five tool calls (one failed), one with a picture, one turn she
    started herself."""
    from fastapi.testclient import TestClient
    from PIL import Image

    from core.agent import Core
    from core.llm import MockLLMClient
    from core.repository import make_message
    from core.scheduler import spoken_seed
    from server.app import create_app as server_app
    from state.local_store import JsonRepository

    home = root / f"server-{name}"
    (home / "files" / "owner" / "art").mkdir(parents=True)
    Image.new("RGB", (640, 480), (90, 90, 120)).save(home / "files" / "owner" / "art" / "window.png")
    repo = JsonRepository(home / "store.json")
    reading = "Сонце в Рибах.\n\nДень тихий.\n\nРЕЗОЛЮЦІЯ: Тиха зосередженість.\nТЕМА: quiet-collapse"
    core = Core(llm=MockLLMClient(reading), repository=repo, canon="C", model="m", clock=lambda: NOW, mood_enabled=mood,
                natal="Народження: 14.03.2001\nЦикл: день 1 — 25.05.2026, довжина 28 днів.", biorhythms_enabled=True,
                cycle_enabled=True, theme_descriptions={"quiet-collapse": "вигорання"},
                files_dir=home / "files", journal_dir=home / "journal", tools_ledger_path=home / "tools.jsonl", facts_enabled=True, facts_core_max=2)
    calls = [("news_search", "ok", 412), ("web_lookup", "error:TimeoutError", 15000), ("web_lookup", "ok", 3940),
             ("wiki_search", "not_found", 220), ("journal_write", "ok", 31)]
    turns = turns if turns is not None else [
        {"ago": 2 * 1440, "asked": "Добраніч, Лілі.", "reply": "Добраніч. Я ще посиджу з книжкою про зорі.", "channel": "window"},
        {"ago": 1440, "asked": spoken_seed("дощ за вікном"), "reply": "Я тут подумала про дощ…", "emotion": "playful"},
        {"ago": 1400, "asked": "Знайди, що пишуть про птахів.", "reply": "Знайшла кілька речей.\n\nПтахи бачать поле Землі.",
         "emotion": "thoughtful", "channel": "tui", "tools": calls},
        {"ago": 20, "asked": "Покажи, що намалювала.", "reply": "Ось — сіре небо і одне жовте вікно.", "emotion": "playful",
         "channel": "telegram", "pictures": ("art/window.png",)},
        {"ago": 5, "asked": "Як пройшов твій день?", "reply": "Тихо. Я думала про тебе.", "emotion": "tender", "intensity": 0.6,
         "channel": "window"}]
    session = repo.create_session("owner")
    lines = []
    for t in turns:
        ts = (NOW - timedelta(minutes=t["ago"])).isoformat()
        repo.append_message(make_message(session.id, "owner", "user", t["asked"], ts=ts, channel=t.get("channel")))
        repo.append_message(make_message(session.id, "owner", "lili", t["reply"], ts=ts, emotion=t.get("emotion", "calm"),
                                         intensity=t.get("intensity", 0.5), intent=t.get("move"), channel=t.get("channel"),
                                         pictures=t.get("pictures")))
        lines += [json.dumps({"ts": (NOW - timedelta(minutes=t["ago"]) + timedelta(seconds=4 + k)).isoformat(),  # the call's end
                              "tool": n, "outcome": o, "ms": ms, "turn_id": ts, "input": f"query={n}"})
                  for k, (n, o, ms) in enumerate(t.get("tools", ()))]
    (home / "tools.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    core.ensure_mood()
    remember(repo, session.id)
    her_things(root, name, home, repo)
    core.attach_space(her_room(home))
    core.facts_review = her_review(home, repo)
    return TestClient(server_app(core, token=SECRETS[name]["server.token"], env=name, version="5.9.0",
                                 thumbs_dir=home / "thumbs", actions_log=home / "actions.jsonl"))


def redact_all(cfg: AdminConfig, text: str) -> str:
    for inst in cfg.instances:
        text = rd.redactor(inst)(text)
    return text


def build_world(tmp_path: Path):
    instances = tuple(build_instance(tmp_path / n, n) for n in ("prod", "dev"))
    lock = tmp_path / "deploy" / "agent.lock"  # v2.11: the deploy agent's lock, free unless a test holds it
    lock.parent.mkdir()
    lock.write_text("")
    (lock.parent / "deploy.log").write_text(  # v5.3: the deploy agent's log beside its lock
        "2026-11-10 14:30:00 dev: sha-abc1234 is live — the smoke is green\n"
        "2026-11-10 14:31:00 prod: v5.2.0 is released — waiting for `deploy_agent.py confirm v5.2.0`\n",
        encoding="utf-8")
    cfg = AdminConfig(home=tmp_path / "admin", token=ADMIN_TOKEN, instances=instances, host="127.0.0.1", port=8767,
                      agent_lock=lock)
    runner = ct.FakeRunner(["prod", "dev"])
    runner.log_lines[("dev", "server")] = [  # v5.3: Docker's stamps (13:00Z is NOW); v2.10 reads them without
        "2026-11-10T12:59:00.123456789Z serving on 0.0.0.0:8766", f"2026-11-10T12:59:30.5Z oops {SECRETS['dev']['server.token']}"]
    runner.log_lines[(ct.PANEL_GROUP, ct.PANEL_SERVICE)] = ["2026-11-10T12:58:00Z Lumi admin on 0.0.0.0:8767"]
    servers = FakeServers()
    samples = sm.Samples(cfg.home, runner, instances, clock=lambda: NOW, proc=tmp_path / "no-proc")  # v5.2
    health = hl.HealthRunner(list(instances), cfg.home / "health.jsonl", http=servers,
                             services=lambda inst: runner.list(inst.name), clock=lambda: NOW,
                             redact=lambda _name, text: redact_all(cfg, text), events=samples.events_for,
                             agent_lock=lock)
    app = create_app(cfg, runner, health, http=servers, post=servers.post, raw=servers.raw, file=servers.file, clock=lambda: NOW,
                     background=False, samples=samples, log_poll_s=0.05, log_stream_max_s=0.4)  # v5.3: a short live tail
    app.state.health = health
    return app, cfg, runner, servers, health


AUTH = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


# --- v5.2 (LUMI-347): a Docker Engine API in memory ----------------------------------------------------------------

ENV_SECRET = "LUMI_SERVER_TOKEN=ENV-SECRET-0099"
LABEL_SECRET = "LABEL-SECRET-0098"
MOUNT_SECRET = "/home/ich/lumi/prod/MOUNT-SECRET-0097"
BIND_SECRET = "/srv/BIND-SECRET-0096:/x"


def docker_inspect(cid: str, project: str, service: str, *, status: str = "running", exit_code: int = 0,
                   oom: bool = False, started: str = "2026-11-10T12:00:00.123456789Z",
                   finished: str = "0001-01-01T00:00:00Z", restarts: int = 0, health: str | None = None) -> dict:
    """A container's inspect as Docker gives it — with the fields the panel must never return (``Env``, ``Mounts``,
    the binds, a foreign label)."""
    state = {"Status": status, "ExitCode": exit_code, "OOMKilled": oom, "StartedAt": started, "FinishedAt": finished}
    if health:
        state["Health"] = {"Status": health, "Log": [{"Output": "probe output"}]}
    return {"Id": cid, "Name": f"/{project}-{service}-1", "Created": "2026-11-01T10:00:00.5Z", "RestartCount": restarts,
            "State": state,
            "Config": {"Env": [ENV_SECRET], "Labels": {"com.docker.compose.project": project,
                                                       "com.docker.compose.service": service,
                                                       "io.lumi.build": "v5.1.0", "com.example.note": LABEL_SECRET}},
            "Mounts": [{"Source": MOUNT_SECRET, "Destination": "/data"}],
            "HostConfig": {"Binds": [BIND_SECRET], "RestartPolicy": {"Name": "unless-stopped"}},
            "NetworkSettings": {"Ports": {"8765/tcp": [{"HostIp": "192.168.1.197", "HostPort": "8765"}]}}}


def docker_stats(cpu: int, system: int, *, mem: int = 200_000_000, inactive: int = 50_000_000, rx: int = 1000,
                 tx: int = 2000, rd: int = 300, wr: int = 400, limit: int = 1_000_000_000) -> dict:
    """One stats sample (cgroup v2)."""
    return {"cpu_stats": {"cpu_usage": {"total_usage": cpu}, "system_cpu_usage": system, "online_cpus": 4},
            "memory_stats": {"usage": mem, "limit": limit, "stats": {"inactive_file": inactive}},
            "networks": {"eth0": {"rx_bytes": rx, "tx_bytes": tx}},
            "blkio_stats": {"io_service_bytes_recursive": [{"major": 8, "op": "read", "value": rd},
                                                           {"major": 8, "op": "write", "value": wr}]}}


def tar_of(name: str, body: bytes) -> bytes:
    """A container's archive answer: a tar with one file."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        member = tarfile.TarInfo(name)
        member.size = len(body)
        tar.addfile(member, io.BytesIO(body))
    return out.getvalue()


class FakeDocker:
    """The Docker Engine API in memory: the containers (by id → inspect) and their stats; every request's method and
    path is recorded; ``down`` takes the daemon away."""

    def __init__(self) -> None:
        self.inspects: dict[str, dict] = {}
        self.stats: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.down = False
        self.broken: set[str] = set()  # ids whose inspect fails (a 500)
        self.logs: dict[str, bytes] = {}  # v5.3: a container's raw log answer (plain text; no frames)
        self.files: dict[str, bytes] = {}  # v5.6: a path inside every container's image → its bytes (the archive GET)
        self.events: list[dict] = []  # v5.4: Docker's /events objects (Type, Action, Actor, time, timeNano)

    def add(self, cid: str, project: str, service: str, stats: dict | None = None, **kw) -> None:
        self.inspects[cid] = docker_inspect(cid, project, service, **kw)
        if stats is not None:
            self.stats[cid] = stats

    def request(self, method: str, path: str, *, timeout: float | None = None) -> tuple[int, bytes]:
        self.calls.append((method, path))
        if self.down:
            raise OSError("no docker daemon")
        url = urllib.parse.urlsplit(path)
        parts = url.path.strip("/").split("/")
        if method == "GET" and url.path == "/containers/json":
            project = json.loads(urllib.parse.parse_qs(url.query)["filters"][0])["label"][0].split("=", 1)[1]
            rows = [{"Id": cid, "Labels": ins["Config"]["Labels"]} for cid, ins in self.inspects.items()
                    if ins["Config"]["Labels"]["com.docker.compose.project"] == project]
            return 200, json.dumps(rows).encode()
        if method == "GET" and url.path == "/events":  # v5.4: one JSON object per line, since ≤ time ≤ until
            q = urllib.parse.parse_qs(url.query)
            lo, hi = int(q["since"][0]), int(q["until"][0])
            return 200, b"".join(json.dumps(e).encode() + b"\n" for e in self.events if lo <= e["time"] <= hi)
        if len(parts) == 3 and parts[1] in self.broken:
            return 500, b"{}"
        if method == "GET" and len(parts) == 3 and parts[0] == "containers" and parts[1] in self.inspects:
            if parts[2] == "json":
                return 200, json.dumps(self.inspects[parts[1]]).encode()
            if parts[2] == "stats" and parts[1] in self.stats:
                return 200, json.dumps(self.stats[parts[1]]).encode()
            if parts[2] == "logs":
                return 200, self.logs.get(parts[1], b"")
            if parts[2] == "archive":
                body = self.files.get(urllib.parse.parse_qs(url.query)["path"][0])
                return (404, b"{}") if body is None else (200, tar_of(url.query.rsplit("%2F", 1)[-1], body))
        return 404, b"{}"

    def json(self, path: str):
        status, body = self.request("GET", path)
        if status != 200:
            raise OSError(f"docker GET {path} → {status}")
        return json.loads(body)


def seven_containers(docker: FakeDocker, cpu: int = 1_000_000_000, system: int = 100_000_000_000) -> None:
    """The box's seven containers: prod's and dev's three services and the panel."""
    for project in ("lumi-prod", "lumi-dev"):
        for service in ct.SERVICES:
            docker.add(f"{project}-{service}", project, service, stats=docker_stats(cpu, system))
    docker.add("lumi-admin-admin", ct.PANEL_PROJECT, ct.PANEL_SERVICE, stats=docker_stats(cpu, system))


# --- v5.2 (LUMI-350): an OOM-killed dev server, one incident with its container events and an alert ------------------


def oom_incident_world(tmp_path: Path):
    """A world whose dev server died OOM-killed (exit 137), was restarted by Docker and came back: one closed incident
    with a die and a restart event and one sent alert. Returns the client (its clock is ``t[0]``), the world and ``t``."""
    from fastapi.testclient import TestClient

    app, cfg, runner, servers, health = build_world(tmp_path)
    samples = app.state.samples
    t = [NOW]
    health.clock = samples.clock = lambda: t[0]
    client = TestClient(create_app(cfg, runner, health, http=servers, post=servers.post, clock=lambda: t[0],
                                   background=False, samples=samples))

    def run(n: int = 1) -> None:
        for _ in range(n):
            health.run_once()
            samples.run()
            t[0] += timedelta(minutes=1)

    run()  # the first sample: no events yet
    died = (t[0] - timedelta(seconds=4)).isoformat(timespec="seconds")
    servers.down.add("dev")
    runner.samples[("dev", "server")] = {"state": "exited", "finished_at": died, "exit_code": 137, "oom_killed": True}
    run()
    health.incidents.record_alert({"ts": t[0].isoformat(timespec="seconds"), "instance": "dev", "what": "failing",
                                   "sent": True, "why": None})
    runner.samples[("dev", "server")] = {"state": "running", "finished_at": died, "exit_code": 137,
                                         "oom_killed": True, "started_at": t[0].isoformat(timespec="seconds"),
                                         "restart_count": 1}
    run(3)
    servers.down.clear()
    run(7)
    return client, (cfg, runner, servers, health), t


# --- v5.2 (LUMI-351): six hours of container samples with an hour's gap, an OOM-killed dev server, a /proc --------------


def containers_world(tmp_path: Path):
    """Six hours of samples every 10 minutes (none from 3 h to 2 h ago: a gap) for the seven containers, dev's server
    OOM-killed once and restarted twice, and a ``/proc`` for the box (load, memory, uptime, kernel, 8 cores). The
    client's clock is a minute after the last sample. Returns the client."""
    from fastapi.testclient import TestClient

    app, cfg, runner, servers, health = build_world(tmp_path)
    proc = tmp_path / "no-proc"  # the samples' /proc in build_world
    (proc / "sys" / "kernel").mkdir(parents=True)
    (proc / "sys" / "kernel" / "osrelease").write_text("6.8.0-48-generic\n")
    (proc / "cpuinfo").write_text("".join(f"processor\t: {i}\nmodel name\t: x\n\n" for i in range(8)))
    (proc / "uptime").write_text("3542400.12 1000.0\n")
    (proc / "meminfo").write_text("MemTotal:       16000000 kB\nMemAvailable:   10900000 kB\n")
    samples = app.state.samples
    start = NOW - timedelta(hours=6)
    t = [start]
    samples.clock = lambda: t[0]
    cpu, system = 1_000_000_000, 100_000_000_000
    for i in range(36):
        load = 0.3 + (i % 6) * 0.05
        (proc / "loadavg").write_text(f"{load:.2f} 0.38 0.35 1/200 4242\n")
        if not 18 <= i < 24:
            stats = ct.reduce_stats(docker_stats(cpu, system, rx=1_000_000 * i, tx=400_000 * i, rd=50_000 * i,
                                                 wr=120_000 * i))
            for group in ("prod", "dev"):
                for service in ct.SERVICES:
                    runner.samples[(group, service)] = dict(stats)
            runner.samples[(ct.PANEL_GROUP, ct.PANEL_SERVICE)] = dict(stats)
            if i >= 30:
                runner.samples[("dev", "server")] |= {"restart_count": 2, "exit_code": 137, "oom_killed": True,
                                                      "finished_at": (start + timedelta(minutes=295)).isoformat()}
            samples.run()
        t[0] += timedelta(minutes=10)
        cpu += 600_000_000 + i * 20_000_000
        system += 12_000_000_000
    clock_now = t[0] + timedelta(minutes=1)
    return TestClient(create_app(cfg, runner, health, http=servers, post=servers.post, clock=lambda: clock_now,
                                 background=False, samples=samples, proc=proc))


# --- v5.3 (LUMI-353): the alert engine wired as `python -m admin` wires it ------------------------------------------

PANEL_URL = "http://192.168.1.197:8767"


def alerts_world(tmp_path: Path, rules_yaml: str | None = None):
    """The world with the rule engine over every health run and sample (the sample first, then the rules, then each
    event on its incident), the fake sender and the panel's URL; ``rules_yaml`` → ``alerts.yaml`` (none: the
    defaults). The clock is ``t[0]``; ``run()`` is one health run and a minute. Returns the client, the engine, the
    sender, the world, ``t`` and ``run``."""
    from fastapi.testclient import TestClient

    from admin import alerts as al
    from admin import rules as rl
    from admin import usage as us
    from admin.registry import AlertsConfig

    app, cfg, runner, servers, health = build_world(tmp_path)
    samples = app.state.samples
    t = [NOW]
    health.clock = samples.clock = lambda: t[0]
    if rules_yaml is not None:
        cfg.home.mkdir(parents=True, exist_ok=True)
        (cfg.home / rl.FILE).write_text(rules_yaml, encoding="utf-8")
    sender = al.FakeSender()

    def incident_of(name: str) -> str | None:
        inc = health.incidents.open.get(name)
        return inc.id if inc is not None else None

    alerts = al.Alerts(AlertsConfig(chat_id=1, instances=("prod", "dev"), token="t"), sender, clock=lambda: t[0],
                       redact=lambda _name, text: redact_all(cfg, text), home=cfg.home, known=rl.Known.of(cfg),
                       incident_of=incident_of, samples=samples, panel_url=PANEL_URL, instances=cfg.instances,
                       rollups=us.Rollups(cfg.home, cfg.instances, clock=lambda: t[0]))  # LUMI-354

    def after_run(latest: dict) -> None:
        samples.run()
        for event in alerts.observe(latest):
            health.incidents.record_alert(event)

    health.on_run = after_run
    client = TestClient(create_app(cfg, runner, health, http=servers, post=servers.post, clock=lambda: t[0],
                                   background=False, samples=samples, alerts=alerts))

    def run(n: int = 1) -> None:
        for _ in range(n):
            health.run_once()
            t[0] += timedelta(minutes=1)

    return client, alerts, sender, (cfg, runner, servers, health), t, run
