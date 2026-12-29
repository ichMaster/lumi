"""v2.10 — the admin panel's static page: the login really hides, data is never rendered as HTML."""

import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("roomy_admin_disk")  # the world's disk, never the host's (tests/conftest.py)

STATIC = Path(__file__).resolve().parents[2] / "admin" / "static"


@pytest.fixture(autouse=True)
def box_zone(monkeypatch):
    """The box's time zone, as compose sets it, for the server's answers and for node — the hours a page shows are the
    same on the owner's Mac and on the runner, which is in UTC (v5.7 code review #1)."""
    from tests._admin_world import BOX_ZONE

    monkeypatch.setenv("TZ", BOX_ZONE)
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_hidden_always_hides_whatever_the_class_says():
    # live bug 2026-11-11: `.login { display: grid }` beat the `hidden` attribute, so the login stayed on screen and
    # the panel rendered below it — the page seemed to hang after "Open"
    css = (STATIC / "panel.css").read_text(encoding="utf-8")
    assert "[hidden] { display: none !important; }" in css


def test_the_login_checks_the_token_before_switching():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    login = js[js.index('$("#login-form")'):]
    assert login.index('fetch("/api/overview"') < login.index('$("#app").hidden = false')


def test_no_data_is_rendered_as_html():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "document.write" not in js


def test_the_charts_scale_to_their_card():
    # live 2026-11-11: 31 days of fixed 36 px bars overflowed the Usage card; the 60-run history strip of 9 px
    # cells pushed the Health table past prod's card
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "panel.css").read_text(encoding="utf-8")
    # v5.1 LUMI-345: the Usage charts are viewBox SVGs scaled to their card (no fixed width), as the old one was
    assert "viewBox: `0 0 ${W + AX} ${H + 24}`" in js and 'svg.setAttribute("width"' not in js
    assert ".u-chart { width: 100%; height: auto; display: block; }" in css
    assert "min-width: 0; overflow-x: auto;" in css and "max-width: 244px" in css


def test_review_1_an_actions_outcome_survives_the_re_render():
    # live 2026-11-11: a refused (or cancelled) prod restart looked done — the line was wiped after 1.5 s
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    act = js[js.index("async function act("):js.index("async function renderUsage")]
    assert "lastAction" in js and "actionLine()" in js[js.index("async function renderContainers"):]
    assert _says_cancelled(act)  # v5.1 LUMI-344: the line comes from strings.json
    assert "refused" in act and "true)" in act  # a refusal is shown as an error
    assert 'out.textContent' not in act


def _says_cancelled(body: str) -> bool:
    """A write's cancel path says so on the page: the "cancelled — nothing sent" line, from strings.json."""
    import json

    strings = json.loads((STATIC / "strings.json").read_text(encoding="utf-8"))
    line = strings["actions"]["cancelled"]
    return 't("actions.cancelled", { what })' in body and "cancelled — nothing sent" in line and "true)" in body


def _js():
    return (STATIC / "app.js").read_text(encoding="utf-8")


def _fn(js, name):
    start = js.index(f"function {name}(")
    nxt = js.find("\nasync function ", start + 1)
    nxt2 = js.find("\nfunction ", start + 1)
    end = min(x for x in (nxt, nxt2, len(js)) if x > 0)
    return js[start:end]


def test_v2_11_every_write_asks_prod_for_its_confirmation_and_says_when_cancelled():
    js = _js()
    for name in ("applySettings", "saveSecret", "clearSecret", "rollback", "applySection", "applyPromote", "act",
                 "saveModels", "nowModels",  # v5.5 LUMI-364: the Models view's Save and Now
                 "textPlan"):  # v5.6 LUMI-369: every change of the Texts view
        body = _fn(js, name)
        assert "await askConfirm(" in body and _says_cancelled(body), name
    ask = _fn(js, "askConfirm")  # v5.1: the dialog with the typed "prod" instead of prompt()
    assert 'if (name !== "prod" && !always) return undefined;' in ask and "confirmDialog(" in ask
    assert "typed: true" in ask


def test_v5_1_the_typed_prod_gate_holds_in_the_dialog():
    dialog = _fn(_js(), "confirmDialog")
    assert "const needsType = prod && typed;" in dialog
    assert 'input.value.trim() === "prod"' in dialog and "ok.disabled = !canConfirm();" in dialog
    assert 'close(prod ? "prod" : undefined)' in dialog and "if (canConfirm())" in dialog  # nothing sent unconfirmed
    js = _js()
    assert "prompt(" not in js and "window.confirm(" not in js  # every confirmation goes through the dialog


def test_v2_11_a_secret_is_typed_into_a_password_field_and_never_shown():
    js = _js()
    row = _fn(js, "secretRow")  # v5.1 LUMI-344: a secret has its own view (Secrets), its own row
    assert 'type: "password"' in row and 'autocomplete: "off"' in row
    assert "s.value" not in row and ".value =" not in row  # set / unset + last4 only; the field is never filled
    assert 'input.value = ""' in _fn(js, "saveSecret")
    # and the Settings view never lists one: its groups drop every secret
    assert "!s.secret" in _fn(js, "plainGroups") and "plainGroups(" in _fn(js, "settingsGroups")


def test_v2_11_the_configure_views_exist_and_keep_their_outcome_on_the_page():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for section in ("settings", "secrets", "schedule", "history", "promote", "audit"):
        assert f'<section id="{section}"' in html
    js = _js()
    for view, section in (("settings", "settings"), ("secrets", "secrets"), ("schedule", "schedule"),
                          ("confighistory", "history"), ("promote", "promote"), ("audit", "audit")):  # in the rail
        assert f'id: "{view}"' in js and f'section: "{section}"' in js
    assert "setAction(" in _fn(js, "runWrite") and "actionLine()" in _fn(js, "settingsBar")
    assert "actionLine()" in _fn(js, "drawHistory") and "actionLine()" in _fn(js, "drawPromote")
    assert "actionLine()" in _fn(js, "drawSecrets")


def test_review_1_a_rollback_is_previewed_and_confirmed_on_dev_too():
    body = _fn(_js(), "rollback")
    assert body.index("/preview`") < body.index("/rollback`")  # the diff and the later changes first
    assert "always: true" in body and "p.notes" in body and "hashes: p.hashes" in body


# --- v5.1 LUMI-343: the shell ------------------------------------------------------------------------------------

PAGE_FILES = ("index.html", "app.js", "icons.js", "panel.css", "nocturne.css", "tokens.css")
SVG_NS = "http://www.w3.org/2000/svg"  # a namespace name for createElementNS, never fetched


def test_v5_1_the_page_loads_nothing_from_the_network():
    import re

    for name in PAGE_FILES:
        text = (STATIC / name).read_text(encoding="utf-8").replace(SVG_NS, "")
        assert not re.search(r"https?://", text), name
        assert "@import" not in text, name
    css = (STATIC / "nocturne.css").read_text(encoding="utf-8")
    assert '@font-face' in css and 'url("/static/fonts/InterVariable.woff2")' in css


def test_v5_1_inter_and_its_license_ship_with_the_panel():
    font = STATIC / "fonts" / "InterVariable.woff2"
    assert font.read_bytes()[:4] == b"wOF2"
    assert "SIL Open Font License" in (STATIC / "fonts" / "OFL.txt").read_text(encoding="utf-8")
    assert "Phosphor Icons" in (STATIC / "icons.js").read_text(encoding="utf-8")  # the icons' MIT notice


def test_v5_1_no_data_is_rendered_as_html_anywhere_in_the_page():
    for name in ("app.js", "icons.js"):
        js = (STATIC / name).read_text(encoding="utf-8")
        assert "innerHTML" not in js and "outerHTML" not in js and "insertAdjacentHTML" not in js, name
        assert "document.write" not in js, name


def _strings():
    import json

    return json.loads((STATIC / "strings.json").read_text(encoding="utf-8"))


def _has(strings, key):
    node = strings
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return isinstance(node, str)


def test_v5_1_every_string_key_the_page_uses_exists():
    import re

    js, strings = _js(), _strings()
    keys = set(re.findall(r'\bt\("([\w.]+)"', js))
    keys |= set(re.findall(r'"((?:nav|strip|common|overview|signin|switcher|state|settings|secrets|configHistory|'
                           r'promote|actions|sections|health|incidents|containers|logs|alerts|audit)\.(?!yaml")[\w.]+)"',
                           js))
    assert len(keys) > 60
    missing = sorted(k for k in keys if not _has(strings, k))
    assert not missing, missing
    for prefix in ("prod", "dev"):  # the switcher's dynamic key
        assert _has(strings, f"switcher.{prefix}")


def test_v5_1_her_name_in_the_interface_is_lili_and_the_files_are_the_real_ones():
    s = (STATIC / "strings.json").read_text(encoding="utf-8")
    assert "secrets.yaml" in s and "secrets.env" not in s and "panel.env" not in s
    js = _js()
    assert 'name: "Lili"' in js  # the default agent until the registry names it


