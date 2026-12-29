"""v5.8 LUMI-379/380 — the panel's Summaries and Facts views in node, over the real panel on a local port and a real server app
behind it: what the page asks, what it draws, what a correction does."""

from __future__ import annotations

import json
import re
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


def _memory_eval(tmp_path, view, body, extra=""):
    """``body`` in node on the view (``summaries`` / ``facts``, and v5.9's four with ``extra`` code before them): ``calls`` —
    what the page asked the panel; ``LIMIT`` — a page's size; ``GATE`` holds the requests back; ``BUSY`` — so many corrections
    meet a running turn; ``LOST`` — a correction is made, its answer lost."""
    from tests._admin_world import ADMIN_TOKEN

    js = _js()
    section = js[js.index("// --- the Summaries view (v5.8"):js.index("// --- the Schedule view")]
    for name in ("SUM_PAUSE_MS", "FACT_PAUSE_MS"):
        section = section.replace(f"const {name} = 350;", f"const {name} = 5;")
    section = section.replace("const REVIEW_POLL_MS = 4000;", "const REVIEW_POLL_MS = 5;")
    with _panel(tmp_path) as (base, servers):
        script = (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
                  + f"\nconst STRINGS = {json.dumps(_strings())};\nconst BASE = {json.dumps(base)};\n"
                  + f"const state = {{ view: {json.dumps(view)}, instance: 'prod', agent: 'lili', token: {json.dumps(ADMIN_TOKEN)},"
                  + " instances: ['prod', 'dev'] };\n" + """
const SECTION = new N("section"), DIALOGS = new N("dialogs"), APP = new N("app"), calls = [], toasts = [], scrolls = [], asked = [], polls = [];
const $ = (sel) => (sel === `#${state.view}` ? SECTION : sel === "#dialog-root" ? DIALOGS : sel === "#app" ? APP : null);
document.addEventListener = (k, f) => { document.on = { ...document.on, [k]: f }; };
document.removeEventListener = (k) => { delete document.on[k]; };
const pad2 = (n) => String(n).padStart(2, "0"), clock = (d) => d.toTimeString().slice(0, 8);
const count = (n) => n == null ? "—" : String(n), agentName = () => "Lili", logout = () => { if (dialogClose) dialogClose(); }, retryNow = () => {};
const showToast = (m, tone, stays) => toasts.push([m, tone, stays].filter((x) => x !== undefined)), loadingState = () => el("div", { class: "state-loading" });
let LIMIT = 0, GATE = null, BUSY = 0, LOST = false, dialogOpen = false, dialogClose = null;
const refused = (status, detail) => ({ ok: false, status, json: async () => ({ detail }) });
const over = async (...asked) => {  // an answer is here when its body is: on Linux it comes well after the headers
  const got = await globalThis.fetch(...asked), body = Buffer.from(await got.arrayBuffer());
  return { ok: got.ok, status: got.status, json: async () => JSON.parse(body.toString("utf8")), blob: async () => ({ size: body.length, type: got.headers.get("content-type") }) };
};
let flying = 0;  // the requests on their way
const fetch = async (path, o = {}) => {
  flying += 1;
  try { return await answer(path, o); } finally { flying -= 1; }
};
let answer = async (path, o) => {
  if (!o.method && path.endsWith("/facts/review")) { polls.push(path.split("/lili/")[1]); if (GATE) await GATE; return over(BASE + path, o); }  // v5.11
  calls.push([o.method || "GET", decodeURIComponent(path.replace(/\\+/g, " ")).split("/lili/")[1], ...(typeof o.body === "string" ? [JSON.parse(o.body)] : [])]);
  if (GATE) await GATE;
  if (o.method && BUSY > 0) { BUSY -= 1; return refused(409, "prod is busy — a turn is running; try again"); }
  if (o.method && LOST) { await over(BASE + path, o); return refused(502, "prod didn't answer — look at the list before trying again"); }
  return over(BASE + path + (LIMIT && !o.method ? `${path.includes("?") ? "&" : "?"}limit=${LIMIT}` : ""), o);
};
const words = (n) => n.textContent.replace(/\\s+/g, " ").trim();
""" + TALK_DOM + _view_helpers("t", "el", "plural", "emptyState", "errorState", "markParts", "isoLocal", "talkDay", "holdPage") + "async " + _whole("api") + _her_shared() + extra + section + """
const all = (n = SECTION) => n.all();
const byClass = (c, n) => all(n).filter((x) => (x.className || x.attrs.class || "").split(" ").includes(c));
const texts = (c, n) => byClass(c, n).map(words);
const button = (text, n) => all(n).find((x) => x.tag === "button" && (words(x).startsWith(text) || x.attrs["aria-label"] === text));
const wait = (n = 20) => new Promise((r) => setTimeout(r, n));
const until = async (ok) => { for (let i = 0; i < 2000 && !ok(); i += 1) await wait(5); if (!ok()) throw new Error(`never: ${ok}`); };
const quiet = async () => { do { await until(() => !flying); await wait(); } while (flying); };  // every answer came and was drawn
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
    assert got["calls"] == [["GET", "prod/summaries"]]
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
  await pick(last, "2026-11-09"); await until(() => sumv.phase === "ok" && sumv.until);  // given backwards: the same two days
  out.back = [calls.at(-1)[1], since.value, last.value]; await pick(since, "2026-11-09"); await until(() => sumv.phase === "ok" && sumv.since === "2026-11-09");
  Object.assign(out, { day: calls.at(-1)[1], shown: [since.value, last.value], tiers: byClass("sm-row").map((r) => r.className.split(" ")[1]), clear: sumv.ui.dates.hidden });
  sumv.ui.dates.on.click(); await until(() => sumv.phase === "ok"); out.all = [calls.at(-1)[1], since.value, byClass("sm-row").length];
""")
    assert got["typing"] == [0, 0]  # a year half typed and a part cleared ask nothing
    assert got["from"] == ["prod/summaries?since=2026-11-10", ["Tuesday · 2026-11-10"]]
    assert got["back"] == ["prod/summaries?since=2026-11-09&until=2026-11-10", "2026-11-10", "2026-11-09"]  # and no field is rewritten
    assert got["day"] == "prod/summaries?since=2026-11-09&until=2026-11-09" and got["shown"] == ["2026-11-09", "2026-11-09"]
    assert got["tiers"] == ["week", "day", "session", "digest", "room", "room"] and got["clear"] is False
    assert got["all"] == ["prod/summaries", "", 7]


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


