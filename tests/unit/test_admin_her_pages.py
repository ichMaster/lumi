"""v5.9 LUMI-384/385/386 — the panel's views of what she thinks, writes, draws and keeps, in node over the real panel and a real server
app: what the page asks, what it shows, that her text stays text."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.unit.test_admin_memory_page import _memory_eval
from tests.unit.test_admin_static import (  # noqa: F401 — box_zone is a fixture
    STATIC,
    _js,
    _whole,
    box_zone,
)

pytestmark = pytest.mark.usefixtures("roomy_admin_disk", "box_zone")

READER = Path(__file__).resolve().parents[2] / "desktop" / "ui" / "reader.js"


def _her_eval(tmp_path, view, body):
    """The memory views' harness with the reader, the helpers of the other views and a window whose ``open`` is noted; each
    call has a world of its own."""
    world = tmp_path / f"{view}-{len(list(tmp_path.iterdir()))}"
    world.mkdir()
    sizes = "".join(m.group(0) + "\n" for m in re.finditer(r"^const (kb|sizeOf) = .*$", _js(), re.M))
    extra = ("const opened = [], window = { open: (...a) => opened.push(a) };\n" + READER.read_text(encoding="utf-8") + sizes
             + _whole("rhythm") + _whole("hashFor") + """
const location = { hash: "#/agent/lili/files" }, trail = [location.hash];  // the browser's history: what was stepped through
const history = { state: null, pushState: (s, n, h) => { history.state = s; location.hash = h; trail.push(h); }, replaceState: (s, n, h) => { history.state = s; location.hash = h; trail[trail.length - 1] = h; } };
const press = async (n) => { n.focus(); n.on.click({ target: n }); await quiet(); };
const pick = async (input, value) => { input.value = value; input.on.change({ target: input }); await quiet(); };
N.prototype.remove = function () { const p = this.parent; if (p) p.children.splice(p.children.indexOf(this), 1); };
const blobs = [], revoked = [], live = () => blobs.filter((b) => !revoked.includes(b.url)).length;
URL.createObjectURL = (b) => { blobs.push({ url: `blob:${blobs.length}`, ...b }); return blobs.at(-1).url; };
URL.revokeObjectURL = (url) => revoked.push(url);
const saved = [], dialogs = [];  // the files given to the browser to save; the questions asked before an action
document.body = new N("body"); N.prototype.click = function () { if (this.tag === "a") saved.push([this.attrs.download, blobs.find((b) => b.url === this.attrs.href).size]); };
N.prototype.setSelectionRange = function (a, b) { this.selected = [a, b]; };
let CONFIRM = undefined;  // null: Cancel
const confirmDialog = async (o) => { dialogs.push([o.instance, o.title, o.body, o.action, o.typed]); return CONFIRM; };
const key = async (k, more = {}) => { const ev = { key: k, preventDefault() { ev.kept = true; }, stopPropagation() {}, ...more }; if (document.on && document.on.keydown) document.on.keydown(ev); await quiet(); return !!ev.kept; };
""")
    return _memory_eval(world, view, body, extra)[0]


# --- the Thoughts view ------------------------------------------------------------------------------------------------


THOUGHTS = """
  const rows = () => byClass("th-row").map((r) => [texts("t", r)[0], texts("emoji", r)[0], words(byClass("th-meta", r)[0]), all(r).filter((n) => n.tag === "p").map(words).join(" / "), r.className.includes("said")]);
  const chips = () => thv.ui.chips.children.map((c) => [words(c), c.attrs["aria-pressed"]]), kind = (k) => thv.ui.chips.children.find((c) => c.dataset.key === `kind-${k}`);
  const asks = () => calls.slice(n).map((c) => c[1]);
  let n = 0;
  await renderThoughts();
"""


def test_the_thoughts_stand_under_their_days_with_what_fed_them(tmp_path):
    got = _her_eval(tmp_path, "thoughts", THOUGHTS + """
  Object.assign(out, { calls, days: texts("tk-day"), rows: rows(), chips: chips(), total: words(thv.ui.total), latest: thv.ui.latest.hidden, more: !!button("Load earlier"),
    lang: all(thv.ui.list).filter((x) => x.tag === "p").every((p) => p.attrs.lang === "uk")});
""")
    assert got["calls"] == [["GET", "prod/thoughts?limit=50"]]
    assert got["days"] == ["Today · Tuesday · 2026-11-10 3 thoughts", "Monday · 2026-11-09 1 thought", "Sunday · 2026-11-08 1 thought"] \
        or got["days"] == ["Tuesday · 2026-11-10 3 thoughts", "Monday · 2026-11-09 1 thought", "Sunday · 2026-11-08 1 thought"]
    assert got["rows"] == [
        ["14:30", "😏", "think playful silent", "Хочу намалювати вікно.", False],
        ["12:15", "🥰", "think tender spoken from her mood · the closeness", "Дощ &amp; <5 крапель знову тут.", True],
        ["08:00", "😐", "brief serious spoken from the conversation", "Уранці новини тихі.", True],
        ["22:40", "🤔", "wonder thoughtful silent from her last thoughts", "Чому птахи не губляться?", False],
        ["09:10", "🙂", "think calm silent from her mood · the conversation", "Ранок пахне кавою.", False]]
    assert got["chips"] == [["All", "true"], ["think 3", "false"], ["brief 1", "false"], ["wonder 1", "false"]]
    assert got["total"].startswith("5 thoughts · about ") and got["total"].endswith(" a day · 40% spoken")
    assert got["latest"] is True and got["more"] is False and got["lang"] is True


def test_the_kinds_add_up_and_every_filter_reaches_the_route(tmp_path):
    got = _her_eval(tmp_path, "thoughts", THOUGHTS + """
  n = calls.length; await press(kind("wonder")); await press(kind("brief"));
  Object.assign(out, { two: asks(), pair: rows().map((r) => r[2].split(" ")[0]), pressed: chips(), focus: document.activeElement === kind("brief") });
  n = calls.length; await pick(thv.ui.spoken[1], "true"); out.said = [asks(), rows().length, words(thv.ui.total)];
  n = calls.length; await press(kind("brief")); out.nothing = [asks(), texts("tk-none")[0], chips()];
  n = calls.length; await press(button("Clear the choice")); out.cleared = [asks(), rows().length, thv.ui.spoken.map((r) => !!r.checked)];
  n = calls.length; await pick(thv.ui.date, "2026-11-09"); out.dated = [asks(), rows().length, thv.ui.latest.hidden];
  n = calls.length; await pick(thv.ui.date, "0002-11-09"); out.typing = asks();
  n = calls.length; await pick(thv.ui.date, "2026-11-01"); out.before = [asks(), texts("tk-none")[0]];
  n = calls.length; await press(thv.ui.latest); out.latest = [asks(), rows().length, thv.ui.date.value];
""")
    assert got["two"] == ["prod/thoughts?limit=50&kind=wonder", "prod/thoughts?limit=50&kind=wonder&kind=brief"]
    assert got["pair"] == ["brief", "wonder"] and got["focus"] is True
    assert got["pressed"] == [["All", "false"], ["think 3", "false"], ["brief 1", "true"], ["wonder 1", "true"]]  # the counts stay the stream's
    assert got["said"][:2] == [["prod/thoughts?limit=50&kind=wonder&kind=brief&spoken=true"], 1] and "%" not in got["said"][2]
    assert got["nothing"][0] == ["prod/thoughts?limit=50&kind=wonder&spoken=true"]
    assert got["nothing"][1] == "No thoughts with this choice Clear the choice" and got["nothing"][2][3] == ["wonder 1", "true"]
    assert got["cleared"] == [["prod/thoughts?limit=50"], 5, [True, False, False]]
    assert got["dated"] == [["prod/thoughts?limit=50&date=2026-11-09"], 2, False] and got["typing"] == []
    assert got["before"][0] == ["prod/thoughts?limit=50&date=2026-11-01"] and got["before"][1].startswith("Nothing up to 2026-11-01")
    assert got["latest"] == [["prod/thoughts?limit=50"], 5, ""]


def test_earlier_thoughts_join_below_and_a_late_page_is_dropped(tmp_path):
    got = _her_eval(tmp_path, "thoughts", "LIMIT = 2;" + THOUGHTS + """
  thv.ui.pane.scrollTop = 70; n = calls.length;
  out.first = rows().map((r) => r[0]);
  const more = () => button("Load earlier");
  await press(more()); Object.assign(out, { second: rows().map((r) => r[0]), place: thv.ui.pane.scrollTop, focus: document.activeElement === more(), days: texts("tk-day").length });
  out.cursor = /before=.+/.test(asks()[0]) && !asks()[0].includes("date=");
  let open; GATE = new Promise((r) => { open = r; });
  const late = loadThoughtsEarlier(), again = loadThoughtsEarlier(); const other = setThoughts({ spoken: "true" }); GATE = null; open(); await Promise.all([late, again, other]); await quiet();
  out.late = [rows().map((r) => r[0]), calls.filter((c) => c[1].includes("before=")).length];
  await press(more() || thv.ui.latest); state.instance = "dev";
  const held = thv.instance; drawThoughts(); await renderThoughts(); out.dev = [held, texts("state-empty")[0] || "", rows().length];
