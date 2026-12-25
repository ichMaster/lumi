"""v5.9 LUMI-384 — the panel's views of what she thinks and writes, in node over the real panel and a real server app: what
the page asks, what it draws, that her text stays text."""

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
    """The memory views' harness with the reader, the helpers of the other views and a window whose ``open`` is noted."""
    sizes = "".join(m.group(0) + "\n" for m in re.finditer(r"^const (kb|sizeOf) = .*$", _js(), re.M))
    extra = ("const opened = [], window = { open: (...a) => opened.push(a) };\n" + READER.read_text(encoding="utf-8") + sizes
             + _whole("rhythm") + """
const press = async (n) => { n.focus(); n.on.click({ target: n }); await quiet(); };
const pick = async (input, value) => { input.value = value; input.on.change({ target: input }); await quiet(); };
""")
    return _memory_eval(tmp_path, view, body, extra)[0]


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


def test_the_views_are_in_the_rail_and_every_icon_exists():
    js, html = _js(), (STATIC / "index.html").read_text(encoding="utf-8")
    nav, icons = js[js.index("const NAV = {"):js.index("const BODY")], (STATIC / "icons.js").read_text(encoding="utf-8")
    her = nav[nav.index("nav.groups.her"):nav.index("nav.groups.memory")]
    names = re.findall(r'id: "(\w+)", label: "nav\.views\.\w+", icon: "([a-z-]+)", section: "(\w+)" }', her)
    assert [n[0] for n in names] == ["state", "history", "thoughts", "journal"]
    kinds = js[js.index("const THOUGHT_ICONS = {"):js.index("};", js.index("const THOUGHT_ICONS = {"))]
    for name in {n[1] for n in names} | set(re.findall(r': "([a-z-]+)"', kinds)):
        assert f'"{name}": "M' in icons, name
    for _, _, section in names:
        assert f'<section id="{section}" class="view" hidden></section>' in html