def test_a_search_is_kept_by_a_chip_and_not_stopped_by_a_date_half_typed(tmp_path):  # code review #13-#15
    got, _ = _memory_eval(tmp_path, "summaries", """
  await renderSummaries(); const { search, since, until: last } = sumv.ui, chip = (tier) => sumv.ui.chips.find((b) => b.dataset.tier === tier);
  const type = (field, value, on) => { field.focus(); field.value = value; field.on[on](); };
  type(search, "дощ", "input"); chip("room").on.click(); await until(() => sumv.phase === "ok"); await wait(30);
  out.chip = calls.slice(1).map((c) => c[1].replace(/tier=\\w+&/g, "")); let n = calls.length;
  type(last, "0202-11-09", "change"); type(search, "птахи", "input"); await until(() => sumv.q === "птахи" && sumv.phase === "ok");
  out.half = [calls.slice(n).map((c) => c[1].replace(/tier=\\w+&/g, "")), sumv.until]; n = calls.length;
  type(since, "2026-10-01", "change"); await until(() => sumv.since && sumv.phase === "ok"); type(last, "2026-01-10", "change"); await until(() => sumv.until && sumv.phase === "ok");
  type(last, "2026-11-10", "change"); await until(() => sumv.until === "2026-11-10" && sumv.phase === "ok");  // the month typed digit by digit
  out.month = [calls.at(-1)[1].split("&").filter((x) => !x.includes("tier")), since.value, last.value];
""")
    assert got["chip"] == ["prod/summaries?q=дощ"] and got["half"] == [["prod/summaries?q=птахи"], ""]
    assert got["month"] == [["since=2026-10-01", "until=2026-11-10", "q=птахи"], "2026-10-01", "2026-11-10"]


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


# --- LUMI-380: the Facts view ----------------------------------------------------------------------------------------

FACTS = """
  const rows = () => byClass("fc-row", byClass("fc-list")[0]).map((r) => [words(byClass("t", r)[0]), r.className.replace("fc-row", "").trim(), texts("note", r)[0] || ""]);
  const row = (text) => byClass("fc-row", byClass("fc-list")[0]).find((r) => words(byClass("t", r)[0]) === text);
  const press = async (text, what) => { await button(what, row(text)).on.click(); return toasts.at(-1); };  // the click's own promise
  const dialog = () => DIALOGS.children[0], field = (tag) => all(dialog()).find((x) => x.tag === tag);
  const esc = (more) => document.on.keydown({ key: "Escape", preventDefault() {}, stopPropagation() {}, ...more });
  const outside = (more) => { const on = dialog(); on.on.mousedown({ target: on }); on.on.click({ target: on, detail: 1, ...more }); };
  const type = (text) => { field("textarea").typed = text; field("textarea").on.input({ target: field("textarea") }); };
  N.prototype.remove = function () { this.parent.children = this.parent.children.filter((c) => c !== this); };
  N.prototype.setSelectionRange = function (from, to) { this.caret = [from, to]; };
"""


def test_the_facts_are_listed_with_their_source_and_what_is_in_her_prompt(tmp_path):
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  await renderFacts();
  Object.assign(out, { calls: calls.map((c) => c[1]), rows: rows(), count: words(fcv.ui.counted), conf: texts("fc-conf")[0], when: texts("fc-when")[0], src: texts("src").length,
    pins: byClass("fc-pin").map((b) => [b.attrs["aria-pressed"], b.className.includes(" in")]), line: texts("fc-line"), langs: byClass("t").every((n) => n.attrs.lang === "uk") });
  await setFacts({ show: "core" }); Object.assign(out, { core: rows().map((r) => r[0]), coreLine: texts("fc-line"), at: byClass("fc-list")[0].children.map((n) => n.className.split(" ")[0]) });
  await setFacts({ show: "obsolete" }); Object.assign(out, { gone: rows(), pinOff: byClass("fc-pin")[0].attrs.disabled, edit: !!button("Correct the fact"), box: [fcv.ui.box.checked, fcv.ui.box.disabled] });
  await setFacts({ show: "all", obsolete: true }); out.both = rows().length;
  fcv.ui.search.focus(); for (const v of ["ч", "ЧАЙ"]) { fcv.ui.search.value = v; fcv.ui.search.on.input({ target: fcv.ui.search }); }
  await until(() => fcv.q && fcv.phase === "ok"); Object.assign(out, { asked: calls.at(-1)[1], found: rows().map((r) => r[0]), counted: words(fcv.ui.counted), marks: all().filter((n) => n.tag === "mark").map(words) });
  await setFacts({ q: "кит" }); out.none = texts("tk-none")[0]; button("Clear search").on.click(); await until(() => fcv.phase === "ok"); out.back = rows().length;