""")
    assert got["first"] == ["14:30", "12:15"] and got["second"] == ["14:30", "12:15", "08:00", "22:40"]
    assert got["place"] == 70 and got["focus"] is True and got["days"] == 2 and got["cursor"] is True
    assert got["late"] == [["12:15", "08:00"], 2]  # the page asked before the filter changed never joins the filtered list
    assert got["dev"] == ["prod", "dev’s server doesn’t serve this yet It runs an older release.", 0]


def test_a_failed_page_of_thoughts_says_so_and_keeps_the_list(tmp_path):
    got = _her_eval(tmp_path, "thoughts", "LIMIT = 2;" + THOUGHTS + """
  const real = api; api = async () => { throw new Error("the panel is busy"); };
  await loadThoughtsEarlier(); out.kept = [rows().length, toasts, thv.busy];
  await loadThoughts(); out.failed = texts("state-error")[0];
  api = async () => ({ instance: "prod", old: false, error: "timed out", page: null }); await loadThoughts(); out.silent = texts("state-error")[0];
  api = async () => ({ old: false, error: null, page: { items: [], next: null, stats: { total: 0, per_day: 0, spoken_share: 0 }, days: {}, kind_counts: {} } });
  await loadThoughts(); out.empty = [texts("state-empty")[0], thv.ui.chips.children.length]; api = real;
""")
    assert got["kept"] == [2, [["the panel is busy", "bad"]], False]
    assert "the panel is busy" in got["failed"] and "prod’s server didn’t answer: timed out" in got["silent"]
    assert got["empty"] == ["No thoughts yet She has thought nothing on prod so far.", 0]


# --- the Journal view -------------------------------------------------------------------------------------------------


JOURNAL = """
  const picks = () => byClass("jr-pick").map((b) => [words(b), b.attrs["aria-current"]]), pickDay = (d) => byClass("jr-pick").find((b) => b.dataset.key === `day-${d}`);
  const title = () => words(all().find((x) => x.tag === "h1") || new N("i"));
  await renderJournal(); await quiet();
"""


def test_the_journals_days_and_a_days_page_with_its_stamp(tmp_path):
    got = _her_eval(tmp_path, "journal", JOURNAL + """
  Object.assign(out, { calls, months: texts("jr-month"), picks: picks(), title: title(), meta: texts("meta")[0], kicker: texts("hers")[0], cells: texts("cell"),
    entries: byClass("jr-entry").map((e) => [texts("at", e)[0], words(byClass("her-md", e)[0]), byClass("her-md", e)[0].attrs.lang]),
    links: all().filter((x) => (x.className || "").includes("ilink")).length, pictures: all().filter((x) => x.tag === "img").length });
  byClass("xopen")[0].on.click(); out.opened = opened;
""")
    assert got["calls"] == [["GET", "prod/journal"], ["GET", "prod/journal/2026-11-10"]]
    assert got["months"] == ["November 2026 2 days", "October 2026 1 day"]
    assert got["picks"] == [["11-10 · Tue 2 entries Тиха зосередженість.", "true"], ["11-08 · Sun 1 entry no stamp", "false"],
                            ["10-31 · Sat 1 entry no stamp", "false"]]
    assert got["title"] == "Tuesday, 2026-11-10" and got["kicker"] == "Lili’s journal"
    assert re.fullmatch(r"2 entries · \d+ B · day 3 of 3", got["meta"])
    assert got["cells"] == ["Mood Тиха зосередженість.", "Biorhythms фізичний +0.52 rising емоційний +1.00 high інтелектуальний −0.31 falling",
                            "Forecast Повільний день."]
    assert [e[0] for e in got["entries"]] == ["08:30", "14:05"] and {e[2] for e in got["entries"]} == {"uk"}
    assert got["entries"][0][1] == "Дощ. файл" and got["links"] == 0 and got["pictures"] == 0  # prose: no link into her files
    assert got["opened"] == [["https://birds.org/x", "_blank", "noopener,noreferrer"]]


def test_the_days_step_and_the_chosen_day_stays_where_it_exists(tmp_path):
    got = _her_eval(tmp_path, "journal", JOURNAL + """
  const step = (key) => all().find((x) => x.dataset.key === key), can = () => ["older", "newer"].map((k) => [words(step(k)), "disabled" in step(k).attrs]);
  out.newest = can(); await press(step("older")); out.middle = [title(), texts("note")[0], can(), document.activeElement === step("older"), scrolls.at(-1)];
  await press(step("older")); out.first = [title(), can()];
  await press(pickDay("2026-11-08")); out.picked = [title(), picks()[1][1], document.activeElement === pickDay("2026-11-08")];
  await renderJournal(); await quiet(); out.again = title();
  jnv.day = "2020-01-01"; await renderJournal(); await quiet(); out.gone = title();
""")
    assert got["newest"] == [["Earlier day · 11-08", False], ["The latest day", True]]
    assert got["middle"][:4] == ["Sunday, 2026-11-08", "No stamp: nothing recorded her mood, biorhythms and forecast for this day.",
                                 [["Earlier day · 10-31", False], ["Later day · 11-10", False]], True]
    assert got["middle"][4][0] == "jr-pick" and got["middle"][4][2] == "nearest"  # the list follows
    assert got["first"] == ["Saturday, 2026-10-31", [["The first day", True], ["Later day · 11-08", False]]]
    assert got["picked"] == ["Sunday, 2026-11-08", "true", True]
    assert got["again"] == "Sunday, 2026-11-08" and got["gone"] == "Tuesday, 2026-11-10"


def test_a_late_day_is_dropped_and_each_failure_has_its_words(tmp_path):
    got = _her_eval(tmp_path, "journal", JOURNAL + """
  let open; GATE = new Promise((r) => { open = r; });
  const late = openDay("2026-10-31"), wanted = openDay("2026-11-08"); GATE = null; open(); await Promise.all([late, wanted]); await quiet();
  out.late = [title(), jnv.entry.date];
  const real = api; api = async (p) => { throw new Error("the entry for 2026-11-10 is larger than 256 KB"); };
  await openDay("2026-11-10"); out.day = [texts("state-error")[0], picks().length];
  await renderJournal(); out.list = [texts("state-error")[0], picks().length];
  api = async () => ({ instance: "prod", old: false, error: null, page: { days: [], truncated: false } });
  await renderJournal(); out.empty = texts("state-empty")[0]; api = real;
  state.instance = "dev"; await renderJournal(); out.dev = texts("state-empty")[0];
""")
    assert got["late"] == ["Sunday, 2026-11-08", "2026-11-08"]
    assert "larger than 256 KB" in got["day"][0] and got["day"][1] == 3  # the days stay
    assert "larger than 256 KB" in got["list"][0] and got["list"][1] == 0
    assert got["empty"] == "No journal yet She has written nothing on prod so far."
    assert got["dev"] == "dev’s server doesn’t serve this yet It runs an older release."


# --- the Gallery view and one picture ------------------------------------------------------------------------------------


GALLERY = """
  const tiles = () => byClass("ga-tile").map((x) => [words(byClass("n", x)[0]), words(byClass("d", x)[0]), all(x).filter((n) => n.tag === "img").map((n) => n.attrs.src).length, texts("bad", x)[0] || ""]);
  const tile = (name) => byClass("ga-tile").find((x) => x.dataset.key.endsWith(name)), box = () => byClass("lightbox", DIALOGS)[0];
  const facts = () => { const kids = all(box()).find((n) => n.tag === "dl").children.map(words); return Object.fromEntries(kids.flatMap((k, i) => (i % 2 ? [] : [[k, kids[i + 1]]]))); };
  const place = () => texts("kicker", box())[0], name = () => texts("name", box())[0], image = () => byClass("lb-img", box())[0], notes = () => texts("note", box());
  const lists = () => calls.map((c) => c[1]).filter((c) => c.includes("/images?")), raws = () => calls.map((c) => c[1]).filter((c) => c.includes("files/raw"));
  await renderGallery(); await quiet();
"""


def test_the_gallery_shows_her_pictures_and_her_trash(tmp_path):
    got = _her_eval(tmp_path, "gallery", GALLERY + """
  const tabs = () => gav.ui.tabs.map((x) => [x.input.value, x.input.checked, words(x.n)]);
  Object.assign(out, { asked: lists(), tiles: tiles(), tabs: tabs(), sum: words(gav.ui.sum), order: words(gav.ui.order), folder: gav.ui.folder.hidden, live: live(), kinds: [...new Set(blobs.map((b) => b.type))] });
  gav.ui.tabs[1].input.on.change(); await quiet();
  Object.assign(out, { trash: [lists().slice(2), tiles(), tabs(), words(gav.ui.order), byClass("gone").length], after: live() });
  gav.ui.tabs[0].input.on.change(); await quiet();
  gav.ui.folder.on.change({ target: { value: "/none" } }); await quiet(); out.none = [lists().filter((c) => c.includes("folder=")), texts("state-empty")[0], gav.ui.folder.value, gav.ui.folder.hidden, live()];