def _node_eval(script: str):
    import json
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed — the page's pure helpers are checked where it is")
    # the script on stdin, never as an argument: Linux caps one argument at 128 KB (the views' real answers pass it)
    out = subprocess.run([node, "-"], input=script, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _whole(name: str) -> str:
    js = _js()
    start = js.index(f"function {name}(")
    return js[start:js.index("\n}\n", start) + 2]


def test_v5_1_deep_links_parse_and_a_stale_one_falls_back():
    got = _node_eval(_whole("parseHash") + _whole("hashFor") + """
const ids = { server: ["health", "logs", "settings"], agent: ["usage", "schedule"] };
const agents = ["lili"];
const cases = ["#/overview", "#/server/logs", "#/server/logs?src=prod-lumi&at=1", "#/agent/lili/usage",
  "#/agent/other/usage", "#/agent/lili/health", "#/server/usage", "#/server", "", "#/nowhere/x", "#/server/logs/x"];
console.log(JSON.stringify({ parsed: cases.map((c) => parseHash(c, ids, agents)),
  hashes: [hashFor("logs", "server", "lili"), hashFor("usage", "agent", "lili"), hashFor("overview", "top", "lili")] }));
""")
    assert got["parsed"] == [{"view": "overview"}, {"view": "logs"}, {"view": "logs"},
                             {"view": "usage", "agent": "lili"}, None, None, None, None, None, None, None]
    assert got["hashes"] == ["#/server/logs", "#/agent/lili/usage", "#/overview"]


def test_v5_1_j_and_k_walk_the_views_round():
    got = _node_eval(_whole("nextView") + """
const ids = ["overview", "health", "logs"];
console.log(JSON.stringify([nextView(ids, "overview", 1), nextView(ids, "logs", 1), nextView(ids, "overview", -1),
  nextView(ids, "gone", 1)]));
""")
    assert got == ["health", "overview", "logs", "health"]


def test_v5_1_the_attention_strip_names_the_red_and_amber_checks_and_a_silent_server():
    got = _node_eval("const TONE = { green: 'ok', amber: 'warn', red: 'bad', off: 'off' };\n" + _whole("runStart")
                     + _whole("openIncidents") + _whole("attentionItems") + _whole("railBadges") + """
const health = { instances: {
  prod: [{ name: "server", status: "green", detail: "", history: [] },
         { name: "scheduler", status: "amber", detail: "the newest firing 6 h ago",
           history: [["t1", "green"], ["t2", "amber"], ["t3", "amber"]] }],
  dev: [{ name: "server", status: "red", detail: "connection refused", history: [["t1", "red"]] }] } };
const overview = { instances: [
  { name: "prod", up: true, services: { server: "running" } },
  { name: "dev", up: false, services: { server: "stopped", "telegram-inbound": "running" } },
  { name: "x", up: false, services: {} }] };
console.log(JSON.stringify({ items: attentionItems(health, overview), quiet: attentionItems({ instances: {} }, { instances: [] }),
  badges: railBadges(health, overview) }));
""")
    items = got["items"]
    assert [(i["inst"], i["kind"], i["tone"]) for i in items] == [("x", "panel", "bad"), ("dev", "check", "bad"),
                                                                   ("prod", "check", "warn")]
    assert items[2]["since"] == "t2" and items[1]["detail"] == "connection refused"  # the run's start, not its end
    assert got["quiet"] == []
    assert got["badges"] == {"health": {"n": 2, "tone": "bad"}, "containers": {"n": 1, "tone": "bad"}}



# --- v5.1 LUMI-344: the v2.10–v2.11 views carried into the shell ---------------------------------------------------


def test_v5_1_secrets_is_its_own_view_under_configuration():
    js = _js()
    conf = js[js.index('name: "nav.groups.configuration"'):js.index('name: "nav.groups.audit"')]
    order = [conf.index(f'id: "{v}"') for v in ("settings", "secrets", "confighistory", "promote")]
    assert order == sorted(order)
    assert "secrets: renderSecrets" in js
    assert "/api/settings/${name}" in _fn(js, "renderSecrets")  # set / unset + last4 from the same safe view


def test_v5_1_settings_review_the_diff_before_applying_on_dev_too():
    js = _js()
    review = _fn(js, "reviewSettings")
    assert review.index("previewSettings()") < review.index("applySettings()")
    assert "cfg.preview.ok" in review  # a preview with problems never reaches the dialog
    apply = _fn(js, "applySettings")
    assert "always: true" in apply and "changesDiff(" in apply  # the dialog shows the diff, on dev as well
    bar = _fn(js, "settingsBar")
    assert "reviewSettings" in bar and "discardSettings" in bar and 'name === "prod" ? "btn-confirm-prod"' in bar


def test_v5_1_promote_is_previewed_then_confirmed_with_the_typed_prod():
    js = _js()
    review = _fn(js, "reviewPromote")
    assert review.index("previewPromote()") < review.index("applyPromote()") and "promo.preview.ok" in review
    apply = _fn(js, "applyPromote")
    assert 'askConfirm("prod",' in apply and "changesDiff(" in apply and "hashes: promo.preview.hashes" in apply


def test_v5_1_a_schedule_or_models_save_on_prod_keeps_the_typed_prod():
    # design/v5/BRIEF.md, corrected after the export: a schedule save is a plan, like a setting — never "reversible"
    js = _js()
    apply = _fn(js, "applySection")
    assert "await askConfirm(name," in apply and "always" not in apply  # prod → the typed "prod"; dev → no dialog
    # no write skips the typed step on prod, but one: a file's move to the trash and back, asked as the window asks (v5.10)
    move = js[js.index("const moveFile = "):js.index("const downloadFile = ")]
    assert js.count("typed: false") == 1 == move.count("typed: false")


def test_v5_1_every_configuration_string_comes_from_strings_json():
    import re

    js = _js()
    for name in ("settingsBar", "drawRows", "settingRow", "drawSecrets", "secretRow", "drawHistory", "drawPromote"):
        body = _fn(js, name)
        assert "t(" in body, name
        # no English sentence typed into the page: a quoted literal with two words or more is a string key's job
        body = re.sub(r'class: (?:`[^`]*`|"[^"]*")', "", body)  # class lists are not words a person reads
        literals = re.findall(r'"([^"\\n]*)"', body) + re.findall(r"'([^'\\n]*)'", body)
        prose = [s for s in literals if re.search(r"[A-Za-z]{2,} [A-Za-z]{2,}", s)]
        assert not prose, (name, prose)


def _helpers():
    return "".join(_whole(n) for n in ("settingMatches", "plainGroups", "pendingSummary", "numbered", "whenOf",
                                       "entryDiff", "lastChanged"))


def test_v5_1_the_configuration_helpers():
    got = _node_eval("const asText = (v) => v == null ? '' : Array.isArray(v) ? v.join(', ') : String(v);\n"
                     + _helpers() + """
const groups = [
  { name: "server", settings: [{ key: "server.port", env: "LUMI_SERVER_PORT", description: "The port", restart: true },
                               { key: "server.token", secret: true, description: "The client token" }] },
  { name: "agora", settings: [{ key: "agora.token", secret: true, description: "The room's token" }] },
  { name: "thoughts", settings: [{ key: "thoughts.quiet_hours", env: "LUMI_QUIET", description: "Hours of quiet" }] }];
const plain = plainGroups(groups);
const entries = [{ ts: "20261119-221400Z", changes: { "thoughts.quiet_hours": ["1-8", "1-7"] } },
                 { ts: "20261117-230200Z", changes: { "providers.gemini_api_key": "(secret)" } },
                 { ts: "20261110-090000Z-2", changes: { "thoughts.quiet_hours": [null, "1-8"] } }];
console.log(JSON.stringify({
  plain: plain.map((g) => [g.name, g.settings.map((s) => s.key)]),
  match: [settingMatches(groups[0].settings[0], "PORT"), settingMatches(groups[0].settings[0], "lumi_server"),
          settingMatches(groups[2].settings[0], "quiet"), settingMatches(groups[2].settings[0], "voice"),
          settingMatches(groups[2].settings[0], "  ")],
  pending: pendingSummary({ "server.port": "9000", "thoughts.quiet_hours": null }, plain),
  none: pendingSummary({}, plain),
  ids: numbered(entries).map((e) => e.id),
  when: [whenOf("20261119-221400Z"), whenOf("20261110-090000Z-2"), whenOf("odd")],
  diff: entryDiff(entries[0].changes, "(default)").concat(entryDiff(entries[1].changes, "(default)"),
                                                         entryDiff(entries[2].changes, "(default)")),
  last: [lastChanged(entries, "thoughts.quiet_hours"), lastChanged(entries, "providers.gemini_api_key"),
         lastChanged(entries, "voice.model"), lastChanged([], "x")],
}));
""")
    assert got["plain"] == [["server", ["server.port"]], ["thoughts", ["thoughts.quiet_hours"]]]  # no secret, no empty
    assert got["match"] == [True, True, True, False, True]
    assert got["pending"] == {"n": 2, "restart": 1} and got["none"] == {"n": 0, "restart": 0}
    assert got["ids"] == [3, 2, 1]  # the newest first, numbered from the oldest kept one
    assert got["when"] == ["2026-11-19 22:14 UTC", "2026-11-10 09:00 UTC", "odd"]
    assert got["diff"] == [{"sign": "-", "text": "thoughts.quiet_hours: 1-8"},
                           {"sign": "+", "text": "thoughts.quiet_hours: 1-7"},
                           {"sign": " ", "text": "providers.gemini_api_key: (secret)"},  # named, never shown
                           {"sign": "-", "text": "thoughts.quiet_hours: (default)"},
                           {"sign": "+", "text": "thoughts.quiet_hours: 1-8"}]
    assert got["last"] == ["20261119-221400Z", "20261117-230200Z", None, None]


def test_v5_1_every_icon_the_page_draws_is_inlined():
    import re

    js = _js()
    icons = (STATIC / "icons.js").read_text(encoding="utf-8")
    known = set(re.findall(r'^\s+"([a-z-]+)": "M', icons, re.M))
    used = set()
    for call in re.findall(r"\bicon\(([^;]*?), \d+", js):  # the name, a ternary of names, or an item's .icon
        call = re.sub(r'[=!]==? "[^"]*"', "", call)  # a comparison's operand is not an icon
        used |= set(re.findall(r'"([a-z][a-z-]+)"', call))
    used |= set(re.findall(r'icon: "([a-z-]+)"', js))  # the rail's items
    assert len(used) > 30
    assert not sorted(used - known), sorted(used - known)


def test_v5_1_a_counted_string_has_its_singular():
    import re

    js, strings = _js(), _strings()
    bases = set(re.findall(r'\bplural\("([\w.]+)"', js))
    assert {"settings.pending", "settings.restart", "settings.applyTitle", "promote.intro", "promote.title"} <= bases
    missing = sorted(k for b in bases for k in (b, f"{b}One") if not _has(strings, k))
    assert not missing, missing


# --- v5.1 LUMI-345: the Usage and Tools views ------------------------------------------------------------------------

FAKE_DOM = """
class Base {}
class N extends Base {
  constructor(tag) { super(); this.tag = tag; this.children = []; this.attrs = {}; this.className = ""; this.on = {}; }
  append(...c) { for (const x of c) this.children.push(typeof x === "string" ? new T(x) : x); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(k, f) { this.on[k] = f; }
  get textContent() { return this.children.map((c) => c.textContent).join(" "); }
  set textContent(v) { this.children = [new T(v)]; }
  all() { return [this, ...this.children.flatMap((c) => c instanceof N ? c.all() : [])]; }
}
class T extends Base { constructor(s) { super(); this.text = String(s); } get textContent() { return this.text; } }
const Node = Base;
const document = { createElement: (t) => new N(t), createElementNS: (ns, t) => new N(t), createTextNode: (s) => new T(s) };
"""


def _view_helpers(*names):
    import re

    js = _js()
    consts = "".join(m.group(0) + "\n" for m in re.finditer(r"^const (usd|ms|PROVIDERS|RANGES) = .*$", js, re.M))
    return consts + "".join(_whole(n) for n in names)


def _usage_answer(tmp_path):
    import json

    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, NOW, build_world

    app, cfg, *_ = build_world(tmp_path)
    tools = [{"ts": NOW.isoformat(), "tool": "web_lookup", "outcome": "error:TimeoutError", "ms": 15000,
              "result_chars": 0, "turn_id": "", "session_id": "s1", "origin": "turn", "channel": "window",
              "input": 'q="birds at night"'},
             {"ts": NOW.isoformat(), "tool": "read_file", "outcome": "ok", "ms": 40, "result_chars": 9,
              "turn_id": "", "session_id": "s1", "origin": "turn", "channel": "window", "input": "path=a.md"}]
    (cfg.instance("prod").data / "tools.jsonl").write_text("".join(json.dumps(r) + "\n" for r in tools))
    client = TestClient(app)
    usage = client.get("/api/agents/lili/usage?range=month", headers=AUTH).json()
    tools = client.get("/api/agents/lili/tools?range=7d&tool=web_lookup", headers=AUTH).json()
    return usage, tools


def test_v5_1_the_chart_geometry_keeps_a_gap_a_gap():
    got = _node_eval(_view_helpers("niceScale", "stackedBars", "runPaths", "bandPaths") + """
const days = [{day: "11-01", total: 2, providers: {anthropic: 1.5, google: 0.5}}, {day: "11-02", gap: true},
              {day: "11-03", total: 1, providers: {google: 1}}, {day: "11-04", future: true, forecast: 1.5}];
const bars = stackedBars(days, ["anthropic", "google"], 400, 100, 2);
const pts = [{day: "a", median: 10, p25: 5, p95: 20}, {day: "b", gap: true}, {day: "c", median: 12, p25: 6, p95: 30}];
console.log(JSON.stringify({scale: [niceScale(0.07), niceScale(9.3)], bars,
  lines: runPaths(pts, "median", 300, 100, 40), bands: bandPaths(pts, "p25", "p95", 300, 100, 40)}));
""")
    assert got["scale"] == [{"step": 0.02, "top": 0.08}, {"step": 2, "top": 10}]
    first, gap, third, future = got["bars"]
    assert [s["provider"] for s in first["segments"]] == ["anthropic", "google"]
    assert first["segments"][0]["y"] == 25 and first["segments"][1]["y"] == 0  # bottom-up, scaled to top = 2
    assert gap["gap"] is True and gap["segments"] == []
    assert future["future"] is True and future["h"] == 75
    assert len(got["lines"]) == 2 and len(got["bands"]) == 2  # the gap splits the line and the band in two


def test_v5_1_the_usage_and_tools_views_render_from_the_api_without_html(tmp_path):
    import json

    usage, tools = _usage_answer(tmp_path)
    strings = json.dumps(_strings())
    script = (FAKE_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
              + f"\nconst STRINGS = {strings};\n"
              + _view_helpers("t", "el", "svgEl", "svgTitle", "niceScale", "stackedBars", "runPaths", "bandPaths", "costChart",
                         "barList", "cacheCard", "latencyCard", "slowestCard", "rangeSeg", "monthCard", "toolDays",
                         "callRows", "rateTone")
              + f"\nconst u = {json.dumps(usage)};\nconst tl = {json.dumps(tools)};\n" + """
const views = [costChart(u), barList(t("usage.by.origin"), u.by_origin), cacheCard(u.cache), latencyCard(u),
               slowestCard(u.slowest), rangeSeg("usage", "month", () => {}, u.month.label), monthCard(u),
               toolDays(tl.tool), callRows(tl.tool.failed)];
const nodes = views.flatMap((v) => v.all());
console.log(JSON.stringify({text: views.map((v) => v.textContent), classes: nodes.map((n) => n.attrs.class || n.className),
                            html: nodes.some((n) => "innerHTML" in n.attrs)}));
""")
    got = _node_eval(script)
    cost, origin, cache, latency, slowest, seg, month, days, failed = got["text"]
    assert "Cost per day" in cost and "google" in cost
    assert "By origin" in origin and "—" in origin  # the fixture's legacy calls carry no origin
    assert "Prompt cache" in cache and "Turn latency" in latency
    assert "The slowest calls" in slowest and "gemini-2.5-flash" in slowest
    assert "November" in seg and "7 days" in seg
    assert "November · all agents" in month and "forecast ≈" in month
    assert "error:TimeoutError" in failed and 'q="birds at night"' in failed
    assert "forecast" in got["classes"]  # the month's future days, outlined
    assert got["html"] is False


def test_v5_1_usage_and_tools_follow_both_instances_and_have_their_rail_entries():
    js = _js()
    nav = js[js.index("const NAV = {"):js.index("const BODY")]
    assert '{ id: "usage", label: "nav.views.usage", icon: "chart-bar", both: true, section: "usage" }' in nav
    assert '{ id: "tools", label: "nav.views.tools", icon: "wrench", both: true, section: "tools" }' in nav
    assert "/api/agents/${state.agent}/usage?range=" in js and "/api/agents/${state.agent}/tools?range=" in js
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<section id="tools" class="view" hidden></section>' in html and "usage-days" not in html


# --- v5.2 LUMI-349: the Health view ------------------------------------------------------------------------------------


def _health_answers(tmp_path):
    """The real ``/api/health`` answer of the fixture world for each range, with a probe on prod and none on dev."""
    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, build_world

    app, _cfg, _runner, _servers, health = build_world(tmp_path)
    health.run_once()
    client = TestClient(app)
    assert client.post("/api/health/prod/probe", headers=AUTH).status_code == 200
    return {r: client.get(f"/api/health?range={r}", headers=AUTH).json() for r in ("24h", "7d", "30d")}


def _health_script(answers, body):
    import json

    strings = json.dumps(_strings())
    return (FAKE_DOM + (STATIC / "icons.js").read_text(encoding="utf-8") + f"\nconst STRINGS = {strings};\n"
            + "const state = { versions: { prod: 'v5.1.0', dev: 'sha-14cecd1' }, probing: {}, nextRefresh: 0,"
              " healthRange: '24h' };\n"
            + _view_helpers("t", "el", "cellTone", "healthStrip", "uptimeText", "healthSummary", "probeLine",
                            "checkLabel", "nextRefreshText", "healthToolbar", "checkRow", "healthPanel")
            + "\nconst HEALTH_RANGES = ['24h', '7d', '30d'];\n"
            + "const CELL_TONE = { green: 'ok', amber: 'warn', red: 'bad', off: 'off' };\n"
            + "const LEGEND = ['green', 'amber', 'red', 'off', 'none'];\n"
            + "const clock = (d) => d.toTimeString().slice(0, 8);\n"
            + f"const answers = {json.dumps(answers)};\n" + body)


def test_v5_2_the_health_view_renders_each_range_from_the_api_without_html(tmp_path):
    from admin.health import THRESHOLDS

    answers = _health_answers(tmp_path)
    got = _node_eval(_health_script(answers, """
const out = {};
for (const [range, data] of Object.entries(answers)) {
  const panels = Object.entries(data.instances).map(([name, checks]) => healthPanel(name, checks, data));
  const nodes = [healthToolbar(range), ...panels].flatMap((p) => p.all());
  out[range] = { html: nodes.some((n) => "innerHTML" in n.attrs), panels: panels.map((p) => {
    const all = p.all();
    const strips = all.filter((n) => n.className === "hstrip");
    return { cls: p.className, text: p.textContent, rows: all.filter((n) => n.className === "h-row").length,
             cells: strips.map((x) => x.children.length),
             empty: strips.flatMap((x) => x.children).filter((c) => c.className === "empty").length,
             buttons: all.filter((n) => n.tag === "button").map((b) => b.textContent.trim()) };
  }) };
}
console.log(JSON.stringify(out));
"""))
    for range_, label in (("24h", "24 h"), ("7d", "7 d"), ("30d", "30 d")):
        prod, dev = got[range_]["panels"]
        assert got[range_]["html"] is False
        assert prod["cls"] == "h-panel prod" and dev["cls"] == "h-panel"  # the red edge on prod only
        for panel in (prod, dev):
            assert panel["rows"] == 13 and panel["cells"] == [48] * 13
            assert panel["buttons"] == ["Probe the model · costs 1 call"]  # the one control, and what it costs
            assert f"uptime {label}" in panel["text"] and f"{label} ago" in panel["text"]
            assert "deploy agent" in panel["text"] and "image drift" in panel["text"]
            for threshold in THRESHOLDS.values():  # every check's threshold under its strip
                assert threshold in panel["text"]
            assert "%" in panel["text"]  # an uptime over the range
        assert "v5.1.0" in prod["text"] and "sha-14cecd1" in dev["text"]
        assert "answered in 4.1 s · gemini-3.1-pro-preview" in prod["text"] and "Last probe" in prod["text"]
        assert "Not probed yet" in dev["text"]
    assert got["7d"]["panels"][0]["empty"] > 0  # one run, a week's strip: the cells with no data are outlined


def test_v5_2_the_health_helpers():
    got = _node_eval(_health_script({}, """
const strip = healthStrip(["green", "amber", "red", "off", null, "odd"]);
console.log(JSON.stringify({
  tones: strip.children.map((c) => c.className), titles: strip.children.map((c) => c.attrs.title),
  up: [uptimeText(1), uptimeText(0.99999), uptimeText(0.9951), uptimeText(0), uptimeText(null)],
  sum: [healthSummary({ green: 12, amber: 1, red: 0, off: 1 }), healthSummary({ green: 0, red: 2 }), healthSummary(null)],
  probe: [probeLine(null), probeLine({ ts: "2026-11-10T15:00:00+02:00", ok: false, model: null, ms: null,
                                       error: "LLMError" }).tone],
  labels: [checkLabel("deploy"), checkLabel("drift"), checkLabel("server"), checkLabel("new-check")],
  next: nextRefreshText(),
}));
"""))
    assert got["tones"] == ["ok", "warn", "bad", "off", "empty", "empty"]
    assert got["titles"] == ["green", "amber", "red", "off", "no data", "no data"]
    assert got["up"] == ["100 %", "99.99 %", "99.51 %", "0.00 %", "—"]  # rounded down: never 100 with a red minute
    assert got["sum"] == ["12 green · 1 amber · 1 off", "0 green · 2 red", "0 green"]
    assert got["probe"][0]["icon"] == "circle-dashed" and "Not probed yet" in got["probe"][0]["text"]
    assert got["probe"][1] == "bad"
    assert got["labels"] == ["deploy agent", "image drift", "server", "new-check"]
    assert got["next"] == "next refresh in 0 s"


def test_v5_2_the_probing_state_and_the_one_route_that_probes():
    js = _js()
    got = _node_eval(_health_script({}, """
state.probing.prod = true;
const data = { range: "24h", summary: {}, probes: {}, instances: {} };
const p = healthPanel("prod", [], data), d = healthPanel("dev", [], data);
const btn = (x) => x.all().find((n) => n.tag === "button");
console.log(JSON.stringify({ prod: p.textContent, prodDisabled: "disabled" in btn(p).attrs,
  devDisabled: "disabled" in btn(d).attrs, spin: p.all().some((n) => (n.attrs.class || "").includes("spin")) }));
"""))
    assert "Probing the model — one real call…" in got["prod"]
    assert got["prodDisabled"] is True and got["devDisabled"] is False and got["spin"] is True
    assert js.count("/probe`") == 1 and "/api/health/${name}/probe" in _fn(js, "probeModel")
    assert 'method: "POST"' in _fn(js, "probeModel")
    assert "/api/health?range=${range}" in _fn(js, "renderHealth")
    assert '<section id="health" class="view" hidden></section>' in (STATIC / "index.html").read_text(encoding="utf-8")


def test_v5_2_the_attention_strip_and_the_badges_read_the_new_snapshot(tmp_path):
    import json

    answers = _health_answers(tmp_path)
    snap = answers["24h"]
    snap["instances"]["dev"][0] |= {"status": "red", "detail": "connection refused"}
    snap["summary"]["dev"] |= {"red": 1, "green": snap["summary"]["dev"]["green"] - 1}
    snap["instances"]["dev"][0]["history"][-1][1] = "red"  # the run's newest minute, red since then
    got = _node_eval("const TONE = { green: 'ok', amber: 'warn', red: 'bad', off: 'off' };\n" + _whole("runStart")
                     + _whole("openIncidents") + _whole("attentionItems") + _whole("railBadges") + f"\nconst health = {json.dumps(snap)};\n" + """
const overview = { instances: [{ name: "prod", up: true, services: { server: "running" } },
                               { name: "dev", up: true, services: { server: "running" } }] };
const amber = Object.values(health.summary).reduce((a, s) => a + (s.amber || 0), 0);
console.log(JSON.stringify({ items: attentionItems(health, overview), badges: railBadges(health, overview), amber }));
""")
    bad = [i for i in got["items"] if i["tone"] == "bad"]
    assert bad[0]["inst"] == "dev" and bad[0]["detail"] == "connection refused" and bad[0]["since"]  # from the minutes
    assert got["badges"]["health"] == {"n": 1 + got["amber"], "tone": "bad"}


# --- v5.2 LUMI-350: the Incidents view, the Overview's incidents and last 24 hours ---------------------------------


def _incident_answers(tmp_path):
    from tests._admin_world import AUTH, oom_incident_world

    client, _world, _t = oom_incident_world(tmp_path)
    listing = client.get("/api/incidents?range=30d", headers=AUTH).json()
    one = client.get(f"/api/incidents/{listing['incidents'][0]['id']}", headers=AUTH).json()
    feed = client.get("/api/events?hours=24", headers=AUTH).json()
    overview = client.get("/api/overview", headers=AUTH).json()
    return listing, one, feed, overview


INCIDENT_HELPERS = ("t", "el", "plural", "localStamp", "shortTime", "placeSpan", "timelineWindow", "exitText",
                    "containerEventText", "eventMarks", "incidentMeta", "incidentRow", "incidentPanel", "openIncidents",
                    "feedKeys", "auditResult", "shortRef", "feedRow", "last24h", "ruleWatches", "instanceCard",
                    "lastAnswerText")


def _incident_script(answers, body):
    import json

    listing, one, feed, overview = answers
    strings = json.dumps(_strings())
    return (FAKE_DOM + (STATIC / "icons.js").read_text(encoding="utf-8") + f"\nconst STRINGS = {strings};\n"
            + "const state = { incident: null, instances: ['prod', 'dev'], lastOk: {}, nextRefresh: 0 };\n"
            + "const clock = (d) => d.toTimeString().slice(0, 8);\n"
            + "const pad2 = (n) => String(n).padStart(2, '0');\n"
            + "const CELL_TONE = { green: 'ok', amber: 'warn', red: 'bad', off: 'off' };\n"
            + "const TONE = CELL_TONE;\n"
            + "const dur = (s) => s == null ? '—' : s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;\n"
            + "const bytes = (n) => String(n); const go = () => {}; const retryNow = () => {}; const savePrefs = () => {};\n"
            + _view_helpers(*INCIDENT_HELPERS)
            + f"\nconst listing = {json.dumps(listing)};\nconst one = {json.dumps(one)};\n"
            + f"const feed = {json.dumps(feed)};\nconst overview = {json.dumps(overview)};\n" + body)


def test_v5_2_the_incidents_list_and_an_opened_oom_incident_render_without_html(tmp_path):
    got = _node_eval(_incident_script(_incident_answers(tmp_path), """
const rows = listing.incidents.map(incidentRow);
const panel = incidentPanel(one, Date.parse(one.end) + 60000);
const nodes = [...rows, panel].flatMap((n) => n.all());
const lanes = panel.all().filter((n) => n.className === "tl-track");
console.log(JSON.stringify({ rows: rows.map((r) => r.textContent), text: panel.textContent,
  meta: panel.all().find((n) => n.className === "meta").textContent,
  lanes: lanes.map((l) => l.children.map((c) => ({ cls: c.className, style: c.attrs.style }))),
  marks: panel.all().filter((n) => n.className === "tl-mark").length,
  buttons: panel.all().filter((n) => n.tag === "button").map((b) => b.textContent.trim()),
  html: nodes.some((n) => "innerHTML" in n.attrs) }));
"""))
    [row] = got["rows"]
    assert "dev" in row and "server" in row and "1 alert" in row and "ongoing" not in row
    assert "exit 137 · OOM killed" in got["meta"] and "1 restart" in got["meta"]  # the OOM kill named in the meta
    assert "Container events · lumi-dev-server" in got["text"] and "die" in got["text"] and "restart #1" in got["text"]
    assert "Alerts it sent" in got["text"] and "dev failing" in got["text"] and "sent · Telegram" in got["text"]
    assert "server red — down" in got["text"] and "recovered" in got["text"]
    assert got["lanes"] and got["lanes"][0][0]["cls"] == "bad" and "left:" in got["lanes"][0][0]["style"]
    assert got["marks"] >= 5  # start, the death, the restart, the alert, recovered
    assert any(b.startswith("Logs around") and b.endswith("±5 min") for b in got["buttons"])
    assert "lumi-dev-server" in got["buttons"]
    assert got["html"] is False


def test_v5_2_the_timeline_places_spans_and_events_by_time_and_an_open_incident_has_no_end():
    got = _node_eval(_incident_script(({}, {}, {}, {}), """
const inc = { start: "2026-11-10T15:00:00+02:00", end: "2026-11-10T15:10:00+02:00", checks: ["server"],
  spans: { server: [["2026-11-10T15:00:00+02:00", "2026-11-10T15:10:00+02:00", "red"]],
           state: [["2026-11-10T15:02:00+02:00", null, "amber"]] },
  events: [{ kind: "container", what: "die", ts: "2026-11-10T14:59:56+02:00", exit_code: 137, oom: true },
           { kind: "alert", what: "failing", ts: "2026-11-10T15:01:00+02:00", sent: false, why: "rate" }] };
const win = timelineWindow(inc, 0);
const open = { ...inc, end: null };
const owin = timelineWindow(open, Date.parse("2026-11-10T15:20:00+02:00"));
console.log(JSON.stringify({
  win: [win.t1 - win.t0, win.ticks.length],
  red: placeSpan(inc.spans.server[0][0], inc.spans.server[0][1], win.t0, win.t1),
  amberOpen: placeSpan("2026-11-10T15:02:00+02:00", null, win.t0, win.t1),
  outside: placeSpan("2026-11-10T13:00:00+02:00", "2026-11-10T13:05:00+02:00", win.t0, win.t1),
  marks: eventMarks(inc, win).map((m) => [m.icon, m.label, Math.round(m.left)]),
  openMarks: eventMarks(open, owin).map((m) => m.label),
}));
"""))
    assert got["win"] == [12 * 60000, 7]  # 10 minutes and a minute's margin each side
    assert got["red"] == {"left": 8.3, "width": 83.3}  # from 1/12 to 11/12 of the window
    assert got["amberOpen"]["left"] == 25 and got["amberOpen"]["left"] + got["amberOpen"]["width"] == 100
    assert got["outside"]["left"] == 0 and got["outside"]["width"] == 0.4  # clamped, never off the track
    assert [m[:2] for m in got["marks"]] == [["warning-diamond", "start"], ["x-circle", "exit 137 · OOM killed"],
                                             ["bell-simple-ringing", "alert held"], ["check-circle", "recovered"]]
    assert got["marks"][1][2] == 8 and got["marks"][3][2] == 92  # placed by time, not by order
    assert "recovered" not in got["openMarks"]  # an ongoing incident has no end


def test_v5_2_the_overview_has_the_incidents_metric_its_banner_and_the_last_24_hours(tmp_path):
    answers = _incident_answers(tmp_path)
    got = _node_eval(_incident_script(answers, """
const dev = overview.instances.find((i) => i.name === "dev");
const card = instanceCard(dev, { on: false }, listing);
const open = { incidents: [{ ...listing.incidents[0], ongoing: true, end: null, duration_s: 240 }] };
const openCard = instanceCard(dev, { on: false }, open);
const last = last24h(feed);
const nodes = [card, openCard, last].flatMap((n) => n.all());
const keys = (c) => c.all().filter((n) => n.className === "k").map((n) => n.textContent);
console.log(JSON.stringify({ keys: keys(card), card: card.textContent, open: openCard.textContent,
  banner: openCard.all().some((n) => n.className === "banner bad"),
  rows: last.all().filter((n) => n.className === "feed-row").map((r) => r.textContent.trim()),
  tones: last.all().filter((n) => (n.className || "").startsWith("res")).map((n) => n.className),
  none: last24h({ events: [] }).textContent, html: nodes.some((n) => "innerHTML" in n.attrs) }));
"""))
    assert got["keys"][:4] == ["Incidents", "Alerts", "Checks", "Containers"]  # the design's order
    assert "last:" in got["card"] and "errors 24 h" in got["card"]  # the errors line moved under Checks
    assert "ongoing · 4 min" in got["open"] and got["banner"] and "Open incident" in got["open"]
    assert any("Incident — server red, down" in r and "recovered" in r for r in got["rows"])
    assert any("Container — server exit 137 · OOM killed" in r for r in got["rows"])
    assert any("Alert — dev failing" in r for r in got["rows"])
    assert "res ok" in got["tones"] and "res bad" in got["tones"]  # recovered green, the death red
    assert "Nothing in the last 24 hours." in got["none"]
    assert got["html"] is False


def test_v5_2_the_strip_and_the_rail_name_the_open_incidents():
    js = _js()
    got = _node_eval("const TONE = { green: 'ok', amber: 'warn', red: 'bad', off: 'off' };\n" + _whole("runStart")
                     + _whole("openIncidents") + _whole("attentionItems") + _whole("railBadges") + """
const health = { instances: { dev: [{ name: "server", status: "red", detail: "down", history: [["t1", "red"]] },
                                    { name: "state", status: "amber", detail: "old", history: [["t1", "amber"]] }],
                              prod: [{ name: "server", status: "red", detail: "x", history: [["t1", "red"]] }] } };
const incidents = { incidents: [{ id: "dev-1", instance: "dev", ongoing: true, start: "t0", checks: ["server"],
                                  first_detail: "down" }, { id: "prod-0", instance: "prod", ongoing: false }] };
const overview = { instances: [] };
console.log(JSON.stringify({ items: attentionItems(health, overview, incidents), badges: railBadges(health, overview, incidents),
                             none: railBadges(health, overview, null) }));
""")
    kinds = [(i["inst"], i["kind"], i.get("check")) for i in got["items"]]
    assert ("dev", "incident", "server") in kinds and ("dev", "check", "server") not in kinds  # folded into it
    assert ("dev", "check", "state") in kinds and ("prod", "check", "server") in kinds  # amber, and no open incident
    assert [i for i in got["items"] if i["kind"] == "incident"][0]["to"] == "incidents"
    assert got["badges"]["incidents"] == {"n": 1, "tone": "bad"} and "incidents" not in got["none"]
    nav = js[js.index("const NAV = {"):js.index("const BODY")]
    assert nav.index('id: "health"') < nav.index('id: "incidents"') < nav.index('id: "containers"')
    assert '<section id="incidents" class="view" hidden></section>' in (STATIC / "index.html").read_text(encoding="utf-8")
    assert "incidents: renderIncidents" in js


def test_v5_2_an_opened_incident_rides_the_hash():
    got = _node_eval(_whole("hashId") + _whole("parseHash") + """
const ids = { server: ["health", "incidents"], agent: [] };
console.log(JSON.stringify([hashId("#/server/incidents?id=dev-20261119-215208"), hashId("#/server/incidents"),
  parseHash("#/server/incidents?id=dev-1", ids, [])]));
""")
    assert got == ["dev-20261119-215208", None, {"view": "incidents"}]


# --- v5.2 LUMI-351: the Containers view and the box on the Overview -----------------------------------------------


def _consts(*names):
    """The page's own definitions of these consts (one or more lines, up to the first ``;`` at a line's end)."""
    import re

    js = _js()
    return "".join(re.search(rf"^const {n} = [\s\S]*?;\n", js, re.M).group(0) for n in names)


CONTAINER_HELPERS = ("t", "el", "svgEl", "plural", "runPaths", "bandPaths", "localStamp", "stateTone", "lastExit",
                     "sparkSvg", "seriesRows", "latest", "ctChart", "ctCharts", "containerRow", "containerPanel",
                     "actionLine", "boxStrip")


def _container_answers(tmp_path):
    from tests._admin_world import AUTH, containers_world

    client = containers_world(tmp_path)
    get = lambda path: client.get(path, headers=AUTH).json()  # noqa: E731
    return {"list": get("/api/containers"), "day": get("/api/containers/dev/server?range=24h"),
            "week": get("/api/containers/dev/server?range=7d"), "panel": get("/api/containers/box/admin?range=24h"),
            "box": get("/api/box?range=24h"), "overview": get("/api/overview")}


def _container_script(answers, body):
    import json

    strings = json.dumps(_strings())
    return (FAKE_DOM + (STATIC / "icons.js").read_text(encoding="utf-8") + f"\nconst STRINGS = {strings};\n"
            + "const state = { container: null, versions: { prod: 'v5.1.0', dev: 'sha-14cecd1' }, lastAction: null,"
              " view: 'containers' };\n"
            + "const clock = (d) => d.toTimeString().slice(0, 8);\nconst pad2 = (n) => String(n).padStart(2, '0');\n"
            + "const location = { hostname: '192.168.1.197' };\nconst act = async () => {};\n"
            + "const CT_RANGES = ['24h', '7d'];\nconst PANEL_GROUP = 'box';\n"
            + _consts("dur", "bytes", "gb", "perSecond") + _view_helpers(*CONTAINER_HELPERS)
            + f"\nconst A = {json.dumps(answers)};\n" + body)


def test_v5_2_the_containers_list_and_an_opened_one_render_without_html(tmp_path):
    got = _node_eval(_container_script(_container_answers(tmp_path), """
const rows = A.list.groups.flatMap((g) => g.containers.map((c) => containerRow(g.group, c)));
const dev = A.list.groups[1].containers.find((c) => c.service === "server");
const day = containerPanel(A.day, dev, "24h"), week = containerPanel(A.week, dev, "7d");
const panel = containerPanel(A.panel, A.list.groups[2].containers[0], "24h");
const nodes = [...rows, day, week, panel].flatMap((n) => n.all());
const charts = (p) => p.all().filter((n) => n.attrs.class === "ct-svg");
const buttons = (p) => p.all().filter((n) => n.tag === "button").map((b) => [b.textContent.trim(), "disabled" in b.attrs]);
console.log(JSON.stringify({ rows: rows.map((r) => r.textContent), warn: rows[3].all().some((n) => n.className === "mono warn"),
  day: day.textContent, week: week.textContent, dayCharts: charts(day).length, weekCharts: charts(week).length,
  dayPaths: charts(day).map((c) => c.children.filter((n) => n.attrs.class === "line-a").length),
  dayButtons: buttons(day), panelButtons: buttons(panel), panel: panel.textContent,
  html: nodes.some((n) => "innerHTML" in n.attrs) }));
"""))
    assert len(got["rows"]) == 7  # prod's three, dev's three, the panel
    assert "lumi-dev-server-1" in got["rows"][3] and "137 · OOM killed" in got["rows"][3] and got["warn"]
    assert "42.7 %" in got["rows"][3] and "150.0 MB / 1.00 GB" in got["rows"][3]
    assert got["dayCharts"] == 4 and got["weekCharts"] == 4  # CPU, memory, network, disk I/O
    assert got["dayPaths"][0] == 2  # the hour with no sample splits the CPU line in two: a gap stays a gap
    for text in (got["day"], got["week"]):
        assert "CPU" in text and "Memory" in text and "Network" in text and "Disk I/O" in text
        assert "unless-stopped" in text and "OOM kills · 30 d" in text and "137 · OOM killed" in text
    assert "24 h ago" in got["day"] and "7 d ago" in got["week"]
    assert got["dayButtons"] == [["Start", True], ["Stop", False], ["Restart", False]]  # Start: it runs
    assert got["panelButtons"] == [] and "never acted on" in got["panel"]  # the panel's own container
    assert got["html"] is False


def test_v5_2_the_sparkline_and_the_band_keep_a_gap_a_gap():
    got = _node_eval(_container_script({}, """
const spark = sparkSvg([1, 2, null, 3, 4], 4, true);
const rows = seriesRows({ step_s: 60, points: [{ cpu: [1, 2, 3], mem: 5, limit: 9, rx: 600, tx: 60, rd: 0, wr: 120 }, null,
                                               { cpu: [2, 3, 4], mem: 6, limit: 9, rx: 1200, tx: 0, rd: 60, wr: 0 }] });
const empty = ctChart({ title: "CPU", now: "", rows: [{ gap: true }], a: { key: "median", label: "m" }, fmt: String,
                        range: "24h" });
console.log(JSON.stringify({ paths: spark.children.filter((n) => n.tag === "path").length,
  limit: spark.children.some((n) => n.tag === "line"), rows, bands: bandPaths(rows, "p5", "p95", 300, 96, 5).length,
  latest: [latest(rows, "median"), latest(rows, "tx")], empty: empty.textContent }));
"""))
    assert got["paths"] == 2 and got["limit"] is True
    assert got["rows"][1] == {"gap": True} and got["rows"][0]["rx"] == 10 and got["rows"][2]["median"] == 3
    assert got["bands"] == 2 and got["latest"] == [3, 0]
    assert "no data" in got["empty"]


def test_v5_2_the_box_strip_has_the_kernel_the_cores_the_load_and_the_running_containers(tmp_path):
    got = _node_eval(_container_script(_container_answers(tmp_path), """
const strip = boxStrip(A.overview.box, A.overview.instances, A.box.series);
const spark = strip.all().find((n) => n.attrs.class === "load-spark");
console.log(JSON.stringify({ text: strip.textContent, paths: spark.children.length,
                             html: strip.all().some((n) => "innerHTML" in n.attrs) }));
"""))
    assert "Linux 6.8" in got["text"] and "8 cores" in got["text"] and "up 41.0 d" in got["text"]
    assert "0.55" in got["text"] and "7 / 7 running" in got["text"]
    assert got["paths"] >= 1 and got["html"] is False


def test_v5_2_containers_follow_both_instances_and_drop_the_old_table():
    js = _js()
    nav = js[js.index("const NAV = {"):js.index("const BODY")]
    assert '{ id: "containers", label: "nav.views.containers", icon: "cube", both: true, section: "services" }' in nav
    assert "containers: renderContainers" in js and "renderServices" not in js
    assert '<section id="services" class="view" hidden></section>' in (STATIC / "index.html").read_text(encoding="utf-8")


# --- v5.3 LUMI-355: the Logs view ------------------------------------------------------------------------------------


def _func(name: str) -> str:
    """One top-level function of the page, a one-liner too: from its name to the brace that closes it."""
    js = _js()
    start = js.index(f"function {name}(")
    depth, i = 0, js.index("{", js.index(")", start))
    while True:
        depth += {"{": 1, "}": -1}.get(js[i], 0)
        if depth == 0:
            return js[start:i + 1] + "\n"
        i += 1


def _logs_section() -> str:
    """The Logs view's whole section of app.js (its consts, its state and its functions), as the page has it."""
    js = _js()
    return js[js.index("// --- the Logs view"):js.index("// --- the Alerts view")]


def _logs_answers(tmp_path):
    """The real answers of the fixture world: the sources, a search for a word from an error on dev across every
    source (its traceback in her log and in her server container's), the plain last day of two sources, a refusal."""
    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, build_world

    app, _cfg, runner, *_ = build_world(tmp_path)
    with (tmp_path / "dev" / "data" / "lumi.log").open("a", encoding="utf-8") as fh:
        fh.write("2026-11-10 14:50:00,001 ERROR lumi.brain: the kettle tool broke\nTraceback (most recent call last):\n"
                 '  File "tools.py", line 7, in run\nKeyError: \'kettle\'\n')
    runner.log_lines[("dev", "server")] += [
        "2026-11-10T12:50:00.5Z 2026-11-10 14:50:00 ERROR lumi.brain: the kettle tool broke",
        "2026-11-10T12:50:00.6Z Traceback (most recent call last):", "2026-11-10T12:50:00.7Z KeyError: 'kettle'"]
    client = TestClient(app)
    every = ",".join(f"{i}-{s}" for i in ("prod", "dev") for s in ("lumi", "mood", "tg-in", "tg-out", "ctr"))
    get = lambda path: client.get(path, headers=AUTH)  # noqa: E731
    refused = get("/api/logs?src=dev-lumi&range=24h&q=(a%2B)%2B&regex=true")
    assert refused.status_code == 422
    return {"sources": get("/api/logs/sources").json(),
            "search": get(f"/api/logs?src={every},box-panel,box-deploy&range=24h&q=kettle").json(),
            "plain": get("/api/logs?src=dev-lumi,box-deploy&range=24h").json(),
            "refused": refused.json(), "every": f"{every},box-panel,box-deploy"}


# The fake DOM's extras the view uses: a parent for replaceWith, replaceChildren, a class toggle.
LOG_DOM = """
N.prototype.append = function (...c) {
  for (const x of c) { const n = typeof x === "string" ? new T(x) : x; n.parent = this; this.children.push(n); }
};
N.prototype.replaceChildren = function (...c) { this.children = []; this.append(...c); };
N.prototype.replaceWith = function (x) { const p = this.parent, i = p.children.indexOf(this); p.children[i] = x; x.parent = p; };
Object.defineProperty(N.prototype, "classList", { get() { const self = this; return { add(c) { this.toggle(c, true); }, toggle(c, on) {
  const s = new Set(self.className.split(" ").filter(Boolean)); if (on) s.add(c); else s.delete(c);
  self.className = [...s].join(" "); } }; } });
N.prototype.querySelectorAll = function (sel) {
  return this.all().slice(1).filter((n) => sel[0] === "[" ? sel.slice(1, -1) in n.attrs : (n.className || "").split(" ").includes(sel.slice(1)));
};
N.prototype.contains = function (n) { return this.all().includes(n); };
N.prototype.focus = function () { if (!("disabled" in this.attrs) && !this.disabled) document.activeElement = this; };
Object.defineProperty(N.prototype, "dataset", { get() { return Object.fromEntries(Object.entries(this.attrs)
  .filter(([k]) => k.startsWith("data-")).map(([k, v]) => [k.slice(5), v])); } });
Object.defineProperty(N.prototype, "isConnected", { get() {
  let n = this;
  for (; n.parent; n = n.parent) if (!n.parent.children.includes(n)) return false;
  return n === SECTION || n.tag === "dialogs"; } });  // the page's view, or the layer over it
"""


def _logs_script(answers, body):
    """The Logs view in node over the real answers: fetch answers /api/logs by the query it sends (a search, a plain
    read, a refusal), and the stream never sends; every request is recorded."""
    import json

    strings = json.dumps(_strings())
    return (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8") + f"\nconst STRINGS = {strings};\n"
            + "const PANEL_GROUP = 'box';\nconst clock = (d) => d.toTimeString().slice(0, 8);\n"
            + "const pad2 = (n) => String(n).padStart(2, '0');\n"
            + "const state = { view: 'logs', instance: 'dev', token: 'x', agent: 'lili' };\n"
            + "const SECTION = new N('section');\nconst APP = { hidden: false };\n"
            + "const $ = (sel) => (sel === '#logs' ? SECTION : sel === '#app' ? APP : null);\n"
            + "const hashes = [], requests = [], toasts = [];\n"
            + "const history = { replaceState: (a, b, h) => hashes.push(h) };\n"
            + "const showToast = (m) => toasts.push(m); const logout = () => {}; const renderView = () => {};\n"
            + "const go = () => {};\n"
            + f"const A = {json.dumps(answers)};\n"
            + """
const api = async (path) => { requests.push(path); return A.sources; };
const fetch = async (path, opts) => {
  requests.push(path);
  if (path.startsWith("/api/logs/stream")) {
    return { ok: true, status: 200, body: { getReader: () => ({ read: () => new Promise(() => {}) }) } };
  }
  const q = new URLSearchParams(path.split("?")[1]);
  const [status, body] = q.get("regex") ? [422, A.refused] : q.get("q") ? [200, A.search] : [200, A.plain];
  return { ok: status === 200, status, json: async () => body };
};
""" + _view_helpers("t", "el", "plural", "emptyState", "errorState", "hashFor") + _logs_section()
        + "\nconst all = () => SECTION.all();\n"
        + "const byClass = (c) => all().filter((n) => (n.className || '').split(' ').includes(c));\n"
        + "const texts = (c) => byClass(c).map((n) => n.textContent.trim());\n"
        + body)


def test_v5_3_the_logs_view_renders_a_search_across_every_source_without_html(tmp_path):
    answers = _logs_answers(tmp_path)
    got = _node_eval(_logs_script(answers, """
(async () => {
  Object.assign(logv, { src: A.every.split(","), range: "24h", q: "kettle" });
  await renderLogs();
  const kettle = logv.data.rows.find((r) => r.src === "dev-lumi" && r.match);
  console.log(JSON.stringify({
    groups: byClass("log-group").map((g) => g.textContent.trim()),
    tags: byClass("inst-tag").map((n) => n.className),
    pressed: byClass("log-chip").filter((n) => n.attrs["aria-pressed"] === "true").length,
    absent: byClass("absent").map((n) => n.attrs.title),
    count: texts("log-count")[0], days: texts("log-day"), gaps: texts("log-gap"), tb: texts("log-tb-btn"),
    open: texts("log-tb"), marks: all().filter((n) => n.tag === "mark").map((n) => n.textContent),
    links: byClass("log-link").length, lines: byClass("log-entry").length, src: texts("log-src"),
    levels: texts("log-lvl"), follow: texts("log-follow")[0], followHidden: byClass("log-follow")[0].hidden,
    live: texts("log-live")[0], pill: byClass("log-pill")[0].hidden, notes: texts("log-notes")[0],
    link: logLink(kettle), requests, hashes,
    html: all().some((n) => "innerHTML" in n.attrs) }));
})();
"""))
    assert got["groups"][0].startswith("prod lumi.log mood.log telegram-in telegram-out containers")
    assert got["groups"][2] == "box panel.log deploy-agent.log"
    assert got["tags"] == ["inst-tag prod", "inst-tag", "inst-tag box"]  # prod in red, the box its own
    assert got["pressed"] == 12 and got["absent"]  # every chip on; a file that isn't there is dimmed
    assert got["count"] == "2 matches · ±2 lines"
    assert len(got["days"]) == 1 and got["days"][0].endswith("· 2026-11-10")
    assert got["gaps"] == ["4 lines hidden", "2 lines hidden", "2 lines hidden", "1 line hidden"]
    assert got["tb"] == ["traceback · 3 lines", "traceback · 2 lines"]  # her log's and her container's
    assert all(x.endswith("KeyError: 'kettle'") for x in got["open"]) and len(got["open"]) == 2  # a match's: open
    assert got["marks"] == ["kettle", "kettle"]
    assert got["links"] == got["lines"] == 6
    assert "dev/lumi" in got["src"] and "dev/server" in got["src"]  # a container line by its service
    assert got["levels"][:2] == ["ERROR", "INFO"]
    assert got["follow"] == "following 12 sources — new lines appear here" and got["followHidden"] is False
    assert got["live"] == "Live" and got["pill"] is True
    assert "prod-tg-in: not there" in got["notes"]
    assert got["link"] == "#/server/logs?src=dev-lumi&at=2026-11-10T14:50:00%2B02:00"
    search = [r for r in got["requests"] if r.startswith("/api/logs?")][0]
    assert "range=24h" in search and "q=kettle" in search and "regex" not in search
    assert any(r.startswith("/api/logs/stream?") and "q=kettle" in r and "range" not in r for r in got["requests"])
    assert got["hashes"] == [] and got["html"] is False


def test_v5_3_a_refused_regex_is_shown_under_the_field_and_nothing_follows(tmp_path):
    got = _node_eval(_logs_script(_logs_answers(tmp_path), """
(async () => {
  Object.assign(logv, { src: ["dev-lumi"], range: "24h", q: "(a+)+", re: true });
  await renderLogs();
  const refusal = byClass("log-refusal")[0];
  const field = all().find((n) => n.attrs["aria-label"] === "Search");
  console.log(JSON.stringify({ refusal: refusal.textContent, hidden: refusal.hidden, field: field.className,
    lines: byClass("log-entry").length, follow: byClass("log-follow")[0].hidden, pressed: byClass("log-re")[0].attrs["aria-pressed"],
    streams: requests.filter((r) => r.startsWith("/api/logs/stream")).length, sent: requests.filter((r) => r.includes("regex=true")) }));
})();
"""))
    assert "repeated group" in got["refusal"] and got["hidden"] is False
    assert "invalid" in got["field"]
    assert got["lines"] == 0 and got["follow"] is True and got["streams"] == 0
    assert got["pressed"] == "true" and got["sent"]


def test_v5_3_scrolling_up_pauses_the_tail_counts_the_new_lines_and_jump_to_live_shows_them(tmp_path):
    got = _node_eval(_logs_script(_logs_answers(tmp_path), """
(async () => {
  Object.assign(logv, { src: ["dev-lumi", "box-deploy"], range: "24h", q: "" });
  await renderLogs();
  const before = logv.data.rows.length;
  const pane = logv.ui.pane;
  Object.assign(pane, { scrollHeight: 2000, scrollTop: 0, clientHeight: 400 });  // scrolled up
  onLogScroll();
  const chunk = ': following 2 sources\\n\\ndata: {"rows": [{"ts": "2026-11-10T15:00:01+02:00", "src": "dev-lumi", '
    + '"service": null, "level": "ERROR", "logger": "lumi.brain", "message": "one", "traceback": [], "match": false}, '
    + '{"ts": "2026-11-10T15:00:02+02:00", "src": "dev-lumi", "service": null, "level": "INFO", "logger": "lumi.x", '
    + '"message": "two", "traceback": [], "match": false}]}\\n\\n: beat\\n\\ndata: {"rows": [{"ts": "2026-11-10T15:00:03+02:00", '
    + '"src": "box-deploy", "service": null, "level": "INFO", "logger": null, "message": "three", "traceback": [], "match": false}, '
    + '{"ts": "2026-11-10T15:00:03+02:00", "src": "dev-lumi", "service": null, "level": null, "logger": null, "message": "", '
    + '"traceback": ["Traceback (most recent call last):", "ValueError: x"], "cont": true}]}\\n\\ndata: {"rows": [';
  const cut = chunk.indexOf(": beat") + 3;  // two chunks, the second starting inside a comment
  const a = sseSplit(chunk.slice(0, cut)), b = sseSplit(a.rest + chunk.slice(cut));
  onLiveRows(a.rows); const first = texts("log-pill")[0];
  onLiveRows(b.rows); const second = texts("log-pill")[0];
  const paused = { pill: byClass("log-pill")[0].hidden, live: texts("log-live")[0], rows: logv.data.rows.length };
  jumpToLive();
  const two = logv.data.rows.find((r) => r.message === "two");
  console.log(JSON.stringify({ before, first, second, paused, rest: b.rest, after: logv.data.rows.length,
    pill: byClass("log-pill")[0].hidden, live: texts("log-live")[0], held: logv.heldN, twoTb: two.traceback,
    shown: texts("log-msg").slice(-3), count: texts("log-count")[0], scroll: pane.scrollTop }));
})();
"""))
    assert got["first"].startswith("Paused — 2 new lines") and "Jump to live" in got["first"]
    assert got["second"].startswith("Paused — 3 new lines")  # a traceback's further lines are not a new line
    assert got["paused"] == {"pill": False, "live": "Paused", "rows": got["before"]}  # held, not shown
    assert got["rest"] == 'data: {"rows": ['  # an unfinished event waits for the next chunk
    assert got["after"] == got["before"] + 3 and got["pill"] is True and got["live"] == "Live" and got["held"] == 0
    assert got["twoTb"] == ["Traceback (most recent call last):", "ValueError: x"]  # joins its source's last line
    one, two, three = got["shown"]
    assert one == "one" and two.startswith("two") and "traceback · 2 lines" in two and three == "three"
    assert got["count"] == f"{got['after']} lines" and got["scroll"] == 2000


def test_v5_3_the_stream_closes_when_the_view_is_left_and_on_sign_out():
    got = _node_eval("const logv = { stream: null, retry: null };\n" + _func("stopFollow") + """
let aborted = 0, fired = 0;
logv.stream = { abort: () => { aborted += 1; } };
logv.retry = setTimeout(() => { fired += 1; }, 10);
stopFollow();
setTimeout(() => console.log(JSON.stringify({ aborted, fired, stream: logv.stream, retry: logv.retry })), 30);
""")
    assert got == {"aborted": 1, "fired": 0, "stream": None, "retry": None}
    assert "stopFollow();" in _whole("logout")
    view = _whole("renderView")
    assert 'if (def.id !== "logs") stopFollow();' in view.split("await VIEWS")[0]  # before any view renders
    assert "signal: ctl.signal" in _whole("followLogs") and "getReader()" in _whole("followLogs")
    assert "EventSource" not in _js()  # the token stays in a header


def test_v5_3_the_filters_ride_the_hash_and_a_lines_link_opens_its_moment():
    got = _node_eval("const pad2 = (n) => String(n).padStart(2, '0');\n" + _consts("LOG_RANGES", "LOG_LEVELS")
                     + _func("logQuery") + _func("logFilters") + _func("logParams") + _func("following")
                     + _func("hashFor") + _func("logLink") + _func("parseHash") + """
const f = { src: ["prod-lumi", "dev-ctr"], range: "custom", from: "2026-11-19T21:47:08+02:00", to: "2026-11-19T22:04:14+02:00",
            level: "WARNING", logger: "lumi.tools", q: "time out|429", re: true, at: "" };
const h = "#/server/logs" + logQuery(f);
const ids = { server: ["health", "logs"], agent: [] };
console.log(JSON.stringify({ h, back: logFilters(h), parsed: parseHash(h, ids, []),
  link: logLink({ src: "prod-lumi", ts: "2026-11-20T08:30:29+02:00" }),
  opened: logFilters("#/server/logs?src=prod-lumi&at=2026-11-20T08:30:29%2B02:00"),
  old: [parseHash("#/server/logs?src=prod-lumi&at=1", ids, []), logFilters("#/server/logs?src=prod-lumi&at=1").at],
  bare: logFilters("#/server/logs"), odd: logFilters("#/server/logs?range=2d&level=warn&re=true"),
  api: [logParams({ src: ["prod-lumi"], at: "2026-11-20T08:30:29+02:00", range: "1h", level: "DEBUG" }),
        logParams(f), logParams(f, true)],
  follow: [following({ src: ["a"], range: "1h", at: "" }), following({ src: ["a"], range: "1h", at: "x" }),
           following({ src: ["a"], range: "custom", at: "" }), following({ src: [], range: "1h", at: "" })] }));
""")
    assert got["h"] == ("#/server/logs?src=prod-lumi,dev-ctr&range=custom&from=2026-11-19T21:47:08%2B02:00"
                        "&to=2026-11-19T22:04:14%2B02:00&level=WARNING&logger=lumi.tools&q=time%20out%7C429&re=1")
    assert got["back"] == {
        "src": ["prod-lumi", "dev-ctr"], "range": "custom", "from": "2026-11-19T21:47:08+02:00",
        "to": "2026-11-19T22:04:14+02:00", "level": "WARNING", "logger": "lumi.tools", "q": "time out|429", "re": True,
        "at": ""}  # the round trip
    assert got["parsed"] == {"view": "logs"}
    assert got["link"] == "#/server/logs?src=prod-lumi&at=2026-11-20T08:30:29%2B02:00"
    assert got["opened"]["src"] == ["prod-lumi"] and got["opened"]["at"] == "2026-11-20T08:30:29+02:00"
    assert got["old"] == [{"view": "logs"}, "1"]  # the v5.1 deep link still parses
    assert got["bare"]["src"] is None and got["bare"]["range"] == "1h" and got["bare"]["level"] == "DEBUG"
    assert got["odd"]["range"] == "1h" and got["odd"]["level"] == "WARNING" and got["odd"]["re"] is True
    at, query, stream = got["api"]
    assert at == "src=prod-lumi&at=2026-11-20T08%3A30%3A29%2B02%3A00"  # a moment needs no range
    assert "range=custom&from=" in query and "level=WARNING" in query and "regex=true" in query
    assert "range" not in stream and "from" not in stream and "q=time+out%7C429" in stream
    assert got["follow"] == [True, False, False, False]


def test_v5_3_logs_around_opens_the_explorer_on_the_incidents_span(tmp_path):
    answers = _incident_answers(tmp_path)
    got = _node_eval(_incident_script(answers, _consts("LOG_INSTANCE_SOURCES", "LOG_FIRST_SOURCES")
                                      + _func("logDefaults") + _func("isoLocal") + _func("incidentLogs") + """
let opened = null;
const openLogs = (f) => { opened = f; };
const panel = incidentPanel(one, Date.parse(one.end) + 60000);
panel.all().find((n) => n.tag === "button" && n.textContent.includes("Logs around")).on.click();
const ongoing = incidentLogs({ ...one, end: null, ongoing: true });
console.log(JSON.stringify({ opened, start: one.start, end: one.end, ongoing: [ongoing.from, ongoing.to] }));
"""))
    f = got["opened"]
    from datetime import datetime, timedelta

    at = datetime.fromisoformat
    assert f["src"] == ["dev-lumi", "dev-mood", "dev-tg-in", "dev-tg-out", "dev-ctr"]  # its instance's five
    assert f["range"] == "custom" and f["at"] == "" and f["q"] == ""
    assert at(f["from"]) == at(got["start"]) - timedelta(minutes=5)  # "±5 min", as the button says
    assert at(f["to"]) == at(got["end"]) + timedelta(minutes=5)
    assert got["ongoing"][1] == "" and at(got["ongoing"][0]) == at(got["start"]) - timedelta(minutes=5)  # until now


def test_v5_3_an_opened_fold_takes_the_lines_between_its_neighbours():
    got = _node_eval(_func("spliceGap") + """
const A = { ts: "t1", src: "s", logger: "l", message: "a" }, B = { ts: "t5", src: "s", logger: "l", message: "b" };
const gap = { gap: 3 };
const rows = [A, gap, B];
const line = (m, ts) => ({ ts, src: "s", logger: "l", message: m, match: false, at: false });
const whole = spliceGap(rows, gap, A, B, { rows: [line("a0", "t1"), { ...A }, line("x", "t2"), line("y", "t3"), line("z", "t4"), { ...B }],
                                          more: false });
const cut = spliceGap(rows, gap, A, B, { rows: [line("y", "t3"), line("z", "t4"), { ...B }], more: true });
console.log(JSON.stringify({ whole: whole.map((r) => r.message || `gap ${r.gap}`),
                             cut: cut.map((r) => r.message || `gap ${r.gap}`) }));
""")
    assert got["whole"] == ["a", "x", "y", "z", "b"]  # the line at the neighbour's own second before it stays out
    assert got["cut"] == ["a", "gap 1", "y", "z", "b"]  # a cut answer keeps the rest folded


def test_v5_3_review_15_a_fold_clicked_twice_opens_once(tmp_path):
    got = _node_eval(_logs_script(_logs_answers(tmp_path), """
(async () => {
  Object.assign(logv, { src: A.every.split(","), range: "24h", q: "kettle" });
  await renderLogs();
  const g = logv.data.rows.find((r) => "gap" in r);
  const before = logv.data.rows.length;
  const rows0 = logv.data.rows, once = spliceGap(rows0, { gap: 1 }, null, null, { rows: [] });
  await Promise.all([openGap(g), openGap(g)]);  // a double click: two answers for one fold
  const keys = logv.data.rows.filter((r) => !("gap" in r)).map((r) => `${r.ts}|${r.src}|${r.message}`);
  console.log(JSON.stringify({ before, after: logv.data.rows.length, dupes: keys.length - new Set(keys).size,
                               gone: !logv.data.rows.includes(g), same: once === rows0 }));
})();
"""))
    assert got["gone"] and got["dupes"] == 0 and got["same"]  # opened once; a fold not in the rows changes nothing


def test_v5_3_review_16_the_stream_opens_at_the_newest_second_and_drops_the_lines_held_once(tmp_path):
    """The page sends the newest second it holds (`after`); the stream's first answer repeats that second, so the lines
    already here are dropped once — a new line with the same words later still shows."""
    got = _node_eval(_logs_script(_logs_answers(tmp_path), """
(async () => {
  Object.assign(logv, { src: ["dev-lumi", "box-deploy"], range: "24h" });
  await renderLogs();
  const stream = requests.filter((r) => r.startsWith("/api/logs/stream"));
  const after = new URLSearchParams(stream[0].split("?")[1]).get("after");
  const ts = "2026-11-10T15:00:00+02:00", r = (m, t = ts) => ({ ts: t, src: "dev-lumi", level: "INFO", message: m });
  let e = noteEdge([r("a"), r("a"), r("b"), { ts, src: "dev-lumi", cont: true, traceback: ["x"] }], null);
  const replay = { ms: e.ms, keys: new Map(e.keys) };
  const first = dropHeld([r("a"), r("a"), r("a"), r("b"), r("c"), r("d", "2026-11-10T15:00:01+02:00")], replay);
  e = noteEdge([r("z", "2026-11-10T14:59:00+02:00")], e);  // an older line moves nothing
  console.log(JSON.stringify({ after, to: logv.data.to, edge: logv.edge.ts, first: first.map((x) => x.message),
                               keys: [...e.keys.entries()], ets: e.ts, nothing: dropHeld([r("a")], null).length }));
})();
"""))
    assert got["after"] == got["to"] == got["edge"]  # the answer's end: lines written after it still come
    assert got["first"] == ["a", "c", "d"]  # two "a" and the "b" were here; a third "a" is new
    assert got["ets"] == "2026-11-10T15:00:00+02:00" and got["keys"] == [["dev-lumi||INFO|a", 2], ["dev-lumi||INFO|b", 1]]
    assert got["nothing"] == 1


def test_v5_3_the_logs_view_spans_both_instances_and_the_old_controls_are_gone():
    js = _js()
    nav = js[js.index("const NAV = {"):js.index("const BODY")]
    assert '{ id: "logs", label: "nav.views.logs", icon: "scroll", both: true, section: "logs" }' in nav
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<section id="logs" class="view" hidden></section>' in html
    assert "log-lines" not in html and "log-go" not in js and "#log-" not in js
    assert "logs: renderLogs" in js and "/api/logs?instance=" not in js  # the v2.10 form is the server's, kept for old callers
    strings = _strings()
    for r in ("1h", "6h", "24h", "custom"):  # the template keys the scan above can't see
        assert _has(strings, f"logs.ranges.{r}")
    assert _has(strings, "logs.from") and _has(strings, "logs.to")
    assert "innerHTML" not in js


# --- v5.3 LUMI-356: the Alerts view, and the firing alerts on the Overview and the strip ----------------------------

ALERT_RULES = """rules:
  - {id: any-check-red, kind: check, scope: [prod, dev], severity: critical}
  - {id: restart, kind: container, scope: [prod, dev], event: restart_or_oom, severity: warning, repeat_min: 30,
     quiet: "01:00-08:00"}
  - {id: tools, kind: log, scope: [prod], logger: lumi.tools, count: 3, window_min: 10}
  - {id: cost, kind: usage, scope: [lili], measure: cost_today, over: 5, severity: info}
  - {id: brief, kind: schedule, scope: [lili, prod], row: morning-brief, hours: 26, between: "08:00-23:30"}
  - {id: disk, kind: check, scope: [box], check: disk, 'on': false, severity: critical}
"""
TOOLS = {"id": "tools", "kind": "log", "scope": ["prod"], "logger": "lumi.tools", "count": 3, "window_min": 10}


def _alerts_answers(tmp_path):
    """The real answers of the alerts world: dev's server dies (OOM) — two rules fire on dev, one message —, the
    restart acknowledged, the check rule snoozed; the view, the history, a back-test, a refused rule, a preview."""
    from datetime import timedelta

    from tests._admin_world import AUTH, alerts_world

    client, _alerts, sender, (_cfg, runner, servers, _health), t, run = alerts_world(tmp_path, ALERT_RULES)
    run()
    died = (t[0] - timedelta(seconds=4)).isoformat(timespec="seconds")
    servers.down.add("dev")
    runner.samples[("dev", "server")] = {"state": "exited", "finished_at": died, "exit_code": 137, "oom_killed": True}
    run()
    assert len(sender.sent) == 1
    view = client.get("/api/alerts", headers=AUTH).json()
    restart = next(f for f in view["firing"] if f["rule"] == "restart")
    assert client.post(f"/api/alerts/firing/{restart['id']}/ack", headers=AUTH).status_code == 200
    assert client.post("/api/alerts/rules/any-check-red/snooze", headers=AUTH, json={"until": "1h"}).status_code == 200
    post = lambda path, body: client.post(path, headers=AUTH, json=body)  # noqa: E731
    refused = post("/api/alerts/backtest", {"rule": TOOLS | {"count": 0}})
    assert refused.status_code == 422
    preview = post("/api/alerts/rules/preview", {"rule": TOOLS | {"count": 5}}).json()
    return {"view": client.get("/api/alerts", headers=AUTH).json(),
            "history": client.get("/api/alerts/history?days=30", headers=AUTH).json(),
            "backtest": post("/api/alerts/backtest", {"rule": TOOLS}).json(), "refused": refused.json()["detail"],
            "preview": preview}


def _alerts_section() -> str:
    js = _js()
    return js[js.index("// --- the Alerts view"):js.index("// --- v2.11 configure")]


ALERT_DOM = """
N.prototype.remove = function () { const p = this.parent; if (p) p.children.splice(p.children.indexOf(this), 1); };
"""


def _alerts_script(answers, body, *, confirm="undefined", apply_error=None):
    """The Alerts view in node over the real answers: api answers by path and records every call (its method and
    body), the confirmation resolves ``confirm``, an apply can be refused."""
    import json

    strings = json.dumps(_strings())
    return (FAKE_DOM + LOG_DOM + ALERT_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
            + f"\nconst STRINGS = {strings};\n"
            + "const clock = (d) => d.toTimeString().slice(0, 8);\nconst pad2 = (n) => String(n).padStart(2, '0');\n"
            + "const dur = (s) => s == null ? '—' : s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;\n"
            + "const state = { view: 'alerts', agents: [{ id: 'lili', name: 'Lili', instances: ['prod', 'dev'] }],"
              " agent: 'lili', instances: ['prod', 'dev'], data: {} };\n"
            + "const SECTION = new N('section'), ROOT = new N('div');\n"
            + "const $ = (sel) => (sel === '#alerts' ? SECTION : sel === '#dialog-root' ? ROOT : null);\n"
            + "const location = { hash: '' };\nconst hashes = [], calls = [], toasts = [], dialogs = [];\n"
            + "const history = { replaceState: (a, b, h) => { hashes.push(h); location.hash = h; } };\n"
            + "const showToast = (m, tone) => toasts.push([m, tone || 'ok']); const renderStrip = () => {};\n"
            + "const renderRail = () => {}; const go = () => {};\n"
            + f"const confirmDialog = async (o) => {{ dialogs.push(o); return {confirm}; }};\n"
            + f"const A = {json.dumps(answers)};\nconst APPLY_ERROR = {json.dumps(apply_error)};\n"
            + """
const api = async (path, opts = {}) => {
  const body = opts.body ? JSON.parse(opts.body) : null;
  calls.push({ path, method: opts.method || "GET", body });
  if (path === "/api/alerts") return A.view;
  if (path.startsWith("/api/alerts/history")) return A.history;
  if (path === "/api/alerts/backtest") { if (body.rule.count === 0) throw new Error(A.refused); return A.backtest; }
  if (path === "/api/alerts/rules/preview") return A.preview;
  if (path === "/api/alerts/rules/apply") { if (APPLY_ERROR) throw new Error(APPLY_ERROR);
                                            return { ...A.view, applied: { id: A.preview.id, words: A.preview.words } }; }
  if (path.endsWith("/snooze")) return { snoozed_until: "2026-11-10T16:01:00+02:00" };
  return {};
};
""" + _view_helpers("t", "el", "plural", "localStamp", "shortTime", "toggleSwitch", "checkLabel", "hashFor")
            + _alerts_section()
            + "\nconst inSection = () => SECTION.all(), inDrawer = () => ROOT.all();\n"
            + "const byClass = (nodes, c) => nodes.filter((n) => (n.className || n.attrs.class || '').split(' ').includes(c));\n"
            + "const texts = (nodes, c) => byClass(nodes, c).map((n) => n.textContent.replace(/\\s+/g, ' ').trim());\n"
            + "const labels = () => inDrawer().filter((n) => n.tag === 'label' && n.parent && n.parent.className === 'field')"
              ".map((n) => n.textContent.replace(/\\s+/g, ' ').trim());\n"
            + "const button = (nodes, text) => nodes.find((n) => n.tag === 'button' && n.textContent.includes(text));\n"
            + body)


def test_v5_3_the_alerts_view_renders_the_firing_the_rules_and_the_history_without_html(tmp_path):
    got = _node_eval(_alerts_script(_alerts_answers(tmp_path), """
(async () => {
  await renderAlerts();
  const nodes = inSection();
  const cards = byClass(nodes, "al-firing");
  const rows = byClass(nodes, "al-rule").filter((r) => !r.className.includes("head"));
  console.log(JSON.stringify({
    heads: texts(nodes, "al-head"), cards: cards.map((c) => c.className),
    titles: texts(nodes, "title"), metas: texts(nodes, "meta"),
    acks: cards.map((c) => { const b = c.all().find((n) => n.tag === "button"); return [b.textContent.trim(), "disabled" in b.attrs]; }),
    rows: rows.map((r) => r.textContent.replace(/\\s+/g, " ").trim()), off: rows.map((r) => r.className.includes("off")),
    chips: rows.map((r) => byClass(r.all(), "inst-tag").map((c) => [c.textContent, c.className])),
    sevs: rows.map((r) => byClass(r.all(), "dot").map((d) => d.className)[0]),
    kinds: rows.map((r) => r.all().find((n) => n.tag === "svg").children.length),
    hist: texts(nodes, "al-hist"), res: byClass(nodes, "res").map((n) => n.className),
    more: texts(nodes, "al-more"), html: [...nodes, ...inDrawer()].some((n) => "innerHTML" in n.attrs) }));
})();
"""))
    firing, rules, history = got["heads"]
    assert firing.startswith("Firing 2 firing · 1 acknowledged")
    assert rules.startswith("Rules 5 on · 1 off") and rules.endswith("New rule")
    assert history.startswith("History sent and held, and why · 30 days")
    assert got["cards"] == ["al-firing bad", "al-firing warn"]  # critical red, warning amber
    assert got["titles"][0].startswith("server (") and "OOM killed" in got["titles"][1]
    check, restart = got["metas"]
    assert check.startswith("critical · firing since ") and " · sent " in check and " to Telegram" in check
    assert "snoozed until " in check and check.endswith("rule “any check red”")
    assert restart.startswith("warning · ") and restart.endswith("rule “a restart or an OOM kill”")
    assert got["acks"][0] == ["Acknowledge", False] and got["acks"][1][0].startswith("Acknowledged ")
    assert got["acks"][1][1] is True  # acknowledged: the button stays, disabled
    rows = got["rows"]
    assert rows[0].startswith("check any check red") and "critical" in rows[0] and "dev ·" in rows[0]
    assert "snoozed until" in rows[0]
    assert rows[1].startswith("container a restart or an OOM kill") and "01:00–08:00" in rows[1]
    assert rows[2].startswith("log ERROR from lumi.tools, 3 times in 10 minutes") and rows[2].endswith("never")
    assert rows[3].startswith("usage today’s cost over $5.00") and rows[4].startswith("schedule no firing of morning-brief")
    assert got["off"] == [False, False, False, False, False, True]
    assert got["chips"][0] == [["prod", "inst-tag prod"], ["dev", "inst-tag"]]
    assert got["chips"][3] == [["Lili", "inst-tag agent"]] and got["chips"][4] == [["Lili", "inst-tag agent"], ["prod", "inst-tag prod"]]
    assert got["chips"][5] == [["box", "inst-tag box"]]
    assert got["sevs"] == ["dot bad", "dot warn", "dot warn", "dot info", "dot warn", "dot bad"]
    assert all(n == 1 for n in got["kinds"])  # every kind's icon is inlined (a path drawn)
    assert any("dev a restart or an OOM kill sent — Telegram" in h for h in got["hist"])  # no reason: sent
    assert all("res sent" == r for r in got["res"])
    assert got["more"] == ["Show 90 days"] and got["html"] is False


def test_v5_3_the_firing_cards_actions_call_their_routes(tmp_path):
    got = _node_eval(_alerts_script(_alerts_answers(tmp_path), """
(async () => {
  await renderAlerts();
  const first = byClass(inSection(), "al-firing")[0];
  await button(first.all(), "Acknowledge").on.click();
  button(byClass(inSection(), "al-firing")[0].all(), "Snooze").on.click();
  const menu = texts(inSection(), "al-snooze-row");
  await button(byClass(inSection(), "al-snooze")[0].all(), "1 hour").on.click();
  await button(byClass(inSection(), "al-firing")[1].all(), "Mute rule").on.click();
  const sw = inSection().find((n) => n.attrs.role === "switch" && n.attrs["aria-checked"] === "false");
  await sw.on.click();
  console.log(JSON.stringify({ menu, posts: calls.filter((c) => c.method === "POST").map((c) => [c.path, c.body]),
    toasts, snoozeOpen: byClass(inSection(), "al-snooze").length }));
})();
"""))
    assert got["menu"][0].startswith("1 hour until ") and got["menu"][1] == "Until the morning 08:00"
    posts = [p for p, _ in got["posts"]]
    assert posts[0].startswith("/api/alerts/firing/") and posts[0].endswith("/ack")
    assert got["posts"][1] == ["/api/alerts/rules/any-check-red/snooze", {"until": "1h"}]
    assert posts[2] == "/api/alerts/rules/restart/mute" and posts[3] == "/api/alerts/rules/disk/on"
    assert got["toasts"][1][0].startswith("Snoozed — its messages are held until ")  # the answer's time, local
    assert got["toasts"][3] == ["Rule on — disk red", "ok"] and len(got["toasts"]) == 4
    assert got["snoozeOpen"] == 0


def test_v5_3_the_rule_drawer_draws_each_kinds_fields_and_back_tests_the_rule(tmp_path):
    got = _node_eval(_alerts_script(_alerts_answers(tmp_path), """
(async () => {
  await renderAlerts();
  openRule(null);
  await new Promise((r) => setTimeout(r, 0));
  const out = { title: texts(inDrawer(), "ed-head")[0], id: alv.ed.rule.id, bt: texts(inDrawer(), "ed-backtest")[0], kinds: {} };
  for (const k of ALERT_KINDS) {
    inDrawer().find((n) => n.tag === "input" && n.attrs.name === "rule-kind" && n.attrs.value === k).on.change();
    out.kinds[k] = { labels: labels(), rule: JSON.parse(JSON.stringify(alv.ed.rule)),
                     chips: byClass(inDrawer(), "ed-chip").map((c) => [c.textContent.trim(), c.attrs["aria-pressed"]]) };
  }
  // usage: a click on prod leaves dev alone → the rule narrows to dev (v5.4: back from the change kind first)
  inDrawer().find((n) => n.tag === "input" && n.attrs.name === "rule-kind" && n.attrs.value === "usage").on.change();
  button(inDrawer(), "prod").on.click();
  out.narrowed = alv.ed.rule.scope;
  // an invalid count: the line says why, naming the field
  inDrawer().find((n) => n.tag === "input" && n.attrs.name === "rule-kind" && n.attrs.value === "log").on.change();
  inDrawer().find((n) => n.tag === "input" && n.attrs.name === "count").on.input({ target: { value: "0" } });
  await runBacktest();
  out.refused = texts(inDrawer(), "ed-backtest")[0];
  out.backtests = calls.filter((c) => c.path === "/api/alerts/backtest").length;
  closeRule();
  out.closed = ROOT.children.length;
  console.log(JSON.stringify(out));
})();
"""))
    assert got["title"].startswith("New rule") and got["id"] == "log-1"
    assert got["bt"].startswith("In the last 7 days this would ")
    k = got["kinds"]
    assert k["check"]["labels"][:6] == ["Id", "Kind", "Check", "Turns", "For at least (min)", "Instances"]
    assert k["log"]["labels"][2:7] == ["Logger", "Level at least", "Text or regex · optional", "Times", "Within (min)"]
    assert k["usage"]["labels"][2:5] == ["Measure", "Over", "Agent"]
    assert k["container"]["labels"][2:5] == ["Event", "Held for (min)", "Containers · none chosen: all of them"]
    assert k["schedule"]["labels"][2:6] == ["Row", "No firing in (h)", "Between", "and"]
    for name, kind in k.items():
        assert kind["labels"][-6:] == ["Instances", "Severity", "Quiet from", "Quiet until", "Remind every (min) · 0 = once",
                                       "At most one message in (min)"] or name == "change"
    # v5.4 (LUMI-359): the change kind — its sources, no reminder field, info by default
    assert k["change"]["labels"][2:] == ["Sources", "Instances", "Severity", "Quiet from", "Quiet until",
                                         "At most one message in (min)"]
    assert k["change"]["rule"] | {"id": "x"} == {
        "id": "x", "kind": "change", "on": True, "scope": ["prod", "dev"], "severity": "info", "quiet": None,
        "rate_limit_min": 10, "repeat_min": 0, "muted": False, "sources": ["panel", "outside", "agent", "docker"]}
    assert k["change"]["chips"] == [["panel", "true"], ["outside", "true"], ["agent", "true"], ["docker", "true"],
                                    ["window", "false"], ["prod", "true"], ["dev", "true"]]
    assert k["schedule"]["rule"]["severity"] == "warning"
    assert k["check"]["chips"] == [["prod", "false"], ["dev", "true"], ["box", "false"]]  # a new rule starts on dev
    assert k["usage"]["chips"] == [["prod", "true"], ["dev", "true"]] and k["usage"]["rule"]["scope"] == ["lili"]
    assert k["usage"]["rule"]["id"] == "usage-1" and k["usage"]["rule"]["over"] is None  # a fresh id per kind
    # from the usage rule (its agent's instances, summed) the container rule takes both instances
    assert k["container"]["rule"] | {"id": "x"} == {
        "id": "x", "kind": "container", "on": True, "scope": ["prod", "dev"], "severity": "warning", "quiet": None,
        "rate_limit_min": 10, "repeat_min": 0, "muted": False, "event": "restart_or_oom", "services": [], "window_min": 10}
    assert got["narrowed"] == ["lili", "dev"]
    assert got["refused"].startswith("Not checked — ") and "count" in got["refused"]
    assert got["backtests"] >= 2 and got["closed"] == 0


def test_v5_4_the_drawer_edits_a_change_rule_and_its_backtest_counts_messages(tmp_path):
    """LUMI-359: the change form — the source chips (window added, one taken off), no reminder field, the rule's own
    severity kept once chosen; the back-test line counts messages; the preview and the apply carry the sources."""
    got = _node_eval(_alerts_script(_alerts_answers(tmp_path), """
(async () => {
  await renderAlerts();
  openRule(null);
  await new Promise((r) => setTimeout(r, 0));
  inDrawer().find((n) => n.tag === "input" && n.attrs.name === "rule-kind" && n.attrs.value === "change").on.change();
  button(inDrawer(), "window").on.click();
  button(inDrawer(), "docker").on.click();
  inDrawer().find((n) => n.tag === "input" && n.attrs.name === "rule-sev" && n.attrs.value === "critical").on.change();
  A.backtest = { ...A.backtest, rule: { kind: "change" }, fired: 2, approximate: 0, notes: [],
                 firings: [{ since: "2026-11-09T10:00:00+02:00", scope: "dev" }, { since: "2026-11-10T09:00:00+02:00", scope: "prod" }] };
  await runBacktest();
  const bt = texts(inDrawer(), "ed-backtest")[0];
  const notes = texts(inDrawer(), "ed-note");
  const repeat = inDrawer().some((n) => n.tag === "input" && n.attrs.name === "repeat_min");
  await saveRule(false);
  console.log(JSON.stringify({ bt, notes, repeat, sent: calls.filter((c) => c.path === "/api/alerts/rules/preview")[0].body.rule }));
})();
"""))
    assert got["bt"].startswith("In the last 7 days this would have sent 2 messages: ")
    assert "A change has no reminder." in got["notes"] and got["repeat"] is False
    assert any(n.startswith("One message per instance and run naming what changed") for n in got["notes"])
    assert got["sent"]["kind"] == "change" and got["sent"]["sources"] == ["panel", "outside", "agent", "window"]
    assert got["sent"]["severity"] == "critical" and got["sent"]["repeat_min"] == 0


def test_v5_3_saving_a_rule_previews_the_diff_then_applies_with_its_hash(tmp_path):
    answers = _alerts_answers(tmp_path)
    flow = """
(async () => {
  await renderAlerts();
  openRule(A.view.rules.find((r) => r.id === "tools"));
  inDrawer().find((n) => n.tag === "input" && n.attrs.name === "count").on.input({ target: { value: "5" } });
  const hash = location.hash;
  await saveRule(false);
  const d = dialogs[0];
  console.log(JSON.stringify({ hash, calls: calls.filter((c) => c.path.startsWith("/api/alerts/rules")).map((c) => [c.path, c.body]),
    title: d.title, instance: d.instance, typed: "typed" in d, body: d.body.textContent.replace(/\\s+/g, " "),
    adds: byClass(d.body.all(), "add").map((n) => n.textContent), dels: byClass(d.body.all(), "del").map((n) => n.textContent),
    toasts, open: !!alv.ed, drawer: ROOT.children.length, error: alv.ed ? alv.ed.error : null,
    edError: texts(inDrawer(), "ed-error"), after: location.hash }));
})();
"""
    ok = _node_eval(_alerts_script(answers, flow))
    assert ok["hash"] == "#/server/alerts?rule=tools"  # the opened rule rides the hash
    (preview, sent), (apply, applied) = ok["calls"]
    assert preview == "/api/alerts/rules/preview" and sent["rule"]["count"] == 5 and "words" not in sent["rule"]
    assert apply == "/api/alerts/rules/apply" and applied == {"rule": sent["rule"], "hash": answers["preview"]["hash"]}
    assert ok["title"] == "Save the rule tools?" and ok["instance"] == "box" and ok["typed"] is False
    assert "ERROR from lumi.tools, 5 times in 10 minutes" in ok["body"]
    assert any("count: 5" in a for a in ok["adds"]) and any("count: 3" in d for d in ok["dels"])
    assert ok["toasts"] == [["Rule tools saved — it applies from the next check", "ok"]]
    assert ok["open"] is False and ok["drawer"] == 0 and ok["after"] == "#/server/alerts"

    stale = _node_eval(_alerts_script(answers, flow, apply_error="alerts.yaml changed since the preview — preview again"))
    assert stale["open"] is True and stale["drawer"] == 1 and stale["edError"] == ["alerts.yaml changed since the preview — preview again"]
    assert stale["toasts"] == []

    cancelled = _node_eval(_alerts_script(answers, flow, confirm="null"))
    assert [c[0] for c in cancelled["calls"]] == ["/api/alerts/rules/preview"]  # nothing applied
    assert cancelled["edError"] == ["Cancelled — alerts.yaml not changed."]


def test_v5_3_the_back_test_line_says_how_often_and_where_it_is_approximate():
    import json

    script = ("const clock = (d) => d.toTimeString().slice(0, 8);\nconst pad2 = (n) => String(n).padStart(2, '0');\n"
              f"const STRINGS = {json.dumps(_strings())};\n"
              "const state = { agents: [{ id: 'lili', name: 'Lili', instances: ['prod', 'dev'] }] };\n"
              + "".join(_func(n) for n in ("t", "plural", "shortTime", "agentLabel", "backtestText")) + """
const f = (since, scope) => ({ since, until: null, scope });
console.log(JSON.stringify([
  backtestText({ days: 7, fired: 0, firings: [], notes: [] }),
  backtestText({ days: 7, fired: 1, firings: [f("2026-11-03T08:31:00+02:00", "prod")], notes: [] }),
  backtestText({ days: 7, fired: 5, approximate: true, notes: ["the model's hourly failures aren't replayed"],
                 firings: [f("2026-11-03T08:31:00+02:00", "dev"), f("2026-11-04T08:31:00+02:00", "lili"),
                           f("2026-11-05T08:31:00+02:00", "dev")] }),
  backtestText({ error: "rule (x): count = 0 — a whole number 1–10000" }), backtestText(null)]));
""")
    none, once, many, bad, loading = _node_eval(script)
    assert none == "In the last 7 days this would not have fired."
    assert once.startswith("In the last 7 days this would have fired once: ") and once.endswith(" on prod")
    assert many.startswith("In the last 7 days this would have fired 5 times: ") and " on Lili" in many
    assert "and 2 more" in many and "approximate — part of it from the hourly rows" in many
    assert many.endswith("the model's hourly failures aren't replayed")
    assert bad == "Not checked — rule (x): count = 0 — a whole number 1–10000"
    assert loading == "Replaying the last 7 days…"


def test_v5_3_the_strip_the_rail_and_the_overview_read_the_firing_alerts(tmp_path):
    import json

    view = _alerts_answers(tmp_path)["view"]
    got = _node_eval("const TONE = { green: 'ok', amber: 'warn', red: 'bad', off: 'off' };\n" + _whole("runStart")
                     + _whole("openIncidents") + _whole("attentionItems") + _whole("railBadges")
                     + f"\nconst alerts = {json.dumps(view)};\n" + """
const dev = alerts.firing.find((f) => f.rule === "any-check-red");
const incidents = { incidents: [{ id: dev.incident, instance: "dev", ongoing: true, start: "t0", checks: ["server"] }] };
console.log(JSON.stringify({ alone: attentionItems({ instances: {} }, { instances: [] }, null, alerts),
  folded: attentionItems({ instances: {} }, { instances: [] }, incidents, alerts),
  badges: railBadges({ instances: {} }, { instances: [] }, null, alerts),
  warnOnly: railBadges({}, {}, null, { firing: [{ severity: "warning" }] }), none: railBadges({}, {}, null, { firing: [] }) }));
""")
    assert [(i["inst"], i["kind"], i["tone"], i["to"]) for i in got["alone"]] == [
        ("dev", "alert", "bad", "alerts"), ("dev", "alert", "warn", "alerts")]  # critical first
    assert [i["kind"] for i in got["folded"]] == ["incident"]  # the open incident names its alerts
    assert got["badges"]["alerts"] == {"n": 2, "tone": "bad"}
    assert got["warnOnly"] == {"alerts": {"n": 1, "tone": "warn"}} and got["none"] == {}

    answers = _incident_answers(tmp_path / "inc")
    card = _node_eval(_incident_script(answers, f"state.agents = [{{ id: 'lili', name: 'Lili', instances: ['prod', 'dev'] }}];\n"
                                       f"const alerts = {json.dumps(view)};\n" + """
const dev = overview.instances.find((i) => i.name === "dev"), prod = overview.instances.find((i) => i.name === "prod");
const quiet = { incidents: [] };
const c = instanceCard(dev, alerts, quiet), p = instanceCard(prod, alerts, quiet);
const off = instanceCard(dev, { ...alerts, rules: alerts.rules.map((r) => ({ ...r, on: false })) }, quiet);
const metric = (card) => card.all().filter((n) => n.className === "metric")[1];
const banner = c.all().find((n) => (n.className || "").startsWith("banner"));
console.log(JSON.stringify({ dev: metric(c).textContent, prod: metric(p).textContent, off: metric(off).textContent,
  devTone: metric(c).all().find((n) => (n.className || "").startsWith("v ")).className,
  banner: banner ? [banner.className, banner.textContent] : null }));
"""))
    assert card["dev"].startswith("Alerts 2") and "firing — the admin bot told you" in card["dev"]
    assert card["prod"].startswith("Alerts 0") and "none firing" in card["prod"]
    assert card["off"].startswith("Alerts —") and "alerts off" in card["off"]  # no rule that is on covers it
    assert card["devTone"] == "v bad"
    kind, text = card["banner"]  # no incident, no red check: the alert's own banner, red (critical), to Alerts
    assert kind == "banner bad" and "rule “any check red”" in text and text.endswith("Open Alerts")


def test_v5_3_the_alerts_view_is_in_the_rail_its_lists_are_the_servers_and_every_key_exists():
    from admin import containers as ct
    from admin import health as hl
    from admin import logs as lg
    from admin import rules as rl

    js = _js()
    nav = js[js.index("const NAV = {"):js.index("const BODY")]
    assert ('{ id: "alerts", label: "nav.views.alerts", icon: "bell-simple-ringing", both: true, section: "alerts" }'
            in nav) and nav.index('id: "logs"') < nav.index('id: "alerts"') < nav.index('name: "nav.groups.configuration"')
    assert "alerts: renderAlerts" in js
    assert '<section id="alerts" class="view" hidden></section>' in (STATIC / "index.html").read_text(encoding="utf-8")
    assert "alertQuery(def.id)" in _whole("go") and "ruleHashId(location.hash)" in _whole("applyHash")
    assert "alv.open = ruleHashId(location.hash)" in _whole("enterApp")  # a rule's link opens it on the first load
    assert 'if (def.id !== "alerts" && alv.ed) closeRule();' in _whole("renderView")
    assert "if (alv.ed) closeRule();" in _whole("logout")
    assert '"alerts"' in _whole("tick")  # refreshed with the Overview, Health and Incidents
    got = _node_eval(_consts("ALERT_KINDS", "ALERT_KIND_ICON", "ALERT_SEVERITIES", "ALERT_CHECKS", "ALERT_LEVELS",
                             "ALERT_TURNS", "ALERT_MEASURES", "ALERT_EVENTS", "ALERT_SERVICES", "ALERT_FIELDS",
                             "ALERT_EVENT_FIELDS", "ALERT_WHAT") + _whole("parseHash") + _whole("ruleHashId") + """
console.log(JSON.stringify({ kinds: ALERT_KINDS, icons: ALERT_KIND_ICON, sev: ALERT_SEVERITIES, checks: ALERT_CHECKS,
  levels: ALERT_LEVELS, turns: ALERT_TURNS, measures: ALERT_MEASURES, events: ALERT_EVENTS, services: ALERT_SERVICES,
  fields: ALERT_FIELDS, eventFields: ALERT_EVENT_FIELDS, what: ALERT_WHAT,
  parsed: parseHash("#/server/alerts?rule=tools", { server: ["logs", "alerts"], agent: [] }, []),
  ids: [ruleHashId("#/server/alerts?rule=tools"), ruleHashId("#/server/alerts"), ruleHashId("#/server/alerts?rule=a%2Db")] }));
""")
    assert got["kinds"] == list(rl.KINDS) and sorted(got["sev"]) == sorted(rl.SEVERITIES)
    assert got["checks"] == list(hl.CHECKS) and got["levels"] == list(lg.LEVELS) and got["services"] == list(ct.SERVICES)
    assert got["turns"] == list(rl.TURNS) and got["measures"] == list(rl.USAGE_MEASURES)
    assert got["events"] == list(rl.CONTAINER_EVENTS)
    assert {k: v for k, v in got["fields"].items() if k != "container"} == {
        k: v for k, v in rl.FIELDS.items() if k != "container"}
    for event, keep in rl.EVENT_FIELDS.items():  # each event keeps exactly the server's fields
        assert sorted(("event", "services", *got["eventFields"][event])) == sorted(keep), event
    assert got["parsed"] == {"view": "alerts"} and got["ids"] == ["tools", None, "a-b"]
    icons = (STATIC / "icons.js").read_text(encoding="utf-8")
    for name in [*got["icons"].values(), "bell-simple-slash", "moon", "pencil-simple", "trash", "clock-counter-clockwise"]:
        assert f'"{name}": "M' in icons, name
    strings = _strings()
    dynamic = ([f"alerts.kinds.{k}" for k in rl.KINDS] + [f"alerts.severity.{s}" for s in rl.SEVERITIES]
               + [f"alerts.measures.{m}" for m in rl.USAGE_MEASURES] + [f"alerts.events.{e}" for e in rl.CONTAINER_EVENTS]
               + [f"alerts.cols.{c}" for c in ("on", "kind", "condition", "scope", "severity", "quiet", "lastFired")]
               + [f"alerts.result.{r}" for r in ("sent", "held", "notSent")]
               + [f"alerts.what.{w}" for w in got["what"].values()] + ["alerts.firingCountOne", "alerts.backtest.firedOne"])
    missing = [k for k in dynamic if not _has(strings, k)]
    assert not missing, missing
    assert "innerHTML" not in js and "{time}" in strings["alerts"]["quietNote"]  # sent when the quiet hours end


# --- v5.4 LUMI-360: the Audit view, the Overview's deploys and changes, Settings' "changed outside" -----------------

SAFARI = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
          "Version/18.1 Safari/605.1.15")