""")
    assert got["calls"] == ["prod/facts?show=all"]
    assert [r[0] for r in got["rows"]] == ["ходить пішки", "працює вночі", "живе з котом", "любить дощ", "п'є чай, не каву"]
    assert [r[1] for r in got["rows"]] == ["", "", "core", "core", "core"]
    assert got["pins"] == [["false", False], ["false", False], ["false", False], ["false", True], ["false", True]]  # none by hand
    assert got["count"] == "5 facts · 3 in the core · 2 in her prompt · 1 obsolete" and got["src"] == 4 and got["langs"] is True
    assert got["conf"] == "0.55" and got["when"] == "2026-10-15" and got["line"] == []
    assert got["core"] == ["п'є чай, не каву", "любить дощ", "живе з котом"]  # her prompt's order
    assert got["coreLine"] == ["The first 2 are in her prompt. The 1 below are kept in the core, but don’t reach it."]
    assert got["at"] == ["fc-row", "fc-row", "fc-line", "fc-row"]
    assert got["gone"] == [["працює вранці", "gone", "corrected 2026-10-14 → «працює вночі»"]]
    assert got["pinOff"] == "" and got["edit"] is False and got["box"] == [True, True] and got["both"] == 6
    assert got["asked"] == "prod/facts?show=all&obsolete=true&q=ЧАЙ" and got["found"] == ["п'є чай , не каву"] and got["marks"] == ["чай"]
    assert got["counted"].startswith("1 match · 5 facts") and got["none"].startswith("Nothing matches «кит»") and got["back"] == 6


def test_a_fact_is_marked_obsolete_restored_and_pinned_where_it_stands(tmp_path):
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  await renderFacts(); fcv.ui.pane.scrollTop = 70; button("Obsolete", row("живе з котом")).focus();
  out.obsolete = [await press("живе з котом", "Obsolete"), rows(), words(fcv.ui.counted), fcv.ui.pane.scrollTop, words(document.activeElement)];
  out.restore = [await press("живе з котом", "Restore"), rows()[2][1], words(fcv.ui.counted)];
  out.pin = [await press("ходить пішки", "Pin in the identity core"), rows()[0], byClass("fc-pin")[0].className];
  await setFacts({ show: "core" }); out.core = rows().map((r) => r[0]); fcv.ui.pane.scrollTop = 30;
  out.unpin = [await press("ходить пішки", "Pinned by you, in her prompt — unpin"), rows().map((r) => r[0]), texts("fc-line").length, fcv.ui.pane.scrollTop, calls.at(-1)[1]];
  out.posts = calls.filter((c) => c[0] === "POST").map((c) => [c[1], c[2]]);
""")
    said, rows, count, place, focus = got["obsolete"]
    assert said == ["Marked obsolete — kept, not deleted"] and rows[2][0] == "живе з котом" and rows[2][1] == "gone"
    assert rows[2][2].startswith("marked obsolete 20") and count == "4 facts · 2 in the core · 2 obsolete" and place == 70 and focus == "Restore"
    assert got["restore"] == [["Restored — the fact is current again"], "core", "5 facts · 3 in the core · 2 in her prompt · 1 obsolete"]
    assert got["pin"] == [["Pinned in the identity core, first in her prompt"], ["ходить пішки", "core", ""], "fc-pin in"]
    assert got["core"] == ["ходить пішки", "п'є чай, не каву", "любить дощ", "живе з котом"]
    assert got["unpin"] == [["Unpinned from the core"], ["п'є чай, не каву", "любить дощ", "живе з котом"], 1, 30, "prod/facts?show=core&limit=50"]
    assert got["posts"] == [[f"prod/facts/{a}", {"fact": f}] for a, f in (("obsolete", "живе з котом"), ("restore", "живе з котом"),
                                                                          ("pin", "ходить пішки"), ("unpin", "ходить пішки"))]


def test_a_fact_of_the_core_is_pinned_by_hand_with_one_press_and_leaves_the_core_in_its_dialog(tmp_path):  # v5.11 LUMI-391
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  const pin = (text) => { const b = byClass("fc-pin", row(text))[0]; return [b.attrs.title, b.attrs["aria-pressed"], b.className.includes(" in")]; };
  await renderFacts();
  out.before = ["любить дощ", "живе з котом", "ходить пішки"].map(pin);
  await press("любить дощ", "In her prompt — pin it: first in the core, and a review keeps it there"); out.after = pin("любить дощ");
  await setFacts({ show: "core" }); out.order = rows().map((r) => r[0]);
  await press("любить дощ", "Correct the fact"); const box = all(dialog()).find((x) => x.tag === "input" && x.attrs.type === "checkbox");
  out.label = texts("fc-check", dialog()); out.checked = box.attrs.checked;
  box.on.change({ target: { checked: false } }); await button("Save", dialog()).on.click(); out.left = rows().map((r) => r[0]);
  out.posts = calls.filter((c) => c[0] === "POST").map((c) => [c[1], c[2]]);
  // a server older than v5.11 doesn't say who pinned it: the button is as it was
  fcv.items = fcv.items.map(({ pinned, ...f }) => f); drawFacts(); out.old = pin("п'є чай, не каву").slice(0, 2);
""")
    assert got["before"] == [["In her prompt — pin it: first in the core, and a review keeps it there", "false", True],
                             ["In the core, but after the 2 her prompt holds — pin it first", "false", False],
                             ["Pin in the identity core", "false", False]]
    assert got["after"] == ["Pinned by you, in her prompt — unpin", "true", True] and got["order"][0] == "любить дощ"
    assert got["label"] == ["In the identity core"] and got["checked"] == "" and "любить дощ" not in got["left"]
    assert got["posts"] == [["prod/facts/pin", {"fact": "любить дощ"}], ["prod/facts/correct", {"fact": "любить дощ", "core": False}]]
    assert got["old"] == ["Pinned by you, in her prompt — unpin", "true"]


def test_a_correction_stands_in_the_old_ones_place_and_the_old_one_is_kept(tmp_path):
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  await renderFacts(); const open = (text) => { button("Correct the fact", row(text)).on.click(); };
  open("працює вночі");
  Object.assign(out, { title: texts("dialog-title", dialog()), inst: texts("inst-tag", dialog()), held: dialogOpen, still: button("Save", dialog()).attrs.disabled, caret: field("textarea").caret, note: texts("note", dialog()) });
  type("працює вранці й удень"); field("input").value = "0.9"; field("input").on.input({ target: field("input") });
  Object.assign(out, { ready: button("Save", dialog()).attrs.disabled ?? null, index: texts("note", dialog()), shown: texts("mono", dialog()) });
  document.on.keydown({ key: "Enter", metaKey: true, preventDefault() {} }); await until(() => toasts.length);
  Object.assign(out, { said: toasts.at(-1), rows: rows(), closed: [DIALOGS.children.length, dialogOpen], focus: document.activeElement.dataset.key, post: calls.at(-1).slice(1) });
  await setFacts({ obsolete: true }); open("любить дощ"); type("любить зливу"); button("Save", dialog()).on.click(); await until(() => toasts.length === 2); out.under = rows().slice(-4).map((r) => r.slice(0, 2));
  open("любить зливу"); const tick = all(dialog()).filter((n) => n.attrs.type === "checkbox")[0]; tick.checked = false; tick.on.change({ target: tick });
  button("Save", dialog()).on.click(); await until(() => toasts.length === 3); out.same = [toasts.at(-1), calls.findLast((c) => c[0] === "POST")[2], rows().find((r) => r[0] === "любить зливу")];
  button("Add a fact").on.click(); out.add = [texts("dialog-title", dialog()), texts("note", dialog()), button("Save", dialog()).attrs.disabled];
  type("грає на гітарі"); button("Save", dialog()).on.click(); await until(() => toasts.length === 4); out.added = [rows()[0], calls.at(-1)[2], words(fcv.ui.counted), document.activeElement.dataset.key];
  await loadFacts(); out.now = rows().map((r) => r[0]);
""")
    assert (got["title"], got["inst"], got["held"], got["still"]) == (["Correct the fact"], ["prod"], True, "") and got["caret"] == [12, 12]
    keeps = "A new text keeps the current version as obsolete, shown on request. Nothing is deleted."
    assert got["note"] == [keeps] and got["index"] == [keeps] and got["ready"] is None and got["shown"] == ["0.90"]  # this world has no recall
    assert got["said"] == ["Saved — the old version is kept as obsolete"] and got["rows"][1] == ["працює вранці й удень", "", ""]
    assert len(got["rows"]) == 5 and got["closed"] == [0, False] and got["focus"] == "edit-1"
    assert got["post"] == ["prod/facts/correct", {"fact": "працює вночі", "text": "працює вранці й удень", "confidence": 0.9}]
    assert got["under"] == [["любить зливу", "core"], ["любить дощ", "gone"], ["п'є чай, не каву", "core"], ["працює вранці", "gone"]]
    assert got["same"] == [["Saved"], {"fact": "любить зливу", "core": False}, ["любить зливу", "", ""]]
    assert got["add"][0] == ["Add a fact"] and "She has it from her next turn." in got["add"][1][0] and got["add"][2] == ""
    assert got["added"][0] == ["грає на гітарі", "", ""] and got["added"][1] == {"text": "грає на гітарі", "confidence": 0.8, "core": False}
    assert got["added"][2] == "6 facts · 2 in the core · 3 obsolete" and got["added"][3] == "add"
    assert got["now"][0] == "грає на гітарі" and {"працює вночі", "любить дощ", "працює вранці"} <= set(got["now"])


