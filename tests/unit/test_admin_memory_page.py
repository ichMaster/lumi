"""v5.8 LUMI-379/380 — the panel's Summaries and Facts views in node, over the real panel on a local port and a real server app
behind it: what the page asks, what it draws, what a correction does."""

from __future__ import annotations

import json
import socket
import threading
import time
from contextlib import contextmanager

import pytest

from tests.unit.test_admin_static import (  # noqa: F401 — box_zone is a fixture
    FAKE_DOM,
    LOG_DOM,
    STATIC,
    TALK_DOM,
    _her_shared,
    _js,
    _node_eval,
    _strings,
    _view_helpers,
    _whole,
    box_zone,
)

pytestmark = pytest.mark.usefixtures("roomy_admin_disk")


@contextmanager
def _panel(tmp_path):
    """The panel over the tests' world on 127.0.0.1, prod with a real server app behind it, dev with an older one."""
    import uvicorn

    from tests._admin_world import build_world, lili_server

    app, _cfg, _runner, servers, _health = build_world(tmp_path)
    servers.apps["prod"] = lili_server(tmp_path, "prod")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.01)
        yield f"http://127.0.0.1:{sock.getsockname()[1]}", servers
    finally:
        server.should_exit = True
        thread.join(10)


def _memory_eval(tmp_path, view, body):
    """``body`` in node on the view (``summaries`` / ``facts``): ``calls`` — what the page asked the panel; ``LIMIT`` — a
    page's size; ``GATE`` holds the requests back; ``BUSY`` — a turn is running on her server."""
    from tests._admin_world import ADMIN_TOKEN

    js = _js()
    section = js[js.index("// --- the Summaries view (v5.8"):js.index("// --- the Schedule view")]
    for name in ("SUM_PAUSE_MS", "FACT_PAUSE_MS"):
        section = section.replace(f"const {name} = 350;", f"const {name} = 5;")
    with _panel(tmp_path) as (base, servers):
        script = (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
                  + f"\nconst STRINGS = {json.dumps(_strings())};\nconst BASE = {json.dumps(base)};\n"
                  + f"const state = {{ view: {json.dumps(view)}, instance: 'prod', agent: 'lili', token: {json.dumps(ADMIN_TOKEN)},"
                  + " instances: ['prod', 'dev'] };\n" + """
const SECTION = new N("section"), DIALOGS = new N("dialogs"), calls = [], toasts = [], scrolls = [], asked = [];
const $ = (sel) => (sel === `#${state.view}` ? SECTION : sel === "#dialog-root" ? DIALOGS : null);
document.addEventListener = (k, f) => { document.on = { ...document.on, [k]: f }; };
document.removeEventListener = (k) => { delete document.on[k]; };
const pad2 = (n) => String(n).padStart(2, "0"), clock = (d) => d.toTimeString().slice(0, 8);
const count = (n) => n == null ? "—" : String(n), agentName = () => "Lili", logout = () => {}, retryNow = () => {};
const showToast = (m, tone) => toasts.push(tone ? [m, tone] : [m]), loadingState = () => el("div", { class: "state-loading" });
let LIMIT = 0, GATE = null, dialogOpen = false;
const over = globalThis.fetch;
const fetch = async (path, o = {}) => {
  calls.push([o.method || "GET", decodeURIComponent(path.replace(/\\+/g, " ")).split("/lili/")[1], ...(o.body ? [JSON.parse(o.body)] : [])]);
  if (GATE) await GATE;
  return over(BASE + path + (LIMIT && !o.method ? `${path.includes("?") ? "&" : "?"}limit=${LIMIT}` : ""), o);
};
const words = (n) => n.textContent.replace(/\\s+/g, " ").trim();
""" + TALK_DOM + _view_helpers("t", "el", "plural", "emptyState", "errorState", "markParts", "isoLocal", "talkDay") + "async " + _whole("api") + _her_shared() + section + """
const all = (n = SECTION) => n.all();
const byClass = (c, n) => all(n).filter((x) => (x.className || x.attrs.class || "").split(" ").includes(c));
const texts = (c, n) => byClass(c, n).map(words);
const button = (text, n) => all(n).find((x) => x.tag === "button" && (words(x).startsWith(text) || x.attrs["aria-label"] === text));
const wait = (n = 20) => new Promise((r) => setTimeout(r, n));
const until = async (ok) => { for (let i = 0; i < 400 && !ok(); i += 1) await wait(5); if (!ok()) throw new Error(`never: ${ok}`); };
const out = {};
(async () => {
""" + body + """
  console.log(JSON.stringify(out));
  process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
""")
        return _node_eval(script), servers