""")
    assert sorted(got["asked"]) == ["prod/images?limit=1&trash=true", "prod/images?limit=60"]
    assert [t[0] for t in got["tiles"]] == ["window.png", "night.png", "june.png"] and got["tiles"][0][1] == "2026-11-10 14:39"
    assert [t[2:] for t in got["tiles"]] == [[1, ""]] * 3 and got["kinds"] == ["image/jpeg"]
    assert got["tabs"] == [["pictures", True, "· 3"], ["trash", False, "· 1"]] and re.match(r"3 pictures · [\d.]+ (B|KB)$", got["sum"])
    assert got["order"] == "newest first" and got["folder"] is True and got["live"] == 3  # one folder: nothing to choose
    asked, trashed, tabs, order, gone = got["trash"]
    assert "prod/images?limit=60&trash=true" in asked and [t[:2] for t in trashed] == [["lost.png", "moved 2026-11-09 10:00"]]
    assert tabs == [["pictures", False, "· 3"], ["trash", True, "· 1"]] and order == "last moved first" and gone == 1
    assert got["after"] == 1  # the pictures of the other tab left the memory
    assert got["none"][0] == ["prod/images?limit=60&folder=none"] and got["none"][1].startswith("No pictures yet")
    assert got["none"][2:] == ["/none", False, 0]


def test_a_picture_large_says_how_it_was_made(tmp_path):
    got = _her_eval(tmp_path, "gallery", GALLERY + """
  await press(tile("window.png"));
  Object.assign(out, { asked: raws(), place: place(), name: name(), facts: facts(), notes: notes(), src: image().attrs.src === blobs.at(-1).url, page: APP.inert, focus: document.activeElement.attrs["aria-label"] });
  out.right = await key("ArrowRight"); out.night = [name(), place(), facts(), notes(), live()];
  await key("ArrowRight"); out.june = [name(), facts(), notes()];
  await key("ArrowRight"); out.last = [name(), all(box()).find((n) => n.attrs["aria-label"] === "Next picture").disabled, lists().length];
  out.browser = await key("ArrowLeft", { metaKey: true }); await key("ArrowLeft"); out.left = name();
  await key("Escape"); out.shut = [DIALOGS.children.length || !!box(), APP.inert, live(), document.activeElement === tile("night.png"), lightbox, !!document.on.keydown];
  gav.ui.tabs[1].input.on.change(); await quiet(); await press(tile("lost.png")); out.lost = [facts(), notes(), all(box()).filter((n) => n.tag === "button").map((n) => n.attrs["aria-label"] || words(n))];
""")
    assert got["asked"] == ["prod/files/raw?path=art/window.png"] and got["place"] == "1 of 3" and got["name"] == "window.png"
    facts = got["facts"]
    assert facts["model"] == "gemini-2.5-flash-image" and facts["asked by"] == "turn · Telegram" and facts["made"] == "2026-11-10 14:39"
    assert facts["sent to Telegram"].startswith("2026-11-10 ") and "×" in facts["pixels"] and got["notes"] == []
    assert got["src"] is True and got["page"] is True and got["focus"] == "Close" and got["right"] is True
    name, place, facts, notes, live = got["night"]
    assert (name, place, facts["model"], facts["sent to Telegram"]) == ("night.png", "2 of 3", "not recorded", "no") and "asked by" not in facts
    assert notes == ["No picture call ends at this time: it was added, copied or changed later."] and live == 4  # three small, one large
    name, facts, notes = got["june"]
    assert (name, facts["model"], facts["sent to Telegram"]) == ("june.png", "not recorded", "not recorded")
    assert notes == ["The ledger of paid calls starts on 2026-11-06: an earlier picture has no record."]
    assert got["last"] == ["june.png", True, 2] and got["browser"] is False and got["left"] == "night.png"
    assert got["shut"] == [False, False, 3, True, None, False]
    facts, notes, buttons = got["lost"]
    assert facts["it was"] == "art/lost.png" and facts["moved"] == "2026-11-09 10:00" and "nothing is ever deleted" in notes[-1]
    assert buttons == ["Previous picture", "Next picture", "Close", "Restore from trash", "Download"]


def test_the_next_page_comes_at_the_end_of_the_grid_and_of_the_pictures(tmp_path):
    got = _her_eval(tmp_path, "gallery", "LIMIT = 1;" + GALLERY + """
  out.first = [tiles().map((x) => x[0]), !!button("Load earlier")];
  const kept = tile("window.png"); gav.ui.pane.scrollTop = 55; await press(button("Load earlier"));
  out.second = [tiles().map((x) => x[0]), tile("window.png") === kept, gav.ui.pane.scrollTop, document.activeElement === button("Load earlier"), live()];
  await press(tile("night.png")); await Promise.all([key("ArrowRight"), key("ArrowRight")]); await quiet();
  out.june = [name(), place(), tiles().length, lists().filter((c) => c.includes("before=")).length];
  await key("Escape"); out.back = document.activeElement === tile("june.png");
""")
    assert got["first"] == [["window.png"], True]
    assert got["second"] == [["window.png", "night.png"], True, 55, True, 2]  # the page joins below: the grid isn't drawn again
    assert got["june"] == ["june.png", "3 of 3", 3, 2] and got["back"] is True


def test_a_picture_that_cannot_be_shown_says_so_and_the_others_stay(tmp_path):
    got = _her_eval(tmp_path, "gallery", """
  let broken = "thumb?path=art%2Fnight"; const well = answer;
  answer = async (path, o) => (broken && path.includes(broken) ? refused(502, "prod didn’t answer") : well(path, o));
""" + GALLERY + """
  out.tiles = tiles().map((x) => [x[0], x[2], x[3]]);
  broken = "raw?path=art%2Fwindow"; await press(tile("window.png")); out.said = [texts("lb-note", box())[0], facts().model, name()];
  broken = ""; await key("ArrowRight"); out.next = [name(), texts("lb-note", box())[0], !!image().attrs.src];
  await key("ArrowLeft"); out.again = texts("lb-note", box())[0];
  let open; GATE = new Promise((r) => { open = r; }); document.on.keydown({ key: "ArrowRight", preventDefault() {}, stopPropagation() {} }); lightbox(); GATE = null; open(); await quiet();
  out.late = [!!box(), blobs.length - live()];
""")
    assert got["tiles"] == [["window.png", 1, ""], ["night.png", 0, "can’t be shown"], ["june.png", 1, ""]]
    assert got["said"] == ["This picture can’t be shown: prod didn’t answer", "gemini-2.5-flash-image", "window.png"]
    assert got["next"] == ["night.png", "", True] and got["again"] == ""
    assert got["late"][0] is False and got["late"][1] >= 3  # a picture that comes after the close is given back at once


def test_the_pictures_leave_the_memory_with_the_view(tmp_path):
    got = _her_eval(tmp_path, "gallery", """
  const seen = []; globalThis.IntersectionObserver = class { constructor(f, o) { this.f = f; this.o = o; this.on = new Set(); seen.push(this); } observe(n) { this.on.add(n); } unobserve(n) { this.on.delete(n); } disconnect() { this.on.clear(); this.off = true; } };
""" + GALLERY + """
  const eye = seen[0]; out.waiting = [live(), eye.on.size, eye.o.root === gav.ui.pane];
  eye.f([{ target: tile("night.png"), isIntersecting: true }, { target: tile("june.png"), isIntersecting: false }]); await quiet();
  out.near = [live(), eye.on.size, tiles().map((x) => x[2])];
  await press(tile("window.png")); state.view = "state"; leavePictures("state"); await quiet(); out.left = [live(), !!box(), APP.inert, eye.off];
  state.view = "gallery"; state.instance = "dev"; await renderGallery(); await quiet(); out.dev = [texts("state-empty")[0], tiles().length];
""")
    assert got["waiting"] == [0, 3, True] and got["near"] == [1, 2, [0, 1, 0]]
    assert got["left"] == [0, False, False, True]
    assert got["dev"] == ["dev’s server doesn’t serve this yet It runs an older release.", 0]


# --- the Files view ---------------------------------------------------------------------------------------------------


FILES = """
  const rows = () => byClass("fl-row").map((r) => [texts("n", r)[0], texts("s", r)[0], r.attrs["aria-current"]]), row = (name) => byClass("fl-row").find((r) => r.attrs.title === name);
  const crumbs = () => flv.ui.crumbs.children.filter((c) => c.tag === "button").map((c) => [words(c), c.attrs["aria-current"]]), crumb = (dir) => flv.ui.crumbs.children.find((c) => c.dataset.key === `crumb-${dir}`);
  const page = () => words(flv.ui.page), link = (text) => all(flv.ui.page).find((x) => x.tag === "button" && words(x) === text), box = () => byClass("lightbox", DIALOGS)[0];
  const asks = () => calls.slice(n).map((c) => c[1]), hash = () => decodeURIComponent(location.hash);
  let n = 0;
  await renderFiles(); await quiet();