def test_a_refusal_keeps_the_dialog_and_the_text_and_try_again_sends_the_same(tmp_path, monkeypatch):
    from core.agent import Core

    real, fails = Core.edit_fact, [OSError("disk full")]

    def edit(self, *a, **k):  # the first correction meets a failed write
        if fails:
            raise fails.pop()
        return real(self, *a, **k)

    monkeypatch.setattr(Core, "edit_fact", edit)
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  await renderFacts(); button("Correct the fact", row("любить дощ")).on.click(); type("любить зливу");
  button("Save", dialog()).on.click(); out.during = [button("Saving…", dialog()).attrs.disabled, button("Cancel", dialog()).attrs.disabled];
  out.stays = [esc(), DIALOGS.children.length][1];
  await until(() => texts("fc-refused", dialog()).length); out.failed = [texts("fc-refused", dialog()), !!button("Save", dialog()), field("textarea").typed];
  BUSY = 1; button("Save", dialog()).on.click(); await until(() => button("Try again", dialog())); out.busy = [texts("fc-refused", dialog()), field("textarea").typed];
  button("Try again", dialog()).on.click(); await until(() => toasts.length);
  out.done = [toasts.at(-1), rows().map((r) => r[0]).includes("любить зливу"), calls.filter((c) => c[0] === "POST").map((c) => c[2])];
  BUSY = 1; out.click = [await press("живе з котом", "Obsolete"), rows().find((r) => r[0] === "живе з котом")[1]];
  button("Correct the fact", row("ходить пішки")).on.click(); type("п'є чай, не каву"); button("Save", dialog()).on.click();
  await until(() => texts("fc-refused", dialog()).length); out.twice = [texts("fc-refused", dialog()), !!button("Try again", dialog())];
""")
    refused = "Refused — she is in the middle of a turn. Try again in a moment."
    assert got["during"] == ["", ""] and got["stays"] == 1  # nothing closes it while the answer is on its way
    assert got["failed"] == [["prod: the facts could not be written — nothing is changed"], True, "любить зливу"]
    assert got["busy"] == [[refused], "любить зливу"]
    assert got["done"] == [["Saved — the old version is kept as obsolete"], True, [{"fact": "любить дощ", "text": "любить зливу"}] * 3]
    assert got["click"] == [[refused, "bad"], "core"] and got["twice"] == [["she already keeps this fact"], False]


def test_what_was_typed_is_not_lost_by_a_stray_key_or_click(tmp_path):
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  await renderFacts(); const add = () => button("Add a fact").on.click();
  add(); esc(); out.clean = DIALOGS.children.length; add(); outside(); out.outside = DIALOGS.children.length;
  add(); type("грає"); esc(); out.asked = [texts("fc-refused", dialog()), texts("btn", dialog())];
  button("Keep editing", dialog()).on.click(); out.kept = [field("textarea").typed, texts("btn", dialog()), document.activeElement === field("textarea")];
  esc(); esc({ repeat: true }); out.held = texts("btn", dialog()); esc(); out.again = [field("textarea").typed, texts("btn", dialog())];  // a second Escape: the text
  outside(); outside({ detail: 2 }); out.twice = texts("btn", dialog()); type("грає на"); out.written = texts("btn", dialog());
  dialog().on.mousedown({ target: field("textarea") }); dialog().on.click({ target: dialog(), detail: 1 }); out.drag = texts("btn", dialog());
  outside(); button("Discard it", dialog()).on.click(); out.gone = [DIALOGS.children.length, dialogOpen, "keydown" in document.on, calls.length];
  fcv.embedder = "openai"; add(); type("грає"); out.paid = texts("note", dialog())[0]; button("Cancel", dialog()).on.click(); button("Discard it", dialog()).on.click();
  fcv.embedder = "local"; add(); type("грає"); out.local = texts("note", dialog())[0];
""")
    assert got["clean"] == 0 and got["outside"] == 0
    assert got["asked"] == [["What you typed isn’t saved."], ["Discard it", "Keep editing"]]
    assert got["held"] == got["twice"] == ["Discard it", "Keep editing"]  # a key held down, a double click: one question
    assert got["again"] == ["грає", ["Cancel", "Save"]] and got["written"] == got["drag"] == ["Cancel", "Save"]
    assert got["kept"] == ["грає", ["Cancel", "Save"], True] and got["gone"] == [0, False, False, 1]
    assert got["paid"].endswith("The new text is indexed for her recall by one paid call to openai.")
    assert got["local"].endswith("on the box: nothing is paid.")