# --- LUMI-379: the Summaries view ------------------------------------------------------------------------------------


def test_the_layers_stand_on_one_timeline_with_their_hours_and_what_they_cover(tmp_path):
    got, _ = _memory_eval(tmp_path, "summaries", """
  await renderSummaries();
  Object.assign(out, { calls: [...calls], days: texts("tk-day"), rows: byClass("sm-row").map((r) => [r.className.split(" ")[1], words(byClass("sm-head", r)[0]), texts("sm-gist", r)[0]]),
    chips: sumv.ui.chips.map(words), dashed: texts("sm-dashed"), folds: texts("sm-fold"), detail: texts("sm-detail"),
    langs: byClass("sm-gist").every((n) => n.attrs.lang === "uk"), more: !!button("Load earlier"), dates: sumv.ui.dates.hidden });
  const fold = () => byClass("sm-fold")[0];
  fold().focus(); sumv.ui.pane.scrollTop = 40; fold().on.click();
  Object.assign(out, { open: byClass("sm-detail")[0].children.map(words), focus: document.activeElement === fold(), place: sumv.ui.pane.scrollTop, says: fold().attrs["aria-expanded"] });
  fold().on.click(); out.shut = byClass("sm-detail").length;
""")
    assert got["calls"] == [["GET", "prod/summaries?"]]
    assert got["days"] == ["Tuesday · 2026-11-10", "Monday · 2026-11-09", "Saturday · 2026-11-07"]
    rows = {r[0]: r[1:] for r in got["rows"]}
    assert rows["session"] == ["session 11-08 15:00 – 14:55 covers 10 messages written 14:58", "Тихий вечір, одне жовте вікно."]
    assert rows["digest"] == ["running digest · 14:48 covers 6 of 10 messages written 14:48", "Говорили про птахів і про дощ."]
    assert rows["day"] == ["day 2026-11-09 covers 2 sessions written 11-10 05:00", "Дощ за вікном і птахи."]
    assert rows["week"] == ["week of 2026-11-09 covers 3 sessions written 06:00", "Тиждень про зорі та дощ."]
    assert rows["facts"][0] == "facts digest covers 5 facts written 15:00"
    room = sorted(r[1:] for r in got["rows"] if r[0] == "room")
    assert room == [["room digest · 16:02 covers 3 of 4 lines · 3 voices the room", "У кімнаті сперечались про фільм."],
                    ["the room’s day 2026-11-09 the room", "Кіно і дощ."]]
    assert got["chips"] == ["running digest 1", "session 1", "day 1", "week 1", "facts digest 1", "the room’s digests 2"]
    assert got["dashed"] == ["the room’s digests 2"] and got["langs"] is True and got["more"] is False and got["dates"] is True
    assert got["folds"] == ["The detailed summary · 2 paragraphs"] and got["detail"] == []
    assert got["open"] == ["Увечері він питав про мій день.", "Я сказала, що думала про нього."]
    assert (got["focus"], got["place"], got["says"], got["shut"]) == (True, 40, "true", 0)