NEW_KEY = "sk-NEW-PANEL-KEY-000111"


def _audit_answers(tmp_path):
    """The real answers over a day of every source: a panel apply and a secret set (from Safari), a refused prod
    restart, the setting edited by hand, a deploy of dev, a window rename; the chain unverified, verified, paged and
    then broken by a hand edit of one line."""
    import json

    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, build_world

    app, cfg, _runner, *_ = build_world(tmp_path)
    client = TestClient(app, headers={"User-Agent": SAFARI})
    watchers = app.state.watchers
    watchers.run()  # seeds
    changes = {"persona.think_show": "open"}
    pv = client.post("/api/settings/dev/preview", headers=AUTH, json={"changes": changes}).json()
    assert client.post("/api/settings/dev/apply", headers=AUTH,
                       json={"changes": changes, "hashes": pv["hashes"]}).status_code == 200
    assert client.post("/api/secrets/dev", headers=AUTH,
                       json={"key": "providers.anthropic_api_key", "value": NEW_KEY}).status_code == 200
    assert client.post("/api/services/prod/server/restart", headers=AUTH, json={}).status_code == 409
    watchers.run()
    dev = cfg.instance("dev")
    path = dev.root / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("think_show: open", "think_show: debug"), encoding="utf-8")
    with (cfg.agent_lock.parent / "deploy.log").open("a", encoding="utf-8") as fh:
        fh.write("2026-11-10 14:50:00 dev: deploying sha-6b80895 as sha-6b80895 (was sha-1c2e004, containers)\n"
                 "2026-11-10 14:51:00 dev: sha-6b80895 is live — the smoke is green\n")
    with (dev.data / "actions.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": "2026-11-10T14:55:00+02:00", "action": "rename", "path": "notes/a.md",
                             "to": "notes/b.md", "client": "Lili.app"}) + "\n")
    watchers.run()
    get = lambda p: client.get(p, headers=AUTH).json()  # noqa: E731
    out = {"unverified": get("/api/audit"), "events": get("/api/events?hours=24")}
    out["verify"] = client.post("/api/audit/verify", headers=AUTH).json()
    out["intact"] = get("/api/audit")
    out["first"] = get("/api/audit?limit=3")
    out["rest"] = get(f"/api/audit?before={out['first']['entries'][-1]['hash']}")
    log = cfg.home / "audit.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace('"dev"', '"dEv"', 1)  # a hand edit of the second line
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out["brokenVerify"] = client.post("/api/audit/verify", headers=AUTH).json()
    out["broken"] = get("/api/audit")
    return out