def test_more_facts_join_below_a_late_answer_changes_nothing_and_a_lost_one_is_read_again(tmp_path):
    got, servers = _memory_eval(tmp_path, "facts", FACTS + """
  LIMIT = 2; await renderFacts(); fcv.ui.pane.scrollTop = 90;
  const a = button("Load more").on.click(), b = button("Load more").on.click(); await a; await b;
  out.more = [rows().length, fcv.ui.pane.scrollTop, calls.length]; LIMIT = 0;
  let open; GATE = new Promise((r) => { open = r; }); const late = loadMoreFacts(), other = setFacts({ show: "core" }); GATE = null; open(); await other; await late;
  out.core = rows().length; await setFacts({ show: "all" });
  LOST = true; button("Obsolete", row("працює вночі")).on.click(); await until(() => toasts.length && !fcv.acting.size); await until(() => !row("працює вночі"));
  out.lost = [toasts, rows().length];
  state.instance = "dev"; await renderFacts(); out.old = [words(SECTION), fcv.ui.add.hidden];
""")
    assert got["more"] == [4, 90, 2] and got["core"] == 3
    assert got["lost"] == [[["prod didn't answer — look at the list before trying again", "bad"]], 4]  # it was written: the list says so
    assert "dev’s server is older than v5.8 She keeps her facts, but it doesn’t serve them yet." in got["old"][0] and got["old"][1] is True


def test_the_dialog_belongs_to_its_instance_and_holds_the_page(tmp_path):  # code review #4
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  await renderFacts(); button("Correct the fact", row("любить дощ")).on.click(); out.open = [APP.inert, dialogOpen];
  type("любить зливу"); state.instance = "dev"; const n = calls.length; button("Save", dialog()).on.click(); await until(() => toasts.length); await quiet();
  out.sent = [calls.slice(n).map((c) => c.slice(0, 2)), texts("inst-tag", SECTION), DIALOGS.children.length, APP.inert]; state.instance = "prod";
  await renderFacts(); button("Add a fact").on.click(); type("грає"); logout(); out.out = [DIALOGS.children.length, APP.inert, dialogOpen, dialogClose, "keydown" in document.on];
""")
    assert got["open"] == [True, True] and got["sent"] == [[["POST", "prod/facts/correct"]], [], 0, False]
    assert got["out"] == [0, False, False, None, False]


def test_the_marks_of_her_prompt_follow_a_change_of_the_core(tmp_path):  # code review #5: two places, three core facts
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  const held = () => byClass("fc-row", byClass("fc-list")[0]).filter((r) => byClass("fc-pin", r)[0].className.includes(" in")).map((r) => words(byClass("t", r)[0]));
  await renderFacts(); out.start = held();
  await press("ходить пішки", "Pin in the identity core"); out.pin = [held(), rows().map((r) => r[0]), calls.at(-1)[1]];
  await press("ходить пішки", "Pinned by you, in her prompt — unpin"); out.unpin = held();
  await press("любить дощ", "Obsolete"); out.gone = [held(), words(fcv.ui.counted)];  // three were kept, two are left: both are in it now
  await press("ходить пішки", "Obsolete"); out.plain = calls.at(-1)[0];
""")
    assert got["start"] == ["любить дощ", "п'є чай, не каву"]
    assert got["pin"] == [["ходить пішки", "п'є чай, не каву"], ["ходить пішки", "працює вночі", "живе з котом", "любить дощ", "п'є чай, не каву"], "prod/facts?show=core&limit=2"]
    assert got["unpin"] == ["любить дощ", "п'є чай, не каву"]
    assert got["gone"] == [["живе з котом", "п'є чай, не каву"], "4 facts · 2 in the core · 2 obsolete"]
    assert got["plain"] == "POST"  # a fact outside the core moves no other


def test_a_lost_answer_in_the_dialog_reads_the_list_behind_it(tmp_path):  # code review #6, #7
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  await renderFacts(); button("Correct the fact", row("працює вночі")).on.click(); type("працює вдень"); LOST = true;
  button("Save", dialog()).focus(); button("Save", dialog()).on.click(); await until(() => row("працює вдень"));
  out.lost = [texts("fc-refused", dialog()), rows().map((r) => r[0]), DIALOGS.children.length, words(document.activeElement)];
  LOST = false; button("Save", dialog()).on.click(); await until(() => !button("Saving…", dialog())); await quiet(); out.again = texts("fc-refused", dialog()); esc(); button("Discard it", dialog()).on.click();
  BUSY = 1; button("Correct the fact", row("ходить пішки")).on.click(); type("бігає"); const n = calls.length; button("Save", dialog()).focus(); button("Save", dialog()).on.click(); await until(() => button("Try again", dialog())); await quiet();
  out.busy = [calls.length - n, words(document.activeElement)];
""")
    assert got["lost"] == [["prod didn't answer — look at the list before trying again"], ["працює вдень", "ходить пішки", "живе з котом", "любить дощ", "п'є чай, не каву"], 1, "Save"]
    assert got["again"] == ["the fact is obsolete — restore it first"] and got["busy"] == [1, "Try again"]


def test_a_change_keeps_the_keyboards_place_and_a_double_click_is_one(tmp_path):  # code review #7, #12
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  await renderFacts(); const n = calls.length, on = button("Obsolete", row("живе з котом")); on.focus(); const going = on.on.click({ detail: 1 });
  const again = button("Obsolete", row("живе з котом")); out.during = [document.activeElement === again, again.attrs["aria-disabled"], again.attrs.disabled ?? null];
  await again.on.click({ detail: 1 }); button("Correct the fact", row("живе з котом")).on.click(); out.opened = DIALOGS.children.length; await going;
  out.after = [words(document.activeElement), document.activeElement.attrs["aria-disabled"] ?? null];
  await button("Obsolete", row("любить дощ")).on.click({ detail: 2 }); out.posts = calls.slice(n).filter((c) => c[0] === "POST").map((c) => c[2].fact);
""")
    assert got["during"] == [True, "true", None] and got["opened"] == 0
    assert got["after"] == ["Restore", None] and got["posts"] == ["живе з котом"]