"""


def test_a_folder_lists_its_files_and_the_path_walks_back(tmp_path):
    got = _her_eval(tmp_path, "files", FILES + """
  Object.assign(out, { calls: asks(), rows: rows(), crumbs: crumbs(), sum: words(flv.ui.sum), page: page(), pressed: flv.ui.trash.attrs["aria-pressed"] });
  n = calls.length; await press(row("notes")); out.notes = [asks(), rows(), crumbs(), hash(), trail.length];
  n = calls.length; await press(crumb("")); out.root = [asks(), rows().length, hash(), document.activeElement === crumb("")];
  n = calls.length; await press(flv.ui.trash); out.trash = [asks(), rows(), flv.ui.trash.attrs["aria-pressed"]];
  await press(row("2026-11-09")); out.day = [rows(), crumbs().map((c) => c[0]), flv.ui.trash.attrs["aria-pressed"]];
  await press(flv.ui.trash); out.home = [hash(), flv.ui.trash.attrs["aria-pressed"]];
""")
    assert got["calls"] == ["prod/files?path="]
    names = [r[0] for r in got["rows"]]
    assert names == [".trash/", "art/", "notes/", *names[3:]] and {"plan.json", "readme.txt"} <= set(names)  # the folders first
    assert got["rows"][1][1] == "3 items" and got["crumbs"] == [["top folder", "location"]]
    assert re.match(r"\d+ items · \d+(\.\d+)? (B|KB)$", got["sum"]) and got["page"] == "Choose a file to read it here." and got["pressed"] == "false"
    asked, notes, crumbs, address, steps = got["notes"]
    assert asked == ["prod/files?path=notes"] and [r[0] for r in notes] == ["birds.md", "дощ.md"]
    assert crumbs == [["top folder", "false"], ["notes", "location"]] and address == "#/agent/lili/files?dir=notes" and steps == 2
    assert got["root"] == [["prod/files?path="], len(names), "#/agent/lili/files", True]
    assert got["trash"] == [["prod/files?path=.trash"], [["2026-11-09/", "1 item", "false"]], "true"]
    assert got["day"] == [[["lost.png", got["day"][0][0][1], "false"]], ["top folder", ".trash", "2026-11-09"], "true"]
    assert got["home"] == ["#/agent/lili/files", "false"]


def test_a_note_is_read_and_its_links_stay_inside_her_files(tmp_path):
    got = _her_eval(tmp_path, "files", FILES + """
  await press(row("notes")); n = calls.length; await press(row("дощ.md"));
  Object.assign(out, { asked: asks(), hash: hash(), open: rows(), title: texts("p")[0], heads: all(flv.ui.page).filter((x) => /^h[1-4]$/.test(x.tag)).map(words),
    toc: byClass("fl-toc").flatMap((x) => all(x).filter((b) => b.tag === "button").map(words)), stranger: !!link("чуже"), text: page().includes("чуже"), tags: page().includes("<b>x</b>"), bold: all(flv.ui.page).some((x) => x.tag === "b"),
    image: all(flv.ui.page).filter((x) => x.tag === "img").map((x) => x.src), lang: byClass("her-md")[0].attrs.lang });
  byClass("xopen")[0].on.click(); out.outside = opened;
  scrolls.length = 0; byClass("fl-toc")[0].children[1].on.click(); out.contents = scrolls.map((x) => x[1]);
  n = calls.length; scrolls.length = 0; await press(link("птахів")); out.birds = [asks(), hash(), texts("p")[0], scrolls.map((x) => x.slice(1)), rows().find((r) => r[2] === "true")[0], live()];
  scrolls.length = 0; n = calls.length; await openFile("notes/birds.md", { anchor: "%D0%B4%D0%B0%D0%BB%D1%96" }); out.same = [asks(), scrolls.length];
  await showPlace(filesFrom(trail.at(-2))); await quiet(); out.back = [texts("p")[0], flv.dir];
  await press(link("вікно")); out.window = [texts("name", box())[0], texts("kicker", box())[0]]; await key("Escape"); out.focus = words(document.activeElement);
""")
    assert got["asked"][0] == "prod/files/text?path=notes/дощ.md" and got["hash"] == "#/agent/lili/files?dir=notes&file=notes/дощ.md"
    assert got["open"] == [["birds.md", got["open"][0][1], "false"], ["дощ.md", got["open"][1][1], "true"]] and got["title"] == "notes/дощ.md"
    assert got["heads"] == ["Дощ", "Думки", "Ще", "Кінець"] == got["toc"] and got["lang"] == "uk"
    assert got["stranger"] is False and got["text"] is True  # a link out of the sandbox is its words alone
    assert got["tags"] is True and got["bold"] is False and len(got["image"]) == 1 and got["image"][0].startswith("blob:")
    assert got["outside"] == [["https://rain.org/a", "_blank", "noopener,noreferrer"]] and got["contents"] == ["Дощ"]
    assert got["birds"] == [["prod/files/text?path=notes/birds.md"], "#/agent/lili/files?dir=notes&file=notes/birds.md", "notes/birds.md", [["Далі", "start"]], "birds.md", 0]
    assert got["same"] == [[], 1] and got["back"] == ["notes/дощ.md", "notes"]
    assert got["window"] == ["window.png", "1 of 1"] and got["focus"] == "вікно"


def test_raw_lines_other_kinds_and_a_picture_of_the_folder(tmp_path):
    got = _her_eval(tmp_path, "files", FILES + """
  await press(row("readme.txt")); out.plain = [texts("no")[0], byClass("tx")[0].textContent, byClass("seg", flv.ui.page).length];
  await openFile("notes/birds.md"); const mode = (raw) => all(flv.ui.page).find((x) => x.dataset && x.dataset.key === `raw-${raw}`);
  mode(true).focus(); mode(true).on.change(); out.raw = [byClass("tx")[0].textContent, document.activeElement === mode(true)]; mode(false).on.change(); out.formatted = byClass("her-md").length;
  n = calls.length; await openEntry({ name: "a.bin", kind: "file", type: "other" }); await quiet(); out.other = [asks(), texts("state-empty")[0]];
  await openFile("art/night.png"); await quiet(); out.picture = texts("state-empty")[0];
  await openFile("notes/none.md"); await quiet(); out.none = texts("state-error")[0];
  const real = api; api = async () => ({ instance: "prod", old: false, error: null, page: { path: "a.md", text: "слово", size: 300000, cut: true, type: "markdown" } });
  await openFile("a.md"); out.cut = texts("fl-cut")[0]; api = real;
  await openDir("art"); await quiet(); await press(row("night.png")); out.night = [texts("kicker", box())[0], texts("name", box())[0]]; await key("ArrowRight"); out.next = texts("name", box())[0];
  await key("Escape"); out.focus = document.activeElement === row("window.png");
""")
    assert got["plain"] == ["1 2", "рядок один\nрядок два", 0] and got["raw"] == ["# Птахи\n\n## Далі\n\nвони летять", True] and got["formatted"] == 1
    assert got["other"][0] == [] and got["other"][1].startswith("This kind of file isn’t shown") and got["picture"].startswith("This kind of file isn’t shown")
    assert "no such file" in got["none"] and got["cut"] == "The file is 293.0 KB: only its first 256 KB are shown."
    assert got["night"] == ["2 of 3", "night.png"] and got["next"] == "window.png" and got["focus"] is True


def test_the_address_opens_the_place_and_an_instance_has_its_own(tmp_path):
    got = _her_eval(tmp_path, "files", """
  setPlace(filesFrom("#/agent/lili/files?dir=notes&file=notes%2Fbirds.md"));
""" + FILES + """
  out.linked = [asks().sort(), rows().length, texts("p")[0], filesQuery("files") === "?dir=notes&file=notes%2Fbirds.md", filesQuery("state")];
  let open; GATE = new Promise((r) => { open = r; });
  const late = openDir("art"), wanted = openDir(""); GATE = null; open(); await Promise.all([late, wanted]); await quiet(); out.late = [flv.dir, crumbs().length, !!row("notes")];
  await showPlace({ dir: "nowhere", file: "" }); await quiet(); out.nowhere = [texts("state-error")[0], page()];
  await openDir("notes"); await openPictures("art/window.png"); await showPlace({ dir: "", file: "" }); await quiet(); out.shut = !!box();
  await openDir("notes"); state.instance = "dev"; await renderFiles(); await quiet(); out.dev = [flv.dir, rdv.path, location.hash, texts("state-empty")[0]];