def _audit_section() -> str:
    js = _js()
    return js[js.index("// --- the Audit view"):js.index("// --- sign in / out")]


AUDIT_DOM = """
N.prototype.remove = function () { const p = this.parent; if (p) p.children.splice(p.children.indexOf(this), 1); };
N.prototype.click = function () { clicks.push(this.attrs.download); };
document.body = new N("body");
"""


def _audit_script(answers, body):
    """The Audit view in node over the real answers: api answers /api/audit by MODE (a page after ``before``: the
    rest), the verify by VERIFY; fetch serves an export as a blob; every call, hash, toast and download recorded."""
    import json

    strings = json.dumps(_strings())
    return (FAKE_DOM + LOG_DOM + "const clicks = [];\n" + AUDIT_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
            + f"\nconst STRINGS = {strings};\n"
            + "const clock = (d) => d.toTimeString().slice(0, 8);\nconst pad2 = (n) => String(n).padStart(2, '0');\n"
            + "const state = { view: 'audit', agents: [{ id: 'lili', name: 'Lili', instances: ['prod', 'dev'] }],"
              " agent: 'lili', instances: ['prod', 'dev'], token: 'TOKEN-XYZ-123' };\n"
            + "const SECTION = new N('section');\nconst $ = (sel) => (sel === '#audit' ? SECTION : null);\n"
            + "const location = { hash: '' };\nconst hashes = [], calls = [], toasts = [], fetches = [], blobs = [];\n"
            + "const history = { replaceState: (a, b, h) => { hashes.push(h); location.hash = h; } };\n"
            + "const showToast = (m, tone) => toasts.push([m, tone || 'ok']); const logout = () => {};\n"
            + "const retryNow = () => {}; const go = () => {};\n"
            + "URL.createObjectURL = (b) => { blobs.push(b); return 'blob:1'; }; URL.revokeObjectURL = () => {};\n"
            + f"const A = {json.dumps(answers)};\nlet MODE = 'unverified', VERIFY = 'verify';\n"
            + """
const api = async (path, opts = {}) => {
  calls.push({ path, method: opts.method || "GET" });
  if (path === "/api/audit/verify") return A[VERIFY];
  if (path.includes("before=")) return A.rest;
  return A[MODE];
};
const fetch = async (url, opts = {}) => {
  fetches.push({ url, auth: (opts.headers || {}).Authorization });
  return { ok: true, status: 200, blob: async () => "BLOB",
           headers: { get: () => 'attachment; filename="lumi-audit-20261110-150000.csv"' } };
};
const flush = () => new Promise((r) => setTimeout(r, 0));
const byClass = (nodes, c) => nodes.filter((n) => (n.className || "").split(" ").includes(c));
const texts = (nodes, c) => byClass(nodes, c).map((n) => n.textContent.replace(/\\s+/g, " ").trim());
const button = (text) => SECTION.all().find((n) => n.tag === "button" && n.textContent.includes(text));
const banner = () => { const b = byClass(SECTION.all(), "au-banner")[0];
  return { cls: b.className, title: texts(b.all(), "title")[0], meta: texts(b.all(), "meta")[0] }; };
""" + _view_helpers("t", "el", "plural", "shortTime", "emptyState", "errorState", "hashFor", "isoLocal", "feedKeys",
                    "exitText", "shortRef", "feedRow")
            + _audit_section() + body)


def test_v5_4_the_audit_view_renders_the_banner_s_three_states_the_entries_and_an_opened_one_without_html(tmp_path):
    answers = _audit_answers(tmp_path)
    got = _node_eval(_audit_script(answers, """
(async () => {
  const states = {};
  for (const mode of ["unverified", "intact", "broken"]) { MODE = mode; await renderAudit(); states[mode] = banner(); }
  MODE = "intact";
  await renderAudit();
  const rows = () => byClass(SECTION.all(), "au-row");
  const open = (pick) => { rows().find(pick).on.click(); };
  open((r) => r.textContent.includes("outside change"));
  open((r) => r.textContent.includes("secret set"));
  open((r) => r.textContent.includes("deploy agent"));
  open((r) => r.textContent.includes(" settings ") && r.textContent.includes("panel"));
  const opened = byClass(SECTION.all(), "au-open").map((o) => ({
    diff: byClass(o.all(), "au-diff")[0].children.map((d) => [d.className, d.children.map((c) => c.textContent).join("")]),
    meta: byClass(o.all(), "au-meta")[0].children.map((m) => m.children.map((c) => c.textContent)) }));
  console.log(JSON.stringify({ states, opened,
    head: texts(SECTION.all(), "au-head")[0], count: texts(SECTION.all(), "au-count")[0],
    rows: rows().map((r) => r.textContent.replace(/\\s+/g, " ").trim()),
    res: rows().map((r) => byClass(r.all(), "res")[0].className),
    expanded: rows().map((r) => r.attrs["aria-expanded"]),
    text: SECTION.textContent, html: SECTION.all().some((n) => "innerHTML" in n.attrs) }));
})();
"""))
    s = got["states"]
    assert s["unverified"]["cls"] == "au-banner" and s["unverified"]["title"] == "Not verified yet"
    assert s["unverified"]["meta"].startswith("last hash ") and "…" in s["unverified"]["meta"]
    n = answers["verify"]["entries"]
    assert s["intact"]["cls"] == "au-banner ok" and s["intact"]["title"] == "The chain is intact"
    assert s["intact"]["meta"].startswith("verified ") and f"{n} entries since 2026-11-10" in s["intact"]["meta"]
    assert "last hash " in s["intact"]["meta"]
    assert s["broken"]["cls"] == "au-banner bad" and s["broken"]["title"] == "The chain is broken at line 3 (generation 0)"
    assert "doesn't follow the line before it" in s["broken"]["meta"] and "checked " in s["broken"]["meta"]
    assert got["head"] == "When Source Inst. Agent Action Target Result"
    assert got["count"] == f"{len(answers['intact']['entries'])} entries · newest first"
    rows = got["rows"]
    assert any("window" in r and "Lili" in r and "rename" in r and "notes/a.md → notes/b.md" in r for r in rows)
    assert any("deploy agent" in r and "sha-1c2e004 → sha-6b80895" in r and "done" in r for r in rows)
    assert any("outside change" in r and "persona.think_show open → debug" in r for r in rows)
    assert any("panel" in r and "restart" in r and "refused" in r for r in rows)
    assert "res refused" in got["res"] and got["expanded"].count("true") == 4
    diffs = [o["diff"] for o in got["opened"]]
    assert [["del", "-persona.think_show: open"], ["add", "+persona.think_show: debug"]] in diffs
    assert [["", " providers.anthropic_api_key: (secret) changed"]] in diffs
    assert any(d[0] == ["del", "-from: sha-1c2e004"] and ["add", "+to: sha-6b80895"] in d for d in diffs)
    assert [["del", "-persona.think_show: (default)"], ["add", "+persona.think_show: open"]] in diffs  # the panel's
    metas = [dict((k, v) for k, v in o["meta"]) for o in got["opened"]]
    panel_meta = next(m for m in metas if "client" in m)
    assert panel_meta["client"] == "Safari 18 · Mac · testclient"
    assert panel_meta["line"].startswith("generation 0 · line ") and len(panel_meta["hash"]) == 64
    assert len(panel_meta["prev"]) == 64
    assert NEW_KEY not in got["text"] and got["html"] is False


def test_v5_4_the_audit_filters_drive_the_query_and_the_hash_paging_verify_and_the_export(tmp_path):
    answers = _audit_answers(tmp_path)
    got = _node_eval(_audit_script(answers, """
(async () => {
  MODE = "first";
  location.hash = "#/server/audit?source=outside,agent,nope&result=refused,failed&instance=dev&range=7d&q=think";
  auv.f = auditFilters(location.hash);
  await renderAudit();
  const q1 = calls[calls.length - 1].path;
  const chips = byClass(SECTION.all(), "au-chip").map((c) => [c.textContent.trim(), c.attrs["aria-pressed"]]);
  byClass(SECTION.all(), "au-chip").find((c) => c.textContent.includes("window")).on.click();
  await flush();
  const q2 = calls[calls.length - 1].path, h2 = hashes[hashes.length - 1];
  SECTION.all().find((n) => n.tag === "input" && n.attrs.value === "").on.change();  // "any result"
  await flush();
  const h3 = hashes[hashes.length - 1];
  SECTION.all().find((n) => n.tag === "select").on.change({ target: { value: "lili" } });
  await flush();
  const h4 = hashes[hashes.length - 1];
  const before = byClass(SECTION.all(), "au-row").length;
  await button("Load earlier").on.click();
  const paged = calls[calls.length - 1].path, after = byClass(SECTION.all(), "au-row").length;
  const count = texts(SECTION.all(), "au-count")[0];
  await button("Verify the chain").on.click();
  const verified = banner();
  await button("Export · CSV").on.click();
  const all = ["panel", "agent", "outside", "window", "docker"];
  const f = { source: ["outside"], result: "refused,failed", instance: "prod", agent: "lili", action: "deploy",
              range: "30d", q: "a b" };
  console.log(JSON.stringify({ q1, chips, q2, h2, h3, h4, before, after, paged, count, verified, toasts, fetches,
    blobs, clicks, round: auditFilters(auditQuery(f)), allOn: auditFilters("#/server/audit?source=" + all.join(",")).source,
    empty: auditQuery(auditDefaults()), verifyCalls: calls.filter((c) => c.method === "POST").map((c) => c.path) }));
})();
"""))
    assert "source=agent%2Coutside" in got["q1"] and "result=refused%2Cfailed" in got["q1"]
    assert "instance=dev" in got["q1"] and "q=think" in got["q1"] and "from=" in got["q1"] and "limit=200" in got["q1"]
    assert got["chips"] == [["panel", "false"], ["deploy agent", "true"], ["outside change", "true"],
                            ["window", "false"], ["docker", "false"]]
    assert "source=agent%2Coutside%2Cwindow" in got["q2"]
    assert got["h2"] == "#/server/audit?source=agent,outside,window&result=refused,failed&instance=dev&range=7d&q=think"
    assert got["h3"] == "#/server/audit?source=agent,outside,window&instance=dev&range=7d&q=think"
    assert got["h4"] == "#/server/audit?source=agent,outside,window&instance=dev&agent=lili&range=7d&q=think"
    first, rest = answers["first"], answers["rest"]
    assert f"before={first['entries'][-1]['hash']}" in got["paged"]
    assert got["before"] == len(first["entries"]) and got["after"] == len(first["entries"]) + len(rest["entries"])
    assert got["count"] == f"{got['after']} entries · newest first"  # the last page: nothing earlier
    assert got["verified"]["cls"] == "au-banner ok" and got["verifyCalls"] == ["/api/audit/verify"]
    n = answers["verify"]["entries"]
    assert [f"Verified — {n} entries, the chain is intact", "ok"] in got["toasts"]
    [exp] = got["fetches"]
    assert exp["url"].startswith("/api/audit.csv?") and "source=agent%2Coutside%2Cwindow" in exp["url"]
    assert "agent=lili" in exp["url"] and "limit" not in exp["url"] and "before" not in exp["url"]
    assert "TOKEN-XYZ-123" not in exp["url"] and exp["auth"] == "Bearer TOKEN-XYZ-123"  # the token in a header only
    assert got["blobs"] == ["BLOB"] and got["clicks"] == ["lumi-audit-20261110-150000.csv"]
    assert ["Exported — lumi-audit-20261110-150000.csv", "ok"] in got["toasts"]
    assert got["round"] == {"source": ["outside"], "result": "refused,failed", "instance": "prod", "agent": "lili",
                            "action": "deploy", "range": "30d", "q": "a b"}
    assert got["allOn"] == [] and got["empty"] == ""  # every source on is no filter


def test_v5_4_the_overview_lists_the_deploys_and_the_changes_and_opens_the_audit_on_them(tmp_path):
    answers = _audit_answers(tmp_path)
    got = _node_eval(_audit_script(answers, """
const rows = A.events.events.filter((e) => e.kind === "deploy" || e.kind === "change");
console.log(JSON.stringify(rows.map((e) => { const r = feedRow(e, new Set()); return [r.icon, r.text, r.result, r.tone,
  r.to, r.audit]; })));
"""))
    assert ["rocket-launch", "Deploy — sha-6b80895", "done", "ok", "audit", {"source": ["agent"], "instance": "dev"}] in got
    assert ["file-dashed", "settings.yaml changed outside the panel — persona.think_show", "outside change", "warn",
            "audit", {"source": ["outside"], "instance": "dev"}] in got
    assert ["sliders-horizontal", "Settings changed in the panel — persona.think_show", "panel", "", "audit",
            {"source": ["panel"], "instance": "dev"}] in got
    assert ["sliders-horizontal", "Settings changed in the panel — providers.anthropic_api_key", "panel", "", "audit",
            {"source": ["panel"], "instance": "dev"}] in got
    assert NEW_KEY not in str(got) and len(got) == 4  # the refused restart and the window's rename are not the feed's


def test_v5_4_review_7_a_dev_deploy_shows_its_tag_or_a_short_commit_never_its_40_characters():
    full, was = "d83bd2178d25b3f0c1e9a7b6c5d4e3f2a1b0c9d8", "6ce1e7f0a1b2c3d4e5f60718293a4b5c6d7e8f90"
    got = _node_eval(f"\nconst STRINGS = {__import__('json').dumps(_strings())};\n"
                     + "const AUDIT_SECRET = '(secret)';\n"
                     + _view_helpers("t", "feedKeys", "auditResult", "shortRef", "feedRow", "auditValue",
                                     "auditChanges", "auditChangeWords", "auditTarget") + f"""
const dev = {{ kind: "deploy", what: "deploy", source: "agent", instance: "dev", target: "{full}", tag: "sha-d83bd21",
              from: "{was}", result: "done" }};
const rollback = {{ kind: "deploy", what: "rollback", source: "agent", instance: "dev", target: "{was}", result: "done" }};
const prod = {{ kind: "deploy", what: "confirm", source: "agent", instance: "prod", target: "v5.4.0", result: "done" }};
const entry = {{ source: "agent", action: "deploy", target: "{full}", changes: {{ from: "{was}", to: "{full}",
                tag: "sha-d83bd21" }} }};
console.log(JSON.stringify({{ feed: [dev, rollback, prod].map((e) => feedRow(e, new Set()).text),
                             cell: auditTarget(entry), tag: auditTarget({{ source: "agent", target: "v5.4.0",
                             changes: {{ from: "v5.3.1" }} }}) }}));
""")
    assert got["feed"] == ["Deploy — sha-d83bd21", "Rollback — back to 6ce1e7f", "Confirmed — v5.4.0 for prod"]
    assert got["cell"] == "6ce1e7f → d83bd21" and got["tag"] == "v5.3.1 → v5.4.0"
    assert full not in str(got) and was not in str(got)


def test_v5_4_settings_marks_a_key_changed_outside_with_its_time():
    got = _node_eval(FAKE_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
                     + f"\nconst STRINGS = {__import__('json').dumps(_strings())};\n"
                     + "const clock = (d) => d.toTimeString().slice(0, 8);\nconst pad2 = (n) => String(n).padStart(2, '0');\n"
                     + "const editSetting = () => {}; const toggleSwitch = () => new N('span');\n"
                     + "const asText = (v) => v == null ? '' : Array.isArray(v) ? v.join(', ') : String(v);\n"
                     + "const cfg = { edits: {}, view: { outside: { 'persona.think_show': '2026-11-19T22:14:00' } } };\n"
                     + _view_helpers("t", "el", "shortTime", "settingRow") + """
const s = (key) => ({ key, env: "", type: "str", description: "d", restart: false, value: "x", default: "y",
                      source: "settings.yaml", choices: [] });
const marked = settingRow(s("persona.think_show")), plain = settingRow(s("memory.window"));
const badge = (r) => r.all().filter((n) => n.className === "cfg-badge outside");
console.log(JSON.stringify({ marked: badge(marked).map((b) => [b.textContent.trim(), b.attrs.title]),
                             plain: badge(plain).length }));
""")
    [[text, title]] = got["marked"]
    assert text.startswith("changed outside · ") and text.endswith("22:14")
    assert title.startswith("Changed outside the panel at 2026-11-19T22:14:00")
    assert got["plain"] == 0


# --- v5.5 LUMI-364: the Models view ----------------------------------------------------------------------------------

def _models_answers(tmp_path):
    """The real answers of the models world (admin/models.py over tests/_admin_world.py): dev with its reply switched
    by a /model after the start (``runtime``), prod unreachable and then answering, the route's previews of what
    a Save writes, a switch now, a busy one, a save, and dev after the save, waiting for the restart (``saved``)."""
    import json
    from datetime import UTC, datetime, timedelta

    from fastapi.testclient import TestClient

    from admin import models as md
    from tests._admin_world import AUTH, all_secret_values, build_world

    app, _cfg, runner, servers, _health = build_world(tmp_path)
    client = TestClient(app)
    listed = runner.list

    def started(when):  # the server container's start (Docker's started_at): before or after the settings file
        runner.list = lambda name: {s: d | ({"started_at": when.isoformat()} if s == "server" else {})
                                    for s, d in listed(name).items()}

    def configured(name):  # the instance's GET /v1/models when it runs what its settings say
        conf, problem = md.settings_config(tmp_path / name)
        assert problem is None
        return md.configured_roles(conf)

    def get(name):
        r = client.get(f"/api/agents/lili/{name}/models", headers=AUTH)
        assert r.status_code == 200, r.text
        return r.json()

    def post(path, body):
        return client.post(path, headers=AUTH, json=body)

    before = configured("dev")
    running = json.loads(json.dumps(before))
    next(r for r in running["roles"] if r["role"] == "reply")["model"] = "claude-sonnet-5"  # a /model sonnet
    servers.models["dev"] = running
    started(datetime.now(UTC) + timedelta(hours=1))  # the settings file is older than the start: a runtime switch
    out = {"runtime": get("dev"), "prod_down": get("prod")}
    servers.models["prod"] = configured("prod")
    out["prod"] = get("prod")
    out["previews"] = {}  # the route's own plan of a Save (``preview: true``): the dialog's diff and the hashes
    for name, what, body in (("dev", "profile", {"profile": "anthropic"}),
                             ("dev", "think", {"role": "think", "provider": "anthropic", "model": "claude-sonnet-5"}),
                             ("prod", "profile", {"profile": "gemini"})):
        r = post(f"/api/agents/lili/{name}/models/save", body | {"preview": True})
        assert r.status_code == 200 and r.json()["ok"], r.text
        out["previews"][f"{name} {what}"] = r.json()
    r = post("/api/agents/lili/dev/models/now", {"profile": "anthropic"})
    assert r.status_code == 200, r.text
    out["now"] = r.json()
    servers.busy.add("dev")
    r = post("/api/agents/lili/dev/models/now", {"profile": "anthropic"})
    assert r.status_code == 409
    out["busy"] = r.json()["detail"]
    servers.busy.discard("dev")
    r = post("/api/agents/lili/dev/models/save",
             {"profile": "anthropic", "hashes": out["previews"]["dev profile"]["hashes"]})
    assert r.status_code == 200, r.text
    out["save"] = r.json()
    servers.models["dev"] = before
    started(datetime.now(UTC) - timedelta(hours=1))  # the save is newer than the start: it waits for the restart
    out["saved"] = get("dev")
    text = json.dumps(out)
    assert not any(v in text for v in all_secret_values())  # the page is given no key and no token
    return out


def _models_section() -> str:
    js = _js()
    return js[js.index("// --- the Models view"):js.index("// --- the Audit view")]


def _models_script(answers, body):
    """The Models view in node over the real answers: api answers by path (DEV / PROD pick the instance's answer, a
    Save's preview by its instance and what it saves, SAVE_ERROR refuses that preview, NOW_ERROR a switch) and records every call with its body; the
    confirmation dialog is recorded and resolves CONFIRM (``"prod"`` typed, ``undefined`` on dev, ``null``
    cancelled); the Advanced · YAML card is the v2.11 section editor's, stubbed."""
    import json

    js = _js()
    shared = (js[js.index("const asText = "):js.index("\n", js.index("const asText = ")) + 1]
              + js[js.index("const restartedText = "):js.index("function plural(")])
    run_write = js[js.index("async function runWrite("):js.index("\n}\n", js.index("async function runWrite(")) + 3]
    return (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
            + f"\nconst STRINGS = {json.dumps(_strings())};\n"
            + "const state = { view: 'models', instance: 'dev', agent: 'lili', token: 'TOKEN-XYZ-123', lastAction: null };\n"
            + "const SECTION = new N('section');\n"
            + "const $ = (sel) => sel === '#models' ? SECTION\n"
              "  : sel === '#act-result' ? (SECTION.all().find((n) => n.attrs.id === 'act-result') || null) : null;\n"
            + "const calls = [], dialogs = [], toasts = [];\n"
            + "let CONFIRM, DEV = 'runtime', PROD = 'prod', NOW_ERROR = null, SAVE_ERROR = null, HOLD = null,"
              " GET_ERROR = null;\n"
            + "const showToast = (m, tone) => toasts.push([m, tone || 'ok']);\n"
            + "const confirmDialog = async (o) => { dialogs.push({ instance: o.instance, title: o.title, body: o.body,"
              " action: o.action, typed: o.typed, diff: o.diff }); return CONFIRM; };\n"
            + "const sectionCard = async (name, s) => { calls.push({ path: `section ${name}/${s}`, method: 'GET' });"
              " return el('div', { class: 'card yaml' }, `the ${s} editor of ${name}`); };\n"
            + f"const A = {json.dumps(answers)};\n"
            + """
const api = async (path, opts = {}) => {
  const body = opts.body ? JSON.parse(opts.body) : null;
  calls.push({ path, method: opts.method || "GET", body });
  if (path === "/api/agents/lili/dev/models") { if (GET_ERROR) throw new Error(GET_ERROR); return A[DEV]; }
  if (path === "/api/agents/lili/prod/models") { if (HOLD) await HOLD; return A[PROD]; }
  const m = /^\\/api\\/agents\\/lili\\/(\\w+)\\/models\\/save$/.exec(path);
  if (m && body.preview && SAVE_ERROR) throw new Error(SAVE_ERROR);
  if (m && body.preview) return A.previews[`${m[1]} ${body.profile ? "profile" : body.role}`];
  if (m) return A.save;
  if (path.endsWith("/models/now")) { if (NOW_ERROR) throw new Error(NOW_ERROR); return A.now; }
  throw new Error(`unexpected ${path}`);
};
""" + _view_helpers("t", "el", "askConfirm", "setAction", "actionLine") + shared + run_write + _models_section()
            + """
const all = () => SECTION.all();
const byClass = (nodes, c) => nodes.filter((n) => (n.className || "").split(" ").includes(c));
const words = (n) => n.textContent.replace(/\\s+/g, " ").trim();
const texts = (nodes, c) => byClass(nodes, c).map(words);
const button = (nodes, text) => nodes.find((n) => n.tag === "button" && words(n).includes(text));
const card = (name) => byClass(all(), "mo-card").find((c) => texts(c.all(), "mo-name")[0] === name);
const row = (role) => byClass(all(), "mo-role").find((r) => r.attrs["data-role"] === role);
const posts = () => calls.filter((c) => c.method === "POST").map((c) => [c.path, c.body]);
const leaks = () => all().some((n) => (n.text || "").includes("TOKEN-XYZ") || "innerHTML" in n.attrs
  || Object.values(n.attrs).some((v) => v.includes("TOKEN-XYZ")));
""" + body)


def test_v5_5_the_models_view_draws_the_profile_cards_and_the_role_table_with_the_runtime_switch(tmp_path):
    answers = _models_answers(tmp_path)
    got = _node_eval(_models_script(answers, """
(async () => {
  await renderModels();
  const cards = byClass(all(), "mo-card");
  const rows = byClass(all(), "mo-role");
  const adv = all().find((n) => n.tag === "details");
  console.log(JSON.stringify({
    cards: cards.map((c) => ({ name: texts(c.all(), "mo-name")[0], cls: c.className, tiers: texts(c.all(), "mo-tiers")[0],
      nokey: texts(c.all(), "mo-nokey"),
      buttons: c.all().filter((n) => n.tag === "button").map((b) => [words(b), "disabled" in b.attrs]) })),
    head: texts(all(), "mo-head")[0],
    rows: rows.map((r) => [r.attrs["data-role"], ...["role", "prov", "model", "says"].map((c) => texts(r.all(), c)[0])]),
    badges: rows.map((r) => byClass(r.all(), "mo-badge").map((b) => [b.className, words(b),
      b.all().filter((n) => n.tag === "svg" && n.children.length).length])),
    adv: adv && [adv.className, texts(adv.all(), "yaml"), words(adv.children[0])],
    gets: calls.map((c) => c.path), notes: byClass(all(), "mo-note").length, leaks: leaks() }));
})();
"""))
    names = [c["name"] for c in got["cards"]]
    assert names == [p["name"] for p in answers["runtime"]["profiles"]] == ["anthropic", "gemini", "openai"]
    anthropic, gemini, openai = got["cards"]
    assert anthropic["tiers"].startswith("reply claude-opus-4-8 · think claude-sonnet-5")
    assert anthropic["nokey"] == [] and anthropic["buttons"] == [["Save", False], ["Now, until the restart", False]]
    assert gemini["nokey"] == ["no key — set GEMINI_API_KEY in Secrets"]  # marked, and nothing it can do
    assert gemini["buttons"] == [["Save", True], ["Now, until the restart", True]] and openai["buttons"][0][1] is True
    assert all(c["cls"] == "mo-card" for c in got["cards"])  # no profile runs on dev: none ringed
    assert got["head"] == "Role Provider Running now Settings say"
    assert [r[0] for r in got["rows"]] == ["reply", "think", "mood", "housekeeping", "voice_register", "tool_step",
                                           "room", "web_lookup", "pictures", "embeddings", "voice", "recognition"]
    assert got["rows"][0] == ["reply", "reply", "anthropic", "claude-sonnet-5", "claude-haiku-4-5-20251001"]
    assert got["badges"][0] == [["mo-badge runtime", "switched until the restart", 1]]  # ⚡: the lightning drawn
    assert all(b in ([], [["mo-badge off", "off", 0]]) for b in got["badges"][1:])  # nothing else differs
    assert got["badges"][5] == [["mo-badge off", "off", 0]]  # the tool step is off
    assert got["adv"] == ["mo-adv legacy", ["the models editor of dev"], "Advanced · YAML"]  # the v2.11 editor
    assert got["gets"] == ["/api/agents/lili/dev/models", "section dev/models"]
    assert got["notes"] == 0 and got["leaks"] is False