def test_the_list_is_read_again_when_a_change_moves_what_belongs_in_it(tmp_path):  # code review #9, #10, #11, #15, #16
    got, _ = _memory_eval(tmp_path, "facts", FACTS + """
  const names = () => rows().map((r) => r[0]), add = async (text) => { button("Add a fact").on.click(); type(text); const n = toasts.length; button("Save", dialog()).on.click(); await until(() => toasts.length > n); await quiet(); };
  LIMIT = 2; await renderFacts(); LIMIT = 0; await press("працює вночі", "Obsolete"); out.last = [names(), !!button("Load more")];  // the last of the two listed
  await setFacts({ show: "obsolete" }); out.gone = names(); await press("працює вночі", "Restore"); out.stands = rows().find((r) => r[0] === "працює вночі")[1];
  button("Correct the fact", row("працює вночі")).on.click(); type("працює ночами"); button("Save", dialog()).on.click(); await until(() => row("працює вночі") && !DIALOGS.children.length && row("працює вночі").className.includes("gone"));
  out.corrected = names().sort(); await add("грає на гітарі"); out.added = names().sort();
  fcv.ui.search.value = "дощ"; await setFacts({ show: "all" }); out.typed = [calls.at(-1)[1], names(), words(fcv.ui.counted).split(" · ")[0]];
  await press("любить дощ", "Obsolete"); out.left = [names(), words(fcv.ui.counted).split(" · ")[0]]; await press("любить дощ", "Restore"); out.back = words(fcv.ui.counted).split(" · ")[0];
  await add("не любить сніг"); out.other = names(); await add("гуляє під дощем"); out.match = [names(), words(fcv.ui.counted).split(" · ")[0]];
  fcv.ui.search.value = "п'є"; await setFacts({ show: "core" }); out.line = [names(), texts("fc-line")];
""")
    assert got["last"] == [["ходить пішки", "живе з котом", "любить дощ", "п'є чай, не каву"], False]  # none is skipped
    assert got["gone"] == ["працює вночі", "працює вранці"] and got["stands"] == ""
    assert got["corrected"] == got["added"] == ["працює вночі", "працює вранці"]
    assert got["typed"] == ["prod/facts?show=all&q=дощ", ["любить дощ"], "1 match"]
    assert got["left"] == [["любить дощ"], "0 matches"] and got["back"] == "1 match"
    assert got["other"] == ["любить дощ"] and got["match"] == [["гуляє під дощ ем", "любить дощ"], "2 matches"]
    assert got["line"] == [["п'є чай, не каву"], []]


# --- v5.11 LUMI-394: the review of the facts ----------------------------------------------------------------------------------
REVIEW = FACTS + """
  const lines = () => texts("rv-line"), sec = (key) => all(rev.ui.prop).find((n) => n.className === `rv-sec ${key}`);
  const facts = (key) => byClass("rv-row", sec(key)).map((r) => [words(byClass("t", r)[0]), (all(r).find((n) => n.tag === "input") || {}).checked]);
  const boxOf = (key, text) => all(byClass("rv-row", sec(key)).find((r) => words(byClass("t", r)[0]) === text)).find((n) => n.tag === "input");
  const tick = (box, on) => { box.checked = on; box.on.change({ target: box }); };
  const answerProd = (text) => { const input = all(DIALOGS).find((n) => n.tag === "input"); input.value = text; input.on.input({}); };
  const sure = async (press, action) => { const done = press(); await until(() => DIALOGS.children.length); const asked = words(DIALOGS); answerProd("prod"); button(action, DIALOGS).on.click(); await done; return asked; };
  const reviewed = async () => { rev.ui.button.on.click(); await until(() => DIALOGS.children.length); answerProd("prod"); button("Start the review", DIALOGS).on.click(); await until(() => rev.view.state === "ready"); await quiet(); };
"""


def _review_eval(tmp_path, body):
    return _memory_eval(tmp_path, "facts", REVIEW + body, extra="async " + _whole("askConfirm") + _whole("confirmDialog"))


def test_a_review_is_started_with_its_cost_shown_and_its_proposal_waits(tmp_path):
    got, _ = _review_eval(tmp_path, """
  await renderFacts();
  Object.assign(out, { button: [rev.ui.button.hidden, words(rev.ui.button)], none: rev.ui.bars.hidden });
  rev.ui.button.on.click(); await until(() => DIALOGS.children.length);
  out.dialog = words(DIALOGS); button("Cancel", DIALOGS).on.click(); await quiet(); out.cancelled = calls.filter((c) => c[0] === "POST").length;
  await reviewed();
  Object.assign(out, { posts: calls.filter((c) => c[0] === "POST"), toasts: toasts.map((x) => x[0]), line: lines(), again: rev.ui.button.disabled, listed: rows().length });
""")
    assert got["button"] == [False, "Review"] and got["none"] is True and got["cancelled"] == 0
    assert "claude-opus-5-6 reads all 5 current facts in 2 calls" in got["dialog"] and "about $0." in got["dialog"]
    assert "Nothing changes until you apply" in got["dialog"] and "is replaced" not in got["dialog"]
    assert got["posts"] == [["POST", "prod/facts/review", {"confirm": "prod"}]]
    assert got["toasts"][0] == "The review has started" and got["again"] is False and got["listed"] == 5
    [line] = got["line"]
    assert line.startswith("A proposal waits since ") and "2 to mark obsolete · 1 for you to decide · a new core of 2 · $" in line