""")
    assert got["linked"] == [["prod/files/text?path=notes/birds.md", "prod/files?path=notes"], 2, "notes/birds.md", True, ""]
    assert got["late"] == ["", 1, True]
    assert "no such folder" in got["nowhere"][0] and got["nowhere"][1] == "Choose a file to read it here."
    assert got["shut"] is False  # a step of the history closes the open picture
    assert got["dev"] == ["", "", "#/agent/lili/files", "dev’s server doesn’t serve this yet It runs an older release."]


def test_v5_9_review_a_place_belongs_to_the_instance_it_was_opened_on(tmp_path):
    """A link opens its place on the instance chosen now; Back to a step of the other instance opens this one's top folder."""
    js = _whole("applyHash") + _whole("parseHash") + _whole("areaOf") + _whole("navIds") + _whole("go")
    got = _her_eval(tmp_path, "gallery", js + """
  const NAV = { server: [], agent: [{ items: [{ id: "files" }, { id: "gallery" }] }] }, drawn = [], viewDef = (id) => ({ id }); state.agents = [{ id: "lili" }]; state.instance = "dev";
  const savePrefs = () => {}, incidentQuery = () => "", alertQuery = () => "", renderFrame = () => {}, renderView = () => drawn.push(state.view === "files" ? renderFiles() : 0);
  const $ = (sel) => (sel === "#scroll" ? {} : SECTION), asks = () => calls.slice(n).map((c) => c[1]).filter((c) => !c.includes("images"));
  let n = 0;
  const arrive = async (hash, on) => { location.hash = hash; history.state = on ? { on } : null; n = calls.length; applyHash(); await quiet(); return [asks(), location.hash, history.state && history.state.on]; };
  flv.instance = "prod"; flv.dir = "notes"; rdv.path = "notes/birds.md";  // Files was open on prod, then Gallery and D
  out.link = await arrive("#/agent/lili/files?dir=art");
  out.within = await arrive("#/agent/lili/files?dir=notes", "prod");
  state.view = "gallery"; out.back = await arrive("#/agent/lili/files?dir=notes&file=notes%2Fbirds.md", "prod");
  state.view = "gallery"; out.own = await arrive("#/agent/lili/files?dir=notes", "dev");
""")
    assert got["link"] == [["dev/files?path=art"], "#/agent/lili/files?dir=art", "dev"]
    assert got["within"] == [["dev/files?path="], "#/agent/lili/files", "dev"] == got["back"]
    assert got["own"] == [["dev/files?path=notes"], "#/agent/lili/files?dir=notes", "dev"]


def test_v5_9_review_a_row_pressed_while_the_next_folder_loads_is_the_listed_ones(tmp_path):
    got = _her_eval(tmp_path, "files", FILES + """
  const held = async (f) => { let open; GATE = new Promise((r) => { open = r; }); f(); out.mid = [byClass("fl-row").map((r) => r.dataset.key), flv.ui.rows.attrs["aria-busy"]]; GATE = null; open(); await quiet(); };
  n = calls.length; const twice = row("notes"); await held(() => { twice.on.click(); twice.on.click(); }); out.twice = [asks(), hash(), rows().length, texts("state-error").length, trail.length];
  await openDir(""); n = calls.length; const dir = row("notes"), file = row("readme.txt"); await held(() => { dir.on.click(); file.on.click(); });
  out.file = [asks(), texts("p")[0], out.mid[0].every((k) => !k.startsWith("notes/")), out.mid[1], byClass("fl-row").map((r) => r.dataset.key)];
  await openDir("notes"); await openFile("notes/birds.md"); const mode = (raw) => all(flv.ui.page).find((x) => x.dataset && x.dataset.key === `raw-${raw}`);
  await held(() => { openFile("notes/дощ.md"); mode(true).on.change(); out.loading = [texts("p")[0], byClass("her-md").length, flv.ui.page.attrs["aria-busy"]]; }); out.raw = [texts("p")[0], byClass("tx")[0].textContent.startsWith("# Дощ")];
""")
    assert got["twice"] == [["prod/files?path=notes", "prod/files?path=notes"], "#/agent/lili/files?dir=notes", 2, 0, 2]
    assert sorted(got["file"][0]) == ["prod/files/text?path=readme.txt", "prod/files?path=notes"] and got["file"][1] == "readme.txt"
    assert got["file"][2:] == [True, "true", ["notes/birds.md", "notes/дощ.md"]]
    assert got["loading"] == ["notes/birds.md", 1, "true"] and got["raw"] == ["notes/дощ.md", True]  # never one text under the other's name


def test_v5_9_review_the_focus_stays_where_the_owner_is(tmp_path):
    got = _her_eval(tmp_path, "files", FILES + """
  await press(row("notes")); out.folder = document.activeElement === row("birds.md");
  await press(crumb("")); await press(row("art")); await openFile("notes/дощ.md"); await quiet(); const from = link("вікно");
  await press(from); await key("Escape"); out.link = document.activeElement === from;
""")
    assert got == {"folder": True, "link": True}
    got = _her_eval(tmp_path, "journal", JOURNAL + """
  const step = (k) => all().find((x) => x.dataset.key === k); await press(step("older")); await press(step("older"));
  out.first = [title(), "disabled" in step("older").attrs, document.activeElement === pickDay("2026-10-31")];
""")
    assert got["first"][1:] == [True, True]
    got = _her_eval(tmp_path, "thoughts", "LIMIT = 4;" + THOUGHTS + """
  await press(button("Load earlier")); out.end = [!!button("Load earlier"), document.activeElement === thv.ui.pane];
""")
    assert got["end"] == [False, True]
    got = _her_eval(tmp_path, "gallery", "LIMIT = 2;" + GALLERY + """
  await press(button("Load earlier")); out.end = [!!button("Load earlier"), document.activeElement === tile("june.png")];
""")
    assert got["end"] == [False, True]


# --- v5.10 LUMI-389: the window's actions in the Files view -------------------------------------------------------------


ACTIONS = FILES + """
  const item = (name) => byClass("fl-item").find((i) => i.row && i.row.attrs.title === name), acts = (name) => byClass("fl-acts", item(name))[0].children.map((b) => b.attrs["aria-label"]);
  const act = (name, label) => press(byClass("fl-acts", item(name))[0].children.find((b) => b.attrs.title === label)), names = () => fileRows().map((r) => r.attrs.title);
  const field = () => byClass("fl-name")[0] && all(byClass("fl-name")[0]).find((x) => x.tag === "input"), focused = () => (document.activeElement ? document.activeElement.dataset.key : null);
  const type = async (value, k = "Enter") => { const i = field(); if (value !== null) i.value = value; const ev = { key: k, target: i, preventDefault() {}, stopPropagation() { ev.held = true; } }; i.on.keydown(ev); await quiet(); return ev.held; };
  const file = (name, text) => Object.assign(new Blob([text]), { name }), send = async (...files) => { flv.ui.chosen.files = files; flv.ui.chosen.on.change(); await quiet(); };
  const held = async (f, meanwhile = async () => {}) => { let open; GATE = new Promise((r) => { open = r; }); const going = f(); await wait(); await meanwhile(); GATE = null; open(); await going; await quiet(); };
"""
NAME = """дощ #1 100% "так" & 'ні'.md"""


def test_v5_10_files_are_uploaded_one_by_one_into_the_open_folder(tmp_path):
    import json

    got = _her_eval(tmp_path, "files", ACTIONS + f"""
  const NAME = {json.dumps(NAME)};
""" + """
  const up = flv.ui.upload; out.button = [words(up), up.attrs.title, up.hidden]; up.on.click();
  await press(row("notes")); n = calls.length; await send(file(NAME, "її")); out.one = [asks(), names().includes(NAME), focused(), toasts.pop(), flv.ui.chosen.value];
  n = calls.length; await send(file(NAME, "ще"), file("a.exe", "\u0000MZ"), Object.defineProperty(file("big.png", "x"), "size", { value: 11 * 1024 * 1024 }), file("b.txt", "b"));
  out.many = [asks(), names(), toasts.pop(), focused()];
  let label = ""; n = calls.length; await held(() => send(file("c.md", "c"), file("d.md", "d")), async () => { label = [words(up), up.disabled]; flv.ui.chosen.files = [file("late.md", "x")]; flv.ui.chosen.on.change(); });
  out.busy = [label, words(up), up.disabled, asks().filter((c) => c.includes("upload")).length, toasts.pop()];
  await press(flv.ui.trash); out.trash = up.hidden; await showPlace({ dir: "nowhere", file: "" }); await quiet(); out.nowhere = up.hidden;
""")
    twin = NAME.replace(".md", " (2).md")
    assert got["button"] == ["Upload", "Upload into top folder on prod", False]
    assert got["one"] == [[f"prod/files/upload?path=notes&name={NAME}", "prod/files?path=notes"], True, f"notes/{NAME}", [f"Uploaded {NAME}.", "ok", False], ""]
    asked, names, said, focus = got["many"]
    assert [a for a in asked if "big.png" in a] == [] and len(asked) == 4 and asked[-1] == "prod/files?path=notes"  # too large: never sent
    assert {NAME, twin, "b.txt"} <= set(names) and "a.exe" not in names and focus == f"notes/{twin}"
    assert said == [f"Uploaded 2 files: {twin}, b.txt.\na.exe: not a picture or a text file: 'a.exe'\n"
                    "big.png: larger than 10 MB, the largest file she takes", "bad", True]  # it stays until it is dismissed
    assert got["busy"] == [["Uploading 1 of 2…", True], "Upload", False, 2, ["Uploaded 2 files: c.md, d.md.", "ok", False]]
    assert got["trash"] is True and got["nowhere"] is True


