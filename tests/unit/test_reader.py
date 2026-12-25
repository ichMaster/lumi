"""v5.9 LUMI-382 — ``desktop/ui/reader.js``: her markdown → page nodes, one file for the window and the admin panel.

The module runs in node over a page of plain objects, with a host that writes down what was asked of it; the window's own
host (``readerHost`` in its ``app.js``) goes through the same cases."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests._admin_world import build_world
from tests.unit.test_admin_static import FAKE_DOM, _node_eval

ROOT = Path(__file__).resolve().parents[2]
READER = ROOT / "desktop" / "ui" / "reader.js"

PANEL = """
const host = (plain) => ({ plain, open: (...a) => asked.push(["open", ...a]), jump: (slug) => asked.push(["jump", slug]),
  picture: (path) => { asked.push(["picture", path]); return path.includes("gone") ? Promise.reject(new Error("404")) : Promise.resolve("blob:" + path); },
  external: (href) => asked.push(["external", href]), words: { external: "outside", open: "Open", openFile: (path) => `Open ${path}` } });
"""


def _window() -> str:
    js = (ROOT / "desktop" / "ui" / "app.js").read_text(encoding="utf-8")
    start = js.index("function readerHost(")
    return """
const ctx = { host: "place", state: {} };
const t = (key, v) => ({ "reader.external": "outside", "actions.open": "Open", "reader.open_file": `Open ${v && v.path}` })[key];
const openTarget = (c, ...a) => { if (c === ctx) asked.push(["open", ...a]); }, scrollToSlug = (c, slug) => asked.push(["jump", slug]);
const openExternal = (href) => asked.push(["external", href]);
const pictureURL = (place, path) => { asked.push(["picture", path]); return path.includes("gone") ? Promise.reject(new Error("404")) : Promise.resolve("blob:" + path); };
""" + js[start:js.index("\n}\n", start) + 2] + "\nconst host = (plain) => readerHost(ctx, plain);\n"


def _read(host: str, body: str):
    return _node_eval(FAKE_DOM + "const asked = [], out = {};\n" + READER.read_text(encoding="utf-8")
                      + host + """
Object.defineProperty(N.prototype, "classList", { get() { return { add: (c) => { this.className += ` ${c}`; } }; } });
const tree = (n) => (n instanceof T ? n.text : [n.className ? `${n.tag}.${n.className}` : n.tag, ...n.children.map(tree)]);
const read = (src, base = "notes", plain = false) => readerBlocks(host(plain), src, base).blocks.map(tree);
const press = (src, base = "notes") => { const at = asked.length; for (const b of readerBlocks(host(false), src, base).blocks) for (const n of b.all()) if (n.tag === "button") n.on.click(); return asked.slice(at); };
(async () => {
""" + body + """
console.log(JSON.stringify(out)); })();""")


both = pytest.mark.parametrize("host", [PANEL, _window()], ids=["panel", "window"])


@both
def test_every_block_of_her_markdown(host):
    got = _read(host, r"""
out.blocks = read(["# Сад **і** `код`", "", "Перший рядок", "другий *рядок*.", "- раз", "* два", "", "2. три", "", "> тихо", "> дощ", "---",
  "```js", "<b>x</b>", "", "**ні**", "```", "| a | b |", "|---|---|", "| 1 | **2** |", "", "| без | шапки |"].join("\n"));
const { heads } = readerBlocks(host(false), "# Сад і `код`\n## Далі!\n##### не заголовок", "");
out.heads = heads.map((h) => [h.n, h.text, h.slug, h.node.tag]);
""")
    assert got["blocks"] == [
        ["h1.rh", "Сад ", ["strong", "і"], " ", ["code.icode", "код"]],
        ["p.rp", "Перший рядок другий ", ["em", "рядок"], "."],
        ["ul.rlist", ["li", "раз"], ["li", "два"]], ["ol.rlist", ["li", "три"]],
        ["blockquote.rquote", "тихо дощ"], ["hr.rrule"], ["pre.rcode", "<b>x</b>\n\n**ні**"],
        ["div.rtable", ["table", ["thead", ["tr", ["th.kicker", "a"], ["th.kicker", "b"]]],
                        ["tbody", ["tr", ["td", "1"], ["td", ["strong", "2"]]]]]],
        ["div.rtable", ["table", ["tbody", ["tr", ["td", "без"], ["td", "шапки"]]]]]]
    assert got["heads"] == [[1, "Сад і код", "сад-і-код", "h1"], [2, "Далі!", "далі", "h2"]]


@both
def test_tags_in_her_text_stay_text(host):
    got = _read(host, r"""
out.blocks = read('<img src=x onerror=alert(1)> і **<script>1</script>**\n\n# <a href="https://x.org">x</a>');
""")
    assert got["blocks"][0] == ["p.rp", "<img src=x onerror=alert(1)> і ", ["strong", "<script>1</script>"]]
    assert got["blocks"][1][0] == "h1.rh" and got["blocks"][1][1] == '<a href="'  # the bare address in it is one, the tag is not


@both
def test_a_link_opens_inside_her_sandbox_or_stays_text(host):
    got = _read(host, r"""