def test_v5_5_a_saved_change_is_badged_and_an_unreachable_server_shows_the_settings_side_marked(tmp_path):
    answers = _models_answers(tmp_path)
    got = _node_eval(_models_script(answers, """
(async () => {
  DEV = "saved";
  await renderModels();
  const saved = byClass(all(), "mo-role").map((r) => [r.attrs["data-role"], texts(r.all(), "mo-badge")]);
  const tags = byClass(all(), "mo-card").map((c) => [texts(c.all(), "mo-name")[0], c.className, texts(c.all(), "mo-tag")]);
  state.instance = "prod"; PROD = "prod_down";
  await renderModels();
  const down = { notes: byClass(all(), "mo-note").map((n) => [n.className, words(n)]),
    now: byClass(all(), "mo-role").map((r) => texts(r.all(), "model")[0]),
    says: byClass(all(), "mo-role").map((r) => texts(r.all(), "says")[0]),
    badges: byClass(all(), "mo-badge").map((b) => b.className) };
  console.log(JSON.stringify({ saved, tags, down, leaks: leaks() }));
})();
"""))
    waiting = [role for role, badges in got["saved"] if "saved — applies at the restart" in badges]
    assert waiting and waiting == [r["role"] for r in answers["saved"]["roles"] if r["why"] == "saved"]
    assert answers["saved"]["profile"] == {"running": None, "settings": "anthropic"}
    assert got["tags"][0] == ["anthropic", "mo-card", ["in the settings"]]  # named by the settings, not running yet
    assert answers["prod_down"]["reachable"] is False
    [[cls, note]] = got["down"]["notes"]
    assert cls == "mo-note warn" and note.startswith("prod's server didn't answer (HTTP 404)")
    assert set(got["down"]["now"]) == {"—"}  # what runs is unknown
    assert got["down"]["says"][0] == "claude-haiku-4-5-20251001" and "—" not in got["down"]["says"][:5]
    assert set(got["down"]["badges"]) <= {"mo-badge off"}  # nothing claimed to differ
    assert got["leaks"] is False


def test_v5_5_change_opens_the_options_with_their_prices_and_a_provider_without_a_key_cant_be_chosen(tmp_path):
    answers = _models_answers(tmp_path)
    got = _node_eval(_models_script(answers, """
(async () => {
  await renderModels();
  button(row("reply").all(), "Change").on.click();
  const opts = () => byClass(row("reply").all(), "mo-opt");
  const radios = () => row("reply").all().filter((n) => n.tag === "input");
  const acts = (role) => row(role).all().filter((n) => n.tag === "button").map((b) => [words(b), "disabled" in b.attrs]);
  const out = { expanded: button(row("reply").all(), "Change").attrs["aria-expanded"],
    opts: opts().map((o) => [o.className, words(o)]),
    radios: radios().map((i) => [i.attrs.value, "disabled" in i.attrs, !!i.checked]),
    icons: opts().filter((o) => o.className.includes("off"))
      .map((o) => byClass(o.all(), "mo-nokey")[0].all().filter((n) => n.tag === "svg" && n.children.length).length),
    acts: acts("reply") };
  radios().find((i) => i.attrs.value === "anthropic:claude-opus-4-8").on.change();
  out.picked = radios().filter((i) => i.checked).map((i) => i.attrs.value);
  out.after = acts("reply");
  button(row("think").all(), "Change").on.click();
  out.think = acts("think").map((b) => b[0]);
  out.open = byClass(all(), "mo-panel").length;
  out.prices = ["reply", "web_lookup", "pictures", "voice", "recognition", "embeddings"].map((role) => {
    const r = A.runtime.roles.find((x) => x.role === role);
    return [role, priceText(r.options.find((o) => o.price || role === "embeddings").price)];
  });
  console.log(JSON.stringify(out));
})();
"""))
    assert got["expanded"] == "true"
    reply = {r["role"]: r for r in answers["runtime"]["roles"]}["reply"]
    assert len(got["opts"]) == len(reply["options"])
    assert got["opts"][0] == ["mo-opt", "anthropic claude-opus-4-8 $5 / $25 per 1M tokens"]
    assert ["mo-opt on", "anthropic claude-haiku-4-5-20251001 $1 / $5 per 1M tokens"] in got["opts"]  # the settings'
    assert ["mo-opt off", "openai gpt-5.5 no key — set OPENAI_API_KEY in Secrets"] in got["opts"]
    assert all("no key — set" in text for cls, text in got["opts"] if cls.endswith("off"))
    assert got["icons"] and all(n == 1 for n in got["icons"])  # the prohibit icon drawn on each
    for value, disabled, _checked in got["radios"]:
        option = next(o for o in reply["options"] if f"{o['provider']}:{o['model']}" == value)
        assert disabled is (not option["key_set"]), value  # a provider without a key can't be chosen
    assert [v for v, _d, checked in got["radios"] if checked] == ["anthropic:claude-haiku-4-5-20251001"]
    # the settings' own model: Save has nothing to write; it runs sonnet now, so Now can switch back
    assert got["acts"] == [["Change", False], ["Now, until the restart", False], ["Save", True]]
    assert got["picked"] == ["anthropic:claude-opus-4-8"]
    assert got["after"] == [["Change", False], ["Now, until the restart", False], ["Save", False]]
    assert got["think"] == ["Change", "Save"]  # only the reply stack switches now
    assert got["open"] == 1  # one role's list open at a time
    assert dict(got["prices"]) == {
        "reply": "$5 / $25 per 1M tokens",
        "web_lookup": "$2 / $12 per 1M tokens + $0.035 per search",
        "pictures": "$0.039 per picture",
        "voice": "$0.10 per 1,000 characters",
        "recognition": "$0.0077 per minute of audio",
        "embeddings": "not priced"}


def test_v5_5_save_previews_the_diff_confirms_and_sends_the_plan_with_its_hashes(tmp_path):
    answers = _models_answers(tmp_path)
    got = _node_eval(_models_script(answers, """
(async () => {
  await renderModels();
  await button(card("anthropic").all(), "Save").on.click();
  const profile = { posts: posts(), dialogs: dialogs.splice(0), msg: texts(all(), "mo-msg"), act: words($("#act-result")),
                    toasts: toasts.splice(0) };
  calls.length = 0;
  button(row("think").all(), "Change").on.click();
  row("think").all().find((n) => n.tag === "input" && n.attrs.value === "anthropic:claude-sonnet-5").on.change();
  await button(row("think").all(), "Save").on.click();
  const role = { posts: posts(), dialogs: dialogs.splice(0), msg: texts(row("think").all(), "mo-msg") };
  calls.length = 0;
  CONFIRM = null;  // cancelled: nothing sent, said in place
  await button(card("anthropic").all(), "Save").on.click();
  const cancelled = { posts: posts(), msg: texts(all(), "mo-msg"),
                      act: [words($("#act-result")), $("#act-result").className], busy: mdl.busy,
                      saveOn: !("disabled" in button(card("anthropic").all(), "Save").attrs) };
  console.log(JSON.stringify({ profile, role, cancelled, leaks: leaks() }));
})();
"""))
    p = got["profile"]
    assert p["posts"] == [["/api/agents/lili/dev/models/save", {"profile": "anthropic", "preview": True}],
                          ["/api/agents/lili/dev/models/save",
                           {"profile": "anthropic", "hashes": answers["previews"]["dev profile"]["hashes"]}]]
    [d] = p["dialogs"]  # asked on dev too, with the plan's diff
    assert d["instance"] == "dev" and d["typed"] is True and d["action"] == "Save and restart"
    assert d["title"] == "Save: save the anthropic profile on dev"
    assert d["diff"] == [{"k": "model.profile", "from": "(default)", "to": "anthropic"}]
    assert p["msg"][0].startswith("save the anthropic profile on dev: done — ")  # the plan's restart, in place
    assert p["act"].split(" — ", 1)[1].startswith("save the anthropic profile on dev: done — ")
    assert p["toasts"] == [["save the anthropic profile on dev: done", "ok"]]
    r = got["role"]
    think = {"role": "think", "provider": "anthropic", "model": "claude-sonnet-5"}
    assert r["posts"] == [["/api/agents/lili/dev/models/save", think | {"preview": True}],
                          ["/api/agents/lili/dev/models/save",
                           think | {"hashes": answers["previews"]["dev think"]["hashes"]}]]
    assert r["dialogs"][0]["diff"][0]["k"] == "model.think" and r["dialogs"][0]["diff"][0]["to"] == "claude-sonnet-5"
    assert r["msg"][0].startswith("save think → claude-sonnet-5 on dev: done — ")
    c = got["cancelled"]
    assert c["posts"] == [["/api/agents/lili/dev/models/save", {"profile": "anthropic", "preview": True}]]  # no save
    assert c["msg"] == ["save the anthropic profile on dev: cancelled — nothing sent"]
    assert c["act"][0].endswith("save the anthropic profile on dev: cancelled — nothing sent") and c["act"][1] == "error"
    assert c["busy"] is False and c["saveOn"] is True  # the buttons back
    assert got["leaks"] is False


def test_v5_5_a_save_the_route_refuses_says_why_in_place_and_asks_nothing(tmp_path):
    """v5.5 review #1: the diff is the route's own plan, so a Save it refuses (a reply on another provider than its
    tiers') never reaches the dialog — its reason is shown on the row; a sign-in refusal (401) adds no line."""
    answers = _models_answers(tmp_path)
    why = "the reply runs on anthropic with think, mood and housekeeping — save a profile to move the stack to gemini"
    got = _node_eval(_models_script(answers, f"""
(async () => {{
  await renderModels();
  SAVE_ERROR = {why!r};
  button(row("reply").all(), "Change").on.click();
  row("reply").all().find((n) => n.tag === "input" && n.attrs.value === "anthropic:claude-sonnet-5").on.change();
  await button(row("reply").all(), "Save").on.click();
  const refused = {{ posts: posts(), dialogs: dialogs.splice(0), msg: texts(row("reply").all(), "mo-msg"),
                    act: words($("#act-result")), busy: mdl.busy }};
  calls.length = 0;
  SAVE_ERROR = "401";
  await button(card("anthropic").all(), "Save").on.click();
  console.log(JSON.stringify({{ refused, signin: {{ posts: posts(), dialogs, msg: texts(all(), "mo-msg") }} }}));
}})();
"""))
    r = got["refused"]
    assert r["posts"] == [["/api/agents/lili/dev/models/save",
                           {"role": "reply", "provider": "anthropic", "model": "claude-sonnet-5", "preview": True}]]
    assert r["dialogs"] == [] and r["busy"] is False
    assert r["msg"] == [f"save reply → claude-sonnet-5 on dev refused: {why}"]
    assert r["act"].endswith(f"save reply → claude-sonnet-5 on dev refused: {why}")
    s = got["signin"]
    assert len(s["posts"]) == 1 and s["dialogs"] == [] and s["msg"] == []


def test_v5_5_prod_asks_for_the_typed_prod_before_a_save_and_before_a_switch_now(tmp_path):
    answers = _models_answers(tmp_path)
    got = _node_eval(_models_script(answers, """
(async () => {
  state.instance = "prod"; CONFIRM = "prod";
  await renderModels();
  const red = byClass(all(), "btn-confirm-prod").map((b) => words(b));
  await button(card("gemini").all(), "Save").on.click();
  await button(card("gemini").all(), "Now").on.click();
  button(row("reply").all(), "Change").on.click();
  row("reply").all().find((n) => n.tag === "input" && n.attrs.value === "gemini:gemini-3.1-pro-preview").on.change();
  await button(row("reply").all(), "Now").on.click();
  const sent = posts();
  calls.length = 0;
  CONFIRM = null;
  await button(card("gemini").all(), "Now").on.click();
  console.log(JSON.stringify({ red, sent, dialogs, cancelled: posts(), msg: texts(all(), "mo-msg"), leaks: leaks() }));
})();
"""))
    assert got["red"] == ["Save", "Save", "Save"]  # the profile cards' Save in red; the reply's list is closed
    assert got["sent"] == [
        ["/api/agents/lili/prod/models/save", {"profile": "gemini", "preview": True}],
        ["/api/agents/lili/prod/models/save",
         {"profile": "gemini", "hashes": answers["previews"]["prod profile"]["hashes"], "confirm": "prod"}],
        ["/api/agents/lili/prod/models/now", {"profile": "gemini", "confirm": "prod"}],
        ["/api/agents/lili/prod/models/now",
         {"role": "reply", "provider": "gemini", "model": "gemini-3.1-pro-preview", "confirm": "prod"}]]
    assert [(d["instance"], d["typed"]) for d in got["dialogs"]] == [("prod", True)] * 4  # each one typed
    assert got["dialogs"][1]["title"] == "Switch now: switch prod to the gemini profile now"
    assert got["dialogs"][1]["body"] == "Until prod's next restart — the settings are not changed."
    assert got["cancelled"] == [] and got["msg"] == ["switch prod to the gemini profile now: cancelled — nothing sent"]
    assert got["leaks"] is False


def test_v5_5_now_on_dev_sends_the_switch_without_a_dialog_and_shows_the_answer_or_the_refusal_in_place(tmp_path):
    answers = _models_answers(tmp_path)
    got = _node_eval(_models_script(answers, """
(async () => {
  await renderModels();
  await button(card("anthropic").all(), "Now").on.click();
  const done = { posts: posts(), dialogs: dialogs.length, msg: byClass(all(), "mo-msg").map((m) => [m.className, words(m)]),
                 toasts: toasts.splice(0) };
  calls.length = 0;
  NOW_ERROR = A.busy;
  await button(card("anthropic").all(), "Now").on.click();
  const refused = { msg: byClass(all(), "mo-msg").map((m) => [m.className, words(m)]),
                    act: $("#act-result").className, toasts: toasts.length, again: posts().length };
  console.log(JSON.stringify({ done, refused, leaks: leaks() }));
})();
"""))
    assert got["done"]["posts"] == [["/api/agents/lili/dev/models/now", {"profile": "anthropic"}]]
    assert got["done"]["dialogs"] == 0  # dev: no dialog for a switch until the restart
    assert answers["now"]["text"] == "switched by /model-set anthropic"
    assert got["done"]["msg"] == [["mo-msg", "switch dev to the anthropic profile now: switched by /model-set anthropic"
                                   " — until the restart"]]
    assert got["done"]["toasts"] == [["switch dev to the anthropic profile now: done", "ok"]]
    assert got["refused"]["msg"] == [["mo-msg error", "switch dev to the anthropic profile now refused: "
                                      "dev is busy — a turn is running; try again"]]
    assert got["refused"]["act"] == "error" and got["refused"]["toasts"] == 0 and got["refused"]["again"] == 1
    assert got["leaks"] is False


def test_v5_5_a_switch_now_whose_reload_fails_still_shows_its_answer_and_gives_the_buttons_back(tmp_path):
    """v5.5 review #9: ``nowModels``' ``finally`` didn't redraw — only a successful reload did — so a switch that took
    effect, followed by a failed reload, showed no answer and left every button disabled."""
    answers = _models_answers(tmp_path)
    got = _node_eval(_models_script(answers, """
(async () => {
  await renderModels();
  const off = () => all().filter((n) => n.tag === "button" && "disabled" in n.attrs).length;
  const before = off();
  GET_ERROR = "HTTP 502";
  await button(card("anthropic").all(), "Now").on.click();
  console.log(JSON.stringify({ busy: mdl.busy, msg: texts(all(), "mo-msg"), before, after: off(),
                               act: words($("#act-result")) }));
})();
"""))
    assert got["busy"] is False
    assert got["msg"] == ["switch dev to the anthropic profile now: switched by /model-set anthropic — until the "
                          "restart"]
    assert got["act"].endswith("HTTP 502")  # the failed reload said on the action line
    assert got["after"] == got["before"]  # the buttons back: only those off by design (a keyless provider's) stay off


def test_v5_5_models_is_in_the_rail_after_the_schedule_and_its_strings_and_roles_exist():
    import re

    from admin.models import MODEL_ROLES

    js, strings = _js(), _strings()
    assert ('{ id: "schedule", label: "nav.views.schedule", icon: "calendar-blank", section: "schedule" },\n'
            '      { id: "models", label: "nav.views.models", icon: "cpu", section: "models" },') in js
    assert "models: renderModels" in js[js.index("const VIEWS = "):]
    assert '<section id="models" class="view" hidden></section>' in (STATIC / "index.html").read_text(encoding="utf-8")
    roles = re.search(r"const MODEL_ROLES = \[([^\]]*)\]", js).group(1)
    assert re.findall(r'"(\w+)"', roles) == list(MODEL_ROLES)  # the panel's twelve, in its order
    assert not [r for r in MODEL_ROLES if not _has(strings, f"models.roles.{r}")]
    for key in ("models.nowDone", "models.nowFailed", "nav.views.models", "nav.views.schedule"):
        assert _has(strings, key), key
    # each view keeps its own section's YAML as its Advanced · YAML (v5.5 LUMI-365: the Schedule view's)
    assert 'sectionCard(name, "schedule")' in _fn(js, "renderSchedule")
    assert 'sectionCard(name, "models")' in _fn(js, "renderModels")
    section = _models_section()
    assert "innerHTML" not in section and "state.token" not in section and "Authorization" not in section


# --- v5.5 LUMI-365: the Schedule view --------------------------------------------------------------------------------


def _schedule_answers(tmp_path):
    """The real answers of the schedule world (admin/schedule.py over tests/_admin_world.py): dev with catchup changed
    here (every 2 h between 08:30 and 23:30) and night-note added here, catchup's last firing at 08:30 with its line in
    lumi.log and three due times missed since; prod, whose scheduler is off; the live previews of a valid, an "at" and
    an invalid form; a reset's and a copy's plan; a save's plan and write; a run; the settings' plan and apply."""
    import json

    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, BOX_ZONE, all_secret_values, build_world

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TZ", BOX_ZONE)  # the box's zone, as compose sets it: the schedule's minutes are its
        app, _cfg, _runner, servers, _health = build_world(tmp_path)
        client = TestClient(app)

        def get(path):
            r = client.get(path, headers=AUTH)
            assert r.status_code == 200, r.text
            return r.json()

        def post(path, body):
            r = client.post(path, headers=AUTH, json=body)
            assert r.status_code == 200, r.text
            return r.json()

        base = "/api/agents/lili/dev/schedule"
        authored = next(r for r in get(base)["rows"] if r["name"] == "catchup")
        form = {"name": "catchup", "directive": "catchup", "topic": authored["topic"], "show": authored["show"],
                "enabled": True, "kind": "every", "every": "2h", "between": ["08:30", "23:30"]}
        post(f"{base}/save", {"row": form})
        post(f"{base}/save", {"row": {"name": "night-note", "directive": "think", "topic": "", "show": False,
                                      "enabled": True, "kind": "at", "at": "23:10", "days": ["fri"]}})
        servers.schedules["dev"] = {"now": "2026-11-10T15:00", "quiet_hours": [1, 8], "day_cap": 24, "fired_today": 3,
                                    "entries": [{"name": "catchup", "last_fired": "2026-11-10T08:30",
                                                 "next_due": "2026-11-10T16:30"}]}
        with open(tmp_path / "dev" / "data" / "lumi.log", "a", encoding="utf-8") as f:
            f.write("2026-11-10 08:30:20,000 INFO lumi.schedule: fired catchup → shown\n")
        out = {"dev": get(base), "prod": get("/api/agents/lili/prod/schedule")}
        out["preview_ok"] = post(f"{base}/preview", {"row": form})
        out["preview_at"] = post(f"{base}/preview", {"row": {k: v for k, v in form.items() if k not in ("every", "between")}
                                                     | {"kind": "at", "at": "07:10", "days": ["mon", "fri"]}})
        out["preview_bad"] = post(f"{base}/preview", {"row": form | {"every": "10x"}})
        out["preview_restart"] = post(f"{base}/preview", {"row": {k: v for k, v in form.items()  # review #10
                                                                  if k not in ("every", "between")}
                                                          | {"kind": "at", "at": "14:30", "days": []}})
        out["reset_preview"] = post(f"{base}/reset", {"name": "catchup", "preview": True})
        out["copy_preview"] = post(f"{base}/copy", {"name": "catchup", "preview": True})
        out["save_preview"] = post(f"{base}/save", {"row": form | {"every": "4h"}, "preview": True})
        out["save"] = post(f"{base}/save", {"row": form | {"every": "4h"}, "hashes": out["save_preview"]["hashes"]})
        out["run"] = post(f"{base}/catchup/run", {})
        out["settings_preview"] = post("/api/settings/dev/preview", {"changes": {"scheduler.day_cap": "12"}})
        out["settings_apply"] = post("/api/settings/dev/apply", {"changes": {"scheduler.day_cap": "12"},
                                                                 "hashes": out["settings_preview"]["hashes"]})
        for key in ("preview_ok", "preview_at", "reset_preview", "copy_preview", "save_preview", "settings_preview"):
            assert out[key]["ok"], (key, out[key]["problems"])
        assert not out["preview_bad"]["ok"] and out["run"]["ok"] and out["run"]["thought"]
        text = json.dumps(out)
        assert not any(v in text for v in all_secret_values())  # the page is given no key and no token
        return out


def _schedule_section() -> str:
    js = _js()
    return js[js.index("// --- the Schedule view"):js.index("// --- the Models view")]


def _schedule_script(answers, body):
    """The Schedule view in node over the real answers: api answers by path (the instance's view; a live preview by
    PREVIEW; a plan's preview or write by its route and ``preview``; RUN_ERROR refuses a run) and records every call
    with its body; the dialog is recorded and resolves CONFIRM (``"prod"`` typed, ``undefined`` on dev, ``null``
    cancelled); the Advanced · YAML card is the v2.11 section editor's, stubbed."""
    import json

    js = _js()
    shared = (js[js.index("const asText = "):js.index("\n", js.index("const asText = ")) + 1]
              + js[js.index("const restartedText = "):js.index("function plural(")])
    run_write = js[js.index("async function runWrite("):js.index("\n}\n", js.index("async function runWrite(")) + 3]
    return (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
            + f"\nconst STRINGS = {json.dumps(_strings())};\n"
            + "const state = { view: 'schedule', instance: 'dev', agent: 'lili', token: 'TOKEN-XYZ-123',"
              " lastAction: null };\n"
            + "const SECTION = new N('section');\n"
            + "const $ = (sel) => sel === '#schedule' ? SECTION\n"
              "  : sel === '#act-result' ? (SECTION.all().find((n) => n.attrs.id === 'act-result') || null) : null;\n"
            + "const calls = [], dialogs = [], toasts = [];\n"
            + "let CONFIRM, PREVIEW = 'preview_ok', RUN_ERROR = null, HOLD = null, RUN_HOLD = null, GATE = null;\n"
            + "const showToast = (m, tone) => toasts.push([m, tone || 'ok']);\n"
            + "const confirmDialog = async (o) => { dialogs.push({ instance: o.instance, title: o.title,"
              " body: typeof o.body === 'string' ? o.body : o.body.textContent.replace(/\\s+/g, ' ').trim(),"
              " action: o.action, diff: o.diff }); return CONFIRM; };\n"
            + "const sectionCard = async (name, s) => { calls.push({ path: `section ${name}/${s}`, method: 'GET' });"
              " return el('div', { class: 'card yaml' }, `the ${s} editor of ${name}`); };\n"
            + f"const A = {json.dumps(answers)};\n"
            + """
const api = async (path, opts = {}) => {
  const body = opts.body ? JSON.parse(opts.body) : null;
  calls.push({ path, method: opts.method || "GET", body });
  if (/\\/schedule$/.test(path) && HOLD && path.includes("/prod/")) await HOLD;  // prod's answer held back
  if (/\\/schedule$/.test(path)) return A[path.includes("/prod/") ? "prod" : "dev"];
  if (path.endsWith("/schedule/preview")) return GATE ? GATE(body) : A[PREVIEW];
  for (const r of ["save", "reset", "copy"]) if (path.endsWith(`/schedule/${r}`)) return body.preview ? A[`${r}_preview`] : A.save;
  if (path.endsWith("/run")) { if (RUN_HOLD) await RUN_HOLD; if (RUN_ERROR) throw new Error(RUN_ERROR); return A.run; }
  if (/^\\/api\\/settings\\/\\w+\\/preview$/.test(path)) return A.settings_preview;
  if (/^\\/api\\/settings\\/\\w+\\/apply$/.test(path)) return A.settings_apply;
  throw new Error(`unexpected ${path}`);
};
""" + _view_helpers("t", "el", "askConfirm", "setAction", "actionLine", "toggleSwitch", "plural", "diffLines", "diffBlock")
            + shared + run_write + _schedule_section()
            + """
const all = () => SECTION.all();
const byClass = (nodes, c) => nodes.filter((n) => (n.className || "").split(" ").includes(c));
const words = (n) => n.textContent.replace(/\\s+/g, " ").trim();
const texts = (nodes, c) => byClass(nodes, c).map(words);
const button = (nodes, text) => nodes.find((n) => n.tag === "button" && words(n).includes(text));
const row = (name) => byClass(all(), "sc-row").find((r) => r.attrs["data-name"] === name);
const input = (placeholder) => all().find((n) => n.tag === "input" && n.attrs.placeholder === placeholder);
const type = (placeholder, value) => input(placeholder).on.input({ target: { value } });
const pause = () => new Promise((r) => setTimeout(r, SCHED_PREVIEW_MS + 50));
const posts = (re) => calls.filter((c) => c.method === "POST" && (!re || re.test(c.path))).map((c) => [c.path, c.body]);
const leaks = () => all().some((n) => (n.text || "").includes("TOKEN-XYZ") || "innerHTML" in n.attrs
  || Object.values(n.attrs).some((v) => v.includes("TOKEN-XYZ")));
""" + body)


def test_v5_5_the_yaml_card_follows_the_file_until_edited_and_applies_on_its_own_instance_with_its_load_hashes():
    """v5.5 review #4: the card kept the text it first loaded, and its Apply sent the preview's hashes — a form's save
    made since was silently written over. Now an unedited card takes the file as it is at each draw, and Apply sends
    the hashes the edit began from (a change since → the server's "the settings changed", nothing written).
    Review #5: a card previews and applies on the instance it was loaded for, never the switcher's."""
    import json

    js = _js()
    shared = (js[js.index("const asText = "):js.index("\n", js.index("const asText = ")) + 1]
              + js[js.index("const badge = "):js.index("\n", js.index("const badge = ")) + 1]
              + js[js.index("const sec = "):js.index("\n", js.index("const sec = ")) + 1]
              + js[js.index("const restartedText = "):js.index("function plural(")])
    got = _node_eval(FAKE_DOM + LOG_DOM + f"\nconst STRINGS = {json.dumps(_strings())};\n" + """
const state = { view: "schedule", instance: "dev", agent: "lili", token: "T", lastAction: null };
const SECTION = new N("section");
const $ = (sel) => sel === "#act-result" ? (SECTION.all().find((n) => n.attrs.id === "act-result") || null) : null;
const calls = [], dialogs = [];
const FILES = { dev: { text: "- name: catchup\\n  every: 2h\\n", hashes: { "settings.yaml": "h1" } },
                prod: { text: "", hashes: { "settings.yaml": "p1" } } };
let CONFIRM;
const showToast = () => {};
const refresh = () => {};
const confirmDialog = async (o) => { dialogs.push({ instance: o.instance, body: o.body.textContent }); return CONFIRM; };
const api = async (path, opts = {}) => {
  const body = opts.body ? JSON.parse(opts.body) : null;
  calls.push([path, body]);
  const m = /^\\/api\\/sections\\/(\\w+)\\/schedule(\\/\\w+)?$/.exec(path);
  if (m && !m[2]) return { text: FILES[m[1]].text, hashes: FILES[m[1]].hashes, merged: [] };
  if (m && m[2] === "/preview") return { ok: true, problems: [], diff: "-  every: 4h\\n+  cron: 0 9 * * 1", hashes: FILES[m[1]].hashes };
  if (m && m[2] === "/apply") {
    if (JSON.stringify(body.hashes) !== JSON.stringify(FILES[m[1]].hashes))
      throw new Error("the settings changed since this preview — reload and preview again; nothing was written");
    return { ok: true, restarted: { server: "restarted" } };
  }
  throw new Error(`unexpected ${path}`);
};
""" + _view_helpers("t", "el", "askConfirm", "setAction", "actionLine", "diffLines", "diffBlock", "previewBlock", "mergedView")
        + "".join("async " + _whole(n) for n in ("sectionCard", "previewSection", "applySection")) + shared
        + js[js.index("async function runWrite("):js.index("\n}\n", js.index("async function runWrite(")) + 3] + """
const area = (card) => card.all().find((n) => n.tag === "textarea");
(async () => {
  const first = area(await sectionCard("dev", "schedule")).value;
  FILES.dev = { text: "- name: catchup\\n  every: 4h\\n", hashes: { "settings.yaml": "h2" } };  // the form saved 4h
  const followed = area(await sectionCard("dev", "schedule")).value;
  const ta = area(await sectionCard("dev", "schedule"));
  ta.on.input({ target: { value: "- name: catchup\\n  cron: 0 9 * * 1\\n" } });  // the owner edits from 4h
  FILES.dev = { text: "- name: catchup\\n  every: 6h\\n", hashes: { "settings.yaml": "h3" } };  // a save elsewhere
  const kept = area(await sectionCard("dev", "schedule")).value;
  state.instance = "prod";  // switched while the dev card is on the page
  calls.length = 0;
  await previewSection("dev/schedule", "schedule");
  await applySection("dev/schedule", "schedule");
  const stale = { calls: calls.splice(0), act: $("#act-result") ? 1 : 0, text: sec.text["dev/schedule"] };
  // the dev card reloaded from the edit's own start: Apply goes through, the card follows the file again
  sec.loaded["dev/schedule"].hashes = FILES.dev.hashes;
  await applySection("dev/schedule", "schedule");
  const applied = { calls: calls.splice(0), cleared: !("dev/schedule" in sec.text) && !("dev/schedule" in sec.loaded) };
  CONFIRM = "prod";
  await sectionCard("prod", "schedule");
  await previewSection("prod/schedule", "schedule");
  await applySection("prod/schedule", "schedule");
  console.log(JSON.stringify({ first, followed, kept, stale, applied, prodDialogs: dialogs, prod: calls.slice(-2) }));
})();
""")
    assert got["first"].endswith("every: 2h\n") and got["followed"].endswith("every: 4h\n")  # unedited: follows
    assert got["kept"].endswith("cron: 0 9 * * 1\n")  # an edit is never replaced under the owner's hands
    stale = got["stale"]
    assert [c[0] for c in stale["calls"]] == ["/api/sections/dev/schedule/preview", "/api/sections/dev/schedule/apply"]
    assert stale["calls"][1][1]["hashes"] == {"settings.yaml": "h2"}  # the hashes the edit began from, refused
    assert stale["text"].endswith("cron: 0 9 * * 1\n")  # refused: the edit stays to be redone
    assert [c[0] for c in got["applied"]["calls"]] == ["/api/sections/dev/schedule/apply"] and got["applied"]["cleared"]
    [d] = got["prodDialogs"]  # prod: the typed "prod", its sentence and the preview's diff
    assert d["instance"] == "prod" and "+  cron: 0 9 * * 1" in d["body"] and "-  every: 4h" in d["body"]
    assert got["prod"][1][0] == "/api/sections/prod/schedule/apply" and got["prod"][1][1]["confirm"] == "prod"


def test_v5_5_the_schedule_view_draws_the_rows_their_origin_last_firings_and_the_scheduler_side(tmp_path):
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  await renderSchedule();
  const pick = (r) => { const w = byClass(r.all(), "sc-words")[0];
    return { name: r.attrs["data-name"], what: texts(r.all(), "what")[0], words: words(w.children[0]),
             pending: byClass(w.all(), "sc-badge").length, shown: texts(r.all(), "sc-shown")[0],
             mark: byClass(r.all(), "sc-mark").map((m) => [m.className, words(m)])[0], last: texts(r.all(), "sc-last")[0],
             next: texts(r.all(), "sc-next")[0], on: r.all().find((n) => n.attrs.role === "switch").attrs["aria-checked"],
             problems: texts(r.all(), "sc-problem") }; };
  const side = byClass(all(), "sc-card")[0];
  console.log(JSON.stringify({ rows: byClass(all(), "sc-row").map(pick), head: texts(all(), "sc-head")[0],
    warn: texts(all(), "sc-warn"), up: byClass(all(), "sc-up")[0].children.map(words),
    switch: side.all().find((n) => n.attrs.role === "switch").attrs["aria-checked"],
    settings: byClass(all(), "sc-settings")[0].all().filter((n) => n.tag === "input").map((n) => [n.attrs["aria-label"], n.attrs.value]),
    fired: side.children.filter((n) => n.tag === "p" && n.className === "dim").map(words),
    adv: all().filter((n) => n.tag === "details").map((n) => [n.className, words(n), "open" in n.attrs]),
    add: !!button(all(), "Add a row"), notes: texts(all(), "sc-note"), forms: byClass(all(), "sc-form").length,
    gets: calls.map((c) => c.path), leaks: leaks() }));
})();
"""))
    rows = {r["name"]: r for r in got["rows"]}
    assert list(rows) == [r["name"] for r in answers["dev"]["rows"]] and list(rows)[-1] == "night-note"
    assert rows["catchup"] == {
        "name": "catchup", "what": "catchup · " + answers["dev"]["rows"][2]["topic"],
        "words": "every 2 h between 08:30 and 23:30", "pending": 1, "shown": "shown",
        "mark": ["sc-mark changed", "changed here"],
        "last": "today 08:30 shown then missed 3",  # its lumi.log line, and the three due times since
        "next": "today 16:30", "on": "true", "problems": []}
    assert rows["night-note"]["mark"] == ["sc-mark added", "added here"]
    assert rows["night-note"]["words"] == "at 23:10 on Fri" and rows["night-note"]["shown"] == "silent"
    assert rows["night-note"]["last"] == "never fired" and rows["night-note"]["next"] == "Fri 23:10"
    assert rows["muse-silent"]["what"] == "seeds core/think_seeds.md"  # a seeds row names its seeds file
    assert rows["muse-silent"]["next"] == "today 15:15 · if silent"
    assert rows["morning-brief"]["words"] == "at 08:00 on Mon, Tue, Wed, Thu, Fri"
    assert rows["morning-brief"]["next"] == "tomorrow 08:00"
    assert {r["mark"][1] for n, r in rows.items() if n not in ("catchup", "night-note")} == {"authored"}
    assert got["head"] == "On Row · directive Trigger Shown Origin Last firing Next"
    assert got["warn"] == ["catchup didn't fire at today 10:30, today 12:30 and today 14:30"]
    assert got["up"][:3] == ["today 15:15 muse-silent 15 min after you go quiet",
                             "today 15:55 muse-aloud 55 min after you go quiet",
                             "today 16:30 catchup every 2 h between 08:30 and 23:30"]
    assert got["switch"] == "true" and got["fired"] == ["fired today: 3 of 24"]
    assert [k for k, _ in got["settings"]] == ["thoughts.quiet_hours", "scheduler.day_cap", "thoughts.spoken_ratio"]
    assert dict(got["settings"])["scheduler.day_cap"] == "24" and dict(got["settings"])["thoughts.quiet_hours"] == ""
    assert got["adv"] == [["sc-adv legacy", "Advanced · YAML the schedule editor of dev", False]]
    assert got["add"] and got["notes"] == [] and got["forms"] == 0 and got["leaks"] is False
    assert got["gets"] == ["/api/agents/lili/dev/schedule", "section dev/schedule"]


def test_v5_5_the_schedule_view_on_prod_says_its_scheduler_is_off_and_never_offers_a_copy(tmp_path):
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  state.instance = "prod";
  await renderSchedule();
  await openRow(schedRow("catchup"));
  console.log(JSON.stringify({ notes: texts(all(), "sc-note"), fired: byClass(all(), "sc-card")[0].children
      .filter((n) => n.tag === "p" && n.className === "dim").map(words),
    copy: !!button(all(), "Copy to prod"), run: button(all(), "Run now").className,
    save: button(all(), "Save row").className, settings: button(all(), "Save settings").className,
    words: texts(all(), "sc-words-live"), posts: posts() }));
})();
"""))
    assert got["notes"] == ["The scheduler is off on prod — no row fires until it's on."]
    assert got["fired"] == []  # nothing fires there, so no count
    assert got["copy"] is False  # a copy goes from dev to prod only
    assert all("btn-confirm-prod" in got[k] for k in ("run", "save", "settings"))
    assert got["words"] == ["every 2 h between 08:30 and 23:30"]  # the preview answer the stub gives
    assert [p for p, _ in got["posts"]] == ["/api/agents/lili/prod/schedule/preview"]