def test_v5_10_a_file_is_renamed_in_its_row(tmp_path):
    import json

    got = _her_eval(tmp_path, "files", ACTIONS + f"""
  const NAME = {json.dumps(NAME)};
""" + """
  out.offered = [acts("notes"), acts("readme.txt"), acts(".trash")];
  await openDir("notes"); await openFile("notes/birds.md"); await act("birds.md", "Rename"); out.field = [field().value, field().selected, field().attrs["aria-label"], document.activeElement === field(), !!item("birds.md")];
  out.esc = [await type("x.md", "Escape"), !!field(), names(), focused()];
  n = calls.length; await act("birds.md", "Rename"); await type(null); out.same = [asks(), !!field(), focused()];
  await act("birds.md", "Rename"); await type("дощ.md"); out.taken = [texts("fl-bad")[0], field().value, document.activeElement === field(), toasts.length];
  await type("a/b"); out.slash = texts("fl-bad")[0];
  n = calls.length; const before = flv.ui.page; flv.ui.page.scrollTop = 40; await type(NAME); out.done = [calls.slice(n).map((c) => [c[1], c[2] || null]), !!field(), names(), focused(), toasts.pop()];
  out.open = [rdv.path, texts("p")[0], hash(), trail.length, flv.ui.page.scrollTop, rows().find((r) => r[2] === "true")[0]];
  await openDir(""); await act("notes", "Rename"); out.folder = field().selected; await type("нотатки"); out.follows = [rdv.path, hash(), texts("p")[0], names().includes("нотатки")];
  await act("readme.txt", "Rename"); await openDir("art"); out.left = [!!field(), flv.naming];
  LOST = true; await openDir(""); await act("readme.txt", "Rename"); await type("lost.txt"); LOST = false; out.lost = [toasts.pop(), !!field(), names().includes("lost.txt")];
""")
    assert got["offered"] == [["Rename: notes", "Move to trash: notes"], ["Rename: readme.txt", "Move to trash: readme.txt"], []]
    assert got["field"] == ["birds.md", [0, 5], "New name of birds.md", True, False]
    assert got["esc"] == [True, False, ["birds.md", "дощ.md"], "notes/birds.md"]
    assert got["same"] == [[], False, "notes/birds.md"]
    assert got["taken"] == ["'notes/дощ.md' already exists", "дощ.md", True, 0] and "one segment" in got["slash"]
    asked, field, names, focus, said = got["done"]
    assert asked[0] == ["prod/files/rename", {"path": "notes/birds.md", "name": NAME}] and len(asked) == 3
    assert field is False and NAME in names and focus == f"notes/{NAME}" and said == [f"Renamed to {NAME}.", "ok", False]
    assert got["open"][:2] == [f"notes/{NAME}", f"notes/{NAME}"] and got["open"][3:] == [3, 40, NAME]
    assert "birds" not in got["open"][2]  # the address follows, without a step of its own
    assert got["folder"] == [0, 5] and got["follows"][0] == f"нотатки/{NAME}" == got["follows"][2] and got["follows"][3] is True
    assert got["left"] == [False, None]
    assert "prod didn't answer" in got["lost"][0][0] and got["lost"][1:] == [False, True]  # the list says what became of it


def test_v5_10_the_trash_asks_first_and_gives_back(tmp_path):
    got = _her_eval(tmp_path, "files", ACTIONS + """
  await openDir("notes"); await openFile("notes/birds.md"); n = calls.length;
  CONFIRM = null; await act("birds.md", "Move to trash"); out.no = [asks(), dialogs.pop(), focused()]; CONFIRM = "prod";
  await act("birds.md", "Move to trash"); out.moved = [calls.slice(n).map((c) => [c[1], c[2] || null]), names(), focused(), toasts.pop(), rdv.path, page(), hash()];
  await openDir(""); await press(flv.ui.trash); const day = names().find((x) => x !== "2026-11-09"); out.days = acts(day);
  await press(row(day)); out.offered = acts("birds.md"); dialogs.length = 0; await act("birds.md", "Restore"); out.back = [[...dialogs], toasts.pop(), names(), focused()];
  await openDir("notes"); out.home = names();
  await openDir(""); await openFile("notes/дощ.md"); await act("notes", "Move to trash"); out.folder = [rdv.path, names().includes("notes")];
  await openDir(`.trash/${day}/notes`); out.inside = acts("дощ.md");
  await openDir(`.trash/${day}`); await openFile(`.trash/${day}/notes/дощ.md`); await act("notes", "Restore"); out.follows = [rdv.path, texts("p")[0], names().length];
  await openDir("notes"); await act("birds.md", "Move to trash"); await openDir(`.trash/${day}`); await openDir("notes"); await send(file("birds.md", "new")); await openDir(`.trash/${day}`); toasts.length = 0;
  await act("birds.md", "Restore"); out.taken = [toasts.pop(), names(), focused()];
""")
    day = "2026-11-10"
    asked, dialog, focus = got["no"]
    assert asked == [] and focus == "trash-notes/birds.md"
    assert dialog == ["prod", "Move notes/birds.md to the trash?", "It goes to .trash/ in her sandbox and can be restored from there.", "Move to trash", False]
    asked, names, focus, said, opened, page, address = got["moved"]
    assert asked == [["prod/files/trash", {"path": "notes/birds.md"}], ["prod/files?path=notes", None]]
    assert names == ["дощ.md"] and focus == "notes/дощ.md" and said == ["Moved birds.md to the trash.", "ok", False]
    assert (opened, page, address) == ("", "Choose a file to read it here.", "#/agent/lili/files?dir=notes")
    assert got["days"] == [] and got["offered"] == ["Restore: birds.md"] and got["inside"] == []
    dialogs, said, names, focus = got["back"]
    assert dialogs == [["prod", f"Restore .trash/{day}/birds.md?", "It goes back to the folder it came from.", "Restore", False]]
    assert said == ["Restored to notes/birds.md.", "ok", False] and names == [] and focus == f"crumb-.trash/{day}"
    assert got["home"] == ["birds.md", "дощ.md"] and got["folder"] == ["", False]
    assert got["follows"] == ["notes/дощ.md", "notes/дощ.md", 0]
    assert got["taken"] == [["birds.md: 'notes/birds.md' is taken", "bad", False], ["birds.md"], f".trash/{day}/birds.md"]


def test_v5_10_an_action_belongs_to_the_instance_and_the_folder_it_was_asked_on(tmp_path):
    got = _her_eval(tmp_path, "files", ACTIONS + """
  const away = async () => { state.instance = "dev"; await Promise.race([renderFiles(), wait()]); }, home = async () => { state.instance = "prod"; await renderFiles(); await quiet(); };
  await openDir("notes"); n = calls.length; await held(() => act("birds.md", "Move to trash"), away); out.trash = [toasts.pop(), asks(), texts("state-empty")[0]]; await home();
  await openDir("notes"); await act("дощ.md", "Rename"); field().value = "злива.md"; await held(() => type(null), away); out.rename = [toasts.pop(), flv.dir, rdv.path]; await home();
  await openDir("notes"); await act("злива.md", "Rename"); await held(() => type("plan/x"), away); out.refused = toasts.pop(); await home();
  n = calls.length; await held(() => send(file("u.md", "u")), away); out.upload = [toasts.pop(), asks().filter((c) => c.startsWith("dev/files/"))]; await home();
  await openDir("notes"); n = calls.length; await held(() => act("злива.md", "Move to trash"), async () => { openDir("art"); }); out.folder = [flv.dir, names(), asks().at(-1)];
  await openDir("notes"); n = calls.length; const twice = item("злива.md"); out.gone = !!twice;
  await openDir(""); n = calls.length; const b = byClass("fl-acts", item("readme.txt"))[0].children[1]; dialogs.length = 0; await held(async () => { b.on.click(); b.on.click(); }); out.once = [dialogs.length, asks().filter((c) => c.includes("trash")).length];
""")
    said, asked, dev = got["trash"]
    assert said == ["prod · Moved birds.md to the trash.", "ok", False] and dev.startswith("dev’s server doesn’t serve this yet")
    assert [a for a in asked if a.startswith("prod/")] == ["prod/files/trash"]  # nothing of prod is read again under dev
    assert got["rename"] == [["prod · Renamed to злива.md.", "ok", False], "", ""]
    assert got["refused"][0].startswith("prod · злива.md: ") and got["refused"][1] == "bad"
    assert got["upload"] == [["prod · Uploaded u.md.", "ok", False], []]
    assert got["folder"][0] == "art" and got["folder"][2] == "prod/files?path=art" and got["gone"] is False
    assert got["once"] == [1, 1]