def test_the_proposal_has_its_lists_with_the_core_facts_never_ticked(tmp_path):
    got, _ = _review_eval(tmp_path, """
  await renderFacts(); await reviewed();
  button("Look at it").on.click();
  Object.assign(out, { hidden: [rev.ui.pane.hidden, rev.ui.prop.hidden, rev.ui.bars.hidden], calls: facts("calls"), duplicates: facts("duplicates"), outdated: facts("outdated"),
    core: facts("core"), leaves: facts("leaves").map((x) => x[0]), others: texts("rv-other"), why: texts("rv-why"), sum: texts("rv-sum")[0], top: texts("rv-top")[0], none: !sec("irrelevant") });
  tick(boxOf("calls", "п'є чай, не каву"), true); out.called = [texts("rv-sum")[0], facts("leaves").length];
  tick(boxOf("core", "любить дощ"), false); out.fewer = [texts("rv-sum")[0], facts("leaves").map((x) => x[0])];
  tick(boxOf("core", "ходить пішки"), false); out.stays = [texts("rv-sum")[0], sec("leaves").hidden, rev.ui.apply.disabled];
  for (const key of ["duplicates", "outdated", "calls"]) tick(rev.ui.heads[key].all, false);
  out.nothing = [texts("rv-sum")[0], rev.ui.apply.disabled];
  tick(rev.ui.heads.core.all, true); out.all = [facts("core").map((x) => x[1]), rev.ui.heads.core.all.checked, texts("rv-sum")[0]];
  button("Back to the facts").on.click(); out.back = [rev.ui.pane.hidden, rev.ui.prop.hidden, lines().length, document.activeElement.dataset.key];
  button("Look at it").on.click(); out.kept = facts("duplicates");
""")
    assert got["hidden"] == [True, False, True] and got["none"] is True
    assert got["calls"] == [["п'є чай, не каву", False]]
    assert got["duplicates"] == [["живе з котом", True]] and got["outdated"] == [["працює вночі", True]]
    assert got["core"] == [["ходить пішки", True], ["любить дощ", True]] and got["leaves"] == ["п'є чай, не каву"]
    assert got["others"] == ["Stays: «ходить пішки»", "Stays: «любить дощ»", "Newer: «ходить пішки»"]
    assert got["why"] == ["a duplicate — a habit too", "says the same", "walks by day now"]
    assert got["sum"] == "2 facts become obsolete · 2 in the core" and "1 line of its answer" in got["top"]
    assert got["called"] == ["3 facts become obsolete · 2 in the core", 0]
    assert got["fewer"] == ["3 facts become obsolete · 1 in the core", ["любить дощ"]]
    assert got["stays"] == ["3 facts become obsolete · the core stays as it is", True, False]
    assert got["nothing"] == ["0 facts become obsolete · the core stays as it is", True]
    assert got["all"] == [[True, True], True, "0 facts become obsolete · 2 in the core"]
    assert got["back"] == [False, True, 1, "review-open"] and got["kept"] == [["живе з котом", False]]  # the ticks stay


def test_what_is_ticked_is_what_is_applied_and_an_undo_gives_it_back(tmp_path):
    got, servers = _review_eval(tmp_path, """
  await renderFacts(); await reviewed(); button("Look at it").on.click();
  tick(boxOf("outdated", "працює вночі"), false); tick(boxOf("calls", "п'є чай, не каву"), true);
  const cancelled = rev.ui.apply.on.click(); await until(() => DIALOGS.children.length); button("Cancel", DIALOGS).on.click(); await cancelled;
  out.cancelled = [calls.filter((c) => c[0] === "POST").length, document.activeElement === rev.ui.apply, facts("calls")];
  BUSY = 1; out.applies = await sure(() => rev.ui.apply.on.click(), "Apply");
  Object.assign(out, { refused: [texts("rv-told")[0], facts("outdated"), facts("calls"), rev.ui.apply.disabled] });
  await sure(() => rev.ui.apply.on.click(), "Apply"); await quiet();
  Object.assign(out, { posts: calls.filter((c) => c[0] === "POST").slice(1), rows: rows().map((r) => r[0]), pinned: byClass("fc-row core").length, line: lines(), hidden: rev.ui.prop.hidden, focus: document.activeElement.dataset.key });
  await setFacts({ show: "core" }); out.core = rows().map((r) => r[0]);
  await setFacts({ show: "all" });
  button("Undo").on.click(); await until(() => DIALOGS.children.length); out.asks = words(DIALOGS); answerProd("prod"); button("Undo", DIALOGS).on.click(); await until(() => rev.view.state === "ready"); await quiet();
  Object.assign(out, { back: rows().map((r) => r[0]), toast: toasts.at(-1), after: lines(), last: calls.filter((c) => c[0] === "POST").at(-1) });
""")
    assert got["refused"] == ["prod is busy — a turn is running; try again", [["працює вночі", False]],
                              [["п'є чай, не каву", True]], False]
    assert got["cancelled"] == [1, True, [["п'є чай, не каву", True]]]  # the start alone; the ticks stay
    assert "Apply the review on prod" in got["applies"] and "2 facts become obsolete · 2 in the core" in got["applies"]
    first, second = got["posts"]
    assert first == second and first[1] == "prod/facts/review/apply"
    assert {k: v for k, v in first[2].items() if k != "id"} == {"drop": [3, 1], "core": [5, 2], "confirm": "prod"} and first[2]["id"]
    assert got["rows"] == ["ходить пішки", "працює вночі", "любить дощ"] and got["core"] == ["ходить пішки", "любить дощ"]
    assert got["hidden"] is True and got["focus"] == "review-undo"
    [line] = got["line"]
    assert line.startswith("Last review applied ") and "2 marked obsolete · 2 in the core" in line
    assert "as it was before" in got["asks"] and "Type prod to confirm" in got["asks"]
    assert got["last"][1:] == ["prod/facts/review/undo", {"confirm": "prod"}] and len(got["back"]) == 5
    assert got["toast"][0] == "Undone: the facts are as they were before the review"
    assert len(got["after"]) == 1 and got["after"][0].startswith("A proposal waits")
    assert [f.fact for f in servers.apps["prod"].app.state.service.core._repo.facts("owner") if f.core] == [
        "п'є чай, не каву", "любить дощ", "живе з котом"]


VIEW = """
  const fact = (n) => ({ n, text: `факт ${n}`, why: "same", other: { n: 999, text: "той, що лишається" } });
  const view = (more, review) => ({ state: "ready", next: { model: "m", facts: 9, calls: 2, cost: 1.5, core_size: 50 }, last: null, ...more,
    review: { id: "r1", started: "2026-11-10T15:00:00+02:00", finished: "2026-11-10T15:04:00+02:00", model: "m", facts: 9, calls: 2, done: 2, estimate: 1.5, error: null, ignored: 0,
      usage: { input: 0, output: 0, cache_read: 0, cache_write: 0, ms: 0, cost: 1.25 }, proposal: { duplicates: [], outdated: [], irrelevant: [], calls: [], core: [], leaves: [] }, ...review } });
"""