out.inside = press("[a](rain.md) [b](../art/) [c](./x%20y.md#Мій-сад) [d](#далі)");
out.titles = readerBlocks(host(false), "[a](../art/p.md)", "notes").blocks[0].all().filter((n) => n.tag === "button").map((n) => n.attrs.title);
out.out = press("[a](../../secret.md) [b](/etc/passwd) [c](javascript:alert(1)) [d](data:text/html,x) [e](file:///etc/hosts) [f](//evil.org/x) [g](..)");
out.words = read("[a](../../secret.md) і [b](javascript:x)")[0];
""")
    assert got["inside"] == [["open", "notes/rain.md", False, None], ["open", "art", True, None],
                             ["open", "notes/x y.md", False, "Мій-сад"], ["jump", "далі"]]
    assert got["titles"] == ["Open art/p.md"]
    assert got["out"] == [] and got["words"] == ["p.rp", "a", " і ", "b"]


@both
def test_an_address_is_shown_whole_and_followed_by_its_button_alone(host):
    got = _read(host, r"""
out.links = read("[кава](https://a.com/x/) і https://b.org/y?q=1.")[0];
out.asked = press("[кава](https://a.com/x/) і https://b.org/y?q=1.");
out.tags = readerBlocks(host(false), "[кава](https://a.com/x/)", "").blocks[0].all().map((n) => n.tag);
""")
    assert got["links"] == ["p.rp", ["span.xlink", ["span.xtext", "кава"], " ", ["span.xaddr", "↗ a.com/x"], " ", ["button.xopen", "Open"]],
                            " і ", ["span.xlink", ["span.xaddr", "https://b.org/y?q=1"], " ", ["button.xopen", "Open"]], "."]
    assert got["asked"] == [["external", "https://a.com/x/"], ["external", "https://b.org/y?q=1"]]
    assert "a" not in got["tags"]


@both
def test_a_picture_is_loaded_only_from_her_sandbox(host):
    got = _read(host, r"""
const src = ["![Дощ](../art/rain.png)", "![](../../out.png)", "![x](notes.txt)", "![x](data:image/png;base64,AA)", "![x](https://a.com/p.png)", "![з](gone.png)"].join("\n");
const { blocks } = readerBlocks(host(false), src, "notes"); await new Promise((r) => setTimeout(r, 5));
out.asked = asked.slice(); out.blocks = blocks.map(tree);
const img = blocks[0].all().find((n) => n.tag === "img"); out.src = img.src; out.alt = img.attrs.alt;
Object.assign(img, { naturalWidth: 400, naturalHeight: 300 }); img.on.load(); out.cap = blocks[0].all().find((n) => n.tag === "figcaption").textContent;
""")
    assert got["asked"] == [["picture", "art/rain.png"], ["picture", "notes/gone.png"]]
    assert got["blocks"][0] == ["figure.rfig", ["button.rthumb", ["img.rimg"]], ["figcaption.rcap", "Дощ · art/rain.png"]]
    assert [b[0] for b in got["blocks"]] == ["figure.rfig", "p", "p", "p", "p", "figure.rfig broken"]
    assert got["blocks"][1] == ["p", "../../out.png"] and got["blocks"][4][1][0] == "span.xlink"
    assert (got["src"], got["alt"], got["cap"]) == ("blob:art/rain.png", "Дощ", "Дощ · art/rain.png · 400 × 300")


@both
def test_prose_has_no_way_into_her_files(host):
    got = _read(host, r"""
out.prose = read("[файл](rain.md) і [розділ](#x) і https://a.com\n\n![Дощ](p.png)", "", true); out.asked = asked;
""")
    assert got["prose"] == [["p.rp", "файл", " і ", "розділ", " і ", ["span.xlink", ["span.xaddr", "https://a.com"], " ", ["button.xopen", "Open"]]],
                            ["p", "Дощ"]]
    assert got["asked"] == []


@both
def test_v5_9_review_a_long_line_never_holds_the_page(host):
    """At the reader's 256 KB each of these took from 15 seconds to two minutes."""
    got = _read(host, r"""
const long = (piece) => piece.repeat(Math.floor(256000 / piece.length)), start = Date.now();
for (const text of [long("["), long("[1, 2, "), "http://a" + long(")"), "http://a" + long("]."), long("[a]("), long("*a **b `"), long("![x]("), long("<")]) read(text);
out.ms = Date.now() - start;
out.links = press("[a [b](c.md) http://x.org/a_(b)). http://y.org/[1]] http://z.org/a(b", "");
""")
    assert got["ms"] < 15000
    assert got["links"] == [["open", "c.md", False, None], ["external", "http://x.org/a_(b)"], ["external", "http://y.org/[1]"], ["external", "http://z.org/a(b"]]


def test_the_panel_serves_the_windows_file_not_a_copy(tmp_path):
    app, *_ = build_world(tmp_path)
    got = TestClient(app).get("/static/reader.js")
    assert got.status_code == 200 and got.headers["content-type"].startswith("text/javascript")
    assert got.content == READER.read_bytes()
    static = ROOT / "admin" / "static"
    assert not (static / "reader.js").exists() and "function readerBlocks(" not in (static / "app.js").read_text(encoding="utf-8")
    for page, own in ((static / "index.html", "/static/"), (ROOT / "desktop" / "ui" / "index.html", "")):
        html = page.read_text(encoding="utf-8")
        assert 0 < html.index(f'src="{own}reader.js"') < html.index(f'src="{own}app.js"'), json.dumps(str(page))