def test_v5_10_a_file_is_saved_whatever_its_kind(tmp_path):
    got = _her_eval(tmp_path, "files", ACTIONS + """
  const get = () => button("Download", flv.ui.page); out.none = !!get();
  await openFile("notes/дощ.md"); n = calls.length; await press(get()); out.note = [asks(), saved.pop(), toasts.pop(), get().disabled];
  await openEntry({ name: "a.bin", kind: "file", type: "other" }); await quiet(); out.other = !!get(); await press(get()); out.missing = [saved.length, toasts.pop()];
  await openFile("notes/none.md"); await quiet(); out.error = !!get();
  await openFile("readme.txt"); n = calls.length; const b = get(); await held(async () => { b.on.click(); b.on.click(); }); out.once = [asks().length, saved.length];
""")
    assert got["none"] is False and got["error"] is False and got["other"] is True
    assert got["note"][0] == ["prod/files/download?path=notes/дощ.md"] and got["note"][1][0] == "дощ.md" and got["note"][1][1] > 20
    assert got["note"][2:] == [["Downloaded дощ.md.", "ok", False], False]
    assert got["missing"] == [0, ["a.bin: no such file: 'a.bin'", "bad", False]] and got["once"] == [1, 1]


# --- v5.10 LUMI-390: the window's actions on an open picture --------------------------------------------------------------


PICTURE = GALLERY + """
  const does = () => byClass("lb-acts", box())[0].children.filter((b) => b.tag === "button").map(words), act = (label) => press(button(label, box()));
  const field = () => all(box()).find((x) => x.tag === "input"), focused = () => document.activeElement.attrs["aria-label"] || document.activeElement.dataset.key || words(document.activeElement);
  const type = async (value, k = "Enter") => { const i = field(); if (value !== null) i.value = value; i.on.keydown({ key: k, target: i, preventDefault() {}, stopPropagation() {} }); await quiet(); };
  const bar = () => [gav.ui.tabs.map((x) => words(x.n)), words(gav.ui.sum)], posts = () => calls.filter((c) => c[0] === "POST").map((c) => c.slice(1)), names = () => tiles().map((x) => x[0]);
"""


def test_v5_10_an_open_picture_is_renamed_in_its_place(tmp_path):
    got = _her_eval(tmp_path, "gallery", PICTURE + """
  const night = tile("night.png"); gav.ui.pane.scrollTop = 33; await press(tile("window.png")); out.does = does();
  await act("Rename"); out.field = [field().value, field().selected, focused(), name()];
  const inField = { target: field() }; out.keys = [await key("ArrowRight", inField), await key("Escape", inField), !!box(), !!field()];  // they are the field's
  await type(null, "Escape"); out.esc = [!!box(), name(), focused()];
  await act("Rename"); await type("night.png"); out.taken = [texts("fl-bad", box())[0], field().value, focused(), toasts.length];
  const asked = raws().length, listed = lists().length; await type("вікно #1.png");
  out.done = [name(), texts("path", box())[0], place(), focused(), facts().model, facts()["sent to Telegram"].slice(0, 10), toasts.pop(), raws().length - asked, lists().length - listed];
  out.grid = [names(), tile("night.png") === night, gav.ui.pane.scrollTop, bar(), tile("вікно #1.png").attrs.title];
  await act("Rename"); await key("ArrowRight"); out.stepped = [name(), !!field()]; await key("ArrowLeft"); await act("Download"); out.saved = [saved.pop()[0], toasts.pop()];
  await key("Escape"); out.focus = document.activeElement === tile("вікно #1.png");
  await renderGallery(); await quiet(); await press(tile("вікно #1.png")); out.again = [facts().model, names()];
""")
    assert got["does"] == ["Download", "Rename", "Move to trash"]
    assert got["field"] == ["window.png", [0, 6], "New name of window.png", None]
    assert got["keys"] == [False, False, True, True] and got["esc"] == [True, "window.png", "lb-rename"]
    assert got["taken"] == ["'art/night.png' already exists", "night.png", "New name of window.png", 0]
    assert got["done"] == ["вікно #1.png", "art/вікно #1.png", "1 of 3", "lb-rename", "gemini-2.5-flash-image", "2026-11-10",
                           ["Renamed to вікно #1.png.", "ok", False], 0, 0]  # nothing is loaded again
    names, kept, scroll, (tabs, total), title = got["grid"]
    assert names == ["вікно #1.png", "night.png", "june.png"] and kept is True and scroll == 33 and title == "art/вікно #1.png"
    assert tabs == ["· 3", "· 1"] and total.startswith("3 pictures")
    assert got["stepped"] == ["night.png", False] and got["saved"] == ["вікно #1.png", ["Downloaded вікно #1.png.", "ok", False]]
    assert got["focus"] is True and got["again"] == ["gemini-2.5-flash-image", names]


def test_v5_10_an_open_picture_goes_to_the_trash_and_back(tmp_path):
    got = _her_eval(tmp_path, "gallery", PICTURE + """
  await press(tile("night.png")); CONFIRM = null; await act("Move to trash"); out.no = [dialogs.pop(), posts(), name(), focused()]; CONFIRM = "prod";
  await act("Move to trash"); out.next = [name(), place(), focused(), toasts.pop(), names(), bar(), APP.inert];
  await act("Move to trash"); out.before = [name(), place(), all(box()).find((n) => n.attrs["aria-label"] === "Next picture").disabled];
  await act("Move to trash"); out.last = [!!box(), APP.inert, texts("state-empty")[0], bar()[0], posts().length];
  gav.ui.tabs[1].input.on.change(); await quiet(); out.trash = names(); await press(tile("lost.png")); out.does = does();
  await act("Restore from trash"); out.first = [toasts.pop(), name(), dialogs.pop().slice(1, 4)];
  await press(byClass("btn-icon", box())[2]); await press(tile("window.png")); const at = place(); await act("Restore from trash"); out.back = [toasts.pop(), names(), !!box(), bar()[0], at];
  await key("Escape"); gav.ui.tabs[0].input.on.change(); await quiet(); out.home = names();
""")
    dialog, posts, name, focus = got["no"]
    assert dialog == ["prod", "Move art/night.png to the trash?", "It goes to .trash/ in her sandbox and can be restored from there.", "Move to trash", False]
    assert (posts, name, focus) == ([], "night.png", "lb-trash")
    name, place, focus, said, names, (tabs, total), inert = got["next"]
    assert (name, place, focus, inert) == ("june.png", "2 of 2", "Close", True) and said == ["Moved night.png to the trash.", "ok", False]
    assert names == ["window.png", "june.png"] and tabs == ["· 2", "· 2"] and total.startswith("2 pictures")
    assert got["before"] == ["window.png", "1 of 1", True]  # no next one: the one before
    assert got["last"] == [False, False, "No pictures yet She has kept no picture on prod so far.", ["· 0", "· 4"], 3]
    assert sorted(got["trash"]) == ["june.png", "lost.png", "night.png", "window.png"] and got["does"] == ["Restore from trash", "Download"]
    assert got["first"] == [["Restored to art/lost.png.", "ok", False], "window.png", ["Restore .trash/2026-11-09/lost.png?", "It goes back to the folder it came from.", "Restore"]]
    assert got["back"] == [["Restored to art/window.png.", "ok", False], ["june.png", "night.png"], True, ["· 2", "· 2"], "3 of 3"]
    assert got["home"] == ["window.png", "lost.png"]


def test_v5_10_the_next_page_opens_when_the_listed_pictures_are_gone(tmp_path):
    got = _her_eval(tmp_path, "gallery", "LIMIT = 1;" + PICTURE + """
  await press(tile("window.png")); await act("Move to trash"); out.first = [name(), place(), names(), bar()[0]];
  LOST = true; await act("Move to trash"); LOST = false; out.lost = [toasts.pop(), names(), name()];
  await act("Rename"); await type("вона.png"); out.refused = [texts("fl-bad", box())[0], names()]; await type(null, "Escape"); await key("ArrowRight"); out.end = name();
  await key("Escape"); await press(tile("june.png")); LOST = true; await act("Rename"); await type("червень.png"); LOST = false; out.again = [toasts.pop()[1], names(), name()];
  calls.length = 0; await act("Rename"); await type("липень.png"); out.gone = [texts("fl-bad", box())[0], lists().length];
""")
    assert got["first"] == ["night.png", "1 of 2", ["night.png"], ["· 2", "· 2"]]
    assert got["lost"] == [["night.png: prod didn't answer — look at the list before trying again", "bad", False], ["june.png"], "night.png"]
    assert got["refused"] == ["no such file or folder: 'art/night.png'", ["june.png"]] and got["end"] == "night.png"  # opened from the old list
    assert got["again"] == ["bad", ["червень.png"], "june.png"] and got["gone"] == ["no such file or folder: 'art/june.png'", 0]