def test_v5_5_a_row_form_previews_live_as_its_fields_change_and_shows_why_a_row_is_invalid(tmp_path):
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  await renderSchedule();
  await openRow(schedRow("catchup"));
  const form = byClass(all(), "sc-form")[0].all();
  const opened = { selected: form.filter((n) => n.tag === "option" && "selected" in n.attrs).map(words),
    values: form.filter((n) => n.tag === "input" && n.attrs.type === "text").map((n) => n.attrs.value),
    kinds: byClass(form, "seg-opt").map((n) => [words(n), n.attrs["aria-checked"]]),
    checks: form.filter((n) => n.attrs.type === "checkbox").map((n) => n.checked),
    buttons: byClass(byClass(all(), "sc-form-acts")[0].all(), "btn").map(words),
    live: texts(all(), "sc-words-live"), next: byClass(all(), "sc-next5")[0].children.map(words),
    body: posts()[0][1] };
  PREVIEW = "preview_at";
  button(all(), "at a time").on.click();
  type("07:10", "07:10");
  button(all(), "Mon").on.click();
  button(all(), "Fri").on.click();
  await pause();
  const at = { body: posts().slice(1).map(([, b]) => b), live: texts(all(), "sc-words-live"),
    next: byClass(all(), "sc-next5")[0].children.map(words),
    days: byClass(all(), "sc-day").filter((n) => n.className.includes("on")).map(words) };
  PREVIEW = "preview_bad";
  button(all(), "every").on.click();
  type("3h", "10x");
  await pause();
  const bad = { body: posts().slice(1 + at.body.length).map(([, b]) => b),
    problems: byClass(all(), "sc-problems")[0].children.map(words), live: texts(all(), "sc-words-live") };
  button(byClass(all(), "sc-form-acts")[0].all(), "Advanced · YAML").on.click();
  const adv = all().filter((n) => n.tag === "details").map((n) => ["open" in n.attrs, words(n)]);
  console.log(JSON.stringify({ opened, at, bad, adv, forms: byClass(all(), "sc-form").length }));
})();
"""))
    topic = answers["dev"]["rows"][2]["topic"]
    o = got["opened"]
    assert o["selected"] == ["%catchup"] and o["values"] == ["2h", "08:30", "23:30", topic]
    assert o["kinds"] == [["every", "true"], ["after you go quiet", "false"], ["at a time", "false"]]
    assert o["checks"] == [True, True]
    assert o["buttons"] == ["Reset to authored", "Copy to prod", "Run now · one paid call", "Advanced · YAML",
                            "Save row"]
    assert o["live"] == ["every 2 h between 08:30 and 23:30"]
    assert o["next"] == ["today 15:00", "today 17:00", "today 19:00", "today 21:00", "today 23:00"]
    assert o["body"] == {"row": {"name": "catchup", "topic": topic, "show": True, "enabled": True, "kind": "every",
                                 "directive": "catchup", "every": "2h", "between": ["08:30", "23:30"]}}
    # four changes while typing → one preview, of the form as it ended (only the chosen kind's fields)
    assert got["at"]["body"] == [{"row": {"name": "catchup", "topic": topic, "show": True, "enabled": True,
                                          "kind": "at", "directive": "catchup", "at": "07:10",
                                          "days": ["mon", "fri"]}}]
    assert got["at"]["live"] == ["at 07:10 on Mon, Fri"] and got["at"]["days"] == ["Mon", "Fri"]
    assert got["at"]["next"] == ["Fri 07:10", "Mon 07:10", "11-20 07:10", "11-23 07:10", "11-27 07:10"]
    assert got["bad"]["body"] == [{"row": o["body"]["row"] | {"every": "10x"}}]
    assert got["bad"]["problems"] == ["every: `10x` — a duration above zero, like 10m, 2h or 600s"]
    assert got["bad"]["live"] == [] and got["forms"] == 1
    assert got["adv"] == [[True, "Advanced · YAML the schedule editor of dev"]]  # the v2.11 section editor, opened


def test_v5_5_the_live_preview_says_the_saves_restart_fires_the_row_at_once(tmp_path):
    """Review #10: a row moved to a minute that already passed today (within scheduler.catchup_h) fires once at the
    save's restart — the scheduler's catch-up — and the live preview says so; a row whose minute is ahead doesn't."""
    answers = _schedule_answers(tmp_path)
    assert answers["preview_restart"]["at_restart"] == "2026-11-10T14:30" and answers["preview_at"]["at_restart"] is None
    got = _node_eval(_schedule_script(answers, """
(async () => {
  await renderSchedule();
  await openRow(schedRow("catchup"));
  const before = texts(all(), "sc-restart");
  PREVIEW = "preview_restart";
  button(all(), "at a time").on.click();
  type("07:10", "14:30");
  await pause();
  const restart = texts(all(), "sc-restart");
  PREVIEW = "preview_at";
  type("07:10", "07:10");
  await pause();
  console.log(JSON.stringify({ before, restart, after: texts(all(), "sc-restart") }));
})();
"""))
    assert got["before"] == [] and got["after"] == []
    assert got["restart"] == ["Saving restarts her, and the restart fires this row right away — the catch-up for its missed today "
                              "14:30 (one paid act)."]


def test_v5_5_a_schedule_save_is_a_plan_with_its_diff_the_typed_prod_and_a_cancel_that_sends_nothing(tmp_path):
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  const out = {};
  await renderSchedule();
  await openRow(schedRow("catchup"));
  type("3h", "4h");
  await pause();
  calls.length = 0;
  await button(all(), "Save row").on.click();
  out.dev = { posts: posts(), dialogs: dialogs.splice(0), action: state.lastAction && state.lastAction.text,
              forms: byClass(all(), "sc-form").length, toasts: toasts.splice(0) };
  CONFIRM = null;
  await openRow(schedRow("catchup"));
  calls.length = 0;
  await button(all(), "Save row").on.click();
  out.cancel = { posts: posts(), msg: texts(all(), "sc-msg"), forms: byClass(all(), "sc-form").length };
  CONFIRM = "prod"; state.instance = "prod"; dialogs.length = 0;
  await renderSchedule();
  await openRow(schedRow("catchup"));
  calls.length = 0;
  await button(all(), "Save row").on.click();
  out.prod = { posts: posts(), dialog: dialogs[0] };
  console.log(JSON.stringify(out));
})();
"""))
    row = got["dev"]["posts"][0][1]["row"]
    assert row["every"] == "4h"
    assert got["dev"]["posts"] == [["/api/agents/lili/dev/schedule/save", {"row": row, "preview": True}],
                                   ["/api/agents/lili/dev/schedule/save",
                                    {"row": row, "hashes": answers["save_preview"]["hashes"]}]]  # no confirm on dev
    (d,) = got["dev"]["dialogs"]
    assert d["instance"] == "dev" and d["title"] == "Save catchup on dev?" and d["action"] == "Save and restart"
    assert d["body"].startswith("Written to dev's settings.yaml as a plan")
    assert "- name: catchup - every: 2h + every: 4h" in d["body"]  # the plan's diff (spaces folded)
    assert got["dev"]["action"] == ("save catchup on dev: done — server restarted · telegram-inbound restarted · "
                                    "telegram-outbound restarted")
    assert got["dev"]["forms"] == 0 and got["dev"]["toasts"] == [["save catchup on dev: done", "ok"]]
    assert got["cancel"]["posts"] == [["/api/agents/lili/dev/schedule/save",
                                       {"row": got["cancel"]["posts"][0][1]["row"], "preview": True}]]
    assert got["cancel"]["msg"] == ["save catchup on dev: cancelled — nothing sent"] and got["cancel"]["forms"] == 1
    (_p, preview), (path, write) = got["prod"]["posts"]
    assert path == "/api/agents/lili/prod/schedule/save" and preview["preview"] is True
    assert write["confirm"] == "prod" and write["hashes"] == answers["save_preview"]["hashes"]
    assert got["prod"]["dialog"]["instance"] == "prod" and got["prod"]["dialog"]["title"] == "Save catchup on prod?"


def test_v5_5_reset_copy_the_switch_run_now_and_the_scheduler_settings_send_their_requests(tmp_path):
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  const out = {};
  const step = async (name, act) => { calls.length = 0; dialogs.length = 0; await act();
    out[name] = { posts: posts(), dialogs: dialogs.map((d) => [d.instance, d.title, d.action]) }; };
  await renderSchedule();
  await openRow(schedRow("catchup"));
  await step("reset", () => button(all(), "Reset to authored").on.click());
  await openRow(schedRow("night-note"));
  out.removeLabel = !!button(all(), "Remove (added here)");
  CONFIRM = "prod";
  await openRow(schedRow("catchup"));
  await step("copy", () => button(all(), "Copy to prod").on.click());
  CONFIRM = undefined;
  await step("toggle", () => row("night-note").all().find((n) => n.attrs.role === "switch").on.click());
  await openRow(schedRow("catchup"));
  await step("run", () => button(all(), "Run now").on.click());
  out.run.msg = texts(all(), "sc-msg"); out.run.dialog = dialogs[0].body; out.run.toasts = toasts.slice(-1);
  RUN_ERROR = "dev is busy — a turn is running";
  await step("runRefused", () => button(all(), "Run now").on.click());
  out.runRefused.msg = texts(all(), "sc-msg");
  await step("nothing", () => button(all(), "Save settings").on.click());
  out.nothing.msg = texts(all(), "sc-msg");
  all().find((n) => n.attrs["aria-label"] === "scheduler.day_cap").on.input({ target: { value: "12" } });
  await step("settings", () => button(all(), "Save settings").on.click());
  out.settings.diff = dialogs[0].diff; out.settings.msg = texts(all(), "sc-msg");
  const side = byClass(all(), "sc-card")[0];
  await step("off", () => side.all().find((n) => n.attrs.role === "switch").on.click());
  console.log(JSON.stringify(out));
})();
"""))
    base = "/api/agents/lili/dev/schedule"
    assert got["reset"]["posts"] == [[f"{base}/reset", {"name": "catchup", "preview": True}],
                                     [f"{base}/reset", {"name": "catchup",
                                                        "hashes": answers["reset_preview"]["hashes"]}]]
    assert got["reset"]["dialogs"] == [["dev", "Reset catchup to the authored row on dev?", "Save and restart"]]
    assert got["removeLabel"] is True
    assert got["copy"]["posts"] == [[f"{base}/copy", {"name": "catchup", "preview": True}],
                                    [f"{base}/copy", {"name": "catchup", "hashes": answers["copy_preview"]["hashes"],
                                                      "confirm": "prod"}]]
    assert got["copy"]["dialogs"] == [["prod", "Copy catchup from dev to prod?", "Save and restart"]]
    (_p, preview), (_w, write) = got["toggle"]["posts"]
    assert preview["row"] == {"name": "night-note", "topic": "", "show": False, "enabled": False, "kind": "at",
                              "directive": "think", "at": "23:10", "days": ["fri"]}
    assert write["row"] == preview["row"] and got["toggle"]["dialogs"][0][1] == "Turn off night-note on dev?"
    assert got["run"]["posts"] == [[f"{base}/catchup/run", {}]]  # one call, no confirm on dev
    assert got["run"]["dialogs"] == [["dev", "Run catchup now on dev?", "Run now · one paid call"]]
    assert got["run"]["dialog"].startswith("One paid call:")
    assert got["run"]["msg"] == ["catchup ran — open: Тиха думка про новини."]
    assert got["run"]["toasts"] == [["run catchup once on dev: done", "ok"]]
    assert got["runRefused"]["msg"] == ["run catchup once on dev refused: dev is busy — a turn is running"]
    assert got["nothing"]["posts"] == [] and got["nothing"]["msg"] == ["nothing changed — edit a value first"]
    assert got["settings"]["posts"] == [
        ["/api/settings/dev/preview", {"changes": {"scheduler.day_cap": "12"}}],
        ["/api/settings/dev/apply", {"changes": {"scheduler.day_cap": "12"},
                                     "hashes": answers["settings_preview"]["hashes"]}]]
    assert got["settings"]["dialogs"] == [["dev", "The scheduler's settings on dev?", "Save and restart"]]
    assert [c["k"] for c in got["settings"]["diff"]] == ["scheduler.day_cap"]
    assert got["settings"]["msg"][0].startswith("the scheduler's settings on dev: done — server restarted")
    assert got["off"]["posts"][0] == ["/api/settings/dev/preview", {"changes": {"scheduler.enabled": "false"}}]


def test_v5_5_while_a_paid_run_goes_on_no_other_action_starts_and_its_switches_are_off(tmp_path):
    """v5.5 review #6: a plan's ``finally`` cleared the busy flag of a Run now still running, so a second confirmed
    run could overlap the first — two paid calls. Now each action returns at once while another runs, and the row
    switches and the scheduler's switch are disabled meanwhile."""
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  await renderSchedule();
  await openRow(schedRow("catchup"));
  let release;
  RUN_HOLD = new Promise((r) => { release = r; });
  calls.length = 0;
  const run = button(all(), "Run now").on.click();  // the paid run, held
  await new Promise((r) => setTimeout(r, 0));
  const switches = all().filter((n) => n.attrs.role === "switch").map((n) => "disabled" in n.attrs);
  CONFIRM = null;
  await toggleRow(schedRow("night-note"), false);  // a plan meanwhile: nothing asked, nothing sent
  await runRow(schedRow("catchup"));  // a second run meanwhile: nothing sent
  await settingsPlan("x", "dev", { "scheduler.day_cap": "3" });
  const during = { busy: sch.busy, posts: posts(), dialogs: dialogs.length, switches,
                   runOff: "disabled" in button(all(), "Run now").attrs };
  release();
  await run;
  console.log(JSON.stringify({ during, after: { busy: sch.busy, posts: posts().length,
    switches: all().filter((n) => n.attrs.role === "switch").some((n) => "disabled" in n.attrs) } }));
})();
"""))
    d = got["during"]
    assert d["busy"] is True and d["runOff"] is True
    assert d["posts"] == [["/api/agents/lili/dev/schedule/catchup/run", {}]]  # only the first run
    assert d["dialogs"] == 1  # the run's own; the plans asked nothing
    assert d["switches"] and all(d["switches"])
    assert got["after"] == {"busy": False, "posts": 1, "switches": False}


def test_v5_5_a_plan_for_one_row_keeps_another_rows_open_form_and_shows_its_answer_on_its_row(tmp_path):
    """v5.5 review #14: a switch's plan closed the open form of another row (its edits lost), and its own answer was
    drawn only inside an open form. Now only the plan's own row's form closes, and a row without an open form shows
    its last answer under its line."""
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  await renderSchedule();
  await openRow(schedRow("catchup"));
  sch.form.topic = "edited, not saved";
  await toggleRow(schedRow("night-note"), false);
  const kept = { open: sch.open, topic: sch.form && sch.form.topic };
  const night = texts(row("night-note").all(), "sc-msg"), inForm = texts(row("catchup").all(), "sc-msg");
  await resetRow(schedRow("catchup"));  // its own row's plan: its form closes
  console.log(JSON.stringify({ kept, night, inForm, closed: sch.open,
                               catchup: texts(row("catchup").all(), "sc-msg") }));
})();
"""))
    assert got["kept"] == {"open": "catchup", "topic": "edited, not saved"}
    assert len(got["night"]) == 1 and got["night"][0].startswith("turn off night-note on dev: done")
    assert got["inForm"] == []
    assert got["closed"] is None and got["catchup"][0].startswith("reset catchup to the authored row on dev: done")


def test_v5_5_a_preview_that_failed_after_a_newer_one_answered_is_dropped(tmp_path):
    """v5.5 review #8: ``livePreview``'s ``catch`` skipped the staleness check its success branch has, so a slow 5h
    preview failing after the 6h one answered showed "HTTP 502" under a form that says 6h."""
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  await renderSchedule();
  await openRow(schedRow("catchup"));
  let release;
  const held = new Promise((r) => { release = r; });
  GATE = async (body) => { if (body.row.every === "5h") { await held; throw new Error("HTTP 502"); } return A.preview_ok; };
  sch.form.every = "5h";
  const slow = livePreview();
  sch.form = { ...sch.form, every: "6h" };
  await livePreview();
  release();
  await slow;
  console.log(JSON.stringify({ preview: sch.preview, box: texts(all(), "sc-preview").join(" ") }));
})();
"""))
    assert got["preview"] == answers["preview_ok"]
    assert "HTTP 502" not in got["box"]


def test_v5_5_the_schedule_view_says_a_minute_as_a_day_and_a_time_and_lists_the_missed_ones():
    got = _node_eval(_schedule_script({}, """
const now = "2026-11-10T15:00";
console.log(JSON.stringify({
  when: ["2026-11-10T08:30", "2026-11-11T07:10", "2026-11-09T23:30", "2026-11-13T23:10", "2026-11-16T08:00",
         "2026-11-17T08:00", "2026-12-31T00:30"].map((m) => minuteText(m, now)),
  odd: [minuteText(null, now), minuteText("soon", now), minuteText("2026-11-10T08:30", null)],
  missed: [missedWords("catchup", ["2026-11-10T10:30"], now),
           missedWords("brief", ["2026-11-09T08:00", "2026-11-10T08:00"], now)],
  plural: [plural("schedule.thenMissed", 1, { n: 1 }), plural("schedule.thenMissed", 4, { n: 4 })],
  idle: formBody({ name: " muse ", directive: "think", seeds: null, topic: "", show: false, enabled: true, kind: "idle",
                   every: "2h", between: ["08:30", ""], idle: "15m", at: "07:10", days: ["mon"] }),
  seeds: formBody({ name: "muse-silent", directive: null, seeds: "core/think_seeds.md", topic: "", show: false,
                    enabled: true, kind: "every", every: "1h", between: ["", " "], idle: "", at: "", days: [] }),
}));
"""))
    assert got["when"] == ["today 08:30", "tomorrow 07:10", "yesterday 23:30", "Fri 23:10", "Mon 08:00",
                           "11-17 08:00", "12-31 00:30"]
    assert got["odd"] == ["—", "soon", "11-10 08:30"]
    assert got["missed"] == ["catchup didn't fire at today 10:30",
                             "brief didn't fire at yesterday 08:00 and today 08:00"]
    assert got["plural"] == ["then missed 1", "then missed 4"]
    assert got["idle"] == {"name": "muse", "topic": "", "show": False, "enabled": True, "kind": "idle",
                           "directive": "think", "idle": "15m"}  # only the chosen kind's fields go
    assert got["seeds"] == {"name": "muse-silent", "topic": "", "show": False, "enabled": True, "kind": "every",
                            "seeds": "core/think_seeds.md", "every": "1h"}  # a blank window is left out


def test_v5_5_an_action_that_ends_after_an_instance_switch_never_draws_the_old_instances_rows(tmp_path):
    """v5.5 review #5: an instance switch kept the old ``data``, so a dev action's ``finally`` → ``drawSchedule()``
    drew dev's rows under prod's red buttons until prod's answer came — a dev row opened there saved to prod. Now the
    switch drops the data and the view draws nothing until the new instance's own answer."""
    answers = _schedule_answers(tmp_path)
    got = _node_eval(_schedule_script(answers, """
(async () => {
  await renderSchedule();
  const dev = byClass(all(), "sc-row").length;
  let release;
  HOLD = new Promise((r) => { release = r; });
  state.instance = "prod";
  const pending = renderSchedule();  // prod's GET held: the switch is on its way
  SECTION.replaceChildren();
  drawSchedule();  // what a dev action's finally does meanwhile
  const during = { nodes: SECTION.children.length, data: sch.data, instance: sch.instance };
  release();
  await pending;
  console.log(JSON.stringify({ dev, during, after: byClass(all(), "sc-row").map((r) => r.attrs["data-name"]),
                               red: byClass(all(), "btn-confirm-prod").length > 0 }));
})();
"""))
    assert got["dev"] > 0
    assert got["during"] == {"nodes": 0, "data": None, "instance": "prod"}  # nothing drawn from dev's answer
    assert got["after"] == [r["name"] for r in answers["prod"]["rows"]]


def test_v5_5_a_models_action_that_ends_after_an_instance_switch_draws_nothing_of_the_old_instance(tmp_path):
    answers = _models_answers(tmp_path)
    got = _node_eval(_models_script(answers, """
(async () => {
  await renderModels();
  let release;
  HOLD = new Promise((r) => { release = r; });
  state.instance = "prod";
  const pending = renderModels();
  SECTION.replaceChildren();
  drawModels();  // a dev Save's or Now's finally, while prod's answer is held
  const during = { nodes: SECTION.children.length, data: mdl.data };
  release();
  await pending;
  console.log(JSON.stringify({ during, instance: mdl.data.instance, cards: byClass(all(), "mo-card").length }));
})();
"""))
    assert got["during"] == {"nodes": 0, "data": None}
    assert got["instance"] == "prod" and got["cards"] > 0


# --- v5.6 LUMI-369: the Texts view -----------------------------------------------------------------------------------

NUDGES, CLOSENESS = "core/nudges.md", "core/closeness.md"


def _texts_answers(tmp_path):
    """The real answers of the texts world (admin/texts.py over tests/_admin_world.py): dev with its nudges changed
    here and the release's text moved since (drifted), prod on the release's; the check of a good edit and of a
    closeness file with four levels; each plan's preview and a save's, a keep's and a rollback's write."""
    import json

    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, all_secret_values, build_world

    app, _cfg, runner, _servers, _health = build_world(tmp_path)
    client = TestClient(app)
    dev, prod = "/api/agents/lili/dev/texts", "/api/agents/lili/prod/texts"

    def get(path, /, **params):
        r = client.get(path, headers=AUTH, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    def post(path, /, **body):
        r = client.post(path, headers=AUTH, json=body)
        assert r.status_code == 200, r.text
        return r.json()

    runner.release_texts[("dev", NUDGES)] = "Один.\nДва.\nТри.\n"
    post(f"{dev}/save", path=NUDGES, text="Один.\nДва.\nТри мої.\n")
    runner.images["dev"]["release"] = "v5.7.0"
    runner.release_texts[("dev", NUDGES)] = "Один.\nДва з половиною.\nТри.\n"
    good, four = "Один.\nДва.\nТри мої й ще.\n", get(f"{dev}/file", path=CLOSENESS)["text"].split("## 5.")[0]
    out = {"list dev": get(dev), "list prod": get(prod), "good": good, "four": four,
           f"dev {NUDGES}": get(f"{dev}/file", path=NUDGES), f"dev {CLOSENESS}": get(f"{dev}/file", path=CLOSENESS),
           f"prod {NUDGES}": get(f"{prod}/file", path=NUDGES),
           "check good": post(f"{dev}/check", path=NUDGES, text=good),
           "check four": post(f"{dev}/check", path=CLOSENESS, text=four),
           "save_preview": post(f"{dev}/save", path=NUDGES, text=good, preview=True),
           "reset_preview": post(f"{dev}/reset", path=NUDGES, preview=True),
           "keep_preview": post(f"{dev}/keep", path=NUDGES, preview=True),
           "copy_preview": post(f"{dev}/copy", path=NUDGES, preview=True),
           "prod_preview": post(f"{prod}/save", path=NUDGES, text=good, preview=True)}
    ts = out[f"dev {NUDGES}"]["history"][0]["ts"]
    out["rollback_preview"] = post(f"/api/history/dev/{ts}/preview")
    out["save"] = post(f"{dev}/save", path=NUDGES, text=good, hashes=out["save_preview"]["hashes"])
    assert out[f"dev {NUDGES}"]["drifted"] and out[f"prod {NUDGES}"]["state"] == "release"
    text = json.dumps(out)
    assert not any(v in text for v in all_secret_values())
    return out


def _texts_section() -> str:
    js = _js()
    return js[js.index("// --- the Texts view"):js.index("// --- the Schedule view")]


def _texts_script(answers, body):
    """The Texts view in node over the real answers: api answers by path (a file by its instance and name; a plan's
    preview or write by its route); every call is recorded with its body; the dialog resolves CONFIRM."""
    import json

    js = _js()

    def line(name):
        i = js.index(f"const {name} = ")
        return js[i:js.index("\n", i) + 1]

    shared = (line("asText") + line("sentence") + js[js.index("const restartedText = "):js.index("function plural(")]
              + js[js.index("const ACTIONS = "):js.index("async function renderHistory(")])
    run_write = js[js.index("async function runWrite("):js.index("\n}\n", js.index("async function runWrite(")) + 3]
    return (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
            + f"\nconst STRINGS = {json.dumps(_strings())};\nconst A = {json.dumps(answers)};\n"
            + """
const state = { view: "texts", instance: "dev", agent: "lili", token: "TOKEN-XYZ-123", lastAction: null };
const SECTION = new N("section"), calls = [], dialogs = [], toasts = [], leaving = {};
const $ = (sel) => sel === "#texts" ? SECTION : null;
const window = { addEventListener: (k, f) => { leaving[k] = f; } };
let CONFIRM, CHECK = "check good", PREVIEW = null, MOVED = null, HOLD = null, FAIL = null;  // FAIL: a path that throws
const showToast = (m, tone) => toasts.push([m, tone || "ok"]);
const confirmDialog = async (o) => { dialogs.push({ instance: o.instance, title: o.title, action: o.action,
  body: o.body.textContent.replace(/\\s+/g, " ").trim() }); return CONFIRM; };
const api = async (path, opts = {}) => {
  const body = opts.body ? JSON.parse(opts.body) : null;
  calls.push({ path, method: opts.method || "GET", body });
  if (FAIL && FAIL(path, body)) throw new Error("Failed to fetch");
  const m = /^\\/api\\/agents\\/lili\\/(\\w+)\\/texts(?:\\/(\\w+))?(?:\\?path=(.*))?$/.exec(path);
  if (m && !m[2]) return A[`list ${m[1]}`];
  if (m && m[2] === "file") {
    if (HOLD) await HOLD;
    const f = A[`${m[1]} ${decodeURIComponent(m[3])}`];
    return MOVED ? { ...f, hashes: MOVED } : f;
  }
  if (m && m[2] === "check") return A[CHECK];
  if (m && body.preview) return A[PREVIEW || (m[1] === "prod" ? "prod_preview" : `${m[2]}_preview`)];
  if (path.startsWith("/api/history/") && path.endsWith("/preview")) return A.rollback_preview;
  if (m || path.endsWith("/rollback")) return A.save;
  throw new Error(`unexpected ${path}`);
};
""" + _view_helpers("t", "el", "askConfirm", "setAction", "actionLine", "diffLines", "diffBlock", "whenOf")
            + shared + run_write + _texts_section()
            + """
const all = () => SECTION.all();
const byClass = (nodes, c) => nodes.filter((n) => (n.className || "").split(" ").includes(c));
const words = (n) => n.textContent.replace(/\\s+/g, " ").trim();
const texts = (c) => byClass(all(), c).map(words);
const button = (text) => all().find((n) => n.tag === "button" && words(n).startsWith(text));
const on = (text) => { const b = button(text); return b ? !("disabled" in b.attrs) : null; };
const click = (text) => { if (!on(text)) throw new Error(`no active button "${text}"`); return button(text).on.click(); };
const file = (path) => all().find((n) => n.attrs["data-path"] === path);
const area = () => all().find((n) => n.tag === "textarea");
const type = (text) => { area().value = text; return area().on.input({ target: area() }); };  // as the browser does
const pause = () => new Promise((r) => setTimeout(r, TEXT_CHECK_MS + 40));
const posts = () => calls.splice(0).filter((c) => c.method === "POST").map((c) => [c.path, c.body]);
""" + body)


def _texts_eval(tmp_path, body):
    answers = _texts_answers(tmp_path)
    return answers, _node_eval(_texts_script(answers, "(async () => { const out = {};\n" + body
                                             + "\nconsole.log(JSON.stringify(out)); })();"))


def test_v5_6_the_texts_view_lists_the_files_with_their_marks_and_shows_a_drifted_one_whole(tmp_path):
    answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{NUDGES}";
  await renderTexts();
  out.files = byClass(all(), "tx-file").map(words);
  out.head = texts("tx-head")[0]; out.text = area().value; out.check = texts("tx-check"); out.notes = texts("tx-note");
  out.drift = byClass(all(), "col").map(words); out.line = texts("line")[0];
  out.save = on("Save"); out.buttons = ["Take the release", "Keep mine", "Merge by hand", "Reset", "Copy to prod"].map(on);
  await click("Diff before saving");
  out.since = texts("tx-strip")[0];
  await click("History");
  out.history = texts("tx-entry");
  out.html = all().some((n) => "innerHTML" in n.attrs || Object.values(n.attrs).some((v) => v.includes("TOKEN-XYZ")));
  state.instance = "prod";
  await renderTexts();
  out.prod = {{ drift: texts("tx-drift"), copy: on("Copy to prod"), reset: on("Reset"), patch: on("Download"),
               delta: texts("tx-delta"), red: button("Save").className }};
""")
    assert len(got["files"]) == 12
    row = next(f for f in got["files"] if f.startswith(NUDGES))
    assert "changed here" in row and "drifted" in row and row.endswith(" KB")
    assert sum("changed here" in f for f in got["files"]) == 1
    assert "≈" in got["head"] and "tokens since the release" in got["head"] and "one line per idle nudge" in got["head"]
    assert got["text"] == "Один.\nДва.\nТри мої.\n" and got["check"] == [
        "check passed — 3 lines, no unknown placeholders"]
    assert any("doesn't read the file now" in n for n in got["notes"])  # dev's scheduler runs instead of the nudge
    assert "test" in got["line"]  # the release the copy was made from
    release, mine = got["drift"]
    assert "v5.7.0" in release and "+Два з половиною." in release and "мої" not in release
    assert "+Три мої." in mine and "половиною" not in mine
    assert got["save"] is False and got["buttons"] == [True] * 5
    assert "+Три мої." in got["since"]
    assert len(got["history"]) == 1 and "+1 −1 lines" in got["history"][0] and "Roll back" in got["history"][0]
    assert got["html"] is False
    assert got["prod"] == {"drift": [], "copy": None, "reset": False, "patch": False, "delta": [],
                           "red": "btn btn-primary btn-confirm-prod"}


def test_v5_6_an_edit_is_checked_as_he_types_kept_across_files_and_instances_and_saved_as_a_plan(tmp_path):
    answers, got = _texts_eval(tmp_path, f"""
  const good = A.good;
  tv.path = "{NUDGES}";
  await renderTexts();
  calls.length = 0;
  type(good + "x"); type(good);
  out.typing = {{ save: on("Save"), check: texts("tx-check"), mark: texts("unsaved"), leave: 0 }};
  await pause();
  out.checked = {{ posts: posts(), save: on("Save"), check: texts("tx-check"), delta: texts("tx-delta") }};
  const ev = {{ preventDefault() {{ out.typing.leave += 1; }} }};
  leaving.beforeunload(ev);
  await file("{CLOSENESS}").on.click();
  out.other = {{ text: area().value === A["dev {CLOSENESS}"].text, unsaved: words(file("{NUDGES}")).includes("unsaved") }};
  state.instance = "prod"; await renderTexts(); state.instance = "dev"; await renderTexts();
  await file("{NUDGES}").on.click();
  out.back = area().value === good;
  posts();
  await click("Diff before saving");
  out.diff = texts("tx-strip")[0];
  posts(); CONFIRM = null;
  await click("Save");
  out.cancel = {{ posts: posts(), msg: texts("tx-msg"), kept: area().value === good, dialog: dialogs.splice(0) }};
  CONFIRM = undefined;
  await click("Save");
  out.saved = {{ posts: posts(), msg: texts("tx-msg"), unsaved: texts("unsaved"), drafts: Object.keys(tv.drafts), toasts }};
  leaving.beforeunload(ev);
""")
    path = "/api/agents/lili/dev/texts"
    assert got["typing"] == {"save": False, "check": ["checking…"], "mark": ["unsaved"], "leave": 1}
    assert got["checked"]["posts"] == [[f"{path}/check", {"path": NUDGES, "text": answers["good"]}]]  # once, the last text
    assert got["checked"]["save"] is True and got["checked"]["check"][0].startswith("check passed — 3 lines")
    assert got["other"] == {"text": True, "unsaved": True} and got["back"] is True
    assert "+Три мої й ще." in got["diff"]
    preview = {"path": NUDGES, "text": answers["good"], "merge": False, "preview": True}
    assert got["cancel"]["posts"] == [[f"{path}/save", preview]] and got["cancel"]["kept"] is True
    assert got["cancel"]["msg"] == [f"save {NUDGES} on dev: cancelled — nothing sent"]
    (d,) = got["cancel"]["dialog"]
    assert d["instance"] == "dev" and d["title"] == f"Save {NUDGES} on dev?" and "+Три мої й ще." in d["body"]
    assert "nothing is restarted" in d["body"]  # the plan's own note: dev doesn't read this file now
    assert got["saved"]["posts"][1] == [f"{path}/save", {"path": NUDGES, "text": answers["good"], "merge": False,
                                                         "hashes": answers["save_preview"]["hashes"]}]
    assert got["saved"]["unsaved"] == [] and got["saved"]["drafts"] == [] and got["saved"]["toasts"]
    assert "done" in got["saved"]["msg"][0]


def test_v5_6_a_refused_check_says_why_and_turns_save_off_and_a_file_changed_meanwhile_is_not_written_over(tmp_path):
    answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{CLOSENESS}";
  await renderTexts();
  CHECK = "check four";
  type(A.four); await pause();
  out.four = {{ check: texts("tx-check"), save: on("Save") }};
  await click("Discard the edit");
  out.discarded = {{ text: area().value === A["dev {CLOSENESS}"].text, discard: on("Discard the edit") }};
  CHECK = "check good";
  await file("{NUDGES}").on.click();
  type(A.good); await pause();
  posts();
  A.save_preview.hashes = MOVED = {{ copy: "someone else's", base: "x", release: "y" }};
  await click("Save");  // refused: the file is read again, the edit kept
  out.race = {{ posts: posts(), msg: texts("tx-msg"), dialogs: dialogs.length, kept: area().value === A.good }};
  out.moved = {{ check: texts("tx-check"), save: on("Save"), kept: area().value === A.good }};
  await click("Discard the edit");
  type(A.good); await pause();
  out.anew = {{ check: texts("tx-check"), save: on("Save") }};  // started from the new text: it can be saved
""")
    assert "can't be saved" in got["four"]["check"][0] and "no level 5" in got["four"]["check"][0]
    assert got["four"]["save"] is False and got["discarded"] == {"text": True, "discard": None}
    assert [c[0].split("/")[-1] for c in got["race"]["posts"]] == ["save", "check"]  # the preview, never the write
    assert got["race"]["dialogs"] == 0 and got["race"]["kept"] is True
    assert "changed on dev after you began editing" in got["race"]["msg"][0]
    assert "after you began editing" in got["moved"]["check"][0]
    assert got["moved"]["save"] is False and got["moved"]["kept"] is True
    assert got["anew"]["save"] is True and "after you began editing" not in got["anew"]["check"][0]


