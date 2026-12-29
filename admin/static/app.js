// The Lumi admin panel — vanilla JS, no bundler. v2.10 watch, v2.11 configure, v5.1 the shell (design/v5/handoff/):
// the attention strip, the rail with the server and the agent areas, the header with the instance switcher and the
// theme, the shared states, the confirmation dialog, the toast, the keyboard and deep links.
// Everything rendered goes through textContent (no raw HTML from data), so a log line is shown, never run. The panel's
// token lives in sessionStorage only. A secret is never shown: the API gives set / unset + the last four characters,
// and a new value goes one way. Every interface string of the shell comes from strings.json.
"use strict";

const $ = (sel) => document.querySelector(sel);
const TOKEN_KEY = "lumi-admin-token";
const UI_KEY = "lumi-admin-ui";  // the view, the instance and the theme — a per-browser convenience
const REFRESH_MS = 30000;
// Until the registry names its agents (LUMI-342: GET /api/agents), the one agent the box runs.
const DEFAULT_AGENT = { id: "lili", name: "Lili", instances: ["prod", "dev"] };
const PANEL_GROUP = "box";  // the panel's own container's group in /api/containers (admin/containers.py)

const state = {
  token: sessionStorage.getItem(TOKEN_KEY) || "", view: "overview", instance: "dev", theme: "dark",
  instances: [], versions: {}, lastAction: null, data: { overview: null, health: null, alerts: null, incidents: null },
  lastOk: {}, nextRefresh: 0, loadedAt: null, agents: [DEFAULT_AGENT], agent: DEFAULT_AGENT.id, picker: false,
  usageRange: "30d", toolsRange: "30d", tool: null,  // v5.1 LUMI-345: the Usage and Tools views' choices
  healthRange: "24h", probing: {},  // v5.2 LUMI-349: the Health view's range; the instances a probe is running on
  incScope: "both", incRange: "30d", incident: null,  // v5.2 LUMI-350: the Incidents view's filters, the opened one
  ctRange: "24h", container: null,  // v5.2 LUMI-351: the Containers view's range, the opened one ("dev/server")
};
let STRINGS = {};
let dialogOpen = false;
let dialogClose = null;  // shuts the open dialog: signing out does
let toastTimer = null;
let ticker = null;
let countdown = null;  // v5.2: the Health view's "next refresh in N s", once a second

// --- strings -------------------------------------------------------------------------------------------------
function t(key, vars = {}) {  // a dotted key of strings.json, its {placeholders} filled; a missing key shows itself
  const v = key.split(".").reduce((o, k) => (o && typeof o === "object" ? o[k] : undefined), STRINGS);
  if (typeof v !== "string") return key;
  return v.replace(/\{(\w+)\}/g, (m, name) => (name in vars ? String(vars[name]) : m));
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) node.setAttribute(k, v);
  }
  for (const c of children.flat(Infinity)) node.append(c instanceof Node ? c : document.createTextNode(c ?? ""));
  return node;
}

async function api(path, opts = {}) {
  const resp = await fetch(path, { ...opts, headers: { ...(opts.headers || {}), Authorization: `Bearer ${state.token}`,
                                                       "Content-Type": "application/json" } });
  if (resp.status === 401) { logout(t("signin.refused")); throw new Error("401"); }
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) throw Object.assign(new Error(body.detail || `HTTP ${resp.status}`), { status: resp.status });
  return body;
}

// --- formatting ----------------------------------------------------------------------------------------------
const dur = (s) => s == null ? "—" : s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min`
  : s < 172800 ? `${(s / 3600).toFixed(1)} h` : `${(s / 86400).toFixed(1)} d`;
const bytes = (n) => n == null ? "—" : n < 1e6 ? `${(n / 1e3).toFixed(0)} KB` : n < 1e9 ? `${(n / 1e6).toFixed(1)} MB`
  : `${(n / 1e9).toFixed(2)} GB`;
const gb = (n) => n == null ? "—" : `${(n / 1e9).toFixed(1)} GB`;
const usd = (x) => x == null ? "—" : `$${x.toFixed(x < 1 ? 4 : 2)}`;
const ms = (x) => x == null ? "—" : x < 1000 ? `${Math.round(x)} ms` : `${(x / 1000).toFixed(1)} s`;
const tokens = (b) => b ? (b.input + b.output + b.cache_read + b.cache_write).toLocaleString() : "—";
const badge = (status, text) => el("span", { class: `badge ${status}` }, text ?? status);
const clock = (d) => d.toTimeString().slice(0, 8);
const TONE = { green: "ok", amber: "warn", red: "bad", off: "off" };  // a check's status → its state color

// --- navigation: the views, the areas, deep links --------------------------------------------------------------
// A view is listed once its phase lands (no dead entries). `both`: it shows prod and dev side by side and ignores
// the switcher (no red edge); `section`: the element it renders into.
const NAV = {
  top: [{ id: "overview", label: "nav.overview", icon: "squares-four", both: true, section: "overview" }],
  server: [
    { name: "nav.groups.operations", items: [
      { id: "health", label: "nav.views.health", icon: "heartbeat", both: true, section: "health" },
      { id: "incidents", label: "nav.views.incidents", icon: "warning-diamond", both: true, section: "incidents" },
      { id: "containers", label: "nav.views.containers", icon: "cube", both: true, section: "services" },
      { id: "logs", label: "nav.views.logs", icon: "scroll", both: true, section: "logs" },
      { id: "alerts", label: "nav.views.alerts", icon: "bell-simple-ringing", both: true, section: "alerts" }] },
    { name: "nav.groups.configuration", items: [
      { id: "settings", label: "nav.views.settings", icon: "sliders-horizontal", section: "settings" },
      { id: "secrets", label: "nav.views.secrets", icon: "key", section: "secrets" },
      { id: "confighistory", label: "nav.views.configHistory", icon: "clock-counter-clockwise", section: "history" },
      { id: "promote", label: "nav.views.promote", icon: "arrow-fat-lines-up", both: true, section: "promote" }] },
    { name: "nav.groups.audit", items: [
      { id: "audit", label: "nav.views.audit", icon: "fingerprint", both: true, section: "audit" }] }],
  agent: [
    { name: "nav.groups.her", items: [
      { id: "state", label: "nav.views.state", icon: "gauge", section: "state" },
      { id: "history", label: "nav.views.history", icon: "chats-teardrop", section: "talk" },
      { id: "thoughts", label: "nav.views.thoughts", icon: "cloud", section: "thoughts" },
      { id: "gallery", label: "nav.views.gallery", icon: "images-square", section: "gallery" },
      { id: "journal", label: "nav.views.journal", icon: "book-open-text", section: "journal" },
      { id: "files", label: "nav.views.files", icon: "folder-simple", section: "files" }] },
    { name: "nav.groups.memory", items: [
      { id: "summaries", label: "nav.views.summaries", icon: "stack", section: "summaries" },
      { id: "facts", label: "nav.views.facts", icon: "list-bullets", section: "facts" }] },
    { name: "nav.groups.howSheRuns", items: [
      { id: "usage", label: "nav.views.usage", icon: "chart-bar", both: true, section: "usage" },
      { id: "tools", label: "nav.views.tools", icon: "wrench", both: true, section: "tools" },
      { id: "schedule", label: "nav.views.schedule", icon: "calendar-blank", section: "schedule" },
      { id: "models", label: "nav.views.models", icon: "cpu", section: "models" },
      { id: "texts", label: "nav.views.texts", icon: "text-aa", section: "texts" },
      { id: "prompt", label: "nav.views.prompt", icon: "terminal-window", section: "prompt" }] }],
};
const BODY = {};  // a section with fixed controls renders into its body (none since the v5.3 Logs view)

function navItems() {
  return [...NAV.top, ...NAV.server.flatMap((g) => g.items), ...NAV.agent.flatMap((g) => g.items)];
}

function navIds() {
  return { server: NAV.server.flatMap((g) => g.items.map((i) => i.id)),
           agent: NAV.agent.flatMap((g) => g.items.map((i) => i.id)) };
}

function viewDef(id) { return navItems().find((i) => i.id === id) || NAV.top[0]; }

function areaOf(id) {
  const ids = navIds();
  return ids.server.includes(id) ? "server" : ids.agent.includes(id) ? "agent" : "top";
}

function hashFor(view, area, agent) {
  return area === "agent" ? `#/agent/${agent}/${view}` : area === "server" ? `#/server/${view}` : "#/overview";
}

// "#/server/logs", "#/agent/lili/usage", "#/overview" → { view, agent? }; anything else (an unknown view or agent, a
// missing part) → null, so a stale link falls back to the saved view instead of a blank page.
function parseHash(hash, ids, agents) {
  const parts = String(hash || "").replace(/^#\/?/, "").split("?")[0].split("/").filter(Boolean);
  if (parts.length === 1 && parts[0] === "overview") return { view: "overview" };
  if (parts.length === 2 && parts[0] === "server" && ids.server.includes(parts[1])) return { view: parts[1] };
  if (parts.length === 3 && parts[0] === "agent" && agents.includes(parts[1]) && ids.agent.includes(parts[2])) {
    return { view: parts[2], agent: parts[1] };
  }
  return null;
}

function nextView(ids, current, step) {  // J / K: the next or previous view, wrapping round
  const i = Math.max(0, ids.indexOf(current));
  return ids[(i + step + ids.length) % ids.length];
}

// --- the attention strip and the rail's badges (pure: health + overview in, items out) --------------------------
function runStart(history, status) {  // when the check's current state began: the first ts of its last run
  let since = null;
  for (let i = (history || []).length - 1; i >= 0; i--) {
    if (history[i][1] !== status) break;
    since = history[i][0];
  }
  return since;
}

function attentionItems(health, overview, incidents, alerts) {
  const out = [];
  const checked = (health && health.instances) || {};
  for (const inst of (overview && overview.instances) || []) {
    if (!inst.up && !(checked[inst.name] || []).length) {
      out.push({ inst: inst.name, kind: "panel", tone: "bad", check: null, detail: "", since: null, to: "health" });
    }
  }
  // v5.2: an open incident stands for its instance's red checks (it names them); the amber ones still show
  const open = openIncidents(incidents);
  for (const i of open) {
    out.push({ inst: i.instance, kind: "incident", tone: "bad", check: (i.checks || [])[0] || "", id: i.id,
               detail: i.first_detail || "", since: i.start, to: "incidents" });
  }
  for (const [name, checks] of Object.entries(checked)) {
    for (const c of checks) {
      const tone = TONE[c.status];
      if (tone !== "bad" && tone !== "warn") continue;
      if (tone === "bad" && open.some((i) => i.instance === name)) continue;
      out.push({ inst: name, kind: "check", tone, check: c.name, detail: c.detail || "",
                 since: runStart(c.history, c.status), to: "health" });
    }
  }
  // v5.3: each firing alert — unless an open incident it belongs to is listed already (that chip stands for it)
  for (const f of (alerts && alerts.firing) || []) {
    if (f.incident && open.some((i) => i.id === f.incident)) continue;
    out.push({ inst: f.scope, kind: "alert", tone: f.severity === "critical" ? "bad" : "warn", check: null,
               detail: f.detail || f.words, since: f.since, to: "alerts" });
  }
  return out.sort((a, b) => (a.tone === b.tone ? 0 : a.tone === "bad" ? -1 : 1));
}

function openIncidents(incidents) {  // the ongoing incidents of a /api/incidents answer
  return ((incidents && incidents.incidents) || []).filter((i) => i.ongoing);
}

function railBadges(health, overview, incidents, alerts) {  // v5.2: the counts from each instance's summary when it has one
  const out = {};
  let red = 0, amber = 0;
  for (const [name, checks] of Object.entries((health && health.instances) || {})) {
    const s = health.summary && health.summary[name];
    red += s ? s.red || 0 : checks.filter((c) => c.status === "red").length;
    amber += s ? s.amber || 0 : checks.filter((c) => c.status === "amber").length;
  }
  if (red + amber) out.health = { n: red + amber, tone: red ? "bad" : "warn" };
  const down = ((overview && overview.instances) || []).flatMap((i) => Object.values(i.services || {}))
    .filter((s) => s !== "running").length;
  if (down) out.containers = { n: down, tone: "bad" };
  const open = openIncidents(incidents).length;
  if (open) out.incidents = { n: open, tone: "bad" };
  const firing = (alerts && alerts.firing) || [];  // v5.3: the firing alerts, red when one of them is critical
  if (firing.length) out.alerts = { n: firing.length, tone: firing.some((f) => f.severity === "critical") ? "bad" : "warn" };
  return out;
}

const KIND_KEYS = { check: "strip.kinds.check", panel: "strip.kinds.panel", alert: "strip.kinds.alert",
                    incident: "strip.kinds.incident" };

function ageText(iso) {
  if (!iso) return "";
  const s = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 1000));
  return s < 60 ? t("common.agoNow") : dur(s);
}

// --- preferences, theme --------------------------------------------------------------------------------------
function loadPrefs() {
  try { return JSON.parse(localStorage.getItem(UI_KEY) || "{}") || {}; } catch (e) { return {}; }
}

function savePrefs() {
  try {
    localStorage.setItem(UI_KEY, JSON.stringify({ view: state.view, instance: state.instance, theme: state.theme }));
  } catch (e) { /* private mode or blocked storage: the page works without it */ }
}

function applyTheme() {
  document.documentElement.dataset.theme = state.theme;
  const b = $("#theme");
  b.replaceChildren(icon(state.theme === "dark" ? "sun" : "moon", 15));
  b.title = t("common.theme");
  b.setAttribute("aria-label", t("common.theme"));
}

// --- the shared pieces: states, the confirmation dialog, the toast ---------------------------------------------
function loadingState(view, instance) {
  return el("div", { class: "state-loading", "aria-busy": "true" },
    el("div", { class: "line" }, icon("circle-notch", 14, "spin"), t("common.loading", { view, instance })),
    el("div", { class: "skel-blocks" }, el("div"), el("div"), el("div")),
    [62, 48, 70, 40, 55, 66, 38, 52].map((w) => el("div", { class: "skel-row" }, el("span"),
      el("span", { style: `width:${w}%` }), el("span"))));
}

function instanceInfo(name) {
  return ((state.data.overview && state.data.overview.instances) || []).find((i) => i.name === name) || null;
}

function lastAnswerText(name) {
  const at = state.lastOk[name];
  if (!at) return t("common.unreachable.never");
  return t("common.unreachable.lastAnswer", { time: clock(new Date(at)),
                                              ago: dur(Math.round((Date.now() - at) / 1000)) });
}

function unreachableState(view, name) {
  const info = instanceInfo(name);
  const retry = Math.max(0, Math.round((state.nextRefresh - Date.now()) / 1000));
  return el("div", { class: "state-unreach" },
    el("div", { class: "state-tile" }, icon("plugs", 22)),
    el("h2", {}, t("common.unreachable.title", { instance: name })),
    el("div", { class: "body" }, t("common.unreachable.body", { view, instance: name })),
    el("div", { class: "req" }, t("common.unreachable.request", { url: `:${(info && info.port) || "?"}/v1/health` }),
      el("br"), `${lastAnswerText(name)} · ${t("common.unreachable.retryIn", { s: retry })}`),
    el("div", { class: "state-actions" },
      el("button", { class: "btn btn-primary", type: "button", onclick: retryNow }, icon("arrow-clockwise", 14),
        t("common.unreachable.retry")),
      el("button", { class: "btn btn-secondary", type: "button", onclick: () => go("containers") }, icon("cube", 14),
        t("common.unreachable.containers")),
      el("button", { class: "btn btn-secondary", type: "button",
                     onclick: () => openLogs(logDefaults(name, LOG_INSTANCE_SOURCES)) }, icon("scroll", 14),
        t("common.unreachable.logs"))));
}

function errorState(view, message) {
  return el("div", { class: "state-error", role: "alert" },
    el("div", { class: "state-tile" }, icon("warning-circle", 22)),
    el("h2", {}, t("common.error.title", { view })),
    el("div", { class: "body" }, message),
    el("div", { class: "state-actions" }, el("button", { class: "btn btn-primary", type: "button", onclick: retryNow },
      icon("arrow-clockwise", 14), t("common.error.retry"))));
}

function emptyState(iconName, title, sub, action, onAction) {
  return el("div", { class: "state-empty" }, icon(iconName, 28), el("div", { class: "t" }, title),
    el("div", { class: "s" }, sub),
    action ? el("button", { class: "btn btn-secondary", type: "button", onclick: onAction }, action) : "");
}

function holdPage(close) {  // an open dialog (its close given): the page behind it takes no key, no click and no focus
  dialogOpen = !!close;
  dialogClose = close || null;
  $("#app").inert = dialogOpen;
}

// The confirmation (design: the Nocturne dialog with an instance tag, an optional diff, the typed "prod"). Resolves
// to "prod" when a prod change is confirmed (the confirm button stays disabled until "prod" is typed), undefined
// when a dev change is confirmed, null when cancelled (Cancel, Esc or a click outside).
function confirmDialog({ instance, title, body = "", diff = [], action, typed = true }) {
  return new Promise((resolve) => {
    const prod = instance === "prod";
    const needsType = prod && typed;
    const input = needsType ? el("input", { class: "input", placeholder: "prod", autocomplete: "off",
                                            spellcheck: "false", "aria-label": t("common.confirm.typeToConfirm",
                                                                                  { word: "prod" }) }) : null;
    const ok = el("button", { class: `btn btn-primary ${prod ? "btn-confirm-prod" : ""}`, type: "button" },
                  action || t("common.confirm.confirm"));
    const cancel = el("button", { class: "btn btn-secondary", type: "button" }, t("common.confirm.cancel"), " ",
                      el("span", { class: "esc" }, t("common.confirm.esc")));
    const canConfirm = () => !needsType || input.value.trim() === "prod";
    const sync = () => { ok.disabled = !canConfirm(); };
    const under = dialogClose;  // v5.10: an open picture, which holds the page again after the question
    let backdrop = null;
    let settled = false;
    const close = (value) => {
      if (settled) return;
      settled = true;
      holdPage(under);
      document.removeEventListener("keydown", onKey, true);
      backdrop.remove();
      resolve(value);
    };
    const accept = () => { if (canConfirm()) close(prod ? "prod" : undefined); };
    const onKey = (ev) => {
      if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); close(null); }
      else if (ev.key === "Enter" && ev.target === input) { ev.preventDefault(); accept(); }
    };
    ok.addEventListener("click", accept);
    cancel.addEventListener("click", () => close(null));
    if (input) input.addEventListener("input", sync);
    const [before, after] = t("common.confirm.typeToConfirm").split("{word}");  // "Type {word} to confirm"
    const label = el("label", {}, before ?? "", el("b", {}, "prod"), after ?? "");
    const box = el("div", { class: `dialog confirm ${prod ? "prod" : "dev"}`, role: "dialog", "aria-modal": "true",
                            onclick: (ev) => ev.stopPropagation() },
      el("div", { class: "dialog-head" }, el("span", { class: `inst-tag ${prod ? "prod" : ""}` }, instance),
        el("div", { class: "dialog-title" }, title)),
      body ? el("div", { class: "dialog-body" }, body) : "",
      diff.length ? el("div", { class: "dialog-diff" }, diff.map((d) => el("div", { class: "row" },
        el("span", { class: "k" }, d.k), el("span", {}, el("span", { class: "from" }, d.from), " → ",
          el("span", { class: "to" }, d.to))))) : "",
      needsType ? el("div", { class: "field typed-field" }, label, input) : "",
      el("div", { class: "dialog-actions" }, cancel, ok));
    backdrop = el("div", { class: "dialog-backdrop", onclick: () => close(null) }, box);
    holdPage(() => close(null));
    document.addEventListener("keydown", onKey, true);
    $("#dialog-root").append(backdrop);
    sync();
    (input || ok).focus();
  });
}

function hideToast() { clearTimeout(toastTimer); $("#toast-root").replaceChildren(); }

function showToast(message, tone = "ok", stays = false) {  // "bad": a failure, with its own icon and color; `stays`: until dismissed
  clearTimeout(toastTimer);
  $("#toast-root").replaceChildren(el("div", { class: `toast ${tone}`, role: "status" },
    icon(tone === "bad" ? "x-circle" : "check-circle-fill", 16),
    el("span", {}, message), el("button", { class: "btn btn-ghost", type: "button", "aria-label": t("common.dismiss"),
                                           onclick: hideToast }, icon("x", 14))));
  if (!stays) toastTimer = setTimeout(hideToast, 4200);
}

// --- the frame: strip, rail, header ----------------------------------------------------------------------------
function agentName() {
  return (state.agents.find((a) => a.id === state.agent) || DEFAULT_AGENT).name;
}

function renderStrip() {
  const items = attentionItems(state.data.health, state.data.overview, state.data.incidents, state.data.alerts);
  const worst = items.some((i) => i.tone === "bad") ? "bad" : items.length ? "warn" : null;
  const red = items.filter((i) => i.tone === "bad").length, amber = items.length - red;
  const alerts = ((state.data.alerts && state.data.alerts.firing) || []).length;  // v5.3: the firing alerts
  const incidentsOpen = openIncidents(state.data.incidents).length;
  const strip = $("#strip");
  strip.className = `strip ${worst || ""}`.trim();
  strip.replaceChildren(
    el("span", { class: "strip-label" }, icon(worst ? "bell-simple-ringing" : "check-circle", 14),
      t(worst ? "strip.attention" : "strip.quiet")),
    el("div", { class: "strip-items" }, items.map((i) => el("button", {
      class: "strip-chip", type: "button", title: t("strip.open", { view: t(viewDef(i.to).label) }),
      onclick: () => { if (i.kind === "incident") state.incident = i.id; go(i.to); } },
      el("span", { class: `dot ${i.tone}` }),
      el("span", { class: `inst-tag ${i.inst === "prod" ? "prod" : i.inst === "box" ? "box" : ""}`.trim() }, i.inst),
      el("span", { class: "kind" }, t(KIND_KEYS[i.kind])),
      el("span", {}, i.kind === "panel" ? t("strip.unreachable", { instance: i.inst })
        : i.kind === "alert" ? i.detail
        : i.kind === "incident" ? t("overview.bannerRed", { check: i.check, detail: i.detail })
          : `${i.check}${i.detail ? ` — ${i.detail}` : ""}`),
      i.since ? el("span", { class: "age" }, ageText(i.since)) : "",
      icon("arrow-right", 12)))),
    el("span", { class: "strip-summary" }, incidentsOpen
      ? t("strip.summary", { alerts, incidents: incidentsOpen }) : t("strip.summaryChecks", { alerts, red, amber })));
}

function railItem(it, badges, top) {
  const b = badges[it.id];
  return el("button", { class: `rail-item ${top ? "top" : ""}`.trim(), type: "button",
                        "aria-current": it.id === state.view ? "page" : null, onclick: () => go(it.id) },
    icon(it.icon, 15), el("span", { class: "label-text" }, t(it.label)),
    b ? el("span", { class: `rail-badge ${b.tone}` }, String(b.n)) : "");
}

function renderRail() {
  const badges = railBadges(state.data.health, state.data.overview, state.data.incidents, state.data.alerts);
  const name = agentName();
  const initial = (name || "?").slice(0, 1).toUpperCase();
  const picker = el("div", { class: "picker-wrap" },
    el("button", { class: "picker", type: "button", "aria-expanded": state.picker ? "true" : "false",
                   onclick: () => { state.picker = !state.picker; renderRail(); } },
      el("span", { class: "initial s26" }, initial),
      el("span", { class: "names" }, el("span", { class: "name" }, name),
        el("span", { class: "sub" }, t("nav.agentPicker.count", { n: state.agents.length,
                                                                  role: t("nav.agentPicker.role") }))),
      icon("caret-up-down", 14)),
    state.picker ? el("div", { class: "popover" },
      el("button", { class: "popover-row", type: "button", onclick: () => { state.picker = false; renderRail(); } },
        el("span", { class: "initial s22" }, initial), el("span", { class: "names" }, name), icon("check", 14)),
      el("div", { class: "popover-row disabled" }, el("span", { class: "initial s22 slot" }, icon("plus", 12)),
        el("span", { class: "names" }, el("span", {}, t("nav.agentPicker.secondAgent")),
          el("span", { class: "sub" }, t("nav.agentPicker.secondAgentNote"))))) : "");
  const tail = state.token.slice(-4);
  $("#rail").replaceChildren(
    el("div", { class: "rail-brand" },
      el("div", { class: "brand-line" }, el("span", { class: "brand-name" }, "lumi"),
        el("span", { class: "brand-sub" }, "admin"), el("span", { class: "version" }, "v5")),
      el("div", { class: "host" }, location.host)),
    el("div", { class: "rail-items" },
      NAV.top.map((it) => railItem(it, badges, true)),
      el("div", { class: "rail-area" }, icon("hard-drives", 13), el("span", {}, t("nav.server"))),
      NAV.server.map((g) => [el("div", { class: "rail-group" }, t(g.name)), g.items.map((it) => railItem(it, badges))]),
      el("div", { class: "rail-agent" },
        el("div", { class: "rail-area" }, icon("user-circle", 13), el("span", {}, t("nav.agent"))),
        picker,
        NAV.agent.map((g) => [el("div", { class: "rail-group" }, t(g.name)), g.items.map((it) => railItem(it, badges))]))),
    el("div", { class: "rail-foot" },
      el("div", { class: "token" }, icon("key", 13), el("span", { class: "mono" }, t("nav.token", { tail })),
        el("button", { id: "logout", class: "btn btn-ghost", type: "button", title: t("nav.signOut"),
                       onclick: () => logout("") }, icon("sign-out", 13), t("nav.signOut"))),
      el("div", { class: "keys" }, el("span", {}, t("nav.keys.instance")), el("span", {}, t("nav.keys.view")))));
}

function renderHeader() {
  const def = viewDef(state.view), area = areaOf(def.id);
  const group = [...NAV.server, ...NAV.agent].find((g) => g.items.some((i) => i.id === def.id));
  const crumb = $("#crumb");
  crumb.textContent = area === "server" ? `${t("nav.server")} · ${t(group.name)}`
    : area === "agent" ? `${agentName()} · ${t(group.name)}` : t("overview.crumb", { host: location.hostname });
  crumb.className = `crumb ${area === "agent" ? "agent" : ""}`.trim();
  $("#title").textContent = t(def.label);
  const updated = $("#updated");
  updated.title = t(def.both ? "switcher.both" : "switcher.follows");
  updated.replaceChildren(icon(def.both ? "columns" : "arrows-clockwise", 13),
    state.loadedAt ? clock(state.loadedAt) : "");
  const sw = $("#switcher");
  sw.setAttribute("aria-label", t("switcher.label"));
  sw.replaceChildren(...state.instances.map((name) => el("button", {
    class: name === "prod" ? "prod" : "dev", type: "button", role: "radio",
    "aria-checked": name === state.instance ? "true" : "false", onclick: () => setInstance(name) },
    el("span", { class: "pip" }), el("span", { class: "name" }, t(`switcher.${name === "prod" ? "prod" : "dev"}`)),
    el("span", { class: "ver" }, state.versions[name] || "—"))));
  $("#main").classList.toggle("prod-edge", !def.both && state.instance === "prod");
}

function renderFrame() { renderStrip(); renderRail(); renderHeader(); }

// --- going somewhere -------------------------------------------------------------------------------------------
function go(view, { push = true } = {}) {
  const def = viewDef(view);
  state.view = def.id;
  state.picker = false;
  savePrefs();
  const h = hashFor(def.id, areaOf(def.id), state.agent) + incidentQuery(def.id)
    + (def.id === "logs" ? logQuery(logv) : "") + alertQuery(def.id) + (def.id === "audit" ? auditQuery(auv.f) : "") + filesQuery(def.id);
  if (location.hash !== h) {
    const on = { on: state.instance };
    try { push ? history.pushState(on, "", h) : history.replaceState(on, "", h); } catch (e) { location.hash = h; }
  }
  $("#scroll").scrollTop = 0;
  renderFrame();
  renderView(true);
}

function applyHash() {
  const target = parseHash(location.hash, navIds(), state.agents.map((a) => a.id));
  if (target && target.agent) state.agent = target.agent;
  if (target && target.view === "incidents") {
    const id = hashId(location.hash);
    const changed = id !== state.incident;
    state.incident = id;
    if (changed && state.view === "incidents") renderView(false);
  }
  if (target && target.view === "logs") {  // v5.3: the explorer's filters, a line's link (src + at)
    const f = logFilters(location.hash);
    const changed = logQuery(f) !== logQuery(logv);
    if (changed) Object.assign(logv, f);
    if (changed && state.view === "logs") renderView(true);
  }
  if (target && target.view === "alerts") {  // v5.3: an opened rule (#/server/alerts?rule=<id>)
    const id = ruleHashId(location.hash);
    if (id !== alv.open) {
      if (alv.ed) closeRule();
      alv.open = id;
      if (state.view === "alerts") renderView(false);
    }
  }
  if (target && target.view === "audit") {  // v5.4: the audit's filters (#/server/audit?source=outside)
    const f = auditFilters(location.hash);
    const changed = auditQuery(f) !== auditQuery(auv.f || auditDefaults());
    if (changed || !auv.f) auv.f = f;
    if (changed && state.view === "audit") renderView(true);
  }
  if (target && target.view === "files") {  // v5.9: the folder and the open file
    const to = placeAsked();
    if (state.view === "files") showPlace(to); else setPlace(to);
  }
  if (target && target.view !== state.view) go(target.view, { push: false });
}

function ruleHashId(hash) {  // "#/server/alerts?rule=tools" → the opened rule's id, or null
  return new URLSearchParams(String(hash || "").split("?")[1] || "").get("rule");
}

function hashId(hash) {  // "#/server/incidents?id=dev-20261119-215208" → the opened incident's id, or null
  return new URLSearchParams(String(hash || "").split("?")[1] || "").get("id");
}

function incidentQuery(view) {
  return view === "incidents" && state.incident ? `?id=${encodeURIComponent(state.incident)}` : "";
}

function setInstance(name) {
  if (!state.instances.includes(name) || name === state.instance) return;
  state.instance = name;
  savePrefs();
  renderHeader();
  if (!viewDef(state.view).both) renderView(true);
}

const VIEWS = { overview: renderOverview, health: renderHealth, incidents: renderIncidents, containers: renderContainers,
                logs: renderLogs, alerts: renderAlerts,
                settings: renderSettings, secrets: renderSecrets, confighistory: renderHistory, promote: renderPromote, audit: renderAudit,
                usage: renderUsage, tools: renderTools, schedule: renderSchedule, models: renderModels, texts: renderTexts,
                prompt: renderPrompt, state: renderState, history: renderTalk, summaries: renderSummaries,
                facts: renderFacts, thoughts: renderThoughts, gallery: renderGallery, journal: renderJournal,
                files: renderFiles };

async function renderView(loading) {
  const def = viewDef(state.view);
  if (def.id !== "logs") stopFollow();  // v5.3: the live tail lives only while its view is shown
  if (def.id !== "alerts" && alv.ed) closeRule();  // v5.3: so does the rule editor
  leavePictures(def.id);  // v5.9: an open picture closes, the last view's pictures leave the page's memory
  const section = $(`#${def.section}`);
  document.querySelectorAll(".view").forEach((s) => { s.hidden = s !== section; });
  const body = BODY[def.section] ? $(BODY[def.section]) : section;
  const asked = state.instance;
  const inst = def.both ? t("common.bothInstances") : asked;
  if (loading && def.id !== "overview") body.replaceChildren(loadingState(t(def.label), inst));
  try {
    await VIEWS[def.id]();
  } catch (e) {
    if (e.message === "401" || state.view !== def.id) return;
    if (!def.both && state.instance !== asked) return;  // the other instance's page is up: this one's failure is late
    const info = instanceInfo(state.instance);
    body.replaceChildren(!def.both && info && !info.up ? unreachableState(t(def.label), state.instance)
      : errorState(t(def.label), e.message));
  }
}

const refresh = () => renderView(false);

async function refreshData() {
  const [overview, health, alerts, incidents] = await Promise.all([api("/api/overview"),
    api("/api/health").catch(() => null), api("/api/alerts").catch(() => null),
    api("/api/incidents?range=30d").catch(() => null)]);
  state.data = { overview, health, alerts, incidents };
  state.instances = overview.instances.map((i) => i.name);
  for (const i of overview.instances) {
    state.versions[i.name] = i.version || (i.image ? i.image.split(":").pop() : null);
    if (i.up) state.lastOk[i.name] = Date.now();
  }
  if (!state.instances.includes(state.instance)) state.instance = state.instances[0];
  state.loadedAt = new Date();
  state.nextRefresh = Date.now() + REFRESH_MS;
}

async function retryNow() {
  try { await refreshData(); } catch (e) { if (e.message === "401") return; }
  renderFrame();
  renderView(true);
}

async function tick() {
  if ($("#app").hidden) return;
  try { await refreshData(); } catch (e) { return; }
  renderFrame();
  if (["overview", "health", "incidents", "alerts", "state"].includes(state.view)) refresh();
}

async function loadAgents() {  // the registry's agents once LUMI-342 serves them; until then the default one
  try {
    const data = await api("/api/agents");
    if (Array.isArray(data.agents) && data.agents.length) state.agents = data.agents;
  } catch (e) { /* not served yet: the default agent */ }
}

// --- views: the Overview (v5.1) --------------------------------------------------------------------------------
function boxStrip(box, instances, series) {  // v5.2: the kernel, the cores, the load's last day, the running containers
  const services = instances.flatMap((i) => Object.values(i.services || {}));
  const running = box && box.running != null ? box.running : services.filter((s) => s === "running").length;
  const total = box && box.total != null ? box.total : services.length;
  const restarting = services.filter((s) => s === "restarting").length;
  const disk = Object.values((box && box.disks) || {})[0];
  const mem = box && box.memory;
  const usedMem = mem && mem.total != null && mem.available != null ? mem.total - mem.available : null;
  const loads = ((series && series.points) || []).map((p) => (p && p.load != null ? { v: p.load } : { gap: true }));
  const loadTop = Math.max(0.1, ...loads.filter((p) => !p.gap).map((p) => p.v)) * 1.1;
  const spark = svgEl("svg", { viewBox: "0 0 120 18", preserveAspectRatio: "none", class: "load-spark", role: "img",
                               "aria-label": t("overview.loadSpark") });
  runPaths(loads, "v", 120, 16, loadTop).forEach((d) => spark.append(svgEl("path", { d, transform: "translate(0,1)" })));
  const kernel = box && box.kernel ? String(box.kernel).split(".").slice(0, 2).join(".") : null;
  const sub = [kernel ? t("overview.kernel", { kernel }) : "", box && box.cores ? plural("overview.cores", box.cores, { n: box.cores }) : "",
               box && box.uptime_s != null ? t("overview.boxSub", { d: dur(box.uptime_s) }) : ""].filter(Boolean).join(" · ");
  const cell = (label, ...rest) => el("div", { class: "box-cell" }, el("div", { class: "label" }, label), rest);
  return el("section", { class: "box-strip" },
    cell(t("overview.box"), el("div", { class: "name" }, location.hostname),
      el("div", { class: "meta", title: (box && box.kernel) || "" }, sub)),
    cell(t("overview.load"), el("div", { class: "row-baseline" },
      el("span", { class: "big" }, box && box.load ? box.load[0].toFixed(2) : "—"),
      el("span", { class: "small" }, box && box.load ? t("overview.loadSub", { five: box.load[1].toFixed(2),
                                                                                fifteen: box.load[2].toFixed(2) }) : "")),
      spark),
    cell(t("overview.memory"), el("div", { class: "row-baseline" },
      el("span", { class: "big" }, usedMem == null ? "—" : (usedMem / 1e9).toFixed(1)),
      el("span", { class: "small" }, mem ? t("overview.memoryOf", { total: gb(mem.total) }) : "")),
      el("div", { class: "bar" }, el("span", { style: `width:${usedMem == null ? 0 : Math.round(usedMem / mem.total * 100)}%` }))),
    cell(t("overview.disk"), el("div", { class: "row-baseline" },
      el("span", { class: "big" }, disk ? `${Math.round(disk.free / disk.total * 100)} %` : "—"),
      el("span", { class: "small" }, disk ? t("overview.diskFree", { total: gb(disk.total) }) : "")),
      el("div", { class: "bar" }, el("span", { style: `width:${disk ? 100 - Math.round(disk.free / disk.total * 100) : 0}%` }))),
    cell(t("overview.docker"), el("div", { class: "row-baseline" }, el("span", { class: "big" }, String(running)),
      el("span", { class: "small" }, t("overview.dockerOf", { n: total }))),
      el("div", { class: `meta ${total - running ? "bad" : ""}`.trim() },
        t("overview.dockerSub", { stopped: Math.max(0, total - running - restarting), restarting }))));
}

function ruleWatches(r, name) {  // v5.3: a rule covers this instance (an agent's rule: its instances, or the one it names)
  const s = r.scope || [];
  if (r.kind === "usage" || r.kind === "schedule") {
    const agent = (state.agents || []).find((a) => a.id === s[0]);
    return s.length > 1 ? s[1] === name : !agent || (agent.instances || []).includes(name);
  }
  return s.includes(name);
}

function instanceCard(inst, alerts, incidents) {
  const checks = inst.checks || [];
  const green = checks.filter((c) => c.status === "green").length;
  const red = checks.filter((c) => c.status === "red"), amber = checks.filter((c) => c.status === "amber");
  const services = Object.values(inst.services || {});
  const running = services.filter((s) => s === "running").length;
  const restarts = Object.values(inst.restarts || {}).reduce((a, n) => a + (n || 0), 0);
  // v5.3: watched when a rule that is on covers it (the v2.11 instances when the answer has no rules); its firing alerts
  const rules = alerts && alerts.rules;
  const watched = !!(alerts && alerts.on) && (rules ? rules.some((r) => r.on && ruleWatches(r, inst.name))
    : (alerts.instances || []).includes(inst.name));
  const firing = watched ? ((alerts && alerts.firing) || []).filter((f) => f.scope === inst.name) : [];
  const reachable = inst.up || inst.version != null;
  const tone = !reachable ? "off" : inst.up ? "ok" : "bad";
  const stateWord = !reachable ? t("overview.cantReach") : inst.up ? t("overview.up") : t("overview.down");
  const metric = (k, v, sub, vTone, to, extra) => el("button", { class: "metric", type: "button", onclick: () => go(to) },
    el("span", { class: "k" }, k), el("span", { class: `v ${vTone || ""}`.trim() }, v), el("span", { class: "s" }, sub),
    extra ? el("span", { class: `s ${extra.tone || ""}`.trim() }, extra.text) : "");
  // v5.2: the instance's incidents over 30 days (the answer the strip reads); none known → "—"
  const mine = incidents ? (incidents.incidents || []).filter((i) => i.instance === inst.name) : null;
  const ongoing = mine ? mine.filter((i) => i.ongoing) : [];
  const notGreen = [...red, ...amber].map((c) => c.name).join(", ");
  let banner = "";
  if (!reachable) {
    banner = el("div", { class: "banner off" }, icon("plugs", 16),
      el("div", { class: "txt" }, el("span", {}, t("common.unreachable.title", { instance: inst.name })),
        el("span", { class: "m" }, t("overview.bannerUnreachMeta", { port: inst.port || "?", last: lastAnswerText(inst.name) }))),
      el("button", { class: "btn btn-secondary", type: "button", onclick: retryNow }, t("overview.retry")));
  } else if (ongoing.length) {
    const i = ongoing[0];
    banner = el("div", { class: "banner bad" }, icon("warning-diamond", 16),
      el("div", { class: "txt" }, el("span", {}, t("overview.bannerRed", { check: (i.checks || [])[0] || "?",
                                                                          detail: i.first_detail || "" })),
        el("span", { class: "m" }, t("overview.incidentBannerMeta", { time: clock(new Date(i.start)).slice(0, 5),
                                                                     n: (i.checks || []).length }))),
      el("button", { class: "btn btn-secondary", type: "button", onclick: () => { state.incident = i.id; go("incidents"); } },
        t("overview.openIncident")));
  } else if (red.length) {
    banner = el("div", { class: "banner bad" }, icon("warning-diamond", 16),
      el("div", { class: "txt" }, el("span", {}, t("overview.bannerRed", { check: red[0].name, detail: red[0].detail })),
        el("span", { class: "m" }, t("overview.bannerRedMeta", { n: red.length }))),
      el("button", { class: "btn btn-secondary", type: "button", onclick: () => go("health") }, t("nav.views.health")));
  } else if (firing.length) {  // v5.3: a firing alert, linking to Alerts
    const f = firing[0];
    banner = el("div", { class: `banner ${f.severity === "critical" ? "bad" : "warn"}` }, icon("bell-simple-ringing", 16),
      el("div", { class: "txt" }, el("span", {}, f.detail || f.words),
        el("span", { class: "m" }, t("overview.alertBannerMeta", { time: clock(new Date(f.since)).slice(0, 5), words: f.words }))),
      el("button", { class: "btn btn-secondary", type: "button", onclick: () => go("alerts") }, t("overview.openAlerts")));
  }
  const det = inst.state || {};
  const mood = inst.mood_today || {};
  return el("div", { class: `inst-card ${inst.name === "prod" ? "prod" : ""}`.trim() },
    el("div", { class: "inst-head" }, el("span", { class: `halo ${tone}` }), el("span", { class: "inst-name" }, inst.name),
      el("span", { class: `inst-state ${tone}` }, stateWord),
      el("span", { class: "chip-ver" }, inst.version || (inst.image ? inst.image.split(":").pop() : "—")),
      el("span", { class: "inst-uptime" }, inst.uptime_s != null ? t("overview.upFor", { d: dur(inst.uptime_s) }) : "")),
    el("div", { class: "metrics" },  // v5.2: the design's order — Incidents / Alerts / Checks / Containers
      metric(t("overview.metrics.incidents"), mine ? String(ongoing.length) : "—",
        !mine ? t("overview.unknown") : ongoing.length ? t("overview.incidentOngoing", { d: dur(ongoing[0].duration_s) })
          : mine.length ? t("overview.incidentLast", { when: shortTime(mine[0].start, new Date()) })
            : t("overview.incidentNone"), ongoing.length ? "bad" : "", "incidents"),
      metric(t("overview.metrics.alerts"), watched ? String(firing.length) : "—",
        !watched ? t("overview.alertsOff") : !firing.length ? t("overview.noneFiring")
          : firing.some((f) => f.sent) ? t("overview.firing") : t("overview.firingHeld"),
        firing.some((f) => f.severity === "critical") ? "bad" : firing.length ? "warn" : "", "alerts"),
      metric(t("overview.metrics.checks"), checks.length ? `${green}/${checks.length}` : "—",
        !checks.length ? "" : notGreen || t("overview.allGreen"), red.length ? "bad" : amber.length ? "warn" : "", "health",
        { text: t("overview.errorsLine", { n: (inst.errors || {}).errors_24h ?? "—",
                                           m: (inst.errors || {}).model_failures_1h ?? 0 }),
          tone: (inst.errors || {}).errors_24h ? "warn" : "" }),
      metric(t("overview.metrics.containers"), `${running}/${services.length}`, t("overview.restarts", { n: restarts }),
        running < services.length ? "bad" : "", "containers")),
    checks.length ? el("div", { class: "checkstrip" },
      el("div", { class: "cells" }, checks.map((c) => el("span", { class: TONE[c.status] || "off",
                                                                     title: `${c.name} — ${c.status}` }))),
      el("div", { class: "ends" }, el("span", {}, checks[0].name), el("span", {}, t("overview.checksN", { n: checks.length })),
        el("span", {}, checks[checks.length - 1].name))) : "",
    banner,
    el("dl", { class: "details" },
      el("dt", {}, t("overview.details.model")), el("dd", {}, `${det.provider ?? "?"} / ${det.model ?? "?"}`
        + (det.profile ? ` · ${t("overview.details.profile", { profile: det.profile })}` : "")),
      el("dt", {}, t("overview.details.mood")), el("dd", {}, (mood.present ? (mood.complete
        ? t("overview.details.moodComplete") : t("overview.details.moodIncomplete")) : t("overview.details.moodNotYet"))
        + (det.theme ? ` · ${t("overview.details.theme", { theme: det.theme })}` : "")),
      el("dt", {}, t("overview.details.latency")), el("dd", {}, t("overview.details.latencyLine", {
        median: ms((inst.latency || {}).turn_median_ms), p95: ms((inst.latency || {}).turn_p95_ms),
        model: ms((inst.latency || {}).model_median_ms) })),
      el("dt", {}, t("overview.details.dataRoot")), el("dd", {}, bytes(inst.data_size))),
    el("div", { class: "ghost-links" },
      el("button", { class: "btn btn-ghost", type: "button", onclick: () => go("health") }, icon("heartbeat", 13),
        t("nav.views.health")),
      el("button", { class: "btn btn-ghost", type: "button", onclick: () => go("containers") }, icon("cube", 13),
        t("nav.views.containers")),
      el("button", { class: "btn btn-ghost", type: "button",
                     onclick: () => openLogs(logDefaults(inst.name, LOG_INSTANCE_SOURCES)) }, icon("scroll", 13),
        t("nav.views.logs"))));
}

function agentCard(instances, month, her = {}) {
  const name = agentName();
  const monthCost = (n) => month && month.by_instance ? month.by_instance[n] : null;
  return el("div", { class: "agent-card" },
    el("div", { class: "agent-head" }, el("span", { class: "initial s30" }, name.slice(0, 1).toUpperCase()),
      el("div", { class: "names" }, el("span", { class: "n" }, name), el("span", { class: "r" }, t("nav.agentPicker.role"))),
      el("button", { class: "btn btn-ghost btn-small", type: "button", style: "margin-left:auto",
                     onclick: () => go("usage") }, t("nav.views.usage"), icon("arrow-right", 12))),
    el("div", { class: "agent-inst" }, instances.map((i) => el("div", {},
      el("span", { class: `inst-tag ${i.name === "prod" ? "prod" : ""}`.trim() }, i.name),
      el("span", { class: "cost" }, month ? usd(monthCost(i.name)) : usd((i.today || {}).cost)),
      el("span", { class: "turns" }, (month ? t("overview.thisMonth") + " · " : "")
        + t("overview.turns", { n: i.turns_today ?? 0 })),
      el("span", { class: "sub" }, i.last_turn_age_s == null ? t("overview.noTurn")
        : t("overview.lastTurn", { ago: t("common.ago", { t: dur(i.last_turn_age_s) }) })),
      herOn(i.name, her[i.name])))));
}

function herOn(name, d) {  // v5.7: her mood and her last reply on one instance, under its figures (none while it can't say)
  if (!d || !d.today) return "";
  const mood = d.today.mood, r = d.last && d.last.reply, lost = d.last_error && t("agentState.partMissing", { error: d.last_error });
  return el("div", { class: "agent-her" },
    el("span", { class: "kicker" }, t("overview.moodOfTheDay")),
    mood ? el("p", { class: "mood", lang: "uk" }, mood.resolution) : el("p", { class: "dim" }, t("window.state.empty")),
    !r ? (lost ? [el("span", { class: "kicker" }, t("overview.lastReply")), el("p", { class: "dim" }, lost)] : "")
      : [el("span", { class: "kicker" }, t("overview.lastReply")),
      el("div", { class: "feel" }, r.emotion ? [el("span", { class: "emoji" }, HER_EMOJI[r.emotion] || ""), el("span", {}, r.emotion)] : "",
        el("span", { class: "m" }, [r.emotion && r.intensity != null ? intensityText(r.intensity) : "", whenShort(r.when, d.today.date),
          channelLabel(r.channel)].filter(Boolean).join(" · "))),
      el("p", { class: "said", lang: "uk" }, oneLine(r.text, 240))],
    d.old ? "" : el("button", { class: "btn btn-ghost btn-small", type: "button", onclick: () => openTalk(name) },
      icon("chats-teardrop", 13), t("overview.openConversation")));
}

const herSeen = {};  // instance → { key, at, data }: her state for the card, read again after a new turn or HER_FRESH_MS
const HER_FRESH_MS = 5 * 60 * 1000;

async function herState(i) {
  if (!i.up) return null;
  const key = `${state.agent}|${i.turns_today}`, kept = herSeen[i.name];
  if (kept && kept.key === key && Date.now() - kept.at < HER_FRESH_MS) return kept.data;
  const data = await api(`/api/agents/${state.agent}/${i.name}/state`).catch(() => null);
  // an answer with a part missing is shown, and read again at the next refresh
  if (data && !data.error) herSeen[i.name] = { key, at: data.today_error || data.last_error ? 0 : Date.now(), data };
  return data;
}

function herKept(instances) {  // what the card shows until her state is read again
  return Object.fromEntries(instances.filter((i) => i.up).map((i) => [i.name, herSeen[i.name]])
    .filter(([, kept]) => kept && kept.key.startsWith(`${state.agent}|`)).map(([name, kept]) => [name, kept.data]));
}

async function renderOverview() {
  if (!state.data.overview) await refreshData();
  const data = state.data.overview;
  const instances = data.instances || [];
  if (!instances.length) {
    $("#overview").replaceChildren(emptyState("squares-four", t("overview.instances"), t("common.unreachable.never")));
    return;
  }
  const hers = Promise.all(instances.map(herState));  // a server slow to answer never holds the page back
  const [usage, feed, boxDay] = await Promise.all([api(`/api/agents/${state.agent}/usage?range=month`).catch(() => null),
    api("/api/events?hours=24").catch(() => null), api("/api/box?range=24h").catch(() => null)]);
  if (state.view !== "overview") return;
  const month = usage ? usage.month : null, card = agentCard(instances, month, herKept(instances));
  $("#overview").replaceChildren(el("div", { class: "ov" },
    boxStrip(data.box, instances, boxDay && boxDay.series),
    el("section", {}, el("div", { class: "ov-head" }, el("h2", {}, t("overview.instances")),
      el("span", { class: "sub" }, t("overview.checksRefresh"))),
      el("div", { class: "cards", style: "margin-top:10px" },
        instances.map((i) => instanceCard(i, state.data.alerts, state.data.incidents)))),
    el("section", {}, el("div", { class: "ov-head" }, el("h2", {}, t("overview.agents")),
      el("span", { class: "sub" }, t("overview.today"))),
      el("div", { class: "agents-row", style: "margin-top:10px" }, card,
        el("div", { class: "agent-slot" }, el("span", { class: "initial s30 slot" }, icon("plus", 14)),
          el("span", { class: "t" }, t("overview.secondAgent")), el("span", { class: "s" }, t("overview.secondAgentNote"))))),
    el("div", { class: "ov-pair" }, last24h(feed), usage ? monthCard(usage) : "")));
  const read = await hers;  // a card already replaced by a later drawing is no longer on the page: nothing to do
  card.replaceWith(agentCard(instances, month, Object.fromEntries(instances.map((i, n) => [i.name, read[n]]))));
}

// A change row's keys: "a, b" — "and N more" past the feed's eight; none (a comment or the layout only) named so.
function feedKeys(e) {
  const keys = (e.keys || []).join(", ");
  if (!keys) return t("overview.ev.noKeys");
  return e.more ? t("overview.ev.moreKeys", { keys, n: e.more }) : keys;
}

// A deploy's ref as the page shows it: a commit (a dev deploy names its 40-character one) by its first 7 characters,
// a tag as it is (code review #7).
function shortRef(ref) {
  const s = String(ref ?? "");
  return /^[0-9a-f]{12,}$/.test(s) ? s.slice(0, 7) : s;
}

// One row of the Overview's "Last 24 hours": an incident, an alert, a container event, a deploy or a change (v5.4) —
// pure: the row's parts. A deploy or a change opens the Audit on its source and instance.
function feedRow(e, ongoingIds) {
  const check = (e.checks || [])[0] || "?";
  const audit = { source: [e.source], instance: e.instance || "" };
  if (e.kind === "deploy") {
    const ok = e.result === "done";
    const what = e.what === "rollback" ? "rolledBack" : e.what === "confirm" ? "confirmed" : "deployed";
    return { icon: "rocket-launch", text: t(`overview.ev.${what}`, { target: e.tag || shortRef(e.target) || "?" }),
             result: auditResult(e.result).text, tone: ok ? "ok" : "bad", title: e.detail || "", to: "audit", audit };
  }
  if (e.kind === "change" && e.source === "docker") {
    return { icon: "cube", text: t(e.what === "start" ? "overview.ev.startedOutside" : "overview.ev.stoppedOutside",
                                   { service: e.service || "?" }),
             result: e.exit_code != null ? t("incidents.exit", { code: e.exit_code }) : t("audit.sources.docker"),
             tone: "dim", to: "audit", audit };
  }
  if (e.kind === "change" && e.source === "outside") {
    return { icon: "file-dashed", text: e.result === "failed" ? t("overview.ev.unreadable", { file: e.target || "?" })
      : t("overview.ev.changedOutside", { file: e.target || "?", keys: feedKeys(e) }),
             result: t("audit.sources.outside"), tone: e.result === "failed" ? "bad" : "warn", to: "audit", audit };
  }
  if (e.kind === "change") {
    return { icon: "sliders-horizontal", text: t("overview.ev.changedPanel", { keys: feedKeys(e) }),
             result: t("audit.sources.panel"), tone: "", to: "audit", audit };
  }
  if (e.kind === "incident") {
    return { icon: "warning-diamond", text: t("overview.ev.incident", { check, detail: e.detail || "" }),
             result: e.what === "ongoing" ? t("incidents.ongoing") : t("overview.ev.recovered", { d: dur(e.duration_s) }),
             tone: e.what === "ongoing" ? "bad" : "ok", to: "incidents", id: e.id };
  }
  if (e.kind === "alert") {
    const firing = e.what === "failing" && ongoingIds.has(e.id);
    return { icon: "bell-simple-ringing",
             text: t(`overview.ev.${e.what === "recovered" ? "alertRecovered" : "alertFailing"}`, { instance: e.instance }),
             result: !e.sent ? t("overview.ev.held") : firing ? t("overview.ev.firing") : t("overview.ev.sent"),
             tone: firing ? "warn" : e.sent ? "" : "dim", title: e.why || "", to: "incidents", id: e.id };
  }
  return e.what === "die"
    ? { icon: "x-circle", text: t("overview.ev.died", { service: e.service || "?", exit: exitText(e) || "—" }),
        result: t("overview.ev.error"), tone: "bad", to: "containers" }
    : { icon: "arrow-clockwise", text: t("overview.ev.restarted", { service: e.service || "?" }),
        result: t("incidents.ev.restartN", { n: e.count ?? "?" }), tone: "", to: "containers" };
}

function last24h(feed) {
  const events = (feed && feed.events) || [];
  const ongoingIds = new Set(events.filter((e) => e.kind === "incident" && e.what === "ongoing").map((e) => e.id));
  const now = new Date();
  const open = (e, row) => {
    if (row.id) state.incident = row.id;
    if (row.audit) auv.f = { ...auditDefaults(), ...row.audit };
    if (row.to === "containers" && e.service) state.container = `${e.instance}/${e.service}`;
    go(row.to);
  };
  return el("section", { class: "last24" },
    el("div", { class: "ov-head" }, el("h2", {}, t("overview.last24h")), el("span", { class: "sub" }, t("overview.last24hNote")),
      el("button", { class: "btn btn-ghost btn-small", type: "button", style: "margin-left:auto", onclick: () => go("audit") },
        t("nav.views.audit"), icon("arrow-right", 12))),
    !feed ? el("p", { class: "u-none" }, t("overview.last24hUnknown"))
      : events.length ? el("div", { class: "feed" }, events.map((e) => {
        const row = feedRow(e, ongoingIds);
        return el("button", { class: "feed-row", type: "button", title: row.title || "", onclick: () => open(e, row) },
          el("span", { class: "mono dim" }, shortTime(e.ts, now)),
          el("span", { class: `inst-tag ${e.instance === "prod" ? "prod" : ""}`.trim() }, e.instance || "?"),
          icon(row.icon, 15), el("span", { class: "txt" }, row.text),
          el("span", { class: `res ${row.tone}`.trim() }, row.result));
      })) : el("p", { class: "u-none" }, t("overview.last24hNone")));
}

// The month on the Overview (design: "<Month> · all agents"): to date, a bar per day so far, the forecast, the
// previous month. Every agent's sum — one agent today.
function monthCard(usage) {
  const m = usage.month;
  const days = (usage.per_day || []).filter((d) => !d.future);
  const max = Math.max(0.0001, ...days.map((d) => d.total || 0));
  const today = days.length ? days[days.length - 1].day : "";
  return el("section", {}, el("div", { class: "ov-head" }, el("h2", {}, t("overview.month", { month: m.label })),
    el("span", { class: "sub" }, t("overview.monthSub"))),
    el("div", { class: "month-card" },
      el("div", { class: "month-total" }, el("span", { class: "big" }, usd(m.to_date)),
        el("span", { class: "small" }, t("overview.toDate"))),
      el("div", { class: "month-bars", role: "img", "aria-label": t("usage.costPerDay") },
        days.map((d) => el("span", { class: `${d.day === today ? "now" : ""} ${d.gap ? "gap" : ""}`.trim(),
          style: `height:${d.gap ? 2 : Math.max(2, Math.round((d.total || 0) / max * 100))}%`,
          title: `${d.day}: ${d.gap ? t("usage.noData") : usd(d.total)}` }))),
      el("div", { class: "month-meta" },
        el("span", {}, t("overview.forecastLine", { value: usd(m.forecast) })),
        el("span", {}, t("overview.previousLine", { month: m.previous_label, value: usd(m.previous) })))));
}

// --- the Health view (v5.2 LUMI-349, design/v5/handoff/prototype/Health.dc.html) ---------------------------------
// Each instance's checks with the threshold, a 48-cell strip over the chosen range and the uptime over it, and the
// model probe: the one control here that makes a paid call, and its button says so.
const HEALTH_RANGES = ["24h", "7d", "30d"];
const CELL_TONE = { green: "ok", amber: "warn", red: "bad", off: "off" };  // a cell's state → its class; none → empty
const LEGEND = ["green", "amber", "red", "off", "none"];

function cellTone(s) {
  return CELL_TONE[s] || "empty";
}

function healthStrip(cells) {  // the 48 cells, oldest first; a cell with no data is outlined, never painted green
  return el("div", { class: "hstrip" }, (cells || []).map((s) => {
    const tone = cellTone(s);
    return el("span", { class: tone, title: t(`health.legend.${tone === "empty" ? "none" : s}`) });
  }));
}

function uptimeText(r) {  // 0..1 → "99.93 %" (rounded down, so a red minute never shows as 100), none → "—"
  if (r == null) return "—";
  return r >= 1 ? "100 %" : `${(Math.floor(r * 10000) / 100).toFixed(2)} %`;
}

function healthSummary(summary) {  // "12 green · 1 amber · 1 off": green always, the others when there are some
  const s = summary || {};
  return ["green", "amber", "red", "off"].filter((k) => k === "green" || s[k])
    .map((k) => t(`health.summary.${k}`, { n: s[k] || 0 })).join(" · ");
}

function probeLine(p) {  // the probe bar's text from an instance's last probe (or none yet)
  if (!p) return { tone: "off", icon: "circle-dashed", text: t("health.neverProbed") };
  const time = p.ts ? clock(new Date(p.ts)).slice(0, 5) : "—";
  return p.ok ? { tone: "ok", icon: "check-circle", text: t("health.lastProbeOk", { time, s: ms(p.ms), model: p.model || "—" }) }
    : { tone: "bad", icon: "x-circle", text: t("health.lastProbeFailed", { time, error: p.error || "—" }) };
}

function checkLabel(name) {  // "deploy" → "deploy agent"; a check the page doesn't know keeps its own name
  const label = t(`health.checks.${name}`);
  return label === `health.checks.${name}` ? name : label;
}

function nextRefreshText() {
  return t("health.nextRefresh", { s: Math.max(0, Math.round((state.nextRefresh - Date.now()) / 1000)) });
}

function healthToolbar(range) {
  const pick = (r) => { state.healthRange = r; renderView(true); };
  return el("div", { class: "h-toolbar" },
    el("div", { class: "seg", role: "radiogroup", "aria-label": t("health.rangeLabel") }, HEALTH_RANGES.map((r) =>
      el("label", { class: "seg-opt" }, el("input", { type: "radio", name: "range-health", value: r,
                                                       ...(r === range ? { checked: "" } : {}), onchange: () => pick(r) }),
        t(`health.range.${r}`)))),
    el("div", { class: "h-legend" }, LEGEND.map((k) => el("span", {},
      el("i", { class: cellTone(k === "none" ? null : k) }), t(`health.legend.${k}`)))),
    el("span", { id: "health-next", class: "h-next" }, nextRefreshText()));
}

function checkRow(c) {
  const tone = CELL_TONE[c.status] || "off";
  return el("div", { class: "h-row" },
    el("span", { class: `dot ${tone}`, title: c.status }),
    el("div", { class: "h-name" }, el("span", { class: "n" }, checkLabel(c.name)),
      el("span", { class: `d ${tone === "warn" || tone === "bad" ? tone : ""}`.trim(), title: c.detail || "" }, c.detail || "")),
    el("div", { class: "h-cells" }, healthStrip(c.strip), el("span", { class: "th", title: c.threshold || "" }, c.threshold || "")),
    el("span", { class: "h-up" }, c.status === "off" ? "—" : uptimeText(c.uptime)));
}

function healthPanel(name, checks, data) {
  const range = data.range;
  const summary = (data.summary || {})[name] || {};
  const probing = !!state.probing[name];
  const p = probing ? { tone: "off", icon: "circle-notch", text: t("health.probing") }
    : probeLine((data.probes || {})[name]);
  return el("section", { class: `h-panel ${name === "prod" ? "prod" : ""}`.trim() },
    el("div", { class: "h-head" },
      el("span", { class: `inst-tag ${name === "prod" ? "prod" : ""}`.trim() }, name),
      el("span", { class: "ver" }, state.versions[name] || "—"),
      el("span", { class: "sum" }, healthSummary(summary)),
      el("div", { class: "h-uptime" }, el("span", { class: "k" }, t("health.uptimeOver", { range: t(`health.range.${range}`) })),
        el("span", { class: "v" }, uptimeText((summary.uptime || {})[range])))),
    el("div", { class: "h-probe" },
      icon(p.icon, 15, `${p.tone}${probing ? " spin" : ""}`),
      el("span", { class: "txt", title: p.text }, p.text),
      el("button", { class: "btn btn-secondary", type: "button", ...(probing ? { disabled: "" } : {}),
                     onclick: () => probeModel(name) },
        icon("heartbeat", 14), t("health.probe"), el("span", { class: "cost" }, `· ${t("health.probeCost")}`))),
    el("div", { class: "h-row head" }, el("span"), el("span", {}, t("health.checkDetail")),
      el("span", { class: "axis" }, el("span", {}, t("health.axis", { ago: t(`health.ago.${range}`),
                                                                    cell: t(`health.cell.${range}`) })),
        el("span", {}, t("health.now"))),
      el("span", { class: "h-up" }, t("health.uptime"))),
    checks.map(checkRow));
}

async function probeModel(name) {  // POST once; the button is disabled while it runs, the answer comes as a toast
  if (state.probing[name]) return;
  state.probing[name] = true;
  if (state.view === "health") refresh();
  try {
    const r = await api(`/api/health/${name}/probe`, { method: "POST" });
    showToast(r.ok ? t("health.probedToast", { instance: name, s: ms(r.ms), model: r.model || "—" })
      : t("health.probeFailedToast", { instance: name, error: r.error || "—" }), r.ok ? "ok" : "bad");
  } catch (e) {
    if (e.message !== "401") showToast(t("health.probeFailedToast", { instance: name, error: e.message }), "bad");
  } finally {
    delete state.probing[name];
    if (state.view === "health") refresh();
  }
}

async function renderHealth() {
  const range = HEALTH_RANGES.includes(state.healthRange) ? state.healthRange : "24h";
  const data = await api(`/api/health?range=${range}`);
  if (state.view !== "health") return;
  const panels = Object.entries(data.instances || {});
  $("#health").replaceChildren(el("div", { class: "h" }, healthToolbar(range), panels.length
    ? el("div", { class: "h-panels" }, panels.map(([name, checks]) => healthPanel(name, checks, data)))
    : emptyState("heartbeat", t("health.emptyTitle"), t("health.emptySub"))));
}

// --- the Incidents view (v5.2 LUMI-350, design/v5/handoff/prototype/Incidents.dc.html) -----------------------------
// The list (both instances or one, 30 or 90 days) and one incident opened: its checks' red and amber spans placed by
// time, the container events and the alerts it sent or held.
const INC_RANGES = ["30d", "90d"];
const pad2 = (n) => String(n).padStart(2, "0");

function localStamp(iso, seconds = false) {  // "2026-11-19 21:52" (the browser's local time); a bad stamp as given
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  const time = clock(d);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${seconds ? time : time.slice(0, 5)}`;
}

function shortTime(iso, now) {  // "21:52" today, "yest. 21:52" yesterday, "11-18 21:52" before
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  const time = clock(d).slice(0, 5);
  const day = (x) => `${x.getFullYear()}-${x.getMonth()}-${x.getDate()}`;
  const yest = new Date(now.getTime() - 86400000);
  return day(d) === day(now) ? time : day(d) === day(yest) ? t("overview.yesterday", { time })
    : `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${time}`;
}

// Where a span sits on the timeline: its left edge and width in percent of [t0, t1]; an open span (no end) runs to t1.
function placeSpan(a, b, t0, t1) {
  const span = Math.max(1, t1 - t0);
  const at = (x) => Math.min(100, Math.max(0, (x - t0) / span * 100));
  const left = at(Date.parse(a)), right = at(b == null ? t1 : Date.parse(b));
  return { left: Math.round(left * 10) / 10, width: Math.round(Math.max(0.4, right - left) * 10) / 10 };
}

// The timeline's window: the incident with a margin each side (a tenth of it, at least a minute), and its ticks.
function timelineWindow(inc, now) {
  const start = Date.parse(inc.start);
  const end = inc.end ? Date.parse(inc.end) : now;
  const margin = Math.max(60000, (end - start) / 10);
  const t0 = start - margin, t1 = end + margin;
  const ticks = Array.from({ length: 7 }, (_, i) => clock(new Date(t0 + (t1 - t0) * i / 6)).slice(0, 5));
  return { t0, t1, ticks };
}

function exitText(e) {  // a container death: "exit 137 · OOM killed"
  return [e.exit_code != null ? t("incidents.exit", { code: e.exit_code }) : "", e.oom ? t("incidents.oom") : ""]
    .filter(Boolean).join(" · ");
}

function containerEventText(e) {
  if (e.what === "die") return exitText(e) || t("incidents.ev.die");
  if (e.what === "restart") return t("incidents.ev.restartN", { n: e.count ?? "?" });
  if (e.what === "health") return t("incidents.ev.health", { status: e.status || "?" });
  return t("incidents.ev.start");
}

// The events lane: the incident's start and end, each container event and each alert, placed by time.
function eventMarks(inc, win) {
  const at = (ts) => placeSpan(ts, ts, win.t0, win.t1).left;
  const marks = [{ ts: inc.start, icon: "warning-diamond", tone: "bad", label: t("incidents.mark.start") }];
  for (const e of inc.events || []) {
    if (e.kind === "container") {
      marks.push(e.what === "die" ? { ts: e.ts, icon: "x-circle", tone: "bad", label: exitText(e) || t("incidents.ev.die") }
        : e.what === "health" ? { ts: e.ts, icon: "check-circle", tone: e.status === "healthy" ? "ok" : "", label: e.status }
          : { ts: e.ts, icon: e.what === "restart" ? "arrow-clockwise" : "play", tone: "",
              label: t(`incidents.mark.${e.what === "restart" ? "restart" : "started"}`) });
    } else if (e.kind === "alert") {
      marks.push({ ts: e.ts, icon: "bell-simple-ringing", tone: "",
                   label: t(`incidents.mark.${e.what === "recovered" ? "recoverySent" : "alertSent"}${e.sent ? "" : "Held"}`) });
    }
  }
  if (inc.end) marks.push({ ts: inc.end, icon: "check-circle", tone: "ok", label: t("incidents.recovered") });
  return marks.map((m) => ({ ...m, left: at(m.ts) }));
}

function incidentMeta(inc) {  // "2026-11-19 21:52:08 → 21:59:14 · 7 min · 1 restart (exit 137 · OOM killed)"
  const events = inc.events || [];
  const restarts = events.filter((e) => e.kind === "container" && e.what === "restart").length;
  const death = events.find((e) => e.kind === "container" && e.what === "die");
  const parts = [`${localStamp(inc.start, true)} → ${inc.end ? clock(new Date(inc.end)) : t("incidents.ongoing")}`,
                 dur(inc.duration_s)];
  if (restarts || death) {
    parts.push(plural("incidents.restarts", restarts, { n: restarts }) + (death ? ` (${exitText(death)})` : ""));
  }
  return parts.join(" · ");
}

function incidentRow(r) {
  return el("button", { class: `inc-row ${state.incident === r.id ? "sel" : ""}`.trim(), type: "button",
                        onclick: () => openIncident(state.incident === r.id ? null : r.id) },
    el("span", { class: `inst-tag ${r.instance === "prod" ? "prod" : ""}`.trim() }, r.instance),
    el("span", { class: "mono dim" }, localStamp(r.start)),
    el("span", { class: `mono ${r.ongoing ? "bad" : ""}`.trim() }, r.ongoing ? t("incidents.ongoing") : dur(r.duration_s)),
    el("span", { class: "chips" }, (r.checks || []).map((c) => el("span", { class: "chip" }, c))),
    el("span", { class: "mono detail", title: r.first_detail || "" }, r.first_detail || ""),
    el("span", { class: "dim" }, r.alerts ? plural("incidents.alertsN", r.alerts, { n: r.alerts }) : t("incidents.noAlerts")),
    icon("arrow-right", 13));
}

function setIncidentHash() {  // the opened incident in the hash, so the link opens it again
  const h = hashFor("incidents", "server", state.agent) + incidentQuery("incidents");
  try { history.replaceState(null, "", h); } catch (e) { /* the hash is a convenience */ }
}

function openIncident(id) {
  state.incident = id;
  setIncidentHash();
  renderView(false);
}

function incidentPanel(inc, now) {
  const win = timelineWindow(inc, now);
  const lanes = Object.keys(inc.spans || {}).sort((a, b) => {
    const ia = (inc.checks || []).indexOf(a), ib = (inc.checks || []).indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  const events = inc.events || [];
  const cev = events.filter((e) => e.kind === "container");
  const alerts = events.filter((e) => e.kind === "alert");
  const service = (cev[0] && cev[0].service) || "server";
  const time = (ts) => clock(new Date(ts));
  const toInstance = (view) => {
    state.instance = inc.instance;
    if (view === "containers") state.container = `${inc.instance}/${service}`;
    savePrefs();
    go(view);
  };
  return el("section", { class: `inc-open ${inc.instance === "prod" ? "prod" : ""}`.trim() },
    el("div", { class: "inc-top" },
      el("div", { class: "inc-title" },
        el("div", { class: "line" }, el("span", { class: `inst-tag ${inc.instance === "prod" ? "prod" : ""}`.trim() }, inc.instance),
          inc.ongoing ? el("span", { class: "st bad" }, icon("warning-diamond", 13), t("incidents.ongoing"))
            : el("span", { class: "st ok" }, icon("check-circle", 13), t("incidents.recovered"))),
        el("h2", {}, t("overview.bannerRed", { check: (inc.checks || [])[0] || "?", detail: inc.first_detail || "" })),
        el("div", { class: "meta" }, incidentMeta(inc))),
      el("div", { class: "inc-actions" },
        el("button", { class: "btn btn-primary", type: "button", onclick: () => openLogs(incidentLogs(inc)) },
          icon("scroll", 14),
          t("incidents.logsAround", { time: time(inc.start).slice(0, 5) })),
        el("button", { class: "btn btn-secondary", type: "button", onclick: () => toInstance("containers") }, icon("cube", 14),
          `lumi-${inc.instance}-${service}`),
        el("button", { class: "btn btn-secondary btn-icon", type: "button", "aria-label": t("common.close"),
                       onclick: () => openIncident(null) }, icon("x", 14)))),
    el("div", { class: "inc-timeline" },
      el("div", { class: "tl-row ticks" }, el("span"), el("div", { class: "tl-ticks" }, win.ticks.map((x) => el("span", {}, x)))),
      lanes.map((name) => el("div", { class: "tl-row" }, el("span", { class: "tl-name" }, name),
        el("div", { class: "tl-track" }, (inc.spans[name] || []).map(([a, b, st]) => {
          const pos = placeSpan(a, b, win.t0, win.t1);
          return el("span", { class: CELL_TONE[st] || "off", style: `left:${pos.left}%;width:${pos.width}%`,
                              title: `${st} ${time(a)}–${b ? time(b) : t("incidents.ongoing")}` });
        })))),
      el("div", { class: "tl-row events" }, el("span", { class: "tl-name" }, t("incidents.events")),
        el("div", { class: "tl-marks" }, eventMarks(inc, win).map((m) => el("div", { class: "tl-mark", style: `left:${m.left}%`,
                                                                                         title: `${time(m.ts)} ${m.label}` },
          el("span", { class: "tick" }), icon(m.icon, 14, m.tone), el("span", { class: "lbl" }, m.label)))))),
    el("div", { class: "inc-lists" },
      el("div", { class: "inc-list" }, el("div", { class: "k" }, t("incidents.containerEventsOf", { name: `lumi-${inc.instance}-${service}` })),
        cev.length ? cev.map((e) => el("div", { class: "ev-row" }, el("span", { class: "mono dim" }, time(e.ts)),
          el("span", { class: `mono ${e.what === "die" ? "bad" : e.what === "health" && e.status === "healthy" ? "ok" : ""}`.trim() },
            e.what), el("span", {}, `${e.service ? `${e.service} · ` : ""}${containerEventText(e)}`)))
          : el("p", { class: "u-none" }, t("incidents.noContainerEvents"))),
      el("div", { class: "inc-list" }, el("div", { class: "k" }, t("incidents.alertsSent")),
        alerts.length ? alerts.map((e) => el("div", { class: "ev-row al" }, el("span", { class: "mono dim" }, time(e.ts)),
          el("span", {}, t(`incidents.alert.${e.what === "recovered" ? "recovered" : "failing"}`, { instance: inc.instance })),
          el("span", { class: e.sent ? "" : "dim" }, e.sent ? t("incidents.sent") : t("incidents.held", { why: e.why || "—" }))))
          : el("p", { class: "u-none" }, t("incidents.noAlertsSent")))));
}

async function renderIncidents() {
  const range = INC_RANGES.includes(state.incRange) ? state.incRange : "30d";
  const scopes = ["both", ...state.instances];
  const scope = scopes.includes(state.incScope) ? state.incScope : "both";
  const q = new URLSearchParams({ range, ...(scope === "both" ? {} : { instance: scope }) });
  const [list, one] = await Promise.all([api(`/api/incidents?${q}`),
    state.incident ? api(`/api/incidents/${encodeURIComponent(state.incident)}`).catch(() => null) : null]);
  if (state.view !== "incidents") return;
  if (state.incident && !one) { state.incident = null; setIncidentHash(); }  // gone from the store, or a stale link
  const rows = list.incidents || [];
  const pick = (key, v) => { state[key] = v; renderView(true); };
  const seg = (name, values, current, key, label) => el("div", { class: "seg", role: "radiogroup", "aria-label": t(label) },
    values.map((v) => el("label", { class: "seg-opt" }, el("input", { type: "radio", name, value: v,
      ...(v === current ? { checked: "" } : {}), onchange: () => pick(key, v) }),
      v === "both" ? t("incidents.both") : INC_RANGES.includes(v) ? t(`health.range.${v}`) : v)));
  const red = rows.reduce((a, r) => a + (r.duration_s || 0), 0);
  const open = rows.filter((r) => r.ongoing).length;
  const toolbar = el("div", { class: "h-toolbar" }, seg("inc-scope", scopes, scope, "incScope", "incidents.scopeLabel"),
    seg("inc-range", INC_RANGES, range, "incRange", "health.rangeLabel"),
    el("span", { class: "h-next" }, `${plural("incidents.summaryN", rows.length, { n: rows.length, range: t(`health.range.${range}`) })}`
      + ` · ${t("incidents.redTotal", { d: dur(red) })} · ${open ? t("incidents.openN", { n: open }) : t("incidents.noneOpen")}`));
  const body = rows.length ? el("div", { class: "inc-table" },
    el("div", { class: "inc-row head" }, ["inst", "started", "duration", "checks", "detail", "alerts"].map((c) =>
      el("span", {}, t(`incidents.col.${c}`))), el("span")), rows.map(incidentRow))
    : emptyState("warning-diamond", t("incidents.emptyTitle", { range: t(`health.range.${range}`) }), t("incidents.emptySub"),
      range === "30d" ? t("incidents.show90") : null, () => pick("incRange", "90d"));
  $("#incidents").replaceChildren(el("div", { class: "h inc" }, toolbar, body, one ? incidentPanel(one, Date.now()) : ""));
}

// --- the Containers view (v5.2 LUMI-351, design/v5/handoff/prototype/Containers.dc.html) ---------------------------
// The box's seven containers (prod's, dev's and the panel's own) with their last day in sparklines, and one opened with
// its four charts over 24 h or 7 d and its facts. Start / Stop / Restart go through the v2.10 route (prod typed); the
// panel's own container shows no actions. A gap in the data is drawn as a gap.
const CT_RANGES = ["24h", "7d"];

function stateTone(st) {  // a container's state → its dot
  return st === "running" ? "ok" : st === "restarting" ? "warn" : st === "unknown" || st === "missing" || !st ? "off" : "bad";
}

function lastExit(code, oom, running) {  // "137 · OOM killed"; a running container that never exited → "—"
  if (oom) return `${code ?? "?"} · ${t("incidents.oom")}`;
  return !running || code ? String(code ?? "—") : "—";
}

function sparkSvg(values, top, limitLine) {  // 80 × 20; null points are gaps; the memory one has its limit dashed on top
  const rows = (values || []).map((v) => (v == null ? { gap: true } : { v }));
  const svg = svgEl("svg", { viewBox: "0 0 80 20", width: 80, height: 20, class: "spark-svg", "aria-hidden": "true" });
  if (limitLine) svg.append(svgEl("line", { x1: 0, x2: 80, y1: 2, y2: 2, class: "limit" }));
  runPaths(rows, "v", 80, 18, Math.max(1e-9, top)).forEach((d) => svg.append(svgEl("path", { d, class: "line", transform: "translate(0,1)" })));
  return svg;
}

const perSecond = (n, step) => (n == null ? null : n / step);

function seriesRows(series) {  // the API's points → chart rows (CPU's p5 / median / p95 named; the I/O sums per second)
  const step = (series && series.step_s) || 60;
  return ((series && series.points) || []).map((p) => (p == null ? { gap: true } : {
    p5: p.cpu ? p.cpu[0] : null, median: p.cpu ? p.cpu[1] : null, p95: p.cpu ? p.cpu[2] : null, mem: p.mem,
    limit: p.limit, rx: perSecond(p.rx, step), tx: perSecond(p.tx, step), rd: perSecond(p.rd, step),
    wr: perSecond(p.wr, step) }));
}

function latest(rows, key) {  // the newest value of a key (the last point with one)
  for (let i = rows.length - 1; i >= 0; i--) if (!rows[i].gap && rows[i][key] != null) return rows[i][key];
  return null;
}

// One chart (a 96 px viewBox SVG): line a solid, line b dashed, an optional band; scaled to its own maximum.
function ctChart({ title, now, rows, a, b, band, fmt, range }) {
  const W = 300, H = 96;
  const keys = [a.key, b && b.key, band && band[1]].filter(Boolean);
  const values = rows.flatMap((r) => (r.gap ? [] : keys.map((k) => r[k]))).filter((v) => v != null);
  const max = values.length ? Math.max(...values) : 0;
  const top = Math.max(1e-9, max * 1.1);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", class: "ct-svg", role: "img",
                             "aria-label": title });
  [24, 48, 72].forEach((y) => svg.append(svgEl("line", { x1: 0, x2: W, y1: y, y2: y, class: "grid" })));
  if (band) bandPaths(rows, band[0], band[1], W, H, top).forEach((d) => svg.append(svgEl("path", { d, class: "band" })));
  if (b) runPaths(rows, b.key, W, H, top).forEach((d) => svg.append(svgEl("path", { d, class: "line-b" })));
  runPaths(rows, a.key, W, H, top).forEach((d) => svg.append(svgEl("path", { d, class: "line-a" })));
  const second = b || (band ? { label: t("containers.chart.band") } : null);
  return el("div", { class: "ct-chart" },
    el("div", { class: "ct-head" }, el("span", { class: "t" }, title), el("span", { class: "now" }, now),
      el("span", { class: "legend" }, el("span", {}, el("i", { class: "a" }), a.label),
        second ? el("span", {}, el("i", { class: "b" }), second.label) : "")),
    el("div", { class: "ct-plot" }, svg, el("span", { class: "max" }, values.length ? fmt(max) : t("containers.noData"))),
    el("div", { class: "ct-axis" }, el("span", {}, t(`health.ago.${range}`)), el("span", {}, t(`containers.mid.${range}`)),
      el("span", {}, t("health.now"))));
}

function ctCharts(series, range) {
  const rows = seriesRows(series);
  const rateText = (v) => (v == null ? "—" : `${bytes(v)}/s`);
  const pct = (v) => (v == null ? "—" : `${v.toFixed(1)} %`);
  return el("div", { class: "ct-charts" },
    ctChart({ title: t("containers.chart.cpu"), rows, range, fmt: pct, a: { key: "median", label: t("containers.chart.median") },
              band: ["p5", "p95"], now: t("containers.chart.cpuNow", { now: pct(latest(rows, "median")), p95: pct(latest(rows, "p95")) }) }),
    ctChart({ title: t("containers.chart.memory"), rows, range, fmt: bytes, a: { key: "mem", label: t("containers.chart.used") },
              b: { key: "limit", label: t("containers.chart.limit") },
              now: `${bytes(latest(rows, "mem"))} / ${bytes(latest(rows, "limit"))}` }),
    ctChart({ title: t("containers.chart.network"), rows, range, fmt: rateText, a: { key: "rx", label: "rx" },
              b: { key: "tx", label: "tx" },
              now: t("containers.chart.netNow", { rx: rateText(latest(rows, "rx")), tx: rateText(latest(rows, "tx")) }) }),
    ctChart({ title: t("containers.chart.disk"), rows, range, fmt: rateText, a: { key: "wr", label: t("containers.chart.write") },
              b: { key: "rd", label: t("containers.chart.read") },
              now: t("containers.chart.diskNow", { rd: rateText(latest(rows, "rd")), wr: rateText(latest(rows, "wr")) }) }));
}

function containerRow(group, c) {
  const key = `${group}/${c.service}`;
  const sp = c.spark || {};
  const cpuTop = Math.max(1, ...(sp.cpu || []).filter((v) => v != null));
  const memTop = sp.limit || Math.max(1, ...(sp.mem || []).filter((v) => v != null));
  return el("button", { class: `ct-row ${state.container === key ? "sel" : ""}`.trim(), type: "button",
                        onclick: () => openContainer(state.container === key ? null : key) },
    el("span", { class: "name", title: c.name || "" }, c.name || c.service),
    el("span", { class: "st" }, el("span", { class: `dot ${stateTone(c.state)}` }), c.state || "unknown"),
    el("span", { class: c.health === "unhealthy" ? "bad" : "" }, c.health || "—"),
    el("span", { class: "mono" }, dur(c.uptime_s)),
    el("span", { class: `mono ${c.restarts ? "warn" : ""}`.trim() }, String(c.restarts ?? "—")),
    el("span", { class: `mono ${c.oom ? "bad" : "dim"}`.trim() }, lastExit(c.exit_code, c.oom, c.state === "running")),
    el("span", { class: "chip" }, c.image || "—"),
    el("span", { class: "spark" }, sparkSvg(sp.cpu, cpuTop, false),
      el("span", { class: "mono" }, c.cpu == null ? "—" : `${c.cpu.toFixed(1)} %`)),
    el("span", { class: "spark" }, sparkSvg(sp.mem, memTop, true),
      el("span", { class: "mono" }, `${bytes(c.mem)} / ${bytes(c.limit)}`)),
    icon("arrow-right", 13));
}

function openContainer(key) {
  state.container = key;
  renderView(false);
}

function containerPanel(one, row, range) {
  const f = one.facts || {};
  const group = one.group, service = one.service;
  const running = f.state === "running";
  const tag = group === "prod" ? "prod" : group === "dev" ? "" : "box";
  const after = () => { if (state.view === "containers") renderView(false); };
  const action = (name, ic, extra = {}) => el("button", { class: `btn btn-secondary ${group === "prod" ? "prod" : ""}`.trim(),
    type: "button", ...extra, onclick: () => act(group, service, name).then(after) }, icon(ic, 14), t(`containers.${name}`));
  const facts = [["image", f.image || "—"], ["created", f.created ? localStamp(f.created) : "—"],
    ["policy", f.restart_policy || "—"], ["restarts", String(f.restart_count ?? "—")],
    ["lastExit", lastExit(f.exit_code, f.oom_killed, running)], ["oomKills", String(f.oom_kills_30d ?? "—")],
    ["limit", bytes(row && row.limit)], ["ports", (f.ports || []).join(", ") || "—"]];
  return el("section", { class: `ct-open ${group === "prod" ? "prod" : ""}`.trim() },
    el("div", { class: "ct-top" },
      el("span", { class: `inst-tag ${tag}`.trim() }, group),
      el("h2", {}, f.name || `${group}-${service}`),
      el("span", { class: "st" }, el("span", { class: `dot ${stateTone(f.state)}` }),
        [f.state || "unknown", f.health, f.uptime_s != null ? t("overview.upFor", { d: dur(f.uptime_s) }) : ""]
          .filter(Boolean).join(" · ")),
      el("div", { class: "ct-acts" },
        el("div", { class: "seg", role: "radiogroup", "aria-label": t("health.rangeLabel") }, CT_RANGES.map((r) =>
          el("label", { class: "seg-opt" }, el("input", { type: "radio", name: "ct-range", value: r,
            ...(r === range ? { checked: "" } : {}), onchange: () => { state.ctRange = r; renderView(false); } }),
            t(`health.range.${r}`)))),
        one.actions ? [action("start", "play", running ? { disabled: "" } : {}), action("stop", "stop"),
                       action("restart", "arrow-clockwise")] : el("span", { class: "dim" }, t("containers.noActions")))),
    ctCharts(one.series, range),
    el("div", { class: "ct-facts" }, facts.map(([k, v]) => el("div", {}, el("span", { class: "k" }, t(`containers.facts.${k}`)),
      el("span", { class: "v" }, v)))));
}

async function renderContainers() {
  const range = CT_RANGES.includes(state.ctRange) ? state.ctRange : "24h";
  const path = state.container ? state.container.split("/").map(encodeURIComponent).join("/") : null;
  const [list, one] = await Promise.all([api("/api/containers"),
    path ? api(`/api/containers/${path}?range=${range}`).catch(() => null) : null]);
  if (state.view !== "containers") return;
  if (state.container && !one) state.container = null;  // gone, or a stale choice
  const groups = list.groups || [];
  const row = one ? ((groups.find((g) => g.group === one.group) || {}).containers || []).find((c) => c.service === one.service) : null;
  const sub = (g) => {
    if (g.group === PANEL_GROUP) return t("containers.panelSelf");
    const cs = g.containers || [];
    return t("containers.groupSub", { running: cs.filter((c) => c.state === "running").length, total: cs.length,
                                      version: state.versions[g.group] || "—" });
  };
  $("#services").replaceChildren(el("div", { class: "h ct" },
    el("div", { class: "ct-scroll" }, el("div", { class: "ct-table" },
      el("div", { class: "ct-row head" }, ["container", "state", "health", "uptime", "restarts", "lastExit", "image", "cpu",
                                           "memory"].map((c) => el("span", {}, t(`containers.col.${c}`))), el("span")),
      groups.map((g) => [el("div", { class: "ct-group" },
        el("span", { class: `inst-tag ${g.group === "prod" ? "prod" : g.group === PANEL_GROUP ? "box" : ""}`.trim() }, g.group),
        el("span", { class: "sub" }, sub(g))), (g.containers || []).map((c) => containerRow(g.group, c))]))),
    one ? containerPanel(one, row, range) : "", actionLine()));
}

// The last action's outcome survives every re-render (code review #1: it was wiped after 1.5 s, and a refused prod
// restart looked done).
function actionLine() {
  const a = state.lastAction;
  return el("p", { id: "act-result", class: a && a.error ? "error" : "muted" },
            a ? `${a.at} — ${a.text}` : "");
}

function setAction(text, error = false) {
  state.lastAction = { text, error, at: new Date().toTimeString().slice(0, 8) };
  const line = $("#act-result");
  if (line) line.replaceWith(actionLine());
}

async function act(name, service, action) {
  const verb = t(`containers.${action}`);
  const what = t("actions.service", { action: verb, instance: name, service });
  const confirm = await askConfirm(name, t("containers.actTitle", { action: verb, service }),
                                   { body: t("containers.actBodyProd", { action: verb, service }), action: verb });
  if (confirm === null) { setAction(t("actions.cancelled", { what }), true); return; }
  setAction(t("actions.running", { what }));
  try {
    const r = await api(`/api/services/${name}/${service}/${action}`, { method: "POST",
                                                                         body: JSON.stringify({ confirm }) });
    setAction(t("actions.serviceDone", { what, result: r.result }));
    showToast(t("actions.serviceDone", { what, result: r.result }));
  } catch (e) { setAction(t("actions.refused", { what, error: e.message }), true); }
}

// --- v5.1 LUMI-345: the Usage and Tools views (both instances of the agent, summed) ----------------------------------
const PROVIDERS = ["anthropic", "google", "elevenlabs", "deepgram", "openai", "deepseek", "minimax", "other"];
const RANGES = ["7d", "30d", "90d", "month"];

// A round axis maximum and its step for a money axis (gridlines every step).
function niceScale(max) {
  const steps = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500];
  const step = steps.find((s) => max / s <= 5) || 1000;
  return { step, top: Math.max(step, Math.ceil(max / step) * step) };
}

// The geometry of the stacked bars (pure): one column per day, its providers' segments bottom-up; a gap day and a
// forecast day are marked, not drawn as data.
function stackedBars(days, providers, width, height, top) {
  const slot = width / Math.max(1, days.length);
  return days.map((d, i) => {
    const x = i * slot + slot * 0.14, w = slot * 0.72;
    if (d.future) return { day: d.day, x, w, future: true, h: Math.round((d.forecast || 0) / top * height) };
    if (d.gap) return { day: d.day, x, w, gap: true, segments: [] };
    let y = height;
    const segments = providers.filter((p) => (d.providers || {})[p] > 0).map((p) => {
      const h = d.providers[p] / top * height;
      y -= h;
      return { provider: p, y, h, cost: d.providers[p] };
    });
    return { day: d.day, x, w, segments, total: d.total };
  });
}

// The line and the band of a series with gaps (pure): one path per run of days with data, so a gap stays a gap.
function runPaths(points, key, width, height, top) {
  const slot = width / Math.max(1, points.length);
  const runs = [];
  let cur = [];
  points.forEach((p, i) => {
    if (p.gap || p[key] == null) { if (cur.length) runs.push(cur); cur = []; return; }
    cur.push([i * slot + slot / 2, height - Math.min(1, p[key] / top) * height]);
  });
  if (cur.length) runs.push(cur);
  return runs.map((run) => run.map(([x, y], j) => `${j ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join(" "));
}

function bandPaths(points, lo, hi, width, height, top) {
  const slot = width / Math.max(1, points.length);
  const runs = [];
  let cur = [];
  points.forEach((p, i) => {
    if (p.gap || p[lo] == null || p[hi] == null) { if (cur.length) runs.push(cur); cur = []; return; }
    cur.push([i * slot + slot / 2, height - Math.min(1, p[lo] / top) * height, height - Math.min(1, p[hi] / top) * height]);
  });
  if (cur.length) runs.push(cur);
  return runs.map((run) => {
    const up = run.map(([x, , yh], j) => `${j ? "L" : "M"}${x.toFixed(1)} ${yh.toFixed(1)}`).join(" ");
    const down = run.slice().reverse().map(([x, yl]) => `L${x.toFixed(1)} ${yl.toFixed(1)}`).join(" ");
    return `${up} ${down} Z`;
  });
}

function svgEl(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) node.setAttribute(k, v);
  for (const c of children) if (c) node.append(c);
  return node;
}

function svgTitle(text) { const n = document.createElementNS(SVG_NS, "title"); n.textContent = text; return n; }

function rangeSeg(group, current, onPick, monthLabel) {
  return el("div", { class: "seg", role: "radiogroup", "aria-label": t("usage.rangeLabel") }, RANGES.map((r) => el("label", { class: "seg-opt" },
    el("input", { type: "radio", name: `range-${group}`, value: r, ...(r === current ? { checked: "" } : {}),
                  onchange: () => onPick(r) }),
    r === "month" ? (monthLabel || t("usage.rangeMonth")) : t(`usage.range${r}`))));
}

function costChart(u) {
  const W = 720, H = 150, AX = 44;
  const days = u.per_day || [];
  const max = Math.max(0.0001, ...days.map((d) => d.future ? d.forecast || 0 : d.total || 0));
  const { step, top } = niceScale(max);
  const providers = PROVIDERS.filter((p) => (u.providers || []).some((x) => x.provider === p));
  const svg = svgEl("svg", { viewBox: `0 0 ${W + AX} ${H + 24}`, class: "u-chart", preserveAspectRatio: "none",
                             role: "img", "aria-label": t("usage.costPerDay") });
  for (let v = 0; v <= top + 1e-9; v += step) {
    const y = H - v / top * H;
    svg.append(svgEl("line", { x1: AX, x2: AX + W, y1: y, y2: y, class: "grid" }),
      svgEl("text", { x: AX - 6, y: y + 4, "text-anchor": "end", class: "axis" }, document.createTextNode(usd(v))));
  }
  const g = svgEl("g", { transform: `translate(${AX},0)` });
  const every = Math.max(1, Math.ceil(days.length / 10));
  stackedBars(days, providers, W, H, top).forEach((b, i) => {
    if (b.future) g.append(svgEl("rect", { x: b.x, y: H - b.h, width: b.w, height: Math.max(1, b.h), class: "forecast" },
      svgTitle(`${b.day}: ${t("usage.forecastDay", { value: usd(days[i].forecast) })}`)));
    else if (b.gap) g.append(svgEl("rect", { x: b.x, y: H - 3, width: b.w, height: 3, class: "gap" },
      svgTitle(`${b.day}: ${t("usage.noData")}`)));
    else b.segments.forEach((s) => g.append(svgEl("rect", { x: b.x, y: s.y, width: b.w, height: Math.max(0.5, s.h),
      class: `prov prov-${s.provider}` }, svgTitle(`${b.day} · ${s.provider}: ${usd(s.cost)}`))));
    if (i % every === 0 || i === days.length - 1) g.append(svgEl("text", { x: b.x + b.w / 2, y: H + 16,
      "text-anchor": "middle", class: "axis" }, document.createTextNode(b.day.slice(5))));
  });
  svg.append(g);
  const keyed = Object.fromEntries((u.providers || []).map((p) => [p.provider, p.keyed]));
  const legend = el("div", { class: "u-legend" }, providers.map((p) => el("span", {},
    el("i", { class: `prov-${p} ${keyed[p] === false ? "nokey" : ""}`.trim() }), p)),
    days.some((d) => d.future) ? el("span", {}, el("i", { class: "forecast" }), t("usage.forecast")) : "");
  return el("div", { class: "u-card u-wide" }, el("div", { class: "u-head" }, el("h3", {}, t("usage.costPerDay")),
    legend), svg);
}

function barList(title, rows, { money = true } = {}) {
  const max = Math.max(0.0001, ...rows.map((r) => r.cost));
  return el("div", { class: "u-card" }, el("h3", {}, title),
    rows.length ? el("div", { class: "u-bars" }, rows.slice(0, 8).map((r) => el("div", { class: "u-bar" },
      el("span", { class: "k", title: r.key }, r.key),
      el("span", { class: "v" }, r.unpriced && !r.cost ? t("usage.notPriced") : money ? usd(r.cost) : String(r.calls)),
      el("span", { class: "p" }, `${Math.round(r.share * 100)} %`),
      el("span", { class: "track" }, el("span", { style: `width:${Math.round(r.cost / max * 100)}%` })))))
      : el("p", { class: "u-none" }, t("usage.noData")));
}

function cacheCard(c) {
  const ratio = c.ratio || 0, R = 38, C = 2 * Math.PI * R;
  const svg = svgEl("svg", { viewBox: "0 0 96 96", class: "u-donut", role: "img",
                             "aria-label": t("usage.cacheHit", { pct: Math.round(ratio * 100) }) },
    svgEl("circle", { cx: 48, cy: 48, r: R, class: "track" }),
    svgEl("circle", { cx: 48, cy: 48, r: R, class: "fill", "stroke-dasharray": `${(ratio * C).toFixed(1)} ${C.toFixed(1)}`,
                      transform: "rotate(-90 48 48)" }));
  return el("div", { class: "u-card" }, el("h3", {}, t("usage.cache")), el("div", { class: "u-cache" }, svg,
    el("div", {}, el("div", { class: "big" }, c.ratio == null ? "—" : `${Math.round(ratio * 100)} %`),
      el("div", { class: "small" }, t("usage.cacheHitSub")),
      el("div", { class: "small" }, t("usage.savedRange", { value: usd(c.saved) })))));
}

function latencyCard(u) {
  const W = 360, H = 110;
  const pts = u.latency || [];
  const max = Math.max(1, ...pts.filter((p) => !p.gap).map((p) => p.p95 || p.median || 0));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "u-chart", preserveAspectRatio: "none", role: "img",
                             "aria-label": t("usage.latency") });
  bandPaths(pts, "p25", "p95", W, H, max).forEach((d) => svg.append(svgEl("path", { d, class: "band" })));
  runPaths(pts, "median", W, H, max).forEach((d) => svg.append(svgEl("path", { d, class: "line" })));
  const slot = W / Math.max(1, pts.length);
  pts.forEach((p, i) => { if (p.gap) svg.append(svgEl("rect", { x: i * slot, y: 0, width: slot, height: H, class: "nodata" },
    svgTitle(`${p.day}: ${t("usage.noData")}`))); });
  const s = u.latency_split || {};
  const sum = (s.pre || 0) + (s.model || 0) + (s.post || 0) || 1;
  return el("div", { class: "u-card" }, el("div", { class: "u-head" }, el("h3", {}, t("usage.latency")),
    el("span", { class: "small" }, t("usage.latencySub", { max: ms(max) }))), svg,
    el("div", { class: "u-split" }, ["pre", "model", "post"].map((k) => el("span", { class: k,
      style: `flex:${Math.max(0.02, (s[k] || 0) / sum)}` }, `${t(`usage.split.${k}`)} ${ms(s[k])}`))));
}

function slowestCard(rows) {
  return el("div", { class: "u-card" }, el("h3", {}, t("usage.slowest")),
    rows.length ? el("div", { class: "u-rows" }, rows.map((r) => el("div", { class: "u-row" },
      el("span", { class: "mono" }, String(r.ts || "").slice(5, 16).replace("T", " ")),
      el("span", { class: `inst-tag ${r.instance === "prod" ? "prod" : ""}`.trim() }, r.instance),
      el("span", { class: "mono" }, r.model || "?"), el("span", { class: "mono dim" }, r.origin || "—"),
      el("span", { class: "mono" }, ms(r.latency_ms)))))
      : el("p", { class: "u-none" }, t("usage.noData")));
}

async function downloadCsv(range) {
  const resp = await fetch(`/api/agents/${state.agent}/usage.csv?range=${range}`,
                           { headers: { Authorization: `Bearer ${state.token}` } });
  if (!resp.ok) { showToast(t("usage.csvFailed")); return; }
  const url = URL.createObjectURL(await resp.blob());
  const a = el("a", { href: url, download: `${state.agent}-usage-${range}.csv` });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function renderUsage() {
  const range = state.usageRange;
  const u = await api(`/api/agents/${state.agent}/usage?range=${range}`);
  if (state.view !== "usage") return;
  const pick = (r) => { state.usageRange = r; renderView(true); };
  const m = u.month;
  const split = Object.entries(m.by_instance || {}).map(([n, v]) => `${n} ${usd(v)}`).join(" · ");
  const kpi = (k, v, sub) => el("div", { class: "u-kpi" }, el("span", { class: "k" }, k), el("span", { class: "v" }, v),
    el("span", { class: "s" }, sub || ""));
  const toolbar = el("div", { class: "u-toolbar" }, rangeSeg("usage", range, pick, m.label),
    el("span", { class: "u-note" }, t("usage.pricingNote", { agent: agentName(), instances: u.instances.join(" + ") })),
    el("button", { class: "btn btn-secondary", type: "button", onclick: () => downloadCsv(range) },
      icon("file-csv", 14), t("usage.csv")));
  if (!u.calls) {
    $("#usage").replaceChildren(el("div", { class: "u" }, toolbar,
      emptyState("chart-bar", t("usage.emptyTitle"), t("usage.emptySub"))));
    return;
  }
  $("#usage").replaceChildren(el("div", { class: "u" }, toolbar,
    el("div", { class: "u-kpis" },
      kpi(t("usage.kpi.toDate"), usd(m.to_date), split),
      kpi(t("usage.kpi.forecast"), `≈ ${usd(m.forecast)}`, t("usage.kpi.forecastSub", { month: m.label })),
      kpi(m.previous_label, usd(m.previous), t("usage.kpi.previousSub")),
      kpi(t("usage.kpi.turns"), (u.turns || 0).toLocaleString("en-US"), t("usage.kpi.turnsSub")),
      kpi(t("usage.kpi.perTurn"), u.per_turn == null ? "—" : `≈ ${usd(u.per_turn)}`,
        u.unpriced ? t("usage.kpi.unpriced", { n: u.unpriced }) : t("usage.kpi.perTurnSub"))),
    costChart(u),
    el("div", { class: "u-grid" },
      barList(t("usage.by.model"), u.by_model), barList(t("usage.by.kind"), u.by_kind),
      barList(t("usage.by.origin"), u.by_origin), barList(t("usage.by.channel"), u.by_channel)),
    el("div", { class: "u-grid" }, cacheCard(u.cache), latencyCard(u), slowestCard(u.slowest || []))));
}

function rateTone(rate, failed) { return !failed ? "" : rate > 0.05 ? "bad" : "warn"; }

function toolDays(tool) {
  const W = 720, H = 110;
  const days = tool.per_day || [];
  const max = Math.max(1, ...days.map((d) => d.ok + d.failed));
  const slot = W / Math.max(1, days.length);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H + 20}`, class: "u-chart", preserveAspectRatio: "none", role: "img",
                             "aria-label": t("tools.perDay") });
  const every = Math.max(1, Math.ceil(days.length / 10));
  days.forEach((d, i) => {
    const x = i * slot + slot * 0.14, w = slot * 0.72;
    const ok = d.ok / max * H, bad = d.failed / max * H;
    if (d.gap) svg.append(svgEl("rect", { x, y: H - 3, width: w, height: 3, class: "gap" }, svgTitle(`${d.day}: ${t("usage.noData")}`)));
    if (ok) svg.append(svgEl("rect", { x, y: H - ok, width: w, height: ok, class: "ok" }, svgTitle(`${d.day}: ${d.ok}`)));
    if (bad) svg.append(svgEl("rect", { x, y: H - ok - bad, width: w, height: bad, class: "failed" },
      svgTitle(`${d.day}: ${t("tools.failedN", { n: d.failed })}`)));
    if (i % every === 0 || i === days.length - 1) svg.append(svgEl("text", { x: x + w / 2, y: H + 15,
      "text-anchor": "middle", class: "axis" }, document.createTextNode(d.day.slice(5))));
  });
  return svg;
}

function callRows(rows) {
  return rows.length ? el("div", { class: "u-rows" }, rows.map((r) => el("div", { class: `u-row ${r.outcome === "ok" ? "" : "bad"}`.trim() },
    el("span", { class: "mono" }, String(r.ts || "").slice(5, 16).replace("T", " ")),
    el("span", { class: `inst-tag ${r.instance === "prod" ? "prod" : ""}`.trim() }, r.instance),
    el("span", { class: "mono" }, r.outcome || "?"), el("span", { class: "mono dim", title: r.input || "" }, r.input || ""),
    el("span", { class: "mono" }, ms(r.ms))))) : el("p", { class: "u-none" }, t("usage.noData"));
}

async function renderTools() {
  const range = state.toolsRange;
  const q = state.tool ? `&tool=${encodeURIComponent(state.tool)}` : "";
  const data = await api(`/api/agents/${state.agent}/tools?range=${range}${q}`);
  if (state.view !== "tools") return;
  const pick = (r) => { state.toolsRange = r; renderView(true); };
  const select = (name) => { state.tool = state.tool === name ? null : name; renderView(false); };
  const toolbar = el("div", { class: "u-toolbar" }, rangeSeg("tools", range, pick),
    el("span", { class: "u-note" }, t("tools.note", { agent: agentName(), instances: data.instances.join(" + ") })));
  if (!data.tools.length) {
    $("#tools").replaceChildren(el("div", { class: "u" }, toolbar,
      emptyState("wrench", t("tools.emptyTitle"), t("tools.emptySub"))));
    return;
  }
  const cols = ["tool", "calls", "failed", "rate", "median", "p95", "lastError", "usedBy"];
  const table = el("div", { class: "u-table-wrap" }, el("div", { class: "u-table" },
    el("div", { class: "u-tr head" }, cols.map((c) => el("span", {}, t(`tools.col.${c}`)))),
    data.tools.map((r) => el("button", { type: "button", class: `u-tr ${state.tool === r.tool ? "sel" : ""}`.trim(),
                                        onclick: () => select(r.tool) },
      el("span", { class: "mono" }, r.tool), el("span", { class: "mono" }, String(r.calls)),
      el("span", { class: `mono ${r.failed ? "bad" : ""}`.trim() }, String(r.failed)),
      el("span", { class: `mono ${rateTone(r.rate, r.failed)}`.trim() }, `${(r.rate * 100).toFixed(1)} %`),
      el("span", { class: "mono" }, ms(r.median_ms)), el("span", { class: "mono" }, ms(r.p95_ms)),
      el("span", { class: `mono ${r.last_error ? "bad" : "dim"}`.trim() }, r.last_error
        ? `${r.last_error.outcome} · ${String(r.last_error.ts || "").slice(5, 16).replace("T", " ")}` : t("tools.noError")),
      el("span", { class: "chips" }, r.used_by.slice(0, 4).map((o) => el("span", { class: "chip" }, o)))))));
  const detail = data.tool ? el("div", { class: "u-grid" },
    el("div", { class: "u-card u-wide" }, el("div", { class: "u-head" }, el("h3", {}, t("tools.perDayOf", { tool: data.tool.name })),
      el("span", { class: "u-legend" }, el("span", {}, el("i", { class: "ok" }), t("tools.ok")),
        el("span", {}, el("i", { class: "failed" }), t("tools.failed")))), toolDays(data.tool)),
    el("div", { class: "u-card" }, el("h3", {}, t("tools.slowest")), callRows(data.tool.slowest)),
    el("div", { class: "u-card" }, el("h3", {}, t("tools.failedCalls")), callRows(data.tool.failed)))
    : el("p", { class: "u-hint" }, t("tools.pickHint"));
  $("#tools").replaceChildren(el("div", { class: "u" }, toolbar, table, detail));
}

// --- the Logs view (v5.3 LUMI-355, design/v5/handoff/prototype/Logs.dc.html) ----------------------------------------
// Every log on the box in one list: the sources chosen by chip (each instance's five, the box's two), merged by time
// and filtered on the server (/api/logs, LUMI-352); the matches with their ±2 lines and the hidden runs folded, each
// fold opened on a click; the tracebacks folded; each line's link. The live tail (/api/logs/stream) is read with fetch
// and a stream reader, so the token stays in a header; scrolling up pauses it and counts what waits. The filters live
// in the hash; the stream is closed when the view is left and on sign-out (stopFollow, the v5.2 rule for timers).
const LOG_RANGES = ["1h", "6h", "24h", "custom"];
// A level is a floor: DEBUG shows every line, WARN (WARNING) the warnings and the errors.
const LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"];
const LOG_TONE = { DEBUG: "debug", INFO: "info", WARNING: "warn", ERROR: "bad", CRITICAL: "bad" };
// An instance's five sources (admin/logs.py INSTANCE_SOURCES); the rail opens the design's three files.
const LOG_INSTANCE_SOURCES = ["lumi", "mood", "tg-in", "tg-out", "ctr"];
const LOG_FIRST_SOURCES = ["lumi", "mood", "tg-in"];
// The most lines the list keeps while it follows (the API's own cap on one answer).
const LOG_KEEP = 2000;
// A row → its node, so a traceback opened or continued redraws one line, and the moment a link opens is scrolled to.
const LOG_NODE = new WeakMap();
const logv = {
  src: null, range: "1h", from: "", to: "", level: "DEBUG", logger: "", q: "", re: false, at: "",
  sources: null, data: null, refusal: "", seq: 0, ui: null,
  stream: null, retry: null, streamNote: "", paused: false, manual: false, held: [], heldN: 0, edge: null,
};

function logDefaults(instance, names = LOG_FIRST_SOURCES) {  // a fresh explorer on one instance's sources
  return { src: names.map((n) => `${instance}-${n}`), range: "1h", from: "", to: "", level: "DEBUG", logger: "", q: "",
           re: false, at: "" };
}

// The filters → the hash's query ("?src=prod-lumi,dev-lumi&q=timeout&re=1"); a default is left out, so a line's link is
// "?src=prod-lumi&at=<time>". A comma and a colon stay readable; the "+" of a time's offset is encoded.
function logQuery(f) {
  const enc = (v) => encodeURIComponent(v).replace(/%2C/g, ",").replace(/%3A/g, ":");
  const parts = [];
  if (f.src && f.src.length) parts.push(`src=${enc(f.src.join(","))}`);
  if (f.range && f.range !== "1h") parts.push(`range=${f.range}`);
  if (f.range === "custom" && f.from) parts.push(`from=${enc(f.from)}`);
  if (f.range === "custom" && f.to) parts.push(`to=${enc(f.to)}`);
  if (f.level && f.level !== "DEBUG") parts.push(`level=${f.level}`);
  if (f.logger) parts.push(`logger=${enc(f.logger)}`);
  if (f.q) parts.push(`q=${enc(f.q)}`);
  if (f.re) parts.push("re=1");
  if (f.at) parts.push(`at=${enc(f.at)}`);
  return parts.length ? `?${parts.join("&")}` : "";
}

// The hash's query → the filters; a missing or unknown value → its default (src: null = none chosen yet).
function logFilters(hash) {
  const p = new URLSearchParams(String(hash || "").split("?").slice(1).join("?"));
  const src = p.get("src"), from = p.get("from") || "", to = p.get("to") || "";
  const range = LOG_RANGES.includes(p.get("range")) ? p.get("range") : from || to ? "custom" : "1h";
  const level = (p.get("level") || "").toUpperCase();
  return { src: src === null ? null : src.split(",").map((s) => s.trim()).filter(Boolean), range,
           from: range === "custom" ? from : "", to: range === "custom" ? to : "",
           level: level === "WARN" ? "WARNING" : LOG_LEVELS.includes(level) ? level : "DEBUG",
           logger: p.get("logger") || "", q: p.get("q") || "", re: ["1", "true"].includes(p.get("re")),
           at: p.get("at") || "" };
}

function logParams(f, stream = false) {  // the filters → the API's query (the stream's: no range, no moment)
  const p = new URLSearchParams({ src: (f.src || []).join(",") });
  if (!stream && f.at) p.set("at", f.at);
  else if (!stream) {
    p.set("range", f.range);
    if (f.range === "custom" && f.from) p.set("from", f.from);
    if (f.range === "custom" && f.to) p.set("to", f.to);
  }
  if (f.level && f.level !== "DEBUG") p.set("level", f.level);
  if (f.logger) p.set("logger", f.logger);
  if (f.q) p.set("q", f.q);
  if (f.q && f.re) p.set("regex", "true");
  if (stream && f.edge) p.set("after", f.edge.ts);  // the stream begins at the newest second the page holds (#16)
  return p.toString();
}

// The live tail runs on the newest lines only: a named range, no moment, a source chosen, no refusal.
function following(f = logv) { return !f.at && f.range !== "custom" && !!(f.src && f.src.length) && !f.refusal; }

function isoLocal(ms) {  // a moment as an ISO time in the browser's zone with its offset ("2026-11-19T21:47:08+02:00")
  const d = new Date(ms), off = -d.getTimezoneOffset(), a = Math.abs(off);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${clock(d)}`
    + `${off < 0 ? "-" : "+"}${pad2(Math.floor(a / 60))}:${pad2(a % 60)}`;
}

function inputTime(iso) {  // an ISO time → a datetime-local field's value (local, to the minute); none → ""
  const ms = Date.parse(iso || "");
  return Number.isNaN(ms) ? "" : isoLocal(ms).slice(0, 16);
}

// "Logs around" an incident: its instance's five sources from five minutes before its start to five after its end (an
// ongoing one: until now).
function incidentLogs(inc) {
  const pad = 5 * 60000;
  return { ...logDefaults(inc.instance, LOG_INSTANCE_SOURCES), range: "custom",
           from: isoLocal(Date.parse(inc.start) - pad), to: inc.end ? isoLocal(Date.parse(inc.end) + pad) : "" };
}

function openLogs(f) {  // the explorer opened on these filters
  Object.assign(logv, f);
  if (state.view === "logs") { setLogsHash(); renderView(true); } else go("logs");
}

function setLogsHash() {
  if (state.view !== "logs") return;
  try { history.replaceState(null, "", hashFor("logs", "server", state.agent) + logQuery(logv)); } catch (e) { /* a convenience */ }
}

function logLink(r) { return hashFor("logs", "server", "") + logQuery({ src: [r.src], at: r.ts }); }

// One stream's text so far → the rows of its whole events and the unfinished rest. A comment (": following N sources",
// ": beat") carries no rows; a broken event is skipped.
function sseSplit(buf) {
  const parts = buf.split("\n\n");
  const rest = parts.pop();
  const rows = [];
  for (const ev of parts) {
    const data = ev.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trimStart()).join("\n");
    if (!data) continue;
    try { rows.push(...(JSON.parse(data).rows || [])); } catch (e) { /* skipped */ }
  }
  return { rows, rest };
}

function logDay(iso) {  // "Friday · 2026-11-20" — the browser's local day
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "");
  return `${d.toLocaleDateString("en-US", { weekday: "long" })} · ${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

// A message cut into plain and matched pieces (the text, or the regex, case ignored); a pattern JS can't read: unmarked.
function markParts(text, q, re) {
  const s = String(text ?? "");
  if (!q) return [{ t: s, hit: false }];
  let rx;
  try { rx = new RegExp(re ? q : q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"); } catch (e) { return [{ t: s, hit: false }]; }
  const out = [];
  let last = 0, m;
  while ((m = rx.exec(s)) && out.length < 200) {
    if (!m[0]) { rx.lastIndex += 1; continue; }
    if (m.index > last) out.push({ t: s.slice(last, m.index), hit: false });
    out.push({ t: m[0], hit: true });
    last = m.index + m[0].length;
  }
  if (last < s.length || !out.length) out.push({ t: s.slice(last), hit: false });
  return out;
}

function logSrcLabel(r) {  // "prod/lumi"; a container line by its service ("dev/server"); the box's ("box/deploy")
  const [group, ...rest] = String(r.src || "").split("-");
  return `${group}/${r.service || rest.join("-")}`;
}

function tracebackOpen(r) { return r.open ?? !!(r.match || r.at); }  // a match's and the moment's open by default

function logLine(r, f) {
  const tb = r.traceback || [];
  const open = tb.length > 0 && tracebackOpen(r);
  const tone = LOG_TONE[r.level] || "";
  const node = el("div", { class: `log-entry${r.match ? " hit" : ""}${r.at ? " at" : ""}${tone === "bad" ? " err" : ""}` },
    el("div", { class: "log-line" },
      el("button", { class: "log-link", type: "button", title: t("logs.copyLink"), "aria-label": t("logs.copyLink"),
                     onclick: () => copyLogLink(r) }, icon("link-simple", 13)),
      el("span", { class: "log-t", title: r.ts }, clock(new Date(r.ts))),
      el("span", { class: `log-mark ${tone}`.trim() }),
      el("span", { class: `log-lvl ${tone}`.trim() }, r.level === "WARNING" ? "WARN" : r.level || ""),
      el("span", { class: "log-src", title: r.src }, logSrcLabel(r)),
      el("span", { class: "log-lg", title: r.logger || "" }, r.logger || ""),
      el("span", { class: "log-msg" },
        markParts(r.message, r.match ? f.q : "", f.re).map((p) => (p.hit ? el("mark", {}, p.t) : p.t)),
        tb.length ? el("button", { class: "log-tb-btn", type: "button", "aria-expanded": String(open),
                                   onclick: () => toggleTraceback(r) },
          icon(open ? "caret-down" : "caret-right", 11), plural("logs.traceback", tb.length, { n: tb.length })) : "")),
    open ? el("div", { class: "log-tb" }, tb.join("\n")) : "");
  LOG_NODE.set(r, node);
  return node;
}

function logDaySep(text) { return el("div", { class: "log-day" }, text, el("span", { class: "rule" })); }

function logGap(g) {
  return el("button", { class: "log-gap", type: "button", title: t("logs.showHidden"), onclick: () => openGap(g) },
    icon("dots-three", 14), plural("logs.linesHidden", g.gap, { n: g.gap }), el("span", { class: "rule" }));
}

function logListNodes(rows, f) {  // the rows → the list: a date line where the day turns, the lines, the folds
  const out = [];
  let day = null;
  for (const r of rows) {
    if ("gap" in r) { out.push(logGap(r)); continue; }
    const d = logDay(r.ts);
    if (d !== day) { out.push(logDaySep(d)); day = d; }
    out.push(logLine(r, f));
  }
  return out;
}

function logCountText(data, f) {  // "12 matches · ±2 lines", "340 lines", "101 lines around 08:30:29"; "· more …" when cut
  const n = data.rows.filter((r) => !("gap" in r)).length;
  const base = f.at ? plural("logs.around", n, { n, time: clock(new Date(data.at || f.at)) })
    : f.q ? plural("logs.matches", data.matches, { n: data.matches }) : plural("logs.lines", n, { n });
  return data.more ? `${base} · ${t("logs.more")}` : base;
}

// A fold opened: the answer's lines between the fold's two neighbours take its place (a cut answer keeps the rest
// folded above them).
function spliceGap(rows, gap, before, after, answer) {
  const key = (r) => `${r.ts}|${r.src}|${r.logger}|${r.message}`;
  const got = (answer.rows || []).filter((r) => !("gap" in r));
  const lo = before ? got.findIndex((r) => key(r) === key(before)) + 1 : 0;
  let hi = after ? got.findIndex((r, j) => j >= lo && key(r) === key(after)) : got.length;
  if (hi < 0) hi = got.length;
  const lines = got.slice(lo, hi).map((r) => ({ ...r, match: false, at: false }));
  const rest = gap.gap - lines.length;
  const i = rows.indexOf(gap);
  if (i < 0) return rows;  // opened already (a second click's answer): nothing to put in (code review #15)
  return [...rows.slice(0, i), ...(answer.more && rest > 0 ? [{ gap: rest }] : []), ...lines, ...rows.slice(i + 1)];
}

function lineNear(rows, i, step) {  // the nearest line before (-1) or after (1) the row at i
  for (let j = i + step; j >= 0 && j < rows.length; j += step) if (!("gap" in rows[j])) return rows[j];
  return null;
}

async function logsGet(path) {  // an answer, or the explorer's refusal (422: a pattern, a source or a time it won't take)
  const resp = await fetch(path, { headers: { Authorization: `Bearer ${state.token}` } });
  if (resp.status === 401) { logout(t("signin.refused")); throw new Error("401"); }
  const body = await resp.json().catch(() => ({}));
  if (resp.status === 422) return { refusal: typeof body.detail === "string" ? body.detail : t("logs.refused") };
  if (!resp.ok) throw new Error(body.detail || `HTTP ${resp.status}`);
  return { data: body };
}

async function openGap(g) {
  const data = logv.data;
  const i = data ? data.rows.indexOf(g) : -1;
  if (i < 0) return;
  const before = lineNear(data.rows, i, -1), after = lineNear(data.rows, i, 1);
  const f = { ...logv, q: "", re: false, at: "", range: "custom", from: before ? before.ts : data.from,
              to: after ? after.ts : data.to };
  let got;
  try { got = await logsGet(`/api/logs?${logParams(f)}`); } catch (e) {
    if (e.message !== "401") showToast(e.message, "bad");
    return;
  }
  if (got.refusal) { showToast(got.refusal, "bad"); return; }
  if (logv.data !== data || !data.rows.includes(g)) return;  // another view, or this fold opened meanwhile
  data.rows = spliceGap(data.rows, g, before, after, got.data);
  drawLogRows();
}

function toggleTraceback(r) {
  r.open = !tracebackOpen(r);
  redrawLine(r);
}

function redrawLine(r) {
  const old = LOG_NODE.get(r);
  if (old) old.replaceWith(logLine(r, logv));
}

async function copyText(text) {  // the clipboard API wants a secure context; the panel is plain http on the LAN
  try {
    if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
  } catch (e) { /* the selected field below */ }
  const field = el("textarea", { class: "copy-field", readonly: "" }, text);
  document.body.append(field);
  field.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  field.remove();
  return ok;
}

async function copyLogLink(r) {
  const url = `${location.origin}${location.pathname}${logLink(r)}`;
  if (await copyText(url)) showToast(t("logs.linkCopied"));
  else showToast(t("logs.linkByHand", { url }), "bad");
}

async function downloadLogs() {
  if (!logv.src || !logv.src.length) return;
  const resp = await fetch(`/api/logs.txt?${logParams(logv)}`, { headers: { Authorization: `Bearer ${state.token}` } })
    .catch(() => null);
  if (!resp || !resp.ok) { showToast(t("logs.downloadFailed"), "bad"); return; }
  const name = (/filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") || "") || [])[1] || "lumi-logs.txt";
  const url = URL.createObjectURL(await resp.blob());
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(t("logs.downloaded", { name }));
}

// The live tail. The server ends a tail after an hour: it is opened again at once; a refused or broken one is tried
// again later, its reason on the follow line.
function stopFollow() {
  if (logv.stream) { logv.stream.abort(); logv.stream = null; }
  clearTimeout(logv.retry);
  logv.retry = null;
}

async function followLogs() {
  stopFollow();
  if (!following() || !logv.data) return;
  const ctl = new AbortController();
  logv.stream = ctl;
  let wait = 1000, note = "", first = true;
  const replay = logv.edge && { ms: logv.edge.ms, keys: new Map(logv.edge.keys) };
  try {
    const resp = await fetch(`/api/logs/stream?${logParams(logv, true)}`,
                             { headers: { Authorization: `Bearer ${state.token}` }, signal: ctl.signal });
    if (resp.status === 401) { logout(t("signin.refused")); return; }
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      note = typeof body.detail === "string" ? body.detail : `HTTP ${resp.status}`;
      wait = 30000;
    } else {
      setStreamNote("");
      const reader = resp.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const got = sseSplit(buf + dec.decode(value, { stream: true }));
        buf = got.rest;
        if (!got.rows.length) continue;
        const rows = first ? dropHeld(got.rows, replay) : got.rows;
        first = false;
        if (rows.length) onLiveRows(rows);
      }
    }
  } catch (e) {
    if (ctl.signal.aborted) return;
    note = e.message || "network error";
    wait = 10000;
  }
  if (logv.stream !== ctl) return;  // closed or replaced meanwhile
  logv.stream = null;
  setStreamNote(note ? t("logs.streamOff", { detail: note, s: Math.round(wait / 1000) }) : "");
  logv.retry = setTimeout(() => {
    logv.retry = null;
    if (state.view === "logs" && !$("#app").hidden) followLogs();
  }, wait);
}

function setStreamNote(text) { logv.streamNote = text; drawLive(); }

// The newest second the page holds and how many of each line it holds at it. A stream opens from that second
// (`after`), so the lines written between the answer and the stream, or in a reconnect's wait, still come; its first
// answer drops the lines of that second already here, so none shows twice (code review #16).
function logKey(r) { return `${r.src}|${r.service || ""}|${r.level || ""}|${r.message}`; }

function noteEdge(rows, edge = logv.edge) {
  let e = edge;
  for (const r of rows) {
    if (!r || "gap" in r || r.cont) continue;
    const ms = Date.parse(r.ts);
    if (Number.isNaN(ms) || (e && ms < e.ms)) continue;
    if (!e || ms > e.ms) e = { ms, ts: r.ts, keys: new Map() };
    e.keys.set(logKey(r), (e.keys.get(logKey(r)) || 0) + 1);
  }
  return e;
}

function edgeOf(data) {  // an answer's edge: its end ("to"), or its newest line
  const to = Date.parse(data.to || "");
  return noteEdge(data.rows, Number.isNaN(to) ? null : { ms: to, ts: data.to, keys: new Map() });
}

function dropHeld(rows, replay) {  // a stream's first answer: the lines of the edge second the page holds already go
  if (!replay || !replay.keys.size) return rows;
  return rows.filter((r) => {
    if (r.cont || Date.parse(r.ts) !== replay.ms) return true;
    const k = logKey(r), n = replay.keys.get(k) || 0;
    if (!n) return true;
    replay.keys.set(k, n - 1);
    return false;
  });
}

function logAtEnd(pane) { return !pane || pane.scrollHeight - pane.scrollTop - pane.clientHeight < 24; }

function onLiveRows(rows) {  // new lines: shown at the end while following, held and counted while paused
  if (!logv.data || !rows.length) return;
  logv.edge = noteEdge(rows);  // shown or held, they are the page's: a reconnect begins after them
  if (!logv.paused && !logAtEnd(logv.ui && logv.ui.pane)) logv.paused = true;  // scrolled up before the event came
  if (logv.paused) {
    logv.held.push(...rows);
    logv.heldN += rows.filter((r) => !r.cont).length;
    if (logv.held.length > LOG_KEEP) logv.held = logv.held.slice(-LOG_KEEP);
    drawLive();
    return;
  }
  appendLogRows(rows);
}

function appendLogRows(rows) {
  const data = logv.data, ui = logv.ui;
  let last = lineNear(data.rows, data.rows.length, -1);
  if (!last) ui.list.replaceChildren();  // the "no lines" state gives way
  for (const r of rows) {
    if (r.cont) {  // a traceback's further lines: added to the last line of its source
      let parent = null;
      for (let j = data.rows.length - 1; j >= 0 && !parent; j -= 1) {
        if (!("gap" in data.rows[j]) && data.rows[j].src === r.src) parent = data.rows[j];
      }
      if (parent) { parent.traceback = [...(parent.traceback || []), ...(r.traceback || [])]; redrawLine(parent); }
      continue;
    }
    if (!last || logDay(last.ts) !== logDay(r.ts)) ui.list.append(logDaySep(logDay(r.ts)));
    data.rows.push(r);
    if (r.match) data.matches += 1;
    ui.list.append(logLine(r, logv));
    last = r;
  }
  if (data.rows.length > LOG_KEEP + 200) { data.rows = data.rows.slice(-LOG_KEEP); drawLogRows(); } else drawCount();
  ui.pane.scrollTop = ui.pane.scrollHeight;
}

function jumpToLive() {
  const held = logv.held;
  Object.assign(logv, { paused: false, manual: false, held: [], heldN: 0 });
  if (held.length) appendLogRows(held);
  else if (logv.ui) logv.ui.pane.scrollTop = logv.ui.pane.scrollHeight;
  drawLive();
}

function onLogScroll() {  // scrolling up pauses the tail; back at the end it follows again (unless paused by the button)
  const pane = logv.ui && logv.ui.pane;
  if (!pane || !following() || !logv.data) return;
  const atEnd = logAtEnd(pane);
  if (!atEnd && !logv.paused) { logv.paused = true; drawLive(); } else if (atEnd && logv.paused && !logv.manual) jumpToLive();
}

function toggleLive() {  // Live ⇄ Paused; on a moment or a custom range: back to the newest lines, followed
  if (!following()) { setLog({ at: "", range: logv.range === "custom" ? "1h" : logv.range }); return; }
  if (logv.paused) jumpToLive();
  else { Object.assign(logv, { paused: true, manual: true }); drawLive(); }
}

function drawLive() {
  const ui = logv.ui;
  if (!ui) return;
  const tail = following() && !!logv.data;  // the follow line and the pill wait for the lines; the button does not
  const on = following() && !logv.paused;
  ui.live.className = `btn btn-secondary log-live${on ? " on" : ""}`;
  ui.live.replaceChildren(el("span", { class: "dot" }), t(on ? "logs.live" : "logs.pausedLabel"));
  ui.follow.hidden = !tail;
  const n = (logv.src || []).length;
  ui.follow.replaceChildren(el("span", { class: `dot ${logv.streamNote ? "warn" : "ok"}` }),
    logv.streamNote || plural("logs.following", n, { n }));
  ui.pill.hidden = !(tail && logv.paused);
  ui.pill.replaceChildren(icon("pause", 14), plural("logs.paused", logv.heldN, { n: logv.heldN }),
    el("span", { class: "jump" }, t("logs.jumpToLive"), icon("arrow-down", 13)));
}

function drawCount() {
  if (logv.ui) logv.ui.count.textContent = logv.data ? logCountText(logv.data, logv) : "";
}

function drawRefusal() {  // a refusal under the text field (a pattern the server won't run, a time it can't read)
  const ui = logv.ui;
  ui.refusal.hidden = !logv.refusal;
  ui.refusal.textContent = logv.refusal;
  ui.search.classList.toggle("invalid", !!logv.refusal);
}

function drawLogRows() {
  const ui = logv.ui, data = logv.data;
  ui.list.replaceChildren(...(data.rows.length ? logListNodes(data.rows, logv)
    : [emptyState("scroll", t("logs.noLines"), t(logv.q ? "logs.noMatchesSub" : "logs.noLinesSub"))]));
  const notes = Object.entries(data.notes || {});
  ui.notes.hidden = !notes.length;
  ui.notes.replaceChildren(...notes.map(([src, note]) => el("span", {}, icon("info", 12), `${src}: ${note}`)));
  drawCount();
  drawLive();
}

function setLog(patch, reload = true) {  // a filter changed: into the hash, then the lines again (a range: the frame too)
  Object.assign(logv, patch);
  setLogsHash();
  if (reload && "range" in patch) renderLogs();
  else if (reload) loadLogs();
}

function logsFrame() {
  const groups = (logv.sources && logv.sources.groups) || [];
  const order = groups.flatMap((g) => g.sources.map((s) => s.id));
  const toggle = (id, node) => {
    const on = logv.src.includes(id);
    node.setAttribute("aria-pressed", String(!on));
    setLog({ src: order.filter((x) => (x === id ? !on : logv.src.includes(x))) });
  };
  const chip = (s) => el("button", { class: `log-chip${s.present === false ? " absent" : ""}`, type: "button",
    "aria-pressed": String(logv.src.includes(s.id)), title: s.present === false ? t("logs.absent") : s.id,
    onclick: (ev) => toggle(s.id, ev.currentTarget) }, s.label);
  const sources = el("div", { class: "log-sources", role: "group", "aria-label": t("logs.sourcesLabel") },
    groups.map((g) => el("div", { class: "log-group" },
      el("span", { class: `inst-tag ${g.prod ? "prod" : g.group === PANEL_GROUP ? "box" : ""}`.trim() }, g.group),
      g.sources.map(chip))));
  const radio = (name, value, on, pick, ...label) => el("label", { class: "seg-opt" }, el("input", { type: "radio", name,
    value, ...(on ? { checked: "" } : {}), onchange: pick }), ...label);
  const range = el("div", { class: "seg log-seg", role: "radiogroup", "aria-label": t("logs.rangeLabel") },
    LOG_RANGES.map((r) => radio("log-range", r, r === logv.range, () => setLog({ range: r, at: "",
      ...(r === "custom" && !logv.from ? { from: isoLocal(Date.now() - 3600000) } : {}) }), t(`logs.ranges.${r}`))));
  const when = (key) => el("label", { class: "log-when" }, t(`logs.${key}`), el("input", { class: "input mono",
    type: "datetime-local", value: inputTime(logv[key]),
    onchange: (ev) => setLog({ [key]: ev.target.value ? isoLocal(Date.parse(ev.target.value)) : "" }) }));
  const custom = el("div", { class: "log-custom", ...(logv.range === "custom" ? {} : { hidden: "" }) },
    when("from"), when("to"));
  const level = el("div", { class: "seg log-seg lv", role: "radiogroup", "aria-label": t("logs.levelLabel") },
    LOG_LEVELS.map((v) => radio("log-level", v, v === logv.level, () => setLog({ level: v }),
      el("span", { class: `lv-bar ${LOG_TONE[v]}` }), v === "WARNING" ? "WARN" : v)));
  const logger = el("input", { class: "input mono log-logger", value: logv.logger, placeholder: t("logs.logger"),
    "aria-label": t("logs.loggerLabel"), onchange: (ev) => setLog({ logger: ev.target.value.trim() }) });
  const search = el("input", { class: "input mono", value: logv.q, placeholder: t("logs.search"),
    "aria-label": t("logs.searchLabel"), onchange: (ev) => setLog({ q: ev.target.value }) });
  const re = el("button", { class: "log-re", type: "button", "aria-pressed": String(logv.re), title: t("logs.regex"),
    onclick: (ev) => { ev.currentTarget.setAttribute("aria-pressed", String(!logv.re)); setLog({ re: !logv.re }, !!logv.q); } },
    ".*");
  const refusal = el("p", { class: "log-refusal", role: "alert", hidden: "" });
  const count = el("span", { class: "log-count" });
  const live = el("button", { class: "btn btn-secondary log-live", type: "button", onclick: toggleLive });
  const download = el("button", { class: "btn btn-secondary", type: "button", onclick: downloadLogs },
    icon("download-simple", 14), t("logs.download"));
  const notes = el("div", { class: "log-notes", hidden: "" });
  const list = el("div", { class: "log-list" });
  const follow = el("div", { class: "log-follow", hidden: "" });
  const pane = el("div", { class: "log-pane", onscroll: onLogScroll }, list, follow);
  const pill = el("button", { class: "log-pill", type: "button", hidden: "", onclick: jumpToLive });
  logv.ui = { list, follow, pane, pill, count, live, refusal, search, notes };
  $("#logs").replaceChildren(
    el("div", { class: "log-controls" }, sources,
      el("div", { class: "log-row" }, range, custom, level, logger,
        el("div", { class: "log-find" }, el("div", { class: "log-search" }, icon("magnifying-glass", 14), search, re),
          refusal),
        count, el("div", { class: "log-acts" }, live, download)),
      notes),
    el("div", { class: "log-body" }, pane, pill));
}

async function loadLogs() {
  stopFollow();
  const ui = logv.ui, seq = ++logv.seq;
  Object.assign(logv, { data: null, refusal: "", paused: false, manual: false, held: [], heldN: 0, streamNote: "" });
  drawRefusal();
  drawCount();
  drawLive();
  ui.notes.hidden = true;
  if (!logv.src.length) {
    ui.list.replaceChildren(emptyState("scroll", t("logs.chooseTitle"), t("logs.chooseSub")));
    return;
  }
  ui.list.replaceChildren(el("div", { class: "log-loading" }, icon("circle-notch", 14, "spin"), t("logs.loading")));
  let got;
  try {
    got = await logsGet(`/api/logs?${logParams(logv)}`);
  } catch (e) {
    if (e.message !== "401" && seq === logv.seq) ui.list.replaceChildren(errorState(t("nav.views.logs"), e.message));
    return;
  }
  if (seq !== logv.seq || state.view !== "logs") return;  // a newer query, or another view
  if (got.refusal) {
    logv.refusal = got.refusal;
    drawRefusal();
    ui.list.replaceChildren();
    drawLive();
    return;
  }
  logv.data = got.data;
  logv.edge = edgeOf(got.data);
  drawLogRows();
  const at = logv.data.rows.find((r) => r.at);
  const node = at && LOG_NODE.get(at);
  if (node && node.scrollIntoView) node.scrollIntoView({ block: "center" });
  else ui.pane.scrollTop = ui.pane.scrollHeight;
  followLogs();
}

async function renderLogs() {
  stopFollow();
  if (!logv.sources) logv.sources = await api("/api/logs/sources");
  if (state.view !== "logs") return;
  if (logv.src === null) { logv.src = logDefaults(state.instance).src; setLogsHash(); }
  logsFrame();
  await loadLogs();
}

// --- the Alerts view (v5.3 LUMI-356, design/v5/handoff/prototype/Alerts.dc.html) ------------------------------------
// What is firing (acknowledge, snooze, mute), the rules (on / off; the editor with the back-test, saved through a
// preview of alerts.yaml's diff and its hash) and the history of every message sent or held, and why. alerts.yaml is
// the panel's own file: nothing here writes an instance.
const ALERT_KINDS = ["check", "log", "usage", "container", "schedule", "change"];
const ALERT_KIND_ICON = { check: "heartbeat", log: "scroll", usage: "coins", container: "cube", schedule: "calendar-blank",
                          change: "wrench" };
const ALERT_SEVERITIES = ["info", "warning", "critical"];
const SEV_TONE = { critical: "bad", warning: "warn", info: "info" };
// the server's own lists (admin/health.py CHECKS, admin/logs.py LEVELS, admin/containers.py SERVICES, admin/rules.py)
const ALERT_CHECKS = ["server", "state", "mood", "model", "telegram", "scheduler", "disk", "marker", "deploy", "archive",
                      "drift", "room", "voice"];
const ALERT_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"];
const ALERT_TURNS = ["red", "amber or red"];
const ALERT_MEASURES = ["cost_today", "forecast_month", "provider_cost_today", "turns_hour"];
const ALERT_EVENTS = ["restart_or_oom", "oom", "exit_nonzero", "restarts", "memory", "cpu"];
const ALERT_SERVICES = ["server", "telegram-inbound", "telegram-outbound"];
const ALERT_SOURCES = ["panel", "outside", "agent", "docker", "window"];  // v5.4: a change rule's audit sources
const ALERT_FIELDS = {  // each kind's fields and their defaults (admin/rules.py FIELDS)
  check: { check: "any", turns: "red", for_min: 0, failures: null },
  log: { logger: "", level: "ERROR", text: "", regex: false, count: 1, window_min: 10 },
  usage: { measure: "cost_today", over: null, provider: null },
  container: { event: "restart_or_oom", services: [], window_min: 10 },
  schedule: { row: "any", hours: null, between: null },
  change: { sources: ["panel", "outside", "agent", "docker"] },
};
const ALERT_EVENT_FIELDS = {  // the fields a container event keeps besides event and services (admin/rules.py)
  restart_or_oom: { window_min: 10 }, oom: { window_min: 10 }, exit_nonzero: { window_min: 10 },
  restarts: { count: 3, window_min: 10 }, memory: { percent: null, for_min: 0 }, cpu: { percent: null, for_min: 0 } };
const ALERT_VIEW_ONLY = ["words", "evaluated", "snoozed_until", "last_fired"];  // the answer's, never sent back
const ALERT_WHAT = { recovered: "recovered", reminder: "reminder", "quiet-hours batch": "batch" };
function defaultSeverity(kind) { return kind === "change" ? "info" : "warning"; }  // admin/rules.py validate()
const HISTORY_STEPS = [30, 90, 400];  // "more on request": 30 days, then 90, then all the panel keeps
const BACKTEST_WAIT_MS = 400;
const alv = { data: null, history: null, days: 30, snooze: null, open: null, ed: null, node: null, timer: null, seq: 0 };

function agentLabel(id) {
  const a = (state.agents || []).find((x) => x.id === id);
  return a ? a.name : id;
}

function agentInstances(id) {
  const a = (state.agents || []).find((x) => x.id === id);
  return a && a.instances ? a.instances : state.instances;
}

function isAgentKind(kind) { return kind === "usage" || kind === "schedule"; }

function scopeChips(rule) {  // the rules table's chips: the agent by its name (her color), prod in red, the box its own
  const s = rule.scope || [];
  if (isAgentKind(rule.kind)) {
    return [{ text: agentLabel(s[0]), cls: "agent" }, ...s.slice(1).map((x) => ({ text: x, cls: x === "prod" ? "prod" : "" }))];
  }
  return s.map((x) => ({ text: x, cls: x === "prod" ? "prod" : x === "box" ? "box" : "" }));
}

function scopeTag(scope) {  // a firing's or a history line's scope: an instance, the box, or the agent (a usage rule's)
  const agent = (state.agents || []).some((a) => a.id === scope);
  const cls = scope === "prod" ? "prod" : scope === "box" ? "box" : agent ? "agent" : "";
  return el("span", { class: `inst-tag ${cls}`.trim() }, agent ? agentLabel(scope) : scope || "—");
}

function hhmm(iso) { return iso ? clock(new Date(iso)).slice(0, 5) : "—"; }

function quietText(q) { return q ? String(q).replace("-", "–") : "—"; }

function firingMeta(f) {  // "warning · firing since 21:02 (38 min) · sent 21:02 to Telegram · rule “…”"
  return [t(`alerts.severity.${f.severity || "warning"}`),
    t("alerts.meta.since", { time: hhmm(f.since), d: dur(f.duration_s) }),
    f.sent ? t("alerts.meta.sent", { time: hhmm(f.last_sent || f.since) })
      : f.queued ? t("alerts.meta.queued") : t("alerts.meta.notSent"),
    f.snoozed_until ? t("alerts.meta.snoozed", { time: hhmm(f.snoozed_until) }) : "",
    f.muted ? t("alerts.meta.muted") : "",
    t("alerts.meta.rule", { words: f.words })].filter(Boolean).join(" · ");
}

function firingCountText(firing) {
  if (!firing.length) return t("alerts.noneFiring");
  const acked = firing.filter((f) => f.acked).length;
  return plural("alerts.firingCount", firing.length, { n: firing.length })
    + (acked ? ` · ${t("alerts.ackedCount", { n: acked })}` : "");
}

function snoozeMenu(f, now) {
  const row = (label, when, until) => el("button", { class: "al-snooze-row", type: "button", role: "menuitem",
      onclick: () => { alv.snooze = null; alertAct(`/api/alerts/rules/${encodeURIComponent(f.rule)}/snooze`, { until },
        (out) => t("alerts.toast.snoozed", { time: hhmm(out.snoozed_until) })); } },
    el("span", {}, label), el("span", { class: "when" }, when));
  return el("div", { class: "al-snooze", role: "menu" },
    row(t("alerts.snooze1h"), t("alerts.snoozeUntil", { time: clock(new Date(now + 3600e3)).slice(0, 5) }), "1h"),
    row(t("alerts.snoozeMorning"), "08:00", "morning"));
}

function firingCard(f) {
  const open = alv.snooze === f.id;
  const rule = encodeURIComponent(f.rule);
  return el("div", { class: `al-firing ${SEV_TONE[f.severity] || "warn"}` }, icon("bell-simple-ringing", 18),
    el("div", { class: "txt" },
      el("div", { class: "head" }, scopeTag(f.scope), el("span", { class: "title" }, f.detail || f.words)),
      el("span", { class: "meta" }, firingMeta(f))),
    el("div", { class: "acts" },
      el("button", { class: "btn btn-secondary", type: "button", disabled: f.acked ? "" : null,
                     onclick: () => alertAct(`/api/alerts/firing/${encodeURIComponent(f.id)}/ack`, {},
                                             t("alerts.toast.acked")) },
        icon("check", 13), f.acked ? t("alerts.acknowledged", { time: hhmm(f.acked) }) : t("alerts.acknowledge")),
      el("button", { class: "btn btn-secondary", type: "button", "aria-haspopup": "menu",
                     "aria-expanded": open ? "true" : "false",
                     onclick: () => { alv.snooze = open ? null : f.id; drawAlerts(); } },
        icon("moon", 13), t("alerts.snooze"), icon("caret-down", 12)),
      el("button", { class: "btn btn-secondary", type: "button",
                     onclick: () => alertAct(`/api/alerts/rules/${rule}/${f.muted ? "unmute" : "mute"}`, {},
                                             t(f.muted ? "alerts.toast.unmuted" : "alerts.toast.muted")) },
        icon("bell-simple-slash", 13), t(f.muted ? "alerts.unmute" : "alerts.mute")),
      open ? snoozeMenu(f, Date.now()) : ""));
}

function lastFiredText(r, now) {
  const l = r.last_fired;
  if (!l || !l.ts) return t("alerts.never");
  return t("alerts.lastFired", { scope: agentLabel(l.scope), time: shortTime(l.ts, now) });
}

function ruleRow(r) {
  const edit = () => openRule(r);
  const sel = alv.ed && alv.ed.id === r.id;
  return el("div", { class: ["al-rule", r.on ? "" : "off", sel ? "sel" : ""].filter(Boolean).join(" ") },
    toggleSwitch(r.on, t("alerts.cols.on"), (on) => alertAct(`/api/alerts/rules/${encodeURIComponent(r.id)}/${on ? "on" : "off"}`,
                                                            {}, t(on ? "alerts.toast.on" : "alerts.toast.off", { words: r.words }))),
    el("span", { class: "kind" }, icon(ALERT_KIND_ICON[r.kind] || "bell-simple-ringing", 14), t(`alerts.kinds.${r.kind}`)),
    el("button", { class: "cond", type: "button", title: r.words, onclick: edit }, el("span", { class: "w" }, r.words),
      r.muted ? el("span", { class: "al-tag" }, t("alerts.mutedTag")) : "",
      r.snoozed_until ? el("span", { class: "al-tag" }, t("alerts.snoozedTag", { time: hhmm(r.snoozed_until) })) : ""),
    el("span", { class: "chips" }, scopeChips(r).map((c) => el("span", { class: `inst-tag ${c.cls}`.trim() }, c.text))),
    el("span", { class: "sev" }, el("span", { class: `dot ${SEV_TONE[r.severity] || ""}`.trim() }),
      t(`alerts.severity.${r.severity}`)),
    el("span", { class: "mono" }, quietText(r.quiet)),
    el("span", { class: "mono last" }, lastFiredText(r, new Date())),
    el("button", { class: "pen", type: "button", "aria-label": t("alerts.edit"), title: t("alerts.edit"), onclick: edit },
      icon("pencil-simple", 14)));
}

function whyText(h) { return h.why ? String(h.why).replace(/^(held|not sent) — /, "") : "—"; }

function historyResult(h) { return h.sent ? "sent" : h.reason === "refused" ? "notSent" : "held"; }

function historyRow(h) {
  const res = historyResult(h);
  const what = h.what === "change" ? (h.detail ? ` — ${h.detail}` : "")  // v5.4: what changed, in words
    : ALERT_WHAT[h.what] ? ` — ${t(`alerts.what.${ALERT_WHAT[h.what]}`)}` : "";
  return el("div", { class: "al-hist" },
    el("span", { class: "mono when" }, localStamp(h.ts)),
    scopeTag(h.scope),
    el("span", { class: "rule", title: h.words || h.rule }, `${h.words || h.rule}${what}`),
    el("span", { class: `res ${res}` }, t(`alerts.result.${res}`)),
    el("span", { class: "why", title: h.why || "" }, whyText(h)),
    el("span", { class: "ch" }, h.sent ? t("alerts.channel") : "—"));
}

function historySection(hist) {
  const entries = (hist && hist.entries) || [];
  const next = HISTORY_STEPS.find((d) => d > alv.days);
  return el("section", { class: "al-sec scroll-x" },
    el("div", { class: "al-head" }, el("h2", {}, t("alerts.history")),
      el("span", { class: "sub" }, t("alerts.historySub", { days: alv.days }))),
    entries.length ? entries.map(historyRow) : el("div", { class: "al-empty" }, t("alerts.historyNone", { days: alv.days })),
    next ? el("button", { class: "btn btn-ghost al-more", type: "button",
                          onclick: () => { alv.days = next; renderAlerts(); } }, t("alerts.historyMore", { days: next })) : "");
}

function drawAlerts() {
  const d = alv.data || {};
  const firing = d.firing || [];
  const rules = d.rules || [];
  const on = rules.filter((r) => r.on).length;
  $("#alerts").replaceChildren(el("div", { class: "al" },
    d.on === false ? el("div", { class: "banner off" }, icon("bell-simple-slash", 16), el("div", { class: "txt" },
      el("span", {}, t("alerts.off")), el("span", { class: "m" }, d.why || ""))) : "",
    d.problem ? el("div", { class: "banner bad" }, icon("warning-diamond", 16), el("div", { class: "txt" },
      el("span", {}, d.problem), el("span", { class: "m" }, t("alerts.problemFix", { file: d.file || "alerts.yaml" })))) : "",
    el("section", { class: "al-sec" },
      el("div", { class: "al-head" }, el("h2", {}, t("alerts.firing")), el("span", { class: "count" }, firingCountText(firing))),
      firing.map(firingCard)),
    el("section", { class: "al-sec scroll-x" },
      el("div", { class: "al-head wide" }, el("h2", {}, t("alerts.rules")),
        el("span", { class: "count" }, t("alerts.onOff", { on, off: rules.length - on })),
        el("button", { class: "btn btn-primary", type: "button", onclick: () => openRule(null) }, icon("plus", 13),
          t("alerts.newRule"))),
      el("div", { class: "al-rule head" }, ["on", "kind", "condition", "scope", "severity", "quiet", "lastFired"]
        .map((k) => el("span", {}, t(`alerts.cols.${k}`))), el("span")),
      rules.map(ruleRow)),
    historySection(alv.history)));
}

async function renderAlerts() {
  const [data, hist] = await Promise.all([api("/api/alerts"), api(`/api/alerts/history?days=${alv.days}`)]);
  if (state.view !== "alerts") return;
  alv.data = data;
  alv.history = hist;
  state.data.alerts = data;  // the strip, the rail's badge and the Overview read the same answer
  renderStrip();
  renderRail();
  drawAlerts();
  if (alv.open && !alv.ed) {
    const r = (data.rules || []).find((x) => x.id === alv.open);
    if (r) openRule(r); else { alv.open = null; setAlertsHash(); }
  }
}

async function alertAct(path, body, message) {  // one owner action, its outcome as a toast, then the view again
  try {
    const out = await api(path, { method: "POST", body: JSON.stringify(body || {}) });
    showToast(typeof message === "function" ? message(out) : message);
  } catch (e) {
    if (e.message === "401") return;
    showToast(e.message, "bad");
  }
  await renderAlerts();
}

function setAlertsHash() {  // the opened rule in the hash, so the link opens it again
  const h = hashFor("alerts", "server", "") + alertQuery("alerts");
  if (location.hash !== h) { try { history.replaceState(null, "", h); } catch (e) { location.hash = h; } }
}

function alertQuery(view) {
  return view === "alerts" && alv.open ? `?rule=${encodeURIComponent(alv.open)}` : "";
}

// --- the rule editor: a drawer over the view (in the dialog root, so a refresh of the view never closes it) ---------
function newRuleId(kind, rules) {
  let n = 1;
  while ((rules || []).some((r) => r.id === `${kind}-${n}`)) n += 1;
  return `${kind}-${n}`;
}

function scopeChoices(kind, agent) {  // the instance chips a kind offers (and the box for a check or a container rule)
  return [...(isAgentKind(kind) ? agentInstances(agent) : state.instances),
          ...(kind === "check" || kind === "container" ? ["box"] : [])];
}

function scopePicked(rule) {  // the chips that are on: an agent rule's instances (all of them unless it names one)
  const s = rule.scope || [];
  if (isAgentKind(rule.kind)) return s.length > 1 ? s.slice(1) : agentInstances(s[0]);
  return s;
}

function scopeFrom(kind, agent, picked) {  // the chips back to a scope: [agent] or [agent, one]; the instances in order
  const choices = scopeChoices(kind, agent);
  const inst = choices.filter((c) => picked.includes(c));
  if (isAgentKind(kind)) {
    const only = inst.filter((c) => c !== "box");
    return only.length === 1 && agentInstances(agent).length > 1 ? [agent, only[0]] : [agent];
  }
  return inst;
}

function ruleFor(kind, base, rules) {  // a rule of this kind keeping the common fields (and the instances) of `base`
  const prev = base || {};
  const agent = isAgentKind(prev.kind) && prev.scope ? prev.scope[0] : state.agent;
  const picked = prev.kind ? scopePicked(prev) : [state.instances.includes("dev") ? "dev" : state.instances[0]];
  // an agent's rule starts on all its instances (the design's "summed"); from one, the instances it had
  const scope = isAgentKind(kind) && !isAgentKind(prev.kind) ? [agent] : scopeFrom(kind, agent, picked);
  const fields = JSON.parse(JSON.stringify(ALERT_FIELDS[kind]));
  return { id: prev.id || newRuleId(kind, rules), kind, on: prev.on ?? true, scope,
           severity: prev.severity || defaultSeverity(kind), quiet: prev.quiet ?? null,
           rate_limit_min: prev.rate_limit_min ?? 10, repeat_min: kind === "change" ? 0 : prev.repeat_min ?? 0,
           muted: prev.muted ?? false, ...fields };
}

function ruleCopy(r) {  // a rule of the answer as alerts.yaml keeps it (the view's own keys dropped)
  return JSON.parse(JSON.stringify(Object.fromEntries(Object.entries(r).filter(([k]) => !ALERT_VIEW_ONLY.includes(k)))));
}

function numOf(raw) {  // a number field: empty → null (the default, or the server names what it needs), else the number
  const s = String(raw ?? "").trim();
  if (!s) return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : s;  // not a number: sent as typed, so the refusal names the field
}

function setRuleField(key, value) {  // one field; the fields that depend on it follow (admin/rules.py's rules)
  const r = alv.ed.rule;
  if (value === null && ["for_min", "count", "window_min", "rate_limit_min", "repeat_min", "failures"].includes(key)) {
    delete r[key];  // an empty whole number: its default
  } else {
    r[key] = value;
  }
  if (key === "check" && value !== "model") r.failures = null;
  if (key === "check" && value !== "disk") r.scope = r.scope.filter((s) => s !== "box");
  if (key === "measure") r.provider = value === "provider_cost_today" ? (r.provider || "") : null;
  if (key === "event") {
    for (const k of ["count", "window_min", "percent", "for_min"]) delete r[k];
    Object.assign(r, ALERT_EVENT_FIELDS[value] || {});
  }
  queueBacktest();
}

function quietParts(q) { return q ? String(q).split("-") : ["", ""]; }

function setWindow(key, which, value) {  // a pair of time fields → "HH:MM-HH:MM"; both empty → none
  const [a, b] = quietParts(alv.ed.rule[key]);
  const next = which === 0 ? [value, b] : [a, value];
  alv.ed.rule[key] = next[0] || next[1] ? `${next[0]}-${next[1]}` : null;
  queueBacktest();
}

function edField(label, control, note) {
  return el("div", { class: "field" }, el("label", {}, label, note ? el("span", { class: "opt" }, ` · ${note}`) : ""), control);
}

function edInput(key, { num = false, placeholder = "", mono = true } = {}) {
  const v = alv.ed.rule[key];
  return el("input", { class: `input ${mono ? "mono" : ""}`.trim(), name: key, value: v == null ? "" : String(v),
                       placeholder, autocomplete: "off", spellcheck: "false",
                       oninput: (ev) => setRuleField(key, num ? numOf(ev.target.value) : ev.target.value) });
}

function edSelect(key, options, label = (o) => o) {
  const v = String(alv.ed.rule[key] ?? "");
  return el("select", { class: "input", name: key, onchange: (ev) => { setRuleField(key, ev.target.value); drawEditor(); } },
    options.map((o) => el("option", { value: o, ...(o === v ? { selected: "" } : {}) }, label(o))));
}

function edTime(key, which, label) {
  return edField(label, el("input", { class: "input mono", type: "time", name: `${key}-${which}`,
                                      value: quietParts(alv.ed.rule[key])[which] || "",
                                      onchange: (ev) => { setWindow(key, which, ev.target.value); drawEditor(); } }));
}

function edGrid(...fields) { return el("div", { class: "ed-grid" }, fields); }

function kindFields(r) {  // each kind's fields, as the design draws them
  if (r.kind === "check") {
    return [edGrid(edField(t("alerts.fields.check"), edSelect("check", ["any", ...ALERT_CHECKS],
                                                              (o) => (o === "any" ? t("alerts.anyCheck") : checkLabel(o)))),
                   edField(t("alerts.fields.turns"), edSelect("turns", ALERT_TURNS))),
            edGrid(edField(t("alerts.fields.forMin"), edInput("for_min", { num: true, placeholder: "0" })),
                   r.check === "model" ? edField(t("alerts.fields.failures"), edInput("failures", { num: true, placeholder: "—" }),
                                                 t("alerts.optional")) : "")];
  }
  if (r.kind === "log") {
    return [edGrid(edField(t("alerts.fields.logger"), edInput("logger", { placeholder: t("alerts.anyLogger") })),
                   edField(t("alerts.fields.level"), edSelect("level", ALERT_LEVELS))),
            edField(t("alerts.fields.text"), el("div", { class: "ed-text" }, edInput("text", { placeholder: "TimeoutError|429" }),
              el("button", { class: "log-re", type: "button", "aria-pressed": r.regex ? "true" : "false", title: t("alerts.fields.regex"),
                             onclick: () => { setRuleField("regex", !r.regex); drawEditor(); } }, ".*")), t("alerts.optional")),
            edGrid(edField(t("alerts.fields.count"), edInput("count", { num: true, placeholder: "1" })),
                   edField(t("alerts.fields.windowMin"), edInput("window_min", { num: true, placeholder: "10" })))];
  }
  if (r.kind === "usage") {
    const agent = (r.scope || [])[0];
    const one = (r.scope || [])[1];
    return [edGrid(edField(t("alerts.fields.measure"), edSelect("measure", ALERT_MEASURES, (o) => t(`alerts.measures.${o}`))),
                   edField(t("alerts.fields.over"), edInput("over", { num: true, placeholder: r.measure === "turns_hour" ? "60" : "5" }))),
            r.measure === "provider_cost_today" ? edField(t("alerts.fields.provider"), edInput("provider", { placeholder: "anthropic" })) : "",
            edField(t("alerts.fields.agent"), el("div", { class: "ed-agent" },
              el("span", { class: "initial s18" }, agentLabel(agent).slice(0, 1).toUpperCase()),
              one ? t("alerts.agentOne", { name: agentLabel(agent), instance: one })
                : t("alerts.agentAll", { name: agentLabel(agent) })))];
  }
  if (r.kind === "container") {
    const ev = r.event;
    const picked = r.services || [];
    return [edGrid(edField(t("alerts.fields.event"), edSelect("event", ALERT_EVENTS, (o) => t(`alerts.events.${o}`))),
                   ev === "memory" || ev === "cpu" ? edField(t("alerts.fields.percent"), edInput("percent", { num: true, placeholder: "85" }))
                     : ev === "restarts" ? edField(t("alerts.fields.count"), edInput("count", { num: true, placeholder: "3" }))
                       : edField(t("alerts.fields.heldMin"), edInput("window_min", { num: true, placeholder: "10" }))),
            ev === "memory" || ev === "cpu" ? edField(t("alerts.fields.forMin"), edInput("for_min", { num: true, placeholder: "0" }))
              : ev === "restarts" ? edField(t("alerts.fields.windowMin"), edInput("window_min", { num: true, placeholder: "10" })) : "",
            edField(t("alerts.fields.containers"), el("div", { class: "ed-tags" }, ALERT_SERVICES.map((s) => el("button", {
              class: "ed-chip", type: "button", "aria-pressed": picked.includes(s) ? "true" : "false",
              onclick: () => { setRuleField("services", picked.includes(s) ? picked.filter((x) => x !== s)
                : ALERT_SERVICES.filter((x) => x === s || picked.includes(x))); drawEditor(); } }, s))),
              picked.length ? "" : t("alerts.allContainers"))];
  }
  if (r.kind === "change") {  // v5.4: which of the audit's sources it tells; at least one (the server names a wrong one)
    const picked = r.sources || [];
    return [edField(t("alerts.fields.sources"), el("div", { class: "ed-tags" }, ALERT_SOURCES.map((s) => el("button", {
      class: "ed-chip", type: "button", "aria-pressed": picked.includes(s) ? "true" : "false", title: t(`alerts.sources.${s}`),
      onclick: () => { setRuleField("sources", picked.includes(s) ? picked.filter((x) => x !== s)
        : ALERT_SOURCES.filter((x) => x === s || picked.includes(x))); drawEditor(); } }, s)))),
            el("div", { class: "ed-note" }, t("alerts.changeNote"))];
  }
  return [edGrid(edField(t("alerts.fields.row"), edInput("row", { placeholder: "any" })),
                 edField(t("alerts.fields.hours"), edInput("hours", { num: true, placeholder: "12" }))),
          edGrid(edTime("between", 0, t("alerts.fields.between")), edTime("between", 1, t("alerts.fields.and")))];
}

function instanceChips(r) {
  const agent = isAgentKind(r.kind) ? (r.scope || [])[0] : state.agent;
  const picked = scopePicked(r);
  return el("div", { class: "ed-tags" }, scopeChoices(r.kind, agent).map((c) => el("button", {
    class: `ed-chip ${c === "prod" ? "prod" : c === "box" ? "box" : ""}`.trim(), type: "button",
    "aria-pressed": picked.includes(c) ? "true" : "false",
    onclick: () => {
      const next = picked.includes(c) ? picked.filter((x) => x !== c) : [...picked, c];
      alv.ed.rule.scope = scopeFrom(r.kind, agent, next);
      queueBacktest();
      drawEditor();
    } }, icon(picked.includes(c) ? "check" : "plus", 12), c)));
}

function backtestText(bt) {  // "In the last 7 days this would have fired 2 times: 11-14 08:31 on prod, …"
  if (!bt) return t("alerts.backtest.loading");
  if (bt.error) return t("alerts.backtest.invalid", { detail: bt.error });
  const now = new Date();
  const list = (bt.firings || []).slice(0, 3).map((f) => t("alerts.backtest.at", { time: shortTime(f.since, now),
                                                                                    scope: agentLabel(f.scope) }));
  const more = bt.fired > list.length ? ` ${t("alerts.backtest.more", { n: bt.fired - list.length })}` : "";
  const sent = bt.rule && bt.rule.kind === "change";  // v5.4: a change rule sends messages, it never fires
  const text = bt.fired ? plural(sent ? "alerts.backtest.sent" : "alerts.backtest.fired", bt.fired,
                                 { days: bt.days, n: bt.fired, list: list.join(", ") }) + more
    : t(sent ? "alerts.backtest.noneSent" : "alerts.backtest.none", { days: bt.days });
  return [text, bt.approximate ? t("alerts.backtest.approximate") : "", ...(bt.notes || [])].filter(Boolean).join(" · ");
}

function queueBacktest() {
  clearTimeout(alv.timer);
  if (!alv.ed) return;
  alv.ed.bt = null;
  drawBacktest();
  alv.timer = setTimeout(runBacktest, BACKTEST_WAIT_MS);
}

async function runBacktest() {  // POST the rule as it stands; the newest answer wins (an older one is dropped)
  if (!alv.ed) return;
  const seq = ++alv.seq;
  let bt;
  try {
    bt = await api("/api/alerts/backtest", { method: "POST", body: JSON.stringify({ rule: alv.ed.rule }) });
  } catch (e) {
    if (e.message === "401") return;
    bt = { error: e.message };
  }
  if (!alv.ed || seq !== alv.seq) return;
  alv.ed.bt = bt;
  drawBacktest();
}

function drawBacktest() {
  if (alv.ed && alv.ed.btNode) alv.ed.btNode.replaceChildren(backtestText(alv.ed.bt));
}

function openRule(r) {  // an existing rule (its copy), or a new one; the back-test runs at once
  const rules = (alv.data && alv.data.rules) || [];
  alv.ed = { id: r ? r.id : null, rule: r ? ruleCopy(r) : ruleFor("log", null, rules), bt: null, error: "", busy: false,
             btNode: null };
  alv.open = r ? r.id : null;
  setAlertsHash();
  drawEditor();
  if (state.view === "alerts") drawAlerts();  // the row it edits, marked
  clearTimeout(alv.timer);
  runBacktest();
}

function closeRule() {
  clearTimeout(alv.timer);
  alv.ed = null;
  alv.open = null;
  if (alv.node) { alv.node.remove(); alv.node = null; }
  if (state.view === "alerts") { setAlertsHash(); drawAlerts(); }
}

function pickKind(kind) {  // a new rule's own id follows its kind ("log-1" → "usage-1"); a typed or saved one stays
  const ed = alv.ed;
  const rules = (alv.data && alv.data.rules) || [];
  const auto = !ed.id && ed.rule.id === newRuleId(ed.rule.kind, rules);
  const was = ed.rule.kind;
  const keepSev = ed.id || ed.rule.severity !== defaultSeverity(was);  // a new rule's untouched severity follows the kind
  ed.rule = ruleFor(kind, auto ? { ...ed.rule, id: null } : ed.rule, rules);
  if (!keepSev) ed.rule.severity = defaultSeverity(kind);
  queueBacktest();
  drawEditor();
}

function drawEditor() {
  const ed = alv.ed;
  if (!ed) return;
  const r = ed.rule;
  const [qa, qb] = quietParts(r.quiet);
  ed.btNode = el("span", {}, backtestText(ed.bt));
  const kinds = el("div", { class: "seg ed-kinds", role: "radiogroup", "aria-label": t("alerts.fields.kind") },
    ALERT_KINDS.map((k) => el("label", { class: "seg-opt" },
      el("input", { type: "radio", name: "rule-kind", value: k, ...(k === r.kind ? { checked: "" } : {}),
                    onchange: () => pickKind(k) }),
      icon(ALERT_KIND_ICON[k], 13), t(`alerts.kinds.${k}`))));
  const sevs = el("div", { class: "seg", role: "radiogroup", "aria-label": t("alerts.fields.severity") },
    ALERT_SEVERITIES.map((s) => el("label", { class: "seg-opt" },
      el("input", { type: "radio", name: "rule-sev", value: s, ...(s === r.severity ? { checked: "" } : {}),
                    onchange: () => { setRuleField("severity", s); drawEditor(); } }),
      el("span", { class: `dot ${SEV_TONE[s]}` }), t(`alerts.severity.${s}`))));
  const aside = el("aside", { class: "al-drawer", role: "dialog", "aria-modal": "true",
                              "aria-label": t(ed.id ? "alerts.editTitle" : "alerts.newTitle") },
    el("div", { class: "ed-head" }, el("span", { class: "t" }, t(ed.id ? "alerts.editTitle" : "alerts.newTitle")),
      ed.id ? el("span", { class: "id mono" }, ed.id) : "",
      el("button", { class: "btn btn-ghost", type: "button", "aria-label": t("common.close"), onclick: closeRule }, icon("x", 16))),
    el("div", { class: "ed-body" },
      ed.id ? "" : edField(t("alerts.fields.id"), edInput("id", { placeholder: "server-red" })),
      edField(t("alerts.fields.kind"), kinds),
      kindFields(r),
      edField(t(isAgentKind(r.kind) ? "alerts.fields.agentInstances" : "alerts.fields.instances"), instanceChips(r)),
      edField(t("alerts.fields.severity"), sevs),
      edGrid(edTime("quiet", 0, t("alerts.fields.quietFrom")), edTime("quiet", 1, t("alerts.fields.quietUntil"))),
      el("div", { class: "ed-note" }, r.quiet ? t("alerts.quietNote", { time: qb || qa }) : t("alerts.quietNone")),
      edGrid(r.kind === "change" ? el("div", { class: "ed-note" }, t("alerts.noRepeat"))  // a change has no reminder
        : edField(t("alerts.fields.repeat"), edInput("repeat_min", { num: true, placeholder: "0" }), t("alerts.repeatNote")),
             edField(t("alerts.fields.rate"), edInput("rate_limit_min", { num: true, placeholder: "10" }))),
      el("div", { class: "ed-backtest" }, icon("clock-counter-clockwise", 15), ed.btNode),
      ed.error ? el("p", { class: "ed-error", role: "alert" }, ed.error) : ""),
    el("div", { class: "ed-foot" },
      ed.id ? el("button", { class: "btn btn-ghost del", type: "button", disabled: ed.busy ? "" : null,
                             onclick: () => saveRule(true) }, icon("trash", 14), t("alerts.delete")) : "",
      el("button", { class: "btn btn-secondary", type: "button", style: "margin-left:auto", onclick: closeRule },
        t("common.confirm.cancel")),
      el("button", { class: "btn btn-primary", type: "button", disabled: ed.busy ? "" : null, onclick: () => saveRule(false) },
        icon("check", 14), t("alerts.save"))));
  const wrap = el("div", { class: "al-drawer-wrap" }, el("div", { class: "al-drawer-backdrop", onclick: closeRule }), aside);
  if (alv.node) alv.node.replaceWith(wrap); else $("#dialog-root").append(wrap);
  alv.node = wrap;
}

function diffLines(text) {  // a unified diff's own lines: no file names, no @@ (a removed "-- x" is "--- x" and stays)
  const out = [];
  let from = 0, to = 0;  // the lines the hunk still has on each side; outside one, "---" and "+++" are file names
  for (const l of String(text || "").split("\n")) {
    const hunk = /^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@/.exec(l);
    if (hunk) { [from, to] = [Number(hunk[1] ?? 1), Number(hunk[2] ?? 1)]; continue; }
    if (from <= 0 && to <= 0 && /^(---|\+\+\+) /.test(l)) continue;
    if (!l.startsWith("+") && !l.startsWith("\\")) from -= 1;
    if (!l.startsWith("-") && !l.startsWith("\\")) to -= 1;
    out.push(l);
  }
  return out;
}

function diffBlock(text) {  // a diff, a line each: added green, removed red (text only, never markup)
  return el("div", { class: "al-diff" }, diffLines(text)
    .map((l) => el("div", { class: l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "" }, l || " ")));
}

// Save or delete: the preview (the change in words, alerts.yaml's diff, its hash) → the dialog → apply with that hash;
// alerts.yaml changed in between → the server refuses (409) and the drawer says so, nothing written.
async function saveRule(remove) {
  const ed = alv.ed;
  if (!ed || ed.busy) return;
  const change = remove ? { delete: ed.id } : { rule: ed.rule };
  ed.busy = true;
  ed.error = "";
  drawEditor();
  try {
    const p = await api("/api/alerts/rules/preview", { method: "POST", body: JSON.stringify(change) });
    const ok = await confirmDialog({ instance: "box",  // the panel's own file: no typed "prod"
      title: t(remove ? "alerts.preview.deleteTitle" : "alerts.preview.title", { id: p.id }),
      body: el("div", {}, el("div", {}, p.words || ""), p.first_write ? el("div", { class: "ed-note" }, t("alerts.preview.firstWrite")) : "",
        p.changed === false ? el("div", { class: "ed-note" }, t("alerts.preview.unchanged")) : "", diffBlock(p.diff)),
      action: t(remove ? "alerts.delete" : "alerts.save") });
    if (ok === null) { ed.busy = false; ed.error = t("alerts.cancelled"); drawEditor(); return; }
    const out = await api("/api/alerts/rules/apply", { method: "POST", body: JSON.stringify({ ...change, hash: p.hash }) });
    showToast(t(remove ? "alerts.toast.deleted" : "alerts.toast.saved", { id: out.applied ? out.applied.id : p.id }));
    alv.data = out;
    closeRule();
    await renderAlerts();
  } catch (e) {
    if (e.message === "401") return;
    if (!alv.ed) return;
    ed.busy = false;
    ed.error = e.message;
    drawEditor();
  }
}

// --- v2.11 configure, restyled in v5.1 as the design draws it (design/v5/handoff/prototype/Configuration.dc.html) --
// Every write: preview (the diff) → the confirmation dialog (the diff; prod asks for "prod") → apply → the running
// services restart → the audit log. The outcome stays on the page (actionLine, the v2.10 review #1 rule).
const asText = (v) => v == null ? "" : Array.isArray(v) ? v.join(", ") : String(v);
const cfg = { view: null, edits: {}, preview: null, filter: "", group: null };
const sec = { text: {}, preview: {}, loaded: {} };  // loaded: the text and the files' hashes the card was loaded with
const promo = { chosen: new Set(), preview: null, data: null };
const secr = { view: null, history: [], open: null };
const hist = { entries: [], pick: 0, instance: null };

// undefined on dev (no dialog unless `always`); on prod the typed "prod", or null when cancelled
async function askConfirm(name, what, { always = false, body, action, diff } = {}) {
  if (name !== "prod" && !always) return undefined;
  return confirmDialog({ instance: name, title: what, action,
                         body: body ?? (name === "prod" ? t("actions.restartsOnProd", { what }) : ""),
                         diff: diff || [], typed: true });
}

const restartedText = (r) => Object.entries(r.restarted || {}).map(([s, x]) => `${s} ${x}`).join(" · ")
  || t("actions.nothingToRestart");
const changesDiff = (c) => Object.entries(c || {}).filter(([, v]) => Array.isArray(v))
  .map(([k, v]) => ({ k, from: asText(v[0]) || t("settings.defaultValue"), to: asText(v[1]) || t("settings.defaultValue") }));

function plural(key, n, vars) {  // the key, or its "One" twin when the count is 1 ("1 change", "2 changes")
  return t(n === 1 ? `${key}One` : key, vars);
}

// --- pure helpers (checked in node) ------------------------------------------------------------------------------
function settingMatches(s, filter) {
  const f = String(filter || "").trim().toLowerCase();
  return !f || s.key.toLowerCase().includes(f) || String(s.env || "").toLowerCase().includes(f)
    || String(s.description || "").toLowerCase().includes(f);
}

function plainGroups(groups) {  // the Settings view's groups: a secret lives in the Secrets view, never here
  return (groups || []).map((g) => ({ name: g.name, settings: g.settings.filter((s) => !s.secret) }))
    .filter((g) => g.settings.length);
}

function pendingSummary(edits, groups) {  // how many edits wait, and how many of them need a restart
  const all = (groups || []).flatMap((g) => g.settings);
  const keys = Object.keys(edits || {});
  return { n: keys.length, restart: keys.filter((k) => (all.find((s) => s.key === k) || {}).restart).length };
}

function numbered(entries) {  // the newest first, numbered from the oldest kept one (#1) up
  return (entries || []).map((e, i, all) => Object.assign({}, e, { id: all.length - i }));
}

function whenOf(ts) {  // a history stamp "20261119-221400Z" → "2026-11-19 22:14 UTC"; anything else as it is
  const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})\d{2}Z/.exec(String(ts || ""));
  return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]} UTC` : String(ts || "");
}

function entryDiff(changes, dflt) {  // a history entry's changes as diff lines; a secret is named only, never shown
  const out = [];
  for (const [k, v] of Object.entries(changes || {})) {
    if (Array.isArray(v)) {
      out.push({ sign: "-", text: `${k}: ${asText(v[0]) || dflt}` });
      out.push({ sign: "+", text: `${k}: ${asText(v[1]) || dflt}` });
    } else {
      out.push({ sign: " ", text: `${k}: ${v}` });
    }
  }
  return out;
}

function lastChanged(entries, key) {  // the newest history entry that touched `key` (its ts), or null
  const e = (entries || []).find((x) => x.changes && Object.prototype.hasOwnProperty.call(x.changes, key));
  return e ? e.ts : null;
}

// --- the shared write path ---------------------------------------------------------------------------------------
function previewBlock(p) {
  return el("div", { class: "preview" },
    p.problems.length ? el("ul", { class: "cfg-problems" }, p.problems.map((x) => el("li", {}, x))) : "",
    (p.notes || []).map((n) => el("p", { class: "note" }, n)),
    p.diff ? el("pre", { class: "diff" }, p.diff.split("\n").map((line) => el("div",
      { class: line.startsWith("+") && !line.startsWith("+++") ? "add" : line.startsWith("-") && !line.startsWith("---")
        ? "del" : line.startsWith("secrets.yaml") ? "add" : "" }, line))) : "");
}

async function runWrite(label, call) {  // the outcome stays on the page (the v2.10 review #1 rule)
  setAction(t("actions.running", { what: label }));
  try {
    const r = await call();
    setAction(t("actions.done", { what: label, restarted: restartedText(r) })
      + ((r.notes || []).length ? ` · ${r.notes.join(" ")}` : ""));
    showToast(t("actions.doneShort", { what: label }));
    return r;
  } catch (e) { setAction(t("actions.refused", { what: label, error: e.message }), true); return null; }
}

function toggleSwitch(on, label, onToggle, disabled = false) {
  return el("button", { class: `switch ${on ? "on" : ""}`.trim(), type: "button", role: "switch",
                        "aria-checked": on ? "true" : "false", "aria-label": label, disabled: disabled ? "" : null,
                        onclick: () => onToggle(!on) },
    el("span", { class: "knob" }));
}

// --- Settings ----------------------------------------------------------------------------------------------------
async function renderSettings() {
  const name = state.instance;
  if (!cfg.view || cfg.view.instance !== name) { cfg.edits = {}; cfg.preview = null; cfg.group = null; }
  cfg.view = await api(`/api/settings/${name}`);
  drawSettings();
}

function drawSettings() {
  const search = el("input", { class: "input", placeholder: t("settings.find"), "aria-label": t("settings.find"),
                               value: cfg.filter,
                               oninput: (ev) => { cfg.filter = ev.target.value; drawGroupList(); drawRows(); } });
  $("#settings").replaceChildren(el("div", { class: "cfg-settings" },
    el("div", { class: "cfg-groups" }, el("div", { class: "cfg-search" }, icon("magnifying-glass", 13), search),
      el("div", { id: "cfg-group-list" })),
    el("div", { class: "cfg-main" }, el("div", { id: "cfg-rows" }), el("div", { id: "settings-bar" }))));
  drawGroupList();
  drawRows();
  refreshBar();
}

function settingsGroups() {
  const groups = plainGroups(cfg.view.groups);
  if (!cfg.group || !groups.some((g) => g.name === cfg.group)) {
    const withEdit = groups.find((g) => g.settings.some((s) => s.key in cfg.edits));
    cfg.group = (withEdit || groups[0] || {}).name || null;
  }
  return groups;
}

function drawGroupList() {
  const groups = settingsGroups();
  const searching = cfg.filter.trim() !== "";
  $("#cfg-group-list").replaceChildren(...groups.map((g) => {
    const n = g.settings.filter((s) => settingMatches(s, cfg.filter)).length;
    const edited = g.settings.some((s) => s.key in cfg.edits);
    return el("button", { class: `cfg-group ${!searching && g.name === cfg.group ? "on" : ""} ${n ? "" : "none"}`.trim(),
                          type: "button", "aria-current": !searching && g.name === cfg.group ? "true" : null,
                          onclick: () => { cfg.group = g.name; cfg.filter = ""; drawSettings(); } },
      el("span", {}, g.name, edited ? el("span", { class: "edited-dot", title: t("settings.groupEdited") }) : ""),
      el("span", { class: "n" }, String(n)));
  }));
}

function drawRows() {
  const name = state.instance;
  const groups = settingsGroups();
  const f = cfg.filter.trim();
  const rows = f ? groups.flatMap((g) => g.settings.filter((s) => settingMatches(s, f)))
    : ((groups.find((g) => g.name === cfg.group) || {}).settings || []);
  const title = f ? t("settings.matches", { n: rows.length }) : (cfg.group || "");
  $("#cfg-rows").replaceChildren(
    el("div", { class: "cfg-title" }, el("h2", {}, title), el("span", {}, t("settings.file", { instance: name }))),
    rows.length ? el("div", { class: "cfg-table" },
      el("div", { class: "cfg-row head" }, el("span", {}, t("settings.columns.setting")),
        el("span", {}, t("settings.columns.value")), el("span", {}, t("settings.columns.default"))),
      rows.map(settingRow))
      : emptyState("magnifying-glass", t("settings.nothing", { q: f }), t("settings.nothingSub"), t("settings.clear"),
                   () => { cfg.filter = ""; drawSettings(); }));
}

function settingRow(s) {
  const pending = s.key in cfg.edits;
  const shown = pending ? (cfg.edits[s.key] ?? asText(s.default)) : asText(s.value);
  const outside = ((cfg.view && cfg.view.outside) || {})[s.key];  // v5.4: changed outside the panel since it wrote it
  const head = el("div", { class: "cfg-key" },
    el("div", { class: "line" }, el("span", { class: "k" }, s.key),
      s.restart ? el("span", { class: "cfg-badge" }, icon("arrow-clockwise", 11), t("settings.needsRestart")) : "",
      outside ? el("span", { class: "cfg-badge outside", title: t("settings.changedOutsideTitle", { ts: outside }) },
        icon("file-dashed", 11), t("settings.changedOutside", { time: shortTime(outside, new Date()) })) : ""),
    el("span", { class: "d" }, s.description), el("span", { class: "env" }, s.env || ""));
  let control;
  if (s.container) {
    control = el("span", { class: "cfg-note" }, asText(s.value) ? `${asText(s.value)} — ${s.container}` : s.container);
  } else if (s.type === "bool") {
    control = toggleSwitch(shown === "true", s.key, (on) => editSetting(s, on ? "true" : "false"));
  } else if (s.type === "enum") {
    const choices = [...s.choices];
    if (!choices.includes(shown)) choices.unshift(shown);
    control = el("select", { class: "input mono", "aria-label": s.key,
                             onchange: (ev) => editSetting(s, ev.target.value) },
      choices.map((c) => el("option", { value: c, selected: c === shown ? "" : null }, c)));
  } else {
    control = el("input", { class: "input mono", value: shown, placeholder: asText(s.default), "aria-label": s.key,
                            onchange: (ev) => editSetting(s, ev.target.value) });
  }
  const backToDefault = pending && cfg.edits[s.key] === null;
  const canReset = !s.container && s.source === "settings.yaml" && !backToDefault;
  return el("div", { class: `cfg-row ${pending ? "edited" : ""}`.trim(), "data-key": s.key }, head,
    el("div", { class: "cfg-value" }, control),
    el("div", { class: "cfg-default" },
      el("span", {}, t("settings.default", { value: asText(s.default) || "—" })),
      backToDefault ? el("span", { class: "back" }, t("settings.backToDefault")) : "",
      canReset ? el("button", { class: "btn btn-ghost", type: "button", onclick: () => editSetting(s, null) },
        t("settings.resetToDefault")) : ""));
}

function editSetting(s, value) {  // null = back to the default (the line removed from settings.yaml)
  const unchanged = value === null ? s.source === "default" : value === asText(s.value);
  if (unchanged) {
    delete cfg.edits[s.key];
  } else {
    cfg.edits[s.key] = value;
  }
  cfg.preview = null;
  drawRows();
  drawGroupList();
  refreshBar();
}

function settingsBar() {
  const name = state.instance, v = cfg.view;
  const sum = pendingSummary(cfg.edits, plainGroups(v.groups));
  const text = !sum.n ? t("settings.none", { instance: name }) : plural("settings.pending", sum.n, { n: sum.n })
    + (sum.restart ? ` · ${plural("settings.restart", sum.restart, { r: sum.restart, instance: name })}` : "");
  return el("div", { id: "settings-bar", class: "cfg-bar" },
    el("div", { class: "line" },
      el("span", { class: `txt ${sum.n ? "on" : ""}`.trim() }, text),
      el("button", { class: "btn btn-secondary", type: "button", disabled: sum.n ? null : "", onclick: discardSettings },
        t("common.discard")),
      el("button", { class: `btn btn-primary ${name === "prod" ? "btn-confirm-prod" : ""}`.trim(), type: "button",
                     disabled: sum.n ? null : "", onclick: reviewSettings }, icon("git-diff", 14), t("settings.review"))),
    v.deploy_busy ? el("p", { class: "cfg-warn" }, t("settings.deployBusy")) : "",
    v.problems.length ? el("ul", { class: "cfg-problems" },
      v.problems.map((x) => el("li", {}, t("settings.problemNow", { problem: x })))) : "",
    cfg.preview && !cfg.preview.ok ? previewBlock(cfg.preview) : "",
    actionLine());
}

function refreshBar() {
  const bar = $("#settings-bar");
  if (bar) bar.replaceWith(settingsBar());
}

function discardSettings() {
  cfg.edits = {};
  cfg.preview = null;
  drawSettings();
}

async function reviewSettings() {  // "Review the diff and apply": the preview, then the dialog with its diff
  await previewSettings();
  if (cfg.preview && cfg.preview.ok) await applySettings();
}

async function previewSettings() {
  try {
    cfg.preview = await api(`/api/settings/${state.instance}/preview`, { method: "POST",
                                                                        body: JSON.stringify({ changes: cfg.edits }) });
  } catch (e) { cfg.preview = null; setAction(t("actions.previewRefused", { error: e.message }), true); }
  refreshBar();
}

async function applySettings() {
  const name = state.instance, keys = Object.keys(cfg.edits).join(", ");
  const what = t("actions.applySettings", { keys, instance: name });
  const sum = pendingSummary(cfg.edits, plainGroups(cfg.view.groups));
  // previewed and confirmed on dev too: the dialog is where the diff is reviewed; prod also asks for "prod"
  const confirm = await askConfirm(name, plural("settings.applyTitle", sum.n, { n: sum.n, instance: name }), {
    always: true, action: t("common.apply"), diff: changesDiff(cfg.preview && cfg.preview.changes),
    body: t(sum.restart ? "settings.applyBodyRestart" : "settings.applyBody", { instance: name }) });
  if (confirm === null) { setAction(t("actions.cancelled", { what }), true); return; }
  const r = await runWrite(what, () => api(`/api/settings/${name}/apply`, { method: "POST",
    body: JSON.stringify({ changes: cfg.edits, hashes: cfg.preview.hashes, confirm }) }));
  if (r) { cfg.edits = {}; cfg.preview = null; }
  renderSettings();
}

// --- Secrets -----------------------------------------------------------------------------------------------------
async function renderSecrets() {
  const name = state.instance;
  if (secr.instance !== name) { secr.open = null; secr.instance = name; }
  const [view, history] = await Promise.all([api(`/api/settings/${name}`),
                                             api(`/api/history/${name}?limit=200`).catch(() => ({ entries: [] }))]);
  secr.view = view;
  secr.history = history.entries || [];
  drawSecrets();
}

function drawSecrets() {
  const name = state.instance;
  const secrets = secr.view.groups.flatMap((g) => g.settings).filter((s) => s.secret);
  const cols = ["name", "state", "last4", "usedFor", "changed", "actions"];
  $("#secrets").replaceChildren(el("div", { class: "cfg-secrets" },
    el("div", { class: "cfg-info" }, icon("lock-key", 16), el("span", {}, t("secrets.note", { instance: name }))),
    secr.view.deploy_busy ? el("p", { class: "cfg-warn" }, t("settings.deployBusy")) : "",
    el("div", { class: "cfg-scroll" }, el("div", { class: "sec-table" },
      el("div", { class: "sec-grid head" }, cols.map((k) => el("span", {}, t(`secrets.columns.${k}`)))),
      secrets.map(secretRow))),
    actionLine()));
  const input = $("#secrets input[type=password]");
  if (input) input.focus();
}

function secretRow(s) {
  const open = secr.open === s.key;
  const changed = lastChanged(secr.history, s.key);
  const close = () => { secr.open = null; drawSecrets(); };
  // a new value goes one way: a password field, never filled from the page, cleared after the save
  const input = open ? el("input", { class: "input mono", type: "password", autocomplete: "off", spellcheck: "false",
                                     placeholder: t("secrets.paste"), "aria-label": t("secrets.newValue", { key: s.key }),
                                     onkeydown: (ev) => {
                                       if (ev.key === "Enter") { ev.preventDefault(); saveSecret(s.key, input); }
                                       else if (ev.key === "Escape") { ev.preventDefault(); close(); }
                                     } }) : null;
  return el("div", { class: `sec-row ${open ? "open" : ""}`.trim() },
    el("div", { class: "sec-grid" },
      el("span", { class: "k" }, s.key),
      el("span", { class: `st ${s.set ? "on" : ""}`.trim() }, icon(s.set ? "check-circle" : "circle-dashed", 14),
        t(s.set ? "secrets.set" : "secrets.unset")),
      el("span", { class: "mono" }, s.set && s.last4 ? `···${s.last4}` : "—"),
      el("span", { class: "d", title: s.description }, s.description),
      el("span", { class: "mono when" }, changed ? whenOf(changed) : "—"),
      el("div", { class: "acts" },
        el("button", { class: "btn btn-secondary", type: "button", "aria-expanded": open ? "true" : "false",
                       onclick: () => { secr.open = open ? null : s.key; drawSecrets(); } },
          t(s.set ? "secrets.rotate" : "secrets.setAction")),
        el("button", { class: "btn btn-ghost", type: "button", disabled: s.set ? null : "",
                       onclick: () => clearSecret(s.key) }, t("secrets.clear")))),
    open ? el("div", { class: "sec-edit" }, input,
      el("button", { class: `btn btn-primary ${state.instance === "prod" ? "btn-confirm-prod" : ""}`.trim(),
                     type: "button", onclick: () => saveSecret(s.key, input) }, t("common.save")),
      el("button", { class: "btn btn-ghost", type: "button", onclick: close }, t("common.confirm.cancel")),
      el("span", { class: "note" }, t(s.key === "server.token" ? "secrets.noteServerToken" : "secrets.noteRestarts")))
      : "");
}

async function saveSecret(key, input) {
  const name = state.instance, value = input.value;
  const what = t("actions.setSecret", { key, instance: name });
  if (!value) { setAction(t("actions.typeFirst", { key }), true); return; }
  const confirm = await askConfirm(name, t("secrets.setTitle", { key }));
  if (confirm === null) { setAction(t("actions.cancelled", { what }), true); return; }
  input.value = "";
  const r = await runWrite(what, () => api(`/api/secrets/${name}`, { method: "POST",
    body: JSON.stringify({ key, value, confirm }) }));
  if (r) secr.open = null;
  renderSecrets();
}

async function clearSecret(key) {
  const name = state.instance;
  const what = t("actions.clearSecret", { key, instance: name });
  const confirm = await askConfirm(name, t("secrets.clearTitle", { key }), { always: true, action: t("secrets.clear"),
                                                                           body: t("secrets.clearBody", { key, instance: name }) });
  if (confirm === null) { setAction(t("actions.cancelled", { what }), true); return; }
  await runWrite(what, () => api(`/api/secrets/${name}`, { method: "POST",
    body: JSON.stringify({ key, clear: true, confirm }) }));
  renderSecrets();
}

// --- Config history ----------------------------------------------------------------------------------------------
const ACTIONS = { settings: "configHistory.actions.settings", secret: "configHistory.actions.secret",
                  rollback: "configHistory.actions.rollback", section: "configHistory.actions.section",
                  promote: "configHistory.actions.promote", "text save": "configHistory.actions.textSave",
                  "text reset": "configHistory.actions.textReset", "text keep": "configHistory.actions.textKeep",
                  "text copy": "configHistory.actions.textCopy" };

function entryLabel(e) {
  if (e.action === "rollback" && e.of) return t("configHistory.rollbackOf", { when: whenOf(e.of) });
  return ACTIONS[e.action] ? t(ACTIONS[e.action]) : (e.action || "");
}

function entrySummary(e) {
  const label = entryLabel(e);
  if (e.action === "rollback" && e.of) return label;
  const what = e.target || Object.keys(e.changes || {}).join(", ");
  return what ? `${label} · ${what}` : label;
}

async function renderHistory() {
  const name = state.instance;
  if (hist.instance !== name) { hist.pick = 0; hist.instance = name; }
  const data = await api(`/api/history/${name}`);
  hist.entries = numbered(data.entries);
  drawHistory();
}

function drawHistory() {
  const name = state.instance, list = hist.entries;
  if (!list.length) {
    $("#history").replaceChildren(emptyState("clock-counter-clockwise", t("configHistory.emptyTitle"),
                                             t("configHistory.emptySub", { instance: name })), actionLine());
    return;
  }
  const pick = Math.min(hist.pick, list.length - 1);
  const cur = list[pick];
  $("#history").replaceChildren(el("div", { class: "cfg-history" },
    el("div", { class: "hist-list" }, list.map((e, i) => el("button", {
      class: `hist-item ${i === pick ? "on" : ""}`.trim(), type: "button", "aria-current": i === pick ? "true" : null,
      onclick: () => { hist.pick = i; drawHistory(); } },
      el("span", { class: "id" }, `#${e.id}`),
      el("span", { class: "txt" }, el("span", { class: "s" }, entrySummary(e)),
        el("span", { class: "m" }, el("span", {}, whenOf(e.ts)), el("span", {}, (e.files || []).join(", "))))))),
    el("div", { class: "hist-panel" },
      el("div", { class: "head" }, el("span", { class: "id" }, `#${cur.id}`), el("span", { class: "s" }, entrySummary(cur)),
        el("button", { class: `btn btn-primary ${name === "prod" ? "btn-confirm-prod" : ""}`.trim(), type: "button",
                       onclick: () => rollback(name, cur.ts) }, icon("arrow-counter-clockwise", 14),
          t("configHistory.rollback", { id: cur.id }))),
      el("div", { class: "meta" }, `${whenOf(cur.ts)} · ${(cur.files || []).join(", ") || "—"}`),
      el("div", { class: "hist-diff" }, entryDiff(cur.changes, t("settings.defaultValue")).map((d) => el("div",
        { class: `ln ${d.sign === "+" ? "add" : d.sign === "-" ? "del" : ""}`.trim() },
        el("span", {}, d.sign), el("span", {}, d.text)))),
      el("p", { class: "hint" }, t("configHistory.hint")))),
    actionLine());
}

async function rollback(name, ts) {  // preview first: a file goes back whole, later changes to it too (review #1)
  const what = t("actions.rollback", { when: whenOf(ts), instance: name });
  let p;
  try { p = await api(`/api/history/${name}/${ts}/preview`, { method: "POST", body: "{}" }); }
  catch (e) { setAction(t("actions.refused", { what, error: e.message }), true); return; }
  if (!p.ok) { setAction(t("actions.refused", { what, error: p.problems.join("; ") }), true); return; }
  const words = [t("configHistory.rollbackBody", { instance: name }), ...(p.notes || [])];
  const text = p.hashes && "copy" in p.hashes;  // v5.6: one of her texts — its diff, line by line
  const body = text ? el("div", { class: "tx-plan" }, words.map((w) => el("div", {}, w)), diffBlock(p.diff)) : words.join("\n");
  // previewed and confirmed on dev too: the dialog shows the changes and the later ones a file takes back with it
  const confirm = await askConfirm(name, t("configHistory.rollbackTitle", { when: whenOf(ts) }), {
    always: true, body, action: t("configHistory.rollbackAction"), diff: changesDiff(p.changes) });
  if (confirm === null) { setAction(t("actions.cancelled", { what }), true); return; }
  await runWrite(what, () => api(`/api/history/${name}/${ts}/rollback`, { method: "POST",
    body: JSON.stringify({ confirm, hashes: p.hashes }) }));
  hist.pick = 0;
  renderHistory();
}

// --- Promote -----------------------------------------------------------------------------------------------------
async function renderPromote() {
  promo.data = await api("/api/promote");
  const keys = new Set(promo.data.differences.map((d) => d.key));
  for (const k of [...promo.chosen]) if (!keys.has(k)) promo.chosen.delete(k);
  drawPromote();
}

function drawPromote() {
  const diffs = promo.data.differences;
  const picked = diffs.filter((d) => promo.chosen.has(d.key)).length;
  const p = promo.preview;
  const head = el("div", { class: "promo-head" }, el("span", { class: "inst-tag" }, "dev"), icon("arrow-right", 13),
    el("span", { class: "inst-tag prod" }, "prod"),
    el("span", { class: "intro" }, plural("promote.intro", diffs.length, { n: diffs.length })),
    el("span", { class: "images" }, t("promote.imagesNote")));
  if (!diffs.length) {
    $("#promote").replaceChildren(el("div", { class: "cfg-promote" }, head,
      emptyState("check-circle", t("promote.agreeTitle"), t("promote.agreeSub"))), actionLine());
    return;
  }
  const value = (v) => asText(v) || t("settings.defaultValue");
  $("#promote").replaceChildren(el("div", { class: "cfg-promote" }, head,
    el("div", { class: "cfg-scroll" }, el("div", { class: "promo-table" },
      el("div", { class: "promo-row head" }, el("span", {}), el("span", {}, t("promote.columns.setting")),
        el("span", {}, t("promote.columns.dev")), el("span", {}, t("promote.columns.prod")), el("span", {})),
      diffs.map((d) => {
        const on = promo.chosen.has(d.key);
        return el("label", { class: `promo-row ${on ? "on" : ""}`.trim() },
          el("input", { type: "checkbox", checked: on ? "" : null, onchange: (ev) => {
            if (ev.target.checked) promo.chosen.add(d.key); else promo.chosen.delete(d.key);
            promo.preview = null;
            drawPromote();
          } }),
          el("span", { class: "k" }, d.key), el("span", { class: "dev" }, value(d.source)),
          el("span", { class: "prodv" }, value(d.target)),
          el("span", { class: "note" }, d.source === "(section)" || d.target === "(section)" ? t("promote.section") : ""));
      }))),
    el("div", { class: "promo-foot" },
      el("span", {}, t("promote.picked", { n: picked, total: diffs.length })),
      el("button", { class: "btn btn-primary btn-confirm-prod", type: "button", disabled: picked ? null : "",
                     onclick: reviewPromote }, icon("arrow-fat-lines-up", 14), t("promote.action"))),
    p && !p.ok ? previewBlock(p) : "", actionLine()));
}

async function reviewPromote() {  // "Review and promote to prod": the preview, then the typed confirmation
  await previewPromote();
  if (promo.preview && promo.preview.ok) await applyPromote();
}

async function previewPromote() {
  try {
    promo.preview = await api("/api/promote/preview", { method: "POST",
                                                        body: JSON.stringify({ keys: [...promo.chosen] }) });
  } catch (e) { promo.preview = null; setAction(t("actions.previewRefused", { error: e.message }), true); }
  drawPromote();
}

async function applyPromote() {
  const keys = [...promo.chosen];
  const what = t("actions.promote", { keys: keys.join(", ") });
  const confirm = await askConfirm("prod", plural("promote.title", keys.length, { n: keys.length }), {
    action: t("promote.confirm"), body: t("promote.body"), diff: changesDiff(promo.preview && promo.preview.changes) });
  if (confirm === null) { setAction(t("actions.cancelled", { what }), true); return; }
  const r = await runWrite(what, () => api("/api/promote/apply", { method: "POST",
    body: JSON.stringify({ keys, hashes: promo.preview.hashes, confirm }) }));
  if (r) { promo.chosen.clear(); promo.preview = null; }
  renderPromote();
}

// --- the schedule and models sections (YAML, as in v2.11 — their forms are v5.5) ---------------------------------
function mergedView(s, merged) {
  if (s === "schedule") {
    const when = (r) => ["at", "between", "every", "idle", "cron"].filter((k) => r[k] != null)
      .map((k) => `${k} ${asText(r[k])}`).join(" ") + (r.days ? ` · ${asText(r.days)}` : "");
    return el("table", {}, el("tr", {}, ["name", "directive", "when", "on"].map((h) => el("th", {}, t(`sections.columns.${h}`)))),
      merged.map((r) => el("tr", {}, el("td", {}, r.name ?? ""), el("td", {}, r.directive ?? ""), el("td", {}, when(r)),
        el("td", {}, badge(r.enabled === false ? "off" : "green", t(r.enabled === false ? "sections.off" : "sections.on"))))));
  }
  const roles = ["provider", "reply", "think", "mood", "housekeeping", "voice"];
  return el("table", {}, el("tr", {}, ["profile", ...roles].map((h) => el("th", {}, t(`sections.columns.${h}`)))),
    Object.entries(merged.profiles).map(([n, p]) => el("tr", {}, el("td", {}, n), roles.map((k) => el("td", {}, p[k] || "—")))));
}

async function sectionCard(name, s) {  // one section's YAML editor: the schedule's view, and the Models view's Advanced
  const data = await api(`/api/sections/${name}/${s}`);
  const k = `${name}/${s}`;
  const was = sec.loaded[k];
  if (!was || sec.text[k] === was.text) {  // unedited: the file as it is now — a form's save shows here (review #4)
    if (was && was.text !== data.text) sec.preview[k] = null;
    sec.text[k] = data.text;
    sec.loaded[k] = { text: data.text, hashes: data.hashes };
  }
  const ta = el("textarea", { rows: "10", spellcheck: "false", placeholder: t(`sections.${s}.placeholder`),
                              "aria-label": t(`sections.${s}.title`, { instance: name }),
                              oninput: (ev) => { sec.text[k] = ev.target.value; sec.preview[k] = null; } });
  ta.value = sec.text[k];
  const p = sec.preview[k];
  return el("div", { class: `card ${name === "prod" ? "prod" : ""}` },
    el("h2", {}, t(`sections.${s}.title`, { instance: name })),
    el("p", { class: "muted" }, t(`sections.${s}.help`)),
    ta,
    el("div", { class: "controls" },
      el("button", { onclick: () => previewSection(k, s) }, t("sections.preview")),
      el("button", { class: name === "prod" ? "danger" : "primary", disabled: p && p.ok ? null : "",
                     onclick: () => applySection(k, s) }, t(name === "prod" ? "sections.applyProd" : "sections.apply"))),
    p ? previewBlock(p) : "",
    el("h2", {}, t("sections.merged")), mergedView(s, data.merged));
}

async function previewSection(k, s) {  // on the instance the card was loaded for (review #5), never the switcher's
  const name = k.split("/")[0];
  try {
    sec.preview[k] = await api(`/api/sections/${name}/${s}/preview`, { method: "POST",
                                                                      body: JSON.stringify({ text: sec.text[k] }) });
  } catch (e) { setAction(t("actions.previewRefused", { error: e.message }), true); }
  refresh();  // the view it was shown in: the schedule's, or the Models view's Advanced · YAML
}

// A schedule or models save on prod keeps the typed "prod" (a plan, like a setting), its diff in the dialog. It goes
// to the instance the card was loaded for, with the hashes of the files the edit began from: a change made elsewhere
// since (a form's save) refuses it — "the settings changed" — instead of being written over (review #4, #5).
async function applySection(k, s) {
  const name = k.split("/")[0];
  const what = t("actions.applySection", { section: s, instance: name });
  const title = t("sections.applyTitle", { section: s });
  const confirm = await askConfirm(name, title, { body: el("div", {},
    el("div", {}, name === "prod" ? t("actions.restartsOnProd", { what: title }) : ""),
    diffBlock((sec.preview[k] || {}).diff)) });
  if (confirm === null) { setAction(t("actions.cancelled", { what }), true); return; }
  const r = await runWrite(what, () => api(`/api/sections/${name}/${s}/apply`, { method: "POST",
    body: JSON.stringify({ text: sec.text[k], hashes: (sec.loaded[k] || sec.preview[k]).hashes, confirm }) }));
  if (r) { delete sec.text[k]; delete sec.preview[k]; delete sec.loaded[k]; }
  refresh();
}

// --- the Texts view (v5.6 LUMI-369, design/v5/handoff/prototype/Texts.dc.html) ------------------------------------------
// One instance (the switcher; prod red): her editable texts (/api/agents/<agent>/<instance>/texts, LUMI-368) — the file
// list with each one's mark (the release's, changed here, drifted, an unsaved edit), the opened file's size, tokens and
// their change since the release, and a full-height editor. While he types, the file's own loader checks the text and the
// figures follow; "Diff before saving" shows what a save would change; the history strip rolls a change back. A drifted
// file shows both differences and its three ways out. Every change is a plan: its diff in the dialog (prod: the typed
// "prod"), then the write and the restart it needs. An unsaved edit is kept per instance and file until it is saved or
// discarded — opening another file, another instance or another view never drops it; closing the tab asks first.
const TEXT_CHECK_MS = 400;  // the live check waits for the typing to pause
const tv = { instance: null, data: null, path: null, file: null, drafts: {}, live: null, strip: null, diff: null,
             diffError: null, timer: null, msg: null, busy: false, reads: 0, nodes: {}, marks: {}, layout: null, area: null,
             areaKey: null, areaText: null };

const textsPath = (name) => `/api/agents/${state.agent}/${name}/texts`;
const kb = (n) => n == null ? "—" : `${(n / 1024).toFixed(1)} KB`;
const signed = (n) => `${n < 0 ? "−" : "+"}${Math.abs(n).toLocaleString("en-US")}`;
const sameHashes = (a, b, of = ["copy", "base", "release"]) => !!a && !!b && of.every((k) => a[k] === b[k]);

function draftKey(path = tv.path, name = tv.instance) { return `${state.agent}|${name}|${path}`; }

function textDraft() { return tv.drafts[draftKey()] || null; }

function textChanged() {  // the opened file, or its release, changed after the edit began: a save would write over it
  const d = textDraft();
  return !!(d && tv.file && tv.file.release !== null && !sameHashes(d.hashes, tv.file.hashes));
}

function textMark(row) {
  if (row.broken) return el("span", { class: "tx-mark bad" }, t("texts.notUsed"));
  return el("span", { class: `tx-mark ${row.state === "changed" ? "changed" : ""}`.trim() },
    t(row.state === "changed" ? "texts.changedHere" : "texts.release"));
}

function textMarks(f) {  // a row's marks, redrawn alone while he types
  return tv.marks[f.path] = el("span", { class: "marks" }, textMark(f),
    f.drifted ? el("span", { class: "tx-mark drifted" }, icon("git-fork", 11), t("texts.drifted")) : "",
    tv.drafts[draftKey(f.path)] ? el("span", { class: "tx-mark unsaved" }, t("texts.unsaved")) : "",
    el("span", { class: "size" }, kb(f.size)));
}

function textList() {
  return el("nav", { class: "tx-list", "aria-label": t("texts.files") },
    el("div", { class: "tx-h" }, t("texts.files")),
    ((tv.data && tv.data.files) || []).map((f) => el("button", {
      class: `tx-file ${f.path === tv.path ? "on" : ""} ${f.unread ? "unread" : ""}`.replace(/\s+/g, " ").trim(),
      type: "button", "data-path": f.path, "aria-current": f.path === tv.path ? "true" : null,
      title: f.broken ? t("texts.broken", { why: f.broken }) : f.unread ? t("texts.unread", { why: f.unread }) : null,
      onclick: () => openText(f.path) },
      el("span", { class: "path" }, f.path), textMarks(f))));
}

function textHead() {
  const f = tv.file, name = tv.instance;
  if (!f) return el("div", { class: "tx-head" }, el("span", { class: "path" }, tv.path || ""));
  const now = textDraft() && tv.live && !tv.live.error ? tv.live : f;  // the edit's figures once it is checked
  const own = f.state === "changed";
  const button = (iconName, label, onclick, on) => el("button", { class: "btn btn-secondary", type: "button", onclick,
                                                                  disabled: on && !tv.busy ? null : "" },
                                                      icon(iconName, 13), label);
  return el("div", { class: "tx-head" },
    el("span", { class: "path" }, f.path), textMark(f),
    now.tokens == null ? "" : el("span", { class: "figures" },
      `${kb(now.size)} · ${t("texts.tokens", { n: now.tokens.toLocaleString("en-US") })}`),
    now.tokens_change == null || (!own && !(textDraft() && tv.live)) ? "" : el("span", { class: "tx-delta" },
      t("texts.delta", { n: signed(now.tokens_change) })),
    el("span", { class: "acts" },
      button("arrow-counter-clockwise", t("texts.resetRelease"), resetText, f.state !== "release"),
      name === "dev" ? button("copy", t("texts.copyTo", { instance: "prod" }), copyTextToProd, own) : "",
      button("file-arrow-down", t("texts.patch"), downloadPatch, own)),
    el("span", { class: "use" }, t("texts.use", { use: f.use })));
}

function textNotes() {  // what stands between this file and her: Docker, an old container, a switch that is off
  const d = tv.data || {}, f = tv.file, name = tv.instance;
  const note = (text, tone = "warn") => el("p", { class: `tx-note ${tone}` }, icon("warning", 14), el("span", {}, text));
  return el("div", { class: "tx-notes" },
    d.docker ? note(t("texts.noDocker", { instance: name, error: d.docker }), "bad") : "",
    d.mounted === false ? note(t("texts.notMounted", { instance: name }), "bad") : "",
    d.settings_problem ? note(t("texts.settingsProblem", { instance: name, error: d.settings_problem }), "bad") : "",
    d.deploy_busy ? note(t("settings.deployBusy")) : "",
    f && f.broken ? note(t("texts.broken", { why: f.broken }), "bad") : "",
    f && f.unread ? note(t("texts.unread", { why: f.unread })) : "",
    f && f.state === "changed" && f.base === null ? el("p", { class: "tx-note" }, icon("info", 14),
      el("span", {}, t("texts.noBase")), el("button", { class: "btn btn-secondary", type: "button", onclick: keepText,
                                                        disabled: tv.busy ? "" : null }, t("texts.compareFromNow"))) : "");
}

function driftPanel() {
  const f = tv.file, d = textDraft();
  if (!f || !f.drifted) return el("div", { hidden: "" });
  const button = (label, onclick, primary) => el("button", { class: `btn ${primary ? "btn-primary" : "btn-secondary"}`,
    type: "button", onclick, disabled: tv.busy ? "" : null }, label);
  const column = (title, text) => el("div", { class: "col" }, el("span", { class: "t" }, title), diffBlock(text));
  return el("div", { class: "tx-drift" },
    el("div", { class: "line" }, icon("git-fork", 15), el("span", {}, t("texts.driftLine", { base: f.base }))),
    el("div", { class: "cols" }, column(t("texts.releaseChanged", { release: f.release }), f.release_changed),
      column(t("texts.yoursChanged"), f.yours_changed)),
    el("div", { class: "acts" }, button(t("texts.takeRelease"), resetText), button(t("texts.keepMine"), keepText),
      d && d.merge ? el("span", { class: "merging" }, t("texts.merging"))
        : button(t("texts.mergeByHand"), mergeText, true)));
}

function historyStrip() {
  const f = tv.file;
  if (!f.history.length) return el("p", { class: "dim" }, t("texts.noHistory"));
  return f.history.map((e) => el("div", { class: "tx-entry" },
    el("span", { class: "when" }, whenOf(e.ts)), el("span", { class: "what" }, entryLabel(e)),
    el("span", { class: "dim" }, Object.values(e.changes || {}).join(", ")),
    el("button", { class: "btn btn-secondary", type: "button", disabled: tv.busy ? "" : null,
                   onclick: () => rollbackText(e) }, icon("arrow-counter-clockwise", 12), t("configHistory.rollbackAction"))));
}

function textStrip() {
  const f = tv.file, d = textDraft();
  if (!f || !tv.strip) return el("div", { hidden: "" });
  if (tv.strip === "history") return el("div", { class: "tx-strip" }, el("div", { class: "t" }, t("texts.history")), historyStrip());
  const says = (text) => el("p", { class: "dim" }, text);
  if (d) {
    return el("div", { class: `tx-strip ${tv.live ? "" : "stale"}`.trim() }, el("div", { class: "t" }, t("texts.editDiff")),
      tv.diffError ? says(t("texts.diffFailed", { error: tv.diffError })) : tv.diff === null ? says(t("texts.checking"))
        : tv.diff ? diffBlock(tv.diff) : says(t("texts.noChange")));
  }
  return el("div", { class: "tx-strip" }, f.release === null ? says(t("texts.noReleaseDiff"))
    : f.since_release ? [el("div", { class: "t" }, t("texts.sinceRelease", { release: f.release })), diffBlock(f.since_release)]
      : says(t("texts.noChange")));
}

function checkLine() {
  const f = tv.file, d = textDraft();
  const line = (tone, iconName, text) => el("span", { class: `tx-check ${tone}` }, icon(iconName, 14), el("span", {}, text));
  if (textChanged()) return line("bad", "warning-circle", t("texts.changedSince", { instance: tv.instance }));
  if (d && !tv.live) return line("", "circle-notch", t("texts.checking"));
  if (d && tv.live.error) return line("bad", "warning-circle", t("texts.checkFailed", { error: tv.live.error }));
  const c = d ? tv.live.check : f.check;
  if (!c) return line("", "circle-dashed", "");
  if (!c.ok) return line("bad", "x-circle", t("texts.checkRefused", { why: c.problems.join("; ") }));
  if (c.warnings.length) return line("warn", "warning", t("texts.checkWarned", { found: c.found, why: c.warnings.join("; ") }));
  return line("", "check-circle", t("texts.checkPassed", { found: c.found }));
}

function canSaveText() {  // an edit (or a merge) whose check didn't refuse it; a failed check leaves it to the server
  const d = textDraft();
  return !!(d && !tv.busy && tv.live && (tv.live.error || tv.live.check.ok) && !textChanged() && tv.file.release !== null);
}

function textFoot() {
  const f = tv.file, d = textDraft();
  if (!f || (f.text === null && !d)) return el("div", { class: "tx-foot" }, tv.msg ? textMsg() : "");
  const strip = (id, iconName, label) => el("button", { class: `btn btn-secondary ${tv.strip === id ? "on" : ""}`.trim(),
    type: "button", "aria-pressed": tv.strip === id ? "true" : "false", onclick: () => toggleStrip(id) }, icon(iconName, 13), label);
  return el("div", { class: "tx-foot" }, checkLine(), tv.msg ? textMsg() : "",
    el("span", { class: "acts" },
      strip("history", "clock-counter-clockwise", t("texts.historyButton", { n: f.history.length })),
      strip("diff", "git-diff", t(tv.strip === "diff" ? "texts.hideDiff" : "texts.diff")),
      d ? el("button", { class: "btn btn-secondary", type: "button", onclick: discardText, disabled: tv.busy ? "" : null },
        t("texts.discard")) : "",
      el("button", { class: `btn btn-primary ${tv.instance === "prod" ? "btn-confirm-prod" : ""}`.trim(), type: "button",
                     disabled: canSaveText() ? null : "", onclick: saveText }, icon("check", 13), t("texts.save"))));
}

function textMsg() { return el("span", { class: `tx-msg ${tv.msg.error ? "error" : ""}`.trim(), role: "status" }, tv.msg.text); }

const TEXT_PARTS = { list: textList, head: textHead, notes: textNotes, drift: driftPanel, strip: textStrip, foot: textFoot };

const scrolled = (node) => [node, ...node.querySelectorAll(".al-diff")];

function drawTextParts(names = Object.keys(TEXT_PARTS), sameFile = true) {  // all but the editor; each keeps its scroll
  for (const k of names) {
    const old = tv.nodes[k];
    if (!old) return;
    const tops = sameFile || k === "list" ? scrolled(old).map((n) => n.scrollTop) : [];
    const node = tv.nodes[k] = TEXT_PARTS[k]();
    old.replaceWith(node);
    scrolled(node).forEach((n, i) => { if (tops[i]) n.scrollTop = tops[i]; });
  }
}

function areaKind() {
  if (!tv.file) return tv.msg ? "failed" : "loading";
  return tv.file.text === null && !textDraft() ? "none" : "editor";
}

function textArea(kind) {
  if (kind === "failed") return el("div", { hidden: "" });
  if (kind === "loading") {
    return el("div", { class: "tx-area dim" }, t("common.loading", { view: tv.path, instance: tv.instance }));
  }
  if (kind === "none") return el("div", { class: "tx-area dim" }, t("texts.noText"));
  return el("textarea", { class: "tx-area", lang: "uk", spellcheck: "false", "aria-label": t("texts.editor", { path: tv.path }),
                          oninput: (ev) => typeText(ev.target.value) });
}

function drawTexts() {  // the editor's element stays while one file is open, with its cursor, its scroll and the focus
  if (!tv.data || tv.instance !== state.instance) return;  // an action that ends after a switch draws nothing
  const kind = areaKind(), key = `${draftKey()}|${kind}`, d = textDraft();
  const up = !!tv.layout && tv.layout.isConnected, same = up && tv.areaKey === key;
  if (up) drawTextParts(undefined, same);
  else for (const [k, part] of Object.entries(TEXT_PARTS)) tv.nodes[k] = part();
  if (!same) {
    const area = textArea(kind);
    if (up) tv.area.replaceWith(area);
    Object.assign(tv, { area, areaKey: key, areaText: null });
  }
  if (!up) {
    const n = tv.nodes;
    tv.layout = el("div", { class: "tx-layout" }, n.list,
      el("div", { class: "tx-main" }, n.head, n.notes, n.drift, tv.area, n.strip, n.foot));
    $("#texts").replaceChildren(tv.layout);
  }
  if (kind !== "editor") return;
  const text = d ? d.text : tv.file.text;
  if (tv.areaText !== text) { tv.area.value = text; tv.areaText = text; }  // the same text: his cursor stays where it is
  tv.area.readOnly = tv.busy;
}

async function renderTexts() {
  const name = state.instance;
  if (tv.instance !== name) {
    clearTimeout(tv.timer);
    Object.assign(tv, { instance: name, data: null, file: null, live: null, diff: null, msg: null });
  }
  const data = await api(textsPath(name));
  if (state.instance !== name) return;
  tv.data = data;
  if (!data.files.some((f) => f.path === tv.path)) tv.path = data.files[0].path;
  await loadText();
}

async function loadText() {  // the opened file as the instance reads it; its unsaved edit stays as typed
  const name = tv.instance, path = tv.path, read = tv.reads += 1;
  const file = await api(`${textsPath(name)}/file?path=${encodeURIComponent(path)}`);
  if (state.instance !== name || tv.path !== path || tv.reads !== read) return;  // a newer read of the file is on its way
  const d = textDraft();
  if (d && d.hashes.release === "none" && sameHashes(d.hashes, file.hashes, ["copy", "base"])) {
    d.hashes = file.hashes;  // the edit began while Docker couldn't give the release's text: only that was missing
  }
  Object.assign(tv, { file, live: null, diff: null, diffError: null });
  drawTexts();
  if (d) await checkText();
}

async function openText(path) {  // a file whose read failed opens again from its own button
  if (tv.busy || (path === tv.path && tv.file)) return;
  clearTimeout(tv.timer);
  Object.assign(tv, { path, file: null, live: null, diff: null, diffError: null, msg: null });
  drawTexts();
  const name = tv.instance, read = tv.reads + 1;
  try { await loadText(); } catch (e) {
    if (e.message === "401" || state.instance !== name || tv.path !== path || tv.reads !== read) return;
    tv.msg = { text: e.message, error: true };
    drawTexts();
  }
}

function typeText(text) {  // his typing redraws the figures, the foot and the row's mark; the difference waits, dimmed
  const key = draftKey(), was = tv.drafts[key];
  if (text === tv.file.text && !(was && was.merge)) delete tv.drafts[key];
  else tv.drafts[key] = { text, merge: !!(was && was.merge), hashes: was ? was.hashes : tv.file.hashes };
  Object.assign(tv, { live: null, msg: null, areaText: text });
  drawTextParts(["head", "foot"]);
  const row = tv.data.files.find((f) => f.path === tv.path);
  if (tv.marks[tv.path]) tv.marks[tv.path].replaceWith(textMarks(row));
  if (!was !== !tv.drafts[key]) {  // the edit began or ended: the strip shows another difference
    Object.assign(tv, { diff: null, diffError: null });
    drawTextParts(["strip"]);
  } else tv.nodes.strip.classList.toggle("stale", true);
  clearTimeout(tv.timer);
  if (tv.drafts[key]) tv.timer = setTimeout(() => { checkText(); }, TEXT_CHECK_MS);
}

async function checkText() {  // the edit through its loader's check (and its diff, while the strip shows it)
  const key = draftKey(), d = tv.drafts[key], path = tv.path, base = textsPath(tv.instance);
  if (!d) return;
  const { text, merge } = d;
  const post = (what, body) => api(`${base}/${what}`, { method: "POST", body: JSON.stringify({ path, text, ...body }) });
  let live, diff = null, diffError = null;
  try {
    live = await post("check", {});
  } catch (e) {
    if (e.message === "401") return;
    live = { error: e.message };
  }
  if (tv.strip === "diff") {  // its own request: a difference that doesn't come leaves the check's answer standing
    try { diff = (await post("save", { merge, preview: true })).diff; } catch (e) {
      if (e.message === "401") return;
      diffError = e.message;
    }
  }
  const now = tv.drafts[key];
  if (draftKey() !== key || !now || now.text !== text || !tv.file) return;  // typed on, or another file: a newer check follows
  Object.assign(tv, { live, diff, diffError });
  drawTextParts(["head", "strip", "foot"]);
}

function toggleStrip(id) {
  tv.strip = tv.strip === id ? null : id;
  drawTextParts(["strip", "foot"], false);
  return tv.strip === "diff" && textDraft() ? checkText() : null;
}

function discardText() {
  clearTimeout(tv.timer);
  delete tv.drafts[draftKey()];
  Object.assign(tv, { live: null, diff: null, diffError: null, msg: null });
  drawTexts();
}

function mergeText() {  // the editor becomes the merge: its save also takes the release's text as the new base
  const d = textDraft();
  tv.drafts[draftKey()] = { text: d ? d.text : tv.file.text, merge: true, hashes: d ? d.hashes : tv.file.hashes };
  Object.assign(tv, { live: null, diff: null, diffError: null, msg: null });
  drawTexts();
  tv.area.focus();
  return checkText();
}

// A plan (save, reset, keep, copy to prod, a rollback): its preview → the dialog with the notes and the diff, on dev too
// (prod: the typed "prod") → the write with the previewed hashes → the view again. The answer stays under the editor
// (a failure that ends on another file or instance is a toast); a refused plan reads the file again too, so the page
// shows what changed meanwhile, the edit kept. `expect` — what the page showed when he decided.
async function textPlan({ what, target, path, previewPath, body, title, action, lead, expect, done }) {
  if (tv.busy) return;
  const key = draftKey();
  const say = (text, error = false) => {
    setAction(text, error);
    if (here()) tv.msg = { text, error };
    else if (error) showToast(text, "bad");
  };
  const here = () => draftKey() === key && state.instance === tv.instance;
  const again = async (written) => {
    if (!state.token || state.view !== "texts" || !here()) return;
    try { await renderTexts(); } catch (e) {
      if (e.message === "401" || !written || !here()) return;
      tv.file = null;  // the text before the write is no longer true
      say(`${written} · ${t("texts.notReread", { error: e.message })}`);
    }
  };
  tv.busy = true;
  tv.msg = null;
  drawTexts();
  try {
    let p;
    try {
      p = await api(previewPath || path, { method: "POST", body: JSON.stringify({ ...body, preview: true }) });
    } catch (e) {
      if (e.message !== "401") say(t("actions.refused", { what, error: e.message }), true);
      return;
    }
    if (!p.ok) { say(t("actions.refused", { what, error: (p.problems || []).join("; ") }), true); return; }
    if (expect && !sameHashes(expect, p.hashes)) {
      say(t("actions.refused", { what, error: t("texts.changedSince", { instance: target }) }), true);
      await again();
      return;
    }
    const words = typeof lead === "function" ? lead(p) : lead;
    const confirm = await askConfirm(target, title, { always: true, action,
      body: el("div", { class: "tx-plan" }, (p.notes || []).map((n) => el("div", { class: "ed-note" }, n)), words ? el("div", {}, words) : "",
               p.restart ? el("div", {}, t("texts.restarts", { instance: target })) : "", p.diff ? diffBlock(p.diff) : "") });
    if (confirm === null) { say(t("actions.cancelled", { what }), true); return; }
    const r = await runWrite(what, () => api(path, { method: "POST", body: JSON.stringify({ ...body, hashes: p.hashes, confirm }) }));
    if (!r) { say((state.lastAction && state.lastAction.text) || "", true); await again(); return; }
    if (done) done(p);
    const written = t("actions.done", { what, restarted: restartedText(r) });
    say(written);
    await again(written);
  } finally {
    tv.busy = false;
    drawTexts();
    if (here() && document.activeElement === document.body) tv.area.focus({ preventScroll: true });  // the dialog took it
  }
}

function dropDraft(key) { return () => { delete tv.drafts[key]; }; }

function unsavedNote() { return textDraft() ? ` ${t("texts.dropsEdit")}` : ""; }

function saveText() {
  const d = textDraft(), name = tv.instance, path = tv.path;
  if (!d) return null;
  const what = t("texts.whatSave", { path, instance: name });
  return textPlan({ what, target: name, path: `${textsPath(name)}/save`, body: { path, text: d.text, merge: d.merge },
                    title: `${sentence(what)}?`, action: t("texts.save"),
                    lead: (p) => p.after.copy === "none" ? "" : t("texts.saveBody", { instance: name }),
                    expect: d.hashes, done: dropDraft(draftKey()) });
}

function resetText() {  // also a drifted file's "take the release"
  const name = tv.instance, path = tv.path;
  const what = t("texts.whatReset", { path, instance: name });
  return textPlan({ what, target: name, path: `${textsPath(name)}/reset`, body: { path }, title: `${sentence(what)}?`,
                    action: t("texts.resetAction"), lead: t("texts.resetBody") + unsavedNote(), done: dropDraft(draftKey()) });
}

function keepText() {  // his edit goes on over the kept copy, if it was made over the one this plan was shown for
  const name = tv.instance, path = tv.path, key = draftKey(), text = tv.file.text;
  const done = (p) => {
    const d = tv.drafts[key];
    if (!d || !sameHashes(d.hashes, p.hashes)) return;
    if (d.text === text) delete tv.drafts[key];  // a merge begun and not typed in
    else Object.assign(d, { hashes: p.after, merge: false });
  };
  const what = t("texts.whatKeep", { path, instance: name });
  return textPlan({ what, target: name, path: `${textsPath(name)}/keep`, body: { path }, title: `${sentence(what)}?`,
                    action: t("texts.keepMine"), lead: t("texts.keepBody", { release: tv.file.release }),
                    expect: tv.file.hashes, done });
}

function copyTextToProd() {  // dev's saved copy → prod: prod's plan, prod's typed "prod"
  const path = tv.path;
  const what = t("texts.whatCopy", { path });
  return textPlan({ what, target: "prod", path: `${textsPath("dev")}/copy`, body: { path }, title: `${sentence(what)}?`,
                    action: t("texts.copyTo", { instance: "prod" }),
                    lead: t("texts.copyBody") + (textDraft() ? ` ${t("texts.copyUnsaved")}` : "") });
}

function rollbackText(e) {
  const name = tv.instance, base = `/api/history/${name}/${e.ts}`;
  const what = t("actions.rollback", { when: whenOf(e.ts), instance: name });
  return textPlan({ what, target: name, path: `${base}/rollback`, previewPath: `${base}/preview`, body: {},
                    title: t("configHistory.rollbackTitle", { when: whenOf(e.ts) }), action: t("configHistory.rollbackAction"),
                    lead: t("texts.rollbackBody") + unsavedNote(), done: dropDraft(draftKey()) });
}

async function downloadPatch() {  // fetched with the token, saved as a blob, like the logs
  const resp = await fetch(`${textsPath(tv.instance)}/patch?path=${encodeURIComponent(tv.path)}`,
                           { headers: { Authorization: `Bearer ${state.token}` } }).catch(() => null);
  if (resp && resp.status === 401) { logout(t("signin.refused")); return; }
  if (!resp || !resp.ok) { showToast(t("texts.patchFailed"), "bad"); return; }
  const name = (/filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") || "") || [])[1] || "lumi-text.patch";
  const url = URL.createObjectURL(await resp.blob());
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(t("texts.patchSaved", { name }));
}

window.addEventListener("beforeunload", (ev) => {  // the browser asks before a reload or a closed tab drops an edit
  if (Object.keys(tv.drafts).length) { ev.preventDefault(); ev.returnValue = ""; }
});

// --- the Prompt view (v5.6 LUMI-370, design/v5/handoff/prototype/Prompt.dc.html) ---------------------------------------
// The last turn's prompt on one instance, as the model got it (/api/agents/<agent>/<instance>/prompt): that turn's own
// tokens and price, the system prompt section by section with its size and the place of the cache split, the messages —
// and two copy buttons for the exact text, folded parts included. Read-only: no model call, no turn lock.
const PROMPT_FOLD = 1600;  // a longer text shows this many characters first
const PROMPT_MESSAGES = 6;  // the newest messages shown until the rest are asked for
const PROMPT_GAP = "\n\n";  // core/prompt.py SECTION_GAP: what stands between two sections
const COPIED_MS = 2200;
const pv = { instance: null, data: null, open: new Set(), copied: null, timer: null };

const textBytes = (s) => new TextEncoder().encode(s).length;
const sizeOf = (n) => n == null || n >= 1024 ? kb(n) : `${n} B`;
const count = (n) => n == null ? "—" : Number(n).toLocaleString("en-US");

function sectionLabel(name) { return STRINGS.prompt.sections[name] || name; }

function systemText(p) { return p.sections.map((s) => s.text).join(PROMPT_GAP); }

function messageLine(m) {
  return `${m.role}: ${m.text}${m.images ? ` ${plural("prompt.images", m.images, { n: m.images })}` : ""}`;
}

function wholePrompt(p) {  // the /prompt command's own layout
  return ["[SYSTEM]", systemText(p), "", "[MESSAGES]", ...p.messages.map(messageLine)].join("\n");
}

async function copyPrompt(which) {
  const p = pv.data.prompt;
  const text = which === "system" ? systemText(p) : wholePrompt(p);
  if (!await copyText(text)) { showToast(t("prompt.copyRefused"), "bad"); return; }
  clearTimeout(pv.timer);
  pv.copied = { which, size: sizeOf(textBytes(text)), cut: [...p.sections, ...(which === "all" ? p.messages : [])].some((x) => x.cut) };
  drawPrompt();
  pv.timer = setTimeout(() => { pv.copied = null; if (state.view === "prompt") drawPrompt(); }, COPIED_MS);
}

function copyButton(which, label, off = false) {
  const done = pv.copied && pv.copied.which === which;
  return el("button", { class: `btn ${which === "all" ? "btn-primary" : "btn-secondary"} ${done ? "done" : ""}`.trim(), type: "button",
                        disabled: off ? "" : null, onclick: () => copyPrompt(which) }, icon(done ? "check" : "copy", 13),
    done ? t(pv.copied.cut ? "prompt.copiedCut" : "prompt.copied", { size: pv.copied.size }) : label);
}

function promptStrip(p, cost) {
  const k = p.tokens || {};
  const cells = [["input", count(k.input)], ["cacheRead", count(k.cache_read)], ["cacheWrite", count(k.cache_write)],
                 ["output", count(k.output)], ["system", sizeOf(p.system_bytes)]];
  const status = p.status === "done" ? "" : t(p.status === "running" ? "prompt.running" : "prompt.failed");
  return el("div", { class: "pr-top" },
    el("div", { class: "pr-counts" }, cells.map(([key, v]) => el("div", { class: "cell" },
      el("span", { class: "k" }, t(`prompt.counts.${key}`)), el("span", { class: "v" }, v)))),
    el("div", { class: "pr-turn" },
      el("span", {}, [t("prompt.lastTurn"), localStamp(p.at), p.channel, status].filter(Boolean).join(" · ")),
      el("span", { class: "mono" }, [p.model, cost == null ? "" : usd(cost), p.latency_ms == null ? "" : ms(p.latency_ms)]
        .filter(Boolean).join(" · "))),
    el("div", { class: "acts" },
      el("button", { class: "btn btn-secondary btn-icon", type: "button", "aria-label": t("prompt.again"), title: t("prompt.again"),
                     onclick: () => renderView(false) }, icon("arrows-clockwise", 13)),
      copyButton("system", t("prompt.copySystem"), !systemText(p)), copyButton("all", t("prompt.copyAll"))));
}

function splitAt(p) {  // the first section after the cached part, when the prompt has one; else -1
  const i = p.sections.findIndex((s) => !s.cached);
  return p.cache && i > 0 ? i : -1;
}

function promptOutline(p) {
  const jump = (id, name, size) => el("button", { class: "pr-link", type: "button",
    onclick: () => { const n = $(`#${id}`); if (n) n.scrollIntoView({ block: "start" }); } },
    el("span", { class: "name" }, name), el("span", { class: "size" }, size));
  const at = splitAt(p);
  return el("nav", { class: "pr-outline", "aria-label": t("prompt.outline") },
    el("div", { class: "tx-h" }, `${t("prompt.system")} · ${sizeOf(p.system_bytes)}`),
    p.sections.map((s, i) => [i === at ? el("div", { class: "pr-cut" }, t("prompt.split")) : "",
                              jump(`pr-${i}`, sectionLabel(s.name), sizeOf(s.bytes))]),
    el("div", { class: "tx-h" }, t("prompt.messages", { n: p.messages.length })),
    jump("pr-messages", t("prompt.conversation"), sizeOf(p.messages.reduce((a, m) => a + m.bytes, 0))));
}

function folded(key, text) {  // the text, a long one's start with a button for the rest
  if (pv.open.has(key) || text.length <= PROMPT_FOLD) return { text, more: "" };
  const line = text.lastIndexOf("\n", PROMPT_FOLD);
  const half = /[\uD800-\uDBFF]/.test(text[PROMPT_FOLD - 1]) ? 1 : 0;  // never between the halves of one character
  const start = text.slice(0, line > PROMPT_FOLD / 2 ? line : PROMPT_FOLD - half);
  return { text: start, more: el("button", { class: "btn btn-ghost", type: "button",
                                             onclick: () => { pv.open.add(key); drawPrompt(); } },
                                 t("prompt.showRest", { size: sizeOf(textBytes(text) - textBytes(start)) })) };
}

function promptSection(s, i) {
  const f = folded(`section ${i}`, s.text);
  return el("section", { class: "pr-section", id: `pr-${i}`, "data-name": s.name },
    el("div", { class: "pr-h" }, sectionLabel(s.name),
      el("span", { class: "figures" }, `${sizeOf(s.bytes)} · ${t("texts.tokens", { n: count(s.estimate) })}`)),
    el("pre", { lang: "uk" }, f.text), f.more, s.cut ? el("p", { class: "dim" }, t("prompt.cut")) : "");
}

function promptMessages(p) {
  const all = pv.open.has("+messages") || p.messages.length <= PROMPT_MESSAGES;
  const from = all ? 0 : p.messages.length - PROMPT_MESSAGES;
  return el("section", { class: "pr-section", id: "pr-messages" },
    el("div", { class: "pr-h" }, t("prompt.messages", { n: p.messages.length })),
    all ? "" : el("button", { class: "btn btn-ghost", type: "button",
                              onclick: () => { pv.open.add("+messages"); drawPrompt(); } }, t("prompt.showEarlier", { n: from })),
    p.messages.slice(from).map((m, i) => {
      const f = folded(`message ${from + i}`, m.text);
      return el("div", { class: `pr-msg ${m.role === "assistant" ? "hers" : ""}`.trim() },
        el("span", { class: "role" }, m.role),
        el("div", {}, el("pre", { lang: "uk" }, f.text), f.more,
          m.images ? el("span", { class: "dim" }, plural("prompt.images", m.images, { n: m.images })) : "",
          m.cut ? el("p", { class: "dim" }, t("prompt.cut")) : ""));
    }));
}

const promptPanes = () => [".pr-layout", ".pr-outline", ".pr-body"].flatMap((c) => [...$("#prompt").querySelectorAll(c)]);

function drawPrompt() {  // the strip with the copy buttons stays in place: the outline and the text scroll under it
  const d = pv.data, name = pv.instance;
  if (!d || name !== state.instance) return;
  const view = t("nav.views.prompt");
  const put = (...nodes) => $("#prompt").replaceChildren(...nodes);
  if (d.old) { put(emptyState("terminal-window", t("prompt.old", { instance: name }), t("prompt.oldSub"))); return; }
  if (d.error) { put(errorState(view, t("prompt.unreachable", { instance: name, error: d.error }))); return; }
  if (!d.prompt) {
    put(emptyState("terminal-window", t("prompt.noTurn"),
                   t(d.started_at ? "prompt.noTurnSince" : "prompt.noTurnSub", { instance: name, time: localStamp(d.started_at) })));
    return;
  }
  const p = d.prompt, at = splitAt(p), k = p.tokens || {}, tops = promptPanes().map((n) => n.scrollTop);
  put(promptStrip(p, d.cost),
    el("div", { class: "pr-layout" }, promptOutline(p),
      el("div", { class: "pr-body" },
        p.sections.map((s, i) => [i === at ? el("div", { class: "pr-split" }, icon("git-diff", 13),
          t("prompt.cacheSplit", { read: count(k.cache_read), write: count(k.cache_write) })) : "", promptSection(s, i)]),
        promptMessages(p))));
  promptPanes().forEach((n, i) => { if (tops[i]) n.scrollTop = tops[i]; });  // a refresh or a copy keeps the place
}

async function renderPrompt() {
  const name = state.instance;
  const data = await api(`/api/agents/${state.agent}/${name}/prompt`);
  if (state.instance !== name) return;
  const same = pv.instance === name && pv.data && pv.data.prompt && data.prompt && pv.data.prompt.at === data.prompt.at;
  if (!same) { pv.open = new Set(); pv.copied = null; }  // another turn: folded again
  Object.assign(pv, { instance: name, data });
  drawPrompt();
}

// --- her: what the State view, the Overview's card and the History view share (v5.7) ------------------------------------
// The first face of core/emoji.md for each of the nine emotions; the bands' stronger ones stay in the TUI.
const HER_EMOJI = { joy: "😄", calm: "🙂", playful: "😏", tender: "🥰", thoughtful: "🤔", serious: "😐", surprise: "😮",
                    doubt: "😕", sad: "😢" };
const LAST_ASKED = 90;  // the owner's line under her last reply shows this many characters

function channelLabel(name) { return name ? STRINGS.history.channels[name] || name : ""; }

// A server's stamp as the server wrote it ("2026-12-25T07:12:04+02:00"): its own day and minute, whatever the browser's zone.
function whenShort(iso, today) {  // "07:12" on that day, "12-24 07:12" before it, "2025-12-24 07:12" in another year
  const m = /^(\d{4})-(\d{2}-\d{2})T(\d{2}:\d{2})/.exec(iso || "");
  if (!m) return "";
  if (today && `${m[1]}-${m[2]}` === today) return m[3];
  return `${today && today.slice(0, 4) === m[1] ? "" : `${m[1]}-`}${m[2]} ${m[3]}`;
}

function oneLine(text, max) {  // a text on one line, cut at `max` characters (never between the halves of one)
  const flat = [...String(text || "").replace(/\s+/g, " ").trim()];
  return flat.length > max ? `${flat.slice(0, max - 1).join("").trimEnd()}…` : flat.join("");
}

function intensityText(v) { return t("agentState.intensity", { v: Number(v).toFixed(2).replace(/0$/, "") }); }

function afterLine(last) {  // "after «…» · window", "she spoke first · window", or the channel alone
  const words = last.reply.own ? t("agentState.spokeFirst")
    : last.asked ? t("agentState.after", { text: oneLine(last.asked.text, LAST_ASKED) }) : "";
  return [words, channelLabel(last.reply.channel)].filter(Boolean).join(" · ");
}

// A redraw replaces the pressed control: the focus goes to the one that took its place (the same data-key).
function keepFocus(root, draw, other = () => null) {  // `other`: who takes the focus when what had it is gone or switched off
  const on = document.activeElement, key = on && root.contains(on) ? on.dataset.key : null;
  draw();
  if (!key) return;
  const next = [...root.querySelectorAll("[data-key]")].find((n) => n.dataset.key === key);
  if (next) next.focus({ preventScroll: true });
  const to = next && document.activeElement === next ? null : other();
  if (to) to.focus({ preventScroll: true });
}

// One answer of an instance's route for the view whose state is `v` (its `seq` and `instance`): what the server says, { error }
// in words, or { stop } when nobody waits for it any more — another question, another instance, a sign-out.
async function askHer(v, path, params) {
  const seq = v.seq, name = v.instance, query = params ? String(params) : "";
  const late = () => seq !== v.seq || name !== state.instance;
  try {
    const data = await api(`/api/agents/${state.agent}/${name}/${path}${query ? `?${query}` : ""}`);
    if (late()) return { stop: true };
    if (data.old || data.page) return data;
    return { error: t("history.unreachable", { instance: name, error: data.error || "—" }) };
  } catch (e) {
    return e.message === "401" || late() ? { stop: true } : { error: e.message, status: e.status };  // a refusal in the server's words
  }
}

// --- the State view (v5.7 LUMI-374, design/v5/handoff/prototype/State.dc.html) -------------------------------------------
// Her day on one instance (/api/agents/<agent>/<instance>/state — what the window's State shows at the same moment): the
// mood with its theme and reading, her last reply, the biorhythms with the hormonal cycle, the closeness; the needs and
// the plans have no data yet. Read-only: the mood is never made by opening this. The drawing of the cycles is the window's
// (desktop/ui/app.js bioPoints, phaseAt, phaseLeft); its words are the window's too (strings.json "window").
const BIO_W = 280;
const BIO_H = 56;
const BIO_SPAN = 28;  // days across the drawing: ±14
const PHASE_BAR = { menstrual: 12, follicular: 26, ovulation: 46, luteal: 30, pms: 18 };
const LONG_MOOD = 180;  // a longer resolution is set smaller
const sv = { instance: null, data: null, reading: false };

function bioLevel(value) { return value >= 0.33 ? "high" : value <= -0.33 ? "low" : "mid"; }

function bioPoints(day, period) {  // the sine across ±14 days around today, as an SVG polyline's points
  const pts = [];
  for (let x = 0; x <= BIO_W; x += 4) {
    const d = (x / BIO_W - 0.5) * BIO_SPAN;
    pts.push(`${x},${(BIO_H / 2 - Math.sin((2 * Math.PI * (day + d)) / period) * (BIO_H / 2 - 4)).toFixed(1)}`);
  }
  return pts.join(" ");
}

function rhythm(v) {  // "+0.52" / "−0.31"; a value that rounds to zero reads "+0.00", never "−0.00"
  const r = Math.round((Number(v) || 0) * 100) / 100;
  return (r < 0 ? "−" : "+") + Math.abs(r).toFixed(2);
}

function phaseAt(c, offset) {  // the phase key `offset` days from today, the cycle repeating
  const n = c.length;
  return c.phases[(((c.day - 1 + offset) % n) + n) % n];
}

function phaseLeft(c) {  // days left in today's phase after today
  let left = 0;
  while (left < c.length - 1 && phaseAt(c, left + 1) === c.phase) left += 1;
  return left;
}

function bioPlot(label, y, ...marks) {  // one cycle's drawing: today's line and dot over the marks
  return el("div", { class: "bio-plot" },
    svgEl("svg", { viewBox: `0 0 ${BIO_W} ${BIO_H}`, preserveAspectRatio: "none", role: "img", "aria-label": label }, ...marks.flat(),
      svgEl("line", { x1: BIO_W / 2, x2: BIO_W / 2, y1: 0, y2: BIO_H, class: "today" })),
    el("span", { class: "dot", style: `top:${((y / BIO_H) * 100).toFixed(1)}%` }));
}

function bioRow(b) {
  const words = `${t(`window.state.${bioLevel(b.value)}`)}, ${t(`window.state.${b.trend}`)}`;
  const name = t(`window.state.${b.name}`), period = t("agentState.period", { p: b.period });
  return el("div", { class: "bio-row", "data-name": b.name },
    el("span", { class: "n" }, name, el("span", { class: "p" }, `${b.period} d`)),
    bioPlot(`${name} ${rhythm(b.value)}, ${words}, ${period}`, BIO_H / 2 - b.value * (BIO_H / 2 - 4),
      svgEl("line", { x1: 0, x2: BIO_W, y1: BIO_H / 2, y2: BIO_H / 2, class: "zero" }),
      svgEl("polyline", { points: bioPoints(b.day, b.period), class: "sine" })),
    el("span", { class: "v", title: words }, rhythm(b.value),
      icon(b.trend === "rising" ? "arrow-up-right" : "arrow-down-right", 14)));
}

function hormonalRow(c) {  // one bar a day across the same ±14 days, its height by the phase, as the window draws it
  const left = phaseLeft(c), phase = t(`window.phase.${c.phase}`), name = t("window.state.hormonal");
  const leftText = left === 0 ? t("window.state.last_day") : left === 1 ? t("window.state.day_left")
    : t("window.state.days_left", { n: left });
  const step = BIO_W / BIO_SPAN, bars = [];
  for (let off = -BIO_SPAN / 2; off <= BIO_SPAN / 2; off += 1) {
    const key = phaseAt(c, off), h = PHASE_BAR[key] || 20;
    bars.push(svgEl("rect", { x: ((off + BIO_SPAN / 2) * step - step * 0.4).toFixed(1), y: BIO_H - h,
                              width: (step * 0.8).toFixed(1), height: h, class: `day ph-${key}` }));
  }
  return [el("div", { class: "bio-row", "data-name": "hormonal" },
    el("span", { class: "n" }, name, el("span", { class: "p" }, `${c.length} d`)),
    bioPlot(`${name}, ${t("window.cycleDay", { d: c.day, n: c.length })}, ${phase}, ${leftText}`,
            Math.max(4, BIO_H - (PHASE_BAR[c.phase] || 20) - 6), bars),
    el("span", { class: "v" }, `${c.day}/${c.length}`)),
  el("p", { class: "bio-phase" }, `${phase} · ${leftText}`, c.note ? el("span", { lang: "uk" }, c.note) : "")];
}

function moodParagraphs(text) {  // her reading as paragraphs of plain text (its Markdown marks dropped)
  return String(text || "").split(/\n\s*\n/).map((p) => p.replace(/^\s{0,3}#{1,6}\s+/gm, "").replace(/\*\*|__/g, "").trim())
    .filter(Boolean);
}

function moodCard(today, instance, lost) {
  const mood = today.mood;
  const kicker = (text) => el("span", { class: "kicker hers" }, `${t("agentState.moodOfTheDay")} · ${text}`);
  if (lost) {
    return el("div", { class: "st-mood" }, kicker(t("agentState.onInstance", { instance })),
      el("p", { class: "dim" }, t("agentState.partMissing", { error: lost })));
  }
  if (!mood) {
    return el("div", { class: "st-mood" }, kicker(t("agentState.onInstance", { instance })),
      el("p", { class: "none" }, t("window.state.empty")), el("p", { class: "dim" }, t("window.state.empty_note")));
  }
  const made = /T(\d{2}:\d{2})/.exec(mood.made_at || "");
  const theme = STRINGS.window.themes[mood.theme];
  const reading = moodParagraphs(mood.reading);
  return el("div", { class: "st-mood" },
    kicker(made ? t("agentState.madeAt", { time: made[1], instance }) : t("agentState.onInstance", { instance })),
    el("p", { class: `res ${(mood.resolution || "").length > LONG_MOOD ? "long" : ""}`.trim(), lang: "uk" }, mood.resolution || ""),
    el("div", { class: "theme" }, el("span", { class: "n" }, theme ? theme.name : t("window.everyday")),
      theme ? el("span", { class: "s" }, `${mood.theme} · ${theme.scene}`) : ""),
    !reading.length ? "" : el("button", { class: "btn btn-ghost", type: "button", "aria-expanded": String(sv.reading), "data-key": "reading",
                                          onclick: () => { sv.reading = !sv.reading; drawState(); } },
      icon(sv.reading ? "caret-down" : "caret-right", 12), t("agentState.fullReading")),
    sv.reading ? el("div", { class: "reading", lang: "uk" }, reading.map((p) => el("p", {}, p))) : "");
}

function lastReplyCard(d, today) {
  const last = d.last;
  const kicker = (when) => el("span", { class: "kicker" }, [t("agentState.lastReply"), when].filter(Boolean).join(" · "));
  if (d.old) {
    return el("div", { class: "st-last" }, kicker(""), el("p", {}, t("agentState.old", { instance: d.instance })),
      el("p", { class: "dim" }, t("agentState.oldNote")));
  }
  if (!last) {
    return el("div", { class: "st-last" }, kicker(""), el("p", { class: "dim" },
      d.last_error ? t("agentState.partMissing", { error: d.last_error }) : t("agentState.noReply")));
  }
  const r = last.reply, v = r.intensity;
  return el("div", { class: "st-last" }, kicker(whenShort(r.when, today.date)),
    !r.emotion ? "" : el("div", { class: "feel", title: t(`window.captions.${r.emotion}`) },
      el("span", { class: "emoji" }, HER_EMOJI[r.emotion] || ""),
      el("div", {}, el("span", { class: "n" }, r.emotion), v == null ? "" : el("span", { class: "i" }, intensityText(v)))),
    !r.emotion || v == null ? "" : el("div", { class: "bar" }, el("div", { style: `width:${Math.round(v * 100)}%` })),
    el("span", { class: "after", lang: "uk" }, afterLine(last)));
}

function closenessCard(c) {
  const level = c && c.level >= 1 && c.level <= 5 ? c.level : 0, names = STRINGS.window.closeness;
  return el("section", { class: "st-card" },
    el("div", { class: "st-h" }, el("h2", {}, t("agentState.closeness")),
      level ? el("span", {}, t("agentState.levelOf", { n: level })) : ""),
    el("div", { class: "level" }, el("span", { class: "num" }, level || "—"), level ? el("span", { class: "n" }, names[level - 1]) : ""),
    el("div", { class: "steps" }, names.map((n, i) => el("div", { class: i < level ? "on" : "" },
      el("span", { class: "seg" }), el("span", { class: `l ${i + 1 === level ? "now" : ""}`.trim() }, `${i + 1} · ${n}`)))));
}

function laterCard(title) {
  return el("section", { class: "st-card" }, el("div", { class: "st-h" }, el("h2", {}, title)),
    el("p", { class: "dim" }, t("window.state.plan_later")));
}

function drawState() {
  const d = sv.data, name = sv.instance;
  if (!d || name !== state.instance) return;
  if (d.error) {
    $("#state").replaceChildren(errorState(t("nav.views.state"), t("agentState.unreachable", { instance: name, error: d.error })));
    return;
  }
  const today = d.today || {}, bio = today.biorhythms || [];
  const cycle = today.cycle && (today.cycle.phases || []).length ? today.cycle : null;
  keepFocus($("#state"), () => $("#state").replaceChildren(el("div", { class: "st" },
    el("section", { class: "st-hero" }, moodCard(today, name, d.today_error), lastReplyCard(d, today)),
    !bio.length && !cycle ? "" : el("section", { class: "st-card" },
      el("div", { class: "st-h" }, el("h2", {}, t("agentState.biorhythms")), el("span", {}, t("agentState.bioNote"))),
      bio.map(bioRow), cycle ? hormonalRow(cycle) : ""),
    d.today_error ? "" : closenessCard(today.closeness), laterCard(t("agentState.needs")), laterCard(t("agentState.plans")))));
}

async function renderState() {
  const name = state.instance;
  const data = await api(`/api/agents/${state.agent}/${name}/state`);
  if (state.instance !== name) return;
  const same = sv.instance === name && $("#state .st") && JSON.stringify(sv.data) === JSON.stringify(data);
  if (sv.instance !== name) sv.reading = false;
  Object.assign(sv, { instance: name, data });
  if (!same) drawState();  // the refresh every 30 s leaves an unchanged page alone (a selected text stays selected)
}

// --- the History view (v5.7 LUMI-375, design/v5/handoff/prototype/History.dc.html) ----------------------------------------
// One instance's conversation by pages (/api/agents/<agent>/<instance>/history), the newest at the bottom, older pages on
// request with the place on the screen kept: the days, the owner's lines plain, hers in her color with the emotion and
// the move, a reply's pictures as thumbnails and its tools folded. The search (a substring, 30 days unless all time)
// lists the matching messages; one opens its day. "Jump to" ends the list at a date. A text is only ever a text node;
// a thumbnail is fetched with the panel's token into a blob. Every load has a number: a late answer is dropped.
const TALK_PAGE = 60;
const TALK_DAY_PAGES = 25;  // a found message is looked for this many pages back from its day's end
const TALK_PAUSE_MS = 350;  // the search waits for the typing to pause
const TALK_CHANNELS = { window: ["window"], telegram: ["telegram"], tui: ["tui"], other: ["cli", "api", "none"] };
const TALK_ICONS = { window: "app-window", telegram: "paper-plane-tilt", tui: "terminal", cli: "terminal-window", api: "plugs",
                     other: "dots-three" };
const hv = { instance: null, q: "", all: false, date: "", off: new Set(), items: [], next: null, nextDay: null, search: null,
             toolsFrom: null, phase: "loading", error: "", seq: 0, busy: false, at: 0, open: new Set(), found: null, timer: null,
             thumbs: new Map(), ui: null };

function talkChannels(off) {  // the toggles → the API's channels; all on: none named (every message)
  return off.size ? Object.keys(TALK_CHANNELS).filter((c) => !off.has(c)).flatMap((c) => TALK_CHANNELS[c]) : [];
}

function talkParams(before) {
  const p = new URLSearchParams({ limit: String(TALK_PAGE) });
  if (before) p.set("before", before);
  else if (hv.date) p.set("date", hv.date);
  for (const c of talkChannels(hv.off)) p.append("channel", c);
  if (hv.q) p.set("q", hv.q);
  if (hv.q && hv.all) p.set("all", "true");
  return p;
}

function talkDay(ymd, today) {  // "Wednesday · 2026-11-19", "Today · Thursday · 2026-11-20"
  const name = new Date(`${ymd}T00:00:00Z`).toLocaleDateString("en-US", { weekday: "long", timeZone: "UTC" });
  return [ymd === today ? t("history.today") : "", name, ymd].filter(Boolean).join(" · ");
}

function toolsSummary(tools) {  // "5 tools · 4 kinds", "1 tool · journal_read", and how many failed (any outcome but ok)
  const kinds = new Set(tools.map((x) => x.tool));
  return { text: `${plural("history.tools", tools.length, { n: tools.length })} · ${kinds.size === 1 ? tools[0].tool
             : t("history.kinds", { n: kinds.size })}`, failed: tools.filter((x) => x.outcome !== "ok").length };
}

function outcomeText(outcome) { return String(outcome || "?").replace(/^error:\s*/, ""); }

function talkTools(m, i) {
  const sum = toolsSummary(m.tools), open = hv.open.has(m);
  return el("div", { class: "tk-tools" },
    el("button", { class: "tk-chip", type: "button", "aria-expanded": String(open), "data-key": `tools-${i}`, onclick: () => {
      if (open) hv.open.delete(m); else hv.open.add(m);
      drawTalk({ keep: true });
    } }, icon(open ? "caret-down" : "caret-right", 11), icon("wrench", 12), sum.text,
    sum.failed ? el("span", { class: "bad" }, `· ${t("history.failed", { n: sum.failed })}`) : ""),
    !open ? "" : el("div", { class: "tk-table" }, m.tools.map((x) => el("div", { class: x.outcome === "ok" ? "row" : "row bad" },
      icon(x.outcome === "ok" ? "check" : "x", 12), el("span", { class: "n" }, x.tool), el("span", { class: "in", title: x.input }, x.input),
      el("span", { class: "res" }, outcomeText(x.outcome)), el("span", { class: "ms" }, ms(x.ms))))));
}

function thumbUrl(name, path) {  // the thumbnail's blob: URL, asked for once per picture; or null — then asked again
  const key = `${name}|${path}`, kept = hv.thumbs;
  if (!kept.has(key)) {
    kept.set(key, fetch(`/api/agents/${state.agent}/${name}/thumb?path=${encodeURIComponent(path)}`,
                             { headers: { Authorization: `Bearer ${state.token}` } })
      .then((r) => (r.ok ? r.blob() : null)).then((b) => (b ? URL.createObjectURL(b) : null)).catch(() => null)
      .then((url) => { if (!url) kept.delete(key); return url; }));
  }
  return kept.get(key);
}

function dropThumbs() {
  for (const p of hv.thumbs.values()) p.then((url) => { if (url) URL.revokeObjectURL(url); });
  hv.thumbs = new Map();
}

function talkPicture(path) {
  const box = el("span", { class: "thumb" });
  thumbUrl(hv.instance, path).then((url) => { if (url) box.append(el("img", { src: url, alt: "" })); });
  return el("div", { class: "tk-pic", title: path }, box, el("span", {}, path));
}

function talkRow(m, i) {
  const hers = m.role === "lili", now = hv.q ? i === hv.at : m === hv.found;
  const feel = [m.emotion ? el("span", { class: "emoji" }, HER_EMOJI[m.emotion] || "") : "",
                [m.emotion, m.move, m.own ? t("agentState.spokeFirst") : ""].filter(Boolean).join(" · ")];
  return el("div", { class: `tk-row ${hers ? "hers" : ""} ${now ? "now" : ""}`.replace(/\s+/g, " ").trim(), "data-i": i },
    el("span", { class: "at", title: m.when }, m.when.slice(11, 16)),
    el("span", { class: "who" }, el("span", { class: "n" }, hers ? agentName() : t("history.owner")),
      m.channel ? el("span", { class: "ch" }, icon(TALK_ICONS[m.channel] || "dots-three", 11), channelLabel(m.channel)) : ""),
    el("div", { class: "body" }, feel[1] ? el("span", { class: "feel" }, feel) : "",
      el("div", { class: "text", lang: "uk" }, hv.q ? markParts(m.text, hv.q, false).map((x) => (x.hit ? el("mark", {}, x.t) : x.t)) : m.text),
      m.cut ? el("span", { class: "dim" }, t("history.cut")) : "", (m.pictures || []).map(talkPicture),
      (m.tools || []).length ? talkTools(m, i) : "",
      hv.q ? el("button", { class: "btn btn-ghost tk-open", type: "button", onclick: () => openFound(m) }, t("history.openDay"),
                icon("arrow-right", 12)) : ""));
}

function talkRows(items, toolsFrom, today) {  // newest first → the list, oldest first: the days, the ledger's start, the rows
  const out = [], from = toolsFrom ? Date.parse(toolsFrom) : NaN;
  // a message is stamped with its turn's start and a tool record with the call's end: the turn of the oldest record
  // began before it, and still has its tools
  const listed = new Set(items.filter((m) => (m.tools || []).length).map((m) => m.when));
  let day = null, before = false;
  for (let i = items.length - 1; i >= 0; i -= 1) {
    const m = items[i], d = m.when.slice(0, 10), older = Date.parse(m.when) < from && !listed.has(m.when);
    if (before && !older) out.push(el("div", { class: "tk-ledger" }, icon("wrench", 12), t("history.toolsFrom")));
    if (d !== day) out.push(el("div", { class: "tk-day", "data-day": d }, talkDay(d, today), el("span", { class: "rule" })));
    out.push(talkRow(m, i));
    [day, before] = [d, older];
  }
  return out;
}

function talkNothing() {  // no message to show: which question found none
  if (!hv.q) {
    const filtered = hv.off.size || hv.date;
    return emptyState("chats-teardrop", t(filtered ? "history.emptyFilter" : "history.empty"),
                      t(filtered ? "history.emptyFilterSub" : "history.emptySub", { instance: hv.instance }));
  }
  const s = hv.search || {}, names = Object.keys(TALK_CHANNELS).filter((c) => !hv.off.has(c));
  const channels = hv.off.size ? names.map((c) => (c === "other" ? t("history.other") : channelLabel(c))).join(", ") : t("history.allChannels");
  return el("div", { class: "tk-none" }, icon("magnifying-glass", 26),
    el("span", { class: "t", lang: "uk" }, t("history.noResults", { q: hv.q })),
    el("span", { class: "s" }, t(s.days == null ? "history.searchedAll" : "history.searched", { days: s.days, n: count(s.messages), channels })),
    el("div", { class: "acts" },
      el("button", { class: "btn btn-secondary", type: "button", onclick: () => setTalk({ q: "", all: false }) }, t("history.clear")),
      s.days == null ? "" : el("button", { class: "btn btn-secondary", type: "button", onclick: () => setTalk({ all: true }) },
                               t("history.allTime"))));
}

function drawTalkBar() {
  const { found, steps, chips, newest, search, date } = hv.ui;
  const counted = hv.q && hv.search && hv.phase === "ok", n = counted ? hv.search.matches : 0;
  if (search.value.trim() !== hv.q && document.activeElement !== search) search.value = hv.q;
  if (document.activeElement !== date) date.value = hv.date;  // never under the owner's fingers
  newest.hidden = !hv.date;
  chips.forEach((b) => b.setAttribute("aria-pressed", String(!hv.off.has(b.dataset.channel))));
  found.replaceChildren(!counted ? "" : n ? t("history.matches", { n: count(n), i: count(hv.at + 1) }) : t("history.noMatches"));
  steps.forEach((b) => { b.hidden = !n; });
}

// keep: the message on the screen stays where it is (a fold opened; an older page put above it).
function drawTalk({ keep = false } = {}) {
  if (!hv.ui || state.view !== "history" || hv.instance !== state.instance) return;
  const { list, pane } = hv.ui, name = hv.instance;
  const top = pane.scrollTop, below = pane.scrollHeight - top;
  if (hv.phase !== "loading") list.removeAttribute("aria-busy");
  drawTalkBar();
  if (hv.phase === "old") { list.replaceChildren(emptyState("chats-teardrop", t("history.old", { instance: name }), t("history.oldSub"))); return; }
  if (hv.phase === "error") {
    list.replaceChildren(errorState(t("nav.views.history"), t("history.unreachable", { instance: name, error: hv.error })));
    return;
  }
  if (!hv.items.length) { list.replaceChildren(talkNothing()); return; }
  const more = hv.next ? el("button", { class: "btn btn-secondary tk-more", type: "button", "data-key": "more", onclick: loadTalkEarlier }, icon("arrow-up", 13),
                            t("history.loadEarlier", { day: hv.nextDay }))
    : hv.search && hv.search.days != null ? el("div", { class: "tk-ledger" }, t("history.only30", { days: hv.search.days }),
      el("button", { class: "btn btn-ghost", type: "button", onclick: () => setTalk({ all: true }) }, t("history.allTime"))) : "";
  keepFocus(list, () => list.replaceChildren(...[more,
    ...talkRows(hv.items, hv.toolsFrom, isoLocal(Date.now()).slice(0, 10))].filter(Boolean)));
  if (keep === "bottom") pane.scrollTop = pane.scrollHeight - below;  // a page added above
  else if (keep) pane.scrollTop = top;
}

function takeTalk(page, fresh) {
  hv.items = fresh ? page.items : [...hv.items, ...page.items];
  Object.assign(hv, { next: page.next, nextDay: page.next_day, search: page.search, toolsFrom: page.tools_from, phase: "ok" });
}

async function loadTalk() {  // the first page of the question the toolbar asks
  const seq = ++hv.seq, name = hv.instance;
  Object.assign(hv, { phase: "loading", busy: false, at: 0, found: null, open: new Set() });  // the page still shown answers no question
  drawTalkBar();
  hv.ui.list.setAttribute("aria-busy", "true");
  let data = null;
  try { data = await api(`/api/agents/${state.agent}/${name}/history?${talkParams()}`); } catch (e) {
    if (e.message === "401" || seq !== hv.seq) return false;
    data = { error: e.message };
  }
  if (seq !== hv.seq || name !== state.instance) return false;
  if (data.old || data.error || !data.page) Object.assign(hv, { items: [], next: null, search: null, phase: data.old ? "old" : "error", error: data.error || "" });
  else takeTalk(data.page, true);
  drawTalk();
  if (hv.q) showMatch(); else talkScroll(hv.date);
  return hv.phase === "ok";
}

async function loadTalkEarlier() {  // one older page above; false when there is none (or it isn't wanted any more)
  if (hv.busy || !hv.next || hv.phase !== "ok") return false;
  const seq = hv.seq, name = hv.instance;
  hv.busy = true;
  try {
    const data = await api(`/api/agents/${state.agent}/${name}/history?${talkParams(hv.next)}`);
    if (seq !== hv.seq || name !== state.instance) return false;
    if (!data.page) throw new Error(t("history.unreachable", { instance: name, error: data.error || "—" }));
    takeTalk(data.page, false);
    drawTalk({ keep: "bottom" });
    return true;
  } catch (e) {
    if (e.message !== "401" && seq === hv.seq) showToast(e.message, "bad");
    return false;
  } finally {
    if (seq === hv.seq) hv.busy = false;
  }
}

function talkScroll(day) {  // the newest at the bottom; a chosen day from its beginning, when the page holds it
  const { pane, list } = hv.ui;
  const at = day ? [...list.querySelectorAll(".tk-day")].find((n) => n.dataset.day === day) : null;
  if (at) at.scrollIntoView({ block: "start" }); else pane.scrollTop = pane.scrollHeight;
}

function talkRowAt(i) { return [...hv.ui.list.querySelectorAll(".tk-row")].find((n) => n.dataset.i === String(i)); }

function showMatch() {
  const row = talkRowAt(hv.at);
  if (row) row.scrollIntoView({ block: "center" });
}

async function stepMatch(step) {  // 1: an older match (its page read when it isn't here yet), -1: a newer one
  const at = hv.at + step;
  if (at < 0 || hv.phase !== "ok") return;
  if (at >= hv.items.length && !await loadTalkEarlier()) return;
  if (at >= hv.items.length) return;
  hv.at = at;
  drawTalk({ keep: true });
  showMatch();
}

async function openFound(m) {  // a found message in its day: every channel, the pages back until it is here
  clearTimeout(hv.timer);
  Object.assign(hv, { q: "", all: false, date: m.when.slice(0, 10), off: new Set() });
  hv.ui.search.value = "";
  if (!await loadTalk()) return;
  const same = (x) => x.when === m.when && x.role === m.role && x.text === m.text;
  const seq = hv.seq;
  for (let i = 0; i < TALK_DAY_PAGES && !hv.items.some(same); i += 1) if (!await loadTalkEarlier()) break;
  if (seq !== hv.seq) return;
  hv.found = hv.items.find(same) || null;
  drawTalk({ keep: true });
  const row = hv.found && talkRowAt(hv.items.indexOf(hv.found));
  if (row) row.scrollIntoView({ block: "center" });
}

function setTalk(patch) { clearTimeout(hv.timer); Object.assign(hv, patch); return loadTalk(); }

function toggleTalkChannel(name) {  // one stays on
  const off = new Set(hv.off);
  if (!off.delete(name)) off.add(name);
  if (off.size < Object.keys(TALK_CHANNELS).length) setTalk({ off });
}

function typeTalk(value) {  // a search starts from the newest message, whatever date was open
  clearTimeout(hv.timer);
  const q = value.trim();
  if (q === hv.q) return;
  hv.timer = setTimeout(() => setTalk({ q, date: "", all: q ? hv.all : false }), TALK_PAUSE_MS);
}

function typeDate(field) {  // typed by its parts: a pause is waited for; a year still being typed is no question
  clearTimeout(hv.timer);
  const date = field.value;
  if (date === hv.date || (date ? date < "2000" : field.validity && field.validity.badInput)) return;
  hv.timer = setTimeout(() => { hv.ui.search.value = ""; setTalk({ date, q: "", all: false }); }, TALK_PAUSE_MS);
}

function talkFrame() {
  const search = el("input", { class: "input", lang: "uk", maxlength: "200", value: hv.q, placeholder: t("history.search"),
    "aria-label": t("history.searchLabel"), oninput: (ev) => typeTalk(ev.target.value),
    onkeydown: (ev) => { if (ev.key === "Enter" && hv.q && ev.target.value.trim() === hv.q) { ev.preventDefault(); stepMatch(ev.shiftKey ? -1 : 1); } } });
  const chips = Object.keys(TALK_CHANNELS).map((c) => el("button", { class: "log-chip tk-ch", type: "button", "data-channel": c,
    title: c === "other" ? t("history.otherTitle") : null, onclick: () => toggleTalkChannel(c) }, icon(TALK_ICONS[c], 13),
    c === "other" ? t("history.other") : channelLabel(c)));
  const date = el("input", { class: "input mono", type: "date", "aria-label": t("history.jumpTo"),
                             onchange: (ev) => typeDate(ev.target) });
  const newest = el("button", { class: "btn btn-ghost", type: "button", onclick: () => setTalk({ date: "" }) }, t("history.newest"));
  const again = el("button", { class: "btn btn-secondary btn-icon", type: "button", "aria-label": t("history.again"), title: t("history.again"),
                               onclick: () => loadTalk() }, icon("arrows-clockwise", 13));
  const found = el("span", { role: "status" });
  const steps = [["caret-up", 1, "history.older"], ["caret-down", -1, "history.newer"]].map(([name, step, key]) =>
    el("button", { class: "btn btn-secondary btn-icon", type: "button", "aria-label": t(key), title: t(key),
                   onclick: () => stepMatch(step) }, icon(name, 12)));
  const counter = el("div", { class: "tk-count" }, found, steps);
  const list = el("div", { class: "tk-list" }, loadingState(t("nav.views.history"), hv.instance));
  const pane = el("div", { class: "tk-pane" }, list);
  hv.ui = { search, chips, date, newest, counter, found, steps, list, pane };
  $("#talk").replaceChildren(el("div", { class: "tk-bar" },
    el("div", { class: "log-search tk-search" }, icon("magnifying-glass", 14), search), counter,
    el("div", { class: "tk-chips", role: "group", "aria-label": t("history.channelsLabel") }, chips),
    el("div", { class: "tk-jump" }, newest, el("label", {}, icon("calendar-blank", 14), t("history.jumpTo"), date), again)), pane);
  drawTalkBar();
}

async function renderTalk() {
  clearTimeout(hv.timer);
  if (hv.instance !== state.instance) { dropThumbs(); Object.assign(hv, { instance: state.instance, date: "" }); }
  Object.assign(hv, { items: [], next: null, search: null, phase: "loading" });
  talkFrame();
  await loadTalk();
}

function openTalk(name) {  // the Overview's "Open the conversation": that instance's newest messages, no filter
  Object.assign(hv, { q: "", all: false, date: "", off: new Set() });
  setInstance(name);
  go("history");
}

// --- the Summaries view (v5.8 LUMI-379, design/v5/handoff/prototype/Memory.dc.html) ----------------------------------------
// What one instance kept of the conversation (/api/agents/<agent>/<instance>/summaries), every layer on one timeline, the
// newest at the top: the week, its days, each session with its hours, its gist and its detailed summary folded, a running
// digest, the facts digest; the room's own digests apart, labelled. A chip turns a layer off (one stays on); a date range
// and a search narrow it. Read-only; a text is only ever a text node; a late answer is dropped by its number.
const SUM_TIERS = { digest: "stack", session: "chats-circle", day: "sun-horizon", week: "calendar-blank", facts: "list-bullets",
                    room: "users-three" };
const SUM_PAUSE_MS = 350;  // a search and a date wait for the typing to pause
const SUM_LONG = 700;  // characters: a longer digest shows its first lines
const sumv = { instance: null, off: new Set(), since: "", until: "", q: "", items: [], next: null, counts: null, phase: "loading",
               error: "", seq: 0, busy: false, open: new Map(), timer: null, ui: null };

function sumParams(before) {
  const p = new URLSearchParams();
  if (before) p.set("before", before);
  if (sumv.off.size) for (const tier of Object.keys(SUM_TIERS)) if (!sumv.off.has(tier)) p.append("tier", tier);
  const { since, until, q } = sumv, back = since && until && until < since;  // the two dates given backwards: the same days
  for (const [k, v] of [["since", back ? until : since], ["until", back ? since : until], ["q", q]]) if (v) p.set(k, v);
  return p;
}

function dayTime(iso, day) {  // "21:52"; with its date when it is another day than the entry's: "11-20 04:10"
  const d = iso.slice(0, 10);
  return d === day ? iso.slice(11, 16) : `${d.slice(0, 4) === day.slice(0, 4) ? d.slice(5) : d} ${iso.slice(11, 16)}`;
}

function sumTitle(e) {
  const v = { day: e.from || e.day, time: e.to && e.to.length > 10 ? e.to.slice(11, 16) : "" };
  if (e.tier === "session" && e.from) return t("summaries.titles.hours", { from: dayTime(e.from, e.day), to: dayTime(e.to, e.day) });
  if (e.tier === "digest") return t("summaries.titles.digest", { time: dayTime(e.written, e.day) });
  if (e.tier === "room") return t(`summaries.titles.${e.about === "day" ? "roomDay" : v.time ? "room" : "roomOnly"}`, v);
  return t(`summaries.titles.${e.tier}`, v);
}

function sumCovers(e) {  // "covers 40 of 62 messages", "covers 118 lines · 3 voices"
  const c = e.covers || {};
  if (c.n == null) return "";
  const what = plural(`summaries.units.${c.unit}`, c.of ?? c.n, { n: c.of == null ? count(c.n) : t("summaries.of", { n: count(c.n), of: count(c.of) }) });
  return t("summaries.covers", { what: [what, c.voices ? plural("summaries.voices", c.voices, { n: c.voices }) : ""].filter(Boolean).join(" · ") });
}

function paragraphs(text) { return String(text || "").split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean); }

function marked(text) { return sumv.q ? markParts(text, sumv.q, false).map((x) => (x.hit ? el("mark", {}, x.t) : x.t)) : text; }

function sumOpen(e) {  // as the owner left it; else open when only the folded text has the word that was looked for
  if (sumv.open.has(e)) return sumv.open.get(e);
  const q = sumv.q.toLowerCase();
  return !!q && e.text.toLowerCase().includes(q) && !(e.gist || "").toLowerCase().includes(q);
}

function sumFold(e, i, words) {
  const open = sumOpen(e);
  return el("button", { class: "btn btn-ghost sm-fold", type: "button", "aria-expanded": String(open), "data-key": `fold-${i}`,
                        onclick: () => { sumv.open.set(e, !open); drawSummaries({ keep: true }); } }, icon(open ? "caret-down" : "caret-right", 12), words);
}

function sumRow(e, i) {
  const body = paragraphs(e.text), folded = e.tier === "session" && e.gist, long = !folded && e.text.length > SUM_LONG, open = sumOpen(e);
  const text = (cls) => el("div", { class: cls, lang: "uk" }, body.map((p) => el("p", {}, marked(p))));
  return el("article", { class: `sm-row ${e.tier}`, "data-i": i },
    el("div", { class: "sm-mark" }, el("span", { class: "tile" }, icon(SUM_TIERS[e.tier] || "stack", 15)), el("span", { class: "line" })),
    el("div", { class: "sm-body" },
      el("div", { class: "sm-head" }, el("span", { class: "n" }, sumTitle(e)), el("span", { class: "covers" }, sumCovers(e)),
        e.written ? el("span", { class: "written", title: e.written }, t("summaries.written", { time: dayTime(e.written, e.day) })) : "",
        e.tier === "room" ? el("span", { class: "sm-room" }, t("summaries.roomTag")) : "",
        e.stale ? el("span", { class: "sm-stale" }, icon("warning", 12), t("summaries.stale")) : ""),
      folded ? [el("p", { class: "sm-gist", lang: "uk" }, marked(e.gist)),
                body.length ? sumFold(e, i, `${t("summaries.detailed")} · ${plural("summaries.paragraphs", body.length, { n: body.length })}`) : "",
                open && body.length ? text("sm-detail") : ""]
        : [text(`sm-gist ${long && !open ? "clamp" : ""}`.trim()), long ? sumFold(e, i, t(open ? "summaries.less" : "summaries.more")) : ""],
      e.cut && (open || !folded) ? el("span", { class: "dim" }, t("summaries.cut")) : ""));
}

function sumRows(items, today) {  // the entries under their days
  const out = [];
  let day = null;
  items.forEach((e, i) => {
    if (e.day !== day) out.push(el("div", { class: "tk-day", "data-day": e.day }, talkDay(e.day, today), el("span", { class: "rule" })));
    out.push(sumRow(e, i));
    day = e.day;
  });
  return out;
}

function sumNothing() {  // none to show: nothing kept yet, or none for this question
  const asked = sumv.q || sumv.since || sumv.until, elsewhere = Object.entries(sumv.counts || {}).filter(([k, n]) => n && sumv.off.has(k));
  if (!asked && !elsewhere.length) return emptyState("stack", t("summaries.empty"), t("summaries.emptySub", { instance: sumv.instance }));
  return el("div", { class: "tk-none" }, icon("magnifying-glass", 26),
    el("span", { class: "t", lang: "uk" }, sumv.q ? t("history.noResults", { q: sumv.q }) : t("summaries.none")),
    elsewhere.length ? el("span", { class: "s" }, t("summaries.elsewhere", { what: elsewhere.map(([k, n]) => `${t(`summaries.tiers.${k}`)} ${count(n)}`).join(" · ") })) : "",
    el("div", { class: "acts" },
      asked ? el("button", { class: "btn btn-secondary", type: "button", onclick: () => { sumv.ui.search.value = ""; setSummaries({ q: "", since: "", until: "" }); } }, t("summaries.clear")) : "",
      elsewhere.length ? el("button", { class: "btn btn-secondary", type: "button", onclick: () => setSummaries({ off: new Set() }) }, t("summaries.everyLayer")) : ""));
}

function drawSummariesBar() {
  const { chips, search, since, until, dates } = sumv.ui;
  chips.forEach((b) => {
    const n = sumv.phase === "ok" && sumv.counts ? sumv.counts[b.dataset.tier] : null;
    b.setAttribute("aria-pressed", String(!sumv.off.has(b.dataset.tier)));
    b.children[b.children.length - 1].replaceChildren(n == null ? "" : count(n));
  });
  if (search.value.trim() !== sumv.q && document.activeElement !== search) search.value = sumv.q;
  for (const [field, value] of [[since, sumv.since], [until, sumv.until]]) if (document.activeElement !== field) field.value = value;
  dates.hidden = !sumv.since && !sumv.until;
}

function drawSummaries({ keep = false } = {}) {
  if (!sumv.ui || state.view !== "summaries" || sumv.instance !== state.instance) return;
  const { list, pane } = sumv.ui, name = sumv.instance, top = pane.scrollTop;
  if (sumv.phase !== "loading") list.removeAttribute("aria-busy");
  drawSummariesBar();
  if (sumv.phase === "old") { list.replaceChildren(emptyState("stack", t("summaries.old", { instance: name }), t("summaries.oldSub"))); return; }
  if (sumv.phase === "error") { list.replaceChildren(errorState(t("nav.views.summaries"), sumv.error)); return; }
  if (!sumv.items.length) { list.replaceChildren(sumNothing()); return; }
  const more = !sumv.next ? [] : [el("button", { class: "btn btn-secondary tk-more", type: "button", "data-key": "more", onclick: loadSummariesEarlier },
                                     icon("arrow-down", 13), t("summaries.loadEarlier"))];
  keepFocus(list, () => list.replaceChildren(...sumRows(sumv.items, isoLocal(Date.now()).slice(0, 10)), ...more));
  pane.scrollTop = keep ? top : 0;
}

async function loadSummaries() {  // the first page of the question the toolbar asks
  sumv.seq += 1;
  Object.assign(sumv, { phase: "loading", busy: false });
  sumv.ui.list.setAttribute("aria-busy", "true");
  const got = await askHer(sumv, "summaries", sumParams());
  if (got.stop) return;
  const page = got.page || { items: [], next: null, counts: null };
  Object.assign(sumv, { items: page.items, next: page.next, counts: page.counts, open: new Map(),
                        phase: got.old ? "old" : got.error ? "error" : "ok", error: got.error || "" });
  drawSummaries();
}

async function loadSummariesEarlier() {
  if (sumv.busy || !sumv.next || sumv.phase !== "ok") return;
  const seq = sumv.seq;
  sumv.busy = true;
  const got = await askHer(sumv, "summaries", sumParams(sumv.next));
  if (seq !== sumv.seq) return;
  sumv.busy = false;
  if (got.stop) return;
  if (!got.page) { showToast(got.error || t("summaries.old", { instance: sumv.instance }), "bad"); return; }
  Object.assign(sumv, { items: [...sumv.items, ...got.page.items], next: got.page.next });
  drawSummaries({ keep: true });
}

function sumTyped() {  // the toolbar's fields; a date half typed (a year of two digits, a part cleared) is still the last one asked
  const { search, since, until } = sumv.ui;
  const day = (f, was) => ((f.value ? f.value < "2000" : f.validity && f.validity.badInput) ? was : f.value);
  return { q: search.value.trim(), since: day(since, sumv.since), until: day(until, sumv.until) };
}

function setSummaries(patch) {  // with what is typed and not asked yet
  clearTimeout(sumv.timer);
  Object.assign(sumv, sumTyped(), patch);
  return loadSummaries();
}

function toggleTier(tier) {  // one stays on
  const off = new Set(sumv.off);
  if (!off.delete(tier)) off.add(tier);
  if (off.size < Object.keys(SUM_TIERS).length) setSummaries({ off });
}

function askSoon() {  // once the typing paused
  clearTimeout(sumv.timer);
  const next = sumTyped();
  if (Object.keys(next).some((k) => next[k] !== sumv[k])) sumv.timer = setTimeout(() => setSummaries({}), SUM_PAUSE_MS);
}

function summariesFrame() {
  const chips = Object.entries(SUM_TIERS).map(([tier, name]) => el("button", { class: `log-chip tk-ch ${tier === "room" ? "sm-dashed" : ""}`.trim(),
    type: "button", "data-tier": tier, onclick: () => toggleTier(tier) }, icon(name, 13), t(`summaries.tiers.${tier}`), el("span", { class: "n" })));
  const day = (key) => el("input", { class: "input mono", type: "date", "aria-label": t(`summaries.${key}`), title: t(`summaries.${key}`),
                                     onchange: askSoon });
  const since = day("since"), until = day("until");
  const search = el("input", { class: "input", lang: "uk", maxlength: "200", value: sumv.q, placeholder: t("summaries.search"),
                               "aria-label": t("summaries.searchLabel"), oninput: askSoon });
  const dates = el("button", { class: "btn btn-ghost", type: "button",
                               onclick: () => { since.value = ""; until.value = ""; setSummaries({ since: "", until: "" }); } }, t("summaries.allDates"));
  const again = el("button", { class: "btn btn-secondary btn-icon", type: "button", "aria-label": t("history.again"), title: t("history.again"),
                               onclick: () => loadSummaries() }, icon("arrows-clockwise", 13));
  const list = el("div", { class: "sm-list" }, loadingState(t("nav.views.summaries"), sumv.instance));
  const pane = el("div", { class: "sm-pane" }, list);
  sumv.ui = { chips, since, until, search, dates, list, pane };
  $("#summaries").replaceChildren(el("div", { class: "tk-bar" },
    el("div", { class: "tk-chips", role: "group", "aria-label": t("summaries.layers") }, chips.slice(0, -1), el("span", { class: "sm-sep" }), chips.slice(-1)),
    el("div", { class: "tk-jump" }, dates, since, el("span", { class: "dim" }, "–"), until,
      el("div", { class: "log-search tk-search sm-search" }, icon("magnifying-glass", 14), search), again)), pane);
  drawSummariesBar();
}

async function renderSummaries() {
  clearTimeout(sumv.timer);
  Object.assign(sumv, { instance: state.instance, items: [], next: null, counts: null, phase: "loading" });
  summariesFrame();
  await loadSummaries();
}

// --- the Facts view (v5.8 LUMI-380, design/v5/handoff/prototype/Memory.dc.html) --------------------------------------------
// What one instance believes about the owner (/api/agents/<agent>/<instance>/facts): newest first, or the identity core in
// the order her prompt takes it with a line after the last one that is in it, or the obsolete ones. A fact is corrected,
// marked obsolete, restored, pinned — one POST each, nothing deleted; a row changes where it stands, the core is read again
// (its order is the point). A running turn refuses (409): the dialog stays with the text and offers to try again.
const FACT_PAUSE_MS = 350;  // the search waits for the typing to pause
const FACT_READ_MAX = 200;  // the most facts one answer holds
const fcv = { instance: null, show: "all", obsolete: false, q: "", items: [], next: null, counts: null, matches: 0, embedder: null,
              phase: "loading", error: "", seq: 0, busy: false, acting: new Set(), marking: null, timer: null, ui: null };

function factParams(before, limit) {
  const p = new URLSearchParams({ show: fcv.show });
  if (fcv.obsolete && fcv.show !== "obsolete") p.set("obsolete", "true");
  if (fcv.q) p.set("q", fcv.q);
  if (before) p.set("before", before);
  if (limit) p.set("limit", String(limit));
  return p;
}

function factNote(f) {  // "corrected 2026-11-18 → «…»", "marked obsolete 2026-11-18"
  const when = (f.obsolete_when || "").slice(0, 10);
  if (!f.obsolete) return "";
  return f.replaced_by ? t(when ? "facts.corrected" : "facts.correctedOnce", { when, text: f.replaced_by })
    : t(when ? "facts.marked" : "facts.markedOnce", { when });
}

function factRow(f, i) {
  const off = fcv.acting.has(f.text) ? "true" : null, marks = (text) => (fcv.q ? markParts(text, fcv.q, false).map((x) => (x.hit ? el("mark", {}, x.t) : x.t)) : text);
  const byHand = f.pinned ?? f.core;  // v5.11: pinned by the owner; a server older than that says only "in the core"
  const pin = t(f.obsolete ? "facts.pinObsolete" : byHand ? (f.in_prompt ? "facts.pinned" : "facts.pinnedBelow") : !f.core ? "facts.pin"
    : f.in_prompt ? "facts.pinInPrompt" : "facts.pinBelow", { n: fcv.counts.in_prompt });
  const act = (action) => (ev) => (ev && ev.detail > 1 ? null : changeFact(action, f));  // a double click is one change
  return el("div", { class: `fc-row ${f.obsolete ? "gone" : ""} ${f.core && !f.obsolete ? "core" : ""}`.replace(/\s+/g, " ").trim(), "data-i": i },
    el("button", { class: `fc-pin ${f.in_prompt ? "in" : ""}`.trim(), type: "button", "aria-pressed": String(byHand), title: pin, "aria-label": pin,
                   "data-key": `pin-${i}`, disabled: f.obsolete ? "" : null, "aria-disabled": off, onclick: act(byHand ? "unpin" : "pin") }, icon(byHand ? "push-pin-fill" : "push-pin", 15)),
    el("div", { class: "fc-text" }, el("span", { class: "t", lang: "uk" }, marks(f.text)),
      f.source ? el("span", { class: "src", lang: "uk", title: f.source }, marks(f.source)) : "",
      f.obsolete ? el("span", { class: "note", lang: "uk" }, factNote(f)) : ""),
    el("div", { class: "fc-conf" }, el("div", { class: "bar" }, el("div", { style: `width:${Math.round(f.confidence * 100)}%` })),
      el("span", {}, f.confidence.toFixed(2))),
    el("span", { class: "fc-when", title: f.when }, (f.when || "").slice(0, 10)),
    el("div", { class: "fc-acts" },
      f.obsolete ? "" : el("button", { class: "btn btn-ghost", type: "button", title: t("facts.correct"), "aria-label": t("facts.correct"), "data-key": `edit-${i}`,
                                       "aria-disabled": off, onclick: () => (fcv.acting.has(f.text) ? null : openFact(f, i)) }, icon("pencil-simple", 14)),
      el("button", { class: "btn btn-ghost", type: "button", "data-key": `obsolete-${i}`, "aria-disabled": off, onclick: act(f.obsolete ? "restore" : "obsolete") },
         t(f.obsolete ? "facts.restore" : "facts.obsolete"))));
}

function factRows(items) {  // the rows; in the whole core, a line after the last fact that her prompt holds
  const last = fcv.show === "core" ? items.reduce((at, f, i) => (f.in_prompt ? i : at), -1) : -1, c = fcv.counts;
  const line = !fcv.q && last >= 0 && c.core > c.in_prompt && (items.length > last + 1 || !fcv.next);
  return items.flatMap((f, i) => [factRow(f, i), line && i === last
    ? el("div", { class: "fc-line" }, el("span", {}, t("facts.promptLine", { n: count(c.in_prompt), rest: count(c.core - c.in_prompt) })), el("span", { class: "rule" })) : ""]).filter(Boolean);
}

function factsNothing() {
  if (fcv.q) {
    return el("div", { class: "tk-none" }, icon("magnifying-glass", 26), el("span", { class: "t", lang: "uk" }, t("history.noResults", { q: fcv.q })),
      el("div", { class: "acts" }, el("button", { class: "btn btn-secondary", type: "button", onclick: () => { fcv.ui.search.value = ""; setFacts({ q: "" }); } }, t("history.clear"))));
  }
  const key = fcv.show === "all" ? "empty" : `empty_${fcv.show}`;
  return emptyState("list-bullets", t(`facts.${key}`), t(`facts.${key}Sub`, { instance: fcv.instance }));
}

function drawFactsBar() {
  const { filters, box, search, counted } = fcv.ui, c = fcv.counts;
  filters.forEach((r) => { r.checked = r.value === fcv.show; });
  box.checked = fcv.obsolete || fcv.show === "obsolete";
  box.disabled = fcv.show === "obsolete";
  if (search.value.trim() !== fcv.q && document.activeElement !== search) search.value = fcv.q;
  counted.replaceChildren(!c ? "" : [fcv.q ? plural("facts.matches", fcv.matches, { n: count(fcv.matches) }) : "", plural("facts.counts", c.current, { n: count(c.current) }),
    t("facts.countCore", { n: count(c.core) }), c.in_prompt < c.core ? t("facts.countPrompt", { n: count(c.in_prompt) }) : "", t("facts.countObsolete", { n: count(c.obsolete) })].filter(Boolean).join(" · "));
}

function drawFacts({ keep = false } = {}) {
  if (!fcv.ui || state.view !== "facts" || fcv.instance !== state.instance) return;
  const { list, pane, head, add } = fcv.ui, name = fcv.instance, top = pane.scrollTop;
  if (fcv.phase !== "loading") list.removeAttribute("aria-busy");
  drawFactsBar();
  head.hidden = fcv.phase !== "ok" || !fcv.items.length;
  add.hidden = fcv.phase === "old";
  if (fcv.phase === "old") { list.replaceChildren(emptyState("list-bullets", t("summaries.old", { instance: name }), t("facts.oldSub"))); return; }
  if (fcv.phase === "error") { list.replaceChildren(errorState(t("nav.views.facts"), fcv.error)); return; }
  if (!fcv.items.length) { list.replaceChildren(factsNothing()); return; }
  const more = !fcv.next ? [] : [el("button", { class: "btn btn-secondary tk-more", type: "button", "data-key": "more", onclick: loadMoreFacts }, icon("arrow-down", 13), t("facts.loadMore"))];
  keepFocus(list, () => list.replaceChildren(...factRows(fcv.items), ...more));
  pane.scrollTop = keep ? top : 0;
}

function takeFacts(page, items) {
  Object.assign(fcv, { items, next: page.next, counts: page.counts, matches: page.matches, embedder: page.embedder });
}

async function loadFacts() {  // the first page of the question the toolbar asks
  fcv.seq += 1;
  Object.assign(fcv, { phase: "loading", busy: false });
  fcv.ui.list.setAttribute("aria-busy", "true");
  const got = await askHer(fcv, "facts", factParams());
  if (got.stop) return;
  if (got.page) takeFacts(got.page, got.page.items); else Object.assign(fcv, { items: [], next: null, counts: null });
  Object.assign(fcv, { phase: got.old ? "old" : got.error ? "error" : "ok", error: got.error || "" });
  drawFacts();
}

async function loadMoreFacts() {
  if (fcv.busy || !fcv.next || fcv.phase !== "ok") return;
  const seq = fcv.seq;
  fcv.busy = true;
  const got = await askHer(fcv, "facts", factParams(fcv.next));
  if (seq !== fcv.seq) return;
  fcv.busy = false;
  if (got.stop) return;
  if (!got.page) { showToast(got.error || t("summaries.old", { instance: fcv.instance }), "bad"); return; }
  const here = new Set(fcv.items.map((f) => f.text));  // a fact added or brought back meanwhile stands above already
  takeFacts(got.page, [...fcv.items, ...got.page.items.filter((f) => !here.has(f.text))]);
  drawFacts({ keep: true });
}

async function rereadFacts() {  // the list again, as long as it was, the place on the screen kept
  const wanted = fcv.items.length;
  fcv.seq += 1;
  fcv.busy = false;
  let items = [], page = null;
  do {
    const got = await askHer(fcv, "facts", factParams(page && page.next, Math.min(FACT_READ_MAX, Math.max(wanted - items.length, 50))));
    if (got.stop) return;
    if (!got.page) { showToast(got.error || t("summaries.old", { instance: fcv.instance }), "bad"); return; }
    page = got.page;
    items = [...items, ...page.items];
  } while (page.next && items.length < wanted);
  takeFacts(page, items);
  fcv.phase = "ok";
  drawFacts({ keep: true });
}

async function remarkPrompt() {  // a core fact over the cap changed: another one came into her prompt or left it — the marks, by text
  const mine = fcv.marking = {}, held = new Set();
  let next = null;
  do {
    const limit = Math.min(FACT_READ_MAX, Math.max(fcv.counts.in_prompt, 1));
    const got = await askHer(fcv, "facts", new URLSearchParams({ show: "core", limit, ...(next ? { before: next } : {}) }));
    if (got.stop || mine !== fcv.marking) return;
    if (!got.page) { showToast(got.error || t("summaries.old", { instance: fcv.instance }), "bad"); return; }
    got.page.items.forEach((f) => { if (f.in_prompt) held.add(f.text); });
    next = held.size < got.page.counts.in_prompt ? got.page.next : null;
  } while (next);
  fcv.items = fcv.items.map((f) => ({ ...f, in_prompt: held.has(f.text) }));
  drawFacts({ keep: true });
}

// What a correction leaves on the screen: the row changes where it stands; a corrected text stands in the old one's place,
// the old one under it when the obsolete ones are shown; a new fact is on top. The list is read again when its order is the
// point (the core), when only the server knows what belongs in it (a new text in a search or among the obsolete ones), or when
// the last listed row changed and "Load more" goes on from it.
async function showChange(done) {
  const { before, after, counts } = done, was = fcv.counts, rewritten = !before || before.text !== after.text;
  if (fcv.phase !== "ok") { await loadFacts(); return; }  // another question meanwhile: its answer may be older than the change
  fcv.counts = counts;
  const found = before ? fcv.items.findIndex((f) => f.text === before.text) : -1;
  if (fcv.show === "core" || (rewritten && (fcv.q || fcv.show === "obsolete")) || (fcv.next && found === fcv.items.length - 1)) { await rereadFacts(); return; }
  const kept = fcv.items.filter((f, i) => i === found || f.text !== after.text), at = before ? kept.indexOf(fcv.items[found]) : -1;
  const asked = (f) => (fcv.show === "obsolete" ? f.obsolete : fcv.obsolete || !f.obsolete);
  if (!before) fcv.items = [after, ...kept];
  else if (!rewritten) {
    fcv.matches += asked(after) - asked(before);  // a row that left the question stands until the next reading
    if (at >= 0) fcv.items = kept.map((f, i) => (i === at ? after : f));
  } else if (at >= 0) {
    const old = { ...before, core: before.core, in_prompt: false, obsolete: true, replaced_by: after.text, obsolete_when: isoLocal(Date.now()) };
    fcv.items = [...kept.slice(0, at), after, ...(fcv.obsolete ? [old] : []), ...kept.slice(at + 1)];
  }
  drawFacts({ keep: true });
  if (((before && before.core) || after.core) && [was, counts].some((c) => c && c.core > c.in_prompt)) await remarkPrompt();
}

function sendFact(name, action, body) {  // to the instance it was asked on, whatever the switcher says by now
  return api(`/api/agents/${state.agent}/${name}/facts/${action}`, { method: "POST", body: JSON.stringify(body) });
}

async function changeFact(action, f) {  // one click: obsolete / restore / pin / unpin
  if (fcv.acting.has(f.text)) return;
  const name = fcv.instance;
  fcv.acting.add(f.text);
  drawFacts({ keep: true });
  try {
    const done = await sendFact(name, action, { fact: f.text });
    fcv.acting.delete(f.text);
    showToast(t(`facts.done.${action}`));
    if (name === state.instance && state.view === "facts") await showChange(done);
  } catch (e) {
    fcv.acting.delete(f.text);
    if (e.message === "401") return;
    showToast(e.status === 409 ? t("facts.refused") : e.message, "bad");
    if (name !== state.instance || state.view !== "facts") return;
    if (e.status === 409) drawFacts({ keep: true }); else await rereadFacts();  // it may have changed: the list as it is now
  }
}

function openFact(f, i) {  // the dialog: a new fact (none given), or a correction of one
  const start = f ? { text: f.text, confidence: f.confidence, core: f.core } : { text: "", confidence: 0.8, core: false };
  const now = { ...start }, name = fcv.instance;
  let saving = false, asking = false, refused = "", busy = false;
  const line = (text) => text.replace(/\s+/g, " ").trim(), edit = (patch) => { Object.assign(now, patch); asking = false; sync(); };
  const dirty = () => line(now.text) !== line(start.text) || now.confidence !== start.confidence || now.core !== start.core;
  const shown = el("span", { class: "mono" }, start.confidence.toFixed(2));
  const text = el("textarea", { class: "input", lang: "uk", rows: "3", maxlength: "500", id: "fact-text", oninput: (ev) => edit({ text: ev.target.value }) }, start.text);
  const range = el("input", { type: "range", min: "0", max: "1", step: "0.05", value: String(start.confidence), id: "fact-confidence",
                              oninput: (ev) => { edit({ confidence: Number(ev.target.value) }); shown.replaceChildren(now.confidence.toFixed(2)); } });
  const core = el("input", { type: "checkbox", checked: start.core ? "" : null, onchange: (ev) => edit({ core: ev.target.checked }) });
  const told = el("div", { class: "fc-told" }), acts = el("div", { class: "dialog-actions" });
  const close = () => {
    holdPage(null);
    document.removeEventListener("keydown", onKey, true);
    backdrop.remove();
    const back = [...$("#facts").querySelectorAll("[data-key]")].find((n) => n.dataset.key === (f ? `edit-${i}` : "add"));
    if (back) back.focus({ preventScroll: true });
  };
  const leave = () => {  // what was typed is lost by "Discard it" alone: a second Escape goes back to the text
    if (saving) return;
    if (!dirty()) { close(); return; }
    asking = !asking;
    sync();
    if (!asking) text.focus();
  };
  const save = async () => {
    if (saving || !dirty() || !line(now.text)) return;
    [saving, asking, refused, busy] = [true, false, "", false];
    sync();
    const body = f ? { fact: f.text, ...(line(now.text) !== line(start.text) ? { text: now.text } : {}), ...(now.confidence !== start.confidence ? { confidence: now.confidence } : {}),
                       ...(now.core !== start.core ? { core: now.core } : {}) } : { ...now };
    try {
      const done = await sendFact(name, f ? "correct" : "add", body);
      saving = false;
      close();
      showToast(t(!f ? "facts.done.add" : done.before.text === done.after.text ? "facts.done.same" : "facts.done.correct"));
      if (name === state.instance && state.view === "facts") await showChange(done);
    } catch (e) {
      [saving, busy, refused] = [false, e.status === 409, e.message];
      if (e.message === "401") { close(); return; }
      sync();
      if (!busy && name === state.instance && state.view === "facts") await rereadFacts();  // it may be written: the list behind says
    }
  };
  const sync = () => {
    const changed = line(now.text) !== line(start.text), makes = changed && fcv.embedder;
    told.replaceChildren(...[
      el("p", { class: "note" }, t(f ? "facts.keepsOld" : "facts.addNote"), makes ? ` ${t(fcv.embedder === "local" ? "facts.embedLocal" : "facts.embedPaid", { provider: fcv.embedder })}` : ""),
      refused ? el("div", { class: "fc-refused", role: "alert" }, icon(busy ? "hourglass-medium" : "warning-circle", 16), el("span", {}, busy ? t("facts.refused") : refused)) : "",
      asking ? el("div", { class: "fc-refused", role: "alert" }, icon("warning-circle", 16), el("span", {}, t("facts.leave"))) : ""].filter(Boolean));
    const lost = document.activeElement, held = lost !== box && box.contains(lost) && !acts.contains(lost);  // the buttons are made anew
    const plain = (label, onclick) => el("button", { class: "btn btn-secondary", type: "button", disabled: saving ? "" : null, onclick }, label);
    acts.replaceChildren(...(asking ? [plain(t("facts.discard"), close), plain(t("facts.keepEditing"), leave)]
      : [plain(t("common.confirm.cancel"), leave), el("button", { class: "btn btn-primary", type: "button", disabled: saving || !dirty() || !line(now.text) ? "" : null, onclick: save },
                                                      t(saving ? "facts.saving" : busy ? "facts.tryAgain" : "common.save"))]));
    if (!held) acts.children[acts.children.length - 1].focus();
  };
  const onKey = (ev) => {
    if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); if (!ev.repeat) leave(); }
    else if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); save(); }
  };
  const box = el("div", { class: `dialog confirm fact ${name === "prod" ? "prod" : "dev"}`, role: "dialog", "aria-modal": "true", "aria-label": t(f ? "facts.correct" : "facts.add"),
                          onclick: (ev) => ev.stopPropagation() },
    el("div", { class: "dialog-head" }, el("span", { class: `inst-tag ${name === "prod" ? "prod" : ""}`.trim() }, name), el("div", { class: "dialog-title" }, t(f ? "facts.correct" : "facts.add"))),
    el("div", { class: "field" }, el("label", { for: "fact-text" }, t("facts.text")), text),
    el("div", { class: "field" }, el("label", { for: "fact-confidence" }, `${t("facts.confidence")} · `, shown), range),
    el("label", { class: "fc-check" }, core, t("facts.inCore")), told, acts);
  let pressed = false;  // a drag from the text that ends outside is no click outside
  const backdrop = el("div", { class: "dialog-backdrop", onmousedown: (ev) => { pressed = ev.target === backdrop; },
                               onclick: (ev) => { if (pressed && ev.detail < 2) leave(); } }, box);
  holdPage(close);
  document.addEventListener("keydown", onKey, true);
  $("#dialog-root").append(backdrop);
  sync();
  text.focus();
  text.setSelectionRange(start.text.length, start.text.length);  // written on at its end
}

function setFacts(patch) {  // with the search as it is typed, asked or not
  clearTimeout(fcv.timer);
  Object.assign(fcv, { q: fcv.ui.search.value.trim() }, patch);
  return loadFacts();
}

function typeFacts(value) {
  clearTimeout(fcv.timer);
  const q = value.trim();
  if (q !== fcv.q) fcv.timer = setTimeout(() => setFacts({ q }), FACT_PAUSE_MS);
}

function factsFrame() {
  const filters = ["all", "core", "obsolete"].map((v) => el("input", { type: "radio", name: "fact-filter", value: v, checked: v === fcv.show ? "" : null,
                                                                        onchange: () => setFacts({ show: v }) }));
  const box = el("input", { type: "checkbox", onchange: (ev) => setFacts({ obsolete: ev.target.checked }) });
  const search = el("input", { class: "input", lang: "uk", maxlength: "200", value: fcv.q, placeholder: t("facts.search"), "aria-label": t("facts.searchLabel"),
                               oninput: (ev) => typeFacts(ev.target.value) });
  const counted = el("span", { class: "fc-count", role: "status" });
  const again = el("button", { class: "btn btn-secondary btn-icon", type: "button", "aria-label": t("history.again"), title: t("history.again"), onclick: () => { loadFacts(); loadReview(); } },
                   icon("arrows-clockwise", 13));
  const review = el("button", { class: "btn btn-secondary", type: "button", hidden: "", title: t("facts.review.hint"), "data-key": "review", onclick: startReview }, icon("sparkle", 13), t("facts.review.button"));
  const add = el("button", { class: "btn btn-primary", type: "button", "data-key": "add", onclick: () => openFact(null) }, icon("plus", 13), t("facts.add"));
  const head = el("div", { class: "fc-row fc-head", hidden: "" }, el("span", {}), ["fact", "confidence", "when"].map((k) => el("span", {}, t(`facts.head.${k}`))), el("span", {}));
  const list = el("div", { class: "fc-list" }, loadingState(t("nav.views.facts"), fcv.instance));
  const pane = el("div", { class: "sm-pane" }, head, list);
  fcv.ui = { filters, box, search, counted, add, head, list, pane };
  rev.ui = { button: review, bars: el("div", { class: "rv-bars", hidden: "" }), prop: el("div", { class: "rv", hidden: "" }), pane };
  $("#facts").replaceChildren(el("div", { class: "tk-bar" },
    el("div", { class: "seg log-seg", role: "radiogroup", "aria-label": t("facts.filter") }, filters.map((r, i) =>
      el("label", { class: "seg-opt" }, r, t(`facts.filters.${["all", "core", "obsolete"][i]}`)))),
    el("label", { class: "fc-check" }, box, t("facts.showObsolete")),
    el("div", { class: "log-search tk-search fc-search" }, icon("magnifying-glass", 14), search), counted,
    el("div", { class: "tk-jump" }, again, review, add)), rev.ui.bars, rev.ui.prop, pane);
  drawFactsBar();
}

async function renderFacts() {
  clearTimeout(fcv.timer);
  Object.assign(fcv, { instance: state.instance, items: [], next: null, counts: null, phase: "loading", acting: new Set() });
  if (rev.instance !== state.instance) Object.assign(rev, { instance: state.instance, id: null, busy: "" });
  Object.assign(rev, { view: null, open: false, note: "", lost: "", drawn: "" });
  factsFrame();
  await Promise.all([loadFacts(), loadReview()]);
}

// --- the review of the facts (v5.11 LUMI-394) ---------------------------------------------------------------------------------
// Claude reads every fact and proposes what is obsolete and a new identity core (/api/agents/<agent>/<instance>/facts/review);
// the server runs it and keeps the proposal, this page asks how it goes. A line under the toolbar says so. The proposal takes
// the list's place, a tick box on every line: Apply sends what is ticked, nothing else. A core fact proposed to go is the
// owner's call — never ticked beforehand —, a fact pinned by hand stays in the core. A refusal leaves the ticks as they are.
const REVIEW_POLL_MS = 4000;
const REVIEW_PART = 100;  // the lines of a list drawn at once
const REVIEW_LISTS = ["calls", "duplicates", "outdated", "irrelevant"];
const rev = { instance: null, seq: 0, view: null, lost: "", id: null, drop: new Set(), core: new Set(), shown: {}, open: false, busy: "", note: "",
              drawn: "", timer: null, ui: null };

const reviewHere = (name) => rev.instance === name && name === state.instance && state.view === "facts";
const reviewAt = (iso) => whenShort(iso, isoLocal(Date.now()).slice(0, 10));  // "14:05" today, "12-24 14:05" before it
const reviewAbout = (x) => `$${x.toFixed(2)}`;  // an estimate, in cents
const reviewProposal = () => rev.view.review.proposal;
const reviewCore = () => reviewProposal().core.filter((x) => !x.pinned && rev.core.has(x.n) && !rev.drop.has(x.n)).map((x) => x.n);

async function loadReview() {
  clearTimeout(rev.timer);
  rev.seq += 1;
  const got = await askHer(rev, "facts/review");
  if (got.stop || !reviewHere(rev.instance)) return;
  rev.lost = got.error || "";
  if (got.page) takeReview(got.page); else drawReview();
  if (rev.view && rev.view.state === "running") rev.timer = setTimeout(() => { if (reviewHere(rev.instance)) loadReview(); }, REVIEW_POLL_MS);
}

function takeReview(view) {
  const review = view.review, ran = rev.view && rev.view.state === "running";
  rev.view = view;
  if (review && review.proposal && review.id !== rev.id) {  // another proposal: what it ticks itself
    const p = review.proposal;
    Object.assign(rev, { id: review.id, note: "", shown: {}, drop: new Set(REVIEW_LISTS.slice(1).flatMap((k) => p[k].map((x) => x.n))),
                         core: new Set(p.core.map((x) => x.n)) });
  }
  if (view.state !== "ready") rev.open = false;
  if (ran && view.state === "ready") showToast(t("facts.review.readyToast"));
  if (ran && view.state === "failed") showToast(t("facts.review.failedToast"), "bad");
  drawReview();
}

function reviewLines() {  // what stands under the toolbar: the review that runs, waits or failed, and the last applied one
  const v = rev.view, r = v && v.review, line = (tone, ic, ...rest) => el("div", { class: `rv-line ${tone}` }, icon(ic, 15, ic === "circle-notch" ? "spin" : ""), ...rest);
  const act = (key, label, onclick, cls = "btn-secondary") => el("button", { class: `btn ${cls}`, type: "button", "data-key": key, disabled: rev.busy ? "" : null, onclick }, label);
  if (!v) return [];
  const spent = r && t("facts.review.spent", { cost: usd(r.usage.cost) }), out = [];
  if (v.state === "running") {
    out.push(line("", "circle-notch", el("span", {}, [t("facts.review.running", { model: r.model, n: count(r.facts), at: reviewAt(r.started) }),
      t("facts.review.progress", { done: r.done, calls: r.calls }), spent, rev.lost ? t("facts.review.lost") : ""].filter(Boolean).join(" · "))));
  } else if (v.state === "ready" && !rev.open) {
    const p = r.proposal, gone = REVIEW_LISTS.slice(1).reduce((n, k) => n + p[k].length, 0);
    out.push(line("on", "sparkle", el("span", {}, [t("facts.review.ready", { at: reviewAt(r.finished) }), t("facts.review.readyGone", { n: count(gone) }),
      p.calls.length ? t("facts.review.readyCalls", { n: count(p.calls.length) }) : "", p.core.length ? t("facts.review.readyCore", { n: count(p.core.length) }) : "", spent].filter(Boolean).join(" · ")),
      act("review-open", t("facts.review.look"), () => { rev.open = true; drawReview(); rev.ui.prop.scrollTop = 0; focusReview("review-back"); }, "btn-primary")));
  } else if (v.state === "failed") {
    out.push(line("bad", "warning-circle", el("span", {}, `${t("facts.review.failed", { at: reviewAt(r.finished || r.started), why: r.error })} · ${spent}`)));
  }
  if (v.last && !rev.open && v.state !== "running") {
    const l = v.last, stayed = l.skipped.length;
    out.push(line("", "check-circle", el("span", {}, [t("facts.review.applied", { at: reviewAt(l.ts) }), plural("facts.review.appliedGone", l.obsolete, { n: count(l.obsolete) }),
      l.core == null ? t("facts.review.coreStays") : t("facts.review.appliedCore", { n: count(l.core) })].join(" · ")),
      stayed ? el("details", {}, el("summary", {}, plural("facts.review.skipped", stayed, { n: count(stayed) })), l.skipped.map((x) => el("div", { lang: "uk" }, x))) : "",
      act("review-undo", t("facts.review.undo"), undoReview)));
  }
  if (rev.note && !rev.open) out.push(line("bad", "warning-circle", el("span", { role: "alert" }, rev.note)));
  return out;
}

function focusReview(key) {
  const on = [...$("#facts").querySelectorAll("[data-key]")].find((n) => n.dataset.key === key);
  if (on) on.focus({ preventScroll: true });
}

function drawReview() {
  if (!rev.ui || !reviewHere(rev.instance)) return;
  const { button, bars, prop, pane } = rev.ui, v = rev.view;
  button.hidden = !v || (v.next && !v.next.facts);
  button.disabled = !!rev.busy || !v || v.state === "running";
  const now = JSON.stringify([v && { ...v, review: v.review && { ...v.review, proposal: null } }, rev.open, rev.busy, rev.note, rev.lost]);
  if (now !== rev.drawn) keepFocus(bars, () => bars.replaceChildren(...reviewLines()));  // the same words aren't said twice
  rev.drawn = now;
  bars.hidden = !bars.children.length;
  const fresh = rev.open && (prop.hidden || rev.ui.drawn !== rev.id);  // another proposal took its place: its own lines, not the old ones
  prop.hidden = !rev.open;
  pane.hidden = rev.open;
  if (!rev.open) prop.replaceChildren(); else if (fresh) keepFocus(prop, drawProposal); else syncProposal();
}

// One line of the proposal: its tick box, the fact, the one that stays in its place, the reason in the model's words.
function proposalLine(x, box) {
  return el("label", { class: "rv-row" }, box, el("span", { class: "rv-fact" },
    el("span", {}, el("span", { class: "t", lang: "uk" }, x.text), x.pinned ? [" ", el("span", { class: "rv-tag" }, icon("push-pin-fill", 12), t("facts.review.pinned"))] : "",
      x.held === false ? [" ", el("span", { class: "rv-tag new" }, t("facts.review.new"))] : ""),
    x.other ? el("span", { class: "rv-other" }, t(`facts.review.${(x.kind || x.list) === "outdated" ? "newer" : "stays"}`), " ", el("span", { lang: "uk" }, `«${x.other.text}»`)) : "",
    x.why || x.kind ? el("span", { class: "rv-why" }, [x.kind ? t(`facts.review.kind.${x.kind}`) : "", x.why].filter(Boolean).join(" — ")) : ""));
}

function proposalBox(set, n, label) {
  return el("input", { type: "checkbox", checked: set.has(n) ? "" : null, "aria-label": label, onchange: (ev) => {
    if (ev.target.checked) set.add(n); else set.delete(n);
    syncProposal();
  } });
}

function proposalSection(key, items, set) {  // a list with its tick box for all of it, drawn in parts
  const boxes = rev.ui.boxes[key] = new Map(), rows = el("div", { class: "rv-rows" });
  const all = el("input", { type: "checkbox", "aria-label": t("facts.review.all", { list: t(`facts.review.lists.${key}`) }), onchange: (ev) => {
    items.filter((x) => !(key === "core" && x.pinned)).forEach((x) => (ev.target.checked ? set.add(x.n) : set.delete(x.n)));
    syncProposal();
  } });
  const ticked = el("span", { class: "n" }), draw = () => {
    const upto = rev.shown[key] || REVIEW_PART, left = items.length - upto;
    items.slice(boxes.size, upto).forEach((x) => {
      const box = proposalBox(set, x.n, x.text);
      boxes.set(x.n, box);
      rows.append(proposalLine({ ...x, list: key }, box));
    });
    more.hidden = left <= 0;
    more.replaceChildren(t("facts.review.more", { n: count(Math.min(left, REVIEW_PART)), left: count(left) }));
  };
  const more = el("button", { class: "btn btn-secondary tk-more", type: "button", onclick: () => { rev.shown[key] = (rev.shown[key] || REVIEW_PART) + REVIEW_PART; draw(); syncProposal(); } });
  draw();
  rev.ui.heads[key] = { all, ticked, items, set };
  return el("section", { class: `rv-sec ${key}`, "aria-label": t(`facts.review.lists.${key}`) },
    el("div", { class: "rv-head" }, all, el("h3", {}, t(`facts.review.lists.${key}`)), ticked), el("p", { class: "note" }, t(`facts.review.about.${key}`)), rows, more);
}

function drawProposal() {
  const r = rev.view.review, p = r.proposal, ui = rev.ui;
  Object.assign(ui, { drawn: rev.id, boxes: {}, heads: {}, leaves: el("section", { class: "rv-sec leaves" }), sum: el("span", { class: "rv-sum", role: "status" }),
                      told: el("span", { class: "rv-told", role: "alert" }), apply: el("button", { class: "btn btn-primary", type: "button", onclick: applyReview }, t("facts.review.apply")) });
  const sections = REVIEW_LISTS.filter((k) => p[k].length).map((k) => proposalSection(k, p[k], rev.drop));
  const facts = [t("facts.review.of", { at: reviewAt(r.finished), model: r.model, n: count(r.facts) }), t("facts.review.cost", { cost: usd(r.usage.cost), estimate: reviewAbout(r.estimate) }),
                 r.ignored ? plural("facts.review.ignored", r.ignored, { n: count(r.ignored) }) : ""].filter(Boolean).join(" · ");
  ui.prop.replaceChildren(el("div", { class: "rv-top" },
    el("button", { class: "btn btn-secondary", type: "button", "data-key": "review-back", onclick: closeProposal }, icon("arrow-left", 13), t("facts.review.back")), el("span", { class: "dim" }, facts)),
    ...(sections.length ? sections : [el("p", { class: "note" }, t("facts.review.nothing"))]),
    ...(p.core.length ? [proposalSection("core", p.core, rev.core), ui.leaves] : [el("p", { class: "note" }, t("facts.review.noCore"))]),
    el("div", { class: "rv-foot" }, ui.apply, el("div", { class: "rv-says" }, ui.sum, ui.told)));
  syncProposal();
}

function reviewSum() {  // what Apply does with what is ticked
  const chosen = reviewCore().length, core = chosen && chosen + reviewProposal().core.filter((x) => x.pinned).length;
  return [plural("facts.review.willGo", rev.drop.size, { n: count(rev.drop.size) }), core ? t("facts.review.willCore", { n: count(core) }) : t("facts.review.coreStays")].join(" · ");
}

function syncProposal() {  // what is ticked, on the boxes and in the words; the lines themselves stay, with the place read
  const ui = rev.ui, p = reviewProposal(), chosen = reviewCore(), held = !!p.core.length;
  for (const [key, h] of Object.entries(ui.heads)) {
    const mine = h.items.filter((x) => !(key === "core" && x.pinned)), gone = (x) => key === "core" && rev.drop.has(x.n), on = mine.filter((x) => h.set.has(x.n) && !gone(x)).length;
    Object.assign(h.all, { checked: !!on && on === mine.length, indeterminate: !!on && on < mine.length, disabled: !!rev.busy || !mine.length });
    h.ticked.replaceChildren(t("facts.review.ticked", { n: count(on), all: count(mine.length) }));
    for (const x of h.items) {
      const box = ui.boxes[key].get(x.n), locked = key === "core" && x.pinned;
      if (box) Object.assign(box, { checked: locked || (h.set.has(x.n) && !gone(x)), disabled: !!rev.busy || locked || gone(x) });
    }
  }
  if (held) {
    const kept = new Set([...chosen, ...p.core.filter((x) => x.pinned).map((x) => x.n)]);
    const out = chosen.length ? [...p.leaves, ...p.core.filter((x) => x.held && !kept.has(x.n))].filter((x) => !rev.drop.has(x.n)) : [];
    ui.leaves.hidden = !out.length;
    ui.leaves.replaceChildren(el("div", { class: "rv-head" }, el("h3", {}, t("facts.review.lists.leaves")), el("span", { class: "n" }, count(out.length))),
      el("p", { class: "note" }, t("facts.review.about.leaves")), ...out.map((x) => el("div", { class: "rv-row" }, el("span", {}), el("span", { class: "rv-fact" }, el("span", { class: "t", lang: "uk" }, x.text)))));
  }
  ui.sum.replaceChildren(reviewSum());
  ui.told.replaceChildren(rev.note);
  ui.apply.disabled = !!rev.busy || (!rev.drop.size && !chosen.length);
  ui.apply.replaceChildren(t(rev.busy === "apply" ? "facts.review.applying" : "facts.review.apply"));
}

function closeProposal() {
  Object.assign(rev, { open: false, note: "" });
  drawReview();
  focusReview("review-open");
}

async function reviewWrite(busy, path, body, done) {  // one write: its refusal said where it was asked, the ticks as they were
  const name = rev.instance;
  Object.assign(rev, { busy, note: "" });
  drawReview();
  try {
    const answer = await sendFact(name, path, body);
    if (rev.instance === name) rev.busy = "";
    showToast(done(answer));
    if (reviewHere(name)) { await Promise.all([loadReview(), busy === "start" ? null : loadFacts()]); return true; }
  } catch (e) {
    if (rev.instance === name) rev.busy = "";
    if (e.message === "401") return false;
    if (!reviewHere(name)) { showToast(e.message, "bad"); return false; }
    const lost = !e.status || e.status === 502;  // the answer alone may be lost, or another review took this one's place: read how it is
    await Promise.all([loadReview(), lost && busy !== "start" ? loadFacts() : null]);
    if (!reviewHere(name)) return false;
    rev.note = e.message;
    drawReview();
    if (rev.open && busy === "apply") rev.ui.apply.focus({ preventScroll: true });
  }
  return false;
}

async function startReview() {
  const name = rev.instance, next = rev.view && rev.view.next;
  if (rev.busy || !next) return;
  const body = el("div", {}, el("p", {}, t("facts.review.startBody", { model: next.model, n: count(next.facts), calls: next.calls })), el("p", {}, t("facts.review.startCost", { cost: reviewAbout(next.cost) })),
                  el("p", {}, t("facts.review.startAfter")), rev.view.state === "ready" ? el("p", {}, t("facts.review.startReplaces")) : "");
  const confirm = await askConfirm(name, t("facts.review.startTitle", { instance: name }), { always: true, body, action: t("facts.review.start") });
  if (reviewHere(name)) focusReview("review");
  if (confirm === null || !reviewHere(name) || rev.busy) return;
  await reviewWrite("start", "review", { confirm }, () => t("facts.review.started"));
}

async function applyReview() {
  const name = rev.instance, id = rev.id, core = reviewCore();
  if (rev.busy) return;
  const confirm = await askConfirm(name, t("facts.review.applyTitle", { instance: name }), {
    body: el("div", {}, el("p", {}, reviewSum()), el("p", {}, t("facts.review.applyBody"))), action: t("facts.review.apply") });  // prod alone asks
  if (reviewHere(name) && rev.open) rev.ui.apply.focus({ preventScroll: true });
  if (confirm === null || !reviewHere(name) || rev.busy || rev.id !== id) return;
  if (await reviewWrite("apply", "review/apply", { id, drop: [...rev.drop], ...(core.length ? { core } : {}), confirm }, () => t("facts.review.appliedToast"))) focusReview("review-undo");
}

async function undoReview() {
  const name = rev.instance;
  if (rev.busy) return;
  const confirm = await askConfirm(name, t("facts.review.undoTitle"), { always: true, body: t("facts.review.undoBody"), action: t("facts.review.undo") });
  if (reviewHere(name)) focusReview("review-undo");
  if (confirm === null || !reviewHere(name) || rev.busy) return;
  if (await reviewWrite("undo", "review/undo", { confirm }, (done) => (done.skipped.length ? plural("facts.review.undoneBut", done.skipped.length, { n: count(done.skipped.length) }) : t("facts.review.undone")))) focusReview(rev.view.state === "ready" ? "review-open" : "review");
}

// --- her: what the four views of v5.9 share -----------------------------------------------------------------------------------
function herOld(iconName, name) { return emptyState(iconName, t("her.old", { instance: name }), t("her.oldSub")); }

function againButton(onclick) {
  return el("button", { class: "btn btn-secondary btn-icon", type: "button", "aria-label": t("history.again"), title: t("history.again"), onclick },
    icon("arrows-clockwise", 13));
}

function openOutside(href) { window.open(href, "_blank", "noopener,noreferrer"); }  // an address from her text: a new tab that knows nothing of this one

// What this page gives /static/reader.js, the window's renderer of her markdown (desktop/ui/reader.js).
function readerHost(own) {
  return { plain: false, open: () => {}, jump: () => {}, picture: () => Promise.reject(new Error("no pictures here")), external: openOutside,
           words: { external: t("reader.external"), open: t("reader.open"), openFile: (path) => t("reader.openFile", { path }) }, ...own };
}

// --- the Thoughts view (v5.9 LUMI-384, design/v5/handoff/prototype/Thoughts.dc.html) ------------------------------------------
// One instance's thought stream (/api/agents/<agent>/<instance>/thoughts), the newest first under their days: each with its
// time, her face for its emotion, its kind, whether it was spoken, the states that fed it. The chips choose kinds, several at
// once, none chosen is every kind; the counts are the server's, over the whole stream. Read-only; a text is a text node.
const THOUGHT_ICONS = { think: "cloud", wonder: "sparkle", learn: "book-open", imagine: "paint-brush", catchup: "newspaper", brief: "sun-horizon",
                        explore: "compass", journal: "book-open-text", prompt: "chat-text", search: "magnifying-glass", lookup: "magnifying-glass",
                        share: "paper-plane-tilt", review: "clock-counter-clockwise", recall: "clock-counter-clockwise", note: "note-pencil",
                        events: "calendar-blank", gaze: "eye", dream: "moon" };
const THOUGHT_PAGE = 50;
const thv = { instance: null, kinds: new Set(), spoken: "", date: "", items: [], next: null, stats: null, days: {}, counts: null, phase: "loading",
              error: "", seq: 0, busy: false, ui: null };

function thoughtParams(before) {
  const p = new URLSearchParams({ limit: String(THOUGHT_PAGE) });
  if (before) p.set("before", before);
  else if (thv.date) p.set("date", thv.date);
  for (const kind of thv.kinds) p.append("kind", kind);
  if (thv.spoken) p.set("spoken", thv.spoken);
  return p;
}

function seedLabel(name) { return STRINGS.thoughts.seeds[name] || name; }

function thoughtRow(x) {
  return el("article", { class: `th-row ${x.spoken ? "said" : ""}`.trim() },
    el("div", { class: "th-at" }, el("span", { class: "t", title: x.when }, x.when.slice(11, 16)),
      el("span", { class: "emoji", title: x.emotion }, HER_EMOJI[x.emotion] || "")),
    el("div", { class: "th-body" },
      el("div", { class: "th-meta" }, el("span", { class: "k" }, icon(THOUGHT_ICONS[x.kind] || "cloud", 13), x.kind), el("span", {}, x.emotion),
        el("span", { class: "sp" }, icon(x.spoken ? "speaker-high" : "eye-slash", 13), t(x.spoken ? "thoughts.spoken" : "thoughts.silent")),
        (x.seeds || []).length ? el("span", { class: "from" }, t("thoughts.from", { what: x.seeds.map(seedLabel).join(" · ") })) : ""),
      paragraphs(x.text).map((p) => el("p", { lang: "uk" }, p))));
}

function thoughtRows(items, today) {
  const out = [];
  let day = null;
  for (const x of items) {
    const d = x.when.slice(0, 10), n = thv.days[d];
    if (d !== day) out.push(el("div", { class: "tk-day", "data-day": d }, talkDay(d, today), n ? el("span", { class: "n" }, plural("thoughts.count", n, { n: count(n) })) : "",
                                 el("span", { class: "rule" })));
    out.push(thoughtRow(x));
    day = d;
  }
  return out;
}

function thoughtNothing() {
  const filtered = thv.kinds.size || thv.spoken;
  const any = thv.counts ? Object.keys(thv.counts).length : filtered || thv.date;  // a server before v5.9 doesn't count the kinds
  if (!any) return emptyState("cloud", t("thoughts.empty"), t("thoughts.emptySub", { instance: thv.instance }));
  return el("div", { class: "tk-none" }, icon("cloud", 26), el("span", { class: "t" }, t(thv.date && thv.stats.total ? "thoughts.noneBefore" : "thoughts.none", { day: thv.date })),
    el("div", { class: "acts" },
      filtered ? el("button", { class: "btn btn-secondary", type: "button", onclick: () => setThoughts({ kinds: new Set(), spoken: "" }) }, t("thoughts.clear")) : "",
      thv.date ? el("button", { class: "btn btn-secondary", type: "button", onclick: () => setThoughts({ date: "" }) }, t("thoughts.latest")) : ""));
}

function drawThoughtsBar() {
  const { chips, total, date, latest, spoken } = thv.ui, s = thv.phase === "ok" ? thv.stats : null;
  const kinds = [...new Set([...Object.keys(thv.counts || {}).sort((a, b) => thv.counts[b] - thv.counts[a] || (a < b ? -1 : 1)), ...thv.kinds])];
  const chip = (key, on, onclick, ...inside) => el("button", { class: "log-chip tk-ch", type: "button", "data-key": `kind-${key}`, "aria-pressed": String(on), onclick }, ...inside);
  keepFocus(chips, () => chips.replaceChildren(...(kinds.length ? [chip("", !thv.kinds.size, () => setThoughts({ kinds: new Set() }), t("thoughts.everyKind"))] : []),
    ...kinds.map((k) => chip(k, thv.kinds.has(k), () => toggleKind(k), icon(THOUGHT_ICONS[k] || "cloud", 13), k, el("span", { class: "n" }, count((thv.counts || {})[k] || 0))))));
  spoken.forEach((r) => { r.checked = r.value === thv.spoken; });
  total.replaceChildren(!s || !s.total ? "" : [plural("thoughts.count", s.total, { n: count(s.total) }), t("thoughts.perDay", { n: s.per_day }),
                                               thv.spoken ? "" : t("thoughts.share", { n: Math.round(s.spoken_share * 100) })].filter(Boolean).join(" · "));
  if (document.activeElement !== date) date.value = thv.date;
  latest.hidden = !thv.date;
}

function drawThoughts({ keep = false } = {}) {
  if (!thv.ui || state.view !== "thoughts" || thv.instance !== state.instance) return;
  const { list, pane } = thv.ui, top = pane.scrollTop;
  list.removeAttribute("aria-busy");
  drawThoughtsBar();
  if (thv.phase === "old") { list.replaceChildren(herOld("cloud", thv.instance)); return; }
  if (thv.phase === "error") { list.replaceChildren(errorState(t("nav.views.thoughts"), thv.error)); return; }
  if (!thv.items.length) { list.replaceChildren(thoughtNothing()); return; }
  const more = !thv.next ? [] : [el("button", { class: "btn btn-secondary tk-more", type: "button", "data-key": "more", onclick: loadThoughtsEarlier },
                                    icon("arrow-down", 13), t("thoughts.loadEarlier"))];
  keepFocus(list, () => list.replaceChildren(...thoughtRows(thv.items, isoLocal(Date.now()).slice(0, 10)), ...more), () => pane);
  pane.scrollTop = keep ? top : 0;
}

async function loadThoughts() {
  thv.seq += 1;
  Object.assign(thv, { phase: "loading", busy: false });
  thv.ui.list.setAttribute("aria-busy", "true");
  const got = await askHer(thv, "thoughts", thoughtParams());
  if (got.stop) return;
  const page = got.page || { items: [], next: null, stats: null, days: {}, kind_counts: null };
  Object.assign(thv, { items: page.items, next: page.next, stats: page.stats, days: page.days, counts: page.kind_counts,
                       phase: got.old ? "old" : got.error ? "error" : "ok", error: got.error || "" });
  drawThoughts();
}

async function loadThoughtsEarlier() {
  if (thv.busy || !thv.next || thv.phase !== "ok") return;
  const seq = thv.seq;
  thv.busy = true;
  const got = await askHer(thv, "thoughts", thoughtParams(thv.next));
  if (seq !== thv.seq) return;
  thv.busy = false;
  if (got.stop) return;
  if (!got.page) { showToast(got.error || t("her.old", { instance: thv.instance }), "bad"); return; }
  Object.assign(thv, { items: [...thv.items, ...got.page.items], next: got.page.next, days: { ...got.page.days, ...thv.days } });
  drawThoughts({ keep: true });
}

function setThoughts(patch) {
  Object.assign(thv, patch);
  drawThoughtsBar();
  return loadThoughts();
}

function toggleKind(kind) {
  const kinds = new Set(thv.kinds);
  if (!kinds.delete(kind)) kinds.add(kind);
  return setThoughts({ kinds });
}

function thoughtsFrame() {
  const chips = el("div", { class: "tk-chips th-kinds", role: "group", "aria-label": t("thoughts.kind") });
  const spoken = ["", "true", "false"].map((v) => el("input", { type: "radio", name: "thought-spoken", value: v, onchange: () => setThoughts({ spoken: v }) }));
  const total = el("span", { class: "th-total", role: "status" });
  const date = el("input", { class: "input mono", type: "date", "aria-label": t("history.jumpTo"),
                             onchange: (ev) => { if (ev.target.value >= "2000" || !ev.target.value) setThoughts({ date: ev.target.value }); } });
  const latest = el("button", { class: "btn btn-ghost", type: "button", onclick: () => { date.value = ""; setThoughts({ date: "" }); } }, t("thoughts.latest"));
  const list = el("div", { class: "th-list" }, loadingState(t("nav.views.thoughts"), thv.instance));
  const pane = el("div", { class: "sm-pane", tabindex: "-1" }, list);
  thv.ui = { chips, spoken, total, date, latest, list, pane };
  $("#thoughts").replaceChildren(el("div", { class: "tk-bar" }, chips,
    el("div", { class: "seg log-seg", role: "radiogroup", "aria-label": t("thoughts.spokenLabel") }, spoken.map((r, i) => el("label", { class: "seg-opt" }, r, t(`thoughts.${["any", "said", "kept"][i]}`)))),
    total, el("div", { class: "tk-jump" }, latest, el("label", {}, t("history.jumpTo"), date), againButton(() => loadThoughts()))), pane);
  drawThoughtsBar();
}

async function renderThoughts() {
  Object.assign(thv, { instance: state.instance, items: [], next: null, stats: null, days: {}, counts: null, phase: "loading" });
  thoughtsFrame();
  await loadThoughts();
}

// --- the Journal view (v5.9 LUMI-384, design/v5/handoff/prototype/Journal.dc.html) --------------------------------------------
// Her journal on one instance (/api/agents/<agent>/<instance>/journal and /journal/<date>): the days by month, one day beside
// them — its stamp, which the code wrote, apart from her entries. Her prose goes through the shared reader as prose: no link
// into her files and no picture, since the journal lives outside her sandbox.
const jnv = { instance: null, days: [], truncated: false, day: null, entry: null, phase: "loading", error: "", dayError: "", seq: 0, ui: null };

function monthName(ymd) { return new Date(`${ymd.slice(0, 7)}-01T00:00:00Z`).toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }); }

function weekdayName(ymd, how) { return new Date(`${ymd}T00:00:00Z`).toLocaleDateString("en-US", { weekday: how, timeZone: "UTC" }); }

function journalDays() {
  const months = {};
  for (const d of jnv.days) months[d.date.slice(0, 7)] = (months[d.date.slice(0, 7)] || 0) + 1;
  const out = [];
  let month = null;
  for (const d of jnv.days) {
    const m = d.date.slice(0, 7);
    if (m !== month) out.push(el("div", { class: "jr-month" }, el("span", {}, monthName(d.date)), el("span", { class: "n" }, plural("journal.days", months[m], { n: months[m] }))));
    month = m;
    out.push(el("button", { class: "jr-pick", type: "button", "data-key": `day-${d.date}`, "aria-current": String(d.date === jnv.day), onclick: () => openDay(d.date) },
      el("span", { class: "d" }, `${d.date.slice(5)} · ${weekdayName(d.date, "short")}`, el("span", { class: "n" }, plural("journal.entries", d.sections, { n: d.sections }))),
      el("span", { class: "m", lang: d.mood ? "uk" : "en" }, d.mood || (!d.stamp ? t("journal.noStampShort") : d.mood === undefined ? "" : t("journal.noMood")))));
  }
  if (jnv.truncated) out.push(el("p", { class: "note" }, t("journal.truncated", { n: count(jnv.days.length) })));
  return out;
}

function journalStamp(stamp) {
  if (!stamp) return el("p", { class: "note" }, t("journal.noStamp"));
  const cell = (key, cls, ...inside) => el("div", { class: `cell ${cls}`.trim() }, el("span", { class: "kicker" }, t(`journal.${key}`)), ...inside);
  return el("div", { class: "jr-stamp" },
    stamp.mood ? cell("mood", "", el("span", { class: "mood", lang: "uk" }, stamp.mood)) : "",
    (stamp.biorhythms || []).length ? cell("biorhythms", "", stamp.biorhythms.map((b) => el("span", { class: "bio" }, el("span", { lang: "uk" }, b.name),
      el("span", { class: "v" }, `${rhythm(b.value)} ${b.label}`)))) : "",
    stamp.forecast ? cell("forecast", "wide", el("span", { lang: "uk" }, stamp.forecast)) : "");
}

function journalStep(day, key, iconName) {
  return el("button", { class: "btn btn-secondary", type: "button", "data-key": key, disabled: day ? null : "", onclick: () => openDay(day.date) },
    key === "older" ? icon(iconName, 13) : "", day ? `${t(`journal.${key}`)} · ${day.date.slice(5)}` : t(`journal.${key}None`), key === "newer" ? icon(iconName, 13) : "");
}

function journalPage() {
  const entry = jnv.entry, i = entry ? jnv.days.findIndex((d) => d.date === entry.date) : -1, day = jnv.days[i];
  if (jnv.dayError) return errorState(t("nav.views.journal"), jnv.dayError);
  if (!day) return loadingState(t("nav.views.journal"), jnv.instance);
  const host = readerHost({ plain: true });
  return el("article", { class: "jr-day" },
    el("header", {}, el("span", { class: "kicker hers" }, t("journal.title", { agent: agentName() })), el("h1", {}, `${weekdayName(day.date, "long")}, ${day.date}`),
      el("span", { class: "meta" }, [plural("journal.entries", day.sections, { n: day.sections }), sizeOf(day.size),
                                     t("journal.dayOf", { i: count(jnv.days.length - i), n: count(jnv.days.length) })].join(" · "))),
    journalStamp(entry.stamp),
    (entry.sections || []).map((s) => el("div", { class: "jr-entry" }, el("span", { class: "at" }, s.time || ""), el("div", { class: "her-md", lang: "uk" }, readerBlocks(host, s.text, "").blocks))),
    el("div", { class: "jr-steps" }, journalStep(jnv.days[i + 1], "older", "arrow-left"), journalStep(jnv.days[i - 1], "newer", "arrow-right")));
}

function drawJournal() {
  if (!jnv.ui || state.view !== "journal" || jnv.instance !== state.instance) return;
  const root = $("#journal"), { days, page } = jnv.ui;
  if (jnv.phase !== "ok" || !jnv.days.length) {
    root.replaceChildren(el("div", { class: "jr-none" }, jnv.phase === "old" ? herOld("book-open-text", jnv.instance)
      : jnv.phase === "error" ? errorState(t("nav.views.journal"), jnv.error)
        : emptyState("book-open-text", t("journal.empty"), t("journal.emptySub", { instance: jnv.instance }))));
    return;
  }
  keepFocus(root, () => {
    days.replaceChildren(...journalDays());
    page.replaceChildren(journalPage());
  }, () => [...days.children].find((n) => n.dataset.key === `day-${jnv.day}`));
}

async function openDay(date) {  // the day it shows stays until the asked one is here
  jnv.seq += 1;
  Object.assign(jnv, { day: date, dayError: "" });
  jnv.ui.page.setAttribute("aria-busy", "true");
  drawJournal();
  const current = [...jnv.ui.days.children].find((n) => n.dataset.key === `day-${date}`);
  if (current) current.scrollIntoView({ block: "nearest" });
  const got = await askHer(jnv, `journal/${date}`);
  if (got.stop) return;
  Object.assign(jnv, { entry: got.page || null, dayError: got.page ? "" : got.error || t("her.old", { instance: jnv.instance }) });
  jnv.ui.page.removeAttribute("aria-busy");
  jnv.ui.page.scrollTop = 0;
  drawJournal();
}

async function renderJournal() {  // the days again, and the day it showed; the newest when this instance has none of that date
  jnv.seq += 1;
  Object.assign(jnv, { instance: state.instance, days: [], entry: null, dayError: "", phase: "loading" });
  const days = el("nav", { class: "jr-days", "aria-label": t("journal.daysLabel") }), page = el("div", { class: "jr-page" });
  jnv.ui = { days, page };
  const got = await askHer(jnv, "journal");
  if (got.stop) return;
  const list = got.page || { days: [], truncated: false };
  Object.assign(jnv, { days: list.days, truncated: list.truncated, phase: got.old ? "old" : got.error ? "error" : "ok", error: got.error || "" });
  if (!list.days.length) { drawJournal(); return; }
  if (state.view === "journal") $("#journal").replaceChildren(el("div", { class: "jr" }, days, page));
  await openDay(list.days.some((d) => d.date === jnv.day) ? jnv.day : list.days[0].date);
}

// --- the Gallery view (v5.9 LUMI-385, design/v5/handoff/prototype/Gallery.dc.html) --------------------------------------------
// Her pictures on one instance (/api/agents/<agent>/<instance>/images), the newest first, and those in her trash: a grid
// whose thumbnails are asked for as they come near the screen, and one picture large with how it was made, as far as the
// ledgers say. The pictures come through fetch (the token stays in a header) and live as blob: addresses. v5.10 (LUMI-390): an
// open picture is saved, renamed, moved to the trash and restored; the grid and its counts follow in their place.
const GALLERY_PAGE = 60;

function pictureStore() {  // pictures as blob: addresses, each asked for once; clear() gives their memory back
  let kept = new Map();
  const load = async (name, route, path) => {
    const r = await fetch(`/api/agents/${state.agent}/${name}/${route}?path=${encodeURIComponent(path)}`, { headers: { Authorization: `Bearer ${state.token}` } });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`);
    return URL.createObjectURL(await r.blob());
  };
  return {
    url(name, route, path) {  // → a promise of the address; one that failed is asked for again
      const key = `${name}|${route}|${path}`, held = kept;
      if (!held.has(key)) {
        held.set(key, load(name, route, path));
        held.get(key).catch(() => held.delete(key));
      }
      return held.get(key);
    },
    clear() {
      const old = kept;
      kept = new Map();
      for (const p of old.values()) p.then((url) => URL.revokeObjectURL(url), () => {});
    },
  };
}

const gav = { instance: null, trash: false, folder: null, set: {}, items: [], next: null, total: 0, bytes: 0, folders: [], truncated: false, since: null, counts: {},
              phase: "loading", error: "", seq: 0, busy: null, ui: null, thumbs: pictureStore(), watch: null };
let lightbox = null;  // closes the open picture

function leavePictures(view) {  // another view is drawn: an open picture closes, what the last view held is given back
  if (lightbox) lightbox();
  if (view !== "files") rdv.pictures.clear();
  if (view === "gallery") return;
  gav.thumbs.clear();
  if (gav.watch) gav.watch.disconnect();
}

function fileSize(n) { return n == null || n < 1024 * 1024 ? sizeOf(n) : `${(n / 1024 / 1024).toFixed(1)} MB`; }

function minuteOf(iso) { return String(iso || "").slice(0, 16).replace("T", " "); }

function nameOf(path) { return path.slice(path.lastIndexOf("/") + 1); }

function folderName(folder) { return folder ? `${folder}/` : t("files.root"); }

function pictureFacts(item) {  // [label, value] of one picture: what is known; a list of files knows less than the gallery
  const dash = t("gallery.notRecorded"), rows = [];
  const row = (key, value) => { if (value) rows.push([t(`gallery.${key}`), value]); };
  row("size", item.size == null ? "" : fileSize(item.size));
  row("pixels", item.width && item.height ? `${item.width} × ${item.height}` : "");
  row(item.ts ? "made" : "modified", minuteOf(item.ts || item.modified));
  if (item.recorded !== undefined) {
    row("model", item.made ? item.made.model : dash);
    row("origin", item.made ? [item.made.origin, channelLabel(item.made.channel)].filter(Boolean).join(" · ") : "");
    row("sent", item.sent.length ? item.sent.map(minuteOf).join(", ") : item.recorded ? t("gallery.notSent") : dash);
  }
  row("from", item.from);
  row("trashed", minuteOf(item.trashed));
  return rows;
}

const inTrash = (path) => path.split("/")[0] === TRASH;

// One picture over the page. `items()` is the list it was opened from (it may grow; v5.10: a picture moved away leaves it),
// `later.is()` whether it has a next page and `later.load()` loads it (→ whether the list grew), `thumb(item)` the small picture
// to show meanwhile, `back(item)` the node the focus returns to, `changed(item, done)` tells the opener what an action did
// (`done` null: the answer was lost), so that its list and its view follow.
function openLightbox({ instance, items, at, total, later, thumb, back, since, changed }) {
  const full = pictureStore();
  let shown = 0, stepping = false, open = true, naming = null;
  const button = (key, name, onclick) => el("button", { class: "btn btn-secondary btn-icon", type: "button", "aria-label": t(`gallery.${key}`), title: t(`gallery.${key}`), onclick }, icon(name, 15));
  const prev = button("prev", "arrow-left", () => step(-1)), next = button("next", "arrow-right", () => step(1)), shut = button("close", "x", () => close());
  const place = el("span", { class: "kicker", role: "status" }), stage = el("div", { class: "lb-stage" }), about = el("div", { class: "lb-about" });
  const title = el("div", { class: "lb-title" }), acts = el("div", { class: "lb-acts" });
  const close = () => {
    if (dialogClose && dialogClose !== close) dialogClose();  // a question over it goes with it, as Cancel
    open = false;
    lightbox = null;
    full.clear();
    holdPage(null);
    document.removeEventListener("keydown", onKey, true);
    root.remove();
    const to = back(items()[at]);
    if (to) to.focus({ preventScroll: true });
  };
  const steps = () => {
    const on = document.activeElement;
    prev.disabled = at === 0;
    next.disabled = at + 1 >= items().length && !(later && later.is());
    if ((on === prev && prev.disabled) || (on === next && next.disabled)) shut.focus();
  };
  const where = () => {
    place.replaceChildren(t("gallery.place", { i: count(at + 1), n: count(Math.max(total, items().length)) }));
    steps();
  };
  const named = () => {  // the name, or the field that changes it, and what can be done with the picture
    const item = items()[at], parts = item.path.split("/"), gone = inTrash(item.path);
    const act = (key, name, label, onclick, cls = "btn-secondary") => el("button", { class: `btn btn-block ${cls}`, type: "button", "data-key": `lb-${key}`, onclick }, icon(name, 14), label);
    const save = downloadButton(instance, item.path);
    save.classList.add("btn-block");
    title.replaceChildren(naming ? naming.node : el("span", { class: "name" }, nameOf(item.path)), parts.length > 1 ? el("span", { class: "path" }, item.path) : "");
    acts.replaceChildren(gone && parts.length > 3 ? el("p", { class: "note" }, t("gallery.withFolder", { folder: parts[2] })) : "",
      gone && parts.length === 3 ? act("restore", "arrow-counter-clockwise", t("gallery.restore"), () => move(item, "restore"), "btn-primary") : "", save,
      ...(gone ? [] : [act("rename", "pencil-simple", t("gallery.rename"), () => rename(item)), act("trash", "trash", t("gallery.moveToTrash"), () => move(item, "trash"), "btn-secondary danger")]));
  };
  const rename = (item) => {
    const mine = nameField({ instance, path: item.path, end: (got) => {
      if (naming === mine) naming = null;
      acted(item, got);
      if (!open || items()[at] !== item) return;
      named();
      [...acts.querySelectorAll("[data-key]")].find((n) => n.dataset.key === "lb-rename").focus();
    } });
    naming = mine;
    named();
    mine.start();
  };
  const move = async (item, action) => acted(item, await moveFile(instance, action, item.path));
  const acted = async (item, got) => {  // the opener's list first, then what is shown: the next picture, else the one before, else nothing
    if (got.lost) changed(item, null);
    if (!got.done) return;
    const was = items().indexOf(item);
    changed(item, got.done);
    if (!open || was < 0 || items().includes(item)) return;
    total -= 1;
    if (was < at) at -= 1;
    else if (was === at) {
      if (at >= items().length && later && later.is()) await later.load();
      if (!open) return;
      if (!items().length) { close(); return; }
      at = Math.min(at, items().length - 1);
      draw();
      shut.focus();
      return;
    }
    where();
  };
  const draw = () => {
    const item = items()[at], turn = shown += 1, here = () => open && turn === shown;
    full.clear();
    const img = el("img", { class: "lb-img", alt: item.path }), note = el("div", { class: "lb-note", role: "status" }, t("gallery.opening"));
    const facts = () => about.replaceChildren(el("dl", {}, pictureFacts(item).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)])),
      item.recorded === false ? el("p", { class: "note" }, since ? t("gallery.since", { day: since.slice(0, 10) }) : t("gallery.noLedger"))
        : item.recorded && !item.made ? el("p", { class: "note" }, t("gallery.noCall")) : "",
      inTrash(item.path) ? el("p", { class: "note" }, t("gallery.trashNote")) : "");
    img.addEventListener("load", () => {  // the first load may be the thumbnail's
      if (!here() || !img.dataset.full || item.width) return;
      Object.assign(item, { width: img.naturalWidth, height: img.naturalHeight });
      facts();
    });
    stage.replaceChildren(img, note);
    naming = null;
    named();
    facts();
    where();
    if (thumb) thumb(item).then((url) => { if (here() && !img.dataset.full) img.setAttribute("src", url); }, () => {});
    full.url(instance, "files/raw", item.path).then((url) => {
      if (!here()) return;
      img.setAttribute("data-full", "true");
      img.setAttribute("src", url);
      note.replaceChildren();
    }, (e) => { if (here()) note.replaceChildren(t("gallery.cannot", { error: e.message })); });
  };
  const step = async (by) => {
    if (stepping || at + by < 0) return;
    if (at + by >= items().length) {  // the last one listed: the next page
      if (!later || !later.is()) return;
      stepping = true;
      const grew = await later.load();
      stepping = false;
      if (!open) return;
      if (!grew) { steps(); return; }  // it said why; the next press asks again
    }
    at += by;
    draw();
  };
  const onKey = (ev) => {
    if (ev.metaKey || ev.ctrlKey || ev.altKey || ev.shiftKey || dialogClose !== close) return;  // a question over it has its own keys
    if (naming && ev.target === naming.input) return;  // so has the field of the name
    const does = { Escape: close, ArrowLeft: () => step(-1), ArrowRight: () => step(1) }[ev.key];
    if (does) { ev.preventDefault(); ev.stopPropagation(); does(); }
  };
  const root = el("div", { class: "lightbox", role: "dialog", "aria-modal": "true", "aria-label": t("gallery.about") },
    el("div", { class: "lb-pic", onclick: (ev) => { if (ev.target.tagName !== "IMG") close(); } }, stage),
    el("aside", { class: "lb-side" }, el("div", { class: "lb-head" }, place, prev, next, shut), title, about, acts, el("div", { class: "lb-keys" }, el("span", {}, t("gallery.keys")), el("span", {}, t("gallery.esc")))));
  lightbox = close;
  holdPage(close);
  document.addEventListener("keydown", onKey, true);
  $("#dialog-root").append(root);
  shut.focus();
  draw();
}

function galleryParams(before) {
  const p = new URLSearchParams({ limit: String(GALLERY_PAGE) });
  if (before) p.set("before", before);
  if (gav.folder !== null) p.set("folder", gav.folder);
  if (gav.trash) p.set("trash", "true");
  return p;
}

function chosenFolder() { return gav.folder === null ? null : gav.folders.find((f) => f.folder === gav.folder) || { count: 0, bytes: 0 }; }

function galleryTotal() { const f = chosenFolder(); return f ? f.count : gav.total; }

function pictureTile(item) {
  const box = el("span", { class: "ga-pic" }), at = minuteOf(item.trashed || item.ts || item.modified);
  const tile = el("button", { class: `ga-tile ${item.trashed ? "gone" : ""}`.trim(), type: "button", "data-key": item.path, title: item.path, onclick: () => openTile(item) },
    box, el("span", { class: "n" }, nameOf(item.path)), el("span", { class: "d" }, item.trashed ? t("gallery.movedAt", { when: at }) : at));
  const name = gav.instance;
  tile.near = () => gav.thumbs.url(name, "thumb", item.path).then((url) => box.replaceChildren(el("img", { src: url, alt: "" })), () => box.replaceChildren(el("span", { class: "bad" }, t("gallery.broken"))));
  return tile;
}

function openTile(item) {  // the list it stands in stays the picture's, whatever the grid asks for meanwhile
  const set = gav.set, name = gav.instance;
  let list = gav.items;
  const grown = () => gav.set === set && gav.items.length > list.length;
  const load = async () => {
    if (!grown()) await loadGalleryEarlier();
    if (!grown()) return false;
    list = gav.items;
    return true;
  };
  const again = () => { if (gav.instance === name && state.view === "gallery") loadGallery(); };
  const changed = (x, done) => {
    if (!done) { again(); return; }  // its answer was lost: the pictures as they are now
    const from = x.path, same = gav.items === list, gone = inTrash(done.to) !== inTrash(from);
    if (gone) list = list.filter((y) => y !== x); else x.path = done.to;
    if (gav.set !== set || gav.phase !== "ok") { again(); return; }  // the grid was read anew since: once more, with this in it
    if (gone) gav.items = same ? list : gav.items.filter((y) => y !== x);
    galleryFollows(x, from, gone);
  };
  openLightbox({ instance: name, items: () => list, at: list.indexOf(item), total: galleryTotal(), since: gav.since, changed,
                 later: { is: () => grown() || (gav.items === list && !!gav.next), load },
                 thumb: (x) => gav.thumbs.url(name, "thumb", x.path),
                 back: (x) => { const tiles = [...gav.ui.grid.children]; return (x && tiles.find((n) => n.dataset.key === x.path)) || tiles[0]; } });
}

function galleryFollows(x, from, gone) {  // one picture renamed, or moved away: its tile and the sums, the rest of the grid stays as it is
  const tile = [...gav.ui.grid.children].find((n) => n.dataset.key === from), f = gav.folders.find((y) => y.folder === x.folder);
  if (!gone) {
    const next = pictureTile(x);
    if (tile) { tile.replaceWith(next); watchTiles([next]); }
    return;
  }
  if (tile) tile.remove();
  gav.total -= 1;
  if (gav.bytes != null) gav.bytes -= x.size;
  if (f) Object.assign(f, { count: f.count - 1, bytes: f.bytes - x.size });
  gav.folders = gav.folders.filter((y) => y.count > 0);
  for (const [tab, by] of [[gav.trash ? "trash" : "pictures", -1], [gav.trash ? "pictures" : "trash", 1]]) if (gav.counts[tab] != null) gav.counts[tab] += by;
  if (gav.items.length || gav.next) drawGalleryBar(); else drawGallery();
}

function drawGalleryBar() {
  const { tabs, folder, sum, order } = gav.ui, ok = gav.phase === "ok", f = chosenFolder(), size = f ? f.bytes : gav.bytes;
  tabs.forEach(({ input, n }) => {
    const c = gav.counts[input.value];
    input.checked = (input.value === "trash") === gav.trash;
    n.replaceChildren(c == null ? "" : ` · ${count(c)}`);
  });
  order.replaceChildren(t(gav.trash ? "gallery.lastMoved" : "gallery.newest"));
  folder.hidden = !ok || (gav.folders.length < 2 && gav.folder === null);
  const known = gav.folder === null || gav.folders.some((x) => x.folder === gav.folder) ? gav.folders : [...gav.folders, { folder: gav.folder, count: 0 }];
  folder.replaceChildren(el("option", { value: "*" }, t("gallery.allFolders")), ...known.map((x) => el("option", { value: `/${x.folder}` }, `${folderName(x.folder)} · ${count(x.count)}`)));
  folder.value = gav.folder === null ? "*" : `/${gav.folder}`;
  sum.replaceChildren(!ok || !galleryTotal() ? "" : `${plural("gallery.count", galleryTotal(), { n: count(galleryTotal()) })}${size == null ? "" : ` · ${fileSize(size)}`}`);
}

function watchTiles(tiles) {  // a thumbnail is asked for when its tile comes near the screen
  if (typeof IntersectionObserver === "undefined") { tiles.forEach((n) => n.near()); return; }
  if (!gav.watch) {
    gav.watch = new IntersectionObserver((seen) => {
      for (const x of seen) if (x.isIntersecting) { gav.watch.unobserve(x.target); x.target.near(); }
    }, { root: gav.ui.pane, rootMargin: "400px" });
  }
  tiles.forEach((n) => gav.watch.observe(n));
}

function drawGallery(added = null) {  // the whole grid, or only the tiles of the page that just came
  if (!gav.ui || state.view !== "gallery" || gav.instance !== state.instance) return;
  const { list, grid, pane } = gav.ui;
  list.removeAttribute("aria-busy");
  drawGalleryBar();
  const more = !gav.next ? "" : el("button", { class: "btn btn-secondary tk-more", type: "button", "data-key": "more", onclick: loadGalleryEarlier }, icon("arrow-down", 13), t("gallery.loadEarlier"));
  const note = gav.truncated && !gav.next ? el("p", { class: "note" }, t("gallery.truncated")) : "";
  if (gav.phase === "old") { list.replaceChildren(herOld("images-square", gav.instance)); return; }
  if (gav.phase === "error") { list.replaceChildren(errorState(t("nav.views.gallery"), gav.error)); return; }
  if (!gav.items.length) {
    list.replaceChildren(emptyState(gav.trash ? "trash" : "images-square", t(gav.trash ? "gallery.emptyTrash" : "gallery.empty"),
                                    t(gav.trash ? "gallery.emptyTrashSub" : "gallery.emptySub", { instance: gav.instance })));
    return;
  }
  const tiles = (added || gav.items).map(pictureTile);
  keepFocus(list, () => {
    if (added) grid.append(...tiles); else grid.replaceChildren(...tiles);
    list.replaceChildren(grid, more, note);
  }, () => tiles[0]);
  if (!added) pane.scrollTop = 0;
  watchTiles(tiles);
}

async function loadGallery() {
  gav.seq += 1;
  Object.assign(gav, { phase: "loading", busy: null });
  gav.thumbs.clear();
  if (gav.watch) { gav.watch.disconnect(); gav.watch = null; }
  gav.ui.list.setAttribute("aria-busy", "true");
  const other = askHer(gav, "images", new URLSearchParams({ limit: "1", ...(gav.trash ? {} : { trash: "true" }) }));  // the other tab's count
  const got = await askHer(gav, "images", galleryParams());
  if (got.stop) return;
  const page = got.page || { items: [], next: null, total: 0, bytes: 0, folders: [], truncated: false, recorded_from: null };
  Object.assign(gav, { set: {}, items: page.items, next: page.next, total: page.total, bytes: page.bytes, folders: page.folders, truncated: page.truncated, since: page.recorded_from,
                       counts: { ...gav.counts, [gav.trash ? "trash" : "pictures"]: got.page ? page.total : null }, phase: got.old ? "old" : got.error ? "error" : "ok", error: got.error || "" });
  drawGallery();
  const rest = await other;
  if (rest.stop || !rest.page) return;
  gav.counts[gav.trash ? "pictures" : "trash"] = rest.page.total;
  if (gav.instance === state.instance && state.view === "gallery") drawGalleryBar();
}

function loadGalleryEarlier() {  // one page at a time: who asks meanwhile waits for the same one
  if (gav.busy) return gav.busy;
  if (!gav.next || gav.phase !== "ok") return Promise.resolve();
  const seq = gav.seq;
  const asked = (async () => {
    const got = await askHer(gav, "images", galleryParams(gav.next));
    if (seq !== gav.seq) return;
    gav.busy = null;
    if (got.stop) return;
    if (!got.page) { showToast(got.error || t("her.old", { instance: gav.instance }), "bad"); return; }
    Object.assign(gav, { items: [...gav.items, ...got.page.items], next: got.page.next });
    drawGallery(got.page.items);
  })();
  gav.busy = asked;
  return asked;
}

function setGallery(patch) {
  Object.assign(gav, patch);
  drawGalleryBar();
  return loadGallery();
}

function galleryFrame() {
  const tabs = [["pictures", "images-square"], ["trash", "trash"]].map(([value, name]) => ({ n: el("span", {}), name,
    input: el("input", { type: "radio", name: "gallery-tab", value, onchange: () => setGallery({ trash: value === "trash", folder: null }) }) }));
  const folder = el("select", { class: "input", "aria-label": t("gallery.folder"), onchange: (ev) => setGallery({ folder: ev.target.value === "*" ? null : ev.target.value.slice(1) }) });
  const sum = el("span", { class: "th-total", role: "status" }), order = el("span", { class: "ga-order" }), grid = el("div", { class: "ga-grid" });
  const list = el("div", { class: "ga-list" }, loadingState(t("nav.views.gallery"), gav.instance)), pane = el("div", { class: "sm-pane" }, list);
  gav.ui = { tabs, folder, sum, order, grid, list, pane };
  $("#gallery").replaceChildren(el("div", { class: "tk-bar" },
    el("div", { class: "seg log-seg", role: "radiogroup", "aria-label": t("gallery.which") }, tabs.map((x) => el("label", { class: "seg-opt" }, x.input, icon(x.name, 13), t(`gallery.${x.input.value}`), x.n))),
    folder, sum, el("div", { class: "tk-jump" }, order, againButton(() => loadGallery()))), pane);
  drawGalleryBar();
}

async function renderGallery() {
  if (gav.instance !== state.instance) Object.assign(gav, { folder: null, counts: {} });
  Object.assign(gav, { instance: state.instance, set: {}, items: [], next: null, total: 0, bytes: 0, folders: [], truncated: false, since: null, phase: "loading" });
  galleryFrame();
  await loadGallery();
}

// --- the actions on her files (v5.10 LUMI-389/390): the window's (v4.5), asked through the panel ------------------------------
// Upload, download, rename, the move to the trash and back, for the Files view and an open picture. Her server decides (a taken
// name, the caps, the sandbox) and its refusals are shown in its words. An action belongs to the instance it was asked on:
// its answer names that instance when another one is on the screen by then.
const UPLOAD_MAX = 10 * 1024 * 1024;  // the largest file her server takes
const underWay = new Set();

async function once(key, run) {  // a second press while the first is on its way does nothing (→ {})
  if (underWay.has(key)) return {};
  underWay.add(key);
  try { return await run(); } finally { underWay.delete(key); }
}

function tellFiles(name, text, tone = "ok", stays = false) {
  showToast(name === state.instance ? text : t("files.onInstance", { instance: name, text }), tone, stays);
}

async function sendFile(name, action, query, body) {  // → { done }, { error, lost } (lost: it may have been done), or {} on a sign-out
  try {
    return { done: await api(`/api/agents/${state.agent}/${name}/files/${action}${query}`, { method: "POST", body }) };
  } catch (e) {
    return e.message === "401" ? {} : { error: e.message, lost: !e.status || e.status === 502 };
  }
}

const renameFile = (name, path, to) => once(`${name}|${path}`, async () => {
  const got = await sendFile(name, "rename", "", JSON.stringify({ path, name: to }));
  if (got.done) tellFiles(name, t("files.renamed", { name: nameOf(got.done.to) }));
  return got;
});

const moveFile = (name, action, path) => once(`${name}|${path}`, async () => {  // "trash" or "restore", asked first in the window's words
  const from = document.activeElement;
  const ok = await confirmDialog({ instance: name, title: t(`files.${action}Title`, { path }), body: t(`files.${action}Body`),
                                   action: t(action === "trash" ? "files.moveToTrash" : "files.restore"), typed: false });
  if (ok === null) {
    if (from) from.focus({ preventScroll: true });
    return {};
  }
  const got = await sendFile(name, action, "", JSON.stringify({ path }));
  if (got.done) tellFiles(name, t(`files.${action}Done`, { name: nameOf(path), path: got.done.to }));
  if (got.error) tellFiles(name, t("files.refused", { name: nameOf(path), reason: got.error }), "bad");
  return got;
});

const downloadFile = (name, path, button) => once(`get|${name}|${path}`, async () => {  // fetched with the token, saved as a blob
  button.disabled = true;
  try {
    const r = await fetch(`/api/agents/${state.agent}/${name}/files/download?path=${encodeURIComponent(path)}`, { headers: { Authorization: `Bearer ${state.token}` } });
    if (r.status === 401) { logout(t("signin.refused")); return; }
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`);
    const url = URL.createObjectURL(await r.blob()), a = el("a", { href: url, download: nameOf(path) });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    tellFiles(name, t("files.downloaded", { name: nameOf(path) }));
  } catch (e) {
    tellFiles(name, t("files.refused", { name: nameOf(path), reason: e.message }), "bad");
  } finally {
    button.disabled = false;
  }
});

function downloadButton(name, path) {
  const b = el("button", { class: "btn btn-secondary", type: "button", "data-key": "download", onclick: () => downloadFile(name, path, b) }, icon("download-simple", 13), t("common.download"));
  return b;
}

// A name changed in its place: the stem selected, Enter saves, Esc leaves it as it was. A refusal stays under it with what was
// typed. `node` holds the field; `end(got)` is told what became of it ({}: left).
function nameField({ instance, path, dir = false, end }) {
  const name = nameOf(path), dot = dir ? -1 : name.lastIndexOf("."), said = el("p", { class: "fl-bad", role: "alert" });
  const save = async () => {
    if (input.readOnly) return;
    if (input.value.trim() === name) { end({}); return; }
    input.readOnly = true;
    said.replaceChildren();
    const got = await renameFile(instance, path, input.value);
    input.readOnly = false;
    if (got.error && !got.lost && input.isConnected) {
      said.replaceChildren(got.error);
      input.focus();
    } else {
      if (got.error) tellFiles(instance, t("files.refused", { name, reason: got.error }), "bad");
      end(got);
    }
  };
  const input = el("input", { class: "input", type: "text", autocomplete: "off", spellcheck: "false", "data-key": `name-${path}`, "aria-label": t("files.newName", { name }),
                              onkeydown: (ev) => {
                                const does = ev.isComposing ? null : { Enter: save, Escape: () => { if (!input.readOnly) end({}); } }[ev.key];
                                if (does) { ev.preventDefault(); ev.stopPropagation(); does(); }
                              } });
  input.value = name;
  return { path, input, node: el("div", { class: "fl-name" }, input, el("span", { class: "hint" }, t("files.nameKeys")), said),
           start: () => { input.focus(); input.setSelectionRange(0, dot > 0 ? dot : name.length); } };
}

// --- the Files view (v5.9 LUMI-386, design/v5/handoff/prototype/Files.dc.html) ------------------------------------------------
// Her sandbox on one instance: a folder (/api/agents/<agent>/<instance>/files) and beside it one text file in the reader
// (…/files/text) — her markdown through /static/reader.js, or its raw lines. A link to her other file opens here, only
// inside her sandbox; a picture opens large. What is open stands in the address (?dir=…&file=…), so the browser's Back and
// Forward go through it. v5.10 (LUMI-389): Upload into the open folder, and a row's rename, move to the trash and restore.
const TRASH = ".trash";  // where the window's actions move a file (v4.5)
const OUTLINE_FROM = 4;  // headings: a longer text lists its contents
const flv = { instance: null, dir: "", listed: "", entries: [], truncated: false, missing: false, phase: "loading", error: "", seq: 0, ui: null, naming: null, sending: null };
const rdv = { instance: null, path: "", doc: null, kind: "", raw: false, anchor: "", heads: [], phase: "none", error: "", seq: 0, pictures: pictureStore() };

function parentOf(path) { return path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : ""; }

function inFolder(dir, name) { return dir ? `${dir}/${name}` : name; }

function filesQuery(view) {  // the address keeps the folder and the open file
  if (view !== "files") return "";
  const p = new URLSearchParams();
  if (flv.dir) p.set("dir", flv.dir);
  if (rdv.path) p.set("file", rdv.path);
  return String(p) ? `?${p}` : "";
}

function filesFrom(hash) {
  const p = new URLSearchParams(String(hash || "").split("?")[1] || "");
  return { dir: p.get("dir") || "", file: p.get("file") || "" };
}

function placeAsked() {  // the address's place; a step of the history made on the other instance → the top folder, its files aren't here
  const on = (history.state || {}).on, other = on && on !== state.instance;
  history.replaceState({ on: state.instance }, "", other ? hashFor("files", "agent", state.agent) : location.hash);
  return other ? { dir: "", file: "" } : filesFrom(location.hash);
}

function keepPlace() {  // a step of the browser's history
  const h = hashFor("files", "agent", state.agent) + filesQuery("files");
  if (location.hash !== h) history.pushState({ on: state.instance }, "", h);
}

function setPlace({ dir, file }) {  // → [the folder is another one, the file is]
  const changed = [dir !== flv.dir, file !== rdv.path];
  Object.assign(flv, { dir, instance: state.instance });
  if (changed[1]) Object.assign(rdv, { path: file, anchor: "", kind: "" });
  return changed;
}

async function showPlace(to) {  // Back, Forward, a link: what the address says
  if (lightbox) lightbox();
  const [dir, file] = setPlace(to);
  if (file) markOpen();
  await Promise.all([dir ? loadFolder() : null, file ? loadFile() : null]);
}

function openDir(dir) {
  flv.dir = dir;
  keepPlace();
  return loadFolder();
}

function openFile(path, { kind = "", anchor = "" } = {}) {
  if (path === rdv.path && (rdv.phase === "ok" || rdv.phase === "loading")) {  // it is open or on its way: the link goes to its heading
    if (anchor && rdv.phase === "ok") jumpTo(anchor); else rdv.anchor = anchor || rdv.anchor;
    return Promise.resolve();
  }
  Object.assign(rdv, { path, kind, anchor });
  keepPlace();
  markOpen();
  return loadFile({ pressed: true });
}

function markOpen() {  // the open file's row
  for (const n of fileRows()) n.setAttribute("aria-current", String(n.dataset.key === rdv.path));
}

function fileRows() { return [...flv.ui.rows.children].map((n) => n.row).filter(Boolean); }  // the entries' own buttons, without their actions

function openEntry(e) {
  const path = inFolder(flv.listed, e.name);
  if (e.kind === "dir") return openDir(path);
  if (e.type === "image") return openPictures(path);
  return openFile(path, { kind: e.type });
}

function openPictures(path) {  // a picture of the folder listed goes with the folder's others, any other one alone
  const here = flv.entries.filter((e) => e.type === "image").map((e) => ({ path: inFolder(flv.listed, e.name), size: e.size, modified: e.modified }));
  const items = here.some((x) => x.path === path) ? here : [{ path }], from = document.activeElement, name = flv.instance;
  const changed = (x, done) => {
    if (!done) { rereadFolder(name, parentOf(x.path), x.path); return; }
    const was = x.path;
    if (inTrash(done.to) !== inTrash(was)) items.splice(items.indexOf(x), 1); else x.path = done.to;
    filesChanged(name, was, done.to, done.to);
  };
  openLightbox({ instance: name, items: () => items, at: items.findIndex((x) => x.path === path), total: items.length, later: null, thumb: null, since: null, changed,
                 back: (x) => (x && x.path === path && flv.ui.page.contains(from) ? from : (x && fileRows().find((n) => n.dataset.key === x.path)) || (from && from.isConnected ? from : fileRows()[0])) });
}

function jumpTo(slug) {
  let want = slug;
  try { want = decodeURIComponent(slug); } catch (e) { /* as it is written */ }
  const head = rdv.heads.find((h) => h.slug === want) || rdv.heads.find((h) => h.slug === slugOf(want));
  if (head) head.node.scrollIntoView({ block: "start" });
}

function fileHost() {
  const name = rdv.instance;
  return readerHost({ jump: jumpTo, picture: (path) => rdv.pictures.url(name, "files/raw", path),
                      open: (path, isDir, anchor) => (isDir ? openDir(path) : PICTURE_EXT.test(path) ? openPictures(path) : openFile(path, { anchor: anchor || "" })) });
}

function rowActions(e, path) {  // what the window offers: nothing for the trash itself and its days, Restore for what was moved there
  const parts = path.split("/"), act = (key, label, node, onclick) => el("button", { class: "btn btn-ghost", type: "button", "data-key": `${key}-${path}`, title: label, "aria-label": `${label}: ${e.name}`, onclick }, node);
  if (parts[0] === TRASH) return parts.length === 3 ? [act("restore", t("files.restore"), t("files.restore"), () => moveEntry("restore", e, path))] : [];
  return [act("rename", t("files.rename"), icon("pencil-simple", 14), () => startNaming(e, path)), act("trash", t("files.moveToTrash"), icon("trash", 14), () => moveEntry("trash", e, path))];
}

function folderRow(e) {
  const dir = e.kind === "dir", path = inFolder(flv.listed, e.name), acts = rowActions(e, path);
  const picture = icon(dir ? "folder-simple" : e.type === "image" ? "image" : e.type === "text" ? "file-text" : "file", 15);
  if (flv.naming && flv.naming.path === path) return el("div", { class: "fl-item naming" }, picture, flv.naming.node);
  const row = el("button", { class: `fl-row ${dir ? "dir" : ""}`.trim(), type: "button", "data-key": path, "aria-current": String(path === rdv.path), title: e.name, onclick: () => openEntry(e) },
    picture, el("span", { class: "n" }, dir ? `${e.name}/` : e.name), el("span", { class: "s" }, dir ? (e.count == null ? "" : plural("files.items", e.count, { n: count(e.count) })) : fileSize(e.size)),
    el("span", { class: "m" }, minuteOf(e.modified)));
  return Object.assign(el("div", { class: "fl-item" }, row, el("div", { class: "fl-acts" }, acts)), { row });
}

function startNaming(e, path) {
  const name = flv.instance;
  flv.naming = nameField({ instance: name, path, dir: e.kind === "dir", end: (got) => {
    const mine = flv.naming && flv.naming.path === path && flv.instance === name;
    if (mine) flv.naming = null;
    if (got.done) return filesChanged(name, path, got.done.to, got.done.to);
    if (got.lost) return rereadFolder(name, parentOf(path));
    if (mine && filesShown(name)) { drawFolder(); focusRow(path); }
    return null;
  } });
  drawFolder();
  flv.naming.start();
}

async function moveEntry(action, e, path) {
  const name = flv.instance, i = flv.entries.indexOf(e), next = flv.entries[i + 1] || flv.entries[i - 1], want = next ? inFolder(flv.listed, next.name) : "";
  const got = await moveFile(name, action, path);
  if (got.done) await filesChanged(name, path, got.done.to, want);
  else if (got.lost) await rereadFolder(name, parentOf(path), path);
  else if (got.error && filesShown(name)) focusRow(path);
}

function focusRow(path) {  // after an action: the entry, unless the owner is somewhere else by now
  const on = document.activeElement, { rows, upload, crumbs } = flv.ui;
  if (flv.naming || (on && on !== document.body && on !== upload && !rows.contains(on))) return;
  const all = fileRows(), to = all.find((n) => n.dataset.key === path) || all[0] || [...crumbs.children].filter((n) => n.dataset.key).pop();
  if (!to) return;
  to.focus({ preventScroll: true });
  to.scrollIntoView({ block: "nearest" });
}

function filesShown(name) { return flv.instance === name && name === state.instance && state.view === "files"; }

async function rereadFolder(name, dir, want = "") {
  if (filesShown(name) && flv.dir === dir) await loadFolder({ want });
}

// An entry stands at another path now: the open file and the open folder follow it (into the trash: they close), the address
// too, and the list is read again.
async function filesChanged(name, from, to, want) {
  if (flv.instance !== name) return;
  const file = rdv.path, dir = flv.dir, gone = to.split("/")[0] === TRASH, under = (p) => p === from || p.startsWith(`${from}/`);
  if (under(file)) Object.assign(rdv, gone ? { path: "", kind: "", anchor: "" } : { path: to + file.slice(from.length) });
  if (under(dir)) flv.dir = gone ? parentOf(from) : to + dir.slice(from.length);
  if (!filesShown(name)) return;
  history.replaceState({ on: name }, "", hashFor("files", "agent", state.agent) + filesQuery("files"));
  await Promise.all([dir !== flv.dir || [parentOf(from), parentOf(to)].includes(dir) ? loadFolder({ want }) : null, file !== rdv.path ? loadFile({ keep: true }) : null]);
}

async function uploadFiles(files) {  // one at a time into the folder that is open now, then one message
  const name = flv.instance, dir = flv.dir, landed = [], refused = [];
  if (flv.sending || !files.length) return;
  for (const [i, f] of files.entries()) {
    flv.sending = { i: i + 1, n: files.length };
    drawUpload();
    const got = f.size > UPLOAD_MAX ? { error: t("files.tooLarge") } : await sendFile(name, "upload", `?${new URLSearchParams({ path: dir, name: f.name })}`, f);
    if (got.done) landed.push(got.done.path);
    else if (got.error) refused.push(t("files.refused", { name: f.name, reason: got.error }));
    else break;  // signed out
  }
  flv.sending = null;
  drawUpload();
  if (!landed.length && !refused.length) return;
  const done = landed.length ? [plural("files.uploaded", landed.length, { n: landed.length, names: landed.map(nameOf).join(", ") })] : [];
  tellFiles(name, [...done, ...refused].join("\n"), refused.length ? "bad" : "ok", refused.length > 0);
  await rereadFolder(name, dir, landed[0]);
}

function drawUpload() {  // offered where a file can land: a folder that is here, out of the trash
  const { upload } = flv.ui, s = flv.sending;
  upload.disabled = !!s;
  upload.hidden = flv.dir.split("/")[0] === TRASH || ["old", "error"].includes(flv.phase);
  upload.setAttribute("title", t("files.uploadTo", { folder: folderName(flv.dir), instance: flv.instance }));
  upload.replaceChildren(icon("upload-simple", 13), s ? t("files.uploading", s) : t("files.upload"));
}

function drawPath() {
  const { crumbs, sum, trash } = flv.ui, parts = flv.dir ? flv.dir.split("/") : [];
  const crumb = (label, dir, last) => el("button", { type: "button", "data-key": `crumb-${dir}`, "aria-current": last ? "location" : "false", onclick: () => openDir(dir) }, label);
  keepFocus(crumbs, () => crumbs.replaceChildren(icon("folder-simple", 14), crumb(t("files.root"), "", !parts.length),
    ...parts.flatMap((name, i) => [el("span", { class: "sep" }, "/"), crumb(name, parts.slice(0, i + 1).join("/"), i === parts.length - 1)])));
  const files = flv.entries.filter((e) => e.kind !== "dir");
  sum.replaceChildren(flv.phase !== "ok" ? "" : [plural("files.items", flv.entries.length, { n: count(flv.entries.length) }), files.length ? fileSize(files.reduce((n, e) => n + e.size, 0)) : ""].filter(Boolean).join(" · "));
  trash.setAttribute("aria-pressed", String(parts[0] === TRASH));
  drawUpload();
}

function drawFolder() {
  if (!flv.ui || state.view !== "files" || flv.instance !== state.instance) return;
  const { rows, crumbs } = flv.ui;
  rows.removeAttribute("aria-busy");
  drawPath();
  const show = (...nodes) => keepFocus(rows, () => rows.replaceChildren(...nodes), () => fileRows()[0] || [...crumbs.children].filter((n) => n.dataset.key).pop());
  const say = (name, title, sub) => show(emptyState(name, title, sub));
  if (flv.phase === "old") { show(herOld("folder-simple", flv.instance)); return; }
  if (flv.phase === "error") {
    if (flv.dir === TRASH && flv.missing) say("trash", t("files.emptyTrash"), t("files.emptyTrashSub", { instance: flv.instance }));
    else show(errorState(folderName(flv.dir), flv.error));
    return;
  }
  if (!flv.entries.length) { say("folder-simple", t("files.empty"), t("files.emptySub")); return; }
  show(el("div", { class: "fl-head", "aria-hidden": "true" }, el("span", {}), ["name", "size", "modified"].map((k) => el("span", { class: k[0] }, t(`files.${k}`)))),
    ...flv.entries.map(folderRow), ...(flv.truncated ? [el("p", { class: "note" }, t("files.truncated", { n: count(flv.entries.length) }))] : []));
}

async function loadFolder({ want = null } = {}) {  // `want`: after an action, the entry that takes the focus; the list keeps its place
  flv.seq += 1;
  flv.phase = "loading";
  if (flv.naming && parentOf(flv.naming.path) !== flv.dir) flv.naming = null;
  flv.ui.rows.setAttribute("aria-busy", "true");
  drawPath();
  const got = await askHer(flv, "files", new URLSearchParams({ path: flv.dir }));
  if (got.stop) return;
  const page = got.page || { entries: [], truncated: false };
  Object.assign(flv, { listed: flv.dir, entries: page.entries, truncated: page.truncated, missing: got.status === 404, phase: got.old ? "old" : got.error ? "error" : "ok", error: got.error || "" });
  drawFolder();
  if (want === null) flv.ui.side.scrollTop = 0; else if (filesShown(flv.instance)) focusRow(want);
}

function rawText(text) {  // the lines as they are, with their numbers
  const lines = text.split("\n");
  if (lines.length > 1 && !lines[lines.length - 1]) lines.pop();  // the last line's end starts no line
  return el("div", { class: "fl-raw" }, el("pre", { class: "no", "aria-hidden": "true" }, lines.map((_, i) => i + 1).join("\n")), el("pre", { class: "tx", lang: "uk" }, lines.join("\n")));
}

function fileBody(doc) {
  if (doc.type !== "markdown" || rdv.raw) { rdv.heads = []; return [rawText(doc.text)]; }
  const { blocks, heads } = readerBlocks(fileHost(), doc.text, parentOf(doc.path));
  rdv.heads = heads;
  const least = Math.min(...heads.map((h) => h.n));
  return [heads.length < OUTLINE_FROM ? "" : el("details", { class: "fl-toc" }, el("summary", {}, t("files.contents", { n: heads.length })),
            heads.map((h) => el("button", { type: "button", lang: "uk", style: `padding-left:${8 + (h.n - least) * 14}px`, onclick: () => h.node.scrollIntoView({ block: "start" }) }, h.text))),
          el("div", { class: "her-md", lang: "uk" }, blocks)];
}

function drawFile() {
  if (!flv.ui || state.view !== "files" || rdv.instance !== state.instance) return;
  const { page } = flv.ui, doc = rdv.doc;
  rdv.pictures.clear();
  page.removeAttribute("aria-busy");
  if (rdv.phase === "none") { page.replaceChildren(el("p", { class: "note" }, t("files.choose"))); return; }
  const mode = (raw) => el("label", { class: "seg-opt" }, el("input", { type: "radio", name: "file-mode", checked: rdv.raw === raw ? "" : null, "data-key": `raw-${raw}`, onchange: () => { rdv.raw = raw; if (rdv.phase !== "loading") drawFile(); } }), t(raw ? "files.raw" : "files.formatted"));
  const head = el("div", { class: "fl-title" }, el("span", { class: "p" }, rdv.path), doc ? el("span", { class: "s" }, fileSize(doc.size)) : "",
    el("div", { class: "fl-tools" }, doc && doc.type === "markdown" ? el("div", { class: "seg log-seg", role: "radiogroup", "aria-label": t("files.mode") }, mode(false), mode(true)) : "",
      rdv.phase === "error" ? "" : downloadButton(rdv.instance, rdv.path)));
  const body = rdv.phase === "other" ? [emptyState("file", t("files.notShown"), t("files.notShownSub"))]
    : rdv.phase === "error" ? [errorState(nameOf(rdv.path), rdv.error)] : fileBody(doc);
  keepFocus(page, () => page.replaceChildren(el("article", { class: "fl-file" }, head,
    doc && doc.cut ? el("p", { class: "fl-cut" }, t("files.cut", { size: fileSize(doc.size) })) : "", ...body)));
}

async function loadFile({ pressed = false, keep = false } = {}) {  // `keep`: the same text under a new path, the reader stays where it is
  rdv.seq += 1;
  rdv.instance = state.instance;
  const { page, side } = flv.ui, draw = (patch) => {
    Object.assign(rdv, { doc: null, error: "" }, patch);
    drawFile();
    if (!keep) page.scrollTop = 0;
    if (pressed && page.offsetTop > side.offsetTop) page.scrollIntoView({ block: "start" });  // a narrow window: the reader is under the list
  };
  if (!rdv.path) { draw({ phase: "none" }); return; }
  if (rdv.kind === "other") { draw({ phase: "other" }); return; }
  rdv.phase = "loading";
  page.setAttribute("aria-busy", "true");
  const got = await askHer(rdv, "files/text", new URLSearchParams({ path: rdv.path }));
  if (got.stop) return;
  if (!got.page) { draw(got.status === 415 ? { phase: "other" } : { phase: "error", error: got.error || t("her.old", { instance: rdv.instance }) }); return; }
  draw({ phase: "ok", doc: got.page });
  if (rdv.anchor) jumpTo(rdv.anchor);
  rdv.anchor = "";
}

function filesFrame() {
  const crumbs = el("nav", { class: "fl-path", "aria-label": t("files.path") }), sum = el("span", { class: "th-total", role: "status" });
  const trash = el("button", { class: "btn btn-secondary fl-trash", type: "button", onclick: () => openDir(flv.dir.split("/")[0] === TRASH ? "" : TRASH) }, icon("trash", 13), t("files.trash"));
  const chosen = el("input", { type: "file", multiple: "", hidden: "", "aria-hidden": "true", onchange: () => { const files = [...chosen.files]; chosen.value = ""; uploadFiles(files); } });
  const upload = el("button", { class: "btn btn-primary fl-up", type: "button", onclick: () => chosen.click() });
  const rows = el("div", { class: "fl-rows" }, loadingState(t("nav.views.files"), flv.instance)), side = el("div", { class: "fl-side" }, rows), page = el("div", { class: "fl-page" });
  flv.ui = { crumbs, sum, trash, upload, chosen, rows, side, page };
  $("#files").replaceChildren(el("div", { class: "tk-bar" }, crumbs, sum, el("div", { class: "tk-jump" }, trash, upload, chosen, againButton(() => Promise.all([loadFolder(), loadFile()])))), el("div", { class: "fl" }, side, page));
}

async function renderFiles() {
  if (flv.instance && flv.instance !== state.instance) {  // the other instance has files of its own
    Object.assign(flv, { dir: "", naming: null });
    Object.assign(rdv, { path: "", kind: "", anchor: "" });
    history.replaceState({ on: state.instance }, "", hashFor("files", "agent", state.agent));
  }
  Object.assign(flv, { instance: state.instance, listed: flv.dir, entries: [], truncated: false });
  filesFrame();
  await Promise.all([loadFolder(), loadFile()]);
}

// --- the Schedule view (v5.5 LUMI-365, design/v5/handoff/prototype/Schedule.dc.html) ----------------------------------
// One instance (the switcher; prod red): her timetable as rows (/api/agents/<agent>/<instance>/schedule, LUMI-363) —
// each row's switch, its name and directive, the trigger in words, shown or silent, where it comes from (authored,
// changed here, added here), its last firing and that firing's line in lumi.log ("then missed N" in amber), its next
// firing. A row opens its form below it: the directive from her registry, the trigger kind (every, with its optional
// window; after you go quiet; at a time, with the days), the topic, shown, on — and "Next five firings · live",
// recomputed through the preview route as the fields change. Save, reset and copy to prod are v2.11 plans: their
// diff first, then the dialog (prod: the typed "prod"), then the plan and the restart. "Run now" fires the row once —
// one paid call, said on the button and in the dialog. A cron row, and anything else, is edited in "Advanced · YAML"
// (the v2.11 section editor). The side column: the scheduler's settings that exist and the next firings across rows.
const SCHED_KINDS = ["every", "idle", "at"];
const SCHED_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const SCHED_MARKS = { authored: "authored", "changed here": "changed", "added here": "added" };
const SCHED_PREVIEW_MS = 350;  // the live preview waits for the typing to pause
const sentence = (s) => s.charAt(0).toUpperCase() + s.slice(1);  // "save catchup on dev" → a dialog's title
const sch = { data: null, instance: null, open: null, form: null, preview: null, timer: null, previewNode: null,
              msg: null, busy: false, adv: null, advOpen: false, settings: {} };

function minuteText(m, now) {  // a box-local "2026-12-11T08:30" → "today 08:30", "tomorrow 08:30", "Fri 08:30", "12-18 08:30"
  const re = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})/;
  const a = re.exec(String(m || "")), b = re.exec(String(now || ""));
  if (!a) return m ? String(m) : "—";
  if (!b) return `${a[2]}-${a[3]} ${a[4]}`;
  const day = (x) => Date.UTC(+x[1], +x[2] - 1, +x[3]) / 86400000;
  const diff = day(a) - day(b);
  if (diff === 0) return t("schedule.when.today", { time: a[4] });
  if (diff === 1) return t("schedule.when.tomorrow", { time: a[4] });
  if (diff === -1) return t("schedule.when.yesterday", { time: a[4] });
  if (diff > 1 && diff < 7) {
    const dow = (new Date(Date.UTC(+a[1], +a[2] - 1, +a[3])).getUTCDay() + 6) % 7;  // Monday first, as SCHED_DAYS
    return `${t(`schedule.days.${SCHED_DAYS[dow]}`)} ${a[4]}`;
  }
  return `${a[2]}-${a[3]} ${a[4]}`;
}

function missedWords(name, times, now) {  // "catchup didn't fire at 17:30 and 20:30" (the minutes, as minuteText says them)
  const at = (times || []).map((m) => minuteText(m, now));
  const list = at.length > 1 ? `${at.slice(0, -1).join(", ")} ${t("schedule.and")} ${at[at.length - 1]}` : at[0] || "";
  return t("schedule.missedWarn", { name, times: list });
}

function formOf(r) {  // a row of the view → the form's fields (the route's form: LUMI-363 admin/schedule.py row_from_form)
  const f = r.form || {};
  return { name: r.name || "", directive: r.seeds ? null : r.directive || "", seeds: r.seeds || null,
           topic: r.topic || "", show: !!r.show, enabled: r.enabled !== false, kind: f.kind || "every",
           every: f.every || "", between: f.between ? [f.between[0] || "", f.between[1] || ""] : ["", ""],
           idle: f.idle || "", at: f.at || "", days: [...(f.days || [])] };
}

function newForm(d) {  // "Add a row": an empty row on the first directive of her registry
  return { name: "", directive: (d.directives || [])[0] || "", seeds: null, topic: "", show: false, enabled: true,
           kind: "every", every: "1h", between: ["", ""], idle: "", at: "", days: [] };
}

function formBody(f) {  // the form → the request's row (only the chosen kind's fields; an empty window left out)
  const row = { name: f.name.trim(), topic: f.topic, show: f.show, enabled: f.enabled, kind: f.kind };
  if (f.seeds) row.seeds = f.seeds; else row.directive = f.directive;
  if (f.kind === "every") {
    row.every = f.every;
    if (f.between.some((x) => String(x || "").trim())) row.between = f.between.map((x) => String(x || "").trim());
  } else if (f.kind === "idle") {
    row.idle = f.idle;
  } else if (f.kind === "at") {
    row.at = f.at;
    row.days = f.days;
  }
  return row;
}

function schedRow(name) { return ((sch.data && sch.data.rows) || []).find((r) => r.name === name) || null; }

function schedNotes(d, name) {  // the instance's server unreachable, or its scheduler off
  if (!d.reachable) return [el("p", { class: "sc-note warn" }, icon("plugs", 14),
                               t("schedule.unreachable", { instance: name, error: d.error || "?" }))];
  if (!d.served) return [el("p", { class: "sc-note warn" }, icon("warning-circle", 14), t("schedule.off", { instance: name }))];
  return [];
}

function lastCell(r, now) {
  if (!r.last_fired) return el("span", { class: "sc-last dim" }, t("schedule.neverFired"));
  const out = r.outcome ? r.outcome.result : t("schedule.noLine");
  const failed = /^failed/.test(out);
  return el("span", { class: "sc-last" }, el("span", { class: "time" }, minuteText(r.last_fired, now)),
    el("span", { class: `out ${failed ? "bad" : ""}`.trim() }, out),
    (r.missed || []).length ? el("span", { class: "sc-missed" }, plural("schedule.thenMissed", r.missed.length,
                                                                       { n: r.missed.length })) : "");
}

function nextCell(r, now) {
  const at = r.next_due || (r.next || [])[0];
  if (!r.enabled) return el("span", { class: "sc-next dim" }, t("schedule.offRow"));
  if (!at) return el("span", { class: "sc-next dim" }, "—");
  return el("span", { class: "sc-next" }, minuteText(at, now), r.if_silent ? el("span", { class: "dim" }, ` · ${t("schedule.ifSilent")}`) : "");
}

function schedRowEl(r, name, now) {
  const open = sch.open === r.name;
  const mark = SCHED_MARKS[r.mark] || "authored";
  return el("div", { class: `sc-row ${open ? "open" : ""} ${r.enabled ? "" : "off"}`.replace(/\s+/g, " ").trim(),
                     "data-name": r.name || "" },
    el("div", { class: "sc-grid sc-line" },
      toggleSwitch(r.enabled, t("schedule.fields.on"), (on) => toggleRow(r, on), sch.busy),  // review #6
      el("button", { class: "sc-name", type: "button", "aria-expanded": open ? "true" : "false",
                     onclick: () => openRow(open ? null : r) },
        el("span", { class: "name" }, r.name || "—"),
        el("span", { class: "what" }, [r.seeds ? `seeds ${r.seeds}` : r.directive, r.topic].filter(Boolean).join(" · "))),
      el("span", { class: "sc-words" }, r.words || (r.form && r.form.kind === "cron" ? `cron ${r.form.cron}` : "—"),
        r.pending ? el("span", { class: "sc-badge pending" }, t("schedule.pending")) : ""),
      el("span", { class: `sc-shown ${r.show ? "on" : ""}`.trim() }, t(r.show ? "schedule.shown" : "schedule.silent")),
      el("span", { class: `sc-mark ${mark}` }, t(`schedule.marks.${mark}`)),
      lastCell(r, now), nextCell(r, now)),
    (r.problems || []).length ? el("p", { class: "sc-problem" }, icon("warning", 13),
                                   t("schedule.invalid", { problem: r.problems.join("; ") })) : "",
    open ? schedForm(r, name, now) : schedMsg(r.name));  // a switch's or a reset's answer, on its own row (review #14)
}

function field(label, control, hint) {
  return el("label", { class: "sc-field" }, el("span", { class: "lbl" }, label), control,
            hint ? el("span", { class: "hint" }, hint) : "");
}

function textInput(value, key, attrs = {}) {  // a text field of the form: typing updates the form and the live preview
  return el("input", { class: "input", type: "text", value: value ?? "", spellcheck: "false", ...attrs,
                       oninput: (ev) => { setFormValue(key, ev.target.value); } });
}

function setFormValue(key, value) {
  const f = sch.form;
  if (!f) return;
  if (key === "between0") f.between[0] = value;
  else if (key === "between1") f.between[1] = value;
  else f[key] = value;
  queuePreview();
}

function triggerFields(f) {
  if (f.kind === "every") {
    return el("div", { class: "sc-fields" },
      field(t("schedule.fields.every"), textInput(f.every, "every", { placeholder: "3h" }), t("schedule.hints.every")),
      field(t("schedule.fields.between"), textInput(f.between[0], "between0", { placeholder: "08:30" }), t("schedule.hints.between")),
      field(t("schedule.fields.and"), textInput(f.between[1], "between1", { placeholder: "23:30" })));
  }
  if (f.kind === "idle") {
    return el("div", { class: "sc-fields" },
      field(t("schedule.fields.idle"), textInput(f.idle, "idle", { placeholder: "15m" }), t("schedule.hints.idle")));
  }
  return el("div", { class: "sc-fields" },
    field(t("schedule.fields.at"), textInput(f.at, "at", { placeholder: "07:10" })),
    el("div", { class: "sc-field" }, el("span", { class: "lbl" }, t("schedule.fields.days")),
      el("div", { class: "sc-days" }, SCHED_DAYS.map((d) => el("button", {
        class: `sc-day ${f.days.includes(d) ? "on" : ""}`.trim(), type: "button", "aria-pressed": f.days.includes(d) ? "true" : "false",
        onclick: () => { f.days = f.days.includes(d) ? f.days.filter((x) => x !== d) : SCHED_DAYS.filter((x) => x === d || f.days.includes(x));
                         drawSchedule(); queuePreview(); } }, t(`schedule.days.${d}`)))),
      el("span", { class: "hint" }, t("schedule.hints.days"))));
}

function previewBox(now) {  // "Next five firings · live": the trigger in words and the five times, or why the row is invalid
  const p = sch.preview;
  const body = !p ? [el("p", { class: "dim" }, t("schedule.previewing"))]
    : !p.ok ? [el("ul", { class: "sc-problems" }, (p.problems || []).map((x) => el("li", {}, x)))]
    : [el("p", { class: "sc-words-live" }, p.words || ""),
       (p.next || []).length ? el("ol", { class: "sc-next5" }, p.next.map((m) => el("li", {}, minuteText(m, now))))
         : el("p", { class: "dim" }, t("schedule.noNext")),
       // review #10: the save's restart runs the scheduler's catch-up, which fires this row's missed minute at once
       p.at_restart ? el("p", { class: "sc-note warn sc-restart" }, icon("warning-circle", 14),
         t("schedule.atRestart", { time: minuteText(p.at_restart, now) })) : ""];
  return el("div", { class: "sc-preview", "aria-live": "polite" }, ...body);
}

function schedForm(r, name, now) {
  const f = sch.form;
  const d = sch.data;
  const isNew = r === null;
  const mark = isNew ? null : r.mark;
  const box = previewBox(now);
  sch.previewNode = box;
  const cron = !isNew && r.form && r.form.kind === "cron";
  return el("div", { class: "sc-form" },
    el("div", { class: "sc-form-main" },
      isNew ? field(t("schedule.fields.name"), textInput(f.name, "name", { placeholder: "morning-touch" }), t("schedule.hints.name")) : "",
      f.seeds ? field(t("schedule.fields.seeds"), el("span", { class: "mono" }, f.seeds), t("schedule.hints.seeds"))
        : field(t("schedule.fields.directive"), el("select", { class: "input",
            onchange: (ev) => { f.directive = ev.target.value; queuePreview(); } },
          (d.directives || []).map((x) => { const o = el("option", { value: x }, `%${x}`); if (x === f.directive) o.setAttribute("selected", ""); return o; }))),
      cron ? el("p", { class: "sc-note warn" }, icon("warning-circle", 14), t("schedule.cronHere")) : [
        el("div", { class: "sc-field" }, el("span", { class: "lbl" }, t("schedule.fields.trigger")),
          el("div", { class: "seg", role: "radiogroup" }, SCHED_KINDS.map((k) => el("button", {
            class: `seg-opt ${f.kind === k ? "on" : ""}`.trim(), type: "button", role: "radio",
            "aria-checked": f.kind === k ? "true" : "false",
            onclick: () => { f.kind = k; drawSchedule(); queuePreview(); } }, t(`schedule.kinds.${k}`))))),
        triggerFields(f)],
      field(t("schedule.fields.topic"), textInput(f.topic, "topic"),
            t("schedule.hints.placeholders", { list: (d.placeholders || []).map((p) => `{${p}}`).join(" ") || "—" })),
      el("div", { class: "sc-checks" },
        el("label", {}, checkbox(f.show, (v) => { f.show = v; queuePreview(); }), t("schedule.fields.shown")),
        el("label", {}, checkbox(f.enabled, (v) => { f.enabled = v; queuePreview(); }), t("schedule.fields.on")))),
    el("div", { class: "sc-form-side" }, el("span", { class: "sc-h" }, t("schedule.next5")), box),
    el("div", { class: "sc-form-acts" },
      !isNew && mark !== "authored" ? el("button", { class: "btn btn-ghost", type: "button", disabled: sch.busy ? "" : null,
        onclick: () => resetRow(r) }, icon("arrow-counter-clockwise", 13),
        t(mark === "added here" ? "schedule.removeAdded" : "schedule.resetAuthored")) : "",
      !isNew && name === "dev" ? el("button", { class: "btn btn-ghost", type: "button", disabled: sch.busy ? "" : null,
        onclick: () => copyRow(r) }, icon("arrow-fat-lines-up", 13), t("schedule.copyProd")) : "",
      !isNew ? el("button", { class: `btn btn-secondary ${name === "prod" ? "btn-confirm-prod" : ""}`.trim(), type: "button",
        disabled: sch.busy || (r.problems || []).length ? "" : null, onclick: () => runRow(r) },
        icon("play", 13), t("schedule.runNow")) : "",
      el("button", { class: "btn btn-ghost", type: "button", onclick: () => { sch.advOpen = true; drawSchedule(); } },
        t("schedule.advanced")),
      cron ? "" : el("button", { class: `btn btn-primary ${name === "prod" ? "btn-confirm-prod" : ""}`.trim(), type: "button",
        disabled: sch.busy ? "" : null, onclick: () => saveRow(isNew ? null : r) }, icon("check", 13), t("schedule.save"))),
    schedMsg(isNew ? "+new" : r.name));
}

function checkbox(on, onChange) {
  const box = el("input", { type: "checkbox", onchange: (ev) => onChange(ev.target.checked) });
  box.checked = !!on;
  if (on) box.setAttribute("checked", "");
  return box;
}

function schedMsg(where) {  // the answer of the last action asked here (a row, or the scheduler's settings), in place
  const m = sch.msg;
  return m && m.where === where ? el("p", { class: `sc-msg ${m.error ? "error" : ""}`.trim(), role: "status" }, m.text) : "";
}

function settingInput(s) {  // a scheduler setting in the side column: its value as text; Save sends what changed
  const key = s.key;
  const value = key in sch.settings ? sch.settings[key] : asText(s.value);
  return el("input", { class: "input", type: "text", value, spellcheck: "false", "aria-label": key,
                       oninput: (ev) => { sch.settings[key] = ev.target.value; } });
}

function schedulerCard(d, name, now) {
  const items = d.settings || [];
  const by = (k) => items.find((s) => s.key === k);
  const on = by("scheduler.enabled");
  const rows = [["thoughts.quiet_hours", "quietHours"], ["scheduler.day_cap", "dayCap"], ["thoughts.spoken_ratio", "spokenRatio"]];
  return el("section", { class: "sc-card" },
    el("div", { class: "sc-card-head" }, el("span", { class: "sc-h" }, t("schedule.scheduler")),
      on ? toggleSwitch(on.value === true, t("schedule.scheduler"),
                        (v) => saveSettings({ "scheduler.enabled": v ? "true" : "false" }), sch.busy) : ""),
    (d.missed || []).map((m) => el("p", { class: "sc-warn" }, icon("warning", 13), missedWords(m.name, m.at, now))),
    d.served && d.day_cap != null ? el("p", { class: "dim" }, t("schedule.firedToday", { n: d.fired_today ?? 0, cap: d.day_cap })) : "",
    el("div", { class: "sc-settings" }, rows.filter(([k]) => by(k)).map(([k, label]) =>
      field(t(`schedule.settings.${label}`), settingInput(by(k)), k))),
    el("div", { class: "sc-card-acts" }, el("button", { class: `btn btn-secondary ${name === "prod" ? "btn-confirm-prod" : ""}`.trim(),
      type: "button", disabled: sch.busy ? "" : null,
      onclick: () => saveSettings(Object.fromEntries(Object.entries(sch.settings)
        .filter(([k, v]) => asText((by(k) || {}).value) !== v))) }, t("schedule.saveSettings"))),
    schedMsg("settings"));
}

function nextUpCard(d, now) {
  return el("section", { class: "sc-card" }, el("span", { class: "sc-h" }, t("schedule.nextUp")),
    (d.next_up || []).length ? el("ol", { class: "sc-up" }, d.next_up.map((u) => el("li", {},
      el("span", { class: "time" }, minuteText(u.at, now)), el("span", { class: "name" }, u.name),
      el("span", { class: "dim" }, u.words || ""))))
      : el("p", { class: "dim" }, t("schedule.nothingUp")));
}

function drawSchedule() {
  const d = sch.data, name = sch.instance;
  if (!d || d.instance !== name) return;  // an action that ends after a switch: never the old instance's rows (review #5)
  const now = d.now;
  const adding = sch.open === "+new";
  $("#schedule").replaceChildren(
    actionLine(),
    ...schedNotes(d, name),
    el("div", { class: "sc-layout" },
      el("section", { class: "sc-main" },
        el("div", { class: "sc-grid sc-head" }, ["on", "row", "trigger", "shown", "origin", "last", "next"]
          .map((h) => el("span", {}, t(`schedule.head.${h}`)))),
        (d.rows || []).map((r) => schedRowEl(r, name, now)),
        adding ? el("div", { class: "sc-row open new" }, schedForm(null, name, now))
          : el("button", { class: "btn btn-ghost sc-add", type: "button", onclick: () => openRow("+new") },
              icon("plus", 13), t("schedule.addRow")),
        el("details", { class: "sc-adv legacy", open: sch.advOpen ? "" : null,
                        ontoggle: (ev) => { sch.advOpen = ev.target.open; } },
          el("summary", {}, t("schedule.advanced")), sch.adv || "")),
      el("aside", { class: "sc-side" }, schedulerCard(d, name, now), nextUpCard(d, now))));
}

async function renderSchedule() {
  const name = state.instance;
  if (sch.instance !== name) {
    clearTimeout(sch.timer);
    Object.assign(sch, { open: null, form: null, preview: null, msg: null, settings: {}, data: null, adv: null,
                         previewNode: null, instance: name });
  }
  const [data, adv] = await Promise.all([api(`/api/agents/${state.agent}/${name}/schedule`),
                                         sectionCard(name, "schedule").catch(() => null)]);
  if (state.instance !== name) return;
  sch.data = data;
  sch.adv = adv;
  if (sch.open && sch.open !== "+new" && !schedRow(sch.open)) Object.assign(sch, { open: null, form: null, preview: null });
  drawSchedule();
}

function openRow(r) {  // a row's form (r: a row, "+new", or null to close); its preview starts at once
  clearTimeout(sch.timer);
  if (r === null) { Object.assign(sch, { open: null, form: null, preview: null }); drawSchedule(); return null; }
  const isNew = r === "+new";
  Object.assign(sch, { open: isNew ? "+new" : r.name, form: isNew ? newForm(sch.data) : formOf(r), preview: null, msg: null,
                       advOpen: !isNew && r.form && r.form.kind === "cron" ? true : sch.advOpen });
  drawSchedule();
  return livePreview();
}

function queuePreview() {
  clearTimeout(sch.timer);
  sch.timer = setTimeout(() => { livePreview(); }, SCHED_PREVIEW_MS);
}

async function livePreview() {  // the form's row through the preview route; only the preview box is redrawn
  const f = sch.form, name = sch.instance;
  if (!f) return null;
  const want = JSON.stringify(formBody(f));
  try {
    const p = await api(`/api/agents/${state.agent}/${name}/schedule/preview`, { method: "POST",
                                                                                  body: JSON.stringify({ row: formBody(f) }) });
    if (sch.form !== f || JSON.stringify(formBody(f)) !== want) return null;  // the form moved on: a newer preview follows
    sch.preview = p;
  } catch (e) {
    if (e.message === "401") return null;
    if (sch.form !== f || JSON.stringify(formBody(f)) !== want) return null;  // a stale failure too (review #8)
    sch.preview = { ok: false, problems: [e.message] };
  }
  const box = previewBox(sch.data.now);
  if (sch.previewNode) sch.previewNode.replaceWith(box);
  sch.previewNode = box;
  return sch.preview;
}

// A plan (save, reset, copy, the settings): its preview (the diff, the problems) → the dialog, on dev too (prod: the
// typed "prod") → the write with the previewed files' hashes → the view again. The answer stays where it was asked.
async function schedulePlan({ what, where, target, path, body, title, action }) {
  if (sch.busy) return;  // one action at a time: a plan's end never frees a paid run still going (review #6)
  sch.busy = true;
  sch.msg = null;
  drawSchedule();
  try {
    let p;
    try {
      p = await api(path, { method: "POST", body: JSON.stringify({ ...body, preview: true }) });
    } catch (e) {
      if (e.message === "401") return;
      sch.msg = { where, text: t("actions.refused", { what, error: e.message }), error: true };
      setAction(t("actions.refused", { what, error: e.message }), true);
      return;
    }
    if (!p.ok) {
      const why = (p.problems || []).join("; ");
      sch.msg = { where, text: t("actions.refused", { what, error: why }), error: true };
      setAction(t("actions.refused", { what, error: why }), true);
      return;
    }
    const confirm = await askConfirm(target, title, { always: true, action,
      body: el("div", {}, (p.notes || []).map((n) => el("div", { class: "ed-note" }, n)),
               el("div", {}, t("schedule.planBody", { instance: target })), diffBlock(p.diff)) });
    if (confirm === null) {
      sch.msg = { where, text: t("actions.cancelled", { what }), error: true };
      setAction(t("actions.cancelled", { what }), true);
      return;
    }
    const r = await runWrite(what, () => api(path, { method: "POST", body: JSON.stringify({ ...body, hashes: p.hashes, confirm }) }));
    sch.msg = r ? { where, text: t("actions.done", { what, restarted: restartedText(r) }) }
      : { where, text: (state.lastAction && state.lastAction.text) || "", error: true };
    if (r && sch.open === where) Object.assign(sch, { open: null, form: null, preview: null });  // its own form only
    if (r && where === "settings") sch.settings = {};
    await renderSchedule().catch((e) => setAction(e.message, true));
  } finally {
    sch.busy = false;
    drawSchedule();
  }
}

function saveRow(r) {
  const name = sch.instance, row = formBody(sch.form);
  const what = t("schedule.whatSave", { row: row.name || "?", instance: name });
  return schedulePlan({ what, where: r ? r.name : "+new", target: name, path: `/api/agents/${state.agent}/${name}/schedule/save`,
                        body: { row }, title: t("schedule.saveTitle", { what: sentence(what) }), action: t("schedule.saveAction") });
}

function toggleRow(r, on) {  // the table's switch: the row saved with "on" flipped (the same plan as the form's Save)
  const name = sch.instance, row = { ...formBody(formOf(r)), enabled: on };
  const what = t(on ? "schedule.whatOn" : "schedule.whatOff", { row: r.name, instance: name });
  return schedulePlan({ what, where: r.name, target: name, path: `/api/agents/${state.agent}/${name}/schedule/save`,
                        body: { row }, title: t("schedule.saveTitle", { what: sentence(what) }), action: t("schedule.saveAction") });
}

function resetRow(r) {
  const name = sch.instance;
  const what = t(r.mark === "added here" ? "schedule.whatRemove" : "schedule.whatReset", { row: r.name, instance: name });
  return schedulePlan({ what, where: r.name, target: name, path: `/api/agents/${state.agent}/${name}/schedule/reset`,
                        body: { name: r.name }, title: t("schedule.saveTitle", { what: sentence(what) }), action: t("schedule.saveAction") });
}

function copyRow(r) {  // from dev (the view's instance) to prod: prod's plan, prod's typed "prod"
  const what = t("schedule.whatCopy", { row: r.name });
  return schedulePlan({ what, where: r.name, target: "prod", path: `/api/agents/${state.agent}/dev/schedule/copy`,
                        body: { name: r.name }, title: t("schedule.saveTitle", { what: sentence(what) }), action: t("schedule.saveAction") });
}

function saveSettings(changes) {  // the scheduler's settings: the v2.11 settings plan (preview → dialog → apply)
  const name = sch.instance;
  if (!Object.keys(changes).length) {
    sch.msg = { where: "settings", text: t("schedule.nothingChanged"), error: true };
    drawSchedule();
    return null;
  }
  const what = t("schedule.whatSettings", { instance: name });
  return settingsPlan(what, name, changes);
}

async function settingsPlan(what, name, changes) {
  if (sch.busy) return;
  sch.busy = true;
  sch.msg = null;
  drawSchedule();
  try {
    let p;
    try {
      p = await api(`/api/settings/${name}/preview`, { method: "POST", body: JSON.stringify({ changes }) });
    } catch (e) {
      if (e.message === "401") return;
      sch.msg = { where: "settings", text: t("actions.previewRefused", { error: e.message }), error: true };
      return;
    }
    if (!p.ok) {
      sch.msg = { where: "settings", text: (p.problems || []).join("; "), error: true };
      setAction(t("actions.refused", { what, error: (p.problems || []).join("; ") }), true);
      return;
    }
    const confirm = await askConfirm(name, t("schedule.saveTitle", { what: sentence(what) }), { always: true,
      action: t("schedule.saveAction"), diff: changesDiff(p.changes), body: t("schedule.planBody", { instance: name }) });
    if (confirm === null) {
      sch.msg = { where: "settings", text: t("actions.cancelled", { what }), error: true };
      setAction(t("actions.cancelled", { what }), true);
      return;
    }
    const r = await runWrite(what, () => api(`/api/settings/${name}/apply`, { method: "POST",
      body: JSON.stringify({ changes, hashes: p.hashes, confirm }) }));
    sch.msg = r ? { where: "settings", text: t("actions.done", { what, restarted: restartedText(r) }) }
      : { where: "settings", text: (state.lastAction && state.lastAction.text) || "", error: true };
    if (r) sch.settings = {};
    await renderSchedule().catch((e) => setAction(e.message, true));
  } finally {
    sch.busy = false;
    drawSchedule();
  }
}

// Run now: one paid call — the dialog says so on dev too (prod: the typed "prod"); her thought shown where it was asked.
async function runRow(r) {
  if (sch.busy) return;  // never a second paid run beside one still going
  const name = sch.instance;
  const what = t("schedule.whatRun", { row: r.name, instance: name });
  const confirm = await askConfirm(name, t("schedule.runTitle", { row: r.name, instance: name }),
                                   { always: true, action: t("schedule.runNow"), body: t("schedule.runBody") });
  if (confirm === null) {
    sch.msg = { where: r.name, text: t("actions.cancelled", { what }), error: true };
    setAction(t("actions.cancelled", { what }), true);
    drawSchedule();
    return;
  }
  sch.busy = true;
  sch.msg = null;
  drawSchedule();
  setAction(t("actions.running", { what }));
  try {
    const out = await api(`/api/agents/${state.agent}/${name}/schedule/${encodeURIComponent(r.name)}/run`,
                          { method: "POST", body: JSON.stringify({ confirm }) });
    const text = out.thought ? t("schedule.runDone", { row: r.name, mode: out.mode || "—", text: out.thought.text })
      : t("schedule.runNoThought", { row: r.name });
    sch.msg = { where: r.name, text, error: !out.ok };
    setAction(text, !out.ok);
    if (out.ok) showToast(t("actions.doneShort", { what }));
  } catch (e) {
    if (e.message === "401") return;
    sch.msg = { where: r.name, text: t("actions.refused", { what, error: e.message }), error: true };
    setAction(t("actions.refused", { what, error: e.message }), true);
  } finally {
    sch.busy = false;
    drawSchedule();
  }
}

// --- the Models view (v5.5 LUMI-364, design/v5/handoff/prototype/Models.dc.html) -------------------------------------
// One instance (the switcher; prod red): the profiles as cards, then each of the twelve roles — what runs now
// (/api/agents/<agent>/<instance>/models, read from the instance's GET /v1/models by the panel, never by the page)
// beside what the settings say, the difference marked ("⚡ switched until the restart" for a /model-set or /model
// switch, "saved — applies at the restart" for a saved change). Change opens the role's options with their prices; a
// provider without a key can't be chosen. Save is a v2.11 plan — its diff previewed through the settings' preview, the
// dialog (prod: the typed "prod"), the restart; "Now, until the restart" sends the instance's own command (prod: the
// typed "prod"). Every answer stays on the page (the action line, and the line where it was asked).
const MODEL_ROLES = ["reply", "think", "mood", "housekeeping", "voice_register", "tool_step", "room", "web_lookup",
                     "pictures", "embeddings", "voice", "recognition"];
const mdl = { data: null, instance: null, open: null, pick: {}, msg: null, busy: false, adv: null, advOpen: false };

function money(x) {  // 15 → "$15", 0.3 → "$0.30", 0.0077 → "$0.0077" (never more than four decimals)
  if (x == null || Number.isNaN(Number(x))) return "—";
  const n = Number(x);
  if (Number.isInteger(n)) return `$${n}`;
  const s = n.toFixed(4).replace(/0+$/, "");
  return `$${s.split(".")[1].length < 2 ? n.toFixed(2) : s}`;
}

function unitText(u) {  // a paid unit's price: "$0.05 per 1,000 characters", "$0.0077 per minute of audio"
  const size = Number(u.size) || 1;
  const per = u.per === "chars" ? t("models.per.chars", { n: size.toLocaleString("en") })
    : u.per === "audio_s" ? (size === 60 ? t("models.per.minute") : t("models.per.seconds", { n: size }))
    : u.per === "images" ? (size === 1 ? t("models.per.picture") : t("models.per.pictures", { n: size }))
    : u.per === "requests" ? (size === 1 ? t("models.per.request") : t("models.per.requests", { n: size }))
    : `${size} ${u.per}`;
  return t("models.unitPrice", { usd: money(u.usd), per });
}

function priceText(p) {  // an option's price (core/pricing.yaml): tokens in and out, a unit, or none
  if (!p) return t("models.notPriced");
  if (p.input != null) {
    const tok = t("models.tokenPrice", { input: money(p.input), output: money(p.output) });
    return p.search ? `${tok} + ${unitText(p.search)}` : tok;
  }
  return unitText(p);
}

function pairText(e) { return e && e.model ? e.model : "—"; }

function roleBadge(r) {  // the running side's mark: why it differs from the settings; a role that is off says so
  if (r.differs && r.why === "runtime") return el("span", { class: "mo-badge runtime" }, icon("lightning", 12), t("models.switched"));
  if (r.differs && r.why === "saved") return el("span", { class: "mo-badge saved" }, t("models.savedWaits"));
  if (r.differs) return el("span", { class: "mo-badge" }, t("models.differs"));
  return "";
}

function optionKey(o) { return `${o.provider}:${o.model}`; }

function pickedOption(r) {  // the option a role's list has chosen: the owner's pick, else what the settings say
  const k = mdl.pick[r.role] || (r.settings ? `${r.settings.provider}:${r.settings.model}` : null);
  return (r.options || []).find((o) => optionKey(o) === k && o.key_set) || null;
}

function noKeyLine(env) {
  return el("span", { class: "mo-nokey" }, icon("prohibit", 13), t("models.noKey", { secret: env || "?" }));
}

function msgLine(where) {  // the answer of the last switch asked here (a role, or the profiles), in place
  const m = mdl.msg;
  return m && m.where === where ? el("p", { class: `mo-msg ${m.error ? "error" : ""}`.trim(), role: "status" }, m.text)
    : "";
}

function profileCard(p, name) {
  const ring = mdl.data.reachable ? p.running : p.settings;
  const tiers = ["reply", "think", "mood", "housekeeping", "voice"].map((k) => `${k} ${p[k] || "—"}`).join(" · ");
  const blocked = !p.key_set || mdl.busy;
  return el("div", { class: `mo-card ${ring ? "on" : ""}`.trim() },
    el("div", { class: "mo-card-head" }, el("span", { class: "mo-name" }, p.name),
      el("span", { class: "mo-prov" }, p.provider),
      p.running ? el("span", { class: "mo-tag" }, t("models.runningOn", { instance: name })) : "",
      p.settings ? el("span", { class: "mo-tag dim" }, t("models.inSettings")) : ""),
    el("span", { class: "mo-tiers" }, tiers),
    p.key_set ? "" : noKeyLine(p.key_env),
    el("div", { class: "mo-card-acts" },
      el("button", { class: `btn btn-secondary ${name === "prod" ? "btn-confirm-prod" : ""}`.trim(), type: "button",
                     disabled: blocked || p.settings ? "" : null, onclick: () => saveProfile(p) }, t("models.save")),
      el("button", { class: "btn btn-secondary", type: "button", disabled: blocked || p.running ? "" : null,
                     onclick: () => nowProfile(p) }, icon("lightning", 13), t("models.now"))));
}

function optionRow(r, o, picked) {
  const on = picked && optionKey(picked) === optionKey(o);
  const input = el("input", { type: "radio", name: `mo-${r.role}`, value: optionKey(o), disabled: o.key_set ? null : "",
                              onchange: () => { mdl.pick[r.role] = optionKey(o); drawModels(); } });
  input.checked = !!on;
  if (on) input.setAttribute("checked", "");
  return el("label", { class: `mo-opt ${on ? "on" : ""} ${o.key_set ? "" : "off"}`.replace(/\s+/g, " ").trim() },
    input, el("span", { class: "prov" }, o.provider), el("span", { class: "model" }, o.model),
    o.key_set ? el("span", { class: "price" }, priceText(o.price)) : noKeyLine(o.key_env));
}

function rolePanel(r, name) {  // Save once the pick differs from the settings; Now once it differs from what runs
  const picked = pickedOption(r);
  const is = (side) => !!(picked && side && side.model && optionKey(picked) === optionKey(side));
  const saveOff = !picked || mdl.busy || is(r.settings);
  const nowOff = !picked || mdl.busy || (mdl.data.reachable && is(r.running));
  return el("div", { class: "mo-panel" },
    (r.options || []).length ? (r.options || []).map((o) => optionRow(r, o, picked))
      : el("p", { class: "dim" }, t("models.noOptions")),
    el("div", { class: "mo-panel-foot" },
      el("span", { class: "dim" }, t("models.restartNote", { instance: name })),
      r.now_switch ? el("button", { class: "btn btn-secondary", type: "button", disabled: nowOff ? "" : null,
                                    onclick: () => nowRole(r, picked) }, icon("lightning", 13), t("models.now")) : "",
      el("button", { class: `btn btn-primary ${name === "prod" ? "btn-confirm-prod" : ""}`.trim(), type: "button",
                     disabled: saveOff ? "" : null, onclick: () => saveRole(r, picked) }, t("models.save"))),
    msgLine(r.role));
}

function roleRow(r, name) {
  const open = mdl.open === r.role;
  const run = r.running, says = r.settings;
  const provider = (run && run.provider) || (says && says.provider) || "—";
  return el("div", { class: `mo-role ${open ? "open" : ""}`.trim(), "data-role": r.role },
    el("div", { class: "mo-grid mo-row" },
      el("span", { class: "role" }, t(`models.roles.${r.role}`)),
      el("span", { class: "prov" }, provider),
      el("span", { class: "now" }, el("span", { class: "model" }, mdl.data.reachable ? pairText(run) : "—"),
        roleBadge(r), ((mdl.data.reachable ? run : says) || {}).on === false
          ? el("span", { class: "mo-badge off" }, t("models.off")) : ""),
      el("span", { class: `says ${r.differs ? "differs" : ""}`.trim() }, pairText(says)),
      el("button", { class: "btn btn-ghost", type: "button", "aria-expanded": open ? "true" : "false",
                     onclick: () => { mdl.open = open ? null : r.role; drawModels(); } },
        t("models.change"), icon(open ? "caret-down" : "caret-right", 12))),
    open ? rolePanel(r, name) : "");
}

function modelsNotes(d, name) {  // the instance's server unreachable, or its settings refused
  return [d.reachable ? "" : el("p", { class: "mo-note warn" }, icon("plugs", 14),
                                t("models.unreachable", { instance: name, error: d.error || "?" })),
          d.settings_problem ? el("p", { class: "mo-note bad" }, icon("warning-circle", 14),
                                  t("models.settingsProblem", { problem: d.settings_problem })) : ""];
}

function drawModels() {
  const d = mdl.data, name = mdl.instance;
  if (!d || d.instance !== name) return;  // an action that ends after a switch: never the old instance's (review #5)
  const roles = MODEL_ROLES.map((role) => (d.roles || []).find((r) => r.role === role)).filter(Boolean);
  $("#models").replaceChildren(
    actionLine(),
    ...modelsNotes(d, name),
    el("section", { class: "mo-profiles" },
      el("div", { class: "mo-h" }, el("h2", {}, t("models.profiles")), el("span", { class: "dim" }, t("models.profilesSub"))),
      el("div", { class: "mo-cards" }, (d.profiles || []).map((p) => profileCard(p, name))),
      msgLine("profiles")),
    el("section", { class: "mo-roles" },
      el("div", { class: "mo-grid mo-head" }, el("span", {}, t("models.head.role")), el("span", {}, t("models.head.provider")),
        el("span", {}, t("models.head.now")), el("span", {}, t("models.head.settings")), el("span", {})),
      roles.map((r) => roleRow(r, name))),
    el("details", { class: "mo-adv legacy", open: mdl.advOpen ? "" : null,
                    ontoggle: (ev) => { mdl.advOpen = ev.target.open; } },  // stays open across a preview's re-render
      el("summary", {}, t("models.advanced")), mdl.adv || ""));
}

async function renderModels() {
  const name = state.instance;
  if (mdl.instance !== name) Object.assign(mdl, { open: null, pick: {}, msg: null, data: null, adv: null, instance: name });
  const [data, adv] = await Promise.all([api(`/api/agents/${state.agent}/${name}/models`),
                                         sectionCard(name, "models").catch(() => null)]);
  if (state.instance !== name) return;
  mdl.data = data;
  mdl.adv = adv;
  drawModels();
}

function saveProfile(p) {
  return saveModels(t("models.whatProfile", { profile: p.name, instance: mdl.instance }), "profiles",
                    { profile: p.name });
}

function saveRole(r, o) {
  if (!o) return null;
  return saveModels(t("models.whatRole", { role: t(`models.roles.${r.role}`), model: o.model, instance: mdl.instance }),
                    r.role, { role: r.role, provider: o.provider, model: o.model });
}

// Save: the diff (the route's own plan, ``preview: true`` — every key it writes, and those it takes back so a profile
// is what runs) → the dialog, on dev too (prod: the typed "prod") → the plan (the history, the audit, the restart)
// with the previewed files' hashes.
async function saveModels(what, where, body) {
  const name = mdl.instance;
  mdl.busy = true;
  mdl.msg = null;
  drawModels();
  try {
    let p;
    try {
      p = await api(`/api/agents/${state.agent}/${name}/models/save`, { method: "POST",
                                                                         body: JSON.stringify({ ...body, preview: true }) });
    } catch (e) {
      if (e.message === "401") return;
      mdl.msg = { where, text: t("actions.refused", { what, error: e.message }), error: true };
      setAction(t("actions.refused", { what, error: e.message }), true);
      return;
    }
    if (!p.ok) {
      mdl.msg = { where, text: (p.problems || []).join("; "), error: true };
      setAction(t("actions.refused", { what, error: (p.problems || []).join("; ") }), true);
      return;
    }
    const confirm = await askConfirm(name, t("models.saveTitle", { what }), { always: true,
      action: t("models.saveAndRestart"), diff: changesDiff(p.changes), body: t("models.saveBody", { instance: name }) });
    if (confirm === null) {
      setAction(t("actions.cancelled", { what }), true);
      mdl.msg = { where, text: t("actions.cancelled", { what }), error: true };
      return;
    }
    const r = await runWrite(what, () => api(`/api/agents/${state.agent}/${name}/models/save`, { method: "POST",
      body: JSON.stringify({ ...body, hashes: p.hashes, confirm }) }));
    mdl.msg = r ? { where, text: t("actions.done", { what, restarted: restartedText(r) }) }
      : { where, text: (state.lastAction && state.lastAction.text) || "", error: true };
    await renderModels().catch((e) => setAction(e.message, true));
  } finally {
    mdl.busy = false;
    drawModels();  // a refused preview or a cancel ends here too: the buttons back, the answer in place
  }
}

function nowProfile(p) {
  return nowModels(t("models.whatNowProfile", { profile: p.name, instance: mdl.instance }), "profiles",
                   { profile: p.name });
}

function nowRole(r, o) {
  if (!o) return null;
  return nowModels(t("models.whatNowRole", { model: o.model, instance: mdl.instance }), r.role,
                   { role: r.role, provider: o.provider, model: o.model });
}

// Now, until the restart: the instance's own /model-set or /model through the panel (prod: the typed "prod"); the
// command's answer shown where it was asked.
async function nowModels(what, where, body) {
  const name = mdl.instance;
  const confirm = await askConfirm(name, t("models.nowTitle", { what }), { action: t("models.now"),
                                                                           body: t("models.nowBody", { instance: name }) });
  if (confirm === null) {
    setAction(t("actions.cancelled", { what }), true);
    mdl.msg = { where, text: t("actions.cancelled", { what }), error: true };
    drawModels();
    return;
  }
  mdl.busy = true;
  mdl.msg = null;
  drawModels();
  setAction(t("actions.running", { what }));
  try {
    const r = await api(`/api/agents/${state.agent}/${name}/models/now`, { method: "POST",
      body: JSON.stringify({ ...body, confirm }) });
    const text = t(r.ok ? "models.nowDone" : "models.nowFailed", { what, text: r.text || r.line });
    mdl.msg = { where, text, error: !r.ok };
    setAction(text, !r.ok);
    if (r.ok) showToast(t("actions.doneShort", { what }));
  } catch (e) {
    if (e.message === "401") return;
    mdl.msg = { where, text: t("actions.refused", { what, error: e.message }), error: true };
    setAction(t("actions.refused", { what, error: e.message }), true);
  } finally {
    mdl.busy = false;
    drawModels();  // the answer in place and the buttons back, even when the reload below fails (review #9)
  }
  await renderModels().catch((e) => setAction(e.message, true));
}

// --- the Audit view (v5.4 LUMI-360, design/v5/handoff/prototype/Audit.dc.html) ----------------------------------------
// Every change to an instance in one stream (/api/audit, LUMI-357) wherever it came from: the chain's banner (intact,
// broken, not verified yet) with Verify and the exports, the filters (the source chips, the result, the instance, the
// agent, the action, the time, the text — all in the hash), the entries newest first with "Load earlier" (paged by the
// last entry's hash), an entry opened on a click (its diff, its client, its line and hash). An entry holds no secret's
// value (the panel writes "(secret)"; the server scrubs every answer). The exports are fetched with the token and saved
// as a blob, so the token is never in a URL.
const AUDIT_SOURCES = [["panel", "browser"], ["agent", "robot"], ["outside", "file-dashed"], ["window", "app-window"],
                       ["docker", "cube"]];
const AUDIT_RESULTS = ["", "refused,failed"];  // any result · refused or failed
const AUDIT_RANGES = ["24h", "7d", "30d", "all"];
const AUDIT_RANGE_MS = { "24h": 86400000, "7d": 7 * 86400000, "30d": 30 * 86400000 };
const AUDIT_PAGE = 200;
const AUDIT_SECRET = "(secret)";  // admin/edit.py SECRET_SHOWN: a secret's change, never its value
const AUDIT_NODE = new WeakMap();  // an entry → its node, so opening one redraws one row
const auv = { f: null, rows: [], more: false, chain: null, open: new Set(), seq: 0, busy: false, verifying: false,
              ui: null };

function auditDefaults() {
  return { source: [], result: "", instance: "", agent: "", action: "", range: "all", q: "" };
}

// The filters → the hash's query ("?source=outside,docker&instance=dev"); a default is left out. source: the chips
// that are on, none listed = every source.
function auditQuery(f) {
  if (!f) return "";
  const enc = (v) => encodeURIComponent(v).replace(/%2C/g, ",");
  const parts = [];
  if (f.source && f.source.length) parts.push(`source=${enc(f.source.join(","))}`);
  if (f.result) parts.push(`result=${enc(f.result)}`);
  for (const k of ["instance", "agent", "action"]) if (f[k]) parts.push(`${k}=${enc(f[k])}`);
  if (f.range && f.range !== "all") parts.push(`range=${f.range}`);
  if (f.q) parts.push(`q=${enc(f.q)}`);
  return parts.length ? `?${parts.join("&")}` : "";
}

// The hash's query → the filters; an unknown value → its default.
function auditFilters(hash) {
  const p = new URLSearchParams(String(hash || "").split("?").slice(1).join("?"));
  const known = AUDIT_SOURCES.map((s) => s[0]);
  const named = (p.get("source") || "").split(",").map((s) => s.trim());
  const source = known.filter((s) => named.includes(s));
  return { source: source.length === known.length ? [] : source,
           result: AUDIT_RESULTS.includes(p.get("result")) ? p.get("result") : "",
           instance: p.get("instance") || "", agent: p.get("agent") || "", action: p.get("action") || "",
           range: AUDIT_RANGES.includes(p.get("range")) ? p.get("range") : "all", q: p.get("q") || "" };
}

function auditParams(f, now = Date.now()) {  // the filters → the API's query (the range as "from", an ISO time)
  const p = new URLSearchParams();
  if (f.source.length) p.set("source", f.source.join(","));
  if (f.result) p.set("result", f.result);
  for (const k of ["instance", "agent", "action", "q"]) if (f[k]) p.set(k, f[k]);
  if (f.range !== "all") p.set("from", isoLocal(now - AUDIT_RANGE_MS[f.range]));
  return p;
}

function auditFiltered(f) { return auditQuery(f) !== ""; }

function setAuditHash() {
  if (state.view !== "audit") return;
  try { history.replaceState(null, "", hashFor("audit", "server", state.agent) + auditQuery(auv.f)); } catch (e) { /* a convenience */ }
}

function setAudit(patch) {
  Object.assign(auv.f, patch);
  setAuditHash();
  drawAuditBar();
  loadAudit();
}

function toggleAuditSource(name) {  // a chip on or off; one stays on
  const known = AUDIT_SOURCES.map((s) => s[0]);
  const on = auv.f.source.length ? auv.f.source : known;
  const next = on.includes(name) ? on.filter((s) => s !== name) : known.filter((s) => on.includes(s) || s === name);
  if (!next.length) return;
  setAudit({ source: next.length === known.length ? [] : next });
}

// --- pure: an entry's parts (checked in node) ---
const shortHash = (h) => (h ? `${String(h).slice(0, 4)}…${String(h).slice(-4)}` : "—");

function auditWhen(iso) {  // "11-20 21:41", the browser's local time
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso || "—");
  return `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${clock(d).slice(0, 5)}`;
}

function auditResult(result) {  // its first word: done, refused, failed — the line's color
  const w = String(result || "").split(":")[0].split(";")[0].trim();
  return ["done", "refused", "failed"].includes(w) ? { cls: w, text: t(`audit.results.${w}`) } : { cls: "", text: w || "—" };
}

function auditValue(v) {
  if (v === null || v === undefined) return t("audit.default");
  if (Array.isArray(v)) return v.map(String).join(", ") || "[]";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function auditChanges(e) { return e.changes && typeof e.changes === "object" && !Array.isArray(e.changes) ? e.changes : {}; }

function auditChangeWords(changes) {  // "quiet_hours 1-8 → 1-7, KEY changed" — the first three, then "+N"
  const all = Object.entries(changes);
  const words = all.slice(0, 3).map(([k, v]) => (Array.isArray(v) && v.length === 2
    ? `${k} ${auditValue(v[0])} → ${auditValue(v[1])}`
    : v === AUDIT_SECRET ? t("audit.secretShort", { key: k }) : `${k} ${auditValue(v)}`));
  return words.join(", ") + (all.length > 3 ? ` +${all.length - 3}` : "");
}

function auditTarget(e) {  // the target cell: a deploy's from → to, a container's exit, a write's keys
  const ch = auditChanges(e), target = String(e.target ?? "");
  if (e.source === "agent") return ch.from ? `${shortRef(ch.from)} → ${shortRef(target)}` : shortRef(target);
  if (e.source === "docker") {
    const code = ch.exit_code ?? ch.after_exit;
    return [target, code != null ? t("audit.exit", { code }) : ""].filter(Boolean).join(" · ");
  }
  return [target, auditChangeWords(ch)].filter(Boolean).join(" · ");
}

function auditRow(e) {
  const name = e.source || "panel";
  const src = AUDIT_SOURCES.find((s) => s[0] === name) || [name, "circle-dashed"];
  const agent = e.agent ? ((state.agents.find((a) => a.id === e.agent) || {}).name || e.agent) : "";
  return { when: auditWhen(e.ts), source: t(`audit.sources.${src[0]}`), icon: src[1], inst: e.instance || "—",
           instClass: e.instance === "prod" ? "prod" : e.instance ? "" : "none", agent, action: String(e.action ?? ""),
           target: auditTarget(e), result: auditResult(e.result) };
}

// The opened entry's diff: a setting old → new (− and +), a secret "(secret) changed", a deploy's from (−) and to (+)
// and its archive, anything else as it is.
function auditDiff(e) {
  const out = [];
  for (const [k, v] of Object.entries(auditChanges(e))) {
    if (Array.isArray(v) && v.length === 2) {
      out.push({ sign: "-", text: `${k}: ${auditValue(v[0])}` }, { sign: "+", text: `${k}: ${auditValue(v[1])}` });
    } else if (v === AUDIT_SECRET) {
      out.push({ sign: " ", text: t("audit.diffSecret", { key: k }) });
    } else if (e.source === "agent" && (k === "from" || k === "to")) {
      out.push({ sign: k === "from" ? "-" : "+", text: `${k}: ${auditValue(v)}` });
    } else {
      out.push({ sign: " ", text: `${k}: ${auditValue(v)}` });
    }
  }
  return out.length ? out : [{ sign: " ", text: t("audit.noDiff") }];
}

// A request's client: "Safari 18 · Mac · 192.168.1.14"; the window's app by its name.
function clientText(c) {
  if (!c || typeof c !== "object") return "";
  const ua = String(c.browser || "");
  let m, browser = "";
  if ((m = /Edg\/(\d+)/.exec(ua))) browser = `Edge ${m[1]}`;
  else if ((m = /Firefox\/(\d+)/.exec(ua))) browser = `Firefox ${m[1]}`;
  else if ((m = /Chrome\/(\d+)/.exec(ua))) browser = `Chrome ${m[1]}`;
  else if ((m = /Version\/(\d+)[\d.]* .*Safari\//.exec(ua))) browser = `Safari ${m[1]}`;
  else if (/AppleWebKit\//.test(ua)) browser = "WebKit";
  else if (ua) browser = ua.split(" ")[0].slice(0, 40);
  const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Mac OS X|Macintosh/.test(ua) ? "Mac"
    : /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /Linux/.test(ua) ? "Linux" : "";
  return [c.app, browser, os, c.addr].filter(Boolean).map(String).join(" · ");
}

function auditMeta(e) {
  const out = [{ k: t("audit.meta.when"), v: String(e.ts || "—").replace("T", " ") }];
  const client = clientText(e.client);
  if (client) out.push({ k: t("audit.meta.client"), v: client });
  const r = auditResult(e.result);
  const reason = String(e.result || "").split(":").slice(1).join(":").trim();
  if (r.cls !== "done" && reason) out.push({ k: t("audit.meta.reason"), v: reason });
  else if (r.cls === "done" && /;/.test(String(e.result || ""))) out.push({ k: t("audit.meta.reason"), v: String(e.result) });
  if (e.line != null) out.push({ k: t("audit.meta.line"), v: t("audit.meta.lineValue", { gen: e.generation ?? 0, line: e.line }) });
  out.push({ k: t("audit.meta.hash"), v: e.hash || "—" }, { k: t("audit.meta.prev"), v: e.prev || t("audit.meta.first") });
  return out;
}

// The banner: the last verify's result (kept with the head), or "not verified yet".
function chainBanner(chain, now) {
  const v = chain && chain.verified;
  if (!v) {
    return { tone: "", icon: "seal-question", title: t("audit.chain.unverified"),
             meta: chain && chain.last_hash ? t("audit.chain.lastHash", { hash: shortHash(chain.last_hash) }) : t("audit.chain.empty") };
  }
  const time = shortTime(v.at, now);
  if (!v.ok) {
    const b = v.broken || {};
    return { tone: "bad", icon: "link-break", title: t("audit.chain.broken", { line: b.line ?? "?", gen: b.generation ?? "?" }),
             meta: [b.why, t("audit.chain.checkedAt", { time })].filter(Boolean).join(" · ") };
  }
  const n = Number(v.entries || 0);
  return { tone: "ok", icon: "seal-check", title: t("audit.chain.intact"),
           meta: [t("audit.chain.verifiedAt", { time }),
                  plural("audit.chain.entries", n, { n: n.toLocaleString("en-US"), since: String(v.since || "—").slice(0, 10) }),
                  t("audit.chain.lastHash", { hash: shortHash(v.last_hash) })].join(" · ") };
}

function auditCountText(n, more) {
  const base = plural("audit.count", n, { n: n.toLocaleString("en-US") });
  return more ? `${base} · ${t("audit.countMore")}` : base;
}

// --- drawing ---
function auditFrame() {
  const banner = el("div", { class: "au-banner", role: "status" });
  const bar = el("div", { class: "au-bar" });
  const list = el("div", { class: "au-list" });
  const more = el("div", { class: "au-more" });
  const count = el("span", { class: "au-count" });
  auv.ui = { banner, bar, list, more, count };
  $("#audit").replaceChildren(banner, bar, list, more);
  drawAuditBanner();
  drawAuditBar();
}

function drawAuditBanner() {
  const b = chainBanner(auv.chain, new Date());
  const btn = (text, ic, onclick, extra = {}) => el("button", { class: "btn btn-secondary", type: "button", onclick, ...extra },
    icon(ic, 14), text);
  const ui = auv.ui;
  ui.banner.className = `au-banner ${b.tone}`.trim();
  ui.banner.replaceChildren(icon(b.icon, 18),
    el("div", { class: "txt" }, el("span", { class: "title" }, b.title), el("span", { class: "meta" }, b.meta)),
    el("div", { class: "acts" },
      btn(t("audit.chain.verify"), auv.verifying ? "circle-notch" : "link-simple", verifyChain,
          auv.verifying ? { disabled: "" } : {}),
      btn(t("audit.exportCsv"), "file-csv", () => exportAudit("csv")),
      btn(t("audit.exportJsonl"), "download-simple", () => exportAudit("jsonl"))));
}

function drawAuditBar() {
  const f = auv.f, known = AUDIT_SOURCES.map((s) => s[0]);
  const on = f.source.length ? f.source : known;
  const radio = (name, value, current, pick, label) => el("label", { class: "seg-opt" }, el("input", { type: "radio", name,
    value, ...(value === current ? { checked: "" } : {}), onchange: pick }), label);
  const seg = (label, ...opts) => el("div", { class: "seg", role: "radiogroup", "aria-label": t(label) }, ...opts);
  const agents = state.agents || [];
  auv.ui.bar.replaceChildren(
    el("div", { class: "au-chips", role: "group", "aria-label": t("audit.sourcesLabel") },
      AUDIT_SOURCES.map(([s, ic]) => el("button", { class: "au-chip", type: "button", "aria-pressed": String(on.includes(s)),
                                                     onclick: () => toggleAuditSource(s) }, icon(ic, 14), t(`audit.sources.${s}`)))),
    el("span", { class: "au-sep" }),
    seg("audit.resultLabel", radio("au-res", "", f.result, () => setAudit({ result: "" }), t("audit.resultAny")),
      radio("au-res", "refused,failed", f.result, () => setAudit({ result: "refused,failed" }), t("audit.resultBad"))),
    seg("audit.instanceLabel", radio("au-inst", "", f.instance, () => setAudit({ instance: "" }), t("audit.instanceAny")),
      ...state.instances.map((i) => radio("au-inst", i, f.instance, () => setAudit({ instance: i }), i))),
    seg("audit.rangeLabel", ...AUDIT_RANGES.map((r) => radio("au-range", r, f.range, () => setAudit({ range: r }),
      t(`audit.ranges.${r}`)))),
    agents.length ? el("select", { class: "input au-agent", "aria-label": t("audit.agentLabel"),
                                   onchange: (ev) => setAudit({ agent: ev.target.value }) },
      el("option", { value: "", ...(f.agent ? {} : { selected: "" }) }, t("audit.agentAny")),
      agents.map((a) => el("option", { value: a.id, ...(f.agent === a.id ? { selected: "" } : {}) }, a.name || a.id))) : "",
    el("input", { class: "input mono au-action", value: f.action, placeholder: t("audit.action"),
                  "aria-label": t("audit.actionLabel"), onchange: (ev) => setAudit({ action: ev.target.value.trim() }) }),
    el("div", { class: "au-search" }, icon("magnifying-glass", 14),
      el("input", { class: "input", value: f.q, placeholder: t("audit.search"), "aria-label": t("audit.searchLabel"),
                    onchange: (ev) => setAudit({ q: ev.target.value.trim() }) })),
    auv.ui.count);
}

function auditEntry(e, now) {
  const open = auv.open.has(e.hash);
  const r = auditRow(e);
  const node = el("div", { class: `au-entry${open ? " open" : ""}` },
    el("button", { class: "au-row au-grid", type: "button", "aria-expanded": String(open), onclick: () => toggleAuditEntry(e) },
      el("span", { class: "when", title: e.ts || "" }, r.when),
      el("span", { class: "src" }, icon(r.icon, 14), r.source),
      el("span", { class: `inst-tag ${r.instClass}`.trim() }, r.inst),
      el("span", { class: r.agent ? "agent" : "agent none" }, r.agent || "—"),
      el("span", { class: "act" }, r.action),
      el("span", { class: "tgt", title: r.target }, r.target),
      el("span", { class: `res ${r.result.cls}`.trim() }, r.result.text),
      icon(open ? "caret-down" : "caret-right", 12)),
    open ? el("div", { class: "au-open" },
      el("div", { class: "au-diff" }, auditDiff(e).map((d) => el("div", { class: d.sign === "+" ? "add" : d.sign === "-" ? "del" : "" },
        el("span", {}, d.sign), el("span", {}, d.text)))),
      el("div", { class: "au-meta" }, auditMeta(e).map((m) => el("div", {}, el("span", { class: "k" }, m.k),
        el("span", { class: "v" }, m.v))))) : "");
  AUDIT_NODE.set(e, node);
  return node;
}

function toggleAuditEntry(e) {
  if (auv.open.has(e.hash)) auv.open.delete(e.hash); else auv.open.add(e.hash);
  const old = AUDIT_NODE.get(e);
  if (old) old.replaceWith(auditEntry(e, new Date()));
}

function drawAuditRows() {
  const ui = auv.ui, now = new Date();
  ui.count.textContent = auditCountText(auv.rows.length, auv.more);
  if (!auv.rows.length) {
    ui.list.replaceChildren(emptyState("fingerprint", t("audit.noneTitle"),
      t(auditFiltered(auv.f) ? "audit.noneFiltered" : "audit.noneSub")));
    ui.more.replaceChildren();
    return;
  }
  const cols = ["when", "source", "instance", "agent", "action", "target", "result"];
  ui.list.replaceChildren(el("div", { class: "au-grid au-head" }, cols.map((c) => el("span", {}, t(`audit.columns.${c}`))),
    el("span", {})), ...auv.rows.map((e) => auditEntry(e, now)));
  ui.more.replaceChildren(auv.more ? el("button", { class: "btn btn-secondary", type: "button", onclick: loadEarlier },
    icon("arrow-down", 14), t("audit.loadEarlier")) : "");
}

// --- loading, verifying, exporting ---
async function loadAudit() {
  const ui = auv.ui, seq = ++auv.seq;
  ui.list.replaceChildren(el("div", { class: "log-loading" }, icon("circle-notch", 14, "spin"), t("audit.loading")));
  ui.more.replaceChildren();
  const p = auditParams(auv.f);
  p.set("limit", String(AUDIT_PAGE));
  let data;
  try {
    data = await api(`/api/audit?${p}`);
  } catch (e) {
    if (e.message !== "401" && seq === auv.seq) ui.list.replaceChildren(errorState(t("nav.views.audit"), e.message));
    return;
  }
  if (seq !== auv.seq || state.view !== "audit") return;  // a newer query, or another view
  Object.assign(auv, { rows: data.entries || [], more: !!data.more, chain: data.chain || null });
  drawAuditBanner();
  drawAuditRows();
}

async function loadEarlier() {
  const last = auv.rows[auv.rows.length - 1];
  if (!last || auv.busy) return;
  auv.busy = true;
  const seq = auv.seq;
  const p = auditParams(auv.f);
  p.set("limit", String(AUDIT_PAGE));
  p.set("before", last.hash);
  try {
    const data = await api(`/api/audit?${p}`);
    if (seq !== auv.seq) return;
    auv.rows = [...auv.rows, ...(data.entries || [])];
    auv.more = !!data.more;
    drawAuditRows();
  } catch (e) {
    if (e.message !== "401") showToast(e.message, "bad");
  } finally {
    auv.busy = false;
  }
}

async function verifyChain() {
  if (auv.verifying) return;
  auv.verifying = true;
  drawAuditBanner();
  try {
    const v = await api("/api/audit/verify", { method: "POST" });
    auv.chain = { verified: v, last_hash: v.last_hash };
    const b = v.broken || {};
    if (v.ok) showToast(plural("audit.chain.verifiedOk", v.entries, { n: Number(v.entries || 0).toLocaleString("en-US") }));
    else showToast(t("audit.chain.verifiedBroken", { line: b.line ?? "?", gen: b.generation ?? "?" }), "bad");
  } catch (e) {
    if (e.message !== "401") showToast(t("audit.chain.verifyFailed", { error: e.message }), "bad");
  } finally {
    auv.verifying = false;
    if (state.view === "audit" && auv.ui) drawAuditBanner();
  }
}

async function exportAudit(kind) {  // the filters' entries as a file: fetched with the token, saved as a blob
  const resp = await fetch(`/api/audit.${kind}?${auditParams(auv.f)}`, { headers: { Authorization: `Bearer ${state.token}` } })
    .catch(() => null);
  if (resp && resp.status === 401) { logout(t("signin.refused")); return; }
  if (!resp || !resp.ok) { showToast(t("audit.exportFailed"), "bad"); return; }
  const name = (/filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") || "") || [])[1] || `lumi-audit.${kind}`;
  const url = URL.createObjectURL(await resp.blob());
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(t("audit.exported", { name }));
}

async function renderAudit() {
  if (!auv.f) auv.f = auditDefaults();
  auditFrame();
  await loadAudit();
}

// --- sign in / out ---------------------------------------------------------------------------------------------
function loginMessage(text, isError = true) {
  const line = $("#login-error");
  line.hidden = !text;
  line.replaceChildren(...(text ? [isError ? icon("warning-circle", 15) : "", el("span", {}, text)] : []));
}

function setupSignIn() {
  $("#login-title").textContent = t("signin.title");
  $("#login-host").textContent = t("signin.network", { host: location.host });
  $("#login-label").textContent = t("signin.token");
  $("#token").placeholder = t("signin.placeholder");
  $("#login-submit").textContent = t("signin.submit");
  $("#login-note").textContent = t("signin.note", { agent: agentName() });
}

function logout(reason) {
  sessionStorage.removeItem(TOKEN_KEY);
  state.token = "";
  clearInterval(ticker);
  clearInterval(countdown);
  clearTimeout(tv.timer);  // v5.6: a check of the last key would ask without the token
  stopFollow();  // v5.3: the live tail closes with the timers
  if (alv.ed) closeRule();  // v5.3: and the rule editor with its back-test
  if (dialogClose) dialogClose();  // v5.8: and an open dialog
  leavePictures("");  // v5.9: her pictures leave the page's memory
  $("#app").hidden = true; $("#login").hidden = false;
  loginMessage(reason || "");
}

$("#login-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  loginMessage(t("signin.checking"), false);
  const token = $("#token").value.trim();
  const resp = await fetch("/api/overview", { headers: { Authorization: `Bearer ${token}` } }).catch(() => null);
  if (!resp || !resp.ok) {  // never switch to the app on a refused token or a dead panel — say why, stay here
    loginMessage(!resp ? t("signin.noAnswer") : resp.status === 401 ? t("signin.refused")
      : t("signin.answered", { status: resp.status }));
    return;
  }
  state.token = token;
  sessionStorage.setItem(TOKEN_KEY, token);
  $("#token").value = "";
  loginMessage("");
  $("#login").hidden = true; $("#app").hidden = false;
  enterApp();
});

async function enterApp() {
  const prefs = loadPrefs();
  if (prefs.instance) state.instance = prefs.instance;
  await loadAgents();
  const target = parseHash(location.hash, navIds(), state.agents.map((a) => a.id));
  if (target && target.agent) state.agent = target.agent;
  state.view = viewDef((target && target.view) || prefs.view || "overview").id;
  if (state.view === "incidents") state.incident = hashId(location.hash);
  if (target && target.view === "logs") Object.assign(logv, logFilters(location.hash));
  if (target && target.view === "alerts") alv.open = ruleHashId(location.hash);  // v5.3: a rule's link opens it
  if (target && target.view === "files") setPlace(placeAsked());
  try { await refreshData(); } catch (e) { if (e.message === "401") return; }
  clearInterval(ticker);
  ticker = setInterval(tick, REFRESH_MS);
  clearInterval(countdown);
  countdown = setInterval(() => { const n = $("#health-next"); if (n) n.textContent = nextRefreshText(); }, 1000);
  go(state.view, { push: false });
}

// --- the keyboard: P / D the instance, J / K the view, Esc closes — never while typing in a field ----------------
document.addEventListener("keydown", (ev) => {
  if ($("#app").hidden || dialogOpen) return;  // the dialog handles its own keys
  const tg = ev.target;
  const typing = tg && (tg.tagName === "INPUT" || tg.tagName === "TEXTAREA" || tg.tagName === "SELECT"
                        || tg.isContentEditable);
  if (ev.key === "Escape") {
    if (alv.ed) { closeRule(); return; }  // v5.3: the rule editor, then the snooze menu
    if (alv.snooze) { alv.snooze = null; drawAlerts(); return; }
    if (state.picker) { state.picker = false; renderRail(); }
    return;
  }
  if (typing || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key.toLowerCase();
  if (k === "p") setInstance("prod");
  else if (k === "d") setInstance("dev");
  else if (k === "j" || k === "k") go(nextView(navItems().map((i) => i.id), state.view, k === "j" ? 1 : -1));
});

window.addEventListener("popstate", applyHash);
window.addEventListener("hashchange", applyHash);
$("#theme").addEventListener("click", () => {
  state.theme = state.theme === "dark" ? "light" : "dark";
  savePrefs();
  applyTheme();
});

async function start() {
  try {
    const resp = await fetch("/static/strings.json");
    STRINGS = resp.ok ? await resp.json() : {};
  } catch (e) { STRINGS = {}; }
  const prefs = loadPrefs();
  state.theme = prefs.theme === "light" ? "light" : "dark";
  applyTheme();
  setupSignIn();
  if (state.token) { $("#app").hidden = false; enterApp(); } else { logout(""); }
}

start();