def test_a_chosen_day_has_its_week_its_digest_and_its_sessions(tmp_path):
    got, _ = _memory_eval(tmp_path, "summaries", """
  await renderSummaries();
  const { since, until: last } = sumv.ui, pick = async (field, value, bad) => { field.value = value; field.validity = { badInput: bad }; const n = calls.length; field.on.change(); await wait(30); return calls.length - n; };
  since.focus(); out.typing = [await pick(since, "0202-11-09"), await pick(since, "", true)];
  await pick(since, "2026-11-10"); await until(() => sumv.phase === "ok" && sumv.since); out.from = [calls.at(-1)[1], texts("tk-day")];
  await pick(last, "2026-11-09"); await until(() => sumv.phase === "ok" && sumv.until);  // ends before it begins: that one day
  Object.assign(out, { day: calls.at(-1)[1], shown: [since.value, last.value], tiers: byClass("sm-row").map((r) => r.className.split(" ")[1]), clear: sumv.ui.dates.hidden });
  sumv.ui.dates.on.click(); await until(() => sumv.phase === "ok"); out.all = [calls.at(-1)[1], since.value, byClass("sm-row").length];
""")
    assert got["typing"] == [0, 0]  # a year half typed and a part cleared ask nothing
    assert got["from"] == ["prod/summaries?since=2026-11-10", ["Tuesday · 2026-11-10"]]
    assert got["day"] == "prod/summaries?since=2026-11-09&until=2026-11-09" and got["shown"] == ["2026-11-09", "2026-11-09"]
    assert got["tiers"] == ["week", "day", "session", "digest", "room", "room"] and got["clear"] is False
    assert got["all"] == ["prod/summaries?", "", 7]


def test_a_layer_is_turned_off_alone_and_one_stays_on(tmp_path):
    got, _ = _memory_eval(tmp_path, "summaries", """
  await renderSummaries();
  const chip = (tier) => sumv.ui.chips.find((b) => b.dataset.tier === tier), kinds = () => [...new Set(byClass("sm-row").map((r) => r.className.split(" ")[1]))];
  chip("room").on.click(); await until(() => sumv.phase === "ok"); out.room = [calls.at(-1)[1], kinds(), chip("room").attrs["aria-pressed"], words(chip("room"))];
  await setSummaries({ off: new Set(["digest", "session", "day", "week", "room"]) }); out.facts = kinds();
  const n = calls.length; chip("facts").on.click(); await wait(); out.stays = [calls.length - n, sumv.off.has("facts")];
  await setSummaries({ q: "жовте" });  // only a session has it, and the sessions are off
  Object.assign(out, { none: texts("tk-none")[0] }); button("Show every layer").on.click(); await until(() => sumv.phase === "ok" && !sumv.off.size); out.found = kinds();
""")
    assert got["room"] == ["prod/summaries?tier=digest&tier=session&tier=day&tier=week&tier=facts",
                           ["week", "session", "digest", "day", "facts"], "false", "the room’s digests 2"]
    assert got["facts"] == ["facts"] and got["stays"] == [0, False]
    assert got["none"] == "Nothing matches «жовте» In the layers turned off: session 1. Clear the search and the dates Show every layer"
    assert got["found"] == ["session"]


def test_a_search_marks_the_words_and_opens_the_summary_that_alone_has_them(tmp_path):
    got, _ = _memory_eval(tmp_path, "summaries", """
  await renderSummaries(); const box = sumv.ui.search; let n = calls.length;
  box.focus(); for (const v of ["ду", "дума", "думала"]) { box.value = v; box.on.input(); }
  await until(() => sumv.q && sumv.phase === "ok");
  Object.assign(out, { asked: calls.slice(n).map((c) => c[1]), rows: byClass("sm-row").length, open: texts("sm-detail"), marks: all().filter((x) => x.tag === "mark").map(words), typed: box.value });
  byClass("sm-fold")[0].on.click(); out.shut = texts("sm-detail");
  box.value = "дощ"; box.on.input(); await until(() => sumv.q === "дощ" && sumv.phase === "ok"); out.gists = [byClass("sm-row").length, texts("sm-detail").length];
  box.value = "кит"; box.on.input(); await until(() => sumv.q === "кит" && sumv.phase === "ok"); out.none = texts("tk-none")[0];
  button("Clear the search").on.click(); await until(() => sumv.phase === "ok"); out.cleared = [box.value, byClass("sm-row").length];
""")
    assert got["asked"] == ["prod/summaries?q=думала"] and got["rows"] == 1 and got["typed"] == "думала"  # once the typing paused
    assert got["open"] == ["Увечері він питав про мій день. Я сказала, що думала про нього."] and got["marks"] == ["думала"]
    assert got["shut"] == [] and got["gists"] == [5, 0]
    assert got["none"].startswith("Nothing matches «кит» Clear the search") and got["cleared"] == ["", 7]