def test_v5_6_drift_the_copy_to_prod_the_rollback_and_a_save_on_prod_each_send_their_plan(tmp_path):
    answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{NUDGES}";
  await renderTexts();
  posts();
  await click("Take the release"); out.take = posts();
  await click("Keep mine"); out.keep = posts();
  await click("Merge by hand");
  out.merging = {{ note: texts("merging"), save: on("Save"), check: posts().length }};
  await click("Save"); out.merge = posts();
  await click("History"); await click("Roll back"); out.rollback = posts();
  dialogs.length = 0; CONFIRM = "prod";
  await click("Copy to prod"); out.copy = {{ posts: posts(), dialog: dialogs.splice(0)[0] }};
  state.instance = "prod"; await renderTexts();
  type(A.good); await pause(); posts();
  await click("Save"); out.prod = {{ posts: posts(), dialog: dialogs.splice(0)[0] }};
""")
    dev, p = "/api/agents/lili/dev/texts", {"path": NUDGES}
    for what in ("take", "keep"):
        route = "reset" if what == "take" else "keep"
        assert [c[0] for c in got[what]] == [f"{dev}/{route}"] * 2
        assert got[what][0][1] == p | {"preview": True}
        assert got[what][1][1] == p | {"hashes": answers[f"{route}_preview"]["hashes"]}
    assert got["merging"]["save"] is True and "Merging by hand" in got["merging"]["note"][0]
    assert got["merge"][0][1] == p | {"text": answers[f"dev {NUDGES}"]["text"], "merge": True, "preview": True}
    ts = answers[f"dev {NUDGES}"]["history"][0]["ts"]
    assert [c[0] for c in got["rollback"]] == [f"/api/history/dev/{ts}/preview", f"/api/history/dev/{ts}/rollback"]
    assert got["rollback"][1][1]["hashes"] == answers["rollback_preview"]["hashes"]
    assert got["copy"]["dialog"]["instance"] == "prod" and got["copy"]["posts"][1][1]["confirm"] == "prod"
    assert got["copy"]["posts"][1][0] == f"{dev}/copy"
    assert got["prod"]["dialog"]["instance"] == "prod"
    assert got["prod"]["posts"][1][0] == "/api/agents/lili/prod/texts/save"
    assert got["prod"]["posts"][1][1]["confirm"] == "prod"


def test_v5_6_a_file_that_answers_after_another_was_opened_draws_nothing(tmp_path):
    _answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{CLOSENESS}";
  await renderTexts();
  let free; HOLD = new Promise((r) => {{ free = r; }});
  const slow = file("{NUDGES}").on.click();
  tv.path = "{CLOSENESS}"; tv.file = A["dev {CLOSENESS}"]; drawTexts();
  free(); await slow;
  out.head = texts("tx-head")[0];
""")
    assert got["head"].startswith(CLOSENESS)


def test_v5_6_review_typing_and_a_plan_leave_the_editor_and_the_scroll_where_they_are(tmp_path):
    """Code review #9, #10: each key rebuilt the drift panel, the list and the strip (their scroll back at the top), and
    each plan made a new editor (the cursor, the scroll and the focus lost)."""
    _answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{NUDGES}";
  await renderTexts();
  await click("Diff before saving");
  const editor = area(), drift = byClass(all(), "tx-drift")[0], list = byClass(all(), "tx-list")[0];
  type(A.good); await pause();
  const strip = () => byClass(all(), "tx-strip")[0];
  out.diff = words(strip()); strip().scrollTop = 40;
  const node = strip();
  type(A.good + "x");
  out.typed = {{ editor: area() === editor, drift: byClass(all(), "tx-drift")[0] === drift, list: byClass(all(), "tx-list")[0] === list,
                 strip: strip() === node, dimmed: node.className, still: words(node) === out.diff,
                 unsaved: words(file("{NUDGES}")).includes("unsaved") }};
  await pause();
  out.after = {{ top: strip().scrollTop, cls: strip().className }};
  byClass(all(), "tx-drift")[0].querySelectorAll(".al-diff")[1].scrollTop = 25;
  CONFIRM = null; const value = area().value;
  const saving = click("Save");
  out.during = area().readOnly;
  await saving;
  out.plan = {{ editor: area() === editor, value: area().value === value, readOnly: area().readOnly,
                focus: document.activeElement === editor,
                tops: byClass(all(), "tx-drift")[0].querySelectorAll(".al-diff").map((n) => n.scrollTop || 0) }};
  type(A["dev {NUDGES}"].text);
  out.undone = {{ unsaved: words(file("{NUDGES}")).includes("unsaved"), strip: words(strip()).startsWith("This copy against") }};
""")
    assert got["typed"] == {"editor": True, "drift": True, "list": True, "strip": True, "dimmed": "tx-strip stale",
                            "still": True, "unsaved": True}
    assert got["after"] == {"top": 40, "cls": "tx-strip"}
    assert got["during"] is True
    assert got["plan"] == {"editor": True, "value": True, "readOnly": False, "focus": True, "tops": [0, 25]}
    assert got["undone"] == {"unsaved": False, "strip": True}


def test_v5_6_review_keep_mine_moves_only_an_edit_made_over_the_text_it_was_shown_for(tmp_path):
    """Code review #6, #1, #19: "Keep mine" took away the page's guard against a change made elsewhere; it was planned
    over a release the page hadn't shown; and a merge begun and not typed in stayed as an edit equal to the text."""
    _answers, got = _texts_eval(tmp_path, f"""
  const key = "lili|dev|{NUDGES}", mine = A["dev {NUDGES}"].hashes, after = A.keep_preview.after;
  tv.path = "{NUDGES}";
  await renderTexts();
  await click("Merge by hand");
  await click("Keep mine"); out.empty = key in tv.drafts;
  type(A.good); await pause();
  const real = A["dev {NUDGES}"];
  A["dev {NUDGES}"] = {{ ...real, hashes: after }};  // what the write made of it
  await click("Keep mine");
  out.moved = {{ hashes: sameHashes(tv.drafts[key].hashes, after), save: on("Save"), merge: tv.drafts[key].merge }};
  tv.drafts[key].hashes = {{ copy: "before another tab's change", base: "b", release: "r" }};
  A.keep_preview.hashes = after;
  await click("Keep mine");
  out.other = {{ hashes: tv.drafts[key].hashes.copy, save: on("Save"), check: texts("tx-check")[0] }};
  posts(); dialogs.length = 0;
  A.keep_preview.hashes = {{ ...mine, release: "one that landed a second ago" }};
  await click("Keep mine");
  out.landed = {{ posts: posts().map((c) => c[0].split("/").at(-1)), dialogs: dialogs.length, msg: texts("tx-msg")[0] }};
""")
    assert got["empty"] is False
    assert got["moved"] == {"hashes": True, "save": True, "merge": False}
    assert got["other"]["hashes"] == "before another tab's change" and got["other"]["save"] is False
    assert "after you began editing" in got["other"]["check"]
    assert got["landed"]["posts"] == ["keep", "check"] and got["landed"]["dialogs"] == 0  # the preview, then the re-read
    assert "its release changed" in got["landed"]["msg"]


def test_v5_6_review_a_save_whose_reread_fails_is_still_a_save_and_the_file_opens_again(tmp_path):
    """Code review #8, #14: the read's failure took the place of "done", with the old text in the editor; and a file whose
    read failed couldn't be opened from its own button."""
    _answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{NUDGES}";
  await renderTexts();
  type(A.good); await pause();
  let written = false; const was = showToast;
  FAIL = (path, body) => {{ if (body && !body.preview && path.endsWith("/save")) written = true; return written && !body; }};
  await click("Save");
  out.saved = {{ msg: texts("tx-msg")[0], cls: byClass(all(), "tx-msg")[0].className, editor: !!area(), drafts: Object.keys(tv.drafts) }};
  FAIL = null;
  await file("{NUDGES}").on.click();
  out.again = !!area() && !texts("tx-msg").length;
  FAIL = (path) => path.includes("closeness");
  await file("{CLOSENESS}").on.click();
  out.failed = {{ msg: texts("tx-msg")[0], loading: texts("tx-area") }};
  FAIL = null;
  await file("{CLOSENESS}").on.click();
  out.opened = area().value === A["dev {CLOSENESS}"].text;
""")
    assert "done" in got["saved"]["msg"] and "couldn't be read again (Failed to fetch)" in got["saved"]["msg"]
    assert got["saved"]["cls"] == "tx-msg" and got["saved"]["editor"] is False and got["saved"]["drafts"] == []
    assert got["again"] is True and got["opened"] is True
    assert got["failed"] == {"msg": "Failed to fetch", "loading": []}


def test_v5_6_review_without_docker_a_draft_is_kept_in_sight_and_nothing_false_is_said(tmp_path):
    """Code review #15: "no changes" for a changed copy, a draft hidden, and a failed difference that dropped the check's
    own refusal. And a copy the server doesn't use says so (#2, #5)."""
    answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{NUDGES}";
  await renderTexts();
  await click("Diff before saving");
  type(A.good); await pause();
  const real = A["dev {NUDGES}"], none = {{ release: null, since_release: null, release_changed: null, yours_changed: null,
                                            drifted: false, tokens_change: null, size_change: null }};
  FAIL = (path, body) => !!body && path.endsWith("/save"); CHECK = "check four";
  type(A.good + "!"); await pause();
  out.check = {{ line: texts("tx-check")[0], save: on("Save"), strip: texts("tx-strip")[0] }};
  CHECK = "check good";
  A["dev {NUDGES}"] = {{ ...real, ...none, text: null, hashes: {{ ...real.hashes, release: "none" }} }};
  await renderTexts(); await pause();
  out.draft = {{ shown: area().value === A.good + "!", save: on("Save"), discard: on("Discard the edit"),
                 changed: texts("tx-check")[0].includes("after you began") }};
  await click("Discard the edit");
  out.nothing = texts("tx-area");
  A["dev {NUDGES}"] = {{ ...real, ...none, hashes: {{ ...real.hashes, release: "none" }} }};
  await renderTexts();
  out.strip = texts("tx-strip")[0];
  FAIL = null; type(A.good); await pause();
  A["dev {NUDGES}"] = real;
  await renderTexts(); await pause();
  out.back = on("Save");  // begun while Docker was silent, over the same copy: nothing was changed meanwhile
  const row = A["list dev"].files.find((f) => f.path === "{CLOSENESS}");
  row.state = "unreadable"; row.broken = "it can't be read";
  A["dev {CLOSENESS}"] = {{ ...A["dev {CLOSENESS}"], state: "unreadable", broken: "it can't be read" }};
  await renderTexts(); await file("{CLOSENESS}").on.click();
  out.broken = {{ row: words(file("{CLOSENESS}")), note: texts("tx-note"), reset: on("Reset"), patch: on("Download") }};
""")
    assert "can't be saved" in got["check"]["line"] and got["check"]["save"] is False
    assert "The difference didn't come — Failed to fetch" in got["check"]["strip"]
    assert got["draft"] == {"shown": True, "save": False, "discard": True, "changed": False}
    assert got["nothing"] == ["The release's text can't be read now, so there is nothing to edit."]
    assert "nothing to compare" in got["strip"] and "no changes" not in got["strip"]
    assert got["back"] is True
    assert "not used" in got["broken"]["row"] and got["broken"]["reset"] is True and got["broken"]["patch"] is False
    assert any("This copy isn't used — it can't be read" in n for n in got["broken"]["note"])


def test_v5_6_review_a_plan_that_fails_after_a_switch_says_so_and_an_older_read_draws_nothing(tmp_path):
    """Code review #16: the failure was said nowhere, or under the other instance's file."""
    _answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{NUDGES}";
  await renderTexts();
  type(A.good); await pause();
  let free; const gate = new Promise((r) => {{ free = r; }}), dialog = confirmDialog;
  FAIL = (path, body) => !!body && !body.preview && path.endsWith("/save");
  CONFIRM = gate;  // the dialog is open while the page goes to prod
  const saving = click("Save");
  await pause();
  state.instance = "prod"; await renderTexts();
  free(undefined); await saving;
  out.plan = {{ toasts: toasts.filter((x) => x[1] === "bad"), prod: texts("tx-msg"), kept: Object.keys(tv.drafts) }};
  FAIL = null; state.instance = "dev"; await renderTexts();
  let first; HOLD = new Promise((r) => {{ first = r; }});
  const slow = loadText(); HOLD = null;
  await loadText();
  A["dev {NUDGES}"] = {{ ...A["dev {NUDGES}"], text: "an older answer" }};
  first(); await slow;
  out.older = tv.file.text === "an older answer";
""")
    assert len(got["plan"]["toasts"]) == 1 and "refused" in got["plan"]["toasts"][0][0]
    assert got["plan"]["prod"] == [] and got["plan"]["kept"] == [f"lili|dev|{NUDGES}"]
    assert got["older"] is False


def test_v5_6_review_a_save_of_the_releases_own_text_says_one_thing(tmp_path):
    """Code review #19: "the copy is removed" and "written as dev's own copy" in one dialog."""
    _answers, got = _texts_eval(tmp_path, f"""
  tv.path = "{NUDGES}";
  await renderTexts();
  type(A.good); await pause();
  A.save_preview = {{ ...A.save_preview, notes: ["the text equals the release's — the copy is removed"],
                      after: {{ ...A.save_preview.after, copy: "none" }} }};
  await click("Save");
  out.body = dialogs[0].body;
""")
    assert "the copy is removed" in got["body"] and "own copy" not in got["body"]


def test_v5_6_review_the_sign_out_stops_the_waiting_check():
    js = _js()
    assert "clearTimeout(tv.timer);" in js[js.index("function logout("):js.index('$("#login-form")')]


def test_v5_6_review_a_diff_keeps_a_removed_line_that_begins_with_two_dashes():
    """Code review #13: "-- note" removed is "--- note" in a diff, and it was taken for a file's name."""
    import json

    from admin.texts import diff

    a, b = "один\n-- нотатка\n++ x\nтри\n", "один\n++ y\nтри\n"
    two = diff(a, b, "x (now)", "x (after)") + diff("a\n", "b", "y (now)", "y (after)")
    got = _node_eval(_whole("diffLines") + f"console.log(JSON.stringify(diffLines({json.dumps(two)})));")
    assert got == [" один", "--- нотатка", "-++ x", "+++ y", " три", "-a", "+b", "\\ No newline at end of file", ""]


def test_v5_6_review_a_late_failure_of_one_instance_leaves_the_others_page(tmp_path):
    """Code review #11: dev's request failed after the switch, and its error replaced prod's page."""
    got = _node_eval(FAKE_DOM + LOG_DOM + """
const state = { view: "prompt", instance: "dev" }, SECTION = new N("section"), out = {};
const $ = () => SECTION, t = (k) => k;
document.querySelectorAll = () => [SECTION];
const viewDef = () => ({ id: "prompt", label: "p", section: "prompt" }), stopFollow = () => {}, closeRule = () => {}, leavePictures = () => {}, alv = {}, BODY = {};
const instanceInfo = () => ({ up: true }), loadingState = () => new N("loading"), errorState = () => new N("error");
let fail;
const VIEWS = { prompt: async () => {
  if (state.instance === "dev") await new Promise((_, no) => { fail = no; });
  SECTION.replaceChildren(new N("page"));
} };
async """ + _whole("renderView") + """
(async () => {
  const slow = renderView(true);
  state.instance = "prod"; await renderView(true);
  fail(new Error("timeout")); await slow;
  out.switched = SECTION.children.map((n) => n.tag);
  state.instance = "dev";
  const here = renderView(true); fail(new Error("timeout")); await here;
  out.here = SECTION.children.map((n) => n.tag);
  console.log(JSON.stringify(out));
})();
""")
    assert got == {"switched": ["page"], "here": ["error"]}


def test_v5_6_the_texts_view_is_in_the_rail_and_its_strings_and_icons_exist():
    import re

    js, strings, section = _js(), _strings(), _texts_section()
    assert "texts: renderTexts" in js[js.index("const VIEWS = "):]
    assert '{ id: "texts", label: "nav.views.texts", icon: "text-aa", section: "texts" }' in js
    assert '<section id="texts" class="view" hidden></section>' in (STATIC / "index.html").read_text(encoding="utf-8")
    keys = set(re.findall(r'"((?:texts|configHistory|actions|settings)\.[\w.]+)"', section))
    assert len(keys) > 45 and not [k for k in keys if not _has(strings, k)]
    used = {f"texts.{k}" for k in strings["texts"]}
    assert used <= keys, used - keys  # no string left over from an earlier wording
    icons = (STATIC / "icons.js").read_text(encoding="utf-8")
    assert not [i for i in re.findall(r'(?:icon|note|button|strip|line)\([^)"]*"([a-z]+(?:-[a-z]+)+)"', section)
                if f'"{i}":' not in icons]
    assert "innerHTML" not in section


# --- v5.6 (LUMI-370): the Prompt view -----------------------------------------------------------------------------------

def _prompt_section() -> str:
    js = _js()
    return js[js.index("// --- the Prompt view"):js.index("// --- her: what the State view")]


def _prompt_eval(tmp_path, body):
    """The Prompt view in node over the panel's real answers: dev's turn, and each state without one; ``COPY`` is what the
    browser answers to a copy, ``copied`` what it was given."""
    import json

    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, build_world, prompt_answer

    app, _cfg, _runner, servers, _health = build_world(tmp_path)
    client = TestClient(app)

    def get():
        r = client.get("/api/agents/lili/dev/prompt", headers=AUTH)
        assert r.status_code == 200, r.text
        return r.json()

    answers = {"old": get()}
    servers.prompts["dev"] = None
    answers["none"] = get()
    servers.prompts["dev"] = served = prompt_answer()
    answers["turn"] = get()
    servers.prompts["dev"] = prompt_answer(cache=False)
    answers["uncached"] = get()
    servers.prompts["dev"] = prompt_answer(status="running", tokens=None, model=None, latency_ms=None)
    answers["running"] = get()
    servers.down.add("dev")
    answers["down"] = get()
    js = _js()
    line = js[js.index("const kb = "):]
    script = (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
              + f"\nconst STRINGS = {json.dumps(_strings())};\nconst A = {json.dumps(answers)};\n"
              + """
const state = { view: "prompt", instance: "dev", agent: "lili", token: "TOKEN-XYZ-123" };
const SECTION = new N("section"), copied = [], toasts = [], calls = [], jumps = [];
let ANSWER = "turn", COPY = true;
const $ = (sel) => sel === "#prompt" ? SECTION
  : { scrollIntoView: () => jumps.push([sel, SECTION.all().some((n) => `#${n.attrs.id}` === sel)]) };
const pad2 = (n) => String(n).padStart(2, "0"), clock = (d) => d.toTimeString().slice(0, 8);
const showToast = (m, tone) => toasts.push([m, tone || "ok"]);
const copyText = async (text) => { copied.push(text); return COPY; };
const retryNow = () => {}, renderView = () => {};
const api = async (path) => { calls.push(path); return A[ANSWER]; };
""" + line[:line.index("\n") + 1] + _view_helpers("t", "el", "plural", "emptyState", "errorState", "localStamp")
              + _prompt_section() + """
const all = () => SECTION.all();
const byClass = (c) => all().filter((n) => (n.className || "").split(" ").includes(c));
const words = (n) => n.textContent.replace(/\\s+/g, " ").trim();
const texts = (c) => byClass(c).map(words);
const button = (text) => all().find((n) => n.tag === "button" && words(n).startsWith(text));
const nodes = (c) => byClass(c)[0].children.filter((n) => n instanceof N);  // without the empty text nodes
const pre = (name) => all().find((n) => n.attrs["data-name"] === name).all().find((n) => n.tag === "pre").textContent;
const out = {};
(async () => {
""" + body + """
  console.log(JSON.stringify(out));
  process.exit(0);
})();
""")
    return served, _node_eval(script)


def test_v5_6_the_prompt_view_shows_the_turn_its_sections_and_the_split_between_the_right_ones(tmp_path):
    served, got = _prompt_eval(tmp_path, """
  await renderPrompt();
  Object.assign(out, { strip: texts("cell"), turn: texts("pr-turn")[0], outline: nodes("pr-outline").map(words),
    body: nodes("pr-body").map((n) => n.attrs["data-name"] || n.attrs.id || n.className), split: texts("pr-split"), calls,
    figures: texts("figures"), folded: pre("canon"), facts: pre("facts"), more: words(button("Show the remaining")),
    roles: texts("role"), msg: words(byClass("pr-msg").at(-1)), html: words(SECTION) });
  button("The canon").on.click(); out.jumps = jumps;
  button("Show the remaining").on.click(); out.canon = pre("canon");
  button("Show 3 earlier").on.click(); out.all = texts("role").length;
  await renderPrompt(); out.kept = pre("canon") === out.canon;
  A.turn = { ...A.turn, prompt: { ...A.turn.prompt, at: "2026-11-10T15:10:00+00:00" } };  // the next turn
  await renderPrompt(); out.refolded = pre("canon") === out.folded;
""")
    names = [s["name"] for s in served["sections"]]
    first_new = next(i for i, s in enumerate(served["sections"]) if not s["cached"])
    assert 0 < first_new < len(names)
    assert got["body"] == [*names[:first_new], "pr-split", *names[first_new:], "pr-messages"]
    assert got["outline"][1 + first_new] == "cache split" and got["outline"][1].startswith("The canon")
    assert len(got["split"]) == 1 and "20,000 tokens read, 300 written" in got["split"][0]
    assert [c.split()[-1] for c in got["strip"][:4]] == ["1,200", "20,000", "300", "500"]
    assert got["strip"][4] == f"system {served['system_bytes'] / 1024:.1f} KB"
    assert "window" in got["turn"] and "claude-haiku-4-5 · $0.00" in got["turn"] and "4.2 s" in got["turn"]
    canon = served["sections"][0]["text"]
    assert canon.startswith(got["folded"]) and 800 < len(got["folded"]) <= 1600 and got["canon"] == canon
    assert "tokens" in got["figures"][0] and got["facts"] == next(s["text"] for s in served["sections"] if s["name"] == "facts")
    assert len(got["roles"]) == 6 and got["all"] == 9 and got["msg"].endswith("[1 image]")
    assert got["jumps"] == [["#pr-0", True]] and got["kept"] is True and got["refolded"] is True
    assert got["calls"][0] == "/api/agents/lili/dev/prompt" and "TOKEN-XYZ" not in got["html"]


def test_v5_6_both_copies_are_the_exact_text_folded_parts_included_and_a_refusal_is_said(tmp_path):
    served, got = _prompt_eval(tmp_path, """
  await renderPrompt();
  await button("Copy the system part").on.click(); out.system = copied.at(-1); out.done = texts("done");
  await button("Copy the whole prompt").on.click(); out.whole = copied.at(-1); out.doneAll = texts("done");
  await new Promise((r) => setTimeout(r, COPIED_MS + 60)); out.after = texts("done");
  COPY = false; await button("Copy the whole prompt").on.click(); out.refused = texts("done"); out.toasts = toasts;
""")
    system = "\n\n".join(s["text"] for s in served["sections"])
    assert got["system"] == system and len(system.encode()) == served["system_bytes"]
    lines = [f"{m['role']}: {m['text']}" for m in served["messages"]]
    assert got["whole"] == "\n".join(["[SYSTEM]", system, "", "[MESSAGES]", *lines]) + " [1 image]"
    assert got["done"] == [f"Copied — {len(system.encode()) / 1024:.1f} KB"]
    assert got["doneAll"] == [f"Copied — {len(got['whole'].encode()) / 1024:.1f} KB"]
    assert got["after"] == [] and got["refused"] == [] and [t[1] for t in got["toasts"]] == ["bad"]


def test_v5_9_1_the_prompts_head_stays_while_its_text_scrolls(tmp_path):
    """Live 2026-12-25: choosing a part of the prompt scrolled the whole page, the figures and the copy buttons with it.
    The head stands outside of what scrolls; a refresh, a copy and an opened part keep the place, another instance starts
    at the top."""
    _served, got = _prompt_eval(tmp_path, """
  await renderPrompt();
  const top = (c) => byClass(c)[0].scrollTop || 0, tops = () => ["pr-layout", "pr-outline", "pr-body"].map(top);
  out.parts = nodes("pr-layout").map((n) => n.className); out.page = SECTION.children.map((n) => n.className);
  byClass("pr-outline")[0].scrollTop = 40; byClass("pr-body")[0].scrollTop = 900;
  await renderPrompt(); out.refreshed = tops();
  await button("Copy the whole prompt").on.click(); out.copied = tops();
  button("Show the remaining").on.click(); out.opened = tops();
  byClass("pr-layout")[0].scrollTop = 300; await renderPrompt(); out.narrow = tops();
  SECTION.replaceChildren(el("div", { class: "state-loading" }));  // renderView, when the instance is switched
  state.instance = "prod"; await renderPrompt(); out.other = tops();
""")
    assert got["page"] == ["pr-top", "pr-layout"] and got["parts"] == ["pr-outline", "pr-body"]
    assert got["refreshed"] == got["copied"] == got["opened"] == [0, 40, 900]
    assert got["narrow"] == [300, 40, 900] and got["other"] == [0, 0, 0]
    css = (STATIC / "panel.css").read_text(encoding="utf-8")
    rule = lambda sel: css[css.index(f"\n{sel} {{"):].split("}")[0]  # noqa: E731
    assert "position: absolute; inset: 0" in rule("#prompt.view") and "flex: none" in rule(".pr-top")
    assert "flex: 1; min-height: 0" in rule(".pr-layout") and "minmax(0, 1fr); gap" in rule(".pr-layout")
    assert all("max-height: 100%" in rule(s) and "auto" in rule(s) for s in (".pr-outline", ".pr-body"))


def test_v5_6_review_a_cut_prompt_says_so_when_copied_and_folding_never_splits_a_character(tmp_path):
    """Code review #17, #18: the copy of a prompt the server cut looked whole; folding at a fixed length cut an emoji in
    two; and two sections of one name both led to the first."""
    _served, got = _prompt_eval(tmp_path, """
  const p = A.turn.prompt, [first, ...rest] = p.sections;
  const emoji = "x".repeat(PROMPT_FOLD - 1) + "🌊".repeat(40);
  A.turn = { ...A.turn, prompt: { ...p, sections: [{ ...first, text: emoji }, { ...first, text: "друга" }, ...rest],
                                  messages: p.messages.map((m, i) => ({ ...m, cut: i === 1 })) } };
  await renderPrompt();
  out.fold = pre("canon").length;
  byClass("pr-link")[1].on.click(); out.jumps = jumps;
  await button("Copy the system part").on.click(); out.system = texts("done")[0];
  await button("Copy the whole prompt").on.click(); out.whole = texts("done")[0];
  A.turn = { ...A.turn, prompt: { ...p, sections: [], cache: false } };
  await renderPrompt();
  out.empty = ["Copy the system part", "Copied", "Copy the whole prompt"].map((x) => button(x) && "disabled" in button(x).attrs);
""")
    assert got["fold"] == 1599  # one unit less: the emoji stays whole, in the part to be shown
    assert got["jumps"] == [["#pr-1", True]]
    assert "left out" not in got["system"] and "the rest is left out" in got["whole"]
    assert got["empty"][0] is True and got["empty"][2] is not True


def test_v5_6_the_prompt_view_without_a_turn_an_older_server_one_down_and_a_turn_still_running(tmp_path):
    _served, got = _prompt_eval(tmp_path, """
  for (const k of ["none", "old", "down", "running", "uncached"]) {
    ANSWER = k; await renderPrompt();
    out[k] = words(SECTION); out[`${k} split`] = byClass("pr-split").length + byClass("pr-cut").length;
  }
  state.instance = "prod"; SECTION.replaceChildren(); drawPrompt(); out.other = SECTION.children.length;
""")
    assert got["none"].startswith("No turn yet since the restart") and "dev" in got["none"]
    assert "older" not in got["none"] and "runs a version without this view" in got["old"]
    assert "didn't answer: unreachable" in got["down"]
    assert "still running" in got["running"] and got["running"].count("—") >= 4 and "$" not in got["running"]
    assert got["uncached split"] == 0 and got["running split"] == 2  # prompt caching off: no split to show
    assert got["other"] == 0  # dev's prompt is never drawn on prod's page


def test_v5_6_the_prompt_view_is_in_the_rail_and_its_strings_and_icons_exist():
    import re

    from core.prompt import system_sections

    js, strings, section = _js(), _strings(), _prompt_section()
    assert "prompt: renderPrompt" in js[js.index("const VIEWS = "):]
    assert '{ id: "prompt", label: "nav.views.prompt", icon: "terminal-window", section: "prompt" }' in js
    assert '<section id="prompt" class="view" hidden></section>' in (STATIC / "index.html").read_text(encoding="utf-8")
    keys = set(re.findall(r'"((?:prompt|texts|nav\.views)\.[\w.]+)"', section)) | {"prompt.imagesOne"}
    keys |= {f"prompt.counts.{k}" for k in strings["prompt"]["counts"]}
    assert not [k for k in keys if not _has(strings, k)]
    unused = {f"prompt.{k}" for k in strings["prompt"]} - keys - {"prompt.counts", "prompt.sections"}
    assert not unused, unused
    prefix, tail = system_sections([("canon", "C")], ["с"], ["д"], ["т"], ["ф"], "к", "стиль", True, True, True, "зараз",
                                   "настрій", "близько", "думки", "було", "факт", "Агора")
    names = {n for n, _ in [*prefix, *tail]} | {"inner_voice", "news_rule", "web_rule", "journal_rule", "voice_tags"}
    assert set(strings["prompt"]["sections"]) == names  # each of her prompt's sections has its label
    icons = (STATIC / "icons.js").read_text(encoding="utf-8")
    assert not [i for i in re.findall(r'(?:icon|emptyState)\("([a-z-]+)"', section) if f'"{i}":' not in icons
                and f"  {i}:" not in icons]
    assert "innerHTML" not in section and "state.token" not in section and "Authorization" not in section


def test_v5_5_the_schedule_view_is_in_the_rail_and_every_schedule_string_it_uses_exists():
    import re

    js, strings = _js(), _strings()
    section = _schedule_section()
    assert "schedule: renderSchedule" in js[js.index("const VIEWS = "):]
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<section id="schedule" class="view" hidden></section>' in html and 'id="sections"' not in html
    assert "renderSections" not in js
    keys = set(re.findall(r'"(schedule\.[\w.]+)"', section))
    for prefix, names in (("marks", ("authored", "changed", "added")), ("kinds", ("every", "idle", "at")),
                          ("days", ("mon", "tue", "wed", "thu", "fri", "sat", "sun")),
                          ("head", ("on", "row", "trigger", "shown", "origin", "last", "next")),
                          ("settings", ("quietHours", "dayCap", "spokenRatio"))):
        keys |= {f"schedule.{prefix}.{n}" for n in names}  # the template-literal keys
    keys |= {"schedule.thenMissedOne"}  # plural()'s twin
    missing = sorted(k for k in keys if not _has(strings, k))
    assert not missing, missing
    assert len(keys) > 60
    assert "innerHTML" not in section and "state.token" not in section and "Authorization" not in section
    assert "one paid call" in strings["schedule"]["runNow"]  # the button says what it costs


# --- v5.7 LUMI-374: the State view and the Overview's card, over the panel's real answers -------------------------------