def test_a_long_list_is_drawn_in_parts_and_all_of_it_is_ticked(tmp_path):
    got, _ = _review_eval(tmp_path, VIEW + """
  await renderFacts();
  const p = { duplicates: Array.from({ length: 230 }, (_, i) => fact(i + 1)), outdated: [], irrelevant: [], calls: [], leaves: [],
              core: [{ n: 300, text: "закріплений", pinned: true, held: true }, { n: 301, text: "новий", pinned: false, held: false }] };
  takeReview(view({}, { proposal: p })); rev.open = true; drawReview();
  const drawn = () => byClass("rv-row", sec("duplicates")).length;
  Object.assign(out, { first: drawn(), more: words(button("Show", sec("duplicates"))), head: texts("n", sec("duplicates")), core: facts("core"), tags: texts("rv-tag"), locked: boxOf("core", "закріплений").disabled });
  tick(rev.ui.heads.duplicates.all, false); out.off = rev.drop.size; tick(rev.ui.heads.duplicates.all, true); out.on = rev.drop.size;
  tick(boxOf("duplicates", "факт 5"), false); out.part = [rev.ui.heads.duplicates.all.checked, rev.ui.heads.duplicates.all.indeterminate];
  const top = byClass("rv-row", sec("duplicates"))[0]; button("Show", sec("duplicates")).on.click(); out.second = [drawn(), byClass("rv-row", sec("duplicates"))[0] === top];
  button("Show", sec("duplicates")).on.click(); out.third = [drawn(), button("Show", sec("duplicates")).hidden];
  tick(boxOf("core", "новий"), false); out.sum = texts("rv-sum")[0];
""")
    assert (got["first"], got["more"], got["head"]) == (100, "Show 100 more of 130", ["230 of 230 ticked"])
    assert got["core"] == [["закріплений", True], ["новий", True]] and got["tags"] == ["pinned by you", "new in her prompt"]
    assert got["locked"] is True and (got["off"], got["on"], got["part"]) == (0, 230, [False, True])
    assert got["second"] == [200, True] and got["third"] == [230, True]
    assert got["sum"] == "229 facts become obsolete · the core stays as it is"  # the pinned one alone is no new core


def test_the_line_says_how_a_review_goes_and_why_it_failed(tmp_path):
    got, _ = _review_eval(tmp_path, VIEW + """
  await renderFacts();
  const shown = (more, review) => { takeReview(view(more, review)); return lines(); };
  out.running = shown({ state: "running", next: null }, { done: 1, proposal: undefined }); out.off = rev.ui.button.disabled;
  rev.lost = "unreachable"; drawReview(); out.lost = lines()[0].includes("asking again"); rev.lost = "";
  out.failed = shown({ state: "failed" }, { error: "the answer of m was cut, twice", proposal: undefined });
  Object.assign(out, { toast: toasts.at(-1), on: rev.ui.button.disabled });
  out.applied = shown({ state: "applied", last: { ts: "2026-11-10T15:10:00+02:00", id: "r1", model: "m", obsolete: 1, core: null, skipped: ["любить чай"] } });
  out.empty = shown({ state: "none", next: { model: "m", facts: 0, calls: 0, cost: 0 } }, {}).length; out.hidden = rev.ui.button.hidden;
""")
    at = r"(\d{4}-)?11-10 15:\d\d"  # the year only in another one
    [running], [failed], [applied] = got["running"], got["failed"], got["applied"]
    assert re.fullmatch(f"m is reading 9 facts since {at} · 1 of 2 calls done · \\$1.25 spent", running) and got["off"] is True
    assert got["lost"] is True and got["toast"] == ["The review failed", "bad"] and got["on"] is False
    assert re.fullmatch(f"The review of {at} failed: the answer of m was cut, twice. Nothing was changed · \\$1.25 spent", failed)
    assert re.fullmatch(f"Last review applied {at} · 1 marked obsolete · the core stays as it is 1 had changed and stayed любить чай Undo", applied)
    assert got["empty"] == 0 and got["hidden"] is True


def test_another_proposal_takes_the_place_of_the_open_one_with_its_own_lines(tmp_path):  # code review
    """A second review (the script, another tab) while a proposal is open: what is shown and what is sent are the same one."""
    got, _ = _review_eval(tmp_path, VIEW + """
  await renderFacts();
  const p = (n) => ({ duplicates: [fact(n)], outdated: [], irrelevant: [], calls: [], core: [], leaves: [] });
  takeReview(view({}, { proposal: p(1) })); rev.open = true; drawReview();
  tick(boxOf("duplicates", "факт 1"), false); button("Back to the facts").focus();
  takeReview(view({}, { proposal: p(1) })); out.same = facts("duplicates");
  takeReview(view({}, { id: "r2", proposal: p(2) }));
  Object.assign(out, { other: facts("duplicates"), sum: texts("rv-sum")[0], focus: document.activeElement.dataset.key, open: rev.open });
""")
    assert got["same"] == [["факт 1", False]] and got["other"] == [["факт 2", True]]
    assert got["sum"] == "1 fact becomes obsolete · the core stays as it is" and (got["focus"], got["open"]) == ("review-back", True)


def test_a_lost_answer_reads_the_review_and_the_list_again(tmp_path):  # code review
    got, servers = _review_eval(tmp_path, """
  await renderFacts(); await reviewed(); button("Look at it").on.click();
  LOST = true; await sure(() => rev.ui.apply.on.click(), "Apply"); await quiet();  // applied, and the answer never came
  Object.assign(out, { open: rev.open, lines: lines(), rows: rows().length, state: rev.view.state });
""")
    assert got["open"] is False and got["state"] == "applied" and got["rows"] == 3
    assert got["lines"][0].startswith("Last review applied") and "didn't answer" in got["lines"][1]


def test_an_older_server_shows_no_review_and_a_refused_start_says_why(tmp_path):
    got, _ = _review_eval(tmp_path, """
  state.instance = "dev"; await renderFacts(); Object.assign(out, { old: [rev.ui.button.hidden, rev.ui.bars.hidden], polls: [...polls] });
  state.instance = "prod"; await renderFacts(); out.shown = rev.ui.button.hidden;
  const real = answer; answer = async (path, o) => (o.method ? refused(422, "ANTHROPIC_API_KEY is not set") : real(path, o));
  rev.ui.button.on.click(); await until(() => DIALOGS.children.length); answerProd("prod"); button("Start the review", DIALOGS).on.click(); await until(() => rev.note); await quiet();
  Object.assign(out, { note: lines(), again: rev.ui.button.disabled });
""")
    assert got["old"] == [True, True] and got["polls"] == ["dev/facts/review"] and got["shown"] is False
    assert got["note"] == ["ANTHROPIC_API_KEY is not set"] and got["again"] is False