def test_earlier_entries_join_below_and_a_late_answer_changes_nothing(tmp_path):
    got, _ = _memory_eval(tmp_path, "summaries", """
  LIMIT = 3; await renderSummaries(); const more = () => button("Load earlier");
  out.first = byClass("sm-row").length; sumv.ui.pane.scrollTop = 200; more().focus();
  const one = more().on.click(), two = more().on.click(); await one; await two;  // a second click while the first is on its way
  Object.assign(out, { second: byClass("sm-row").length, place: sumv.ui.pane.scrollTop, calls: calls.length, focus: document.activeElement === more() });
  let open; GATE = new Promise((r) => { open = r; });
  const older = more().on.click(); const asked = setSummaries({ off: new Set(["room"]) }); GATE = null; open(); await asked; await older; await wait();
  out.room = [byClass("sm-row").length, byClass("sm-room").length];
  GATE = new Promise((r) => { open = r; }); const late = loadSummaries(); state.instance = "dev"; GATE = null; await renderSummaries();
  out.dev = words(SECTION); open(); await late; out.kept = [words(SECTION) === out.dev, sumv.instance, toasts];
""")
    assert (got["first"], got["second"], got["place"], got["calls"], got["focus"]) == (3, 6, 200, 2, True)
    assert got["room"] == [3, 0]
    assert "dev’s server is older than v5.8" in got["dev"] and got["kept"] == [True, "dev", []]


def test_a_long_digest_is_folded_a_stale_one_says_so_and_a_failure_is_named(tmp_path):
    got, servers = _memory_eval(tmp_path, "summaries", """
  await renderSummaries();
  const item = (more) => ({ tier: "facts", about: null, day: "2026-11-10", from: null, to: null, covers: { n: 1, of: null, unit: "facts", voices: null }, written: "2026-11-10T05:00:00+02:00", gist: "", text: "чай ".repeat(300), cut: false, stale: true, ...more });
  Object.assign(sumv, { items: [item(), item({ tier: "session", from: "2026-11-10T08:05:00+02:00", to: "2026-11-10T08:20:00+02:00", gist: "", text: "без рядка", covers: { n: 1, unit: "messages" }, stale: false, cut: true })], next: null });
  drawSummaries();
  Object.assign(out, { stale: texts("sm-stale"), clamp: byClass("clamp").length, one: texts("covers"), title: texts("n", byClass("sm-row")[1])[0], cut: texts("dim", byClass("sm-row")[1]), folds: texts("sm-fold") });
  byClass("sm-fold")[0].on.click(); out.whole = [byClass("clamp").length, texts("sm-fold")[0]];
  await setSummaries({ since: "2026-13-45" }); out.refused = words(SECTION);
  state.instance = "dev"; Object.assign(sumv, { since: "" }); await renderSummaries(); out.old = words(SECTION);
""")
    assert got["stale"] == ["out of date: the facts have changed since"] and got["clamp"] == 1
    assert got["one"] == ["covers 1 fact", "covers 1 message"] and got["title"] == "session 08:05 – 08:20"
    assert got["cut"] == ["The rest is not shown: it is longer than 32,000 characters."]
    assert got["folds"] == ["Show all of it"] and got["whole"] == [0, "Show less"]
    assert "Couldn’t load Summaries" in got["refused"] and "didn’t answer" not in got["refused"]
    assert "She keeps her summaries, but it doesn’t serve them yet." in got["old"]