def _her_answers(tmp_path):
    """prod: a real server with a mood, the rhythms, a conversation; dev: the same without a mood or a word said."""
    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, SECRETS, build_world, lili_server

    app, _cfg, _runner, servers, _health = build_world(tmp_path)
    client = TestClient(app)

    def get(name):
        r = client.get(f"/api/agents/lili/{name}/state", headers=AUTH)
        assert r.status_code == 200, r.text
        return r.json()

    answers = {"old": get("dev")}
    servers.apps["prod"], servers.apps["dev"] = lili_server(tmp_path, "prod"), lili_server(tmp_path, "dev", [], mood=False)
    answers |= {"prod": get("prod"), "dev": get("dev")}
    answers["window"] = servers.apps["prod"].get("/v1/today", headers={"Authorization": f"Bearer {SECRETS['prod']['server.token']}"}).json()
    servers.down.add("dev")
    return answers | {"down": get("dev")}


def _her_shared() -> str:
    js = _js()
    return js[js.index("// --- her: what the State view"):js.index("// --- the State view (v5.7")]


def _state_eval(tmp_path, body):
    import json

    js = _js()
    section = js[js.index("// --- the State view (v5.7"):js.index("// --- the History view")]
    script = (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
              + f"\nconst STRINGS = {json.dumps(_strings())};\nconst A = {json.dumps(_her_answers(tmp_path))};\n" + """
const state = { view: "state", instance: "prod", agent: "lili", instances: ["prod", "dev"] };
const SECTION = new N("section"), calls = [];
let ANSWER = "prod";
const $ = (sel) => sel === "#state" ? SECTION : SECTION.all().find((n) => n.className === "st") || null;
const retryNow = () => {}, dur = (s) => `${s} s`, agentName = () => "Lili", go = () => {};
const api = async (path) => { calls.push(path); return structuredClone(A[ANSWER]); };
""" + _view_helpers("t", "el", "svgEl", "errorState", "agentCard", "herOn") + _her_shared() + section + """
const all = (n = SECTION) => n.all();
const byClass = (c, n) => all(n).filter((x) => (x.className || x.attrs.class || "").split(" ").includes(c));
const words = (n) => n.textContent.replace(/\\s+/g, " ").trim();
const texts = (c, n) => byClass(c, n).map(words);
const button = (text) => all().find((n) => n.tag === "button" && words(n).startsWith(text));
const out = {};
(async () => {
""" + body + """
  console.log(JSON.stringify(out));
  process.exit(0);
})();
""")
    return _node_eval(script)


def test_v5_7_the_state_view_shows_her_day_as_the_window_does(tmp_path):
    got = _state_eval(tmp_path, """
  await renderState();
  Object.assign(out, { calls: [...calls], same: JSON.stringify(A.prod.today) === JSON.stringify(A.window), kicker: texts("kicker"),
    res: texts("res"), theme: texts("theme"), folded: texts("reading"), last: texts("st-last")[0], width: byClass("bar")[0].children[0].attrs.style,
    rows: all().filter((n) => n.attrs["data-name"]).map((n) => [n.attrs["data-name"], words(n)]), phase: texts("bio-phase")[0],
    labels: all().filter((n) => n.tag === "svg" && n.attrs["aria-label"]).map((n) => n.attrs["aria-label"]),
    bars: byClass("day").length, sines: byClass("sine").map((n) => n.attrs.points), level: texts("level")[0],
    steps: byClass("steps")[0].children.map((n) => [n.className, words(n)]), cards: texts("st-card").slice(-2),
    html: all().some((n) => "innerHTML" in n.attrs), img: all().some((n) => n.tag === "img") });
  button("The full reading").on.click(); out.reading = byClass("reading")[0].children.map(words);
  const page = SECTION.children[0];
  await renderState(); out.kept = SECTION.children[0] === page;  // nothing changed: the page is left alone
  button("The full reading").focus(); button("The full reading").on.click(); button("The full reading").on.click();
  out.focus = document.activeElement === button("The full reading");  // the pressed control was replaced twice
  A.prod.last.reply.text = "нове"; A.prod.last.reply.intensity = 0.25;
  await renderState(); out.redrawn = SECTION.children[0] !== page; out.stillOpen = texts("reading").length; out.i = texts("i")[0];
""")
    assert got["calls"] == ["/api/agents/lili/prod/state"] and got["same"] is True
    assert got["kicker"] == ["Mood of the day · made at 15:00 on prod", "Last reply · 14:55"]
    assert got["res"] == ["Тиха зосередженість."]
    assert got["theme"] == ["Quiet Collapse quiet-collapse · burnout, flickering neon"] and got["folded"] == []
    assert got["last"] == "Last reply · 14:55 🥰 tender intensity 0.6 after «Як пройшов твій день?» · window"
    assert got["width"] == "width:60%"
    assert [r[0] for r in got["rows"]] == ["physical", "emotional", "intellectual", "hormonal"]
    assert [r[1] for r in got["rows"]] == ["Physical 23 d +0.14", "Emotional 28 d −0.97", "Intellectual 33 d +0.00", "Hormonal 28 d 2/28"]
    assert got["phase"].startswith("menstrual · 3 days left") and got["bars"] == 29
    assert got["labels"][0] == "Physical +0.14, mid, falling, 23-day cycle"
    assert got["labels"][3] == "Hormonal, day 2 of 28, menstrual, 3 days left"
    assert got["level"] == "2 Friendly"
    assert got["steps"] == [["on", "1 · Polite"], ["on", "2 · Friendly"], ["", "3 · Warm"], ["", "4 · Close"], ["", "5 · Dearest"]]
    assert got["cards"] == ["Needs Arrives in a later version.", "Today’s plans Arrives in a later version."]
    assert got["reading"] == ["Сонце в Рибах.", "День тихий."] and got["html"] is False and got["img"] is False
    assert got["kept"] and got["focus"] and got["redrawn"] and got["stillOpen"] == 1 and got["i"] == "intensity 0.25"


def test_v5_7_the_state_view_without_a_mood_a_reply_an_answer_or_a_new_server(tmp_path):
    got = _state_eval(tmp_path, """
  state.instance = ANSWER = "dev"; await renderState();
  Object.assign(out, { kicker: texts("kicker"), mood: texts("st-mood")[0], last: texts("st-last")[0], rows: byClass("bio-row").length });
  ANSWER = "old"; await renderState(); out.old = texts("st-last")[0];
  ANSWER = "down"; await renderState(); out.down = words(SECTION);
  const part = structuredClone(A.prod);  // one of its reads failed: said so, never "nothing yet"
  Object.assign(A.prod, { today: null, today_error: "HTTP 500", last: null, last_error: "unreachable" });
  state.instance = ANSWER = "prod"; await renderState();
  out.part = [texts("st-mood")[0], texts("st-last")[0], byClass("level").length];
  A.prod = part; out.card = texts("agent-her", agentCard([{ name: "prod", up: true }], null, { prod: { ...part, last: null, last_error: "HTTP 500" } }))[0];
  A.prod.last.reply.own = true; A.prod.last.asked = null; A.prod.last.reply.channel = null; A.prod.today.mood.theme = "";
  A.prod.today.mood.made_at = null; A.prod.today.mood.reading = "## Ранок\\n**Тихо.**\\nДощ.\\n\\nВечір.";
  A.prod.last.reply.when = "2026-11-08T21:16:00+02:00";
  state.instance = ANSWER = "prod"; await renderState(); button("The full reading").on.click();
  Object.assign(out, { own: texts("after")[0], theme: texts("theme")[0], unknown: texts("kicker"), plain: byClass("reading")[0].children.map(words) });
  const late = renderState(); state.instance = "dev"; await late; out.late = sv.instance;  // the switcher moved on: dropped
  out.when = [whenShort("2025-12-24T07:12:04+02:00", "2026-11-10"), whenShort("", "2026-11-10"), whenShort("junk")];
  out.cut = [oneLine("а  б\\nв", 10), oneLine("😄".repeat(5), 4)];
""")
    assert got["kicker"][0] == "Mood of the day · on dev" and got["rows"] == 4  # the rhythms don't wait for the mood
    assert "Today’s state isn’t ready yet. It is made once each local day" in got["mood"]
    assert got["last"] == "Last reply No reply yet."
    assert got["old"] == "Last reply dev’s server is older than v5.7 It doesn’t serve the conversation; the rest is what it answers."
    assert "dev’s server didn’t answer: unreachable" in got["down"]
    assert got["part"] == ["Mood of the day · on prod The server didn’t answer this: HTTP 500",
                           "Last reply The server didn’t answer this: unreachable", 0]
    assert "Last reply The server didn’t answer this: HTTP 500" in got["card"]
    assert got["own"] == "she spoke first" and got["theme"] == "Everyday"
    assert got["unknown"] == ["Mood of the day · on prod", "Last reply · 11-08 21:16"]
    assert got["plain"] == ["Ранок Тихо. Дощ.", "Вечір."]
    assert got["late"] == "prod" and got["when"] == ["2025-12-24 07:12", "", ""]
    assert got["cut"] == ["а б в", "😄😄😄…"]


def test_v5_7_the_cycles_are_drawn_as_the_window_draws_them():
    import re

    window = (STATIC.parent.parent / "desktop" / "ui" / "app.js").read_text(encoding="utf-8")

    def both(js):
        level = js[js.index("function bioLevel("):js.index("\n", js.index("function bioLevel("))]  # a one-liner
        consts = "\n".join(re.search(rf"^const {n} = .*$", js, re.M).group(0) for n in ("BIO_W", "BIO_H", "BIO_SPAN", "PHASE_BAR"))
        whole = "".join(js[(a := js.index(f"function {n}(")):js.index("\n}\n", a) + 3] for n in ("bioPoints", "phaseAt", "phaseLeft"))
        return _node_eval(consts + "\n" + level + "\n" + whole + """
const c = { day: 27, length: 28, phase: "pms", phases: [...Array(5).fill("menstrual"), ...Array(18).fill("luteal"), ...Array(5).fill("pms")] };
console.log(JSON.stringify([[0, 11, 22].map((d) => bioPoints(d, 23)), [-1, 0, 0.33, 1].map(bioLevel), phaseLeft(c),
  [-14, 0, 3, 14].map((o) => phaseAt(c, o)), PHASE_BAR]));""")

    assert both(_js()) == both(window)


def test_v5_7_the_overviews_agent_card_has_her_mood_and_last_reply_per_instance(tmp_path):
    got = _state_eval(tmp_path, """
  const inst = [{ name: "prod", up: true, turns_today: 2, last_turn_age_s: 5 }, { name: "dev", up: true, turns_today: 0, last_turn_age_s: null }];
  A.prod.last.reply.text = "Перший рядок.\\n\\nДругий абзац.";
  const card = agentCard(inst, null, { prod: A.prod, dev: A.dev });
  Object.assign(out, { her: texts("agent-her", card), bare: texts("agent-her", agentCard(inst, null)),
    down: texts("agent-her", agentCard(inst, null, { prod: A.down, dev: null })), old: texts("agent-her", agentCard(inst, null, { prod: A.old })) });
""")
    prod, dev = got["her"]
    assert prod == ("Mood of the day Тиха зосередженість. Last reply 🥰 tender intensity 0.6 · 14:55 · window "
                    "Перший рядок. Другий абзац. Open the conversation")
    assert dev == "Mood of the day Today’s state isn’t ready yet. Open the conversation"
    assert got["bare"] == got["down"] == got["old"] == []


def test_v5_7_the_overview_reads_her_state_again_only_after_a_new_turn_or_five_minutes(tmp_path):
    js = _js()
    seen = js[js.index("const herSeen = "):js.index("async function renderOverview(")]
    got = _node_eval("""
const state = { agent: "lili" }, calls = []; let FAIL = false, PART = {}, NOW_MS = 1e12; Date.now = () => NOW_MS;
const api = async (p) => { calls.push(p); if (FAIL) throw new Error("500"); return { today: {}, error: null, n: calls.length, ...PART }; };
""" + seen + """
(async () => {
  const i = { name: "prod", up: true, turns_today: 2 }, out = {};
  out.first = (await herState(i)).n; out.again = (await herState(i)).n;
  out.turn = (await herState({ ...i, turns_today: 3 })).n;
  NOW_MS += 6 * 60 * 1000; out.later = (await herState({ ...i, turns_today: 3 })).n;
  out.down = await herState({ ...i, up: false }); FAIL = true; out.failed = await herState({ ...i, turns_today: 9 });
  out.calls = calls.length; FAIL = false;
  out.kept = [herKept([i]).prod.n, herKept([{ ...i, up: false }]), herKept([{ name: "dev", up: true }])];
  PART = { last_error: "HTTP 500" }; const j = { ...i, turns_today: 5 };
  out.part = [(await herState(j)).n, (await herState(j)).n, herKept([j]).prod.last_error];  // a partial answer is asked again
  console.log(JSON.stringify(out));
})();""")
    assert got == {"first": 1, "again": 1, "turn": 2, "later": 3, "down": None, "failed": None, "calls": 4,
                   "kept": [3, {}, {}], "part": [5, 6, "HTTP 500"]}


def test_v5_7_the_overview_is_drawn_before_a_slow_server_gave_her_state():
    js = _js()
    whole = js[js.index("async function renderOverview("):js.index("\n}\n", js.index("async function renderOverview(")) + 3]
    got = _node_eval(FAKE_DOM + LOG_DOM + """
const SECTION = new N("section"), $ = () => SECTION, out = {}, t = (k) => k, icon = () => "", emptyState = () => "", refreshData = async () => {};
const el = (tag, attrs, ...kids) => { const n = new N(tag); n.className = attrs.class || ""; n.append(...kids.flat().filter(Boolean)); return n; };
const state = { view: "overview", agent: "lili", data: { overview: { instances: [{ name: "prod" }] }, alerts: [], incidents: [] } };
const api = async () => null, boxStrip = () => "", instanceCard = () => "", last24h = () => "", monthCard = () => "";
const herKept = () => ({ prod: "kept" }), agentCard = (i, m, her) => el("b", { class: "agent" }, String(her.prod));
let open; const herState = () => new Promise((r) => { open = r; });
const shown = () => SECTION.querySelectorAll(".agent").map((n) => n.textContent);
""" + whole + """
(async () => {
  const first = renderOverview(); await new Promise((r) => setTimeout(r, 5)); out.before = shown(); open("read"); await first; out.after = shown();
  const second = renderOverview(); await new Promise((r) => setTimeout(r, 5)); SECTION.replaceChildren(el("b", { class: "agent" }, "later"));
  open("late"); await second; out.late = shown(); console.log(JSON.stringify(out));
})();""")
    assert got == {"before": ["kept"], "after": ["read"], "late": ["later"]}


def test_v5_7_her_words_and_faces_are_the_windows_and_the_authored_ones():
    import json
    import re

    root = STATIC.parent.parent
    window = json.loads((root / "desktop" / "ui" / "strings.en.json").read_text(encoding="utf-8"))
    ours = _strings()["window"]
    assert {k: ours[k] for k in ("themes", "closeness", "captions")} == {k: window[k] for k in ("themes", "closeness", "captions")}
    assert ours["phase"] == {k.split(".")[1]: v for k, v in window.items() if k.startswith("phase.")}
    assert ours["state"] == {k: window[f"state.{k}"] for k in ours["state"]}
    assert (ours["everyday"], ours["cycleDay"]) == (window["panel.theme.everyday"], window["panel.cycle.day"])
    faces = dict(re.findall(r"^(\w+)\s*=\s*(\S+)", (root / "core" / "emoji.md").read_text(encoding="utf-8"), re.M))
    js = _js()
    kept = js[js.index("const HER_EMOJI = "):js.index("};", js.index("const HER_EMOJI = "))]
    assert dict(re.findall(r'(\w+): "([^"]+)"', kept)) == faces and len(faces) == 9


def test_v5_7_the_state_view_is_the_first_of_her_group_and_refreshes_with_the_page():
    js = _js()
    agent = js[js.index("  agent: ["):js.index("const BODY")]
    assert agent.index("nav.groups.her") < agent.index('id: "state"') < agent.index("nav.groups.howSheRuns")
    assert '"state"].includes(state.view)) refresh()' in js
    assert '<section id="state"' in (STATIC / "index.html").read_text(encoding="utf-8")


# --- v5.7 LUMI-375: the History view, over the pages of a real server ---------------------------------------------------


TALK_DOM = """
N.prototype.removeAttribute = function (k) { delete this.attrs[k]; };
Object.defineProperty(N.prototype, "value", { get() { return this.typed ?? this.attrs.value ?? ""; }, set(v) { this.typed = v; } });
Object.assign(N.prototype, { scrollTop: 0, scrollHeight: 1000, scrollIntoView(o) { scrolls.push([this.className, words(this).slice(0, 40), o.block]); } });
"""


def _talk_eval(tmp_path, body, *, page=4):
    """The History view in node: ``A`` holds the panel's real answers by their query (prod: ``lili_server``'s
    conversation, read ``page`` messages at a time), ``calls`` the queries asked, ``GATE`` holds the answers back."""
    import json
    from urllib.parse import urlencode

    from fastapi.testclient import TestClient

    from tests._admin_world import AUTH, build_world, lili_server

    app, _cfg, _runner, servers, _health = build_world(tmp_path)
    client = TestClient(app)
    servers.apps["prod"] = lili_server(tmp_path, "prod")
    answers = {}

    def ask(name="prod", **query):
        params = [(k, x) for k, v in query.items() for x in (v if isinstance(v, list) else [v])]
        key = f"/api/agents/lili/{name}/history?" + "&".join(f"{k}={v}" for k, v in params)
        r = client.get(f"/api/agents/lili/{name}/history?{urlencode(params)}", headers=AUTH)
        assert r.status_code == 200, r.text
        answers[key] = r.json()
        return r.json()["page"]

    def whole(**query):  # every page of a question
        got = ask(limit=page, **query)
        while got and got["next"]:
            rest = {k: v for k, v in query.items() if k != "date"}
            got = ask(limit=page, before=got["next"], **rest)

    for query in ({}, {"date": "2026-11-09"}, {"q": "птах"}, {"q": "птах", "all": "true"}, {"q": "кит"}, {"q": "кит", "all": "true"},
                  {"channel": ["telegram", "tui", "cli", "api", "none"]}, {"channel": ["cli", "api", "none"]}):
        whole(**query)
    ask("dev", limit=page)
    js = _js()
    section = js[js.index("// --- the History view (v5.7"):js.index("// --- the Schedule view")]
    for old, new in (("const TALK_PAGE = 60;", f"const TALK_PAGE = {page};"), ("const TALK_PAUSE_MS = 350;", "const TALK_PAUSE_MS = 5;")):
        assert old in section
        section = section.replace(old, new)
    script = (FAKE_DOM + LOG_DOM + (STATIC / "icons.js").read_text(encoding="utf-8")
              + f"\nconst STRINGS = {json.dumps(_strings())};\nconst A = {json.dumps(answers)};\n" + """
const state = { view: "history", instance: "prod", agent: "lili", token: "TOKEN-XYZ-123", instances: ["prod", "dev"] };
const SECTION = new N("section"), calls = [], toasts = [], scrolls = [], fetched = [], went = [];
const $ = (sel) => sel === "#talk" ? SECTION : null;
const pad2 = (n) => String(n).padStart(2, "0"), clock = (d) => d.toTimeString().slice(0, 8);
const count = (n) => n == null ? "—" : String(n), agentName = () => "Lili";
const showToast = (m, tone) => toasts.push([m, tone]), retryNow = () => {}, loadingState = () => el("div", { class: "state-loading" });
const setInstance = (n) => { state.instance = n; }, go = (v) => went.push([v, state.instance]);
let BROKEN = false;
const fetch = async (url, o) => { fetched.push([url, o.headers.Authorization]); return { ok: !BROKEN, blob: async () => "BLOB" }; };
URL.createObjectURL = (b) => `blob:${b}`; URL.revokeObjectURL = (u) => fetched.push(["revoked", u]);
let GATE = null;
const api = async (path) => {
  const key = decodeURIComponent(path.replace(/\\+/g, " "));
  calls.push(key.split("?")[1]);
  if (GATE) await GATE;
  if (!(key in A)) throw new Error(`unexpected ${key}`);
  return structuredClone(A[key]);
};
const words = (n) => n.textContent.replace(/\\s+/g, " ").trim();
""" + TALK_DOM + _view_helpers("t", "el", "plural", "emptyState", "errorState", "markParts", "isoLocal") + _her_shared() + section + """
const all = (n = SECTION) => n.all();
const byClass = (c, n) => all(n).filter((x) => (x.className || x.attrs.class || "").split(" ").includes(c));
const texts = (c, n) => byClass(c, n).map(words);
const button = (text) => all().find((n) => n.tag === "button" && words(n).startsWith(text));
const wait = (n = 20) => new Promise((r) => setTimeout(r, n));
const rows = () => byClass("tk-row").map((r) => words(byClass("text", r)[0]));
const list = () => byClass("tk-list")[0].children.filter((n) => n instanceof N).map((n) => n.className.split(" ")[0]);
const out = {};
(async () => {
""" + body + """
  console.log(JSON.stringify(out));
  process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
""")
    return _node_eval(script)


def test_v5_7_the_history_pages_back_to_the_beginning_with_the_place_kept(tmp_path):
    got = _talk_eval(tmp_path, """
  await renderTalk(); await wait();
  Object.assign(out, { asked: [...calls], rows: rows(), list: list(), more: words(button("Load earlier")), end: hv.ui.pane.scrollTop,
    pic: texts("tk-pic"), img: all().filter((n) => n.tag === "img").map((n) => n.attrs.src), thumbs: fetched.map((x) => x), html: all().some((n) => "innerHTML" in n.attrs) });
  hv.ui.pane.scrollTop = 30; Object.defineProperty(hv.ui.pane, "scrollHeight", { get: () => rows().length * 250 });
  await button("Load earlier").on.click(); out.place = hv.ui.pane.scrollTop;  // four more rows of 250 px stand above
  await button("Load earlier").on.click();
  Object.assign(out, { days: texts("tk-day"), full: rows().length, whole: list(), gone: !button("Load earlier"), again: fetched.length,
    own: words(byClass("tk-row").find((r) => words(r).includes("дощ"))), first: words(byClass("tk-row")[0]) });
""")
    assert got["asked"] == ["limit=4"]
    assert got["rows"] == ["Покажи, що намалювала.", "Ось — сіре небо і одне жовте вікно.", "Як пройшов твій день?", "Тихо. Я думала про тебе."]
    assert got["list"] == ["btn", "tk-day", "tk-row", "tk-row", "tk-row", "tk-row"]
    assert got["more"] == "Load earlier · 2026-11-09" and got["end"] == 1000  # opened at the newest
    assert got["pic"] == ["art/window.png"] and got["img"] == ["blob:BLOB"] and got["html"] is False
    assert got["thumbs"] == [["/api/agents/lili/prod/thumb?path=art%2Fwindow.png", "Bearer TOKEN-XYZ-123"]]
    assert got["place"] == 1030 and got["again"] == 1  # the same message stays on the screen; no second fetch
    assert got["days"] == ["Sunday · 2026-11-08", "Monday · 2026-11-09", "Tuesday · 2026-11-10"]
    assert got["full"] == 9 and got["gone"] is True
    # after her own line of 11-09: the turn that owns the ledger's oldest record began before it, and lists its tools
    assert got["whole"].count("tk-ledger") == 1 and got["whole"].index("tk-ledger") == 5
    assert got["own"] == "15:00 Lili 😏 playful · she spoke first Я тут подумала про дощ…"
    assert got["first"] == "15:00 Owner window Добраніч, Лілі."


def test_v5_7_a_replys_tools_are_folded_and_the_failed_ones_named(tmp_path):
    got = _talk_eval(tmp_path, """
  await renderTalk(); await loadTalkEarlier();
  const chip = () => byClass("tk-chip")[0];
  out.sum = words(chip()); out.folded = texts("tk-table"); chip().on.click();
  Object.assign(out, { rows: byClass("tk-table")[0].children.map((r) => [r.className, words(r)]), open: chip().attrs["aria-expanded"] });
  chip().focus(); chip().on.click(); out.shut = byClass("tk-table").length; out.focus = document.activeElement === chip();
  out.one = toolsSummary([{ tool: "journal_read", outcome: "ok" }]); out.same = toolsSummary([{ tool: "a", outcome: "ok" }, { tool: "a", outcome: "refused" }]);
""")
    assert got["sum"] == "5 tools · 4 kinds · 2 failed" and got["folded"] == []
    assert got["rows"][0] == ["row", "news_search query=news_search ok 412 ms"]
    assert got["rows"][1] == ["row bad", "web_lookup query=web_lookup TimeoutError 15.0 s"]
    assert [r[0] for r in got["rows"]] == ["row", "row bad", "row", "row bad", "row"]
    assert got["open"] == "true" and got["shut"] == 0 and got["focus"] is True
    assert got["one"] == {"text": "1 tool · journal_read", "failed": 0} and got["same"] == {"text": "2 tools · a", "failed": 1}


def test_v5_7_the_search_counts_walks_the_matches_and_opens_a_found_day(tmp_path):
    got = _talk_eval(tmp_path, """
  await renderTalk();
  hv.ui.search.value = "пта"; hv.ui.search.on.input({ target: hv.ui.search }); hv.ui.search.value = "птах";
  hv.ui.search.on.input({ target: hv.ui.search }); await wait();
  Object.assign(out, { asked: calls.slice(1), count: words(hv.ui.counter), marks: all().filter((n) => n.tag === "mark").map(words),
    now: texts("now").map((x) => x.slice(0, 30)), foot: texts("tk-ledger") });
  await stepMatch(1); out.second = [words(hv.ui.counter), texts("now")[0].slice(0, 11), scrolls.at(-1)[2]];
  await stepMatch(1); out.last = words(hv.ui.counter);  // no older one: it stays
  hv.ui.steps[1].focus(); hv.ui.steps[1].on.click(); await wait(); out.arrow = [words(hv.ui.counter), document.activeElement === hv.ui.steps[1], hv.ui.steps[1].isConnected];
  await stepMatch(1);
  hv.ui.search.on.keydown({ key: "Enter", shiftKey: true, target: hv.ui.search, preventDefault() {} }); await wait(); out.back = words(hv.ui.counter);
  await stepMatch(1); scrolls.length = 0;
  await button("Open its day").on.click(); await wait();
  Object.assign(out, { q: hv.q, date: hv.date, day: calls.at(-1), found: texts("now").map((x) => x.slice(0, 60)), scrolled: scrolls.at(-1).slice(2),
    newest: hv.ui.newest.hidden, box: hv.ui.search.value });
  await hv.ui.newest.on.click(); out.home = [calls.at(-1), hv.ui.newest.hidden];
""")
    assert got["asked"] == ["limit=4&q=птах"]  # one question once the typing paused
    assert got["count"] == "2 matches · 1 of 2" and got["marks"] == ["птах", "Птах"]
    assert got["now"][0].startswith("15:40 Lili") and got["foot"] == ["These are the last 30 days. Search all time"]
    assert got["second"] == ["2 matches · 2 of 2", "15:40 Owner", "center"] and got["last"] == "2 matches · 2 of 2"
    assert got["back"] == "2 matches · 1 of 2" and got["arrow"] == ["2 matches · 1 of 2", True, True]
    assert (got["q"], got["date"], got["box"]) == ("", "2026-11-09", "") and got["day"].startswith("limit=4&date=2026-11-09")
    assert got["found"] == ["15:40 Owner TUI Знайди, що пишуть про птахів."] and got["scrolled"] == ["center"]
    assert got["newest"] is False and got["home"] == ["limit=4", True]


def test_v5_7_nothing_found_says_what_was_searched_and_offers_all_time(tmp_path):
    got = _talk_eval(tmp_path, """
  await renderTalk(); await setTalk({ q: "кит" });
  Object.assign(out, { none: texts("tk-none")[0], count: words(hv.ui.counter) });
  await button("Search all time").on.click(); out.all = [calls.at(-1), texts("tk-none")[0], !button("Search all time")];
  await button("Clear search").on.click(); out.cleared = [calls.at(-1), rows().length, hv.all];
""")
    assert got["none"] == "Nothing matches «кит» Searched 30 days, 9 messages, all channels. Clear search Search all time"
    assert got["count"] == "no matches"
    assert got["all"] == ["limit=4&q=кит&all=true", "Nothing matches «кит» Searched all time, 9 messages, all channels. Clear search", True]
    assert got["cleared"] == ["limit=4", 4, False]


def test_v5_7_the_channels_filter_one_stays_on_and_a_date_opens_from_its_beginning(tmp_path):
    got = _talk_eval(tmp_path, """
  await renderTalk();
  const chip = (c) => hv.ui.chips.find((b) => b.dataset.channel === c);
  chip("window").on.click(); await wait(); out.noWindow = [calls.at(-1), rows(), chip("window").attrs["aria-pressed"], chip("tui").attrs["aria-pressed"]];
  Object.assign(hv, { off: new Set(["window", "telegram", "tui"]) }); await loadTalk(); out.other = [calls.at(-1), rows()];
  const n = calls.length; chip("other").on.click(); await wait(); out.stays = calls.length === n && !hv.off.has("other");
  hv.off = new Set(); scrolls.length = 0;
  const field = hv.ui.date, typed = async (value, bad) => { field.value = value; field.validity = { badInput: bad }; field.on.change({ target: field }); await wait(); };
  const before = calls.length; field.focus();
  for (const year of ["0002", "0020", "0202"]) { field.value = `${year}-11-09`; field.on.change({ target: field }); }
  await typed("", true); out.typing = [calls.length - before, field.value];  // a part cleared or a year half typed asks nothing
  await typed("2026-11-09", false); out.date = [calls.at(-1), rows(), scrolls.at(-1), calls.length - before];
  await typed("", false); out.cleared = calls.at(-1);  // the picker's own Clear: the newest again
""")
    assert got["typing"] == [0, ""] and got["date"][3] == 1 and got["cleared"] == "limit=4"
    assert got["noWindow"][0] == "limit=4&channel=telegram&channel=tui&channel=cli&channel=api&channel=none"
    assert got["noWindow"][1][-1] == "Ось — сіре небо і одне жовте вікно." and got["noWindow"][2:] == ["false", "true"]
    assert got["other"] == ["limit=4&channel=cli&channel=api&channel=none", ["Я тут подумала про дощ…"]] and got["stays"] is True
    assert got["date"][0] == "limit=4&date=2026-11-09" and got["date"][1][-1].startswith("Знайшла кілька речей.")
    assert got["date"][2] == ["tk-day", "Monday · 2026-11-09", "start"]


def test_v5_7_while_a_question_loads_the_page_still_shown_answers_nothing(tmp_path):
    # code review #5, #6: Enter counted the old page's rows, "Load earlier" added the old question's page to the new list
    got = _talk_eval(tmp_path, """
  await renderTalk(); const earlier = button("Load earlier");
  let open; GATE = new Promise((r) => { open = r; });
  hv.ui.search.value = "птах"; const search = setTalk({ q: "птах" }), asked = calls.length;
  const enter = () => hv.ui.search.on.keydown({ key: "Enter", target: hv.ui.search, preventDefault() {} });
  enter(); enter(); const more = earlier.on.click();
  out.during = [hv.at, calls.length - asked, words(hv.ui.counter), byClass("tk-list")[0].attrs["aria-busy"]];
  GATE = null; open(); await search; await more; await wait();
  out.after = [words(hv.ui.counter), rows().length, texts("now").length, "aria-busy" in byClass("tk-list")[0].attrs];
""")
    assert got["during"] == [0, 0, "", "true"]
    assert got["after"] == ["2 matches · 1 of 2", 2, 1, False]


def test_v5_7_a_thumbnail_that_failed_is_asked_for_again(tmp_path):
    got = _talk_eval(tmp_path, """
  BROKEN = true; await renderTalk(); await wait(); const imgs = () => all().filter((n) => n.tag === "img").length;
  out.failed = [fetched.length, imgs()]; BROKEN = false; await loadTalk(); await wait(); out.again = [fetched.length, imgs()];
""")
    assert got["failed"] == [1, 0] and got["again"] == [2, 1]


def test_v5_7_a_late_answer_never_replaces_the_page_on_the_screen(tmp_path):
    got = _talk_eval(tmp_path, """
  await renderTalk(); const page = rows();
  let open; GATE = new Promise((r) => { open = r; });
  const older = loadTalkEarlier(), twice = await loadTalkEarlier();  // the second click while the first is on its way
  const asked = calls.length;
  GATE = null; const search = setTalk({ q: "птах" }); await search; out.search = rows().length;
  open(); await older; out.after = [rows().length, hv.q, twice, asked];  // the older page belonged to the old question
  GATE = new Promise((r) => { open = r; });
  const first = setTalk({ q: "" }); state.instance = "dev"; GATE = null; await renderTalk();
  out.dev = words(SECTION).includes("dev’s server is older than v5.7"); open(); await first;
  Object.assign(out, { kept: rows().length, inst: hv.instance, revoked: fetched.some((x) => x[0] === "revoked"), toasts });
  A["/api/agents/lili/dev/history?limit=4"] = { instance: "dev", old: false, error: "unreachable", page: null };
  await loadTalk(); out.down = words(byClass("tk-list")[0]);
  A["/api/agents/lili/dev/history?limit=4"].error = null; A["/api/agents/lili/dev/history?limit=4"].page = { items: [], next: null, next_day: null, search: null, tools_from: null };
  await loadTalk(); out.empty = words(byClass("tk-list")[0]);
  openTalk("prod"); out.went = went;
""")
    assert got["search"] == 2 and got["after"] == [2, "птах", False, 2]
    assert got["dev"] is True and got["kept"] == 0 and got["inst"] == "dev" and got["revoked"] is True and got["toasts"] == []
    assert "dev’s server didn’t answer: unreachable" in got["down"] and got["empty"].startswith("No messages yet Nothing has been said on dev.")
    assert got["went"] == [["history", "prod"]]