def test_v5_10_the_grid_follows_an_action_asked_after_it_was_read_anew(tmp_path):
    got = _her_eval(tmp_path, "gallery", PICTURE + """
  await press(tile("window.png")); LOST = true; await act("Rename"); await type("перша.png"); LOST = false; out.lost = names();
  await key("ArrowRight"); await act("Rename"); await type("друга.png"); out.renamed = [name(), names()];
  await key("ArrowRight"); await act("Move to trash"); out.moved = [name(), names(), bar()[0]];
""")
    assert got["lost"] == ["перша.png", "night.png", "june.png"]
    assert got["renamed"] == ["друга.png", ["перша.png", "друга.png", "june.png"]]
    assert got["moved"] == ["друга.png", ["перша.png", "друга.png"], ["· 2", "· 2"]]


def test_v5_10_a_picture_opened_from_files_has_the_same_actions(tmp_path):
    got = _her_eval(tmp_path, "files", ACTIONS + """
  const name = () => texts("name", box())[0], does = () => byClass("lb-acts", box())[0].children.filter((b) => b.tag === "button").map(words), press2 = (label) => press(button(label, box()));
  await openDir("art"); await press(row("night.png")); out.does = does(); await press2("Rename"); const i = all(box()).find((x) => x.tag === "input"); i.value = "ніч.png"; i.on.keydown({ key: "Enter", target: i, preventDefault() {}, stopPropagation() {} }); await quiet();
  out.renamed = [name(), names().includes("ніч.png"), toasts.pop()]; await key("Escape"); out.focus = focused();
  await press(row("ніч.png")); await press2("Move to trash"); out.moved = [name(), texts("kicker", box())[0], names()]; await key("Escape");
  await openDir(""); await act("art", "Move to trash"); await press(flv.ui.trash); const day = names().find((x) => x !== "2026-11-09"); await openDir(`.trash/${day}/art`); await press(row("june.png")); out.inside = [does(), texts("note", box())]; await key("Escape");
  await openDir(`.trash/${day}`); await press(row("ніч.png")); await press2("Restore from trash"); out.gone = [toasts.pop(), !!box()];
""")
    assert got["does"] == ["Download", "Rename", "Move to trash"] and got["renamed"] == ["ніч.png", True, ["Renamed to ніч.png.", "ok", False]]
    assert got["focus"] == "art/ніч.png"
    assert got["moved"] == ["window.png", "2 of 2", ["june.png", "window.png"]]
    does, notes = got["inside"]
    assert does == ["Download"] and "It was moved with its folder art/ and comes back with it: restore the folder in Files." in notes
    assert got["gone"] == [["ніч.png: its folder is gone: 'art'", "bad", False], True]


def test_v5_10_review_a_question_over_an_open_picture_goes_with_it(tmp_path):
    got = _her_eval(tmp_path, "gallery", PICTURE + _whole("confirmDialog").replace("function confirmDialog", "function realDialog") + """
  let said = "none yet"; const ask = () => { realDialog({ instance: "prod", title: "Move it?", action: "Move to trash", typed: false }).then((v) => { said = v; }); }, page = () => [said, APP.inert, DIALOGS.children.length, dialogOpen, !!dialogClose];
  await press(tile("window.png")); ask(); await quiet(); out.asked = page();
  await key("Escape"); out.no = [...page(), !!box()]; said = "none yet";
  ask(); leavePictures("files"); await quiet(); out.left = page();
""")
    assert got["asked"] == ["none yet", True, 2, True, True]
    assert got["no"] == [None, True, 1, True, True, True]  # Cancel: the picture holds the page again
    assert got["left"] == [None, False, 0, False, False]  # Back: the question is a Cancel, the page is free


def test_v5_9_review_a_large_picture_keeps_the_list_it_was_opened_from(tmp_path):
    got = _her_eval(tmp_path, "gallery", GALLERY + """
  const nextOne = () => all(box()).find((n) => n.attrs["aria-label"] === "Next picture");
  let open; GATE = new Promise((r) => { open = r; });
  gav.ui.tabs[1].input.on.change(); const old = tile("night.png"); old.on.click(); GATE = null; open(); await quiet();  // the trash came under it
  out.under = [name(), place(), tiles().map((x) => x[0])]; await key("ArrowRight"); out.right = [name(), nextOne().disabled]; await key("Escape"); out.shut = [!!box(), APP.inert];
  gav.ui.tabs[0].input.on.change(); await quiet(); await press(tile("june.png")); const asked = raws().length;
  out.last = nextOne().disabled; await key("ArrowRight"); out.again = [raws().length - asked, name()];
""")
    assert got["under"] == ["night.png", "2 of 3", ["lost.png"]] and got["right"] == ["june.png", True] and got["shut"] == [False, False]
    assert got["last"] is True and got["again"] == [0, "june.png"]  # the last one: nothing is asked again
    got = _her_eval(tmp_path, "gallery", "LIMIT = 1;" + GALLERY + """
  const real = api, nextOne = () => all(box()).find((n) => n.attrs["aria-label"] === "Next picture"); await press(tile("window.png")); const asked = raws().length;
  api = async () => { throw new Error("busy"); }; await key("ArrowRight"); api = real; out.failed = [name(), nextOne().disabled || false, raws().length - asked, toasts];
  await key("ArrowRight"); out.then = [name(), place()];
""")
    assert got["failed"] == ["window.png", False, 0, [["busy", "bad"]]] and got["then"] == ["night.png", "2 of 3"]


def test_v5_9_review_an_older_servers_answers_say_nothing_false(tmp_path):
    """v5.8's server serves the routes without v5.9's fields: no wrong date, no wrong "no mood", no wrong "she thought nothing"."""
    got = _her_eval(tmp_path, "gallery", """
  const real = api; api = async (p) => { const d = await real(p); if (p.includes("trash=true")) return { ...d, old: true, page: null };
    delete d.page.bytes; delete d.page.recorded_from; d.page.items = d.page.items.map(({ ts, made, sent, recorded, ...x }) => x); return d; };
""" + GALLERY + """
  out.tiles = tiles().map((x) => x[1]); out.sum = words(gav.ui.sum); out.tabs = gav.ui.tabs.map((x) => words(x.n));
  await press(tile("window.png")); out.facts = [Object.keys(facts()), notes()]; await key("Escape"); gav.ui.tabs[1].input.on.change(); await quiet(); out.trash = [texts("state-empty")[0], tiles().length];
""")
    assert all(re.match(r"2026-\d\d-\d\d \d\d:\d\d$", x) for x in got["tiles"]) and got["sum"] == "3 pictures" and got["tabs"] == ["· 3", ""]
    assert got["facts"] == [["size", "pixels", "modified"], []] and got["trash"] == ["prod’s server doesn’t serve this yet It runs an older release.", 0]
    got = _her_eval(tmp_path, "journal", """
  const real = api; api = async (p) => { const d = await real(p); if (d.page && d.page.days) d.page.days = d.page.days.map(({ mood, ...x }) => x); return d; };
""" + JOURNAL + "out.moods = texts('m');")
    assert got["moods"][0] == "" and "no mood in the stamp" not in got["moods"]
    got = _her_eval(tmp_path, "thoughts", """
  const real = api; api = async (p) => { const d = await real(p); if (d.page) delete d.page.kind_counts; return d; };
""" + THOUGHTS + "await pick(thv.ui.date, '2026-11-01'); out.before = [texts('state-empty').length, texts('tk-none')[0]];")
    assert got["before"] == [0, "Nothing up to 2026-11-01 Latest"]


def test_the_address_of_a_file_is_applied_and_kept():
    from tests.unit.test_admin_static import _whole as whole

    assert "filesQuery(def.id)" in whole("go")
    assert "leavePictures(\"\");" in whole("logout")  # v5.9 review: a sign-out gives her pictures back
    assert "setPlace(placeAsked())" in whole("enterApp")
    assert "leavePictures(def.id);" in whole("renderView")


def test_the_views_are_in_the_rail_and_every_icon_exists():
    js, html = _js(), (STATIC / "index.html").read_text(encoding="utf-8")
    nav, icons = js[js.index("const NAV = {"):js.index("const BODY")], (STATIC / "icons.js").read_text(encoding="utf-8")
    her = nav[nav.index("nav.groups.her"):nav.index("nav.groups.memory")]
    names = re.findall(r'id: "(\w+)", label: "nav\.views\.\w+", icon: "([a-z-]+)", section: "(\w+)" }', her)
    assert [n[0] for n in names] == ["state", "history", "thoughts", "gallery", "journal", "files"]
    kinds = js[js.index("const THOUGHT_ICONS = {"):js.index("};", js.index("const THOUGHT_ICONS = {"))]
    for name in {n[1] for n in names} | set(re.findall(r': "([a-z-]+)"', kinds)):
        assert f'"{name}": "M' in icons, name
    for _, _, section in names:
        assert f'<section id="{section}" class="view" hidden></section>' in html
