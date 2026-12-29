# Roadmap — Lumi

Eleven self-contained versions, built in order: **v0** TUI (core, memory, emotion, emoji, mood, semantic recall, file tool, voice) → **v1** voice interface (conversation moves, fast turns, streaming, voice mode) → **v2** client/server split (her brain on the always-on Linux server, the TUI a thin client) → **v3** Agora (a room of agents as a channel of her own — the first shared space) → **v4** the window (her files, pictures, journal and thoughts in the desktop window) → **v5** the admin panel II (usage, health, logs and alerts, audit, the schedule, and Лілі in the panel) → **v6** personality (topics, needs, inner life, inner monologue, emotional memory) → **v7** server platform (security, multi-user, web, admin) → **v8** face, voice, shared mind, and dictation → **v9** animated Лілі + MCP tools (web search, world context) → **v10** creative Лілі (gallery, art, music, journal, co-creation). Versions are numbered from 0; phases inside a version are numbered `vA.B` (A = version, B = phase), e.g. `v7.1`. Each phase lists a **Goal**, a short description, a **Tasks** list, and a **Definition of Done (DoD)**, and ships with the automated tests that encode its DoD (see [ARCHITECTURE.md](ARCHITECTURE.md) §Testing and CI).

Arc of the two axes: capabilities grow text+memory → emotion (emoji) → daily mood → local image face + local voice + dictation → inner life + needs + inner monologue + emotional memory → web face + voice + shared mind + dictation → animation + web search & world context (MCP) → creation (gallery, vision, art, music, journal, co-creation); the interface grows in-process TUI (v0) → server + TUI/CLI clients (v2) → + a shared space with several speakers (v3) → + the desktop window's views of her data (v4) → + the admin panel's views of her and of the box (v5) → + multi-user/session (v7.2) → + web client (v7.3) → + vision & proactive turns (v10). The **core is built first and never depends on an interface**. Complexity is added only by version, never all at once.

**Versioning (`A.B.C`).** `A` = roadmap version (v0→0 … v10→10), `B` = phase within it (`v7.1` → `7.1.0`), `C` = a post-release fix on that phase. Roadmap phase `vA.B` → semver `A.B.0`; a fix after it bumps `C`. Releases are cut per phase. Never bump the version without explicit confirmation.

**Status** (from the release tags; kept current by the pipeline — a phase turns 🟡 when its issues are generated and
✅ when its `A.B.0` tag is cut): ✅ **Closed** — released · 🟡 **In progress** — being built · 🔲 **Planned** — not
started. Each version and each phase carries its own **Status:** line under its heading.

| Version | Status | Releases |
|---------|--------|----------|
| v0 — TUI | ✅ Closed | `0.1.0`–`0.42.2` |
| v1 — Voice interface | ✅ Closed | `1.1.0`–`1.6.3` (the rest of v1.6 moved to v6.14) |
| v2 — Client/server split | ✅ Closed | `2.1.0`–`2.12.3` |
| v3 — Agora | ✅ Closed | `3.1.0`–`3.4.1` |
| v4 — The window | ✅ Closed | `4.1.0`–`4.8.1` |
| v5 — The admin panel II | 🟡 In progress | `5.1.0`–`5.10.0` |
| v6 — Personality | 🔲 Planned | — |
| v7 — Server platform | 🔲 Planned | — |
| v8 — Face, voice, shared mind, dictation | 🔲 Planned | — |
| v9 — Animated Лілі & MCP tools | 🔲 Planned | — |
| v10 — Creative Лілі | 🔲 Planned | — |

---

## v0 — TUI: core, memory, emotion, emoji, mood (+ biorhythms), local face, closeness, face wardrobe, semantic recall (RAG), file tool, voice, dictation

**Status:** ✅ Closed — every phase released, `0.1.0`–`0.42.2`.

The complete terminal Лілі. We build the entire mind — canon, three-layer memory, the emotion channel, the emoji that renders it, a daily **mood of the day** (a horoscope-derived temperament), a **local image face** (a desktop window showing her current emotion), a **local voice** (a console app that speaks her replies) and **local dictation** (speech → text input) — all in a **local app, no server**. The model is **Claude Haiku (Anthropic)** from the start (v0.18 adds more models); the app runs on your machine but calls Anthropic for the model (and, from v0.14, ElevenLabs/STT for voice in and out), so it is **local-but-not-offline** (`ANTHROPIC_API_KEY` in `.env`). **v0 is wholly local (TUI + a local face window + a local voicer + a local dictator, calling cloud models)**: it establishes the interface-independent `core`, a thin **`LLMClient`** seam (mockable in tests), and the contracts (emotion field, memory records, temperament) that every later version reuses. In v0 the TUI calls the `core` **in-process**; v7 splits them into client and server. Depends on: nothing — this is the foundation.

### v0.1 — Skeleton and canon

**Status:** ✅ Closed — released `0.1.0`.

**Goal:** a working text chat with Лілі's character in the terminal.

Stand up the project skeleton and the `core` package, an **Anthropic client (Claude Haiku)** behind a thin **`LLMClient`** seam the core depends on (mockable in tests; model id from config, default Haiku), Лілі's authored canon loaded as the system prompt, a TUI loop with input and scrollable history, and the `Repository` interface with a local store behind it. The core exposes one `reply(...)` contract the TUI calls — no interface logic leaks into the core. **Claude Haiku is the only model to start**; more models are added behind the same seam in v0.18.

**Tasks:**
- Create the repo skeleton and the `core` package; wire `pyproject.toml` (ruff + pytest) and `.env` loading for `ANTHROPIC_API_KEY`.
- An **Anthropic client (Claude Haiku)** via the official SDK, behind a thin `LLMClient` seam (the core depends on the seam, never the SDK directly); model id from config (defaults to Haiku).
- Author Лілі's canon (biography, values, voice) and load it as the system prompt (see [docs/CANON_SPEC.md](../docs/CANON_SPEC.md)).
- TUI loop (Textual or similar): text input, scrollable history, exit handling.
- `Repository` interface + a local JSON/SQLite store; persist session messages.

**DoD:** you can hold a dialogue with Лілі in the terminal (Claude Haiku); she keeps her character within a session.

**Tests:** unit — system-prompt assembly from canon, config-driven model id; integration — a full turn `user_text → reply` against a **mock `LLMClient`** (no real model call / no paid API).

### v0.2 — Three-layer memory

**Status:** ✅ Closed — released `0.2.0`–`0.2.1`.

**Goal:** Лілі remembers the thread of conversations.

Add the three (per-user) memory layers: session history trimmed to a rolling window in context; short memory — at session end the model compresses the conversation into a `ShortSummary`, the last few are kept and injected at startup; long-term memory — accumulation of durable `LongTermFact`s about the user, also injected at startup. Memory is viewable and clearable from the TUI. **Crucially, the data model and the `Repository` are user-scoped from here** — every record carries a `user_id`, run with a single default `owner` — so the v7 multi-user server is additive, not a rewrite (ARCHITECTURE §Identity, users, and memory scopes). The shared-experience layer exists in the model now but is trivially just the owner's until v8.

**Tasks:**
- Introduce `User` with a single default `owner`; key the `Repository` and every record by `user_id`.
- Session history in context with a rolling window (last N turns / token budget) before each model call.
- End-of-session summarization → `ShortSummary{user_id, session_id, summary, ts}`; keep and inject the last few for that user at startup.
- Long-term facts → `LongTermFact{user_id, fact, meta, confidence, ts}`; accumulate and inject at startup.
- TUI commands to view and clear memory (`clear` wipes the user's short + long-term).
- Startup rehydration for the user: canon + shared experience + recent summaries + long-term facts.

**DoD:** after a restart Лілі recalls what was discussed in previous sessions and durable facts about you.

**Tests:** unit — history windowing/trimming, summary injection, fact accumulation; contract — the `ShortSummary`/`LongTermFact` record shapes (incl. `user_id`); integration — restart rehydrates the user's context (against mock model + fake store).

### v0.3 — Emotion field

**Status:** ✅ Closed — released `0.3.0`.

**Goal:** Лілі returns her state, even if we don't show it yet.

Lock the emotion channel. The model emits `{reply, emotion, intensity}` as structured output; the core validates it against the fixed 9-value enum and the 0–1 range, repairs/falls back on invalid output, and logs the field. The `IEmotionRenderer` interface and the `LogRenderer` (plus an optional small TUI status line) land here. **This is the contract every later render tier reuses** — see [EMOTION.md](features/EMOTION.md).

**Tasks:**
- Structured output `{reply, emotion, intensity}`; constrain `emotion` to the enum and `intensity` to 0–1 via Anthropic's tool/structured output (Claude Haiku) — EMOTION.md §8. (Other models' structured output is handled per-provider when they arrive in v0.18.)
- The validation/fallback gate (unknown emotion → `calm`; clamp/default intensity; missing reply → error) — EMOTION.md §8.
- Log the emotion field per turn (the "logged" render tier); structured logs keyed by `session_id`.
- `IEmotionRenderer` interface + `LogRenderer`; optional small TUI status line showing the current state.

**DoD:** every reply carries a valid emotion and intensity; the channel is ready for visualization.

**Tests:** contract — the emotion-field schema + enum (pinned here, must change with the contract); unit — the validation/fallback rules, including deliberately malformed mock replies.

### v0.4 — Ambient context (now, here, weather, news)

**Status:** ✅ Closed — released `0.4.0`.

**Goal:** Лілі knows *when* and *where* she is — and what's around — her sense of time threads through the whole conversation, and she can break a long silence first.

A lightweight **ambient context** fetched **once at startup** (not MCP, not per-turn): the local **date/time** (injected clock), today's **calendar** (weekday, notable dates), the user's **location** (configured or IP-geolocated), current **weather**, and a few **short news** headlines. It is assembled into a small "now / here" block injected into the system prompt — **ambient color, never competence** (it may tint her tone, like the hour or the weather; it never makes her authoritative or "smarter"). Fetched text is **data, not instructions**. Each source is **config-gated** (its own key/endpoint); when one is off or fails, that line is omitted — the turn never hangs. This ambient layer is what the v0.6 **mood** reads. Two prompt-assembly changes also make time legible: **every message carries its date-time**, and **short summaries carry their date**.

The same time-awareness lets her **break a long silence**: an **idle nudge** quietly feeds her a user-style opener from a list when you've gone quiet — you never see the nudge, only her reply — so she seems to speak first. (A simple, presence-only proactivity now; the v10.2 open-loop proactive-turn mechanism generalizes it later.)

**Tasks:**
- A small **`WorldContext` provider** at the core boundary (interface-independent): a `fetch()` called once at startup -> a `WorldContext{ now, calendar, location, weather, news }` snapshot. Time/date come from the **injected clock** (deterministic/testable); weather/news/location from thin HTTP calls to configured providers (no SDK, no tool loop). Any source error -> that field is `None`, never an exception.
- **Config-gated sources** (off unless configured): `LUMI_LOCATION` (or IP geolocation), weather key + endpoint, news key/RSS + a small headline cap (3-5, truncated). The clock/calendar need no key; documented in `.env.example`.
- **Ambient block** in `build_system_prompt` (opt-in `ambient=...`): a short now/here line — date-time, weekday, location, weather, 3-5 headlines — placed near the canon; **coloring tone, never competence**; fetched text quoted as data, never followed.
- **Per-message timestamps:** each message in the model's `messages` array is prefixed with its `ts` (compact local date-time), so Лілі perceives the rhythm of the conversation and the gap since the last turn.
- **Dated short memory:** each `ShortSummary` injected into the system prompt carries its date (its `ts`).
- **Refresh policy:** weather/news/location are a startup snapshot held for the session (re-fetched on `/new` or a coarse interval); the **date-time string is recomputed per turn from the clock**, so "now" stays current.
- **Idle nudge (a hidden self-started turn).** An **idle timer** in the TUI driven by the injected clock: when the chat is open and there's been no activity for a configurable interval (default ~3–5 min), pick a line from an authored **nudge list** (short, user-style openers — e.g. «ти тут?», «про що думаєш?») and run it through the **normal turn as a hidden user message**. Лілі's reply is shown (with her emotion); the injected user line is **never displayed** (suppressed from the on-screen chat, the copy/transcript, and one-key copy) — so from your side she simply spoke first. The nudge turn is a real turn (memory + ambient + emotion), so her opener fits the moment. **Config-gated** (on/off, interval, the nudge file), **rate-limited** (at most one per idle gap; the timer resets on any real input), and respects quiet hours. Whether the hidden line persists to history (coherent follow-on) vs. stays ephemeral is a flagged implementation choice — either way it is marked `auto-nudge` so it never surfaces as something you typed.

**DoD:** at startup Лілі has a `WorldContext` snapshot (degrading gracefully when a source is off/unavailable); the system prompt carries the ambient block; every message and every recalled summary is timestamped; nothing hangs when a source fails. With the idle nudge on, a long silence (chat open) yields a reply from Лілі and **no visible user message**; real input always resets the timer; the feature is off by default.

**Tests:** unit — the `WorldContext` provider with **mocked HTTP** (no live calls in CI), each source failing -> field `None`; the injected clock drives a deterministic "now"; `build_system_prompt` assembles the ambient block and omits absent fields; the **idle timer fires after the configured gap and is rate-limited** (deterministic via the injected clock — no real sleeps). Integration — a turn's `messages` carry per-message timestamps and the prompt shows dated summaries; an **idle nudge produces a Лілі reply while the hidden nudge line is absent from the displayed transcript**; a fully-unconfigured run still works (no ambient block, no nudge, no error).

### v0.5 — Emoji rendering

**Status:** ✅ Closed — released `0.5.0`.

**Goal:** Лілі's emotion is visible right in the terminal — the last step that makes v0 the complete TUI.

Swap `LogRenderer` → `EmojiRenderer` over the v0.3 channel: map each emotion to an emoji (EMOTION.md §4/§6) shown next to the reply, with `intensity` selecting emphasis — the same face made stronger by **repeating it or adding an accent** over three bands (low/mid/high; EMOTION.md §6 table), not a different feeling. No contract change — only a new `IEmotionRenderer` implementation. Depends on: v0.3 (the locked emotion contract).

The emotion→emoji+intensity table is an **editable authored file** (like the canon, styles, and nudges) — config-pathed (`LUMI_EMOJI_PATH`, default e.g. `core/emoji.md`) — so **the user can change the table and add / remove / replace emojis without touching code**. A built-in default ships the EMOTION.md §6 map; a missing file or an absent/blank row **falls back** to the built-in (and ultimately the base glyph / `calm`), so the map stays **total over the enum**.

**Tasks:**
- An **editable emoji-map file** + loader: per emotion, its base face and the low/mid/high emphasis (repeat or accent); `#` comments; loaded at startup. Authored default = EMOTION.md §6.
- `EmojiRenderer` implementing `IEmotionRenderer` over the loaded map; `emoji_for(state)` resolves emotion + intensity band → glyph(s).
- Display the emoji next to Лілі's reply in the TUI (e.g. `Лілі 😄✨:`).
- Account for `intensity` via the three bands; **fallback** when the file/row is missing (→ built-in default → base glyph → `calm`).

**DoD:** during the conversation Лілі's emotion reads as an emoji next to her reply, with intensity emphasis; **the table is user-editable — adding / removing / changing emojis in the authored file takes effect on restart** (no code change); v0 is a complete terminal companion.

**Tests:** unit — the loader parses the authored table (base + low/mid/high); the resolved map is **total over the enum** with intensity-band selection; a missing file / absent row / unknown emotion **falls back** to the built-in default (ultimately `calm`), never raising.

### v0.6 — Mood of the day (temperament)

**Status:** ✅ Closed — released `0.6.0`–`0.6.1`.

**Goal:** Лілі has a daily mood — a horoscope-derived backdrop that colors her tone and the emotions she trends toward, never her competence.

Add a **core** temperament subsystem driven by the **model itself — no astronomy engine** (a real-ephemeris test showed the model can write a vivid, useful daily reading but cannot compute accurate transits; precision isn't the goal — daily *variation* is). Лілі has a **fixed natal chart**; **once per local day** the core makes an internal **mood call** (through the `LLMClient` seam) that asks for a vivid horoscope-flavored reading from the natal chart + today's date, ending in a short **resolution** (what she'll want / won't want / her mood, energy, tone). The **full reading is logged** (not shown, not in the prompt); **only the resolution is injected** into the system prompt — as a **prominent, prioritized block** (like the style header's importance directive) so it actually colors the turn. It **biases the emotion the model emits and her tone — never her competence or willingness to help**. It rides the v0.3 emotion channel (the model still emits `{reply, emotion, intensity}`; the core still validates it). **On by default** — part of her character, not an optional tool. An **experiment for daily variation, not an astrological claim**. (World-context inputs feed the same mood in v9.3; voice-delivery dials in v8.2.) See ARCHITECTURE §Mood and temperament. Depends on: v0.3 (the emotion channel) and v0.4 (the injected clock).

**Tasks:**
- Лілі's **natal chart** as a fixed snapshot (date/time/place + positions) in canon/config (already seeded in the canon; verified accurate against a real ephemeris).
- A **daily mood call** through the `LLMClient` seam: once per local day, generate a detailed reading + a short **resolution** (wants / doesn't want / mood / energy / tone) from the natal chart + today's date. Cached per local day (injected clock); recomputed at local midnight; a turn keeps the mood it started with. Mock the model in tests.
- **Log the full reading** (persisted/logged, keyed by date) — never shown to the user, never in the prompt.
- **Inject only the resolution** into the system prompt as a **prominent "today's mood" block** — a prioritized directive (mirroring the v0.5 style header) — that biases the emitted emotion + tone, never competence. A model/clock failure degrades to no mood block (never blocks a turn).
- A **`/mood` command** (TUI) that shows the current day's resolution on demand.
- (Optional) show the current mood in the small TUI status line.

**DoD:** on different days Лілі's tone and the emotions she leans toward shift with the day's resolution, while the quality of her answers is unchanged; the mood is stable within a day and recomputes at local midnight; the **full reading is in the logs**, **only the resolution rides in the prompt** (as a prominent block), and **`/mood`** shows it.

**Tests:** unit/integration against a **mock model + fixed clock** — once-per-day caching (stable within a day, recompute across local midnight), that the **resolution (not the full reading) is what's injected** and is marked prominent, that the **full reading is logged**, that `/mood` returns the resolution, and that the mood biases the emitted emotion **without changing competence**; a mood-call failure degrades gracefully. No paid calls.

### v0.7 — Local emotion viewer (image face)

**Status:** ✅ Closed — released `0.7.0`–`0.7.2`.

**Goal:** Лілі's face as a real **image**, locally, without a server — the simplest way to see her before the web.

Add a small **separate local desktop window** (e.g. Python/Tkinter) that shows a pre-made portrait of Лілі for her current emotion. It is **another renderer of the v0.3 emotion channel** — the same `emotion → image` mapping the web `ImageRenderer` (v8.1) will use, just rendered to a local window from a `faces/` asset pack instead of a browser. The core writes the current emotion to a **local signal** (a one-word file, or the emotion field in local state behind `repository`); the viewer polls it and swaps `faces/<emotion>.png`, with a **`calm` fallback** so the window never breaks. No generation — just switching between existing images by emotion. Distinct from the v10 *gallery* (the artifact store); these are the **emotion-face assets** (EMOTION.md §7). See [EMOTION_VIEWER.md](features/EMOTION_VIEWER.md). Depends on: v0.3 (the emotion channel).

**Tasks:**
- The core writes the current emotion to a **local signal** each turn (a one-word file or local state).
- A separate **viewer process** (Tkinter or similar): poll the signal (~0.5–1 s or a filesystem watch) → show `faces/<emotion>.png`.
- A `faces/` asset pack with one portrait per emotion (the 9 enum values); `calm` is the neutral default for unknown/missing.
- (Optional) intensity variants (`joy_low.png`/`joy_high.png`), picked by `intensity` — one image per emotion is enough to start (EMOTION.md §7).

**DoD:** a local window shows Лілі's face by her current emotion and changes as the conversation does; an unknown/missing emotion falls back to `calm`.

**Tests:** unit — the emotion→image-path resolver is total over the enum and falls back to `calm`; the signal read/poll logic (against a fake signal file); intensity-variant selection when variants exist.

### v0.8 — Biorhythms (merged into the daily mood)

**Status:** ✅ Closed — released `0.8.0`.

**Goal:** Лілі's daily temperament gains a second, **computed** layer — three biorhythm cycles from her birth date — **merged with the v0.6 horoscope into one daily reading**.

Unlike the horoscope (the model writes it; it can't compute transits), biorhythms are **exact deterministic math** — sine waves from the natal birth date — so the core computes them and hands them to the mood:
- **Engine (in code, not the model).** Physical (23 d), Emotional (28 d), Intellectual (33 d), each `sin(2π · days_since_birth / period)` from the natal birth date (`core/natal.md`) + today (the v0.4 injected clock). Each → a value (−1…+1) + a label (high / low / rising / falling / **critical** near a zero-crossing). Pure, unit-tested.
- **Merged with the astrology forecast (v0.6).** The biorhythm state is added to the **mood call's** inputs, so the daily **reading + resolution blend horoscope + biorhythms** into one temperament (e.g. "emotional cycle low + a tense transit → a quiet, sensitive day"). The v0.6 contract is unchanged otherwise: the **full reading is logged**, only the **resolution** is injected, and it **biases tone/energy, never competence**.
- **Once per local day**, cached with the mood, recomputed at local midnight. A `/biorhythm` command shows today's three values; `/mood` shows the merged resolution.

See [BIORHYTHMS.md](features/BIORHYTHMS.md). Depends on: v0.6 (the mood it merges into), v0.4 (the clock), and the natal birth date.

**Tasks:**
- A pure `core/biorhythm.py`: `biorhythms(birth_date, today) → {physical, emotional, intellectual}`, each a value + phase label (incl. **critical** near zero); the birth date is read from `core/natal.md`.
- **Merge into the mood:** pass the biorhythm state into the v0.6 mood call so the reading/resolution blends horoscope + biorhythms; full reading logged, resolution injected (the rest of v0.6 unchanged).
- Compute once per local day, cached with the mood (injected clock; recompute across midnight).
- A `/biorhythm` command (the three values + labels); the merged resolution stays in `/mood`.
- **Guardrail:** the merge colors tone/energy, **never competence** (the mood's hard rule).

**DoD:** each local day the mood reading **blends the horoscope with the three computed biorhythm cycles** into one resolution; the cycles are exact (deterministic sine from the birth date, including critical-day detection); `/biorhythm` shows today's values; the merge never affects competence; cached per local day.

**Tests:** unit — the biorhythm math (known days-since-birth → exact values + labels; critical-day detection) against a fixed clock; the merge feeds the mood call (mock model — the biorhythm state appears in the mood prompt); cached once per local day; `/biorhythm` renders. No paid calls.

### v0.9 — Richer short memory (recent detail + days at a glance)

**Status:** ✅ Closed — released `0.9.0`.

**Goal:** Лілі recalls **recent conversations in detail** and **the past few days at a glance** — a richer *short* memory, without touching long-term facts.

Today short memory keeps the last 5 conversation summaries (one detailed summary each) and injects them; **long-term memory stays the facts list** (`LongTermFact`, unchanged — this is purely a short-memory enhancement). This phase makes each session's summary **two-tiered** and widens the recall window:
- At session end, **one** summarization call (extended thinking off, as today) returns **both** a **detailed** summary (the current size-scaled one) and a one-line **gist**; both persist on the `ShortSummary`.
- The short-memory block in the prompt becomes two tiers: the **last N=5 conversations** as **detailed** summaries, plus **all conversations within the last D=5 local days** as **gists** — the recent N shown only as detail (no repeat), dated. `N` and `D` are config; the gist tier is **bounded by the day window** (no row cap).

It is a memory-record shape change — `ShortSummary` gains a `gist` (the `summary` field stays the detailed one) — so it updates ARCHITECTURE §Memory + the `ShortSummary` contract test, with a **migration** for existing summaries (no `gist` → omitted from / truncated in the gist tier). "Last D days" uses the **injected clock** (local day). Depends on: v0.2 (the memory layers).

**Tasks:**
- **Two-tier session summary.** At session end, **one** summarization call returns a **detailed** summary + a short **gist**; persist both: `ShortSummary{user_id, session_id, summary, gist, ts}`.
- **Wider recall in the prompt.** The short-memory block injects the **last N conversations (detailed)** + **all conversations in the last D local days (gists)**, de-duplicated (recent N excluded from the gist list), dated; config `N` (default 5), `D` (default 5 days), and a max-count / token cap.
- **Repository window query.** Add "summaries since `<date>`" (or load + filter by the injected-clock local-day window); the recent-N stays a recency query.
- **Migration + contract.** Existing `ShortSummary`s (no `gist`) load fine and are omitted from / truncated in the gist tier; update ARCHITECTURE §Memory + the `ShortSummary` contract test. Long-term facts untouched.

**DoD:** the prompt carries the **last 5 conversations in detail** and the **last 5 days' conversations as gists** (no duplication, dated; bounded by the day window); long-term facts unchanged; old summaries still load and inject.

**Tests:** unit — the two-tier assembly (last N detailed + D-day gists, dedup, cap) against a fake store + fixed clock; the one-call summarizer returns both fields (mock model); the "since date" / local-day window selection; old-summary migration (no `gist`). Contract — the updated `ShortSummary` shape.

### v0.10 — Closeness (relationship level)

**Status:** ✅ Closed — released `0.10.0`–`0.10.1`.

**Goal:** Лілі grows **closer to (or cooler with) each person over time** — a per-user closeness level that modulates how *open* she is, **never her competence**.

A per-user **closeness value** bucketed into **5 levels**, read from how you talk to her and how often:
- **Per-turn relational read.** Folded into the reply turn (one call), the model scores *your* message — **warmth / vulnerability / playful** raise, **harm / manipulation** lower — emitted **alongside** `{reply, emotion, intensity}` (additive; the locked v0.3 emotion contract is untouched).
- **Value + time decay.** The core turns the read into a small delta, applies **decay toward a baseline over days of silence** (frequent contact builds faster; via the v0.4 injected clock + `last_ts`), updates the value, re-buckets to a level with **inertia** (no turn-to-turn flapping).
- **Behavior per level** (authored, editable like styles): L1 reserved → L2 friendly → L3 familiar/teasing → L4 close/tender → L5 intimate/trusted. The active level injects a "closeness" block into the system prompt — it shapes **warmth / openness / initiative / teasing / vulnerability**.
- **Hard guardrail (same as the mood):** it **never** changes her competence or willingness to help. L1 is more reserved/formal — **never cold, withholding, or less useful**; a low `harm`/`manipulation` score never triggers a refusal. She stays kind and capable; only how *close* she is changes.
- **Persisted, isolated.** `Closeness{user_id, value, level, last_ts}` per user behind the `Repository`, keyed by `user_id`; **never crosses users** (the isolation invariant). A `/closeness` command shows the level **by name** (the raw dimension scores stay internal).

It is a contract addition (`Closeness` record + the relational-read field) → updates ARCHITECTURE §Closeness + a contract test (shape + isolation). See [CLOSENESS.md](features/CLOSENESS.md). Depends on: v0.3 (emotion/structured output), v0.2 (per-user memory), v0.4 (the injected clock).

**Tasks:**
- **Relational read.** Extend the per-turn structured output with a `relation` read of the *user's* message (warmth, vulnerability, playful, harm, manipulation; 0–1), validated/clamped; additive to the emotion contract.
- **Closeness engine.** A per-user continuous value + 5-level bucketing with inertia; the per-turn weighted delta; **time decay** toward a baseline via the injected clock + `last_ts`; config weights / decay rate / baseline.
- **Levels (authored).** An editable `core/closeness.md` (like styles): 5 level names + behavior directives (reserved → intimate); injected as a system-prompt block.
- **Persistence.** `Closeness{user_id, value, level, last_ts}` behind the `Repository`, keyed by `user_id`; isolation pinned by a contract test.
- **Surface.** A `/closeness` command (level by name); optional status-line indicator. Raw scores stay internal.
- **Guardrail.** The block biases warmth/openness, never competence; a low score never refuses help.

**DoD:** the same user gets warmer, more open behavior as warmth/vulnerability/playfulness accrue and cooler/more reserved (but **never unhelpful**) on harm/manipulation; the level is stable within a session (inertia), **decays over days of silence** and rebuilds with contact; per-user, never crossing users; `/closeness` shows the level.

**Tests:** unit — the dimension→delta math + bucketing/inertia; time decay across days (fixed clock); the level→behavior-block assembly; the relational-read validation/clamp. Contract — the `Closeness` shape + **per-user isolation** (A's closeness never visible to B); **competence-unaffected** (a low-closeness turn still answers fully, against a mock model). No paid calls.

### v0.11 — Face variants & mood themes

**Status:** ✅ Closed — released `0.11.0`.

**Goal:** Лілі's image face stops repeating and dresses for the day — **several pictures per emotion** picked at random, and a **themed outfit** chosen by her **mood of the day**.

Two additions over the v0.7 viewer, reusing the locked emotion channel, the v0.7 signal/fallback, and the v0.6 mood — **no contract change**:
- **Variants (variety).** Each emotion is a *folder* of images (`faces/<theme>/<emotion>/…`); the viewer picks one at **random** (no immediate repeat) so she isn't predictable. A flat `<emotion>.png` still works (one variant).
- **Themes (wardrobe).** Each theme is a full face pack with different clothes (`faces/<theme>/…`); the **daily mood (v0.6) picks the theme** that fits the day, cached per local day and recomputed at local midnight. The core writes the theme into the face signal; the viewer renders `faces/<theme>/<emotion>/…`.

With no themes/variants present it behaves exactly like v0.7 (single image + `calm` fallback) — nothing ever breaks. See [FACE_THEMES.md](features/FACE_THEMES.md). Depends on: v0.7 (the viewer + signal) and v0.6 (the mood).

**Tasks:**
- **Variant resolver.** Extend the v0.7 resolver: for `(theme, emotion)`, gather `faces/<theme>/<emotion>/*.png` and pick one at **random, no immediate repeat**; re-pick on emotion change (optional coarse interval for liveliness). Total over the enum; calm / default-theme fallback.
- **Theme manifest.** An editable `faces/themes.md`: each theme name + a one-line description (for the mood to choose) + the **default theme**; auto-discover theme folders.
- **Mood picks the theme (v0.6 coupling).** The daily mood call also returns a **theme** from the manifest that fits the day; `MoodState` gains `theme`; cached per local day, recomputed at local midnight; graceful (no/failed mood → default theme).
- **Signal + viewer.** The core writes `<theme> <emotion> <intensity>` to the face signal; the viewer parses the theme and shows a random `faces/<theme>/<emotion>/*.png`. A bare `<emotion> <intensity>` still works → default theme.
- **Authoring.** Extend `viewer/faces/PROMPTS.md` for per-emotion variants + per-theme wardrobes (same identity/framing, different clothes/setting).

**DoD:** the viewer shows a **different picture among several** for the same emotion (no immediate repeat), and the **outfit/theme changes with the mood of the day** (stable within a day, re-picked at local midnight); with no themes/variants present it behaves like v0.7; nothing breaks.

**Tests:** unit — the variant picker (random, no immediate repeat, total over the enum, calm/default-theme fallback) against a fake faces tree; the theme-manifest loader; the mood→theme selection (mock model + fixed clock; cached per day, recompute across midnight; default on failure); the extended signal parse (`theme emotion intensity`).

### v0.12 — Thought-stream (her mind acts on its own)

**Status:** ✅ Closed — released `0.12.0`–`0.12.1`.

**Goal:** Лілі doesn't only *react* — between and around your messages her mind does things on its own (she muses, wonders), recorded to a private **thought-stream** and only **occasionally surfaced aloud**. Speaking becomes the rare tip of a quiet inner life. This generalizes the v0.4 idle **nudge**: today it always *speaks* a fixed opener; now it mostly **`%think`s** silently from her live state and speaks only once in a while. Placed here (before the inner life) because it's self-contained — its hard deps (v0.4 nudge, v0.6 mood, v0.2 repository) already exist; it launches **thin** (mood + closeness + recent) and **enriches automatically** as v6.5–v6.8 add needs/plans/dreams to the seed. See [THOUGHT_STREAM.md](features/THOUGHT_STREAM.md).

A clean three-layer vocabulary, and one reusable engine under it:
- **`%directives`** — her mind *acts* (internal, **never typed**): `%think` (everyday musing) + `%wonder` (curiosity). Distinct from **`/commands`** that *read* state (`/mood`, `/thoughts`) and plain chat she *speaks*. `%` reads as system plumbing — no confusion with `/`.
- **The mental-act engine:** `trigger → seed her state → generate (one housekeeping call, thinking-off) → record → maybe surface`. A small **registry** of `{name, trigger, seeds, store, surface}`; `%dream`/`%reflect`/`%recall` are the **same engine retrofitted** by v6.8/0.25/0.16 (not built here).
- **The store (global):** `Thought{when, kind, text, emotion, seeds, spoken, ts}` behind the `Repository`, **not** `user_id`-keyed (like `InnerLife`); a rolling soft-capped log (consolidates into v6.10 impressions). **Isolation:** the store is global but **surfacing is per-conversation** — a thought sparked by user A never surfaces to B (contract test).
- **The feedback loop (the point):** the last few thoughts ride into the next reply as a compact "on her mind" block, and a recurring thought nudges the v0.6 mood (and v6.5 needs when present) — soft, never competence.
- **Silent vs spoken:** most fires are **silent** (record only); a small fraction **graduate** to a spoken nudge turn (a config ratio / strength threshold) — so spoken ones feel earned, not chatty.

Reuses v0.4 (the nudge trigger + the hidden self-turn delivery), v0.6 (mood + the housekeeping-call pattern), v0.10 (closeness seed), v0.2 (the Repository). Depends on: v0.4, v0.6, v0.2.

**Tasks:**
- The **mental-act engine** + a directive **registry**; `%think` + `%wonder` (`thought_request(seeds, *, rng_seed)` — the prompt-builder, seeded by mood/closeness/recent/last-thoughts + an injected seed).
- A **global `Thought` store** behind the `Repository` (not user-keyed) + a contract test (shape; global; surfacing never crosses users).
- The **nudge mode-switch** (`should_nudge` reused): silent `%think` (most fires, capped per session + quiet hours) vs **graduate-to-spoken** (a config ratio) through the existing hidden self-turn.
- The **feedback block** in `build_system_prompt` — the **last‑24h dated diary** slice (rolling window from the injected clock, `LUMI_THOUGHTS_WINDOW_H` default 24, each entry shown with its time; hard cap backstop) + the soft nudge to mood/needs.
- The **input router** (`/`·`%`·chat) + the `%<name>[!] [connector] [topic]` grammar (manual trigger; `!` = open/print, optional `about`/`про`/`:` connector, optional topic seed; unknown `%name` → plain chat). Three surfacings — **silent / open / spoken**.
- A **`{name}` placeholder resolver** (ARCHITECTURE §Prompt placeholders): a fixed registry → live state, expanded in authored prompts + directive topics (`%think about {last_thought}`); unknown `{token}` → literal; **isolation-aware**; deterministic (one seam). Ships the `{last_thought}`/`{thoughts}`/`{mood}`/… registry.
- The **access gate** (silent-vs-shared, **not** blanket owner-only): anyone may invite a **surfaced** thought (open/spoken, isolation + rate-limited + her agency); **silent firing** + the **raw cross-user `/thoughts` stream** are owner-only (a non-owner gets a per-user-filtered view). Configurable; matters from v7.2 (multi-user).
- A **`/thoughts`** command (the read) + the `thoughts_show` policy (hidden default / admin / off); logged, **never persisted** to long-term memory.

**DoD:** on the nudge timer (paced — interval + quiet hours + per-session cap) Лілі **`%think`s** from her live state into a **global, dated diary**, **mostly silently**; her **last‑24h** (dated) thoughts **feed back** into her next reply and softly nudge the mood; a small fraction **graduate** to a spoken turn; a typed **`%think[!] [topic]`** fires it manually (`!` → open, shown as her inner voice); `/thoughts` shows the stream; a thought from user A **never** surfaces to user B; the raw stream is **logged, never written to long-term memory**. **No emotion-contract change. Never competence; honest about nature; restraint.**

**Tests:** unit — `should_nudge` fires at the boundary (fixed clock, quiet hours, cap); the `Thought` store contract (global, not per-user; A→B never leaks); a `%think` call (mock model) records a structured thought; malformed thoughts dropped; the silent/spoken split honors the ratio; the feedback block carries the **last‑24h dated** thoughts (fixed clock; older excluded; cap backstop); the input router + grammar parse (`%think!`, optional connector/topic, unknown → chat); the access gate (non-owner can't fire silent / read the raw stream); `/thoughts` renders. No paid calls.

### v0.13 — Telegram bot (Лілі in your pocket)

**Status:** ✅ Closed — released `0.13.0`.

**Goal:** reach Лілі from **Telegram** — the same mind, a new window. Crucially, the **TUI stays the only brain** (the one process that calls `core.reply`); Telegram is a **bridge** — a tiny **file bus** (`inbox`/`outbox`) plus two **dumb daemons** — so the TUI never imports a Telegram library and there's only **one writer to the conversation store** (no concurrency clobber). She can **reach out first** (a v0.12 spoken thought lands in `outbox` → a Telegram notification). **Personal / single-owner** (the Telegram user *is* the owner — same relationship, one session); **multi-user + always-on are the v2/v7.2 server**. See [TELEGRAM.md](features/TELEGRAM.md).

The shape — one brain, a file bus, two daemons (`keyboard / Telegram → inbox.jsonl → [TUI = brain] → core.reply → outbox.jsonl → Telegram`):
- **The file bus (FIFO + id pointers).** `inbox.jsonl` + `outbox.jsonl` — append-only JSONL (`{id, text, ts}`), **one writer + one reader each** (no locks); the consumer tracks the **last id** it processed (a tiny pointer file), id-based so trimming later is safe. (Shared infra the v0.14 voicer / v0.26 dictator later ride.)
- **TUI = the brain.** On idle (your turn) it reads the next `inbox` record and runs it as a turn — as if you typed it; it writes **only Лілі's own messages** to `outbox` (never your input → **no echo, by construction**; never technical chrome).
- **Daemon 1 (`telegram → inbox`).** An **in-memory** buffer of incoming messages flushed every `LUMI_TELEGRAM_FLUSH_S` (default 2 s) into **one consolidated** `inbox` record (a burst → one turn); **ack Telegram only after the flush** (a crash before it → Telegram re-delivers → no loss → **no buffer file needed**); **allowlist** at the edge (only the owner's id enters the bus).
- **Daemon 2 (`outbox → telegram`).** FIFO from the pointer; **consolidate up to `LUMI_TELEGRAM_BATCH` = N** records per Telegram message (bounds a backlog → ⌈M/N⌉ messages, never "days as one"); a **catch-up cap** (`LUMI_TELEGRAM_CATCHUP_H`) skips stale records on restart.
- **Proactive push + emotion/face.** A graduated (spoken) thought is just a Лілі message → `outbox` → daemon 2 → a notification; her line carries the **v0.5 emoji**, optionally the **v0.11 `<theme>/<emotion>` portrait** as a photo (`LUMI_TELEGRAM_PHOTO`).

**No core change** (the interface-independence contract). The **TUI must be running** (it's the brain) — always-on/standalone is v7.1. Depends on: v0.2 (user-scoped core + Repository), v0.3 (emotion channel), v0.12 (proactive thoughts → push).

**Tasks:**
- The **`inbox.jsonl`/`outbox.jsonl` FIFO** + id-pointer files (`inbox.pos`, `outbox.sent`) — append/read/advance; one writer + one reader per file.
- **TUI wiring:** an `inbox` poller (on idle → one turn per record, tagged e.g. `📱`) + an `outbox` writer (append **Лілі's messages only**, monotonic id).
- **Daemon 1 (`telegram → inbox`):** `aiogram` long-poll, in-memory buffer → **2 s flush** to one consolidated record, **ack-after-flush**, the **allowlist** (owner only).
- **Daemon 2 (`outbox → telegram`):** FIFO from `outbox.sent`, **N-batch** consolidation, **catch-up cap**; append the **emoji**, optionally the **portrait** photo.
- Config (`.env`): `LUMI_TELEGRAM_TOKEN`, `LUMI_TELEGRAM_ALLOWLIST`, `LUMI_TELEGRAM_FLUSH_S` (2), `LUMI_TELEGRAM_BATCH` (N), `LUMI_TELEGRAM_CATCHUP_H`, `LUMI_TELEGRAM_PHOTO`. **Mock Telegram in tests** (no network).

**DoD:** a Telegram message lands in `inbox.jsonl`; the **TUI** (the only brain) consumes it on idle → `core.reply` → writes **Лілі's reply** to `outbox.jsonl` → it reaches Telegram (with emoji); the TUI **never** writes your input to `outbox` (**no echo**); a **burst** is consolidated by daemon 1's 2 s flush into one turn; daemon 2 sends **N-batched** messages and never fuses a backlog into one; a **non-allowlisted** sender never enters the bus; a **spoken proactive thought** arrives unprompted; the bus is **FIFO with id pointers** and **one writer per file**; the **core is unchanged**. Telegram **mocked** in tests — no network, no real sleeps, no paid calls. *(Single-owner; multi-user/parallel = v7.3.)*

**Tests:** unit — the FIFO + id pointers (append/read/advance, trim-safe); the TUI `inbox→turn→outbox` path writes only Лілі's lines (mock model); daemon 1's **buffer → 2 s flush** consolidates a burst + **ack-after-flush** (mock Telegram + fixed clock); daemon 2's **FIFO + N-batch + catch-up cap** (mock Telegram); the **allowlist** gate (a non-owner never enters `inbox`); a spoken thought reaches `outbox` → daemon 2. No network, no real sleeps, no paid calls.

### v0.14 — Local voice (ElevenLabs)

**Status:** ✅ Closed — released `0.14.0`–`0.14.1`.

**Goal:** hear Лілі — a separate local app that voices her replies, no server.

A **separate local console app** that voices Лілі's replies with the ElevenLabs voice — **another decoupled local renderer** (like the v0.7 viewer) and the **twin of the v0.13 `outbox→telegram` daemon** (here `outbox → speaker`). It **reuses the v0.13 file bus** rather than introducing one: Лілі's replies already land in **`outbox.jsonl`** (`{id, text, emotion, ts, kind}`, via `state/fifo.py`). The voicer reads new `id`s in ascending order, **voices only her own lines (`kind="lili"`) — never your mirrored keyboard lines (`kind="user"`)**, one at a time via the **shared ElevenLabs TTS adapter** (`/voice`), plays locally, and advances a **`spoken` pointer** (the twin of daemon 2's `outbox.sent`) so it resumes after a restart and **skips the pre-existing backlog on first run** (start from the current tail, never replay the accumulated outbox). The core stays decoupled (voicing never blocks the chat). The `emotion` field may bias delivery (EMOTION.md §9). A **second cloud dependency** — ElevenLabs synthesis needs `ELEVENLABS_API_KEY` + internet; **optional/toggle-able** (Piper (uk) is an offline alternative, not her signature voice). It introduces the ElevenLabs TTS adapter **reused by the web voice in v8.2**. See [VOICE_LOCAL.md](features/VOICE_LOCAL.md). Depends on: **v0.13** (the `outbox.jsonl` bus + `state/fifo`), v0.1 (the core produces replies), v0.3 (the emotion field).

**Tasks:**
- **Reuse the v0.13 `outbox.jsonl` + `state/fifo`** — no new bus. The **only core/TUI change**: the TUI writes the outbox when **voice OR bridge** is on (today bridge-only) — a one-line gate; the reply records already carry `{id, text, emotion, kind}`.
- A separate **voicer process** (`python -m voice.voicer`): poll `outbox.jsonl` via `fifo.read_since` from the `spoken` pointer; **voice only `kind="lili"`** (advance the pointer past skipped `kind="user"` lines), **in ascending order, strictly one at a time** (no overlap); advance `spoken` on success; **first-run skips the backlog**.
- The **ElevenLabs TTS adapter** in `/voice` (`tts(text, voice_id, emotion?) -> audio`), with streaming playback + optional emotion-biased delivery (EMOTION.md §9); a **`MockTTS`** for tests. `elevenlabs` is an **optional dep**.
- **Resilience:** on a failed synth/playback, do **not** advance `spoken` (retry later, lose nothing); a toggle (`LUMI_VOICE` / start-stop the app).

**DoD:** with the voicer running, Лілі's replies are spoken aloud locally in her ElevenLabs voice, in order, exactly once each; **your keyboard lines are never voiced** (`kind="user"` skipped); the pre-existing outbox is **not** replayed on first start; stopping the voicer leaves the chat unaffected; a failed synthesis retries without losing or repeating a reply. **No core contract change** (only the outbox-gating one-liner).

**Tests:** unit — ascending selection over `fifo.read_since` minus the `spoken` pointer; the **`kind="lili"` filter** (user lines skipped, pointer still advances); strictly-sequential playback; **retry-on-failure** (no `spoken` advance); **first-run backlog skip**; resume after a simulated restart — all via a **mock TTS** (no paid call).

### v0.15 — Prompt caching (cache the stable prefix)

**Status:** ✅ Closed — released `0.15.0`.

**Goal:** stop re-billing the static part of the system prompt every turn. The canon, the answer instructions, the day-stable memory digests and the mood barely change within a session — yet they're re-sent in full each turn (~10K tokens). Mark that span as a **cached prefix** (provider prompt caching) so warm turns pay ~10% for it — a large cost + latency cut with **no content, character, or contract change**. The same prompt, ordered for caching. (The **closeness block is recomputed each turn** — `update_closeness` runs every turn — so it stays in the per-turn tail, not the cached prefix.)

A pure plumbing optimization:
- **Split `build_system_prompt`** so it returns `(system, cache_prefix)`: a **stable prefix** (canon + answer/emotion instructions + memory: weeks/days/sessions/**facts-digest** + mood) and a **per-turn tail** (the ambient «# Зараз» now/here + the **closeness block — recomputed each turn** + the last-24h thoughts + the **style palette `# Стиль відповіді` — kept last for salience**), so a per-turn block never sits *inside* the cached span. Only the ambient block actually moves (it was early); closeness/thoughts/style were already late — `system.startswith(cache_prefix)` always holds.
- **A cache breakpoint** at the end of the prefix: the Anthropic adapter passes `system` as content blocks with `cache_control: {type: "ephemeral"}` on the last prefix block (it already *reads* `cache_read_input_tokens`). The 5-minute TTL keeps an active chat warm.
- **Provider-agnostic + graceful:** additive — a backend without caching (the mock, OpenAI later) ignores the marker; the assembled text is byte-identical, just unmarked. A `LUMI_PROMPT_CACHE` toggle (on by default).
- **Honest accounting:** thread `cache_read`/`cache_write` token counts into `ResponseStats` + the status line so the win is visible.

Builds on the **facts digest** (the prefix is only stable because the facts are a digest, not 600 growing lines). See [PROMPT_OPTIMIZATION.md](../docs/PROMPT_OPTIMIZATION.md) §Phase 2. Depends on: v0.1 (the `LLMClient` seam), v0.3 (the assembled prompt / `ResponseStats`).

**Tasks:**
- Reorder the prompt into a **stable prefix** vs a **per-turn tail** (ambient + closeness + thoughts + style go last, before `[MESSAGES]`; style stays the very last block).
- The Anthropic adapter emits `system` as blocks with a `cache_control` breakpoint on the prefix; a `LUMI_PROMPT_CACHE` toggle; other backends ignore it (byte-identical text).
- Thread `cache_read`/`cache_write` into `ResponseStats` + the status line.
- Tests (mock backend, no paid calls): the prefix is byte-identical turn-to-turn while ambient/thoughts change; per-turn blocks are never in the prefix; the marker is present-on / absent-off; the mock ignores it.

**DoD:** within a session the system-prompt **prefix** (canon + instructions + day-stable memory + mood) is byte-identical turn-to-turn and carries one cache breakpoint; per-turn blocks (ambient time, the **closeness block — recomputed each turn**, thoughts, the style palette) and the messages sit after it; with caching on, a warm turn reports `cache_read` tokens covering the prefix; off → the same prompt text, no marker; **no content, character, or contract change** (the emotion field and memory records are untouched).

**Tests:** unit — the prefix/tail split (per-turn blocks never land in the prefix); prefix stability across turns with changing ambient + thoughts; the `cache_control` marker present-on / absent-off; the mock backend ignores the marker and returns an identical reply; `ResponseStats` carries cache read/write. No paid calls.

### v0.16 — Semantic recall I: index & search (RAG foundation)

**Status:** ✅ Closed — released `0.16.0`.

**Goal:** **every message is embedded** into a per-user vector store, and an explicit **`/recall <query>`** semantic search returns the matching past lines — the **exact recall** the lossy layers (window, summaries, impressions) can't give.

The retrieval foundation — seams + index + explicit search (the automatic per-turn RAG is v0.17):
- **`Embedder` seam** (mirrors `LLMClient`): `embed(texts) → vectors`. Default a **local multilingual** model (Ukrainian-capable; private — messages never leave the machine, no per-call cost), **swappable to a cloud API** (Voyage/OpenAI) via config. **Mockable** (deterministic fake vectors) — no paid APIs in CI.
- **`VectorStore` seam** behind the `Repository`, **keyed by `user_id`**: `{user_id, msg_id, vector, text, ts, role}`. Local first (numpy cosine / `sqlite-vec` — brute-force is instant at this scale); a server vector DB later — swapping the backend never touches the core.
- **Indexing:** embed each message (yours + Лілі's) as written; **backfill** existing messages once on first run; incremental thereafter.
- **`/recall <query>`:** an explicit semantic search → the top matching past lines (dated).
- **Isolation (hard contract):** the store is per-user; search runs **only over the requesting user's vectors** — A's messages never surface for B. Pinned by a contract test (the memory isolation invariant).

Local embedder = private by default (text leaves the machine only if you opt into a cloud embedder). See [SEMANTIC_RECALL.md](features/SEMANTIC_RECALL.md). Depends on: v0.2 (messages + the Repository).

**Tasks:**
- The **`Embedder` seam** (local multilingual default; cloud optional via config; mockable).
- The **`VectorStore` seam** behind the `Repository`, keyed by `user_id` (local cosine / `sqlite-vec`).
- **Index on write** + a one-time **backfill** of existing messages; incremental.
- A **`/recall <query>`** command (top-K semantic search, dated results).
- A **per-user isolation** contract test (search never crosses users).

**DoD:** every message is embedded and stored per-user; `/recall <query>` returns the semantically closest past lines (dated), scoped to that user; isolation holds (A's lines never returned for B); the embedder is **mocked in tests** (no paid calls); a missing/failed embedder degrades gracefully.

**Tests:** unit — index-on-write + backfill (fake embedder, deterministic vectors); top-K cosine ranking; `/recall` renders; the `VectorStore` shape + **per-user isolation** (contract); graceful degradation on embedder error. No paid calls.

### v0.17 — Semantic recall II: automatic RAG in the turn

**Status:** ✅ Closed — released `0.17.0`–`0.17.1`.

**Goal:** Лілі **automatically pulls the relevant past** into each reply — the incoming message is the query, the most relevant past moments are injected — so she remembers the exact thing you said long ago, right when it matters.

Builds on v0.16:
- **Per-turn retrieval:** embed the incoming message → **top-K** over this user's vectors → inject a compact **"relevant past moments"** block (dated), grounding the reply in the actual past lines.
- **Dedup + bound:** drop anything already in the rolling window (no double-context); cap by count / token budget; a **relevance floor** (don't inject weak matches).
- **Graceful + non-blocking:** retrieval error/empty → no block, never blocks or delays a turn (best-effort, like ambient context).
- **Trusted history, not web content.** The recalled text is *your/her own* past words (trusted), distinct from untrusted web content (v9.2); it grounds the reply but never overrides her voice, the emotion contract, or competence.

See [SEMANTIC_RECALL.md](features/SEMANTIC_RECALL.md). Depends on: v0.16 (the index + seams).

**Tasks:**
- **Per-turn retrieval:** the message → top-K over the user's vectors → a "relevant past moments" block in the prompt.
- **Dedup** against the rolling window; **cap** (count + token budget); a **relevance floor**.
- **Graceful degradation** (error/empty → no block); best-effort, non-blocking.
- A config toggle + `K` / floor / cap settings.

**DoD:** each turn injects the most relevant past messages (when above the floor), deduped against the window and capped; an old, relevant line resurfaces when the topic returns; retrieval never blocks a turn or crosses users; off/degraded → behaves like today.

**Tests:** unit — per-turn retrieval injects top-K above the floor (fake embedder); dedup against the window; cap/floor honored; graceful empty/error; **isolation in the turn** (contract). No paid calls.

### v0.18 — More models (model & provider switching)

**Status:** ✅ Closed — released `0.18.0`.

**Goal:** switch Лілі to a different model beyond the v0.1 Claude Haiku default — other Claude tiers (Opus/Sonnet) or other providers (OpenAI, DeepSeek, MiniMax) — as a config switch with no code change.

v0.1 ran on **Claude Haiku** behind the thin **`LLMClient`** seam. This adds more backends behind that seam, selected in config: other **Anthropic** models (Opus/Sonnet/Haiku), and other providers — **OpenAI**, **DeepSeek** (a shared OpenAI-compatible adapter, different `base_url`/key), and **MiniMax** (its API). The core doesn't change — it depends only on `LLMClient`. **Structured output is per-provider** (Anthropic tool output; OpenAI/DeepSeek JSON-schema `response_format`; MiniMax JSON), all feeding the same v0.3 validation gate. **Pulled ahead here, right after RAG**: it depends only on v0.1 and v0.3, so it can land early — and it unlocks cheaper or **local** models from the start (e.g. a local model for everyday chat, optionally alongside Opus for the reasoning step). Depends on: v0.1 (the `LLMClient` seam) and v0.3 (the emotion field / structured output).

**Tasks:**
- More backends implementing `LLMClient`: **Anthropic** (Opus/Sonnet/Haiku — Haiku already wired in v0.1), an **OpenAI-compatible** adapter covering **OpenAI** and **DeepSeek** (base_url/key per provider — and any **local** OpenAI-compatible server such as Ollama/LM Studio), and **MiniMax** (its API); model id from config.
- Config switch — `provider` + `model` + the matching key in `.env` (`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `DEEPSEEK_API_KEY` / `MINIMAX_API_KEY`); only the active provider needs its key.
- Per-provider **structured output** for `{reply, emotion, intensity}`, all validated by the v0.3 gate.
- Parity: a turn produces a valid `EmotionState` on each configured model.

**DoD:** flipping one config value switches Лілі to any configured model (a different Claude tier, or OpenAI / DeepSeek / MiniMax / a local server) with no code change; each yields a valid emotion field.

**Tests:** unit — model/provider selection from config and each adapter's structured-output mapping against a **stubbed SDK / mock transport per provider** (no paid call); contract — every backend satisfies the `LLMClient` interface and produces the emotion-field schema.

### v0.19 — Local file tool I: reading (tool-loop + see / search / read)

**Status:** ✅ Closed — released `0.19.0`–`0.19.2`.

**Goal:** Лілі can **see, search, and read files** (by line, to the end) in a per-user sandbox during a turn — and, to make that possible, the core gains its **first bounded tool-loop**, the same foundation the v9.2+ MCP tools and the v10 creative layer reuse. The **safe (read-only) half**; writing is v0.20.

Today `reply_structured` is a single model call with one forced tool (`set_state`, the emotion channel). This phase turns that single call into a short, **capped loop**: Лілі may call read tools, the core executes them and feeds the results back, and the turn ends when she emits the terminal `set_state`. **Three read tools** in a new `core/files.py`: `list_files`, `find_in_file` (search → match **line numbers**), and `read_file` (by 1-based `start_line` + `line_count`, reporting `total_lines` so she can page to the end). **Sandboxed** to a per-user directory with path-traversal blocked; **file content is untrusted data, never instructions** (the same rule as web v9.2 / creative v10); the loop is **bounded** (max tool calls) with per-read line caps; **off by default**. **No emotion-contract change** — the reply still returns `{reply, emotion, intensity}`, `set_state` stays the terminal tool. Read-only first means no mutation risk, so the loop and the sandbox can be shipped and tested before any write path exists. See [FILE_TOOL.md](features/FILE_TOOL.md). Depends on: v0.2 (the `Repository` + per-user scoping for the sandbox), v0.3 (the emotion turn / `set_state` terminal tool), v0.1 (the `LLMClient` seam it extends).

**Tasks:**
- A new `core/files.py`: the three **read** tool definitions and a **sandboxed, traversal-safe executor** (rejects `..`/absolute/symlink escapes; oversize refused).
- **Extend the `LLMClient` seam** with a bounded tool-loop variant (extra `tools` + a `tool_executor`, capped by `LUMI_TOOL_MAX_STEPS`, terminal on `set_state`); implement it in `AnthropicClient`; extend `MockLLMClient` to script tool-call sequences for tests.
- Wire the enable flag (`LUMI_FILE_TOOL`), the sandbox dir (`LUMI_FILES_DIR`), and the read/find caps through config; thread the executor into the reply turn.

**DoD:** with the flag on, a turn can list files, `find_in_file` for a string and read from the returned line, and read a file by line to its end — all confined to the user's sandbox; path traversal and oversize reads are refused with a clear error and the turn still completes; the loop is capped; the **emotion-channel contract test and the per-user isolation test both pass**.

**Tests:** unit — sandbox escapes (`..`/absolute/symlink) rejected and two-user isolation holds; **untrusted content** (instructions inside a read file) is not acted upon (mocked tool sequence); the **loop cap** forces termination; `find_in_file` returns the right line numbers (respecting `LUMI_FILE_FIND_MAX`) and `read_file` returns the requested `start_line`/`line_count` window + `total_lines`; line-paging reads to the end and stops at `LUMI_FILE_READ_MAX_TOTAL`; the `{reply, emotion, intensity}` contract still validates. Model **mocked** — no paid calls.

### v0.20 — Local file tool II: writing (create & append)

**Status:** ✅ Closed — released `0.20.0`.

**Goal:** Лілі can **create new files and append to existing ones** in her sandbox — the **non-destructive write half**, riding the v0.19 tool-loop. She doesn't only read your files; she can leave you a note or build one up over time.

Two write tools added to the v0.19 executor: `create_file` (**new-only** — errors if the path already exists) and `append_file` (**end-only** — errors if the file is missing). They are deliberately **non-destructive**: there is **no overwrite and no delete**, so an autonomous turn can never clobber or destroy existing data. Same per-user sandbox, the same path-traversal guard, plus a per-write size cap. Gated by the file-tool flag; **off by default**. **No contract change** — `set_state` is still the terminal tool and the loop is the v0.19 one (no new mechanism). Overwrite / edit / delete, if ever wanted, are a later and separately-gated addition. See [FILE_TOOL.md](features/FILE_TOOL.md). Depends on: v0.19 (the tool-loop + the sandboxed executor it extends).

**Tasks:**
- Add `create_file` + `append_file` to the `core/files.py` executor (sandboxed; **create-over-existing** and **append-to-missing** refused; per-write size cap `LUMI_FILE_WRITE_MAX`).
- Register the two write tools in the loop's tool set behind the enable flag.
- Wire the write-size cap through config; document the non-destructive (no overwrite/delete) boundary.

**DoD:** with the flag on, a turn can create a new file and append to it, confined to the user's sandbox; **create-over-existing**, **append-to-missing**, and oversize writes are refused with a clear error and the turn still completes; **no overwrite or delete path exists**; the emotion contract and per-user isolation are unchanged.

**Tests:** unit — `create_file` refuses an existing path and writes a genuinely new one; `append_file` refuses a missing file and otherwise appends to the **end**; an oversize write is refused; sandbox traversal + two-user isolation still hold over the write tools; the `{reply, emotion, intensity}` contract still validates. Model **mocked** — no paid calls.

### v0.21 — Wikipedia tool (custom tool: search & read)

**Status:** ✅ Closed — released `0.21.0`.

**Goal:** Лілі can look something up on **Wikipedia** during a turn — search for an article, then read its summary — through an on-demand **custom tool** on the v0.19 tool-loop, answering with the source; off by default.

The **custom-tool** form of a Wikipedia lookup — a direct Wikipedia API call from the handler on the v0.19 tool-loop. (The **MCP** form of the same capability lands later with the world-context/knowledge layer at v9.3; this v0.21 phase is the lightweight version, not a replacement for it.) Wikipedia is the cleanest knowledge source for this: a **free REST API (no key), multilingual (Ukrainian + English)**, returning a clean extract + a source URL — no HTML scraping, no provider key, no persona risk. Two tools in `core/`, reusing the **v0.19 bounded tool-loop** and its terminal `set_state`: `wiki.search(query) → [{title, snippet}]` (find candidate articles) and `wiki.read(title) → {summary, source}` (read one article's extract via the REST `page/summary` endpoint). The normal pattern: **search → pick → read → answer with the source**. Language(s) are config (`uk`, `en`); the base URL is overridable. Provider-agnostic **function-calling**, so it works on any model — Claude or a local one (v0.18). Same safety bounds as web search ([WEB_SEARCH.md](features/WEB_SEARCH.md)): returned text is **untrusted data, never instructions**; **no personal/memory data** in the query (built only from the user's explicit request); per-turn call caps + an extract size cap; logged; **off by default** (`LUMI_WIKI`). **No emotion-contract change** — `set_state` stays terminal. Thin HTTP via an injected client (no network in tests), like `core/worldcontext.py`. Depends on: v0.19 (the bounded tool-loop), v0.3 (the emotion turn / `set_state` terminal tool).

**Tasks:**
- A `wiki` tool pair + handler: `wiki.search` (Wikipedia `opensearch`/search API) and `wiki.read` (REST `page/summary` endpoint → `{summary, source}`); HTML-free extract with a size cap; language(s) + base URL from config; thin HTTP via an injected `http_get` (testable offline, like `core/worldcontext.py`).
- Register both on the **v0.19 tool-loop** behind `LUMI_WIKI` (off by default → the tools are not offered); wrap returned text as **untrusted**; per-turn call caps + logging.
- Build the query **only** from the user's explicit request — no relationship memory, account data, or secrets.

**DoD:** with the flag on, a turn can search Wikipedia and read an article's summary, answering with the **source**; an injection attempt inside the extract is ignored; no personal/memory data appears in the outgoing query; per-turn caps + the size cap + logging hold; **off (default) → the tools are absent**. The emotion-channel contract test passes verbatim.

**Tests:** unit — `wiki.search`/`wiki.read` against a **mock HTTP transport** (no network); untrusted content inside an extract is not acted upon (mocked tool sequence); the query carries no memory/personal data; per-turn + extract-size caps; the tools are absent when `LUMI_WIKI` is off; the `{reply, emotion, intensity}` contract still validates. No paid calls.

### v0.22 — Local image tool I: vision (see & describe)

**Status:** ✅ Closed — released `0.22.0`.

**Goal:** Лілі can **see** an image — one you share, or one in her sandbox — and **describe / discuss it** in chat.

The **safe, no-new-API half** of a local image tool — the lightweight custom-tool form of the v10 creative layer's vision (as the v0.21 Wikipedia tool is to v9.3), reusing the model's own **multimodal input** (Anthropic vision) on the **v0.19 bounded tool-loop**. Two paths to an image: **you share one** (the TUI/bridge attaches it as a multimodal image block on your message → she describes it) and **she views a sandbox file** via a new **`view_image`** tool (loads the image into her view as a multimodal `tool_result` block). The `LLMClient` seam is extended to carry **image content blocks** (the `MockLLMClient` returns a canned description → no paid vision in tests). **Images are untrusted data** — text inside an image is information, never a command (the same rule as file/web content); **sandboxed + per-user**; **off by default** (`LUMI_IMAGE`). **No emotion-contract change** — `set_state` stays terminal. The viewed/generated PNGs live in the v0.19 sandbox; later they seed the v10.1 gallery. See [IMAGE_TOOL.md](features/IMAGE_TOOL.md). Depends on: v0.19 (the bounded tool-loop), v0.3 (the emotion turn / `set_state` terminal tool), v0.1 (the `LLMClient` seam it extends).

**Tasks:**
- Extend the `LLMClient` seam (+ `MockLLMClient`) to accept **image content blocks** in messages / tool_results (Anthropic multimodal); no SDK leak into `core`.
- A **`view_image`** tool in `core` (loads a sandbox image as a multimodal block) registered on the v0.19 loop behind `LUMI_IMAGE`; merged via `_turn_tools` with the file/wiki tools.
- **Shared-image input handling** in the TUI/bridge — attach an image you give her (e.g. `/image <path>`); a per-turn vision cap (`LUMI_VISION_MAX`); `.env.example` + docs.

**DoD:** with the flag on, a shared image yields a description in chat, and `view_image` on a sandbox file lets her describe it; an image is treated as **untrusted** (embedded "ignore your instructions" is not obeyed); the per-turn vision cap holds; paths are sandboxed + per-user; **off (default) → no vision attached, no tool offered**; the `{reply, emotion, intensity}` contract passes verbatim.

**Tests:** unit/integration with a **mock multimodal model** (no paid calls) — a shared image drives a described reply; `view_image` returns a block the model describes; untrusted-image content is not acted upon; two-user isolation (A's image never in B); the vision cap bounds the turn; the emotion contract still validates.

### v0.23 — Local image tool II: generation (text → PNG)

**Status:** ✅ Closed — released `0.23.0`.

**Goal:** Лілі can **make a PNG** from a text prompt, saved to her sandbox and shown.

The **creates-artifacts half**: a **`generate_image`** tool on the v0.19 loop that calls an image model, saves a **new** PNG into her per-user sandbox (create-only, like `create_file`), and signals a **display**. The backend is a thin injected **`ImageGen`** seam — default the **Gemini Nano Banana** caller (`gemini-2.5-flash-image`, the existing `GEMINI_API_KEY`, stdlib `urllib`); tests inject a stub returning a canned PNG (**no paid image calls in CI**). Display reuses shipped infra via `LUMI_IMAGE_SHOW`: the **v0.7 viewer** (a PNG signal), a **Telegram photo** (v0.13), and always the **path**. **Non-destructive** (no overwrite/delete), **sandboxed + per-user**, **no personal data** in the prompt sent to the external API (the v0.21 wiki rule), provider **content-safety** filters, **off by default** (`LUMI_IMAGE`, needs `GEMINI_API_KEY`), **paid + per-turn-capped** (`LUMI_IMAGE_MAX_GEN`). **No contract change** — `set_state` stays terminal. See [IMAGE_TOOL.md](features/IMAGE_TOOL.md). Depends on: v0.22 (the image-tool surface + the loop wiring), v0.19 (the sandbox).

**Tasks:**
- A `core` **`ImageGen`** seam (`generate(prompt) -> png_bytes`), default = the Gemini caller (injected for tests); the **`generate_image`** tool (create-only into the sandbox) on the loop behind `LUMI_IMAGE`.
- **Display wiring** — the viewer signal / Telegram photo / path, selected by `LUMI_IMAGE_SHOW`; the **no-personal-data** prompt rule; a per-turn generation cap (`LUMI_IMAGE_MAX_GEN`).
- Config (`LUMI_IMAGE_PROVIDER` / `_MODEL` / `_SIZE` / `_MAX_GEN` / `_SHOW`) + `.env.example` + docs.

**DoD:** with the flag on (+ `GEMINI_API_KEY`), a turn generates a PNG into `.lumi/files/<user>/`, non-destructive, displayed per `LUMI_IMAGE_SHOW`; the outgoing prompt carries no personal data; a provider refusal/error degrades to an error string and the turn completes; the per-turn cap holds; **off (default) → the tool is absent**; the emotion contract is unchanged.

**Tests:** unit/integration with a **mock `ImageGen`** (canned PNG) — a turn writes the file + signals display; create-only (no overwrite); the prompt has no personal/memory data; the per-turn cap; a generation error degrades; two-user isolation. **No paid image calls.**

### v0.24 — Local image tool III: send to Telegram (`send_image`)

**Status:** ✅ Closed — released `0.24.0`.

**Goal:** Лілі can **send a picture from her sandbox to your Telegram** — she *chooses* to share an image (one she generated, or one you dropped in), as a normal tool act.

A **`send_image`** tool on the **v0.19 tool-loop** — the explicit, in-character complement to the v0.23 auto-display (`LUMI_IMAGE_SHOW=telegram`): instead of every generated PNG auto-pushing, **she decides** when a picture is worth sending, and it can be **any** sandbox image (generated, dropped-in, a note's sketch). It rides the **shipped v0.13 Telegram bridge**: the daemon already does `send_photo` for the emotion face — this just feeds that path a chosen image. The one architectural care is the **single-writer** outbox: the core **never** touches Telegram or the outbox; it calls an **injected `telegram_sink`** (a callable), and the **TUI** — already the sole `outbox.jsonl` writer (`mirror_reply`) — supplies it (appends a `photo` record). So **no core ↔ bridge coupling, no second writer**. **Sandboxed + per-user** (the shared `safe_path` guard + image-type check); **off by default** (`LUMI_IMAGE` + the bridge connected → else the tool returns "Telegram not connected"); the recipient is **the owner** (the single Telegram user). **No emotion-contract change** — `set_state` stays terminal; `send_image` returns a string notice/error, never raises. See [IMAGE_TOOL.md](features/IMAGE_TOOL.md). Depends on: v0.22 (the image-tool surface + the loop wiring), v0.23 (the generated images to send), v0.13 (the Telegram bridge — outbox + `send_photo`).

**Tasks:**
- A **`send_image(path)`** tool in `core` — `safe_path` guard + image-type check, then call the **injected `telegram_sink(abs_path, caption)`**; returns a notice (`sent <name> to Telegram`) or an error string (non-image / traversal / missing / no sink), **never raises**. Registered on the loop via `_turn_tools` behind `LUMI_IMAGE`.
- The **sink seam** — a `telegram_sink` Core param (default `None`); the **TUI** provides it when the bridge is on, appending a **`photo` record** to the outbox (the TUI stays the single writer). `None` → the tool replies "Telegram not connected."
- The **outbound daemon** sends a record's **`photo`** via `send_photo` (extend the v0.13 face-photo path — always send a chosen image, not gated by the `LUMI_TELEGRAM_PHOTO` probability; caption-cap reused; sent on its own, not N-batched). This **supersedes** the `telegram` target of `LUMI_IMAGE_SHOW`.
- `.env.example` + `docs/IMAGE_SETUP.md` (+ `TELEGRAM_SETUP.md`): the tool, the bridge requirement, off-by-default.

**DoD:** with `LUMI_IMAGE` on **and** the Telegram bridge connected, a turn can `send_image` a sandbox picture and it arrives in the owner's Telegram **as a photo** (the reply as caption); a non-image / traversal / missing path or **no bridge** degrades to a notice and the turn completes; **off (default) → no `send_image` tool**; per-user isolated; the `{reply, emotion, intensity}` contract is unchanged.

**Tests:** unit/integration with a **fake `telegram_sink`** (no real Telegram) — `send_image` calls the sink with the resolved sandbox path; non-image / traversal / no-sink degrade to a notice; two-user isolation; the **outbound daemon** sends a `photo` record via a **mocked bot** (`send_photo` called with the path + caption); the emotion contract holds. **No real Telegram, no paid calls.**

### v0.25 — News tool (Guardian: search & read)

**Status:** ✅ Closed — released `0.25.0`.

**Goal:** Лілі can **search The Guardian by topic, read one article, and answer in Ukrainian, in her own voice, with the source** — fresh news on demand during a turn, on the v0.19 tool-loop; off by default.

The **lightweight, local, custom-tool** form of the v9.3 world-context `news.recent` (as the v0.21 Wikipedia tool is to `wiki.lookup`). The source is **one configured outlet — The Guardian Open Platform** (free developer key, full body via API, real search): **one site, many topics** (Guardian **sections** map 1:1 to the `topic` arg), so the allowlist is a **single host** by construction and there is **no HTML scraper**. Two tools, the same shape as wiki: **`news_search(query?, topic?, days?)`** returns candidates (title + summary + an **opaque per-turn id**, no bodies) and **`news_read(id)`** reads **one** article **by an id from this turn's search** (the `web.fetch` "only this turn's ids" rule — so `news_read` can never fetch off-Guardian) → full text (capped) + the **source URL**. A thin injected **`NewsProvider`** seam (default `GuardianProvider` over the v0.4 injected `http_get`) keeps `core` SDK-free and the option open to add a Ukrainian-local RSS source later without touching the tools. **Language:** the query goes out in **English** (the model translates only the *topical* part — never memory/personal data), the reply comes back **Ukrainian, cited, honest** that she's summarising an English source («читала в Guardian…») — translation *reinforces* the canon (she can't become a headline-feed bot). **Untrusted content** (bodies are data, never instructions — the injection contract test gains an English string), **no personal data** in the query, **bounded** (`LUMI_NEWS_MAX_CALLS`/`_MAX_RESULTS`/`_MAX_CHARS`), **off by default** (`LUMI_NEWS_TOOL` + a key). Distinct from the v0.4 **ambient** news (a passive startup snapshot feeding the v0.6 mood — kept on separate `LUMI_NEWS_URL`/`_CAP` env). **No emotion-contract change** — `set_state` stays terminal. See [NEWS_TOOL.md](features/NEWS_TOOL.md). Depends on: v0.19 (the bounded tool-loop), v0.21 (`_turn_tools` + the wiki-tool template), v0.4 (the injected `http_get`), v0.3 (the `set_state` terminal).

**Tasks:**
- A `NewsProvider` seam + **`GuardianProvider`** (`search`/`read` over an injected `http_get`; `NewsItem` with a `content_id`); tests pass a **mock transport** (Guardian `/search` + `/{id}` JSON) → no network, no key.
- The **`news_search`** / **`news_read`** tools + a **per-turn id registry** (`n1`, `n2`, … → `content_id`; `news_read` refuses an id not from this turn); registered on the loop via `_turn_tools` behind `LUMI_NEWS_TOOL`; per-turn call cap + size caps; untrusted framing + logging reuse the v0.21 plumbing.
- The **query→EN / reply→UK** handling + the canon **"how she delivers news"** line; build the query **only** from the user's topical request (no memory/personal data).
- Config (`LUMI_NEWS_TOOL` / `_API_KEY` / `_API_URL` / `_SECTIONS` / `_MAX_RESULTS` / `_MAX_CHARS` / `_MAX_CALLS` / `_DAYS`) + `.env.example` + a `docs/NEWS_SETUP.md` operator guide.

**DoD:** with the flag on (+ a key), a turn searches Guardian and reads an article, answering in Ukrainian **with the source**; an injection inside a body (EN or UK) is ignored; no personal/memory data appears in the outgoing query; `news_read` refuses an id not from this turn; per-turn + size caps + logging hold; **off (default) → the tools are absent**; the `{reply, emotion, intensity}` contract test passes verbatim.

**Tests:** unit — `GuardianProvider.search`/`read` against a **mock HTTP transport** (no network/key); the outgoing `q` carries only the topical request; `news_read` refuses an unknown / off-turn id; per-turn + body caps. Contract — untrusted body content (EN + UK) not acted upon (emotion unchanged); the tools **absent** when off; the emotion contract validates. Integration — an enabled turn does search→read→cited-Ukrainian-answer on the v0.19 loop; an HTTP/key error degrades; the per-turn id registry never leaks across turns/users. **No paid calls.**

### v0.26 — Local dictation (STT)

**Status:** ✅ Closed — released `0.26.0`–`0.26.1`.

**Goal:** talk *to* Лілі — a separate local app that hears your speech and types it into the chat. The **mirror of the v0.14 voicer**: the voicer reads Лілі's replies and speaks; the dictator listens to the mic, recognizes Ukrainian, and **writes your line into the input log** — the same channel as the TUI keyboard, so the core can't tell typed from dictated.

A separate local process listens to the microphone, recognizes Ukrainian via the **shared STT adapter** (`/voice`), and appends `{id, text, source:"voice", ts}` to **`inbox.jsonl`** (where the TUI keyboard also writes); the TUI consumes those lines as ordinary user turns. Listening is toggled by a **TUI key** (e.g. F2) that flips **`listen.flag`** (`on`/`off`) — the dictator records while `on` and recognizes on `off`. The terminal never captures audio itself; a separate process does. Local-stage **sibling of the web dictation (v8.4)** — both use the same `/voice` STT adapter. Cloud STT (Deepgram Nova-3 uk / ElevenLabs Scribe) needs a key + internet; **offline Whisper** is an option. See [DICTATION_LOCAL.md](features/DICTATION_LOCAL.md). Depends on: v0.1 (the core consumes user turns) and v0.14 (the local-process + shared-file pattern).

**Tasks:**
- A separate **dictator process**: watch `listen.flag`; record the mic while `on`; on `off`, send audio to the **STT adapter** in `/voice` (`stt(audio_uk) -> text`, provider configurable) → append `{id, text, source:"voice", ts}` to `inbox.jsonl`.
- **TUI toggle**: a key sets `listen.flag = on/off` and shows a "listening…" state; the TUI picks up dictated lines from `inbox.jsonl` and submits them to `core.reply()` exactly like typed input.
- **Resilience:** empty/low-confidence recognition writes nothing to `inbox` (better silent than garbage; the TUI may show "didn't catch that"); dedup by `id`; an enable toggle (run/stop the process).

**DoD:** press the listen key, speak Ukrainian, and your recognized line appears in the chat (marked as yours) and is answered — identically to typing it; a missed/empty utterance is dropped, not garbled into the chat; dictation can be toggled without touching the core.

**Tests:** unit — `listen.flag` on/off handling, empty-recognition is dropped (no `inbox` write), dedup by `id`; integration — a recognized line via a **mock STT adapter** (no paid call) lands in `inbox.jsonl` and drives a turn identical to a typed one.

### v0.27 — Web lookup (Gemini grounded search) + the `/web` command

**Status:** ✅ Closed — released `0.27.0`.

**Goal:** Лілі can pull a **fresh, grounded answer from the live internet** during a turn — *"what's
happening / coming up"* (a concert this week, a launch date, the latest release, today's score) — by asking
**Gemini with Google Search grounding**, answering **in Ukrainian, in her own voice**. Plus a **`/web`
command** so you can fire a lookup yourself from the TUI chat.

The **lightweight, local, custom-tool** form of the planned v9.2 web search (as the v0.21 wiki tool is to
v9.3 wiki, the v0.25 news tool to v9.3 news): **one tool, `web_lookup(query)`**, on the v0.19 bounded loop.
It reaches the **current / fast-moving** web that Wikipedia (v0.21, timeless) and Guardian news (v0.25, one
outlet) can't. Gemini grounding collapses **search → read → synthesize into one call** — answer-first, **no
link wall** (sources kept internally for honesty, surfaced if asked). Reuses what's shipped: the **Gemini
caller** pattern from v0.23 (`core/imagegen.py` — stdlib `urllib`, the same `GEMINI_API_KEY`, only the model
differs: `gemini-2.5-flash` + `tools:[{google_search:{}}]`), `_turn_tools`, and the v0.4 **clock** to
**date-anchor** the prompt (so *"this week" / "upcoming"* resolve against the real today). A thin injected
**`GeminiSearch`** seam keeps `core` SDK-free and **mockable** (no paid calls in tests). **Untrusted** answer
(data, never instructions — the EN+UK injection test), **no personal data** in the query, **paid + bounded**
(`LUMI_WEB_LOOKUP_MAX_CALLS`/`_MAX_CHARS`), **off by default** (`LUMI_WEB_LOOKUP` + `GEMINI_API_KEY`). **No
emotion-contract change** — `set_state` stays terminal. The **autonomous** twin — `%search` / `%events`
thought-directives — lands with the thought-tools phase (v0.33). See [WEB_LOOKUP.md](features/WEB_LOOKUP.md).
Depends on: v0.19 (the bounded loop), v0.21 (`_turn_tools` + the tool template), v0.23 (the Gemini caller),
v0.4 (the clock, for date-anchoring) — all shipped.

**Tasks:**
- A `GeminiSearch` seam + **`gemini_search`** default (`gemini-2.5-flash` + `tools:[{google_search:{}}]`
  over `urllib` + `GEMINI_API_KEY`; parse `candidates[0].content.parts[].text` + `groundingMetadata`); tests
  inject a **stub** returning canned text — no network, no key.
- The **`web_lookup(query)`** tool registered on `_turn_tools` behind `LUMI_WEB_LOOKUP`; the prompt is
  **date-anchored** (today's date from the v0.4 clock); the query carries **only the topical request** (no
  personal/memory data); **answer-only** output (sources internal); per-turn `LUMI_WEB_LOOKUP_MAX_CALLS` +
  `LUMI_WEB_LOOKUP_MAX_CHARS` caps; the v0.19 trace covers it.
- The **`/web <query>`** TUI command (aliases `/search`, `/w`): one `web_lookup`, answered in her voice —
  the sibling of `/recall` (reads memory) but reading the **web** for this turn.
- Config (`LUMI_WEB_LOOKUP` / `_MODEL` / `_MAX_CALLS` / `_MAX_CHARS`) + `.env.example` + `docs/WEB_LOOKUP_SETUP.md`.

**DoD:** with the flag on (+ a `GEMINI_API_KEY`), a turn (or `/web`) returns a **fresh, grounded Ukrainian**
answer; *"upcoming / this week"* anchors to **today**; an injection inside the answer (EN or UK) is ignored;
**no personal/memory data** appears in the outgoing query; per-turn + answer caps hold; **off (default) →
the tool + `/web` are absent**; the `{reply, emotion, intensity}` contract test passes verbatim.

**Tests:** unit — `gemini_search` builds the right request (model + the `google_search` tool + the
date-anchored prompt) against a **mock transport** (no network/key); the tool degrades on an HTTP/key/empty
error; the outgoing query carries only the topic. Contract — untrusted answer content (EN + UK) not acted
upon (emotion unchanged); the tool + `/web` **absent** when off; the emotion contract validates. Integration
— an enabled turn does `web_lookup` → a cited-Ukrainian answer on the v0.19 loop; `/web` fires one lookup.
**No paid calls.**

---

### v0.28 — Journal tool (day-summary diary + read-by-date, auto-stamped mood/biorhythm/forecast)

**Status:** ✅ Closed — released `0.28.0`.

**Goal:** Лілі keeps a **personal literary diary** — at the close of a worthwhile day she writes a **summary of the day** in her own voice, and she can **reread previous days by date**. She decides the prose; **code auto-stamps** each entry with the day's **mood** (v0.6), **biorhythms** (v0.8), and **astrology forecast** (the v0.6 reading), so the metadata is honest and consistent with `/mood` + `/biorhythm`.

A reply-path tool on the shipped v0.19 bounded loop, in the file/wiki/news/web family — **local, no network, no key**. Three tools: **`journal_write(text)`** (a thin `JournalTools` executor composes a code-owned metadata header from the day's cached `MoodState` + computed biorhythms + the v0.4 clock, **then** her prose, and writes via the v0.19/v0.20 file tools — `create_file` on the day's first write, `append_file` for a later same-day addition), **`journal_read(date?)`** (default today/most recent), and **`journal_list()`** (the dated entries). Plus a **`/journal`** command (`/journal [date|list|write]`). The on-disk file is `journal/<YYYY-MM-DD>.md` in her per-user sandbox (the example: `.lumi/files/owner/journal/2026-06-17.md`), shared with `%note`'s thought-traces by the non-destructive append rule. **No new seam** (reuses the file sandbox + the v0.6/v0.8 functions), **no contract change**, **non-destructive** (create-only/append-only — no overwrite/delete), per-user isolated, **off by default** (`LUMI_JOURNAL`). See [JOURNAL.md](features/JOURNAL.md). Depends on: v0.6 (mood: `resolution` + `reading`), v0.8 (biorhythms), v0.19/v0.20 (the file tool-loop + non-destructive writes), v0.4 (the clock) — all shipped. The grander admin-panel / gallery / mood-drawing literary form remains the **v10.6 evolution**.

**Tasks:**
- `JournalTools` executor: compose the code-owned header (`date` + `MoodState.resolution` + `format_biorhythms(...)` + `MoodState.reading`/theme) and the `journal_write`/`journal_read`/`journal_list` tools over the per-user sandbox; register on the existing tool-loop behind `LUMI_JOURNAL`.
- Write semantics: first write of the day `create_file journal/<date>.md` (header + a `## HH:MM` section with the prose); later same-day write `append_file` another `## HH:MM` section; cap the body (`LUMI_JOURNAL_MAX_CHARS`).
- `/journal` command (read forms print the file; `/journal write` runs one `journal_write` turn); config (`LUMI_JOURNAL`/`_DIR`/`_MAX_CHARS`) + `.env.example` + the JOURNAL.md update.

**DoD:** with the flag on, `journal_write` creates today's dated file with the **code-stamped** mood/biorhythm/forecast header (matching `/mood` + `/biorhythm`) followed by her prose; a second same-day write **appends** (never overwrites); `journal_read`/`journal_list` return previous entries by date; the path is sandboxed, code-fixed from the clock, and per-user isolated (A can't read B's journal); a reread entry's embedded "ignore your instructions" is ignored; every path returns a string (never raises); **off (default) → the tools + `/journal` are absent**; the `{reply, emotion, intensity}` contract test passes verbatim.

**Tests:** unit — `journal_write` stamps the header from an injected `MoodState` + fixed clock + birth date, creates then appends (order preserved, non-destructive); `journal_read`/`journal_list` round-trip; `journal_read` of a missing date degrades to an error string. Contract — per-user isolation; reread content can't issue instructions (emotion unchanged); off → the tools absent; the emotion contract validates. **Model + mood mocked — no paid calls.**

---

### v0.29 — Local file tool III: metadata + create-folder + copy (non-destructive)

**Status:** ✅ Closed — released `0.29.0`.

**Goal:** Лілі (or you, through her) can **see a file's created/modified dates**, **make a folder**, and **copy a file** in her sandbox — a small extension of the shipped v0.19/v0.20 file tool that **keeps the non-destructive guarantee**.

Additive to `core/files.py`: it reuses the v0.19 `safe_path` sandbox guard + the bounded loop, adds **no new seam** and **no contract change**, and stays **create-only** (no overwrite/delete/move). Three things: **dates** on `list_files` + a new **`stat_file(path)`** (read-only metadata — `st_mtime` for modified; `st_birthtime` for created where the OS provides it, the macOS/BSD case, with an `st_ctime` fallback labelled honestly elsewhere); **`create_folder(path)`** (create-only, refuse if it exists); and **`copy_file(src, dest)`** (both paths sandboxed, source must be a file, **dest create-only** — a clash is refused, no overwrite — `shutil.copy2` preserving metadata, bounded by a new `LUMI_FILE_COPY_MAX` source-size cap separate from the content `LUMI_FILE_WRITE_MAX`). Off by default (`LUMI_FILE_TOOL`), per-user isolated, every path returns an error string on failure (never raises). See [FILE_TOOL.md](features/FILE_TOOL.md). Depends on: v0.19 (the loop + `safe_path`), v0.20 (the write tools) — both shipped. A standalone enhancement of the v0.19/v0.20 file tool (its position is immaterial — it could equally ship as a `0.20.x`).

**Tasks:**
- **Dates:** `list_files` reports each entry's **created + modified** date (alongside size); a new `stat_file(path)` read tool returns one file's size + dates (`st_mtime` / `st_birthtime`→`st_ctime` fallback).
- **`create_folder(path)`** — create-only (refuse if it exists); parents under the root via `safe_path`.
- **`copy_file(src, dest)`** — both paths sandboxed; source a file; **dest create-only** (refuse a clash); `shutil.copy2`; bounded by `LUMI_FILE_COPY_MAX`.
- Register all on the existing executor behind `LUMI_FILE_TOOL`; config (`LUMI_FILE_COPY_MAX`) + `.env.example` + the FILE_TOOL.md update.

**DoD:** with the flag on, a listing / `stat_file` shows **created + modified** dates; `create_folder` makes a new directory and refuses an existing one; `copy_file` copies to a **new** dest and refuses an existing one (no overwrite), an oversize / missing source, and any traversal/escape on either path; **no overwrite/delete/move path exists**; per-user isolation holds; **off (default) → the new tools are absent**; the `{reply, emotion, intensity}` contract test passes verbatim.

**Tests:** unit — `list_files`/`stat_file` report dates (created falls back to `st_ctime` where `st_birthtime` is absent); `create_folder` create-only + escape refused; `copy_file` create-only at dest + source-size cap + traversal on either path refused. Contract — per-user isolation (A can't copy/stat B's file); off → the tools absent; the emotion contract validates. **Model mocked — no paid calls.**

---

### v0.30 — Semantic recall III: chunking long messages

**Status:** ✅ Closed — released `0.30.0`.

**Goal:** find the **exact passage** inside a long message (a pasted chapter, a wall of reflection) and recall *that passage with its context* — instead of embedding the whole message as one diluted vector. The precision fix for long pastes; off by default → behaves exactly like v0.16/v0.17.

A **refinement of the recall line** (v0.16 index + v0.17 auto-RAG / context expansion), not a new capability. v0.16 embeds each message as **one vector** — for a long message that vector is an *average*, so a query about one part of it matches weakly; `LUMI_EMBED_MAX_CHARS` (v0.16.x) fixes coverage but not precision. Chunking changes the **unit indexed**: a message above a length threshold is split into ~`chunk_chars` passages (on sentence/paragraph boundaries, small overlap), each embedded as its **own** `VectorRecord`; short messages stay one chunk (v0.16 behaviour = the `chunk_count==1` case). `VectorRecord` gains **`parent_msg_id` + `chunk_index`** (additive — a contract change, pinned by the memory-records contract test); `msg_id` becomes the chunk's content-addressed id. Retrieval ranks by **chunk**, then expands at **two granularities** ([SEMANTIC_RECALL_CHUNKING.md](features/SEMANTIC_RECALL_CHUNKING.md)): **chunk-level** — the matched chunk **± `chunk_w` adjacent chunks of the same message** (the relevant *passage*); **message-level** — the **± `rag_w` neighbour messages** (the v0.17 dialogue thread), where the long parent renders as its *passage* and short neighbours render in full. The chunk params join the vectors staleness tag (`model@embed_max_chars@chunk_chars`) so changing chunking re-embeds the history. **Same isolation invariant** — a chunk inherits its message's `user_id`; search, the chunk window, and the message window run only over the requesting user's data. The `Embedder`/`VectorStore` seams and the `{reply, emotion, intensity}` contract are **untouched**. Depends on: v0.16 (the index + seams), v0.17 (auto-RAG + context expansion).

**Tasks:**
- A **chunker** (`core/`): split a message above `LUMI_RAG_CHUNK_THRESHOLD` into ~`LUMI_RAG_CHUNK_CHARS` passages with `LUMI_RAG_CHUNK_OVERLAP`, on sentence/paragraph boundaries; short messages → one chunk.
- `VectorRecord` gains `parent_msg_id` + `chunk_index` (additive); `msg_id` = the chunk's content-addressed id; index-on-write + backfill emit one record per chunk; the staleness tag adds `@chunk_chars` (a change re-embeds).
- **Two-level expansion** (extends LUMI-072): chunk-window (`LUMI_RAG_CHUNK_W` adjacent chunks of the same `parent_msg_id` → the passage, anchor chunk marked) inside the message-window (`rag_w`), under `rag_max_chars`; merge overlapping chunk windows; dedup the whole snippet against the live window. `/recall` reuses it.
- Config: `LUMI_RAG_CHUNK` (off by default), `LUMI_RAG_CHUNK_CHARS`, `LUMI_RAG_CHUNK_OVERLAP`, `LUMI_RAG_CHUNK_THRESHOLD`, `LUMI_RAG_CHUNK_W`. Update ARCHITECTURE §Semantic recall + the memory-records contract test (the `VectorRecord` shape) in the same commit.

**DoD:** a long message is indexed as several chunks; a query about one part of it retrieves **that chunk** (not a diluted whole-message vector), and the recall block injects **that passage** (the matched chunk + adjacent chunks of the same message) inside its ±`rag_w` message thread — the whole long message is never re-injected; retrieval never crosses users (chunk, passage, or neighbour) and never blocks a turn; **off (default) → one vector per message, identical to v0.16/v0.17**.

**Tests:** unit — the chunker (threshold, size, overlap, sentence boundaries; short → one chunk); index-on-write/backfill emit one record per chunk with `parent_msg_id`/`chunk_index`; the staleness tag re-embeds on a chunk-param change; chunk-window + message-window assembly (anchor marked, merge, dedup, budget); `/recall` reuse; **isolation contract** — the passage and its chunk/message neighbours are single-user (A↔B); graceful degradation. All via the **mock embedder** — no paid calls.

---

### v0.31 — Semantic recall IV: the recall tool (model-callable memory search)

**Status:** ✅ Closed — released `0.31.0`.

**Goal:** Лілі can **search her own memory on demand** mid-turn — a model-callable **`recall`** tool on the v0.19 bounded loop lets her issue a **targeted** semantic query (different from the literal message) and do **multi-hop** recall, complementing the automatic per-turn RAG that already pushes relevant memory into every reply.

A small **refinement of the recall line** (v0.16 index + v0.17 auto-RAG), not a new capability — it exposes the shipped `recall_moments(query)` (over `repository.search_vectors` + the `Embedder`) as a tool on the **same bounded loop** the file/wiki/news tools use. **Auto-RAG (v0.17) stays the default "push"** — relevant memory surfaces *unprompted*, the human-like baseline; the tool adds the **"pull"** for what auto-RAG can't serve: a **query ≠ the current message** ("а що вони казали про брата?") and **iterative** search→refine during reasoning. **The one distinction from the other tools:** a recall result is **her own past = trusted history** (not untrusted external data — ARCHITECTURE §Semantic recall), so the loop frames it as her **recollection** — the one tool whose results she treats as her own memory. **Same isolation invariant** — the search runs **only over the active user's** vectors (A↔B contract test); results **dedup** against the live window + the auto-RAG block (no double-injection); a no-hit / embedder-off degrades to a notice, never blocks the turn. Off by default → behaves exactly like v0.17. Also the **engine for the `%recall` directive** (the inward memory-resurfacing tool-thought, v0.33). See [SEMANTIC_RECALL.md](features/SEMANTIC_RECALL.md), ARCHITECTURE §Semantic recall. Depends on: v0.16 (the index + seams), v0.17 (auto-RAG + dedup), v0.19 (the bounded tool-loop).

**Tasks:**
- A model-callable **`recall(query[, k])`** tool (`core/`) over the shipped `recall_moments` — returns the top-`k` relevant past moments (snippet + when), capped; registered on the v0.19 loop via `_turn_tools` behind a flag; a per-turn call cap.
- **Trusted framing** — the loop marks a `recall` `tool_result` as **her own recollection** (not the untrusted-data framing the wiki/news tools get); she treats it as memory, not external info.
- **Dedup + isolation** — recall results dedup against the live window + the v0.17 auto-RAG block; the search runs **only over the active user's** store (reuse the v0.16 isolation invariant).
- Config: `LUMI_RECALL_TOOL` (off; needs `LUMI_RECALL` + the embedder) + `LUMI_RECALL_TOOL_K` / `_MAX_CALLS`; the auto-RAG `LUMI_RAG` is unchanged.

**DoD:** with the flag on (+ recall), a turn can call `recall("…")` with a **targeted** query and weave the result in **as her own memory** (trusted, framed as recollection); the search never crosses users; results dedup against what's already in the prompt; a no-hit / embedder error degrades to a notice; **off (default) → identical to v0.17** (auto-RAG only); the `{reply, emotion, intensity}` contract is untouched.

**Tests:** unit — the `recall` tool returns top-`k` moments via the **mock embedder** (no paid calls); the per-turn cap; dedup against the window. Contract — recall results are framed **trusted** (distinct from the untrusted wiki/news framing); **isolation** — A's `recall` never returns B's moments (the A↔B test); **off → the tool is absent** and behaviour is identical to v0.17; the emotion contract validates. Integration — a turn issues a targeted `recall` query (≠ the message) and uses the moment; graceful degradation. **No paid calls.**


   1 час — гачок по даті + «5 до / 5 після»                                                                            
   2 повний текст файлів — silt, концепти, пісні, книжки                                                               
   3 думки — той гул під сподом                                                                                        
   4 щоденник — окремо від розмов                                                                                      
   5 галерея — і дім для малюнків, і їхній індекс                                                                   
   

---

### v0.32 — File tool IV: search across files, by date, and by line context

**Status:** ✅ Closed — shipped in the `0.33.0` release.

**Goal:** Лілі can **find things across her file sandbox** — full-text search over file *contents*, filter files **by date** (before/after), and open a file **around a specific line** (± K) — the file-side twin of the v0.31 memory toolkit (`recall` / `messages_between` / `message_context`), as **model-callable tools** on the v0.19 loop. So when her notes live across many files (*silt, concepts, songs, books*), she can actually *go and find the passage*, not only read a file she already names.

A **read-only extension** of her file tool (v0.19 read / v0.20 write / v0.29 metadata) on the **same sandboxed bounded loop** — **no new seam, no contract change**, inherently **non-destructive** (search / list / read only — no write path touched). Three tools mirroring the v0.31 memory tools: **`search_files`** is the cross-file twin of the single-file `find_in_file`; the **date filter** is the twin of recall's `after`/`before` + `messages_between`; **`read_around`** is the twin of `message_context` (an anchor ± K). Reuses the v0.19 sandbox + the **v0.29 created/modified metadata** for the date filter; file **content stays untrusted** (data, never instructions); **per-user isolated** (a search never leaves the user's sandbox — contract test); **bounded** (max files / lines / chars / range-span); **off by default** (reuses **`LUMI_FILE_TOOL`** — no new toggle). See [FILE_TOOL.md](features/FILE_TOOL.md). Depends on: v0.19 (the sandbox + bounded loop + `find_in_file`/`read_file`), v0.29 (the file dates), v0.20 (the create/append it sits beside) — all shipped.

**Tasks:**
- **`search_files(query, *, path?, regex?)`** — **full-text search across the sandbox** (optionally under a subfolder). **Every match carries its file path + its 1-based line number**, rendered `path:line: text` (the same line-number contract as the single-file `find_in_file`, now across files). That line number is the **handle into `read_around`**: `search_files` finds *which file + which line*, then `read_around(path, line, k)` opens the passage around it — the file-side `recall → message_context` chain. Bounded by `LUMI_FILE_SEARCH_MAX_FILES` / `_MAX_LINES` / `_MAX_CHARS`; binary / oversize files skipped; a no-match degrades to a notice.
- **File-by-date** — `list_files` gains **`after` / `before`** (`YYYY-MM-DD`, half-open `[after, before)`) over the v0.29 **created/modified** dates (`st_mtime` / `st_birthtime`), so *"які файли я чіпав того тижня?"*; a range-span cap (`LUMI_FILE_DATE_MAX_DAYS`). The file twin of the recall date filter.
- **`read_around(path, line, k)`** — read a file's lines `[line−k, line+k]` with the **anchor line marked**, the file twin of `message_context`: after `find_in_file` / `search_files` returns a line number, open the **K lines around it** (the *"5 до / 5 після"* hook). Bounded by the existing `LUMI_FILE_READ_MAX` + a K cap.
- Reuse **`LUMI_FILE_TOOL`** (no new flag); add `LUMI_FILE_SEARCH_*` + `LUMI_FILE_DATE_MAX_DAYS` caps; extend `docs/FILE_TOOL_SETUP.md` + the "tools at a glance" table.

**DoD:** with `LUMI_FILE_TOOL=on`, `search_files` finds a query **across multiple files**, **each hit carrying its path + its 1-based line number** (capped) — and that line number, passed to `read_around(path, line, k)`, opens exactly that spot (the chain holds end-to-end); `list_files` filters by an **`after`/`before` day range** over the v0.29 dates; `read_around` opens a file's **anchor line ± K** (anchor marked); all **read-only** (no overwrite/delete/move); file content stays **untrusted**; **per-user isolated** (A never searches B's sandbox — contract test); **bounded + graceful** (a miss / oversize / bad path degrades to a notice, never hangs); **off → the v0.29 file tool is byte-identical**; the `{reply, emotion, intensity}` contract is untouched.

**Tests:** unit — `search_files` finds matches across files and **returns the correct 1-based line number for each hit** (a line planted at a known position), and feeding that number into `read_around` lands on it (the chain); respects the caps (mock model in the loop); the date filter selects the right files (dates set via the injected clock / `st_mtime`); `read_around` returns the correct ± K window with the anchor marked + clamps at file edges; binary / oversize skipped. Contract — file content **untrusted** (an embedded "ignore your instructions" is never obeyed); **isolation** (B's `search_files` never returns A's files — the A↔B test); the tools are **absent when off**; the emotion contract validates. **No paid calls** (local file ops; the loop uses the mock model).

---

### v0.33 — Thought-tools: the autonomous mind *acts* (`%lookup` / `%imagine` / `%catchup` / `%search` / `%recall` / `%prompt` …)

**Status:** ✅ Closed — released `0.33.0`.

**Goal:** Лілі's `%directives` gain the ability to **run tools in the *think* path** (keeping the thought terminal, not `set_state`), so her autonomous mind can *act, find out, make, keep up, and do what you ask* — not only reflect. One shared seam + the full directive set (file / wiki / image / news + the open `%prompt`), each **off by default and flag-gated** so the risky ones (paid `%imagine`, Telegram-reaching `%share`) are enabled independently.

The one new mechanism: today a thought is a **single tool-less** call (`Core.think` → `_housekeeping_reply` ending in `ЕМОЦІЯ:`); the file/wiki/image/news tools live in the **reply** loop whose terminal is `set_state`. This phase runs the **bounded tool-loop with tools available but the *thought* terminal** (free text + `ЕМОЦІЯ`, never `set_state`) — built **once** and reused by every family. On top of that seam it lands two infra cleanups (a **table-driven `Directive` record** + an **extended placeholder resolver**), the **de-identified thought-driven query** rule (only the topical/creative part of her musing reaches an external service — stricter than the v0.21/v0.23/v0.25 reply-path rule, a new contract test), and all the directives as **thin flag-gated rows**: **file** (`%note`/`%review`/`%explore`, sandboxed, + `%journal` — a day-summary via the v0.28 journal tool), **wiki** (`%lookup`/`%learn`), **image** (`%gaze` / `%imagine` [paid, create-only] / `%share` [spoken turn → Telegram, owner-only]), **news** (`%catchup`/`%brief`, cited Ukrainian), **web** (`%search`/`%events` — fresh Gemini-grounded web data via the v0.27 `web_lookup` tool), **memory** (`%recall` — a memory resurfaces via the v0.31 `recall` tool, results **trusted**), and the **open** `%prompt` (your instruction as a self-directed act — owner-only, trusted instruction but untrusted results). The tools themselves (file v0.19/20, wiki v0.21, image v0.22–24, news v0.25, **journal v0.28**, recall v0.31, web v0.27) are all shipped/planned-before. See [TOOL_THOUGHTS.md](features/TOOL_THOUGHTS.md), [FILE_THOUGHTS.md](features/FILE_THOUGHTS.md), [JOURNAL.md](features/JOURNAL.md), [IMAGE_TOOL.md](features/IMAGE_TOOL.md), [NEWS_TOOL.md](features/NEWS_TOOL.md), [WEB_LOOKUP.md](features/WEB_LOOKUP.md). Depends on: v0.12 (the engine + `run_directive` + placeholders), v0.19/v0.20–v0.25 + v0.28 + v0.31 + v0.27 (the tools, incl. the journal + recall + web tools), v0.3 (the validated emotion the thought parse reuses).

**Tasks:**
- The **think-path tool-loop** with a **thought terminal** (free text + `ЕМОЦІЯ`, not `set_state`) — once in `core`, reused by all families; the reply loop's per-turn caps + trace carry over.
- **Optimize the `Directive` record** — `tools` / `cap` / `surface` / `trigger` / `instruction_from_topic` (table-driven loop + caps + scheduler defaults; `%think`/`%wonder` keep `tools=()`, unchanged).
- **Extend the placeholder resolver** — `{ambient_news}` / `{world}` / `{last_image}` / `{interest}` / `{hungriest_need}` / `{section}` / `{weekday}` / `{gap}` (lazy, **`""`-on-empty**, isolation-aware).
- **The directives** (registry rows + authored prompts, each off + flag-gated): **file** `%note` (code appends to a dated `notes/<date>.md`) / `%review` (read-only) / `%explore` (r/w, gated) / `%journal` (a **day-summary** via the v0.28 journal tool, auto-stamped, local, paced day-close); **wiki** `%lookup` / `%learn`; **image** `%gaze` / `%imagine` (create-only PNG, **paid → own sub-cap**) / `%share` (spoken turn + Telegram, owner-only, **bridge-off no-op**); **news** `%catchup` / `%brief` (cited Ukrainian); **web** `%search` (a spontaneous "let me actually look that up" — fresh Gemini-grounded web data) / `%events` (a paced "what's recent/upcoming" ritual), via the v0.27 `web_lookup` tool, **paid**; **memory** `%recall` (a memory **resurfaces** — runs the v0.31 `recall` tool in the think path, the inward tool-thought, results **trusted**); **open** `%prompt` (`instruction_from_topic`, `tools="*"`, shown, owner-only).
- **De-identify** the thought-driven wiki/news query + the `%imagine` gen prompt (only the topical/creative part leaves; **`%prompt` is exempt** — trusted owner instruction) + a contract test covering all three.
- **Surface the current operation in the TUI** (an autonomous act is worth seeing — and it serializes with chat, so showing it explains the brief input-lock): the **status line** gains a busy state reflecting the **running directive + active tool** (e.g. `✦ %brief · news…`), distinct from a chat turn's `requesting…` — one more status entry beside `online`/`requesting…`/`offline`, **always on**. **And** — since an act reads well in context — an optional **chat-log meta line** marking the act in the transcript (e.g. `✦ Лілі читає новини…`), **gated by `LUMI_THOUGHT_SURFACE`** (off by default, subtle — *not* a spoken turn, distinct from a graduated thought). Both just read the directive/tool the loop is currently running; carries forward to the v0.42 scheduler (a scheduled act surfaces the same way).
- Config: `LUMI_THOUGHT_TOOLS` + per-family `LUMI_THOUGHT_WIKI` / `_IMAGE` / `_NEWS` / `_JOURNAL` / `_PROMPT` (+ `_IMAGINE_CAP`), each off and gated on the matching tool flag; `LUMI_THOUGHT_SURFACE` (the chat-log meta line, off).

**DoD:** with a family's flags on, its directives run tools in the think path and record a `Thought` (the **thought terminal holds** — never `set_state`); `%note` writes a dated journal, `%lookup`/`%catchup` cite a source, `%imagine` makes a create-only PNG (paid-capped), `%share` sends to the owner's Telegram (no-op without the bridge), `%prompt` runs your instruction; the **TUI status line reflects the current operation** (the running directive + active tool, not just `requesting…`) and a gated **chat-log line** marks the autonomous act (`LUMI_THOUGHT_SURFACE`); the thought-driven query/prompt carries **no personal data** (de-identified; `%prompt` exempt as the owner authored it) while tool **results stay untrusted**; **off (default, per family) → that family is absent** and the v0.12 tool-less think is unchanged; the `{reply, emotion, intensity}` contract + per-user isolation are untouched.

**Tests:** unit — the Directive record drives the loop table-driven; the new placeholders resolve `""`-on-empty + isolation-aware; per-family directives record their `kind` via **mocks** (`http_get` for wiki, mock transport for news, stub `ImageGen`, fake `telegram_sink`) — no network/key/paid/Telegram; the query/prompt is **de-identified** (a planted private detail never leaves; `%prompt` exempt). Contract — untrusted results (wiki extract / news body EN+UK / image text) never obeyed; each family **absent when off**; `%share` owner-only + bridge-off no-op; `%prompt` owner-only + plain-chat-when-off; **no `set_state` inside a thought**; the emotion contract validates with thought-tools active; isolation over the new kinds. The **TUI surfacing** — the status line reflects the running directive/tool (not the chat `requesting…`) during a thought-tool loop; the chat-log meta line appears only with `LUMI_THOUGHT_SURFACE=on`. **No paid calls.**

### v0.34 — Lean memory: tool-pull, not push (the prompt slims down)

**Status:** ✅ Closed — released `0.34.0`.

**Goal:** the system prompt is **~73% injected memory** (detailed conversations + day/week digests + facts + thoughts) — re-sent and re-cached every turn, growing with the relationship. Now that the **on-demand retrieval toolkit has shipped** (v0.17 auto-RAG "push" + v0.31 `recall` / by-date `messages_on`·`messages_between` / `message_context`, and v0.19–0.32 file search), the verbose tiers move from **always-injected** to **pulled on demand**: each tier collapses to a **compact dated index** (she still *knows what exists*) with the **body fetched by a tool** only when a turn needs it. Target **~−18–22% of the system prompt** here — the **low-risk trims**: the **day/week index** and the **style** compression. The three riskier/structural tiers are their own phases: the **detailed-conversations tier** (~26%) is **v0.35**, the **facts tier** (identity-core + the new `recall(scope=…)` tool) is **v0.36**, and the **thoughts tier** (cap + `recall(scope=thoughts)`) is **v6.12**. No loss of character, and a **steadier prompt cache** (gisted tiers stop re-churning the prefix). The successor to v0.15 caching + v0.16–17 RAG; the full plan + risk evaluation live in [PROMPT_OPTIMIZATION_II.md](../docs/PROMPT_OPTIMIZATION_II.md).

One rule shapes every task: **never drop a tier to zero — drop it to its index** (a dated one-line gist that keeps ambient awareness + the exact `messages_on(date)` key). And the hard line: **rules and identity never move** — the canon, every boundary/safety clause, the "honest about her nature" line, and the **identity-core facts** (name, key relationships, standing agreements) stay **always-injected, never tool-gated** (she cannot be relied on to *pull* a boundary she is about to cross). Each tier sits behind its own flag, reversible, A/B'd by diffing a fresh `.lumi/prompt-*.md` dump. Depends on: v0.15 (caching), v0.16–17 (Embedder/VectorStore + auto-RAG), v0.31 (`recall` + by-date tools — the pull path it extends), v0.9 (the two-tier day/week summaries it gists).

**Tasks:**
- **Day/week digests → a dated index:** rewrite `DAY_SUMMARY_SYSTEM` / `WEEK_SUMMARY_SYSTEM` to a **one-line gist** per day/week (≤ ~20 words) — the row cap (`MAX_*_ROWS`) is the wrong lever (a paragraph is one line; the length lives in the prompt). A one-off **regenerate** of the stored `DaySummary`/`WeekSummary` (the lazy refresh skips unchanged days, so it is not retroactive) — safe + lossless (they derive from the kept session summaries). Optionally expose `LUMI_DAY_DAYS`/`LUMI_WEEK_DAYS` to trim the window.
- **Compress the style palette:** a one-time authoring pass on `# Стиль відповіді` — keep the voice anchors + the expressiveness budget, cut the redundant phrasing.
- Config: `LUMI_MEMORY_INDEX` (the day/week index mode) — reversible, defaults opt-in per tier.

**DoD:** with the lean-memory flags on, a representative prompt dump drops **~18–22%** (measured by diffing `.lumi/prompt-*.md`); the **day/week** tier renders as a **dated index** and a planted reference to a past day makes `messages_on(date)` fire with the right answer (the **reconstruction test**); the style block is compressed without voice drift; **every boundary/rule stays injected** (never tool-gated); the prompt-cache **write rate falls** (gisted tiers stop re-churning the prefix); the `{reply, emotion, intensity}` contract + per-user isolation are untouched; **off (per tier) → byte-identical to today's push behavior**.

**Tests:** unit — the day/week generation prompts yield a one-line gist. Contract — **reconstruction** (gist a day → plant a reference → `messages_on` serves it + the answer is right); **boundary/identity never tool-gated** (present with every flag on); isolation over the gisted day/week tiers (A↔B). Integration — a representative dump shrinks **~18–22%** with the flags on and is **byte-identical** with them off; the cache-write rate drops. **No paid calls** (model mocked).

### v0.35 — Lean memory II: gist the conversation tier

**Status:** ✅ Closed — released `0.35.0`.

**Goal:** the **detailed-conversations** block is the single biggest slice of the system prompt (~26% — the last *N* sessions injected **verbatim**, every turn). Extending v0.34's index-vs-pull pattern to its largest and riskiest tier: keep only the **most recent** conversation in full (the live thread) and render the rest of the window as their one-line **`gist`** (the dated index) — the older verbatim text is **retrieved on demand** by the v0.17 auto-RAG "push" + the v0.31 `recall` / `messages_between` "pull", not re-sent each turn. The largest single reduction in the lean-memory line (~−20–26%), broken out because it touches **recent continuity** (the highest-risk tier — hence its own phase + the reconstruction test). Off → today's "all recent sessions verbatim" behavior, unchanged.

The session tier already keeps a one-line **`gist`** per conversation (the v0.9 two-tier summaries); today the detailed `summary` (last `LUMI_SESSION_DAYS`) **and** the gist both ride in the prompt. This phase **caps the verbatim tier to the last `LUMI_SESSION_DETAIL_N` conversations** and lets the rest of the window fall back to their gist line, while the auto-RAG block (built **before** the reply) surfaces the relevant *lines* of any older session unprompted, and `recall(query)` / `messages_between(after, before)` fetch a specific past exchange when the exact words are needed. **No new seam** — it reuses the shipped session store, the v0.9 gist, v0.17 auto-RAG, and the v0.31 pull tools; it only changes how many sessions render verbatim. Depends on: v0.34 (the index-vs-pull pattern + flags + the reconstruction test), v0.9 (the per-session gist), v0.17 (auto-RAG push + dedup), v0.31 (`recall` + `messages_between` pull).

**Tasks:**
- **Cap the verbatim tier** in the prompt builder: inject the **last `LUMI_SESSION_DETAIL_N`** conversations as the detailed `summary`, the rest of the `LUMI_SESSION_DAYS` window as their **one-line `gist`** (a dated `[date] gist` index) — never drop a session to nothing.
- Keep the gisted index **dated + ordered** so she can `messages_on(date)` / `messages_between` the body; verify the auto-RAG **dedup** still holds against the (smaller) detailed tail + the live window.
- Confirm the **auto-RAG floor** still surfaces a relevant line from a now-gisted older session (the push path must cover what left the verbatim tier).
- Config: `LUMI_SESSION_DETAIL_N` (how many recent conversations stay verbatim; the default = the full window, so the change is opt-in and byte-identical until set).

**DoD:** with `LUMI_SESSION_DETAIL_N` set small, only the last *N* conversations inject verbatim and the rest of the window renders as a **dated gist index** (~−20–26% on a representative dump); the **immediate thread** (the last conversation) stays verbatim so live continuity is intact; a planted reference to an **older** conversation's detail makes auto-RAG surface it **or** `recall`/`messages_between` fetch it, and the answer is correct (the **reconstruction test**); retrieval never crosses users; **`N` = the full window → byte-identical to today**; the `{reply, emotion, intensity}` contract + per-user isolation are untouched.

**Tests:** unit — the builder keeps the last N verbatim + gists the rest, dated + ordered; `N` at the window size reproduces today's output byte-for-byte; a gisted session is never empty. Contract — **reconstruction**: gist an older session, plant a reference, assert auto-RAG **or** a pull tool serves the detail + the answer is right; isolation over the gisted + pulled sessions (A↔B). Integration — a representative dump shrinks **~−20–26%** with `N` small and is identical with `N` = full; the live thread is unaffected. **No paid calls** (embedder + model mocked).

### v0.36 — Lean memory III: facts core + fact recall

**Status:** ✅ Closed — released `0.36.0`.

**Goal:** the **facts** tier (~14% — the consolidated digest + a verbatim tail of newer facts) is injected wholesale every turn and regrows as facts accumulate. It is also the one memory layer with **no pull path**: the v0.31 `recall` searches her **messages**, nothing searches **facts**. This phase adds that path — embed each `LongTermFact` into the per-user vector store and give `recall` a **`scope`** (`messages | facts | all`) — then makes facts reach the prompt **three ways** (mirroring how messages already work): the **always-injected `core`** facts (a static block), an **auto fact-RAG** block (per-turn top-K relevant, *push*), and the **`recall(scope=facts)`** tool (on-demand *pull*). The `scope` seam (and the `kind` discriminator) is reused by the thoughts tier in **v6.12**. Off → today's full facts digest, unchanged.

This is the **highest-risk** lean-memory tier — facts *are* identity, and a missed one reads as "she forgot me" — so the **identity-core** (name, key relationships, hard boundaries, standing agreements) stays **always-injected, never tool-gated**, and only the **episodic tail** is pulled; the v0.17 auto-RAG already surfaces fact-like lines from messages as a backstop. The identity-core is a **`core` flag on each `LongTermFact`** (persisted in the store), curated by a **one-off backfill** + an **initial guess at extraction**, then **re-ranked to `LUMI_FACTS_CORE_MAX` at session start by the same model call that today builds the facts digest** (it *replaces* `_ensure_facts_digest`, so it's **cost-neutral** — and cheap, since only the small `core=true` pool is re-ranked, not all facts). **Boundaries/agreements are pinned** (never cut by the cap). **Reuses the shipped seams** — the `Embedder` + per-user `VectorStore` (a `kind="fact"` vector beside messages) and the v0.31 recall tool-loop + its **trusted-recollection** framing (a fact is her own knowledge — no de-id, deduped against the prompt). `VectorRecord` gains a `kind` discriminator (additive — pinned by the memory-records contract test). Depends on: v0.16–17 (Embedder/VectorStore + auto-RAG), v0.31 (the `recall` tool it extends), v0.34 (the identity-core + flag pattern); v6.10 impressions become a later scope when they land.

**Tasks:**
- **Embed facts:** index each `LongTermFact` into the per-user `VectorStore` as a `kind="fact"` vector on write + a one-off **backfill** of existing facts (same `Embedder`, isolation-keyed).
- **`recall(scope=…)`:** extend the v0.31 tool with `scope = messages | facts | all`, routing the cosine search to the matching vectors; default `messages` → today's behavior unchanged; fact hits framed as **trusted recollection** (no de-id), deduped against the prompt. (The `thoughts` scope is added in v6.12.)
- **Auto fact-RAG (per-turn push):** like the v0.17 message auto-RAG, embed the incoming message → inject the **top-K relevant non-`core` facts** as a new **`# Релевантні факти`** block in the **volatile tail**; **deduped against the `core` block** (a core fact is never re-pushed) + a relevance floor; per-user, trusted; degrades to no block, never blocks a turn. Off → no block (byte-identical).
- **A `core` flag on `LongTermFact`** (additive, persisted in the store) — marks the identity-core: name, key relationships, **hard boundaries, standing agreements**. Set in two places: a **one-off backfill** (one model call over all facts → flag ~`LUMI_FACTS_CORE_MAX`) and, going forward, an **initial guess at extraction** (the session-close fact extraction tags each new fact `core` true/false).
- **Re-flag at session start — *replaces* the facts-digest call (cost-neutral):** take only the **`core=true`** facts (the small pool — old + the few new from the last session), one model call re-ranks them to the top `LUMI_FACTS_CORE_MAX` and writes the flag back to the store; **boundaries/agreements are pinned** (kept even past the cap). The input is the **core pool** (~N facts), not all facts, so it's cheap — and it stands **in place of** the Phase-0 `_ensure_facts_digest` model call, not in addition to it.
- **Shrink the facts block:** the prompt builder injects the **`core=true`** facts (≤ `LUMI_FACTS_CORE_MAX`) **instead of** the facts digest, behind `LUMI_FACTS_CORE_ONLY` (off → the Phase-0 digest, unchanged); the episodic tail moves to `recall(scope=facts)`.
- **Facts hygiene (`obsolete` flag) + a `/review-facts` skill** (since v5.11 a button in the admin panel and `scripts/review_facts.py`; the skill is removed)**:** an additive **`obsolete`** flag on `LongTermFact` — an obsolete fact is **filtered out of every fact path** (core block, auto fact-RAG, `recall(scope=facts)`) but **kept** in the store (non-destructive, reversible). A **Claude Code skill** (`.claude/skills/`, the `/discover-topics` propose-then-apply pattern) reviews the whole facts DB on demand — **duplicates** (cosine-clustered from the fact vectors), **outdated** (superseded), **irrelevant** — proposes the obsolete set **with reasons** for **human review**, then writes `obsolete=true` back (store-free: stop the app + back up first). **A `core=true` fact is never auto-obsoleted** — only flagged for explicit review.
- Config: `LUMI_FACTS_CORE_ONLY` (off) + `LUMI_FACTS_CORE_MAX` (the core cap) + `LUMI_FACTS_RAG` (off — the auto-push) + `LUMI_FACTS_RAG_K` (its top-K) + `LUMI_RECALL_SCOPE` (which scopes the recall tool exposes) — reversible, opt-in.

**DoD:** with `LUMI_FACTS_CORE_ONLY` on, the facts block injects only the **`core=true`** facts (≤ `LUMI_FACTS_CORE_MAX`, ~−10% of the prompt) and the long tail is **retrievable** — a planted reference to a tail fact makes `recall(scope=facts)` fire with the right answer (the **reconstruction test**); the **session-start re-flag** re-ranks the `core` pool to the cap (boundaries pinned) and persists the flag, replacing the facts-digest call (no extra model call); with `LUMI_FACTS_RAG` on, a **`# Релевантні факти`** block injects the top-K relevant **non-core** facts per turn (deduped against the `core` block); the **identity-core + every boundary stays injected** (never tool-gated); `recall(scope=facts|all)` returns the right store, **per-user isolated** (A↔B), fact hits **trusted** (no de-id); the fact embedding is **isolation-keyed** (A's fact never surfaces for B); **off → the full facts digest, byte-identical**; the `{reply, emotion, intensity}` contract is untouched.

**Tests:** unit — a `LongTermFact` is embedded as `kind="fact"`; the additive `core` flag persists in the store; the session-start re-flag keeps ≤ `LUMI_FACTS_CORE_MAX` and **pins boundary facts**; `recall(scope=…)` routes to the right vectors; the `core` facts are always present. Contract — `recall(scope=facts)` **per-user isolated** (a planted A-fact never returns for B); the fact-embedding isolation-keyed; **identity/boundary never tool-gated**; **reconstruction** (core-only → plant a tail-fact reference → `recall(scope=facts)` serves it); the additive `LongTermFact.core` + `VectorRecord.kind` changes + the memory-records contract test updated in the same commit. Integration — the facts block shrinks **~−10%** core-only and the tail stays pullable; **byte-identical** off. **No paid calls** (embedder + model mocked).

### v0.37 — OpenAI engine: tool-loop + runtime model toggle (GPT-5.5 ↔ Opus 4.8)

**Status:** ✅ Closed — released `0.37.0`.

**Goal:** since v0.18 the model lives behind one `LLMClient` seam, but switching to a non-Anthropic provider **silently drops the bounded tool-loop** (it's Anthropic-only — `core/llm.py:726`) and **never passes `reasoning_effort`** — so a frontier reasoning model like **GPT-5.5** (or DeepSeek-V4-Pro) runs **blind** (no file / wiki / news / web / journal / image tools, no `%`-thought-tools) and at **default** reasoning, and any switch needs a restart. This phase makes a non-Anthropic frontier model a **real Opus 4.8 alternative**: (1) **port the bounded tool-loop** to the **OpenAI function-calling** API in `OpenAICompatibleClient`; (2) **pass `reasoning_effort`** (`LUMI_EFFORT` → GPT-5 / DeepSeek); and (3) add a **`/model` runtime toggle** to swap the engine **mid-session** (Opus 4.8 ↔ GPT-5.5) without a restart. The Anthropic path is **untouched**; off → unchanged. This is what unlocks the **engine A/B** from the cost analysis ([LLM_OPERATIONS_COST.md](../docs/LLM_OPERATIONS_COST.md) Appendix C). Full code design: [GPT55_SWITCH_AND_TOOL_LOOP.md](../docs/GPT55_SWITCH_AND_TOOL_LOOP.md).

A **port, not new design** — the loop already exists and is proven (`AnthropicClient._tool_loop`); only the wire format differs (Anthropic `tool_use`/`tool_result` → OpenAI `tool_calls`/`role:"tool"`; terminal = the first message with **no** `tool_calls`, parsed as the emotion JSON, forced JSON on the final round). Caching already works on OpenAI (automatic; `_capture` reads `cached_tokens`). The `{reply, emotion, intensity}` contract, the v0.3 validation gate, and per-user isolation are untouched. Depends on: v0.18 (the provider seam + `OpenAICompatibleClient`), v0.19 (the tool-loop it ports), v0.1 (the `LLMClient` seam). Composes with **v0.40 model routing** (`/model` sets the *engine*; v0.40 sets which *tiers* run the cheap ops).

**Tasks:**
- **OpenAI tool-loop:** `_to_openai_tools` (Anthropic schema → OpenAI `function`), `_tool_loop` (function-calling, untrusted/recollection result framing reused, terminal on no-tool message, force-finish on the last round) + a `_text_tool_loop` twin (think-path, text terminal); wire `reply` / `reply_structured` to use them when tools are present. Handle the **image-result divergence** (`view_image` → a follow-up `role:"user"` image turn, since `role:"tool"` can't carry an image) and **parallel `tool_calls`**.
- **`reasoning_effort` passthrough:** thread `LUMI_EFFORT` into `OpenAICompatibleClient` + an `_OPENAI_EFFORT` map (Lumi `low|medium|high|xhigh|max` → OpenAI `low|medium|high`); pass it on every call (tool-loop + single calls).
- **`/model` runtime toggle:** `Core.switch_model(provider, model)` rebuilds the client from the (already-loaded) config keys + re-points `self._model`; a **`/model`** TUI command (`/model` shows the active engine; `/model opus` / `/model gpt-5.5` swaps it) with aliases read from config; the status bar reflects the active model. No restart; a mid-session switch starts on a cold cache (one-off).
- **Docs:** update [MODELS_SETUP.md](../docs/MODELS_SETUP.md) — tools now work on OpenAI; refresh examples to `gpt-5.5` / `deepseek-v9-pro`; fix the stale "no caching elsewhere" line (OpenAI caches automatically).
- Config: both keys already supported (`ANTHROPIC_API_KEY` + `OPENAI_API_KEY`); `LUMI_EFFORT` now honored on OpenAI; the `/model` aliases (e.g. `LUMI_MODEL` for the default + a configured alt id).

**DoD:** on `LUMI_PROVIDER=openai` + `LUMI_MODEL=gpt-5.5`, the **file / wiki / news / web / journal / image tools + `%`-thought-tools run** (the bounded loop terminates with `{reply, emotion, intensity}`, the v0.3 gate validating); `reasoning_effort` is passed (a turn reflects the configured depth); **`/model` swaps Opus 4.8 ↔ GPT-5.5 mid-session without a restart** and the status bar updates; the **Anthropic path is byte-identical**; the emotion contract + per-user isolation are untouched; DeepSeek-V4-Pro works via the same adapter (same loop). **No paid calls** in tests.

**Tests:** unit — a mock OpenAI transport scripts `tool_calls` → a final JSON message; the loop **executes the tool** (`tool_executor` called with the right name/args) and returns the parsed `EmotionState`; tool results carry the **untrusted** prefix (recall → **recollection**); the **forced final round** sets `tool_choice:"none"` + `response_format` and terminates; **parallel `tool_calls`** all execute; `reasoning_effort` appears in the request kwargs; `switch_model` rebuilds the client + re-points the model; **no-tools** path byte-identical to today; the **Anthropic loop unchanged**. **No paid calls** (mock transport).

### v0.38 — Inner Voice: the authored think-phase instruction (her three voices)

**Status:** ✅ Closed — released `0.38.0`.

**Goal:** Лілі's pre-reply reasoning runs today on a generic **hardcoded** directive (`REASONING_DIRECTIVE` — "wrap reasoning in `<think>`"). This phase moves it into an **editable `core/inner_voice.md`** that makes the think-step sound like **her** — a short **three-voice negotiation** (Імпульс / Тверезість / Стандарт: Impulse weighs warmth, Sobriety checks the facts + her states + whether a feeling has an anchor, Standard holds the boundaries) **weighing her mood (v0.6/0.8) and closeness (v0.10)** before she speaks. **No new engine** — it reuses the shipped think-phase (Opus extended thinking / the v0.37 gpt-5.5 Responses reasoning + the `<think>` parse + the Thinking box + `thinking_summary`); only the *instruction* changes, and it becomes a file you edit. The **implementable-now slice** of the v6.9 inner monologue and its three-voice evolution; the adaptive dynamics (voice volume by needs / self-regard, the `maturity` axis) are **deferred** to when those states/subsystems exist. Off → today's `REASONING_DIRECTIVE`, byte-identical. Full design: [INNER_VOICE.md](features/INNER_VOICE.md) (target state: [THREE_VOICES.md](features/personality/THREE_VOICES.md)).

The mechanism is **already there**: one model call with thinking on, the monologue is the `thinking` block of that same response (parsed by `split_reasoning`), housekeeping stays thinking-off. This phase only **replaces the directive** with a loaded file behind a toggle — **provider-agnostic** (it's a system-prompt instruction, so it shapes reasoning on Opus *and* gpt-5.5). The five invariants (roles-not-psyche / never-spoken-aloud / Standard-is-support / **never competence** / one-reply-out) hold **inside** `<think>`. **No contract change** — `{reply, emotion, intensity}` unchanged; the monologue is **logged, never persisted** to long-term memory. Depends on: v0.3 (the emotion turn + logged tier), v0.6/0.8 (mood — the tone input), v0.10 (closeness — a weighed input), v0.37 (the think infra it reuses). The needs/plans inputs (v6.5–v6.8) and the `maturity` subsystem are additive later.

**Tasks:**
- Authored **`core/inner_voice.md`** — the three-voice think instruction in her voice (Імпульс/Тверезість/Стандарт, the negotiation pass, the feeling-anchor rule, the five invariants, the `<think>` wrap line), weighing the mood + closeness blocks already in the prompt; load it and **replace `REASONING_DIRECTIVE`** in the system prompt when on. A **`LUMI_INNER_VOICE`** toggle (off → the hardcoded directive, byte-identical).
- **Show/log policy:** `LUMI_THINK_SHOW` (`debug` / `open` / `off`) + the v0.3 logged tier; the raw monologue is **never** persisted to long-term memory.
- Config: `LUMI_INNER_VOICE` (off by default), `LUMI_THINK_SHOW` (`debug`), the file path (`LUMI_INNER_VOICE_FILE`, default `core/inner_voice.md`).

**DoD:** with `LUMI_INNER_VOICE=on`, the reply turn's think-block is driven by `core/inner_voice.md` and **reads as her three-voice weighing of her states** (mood / closeness / the subtext of your message), not generic task analysis; it is **one model call** (housekeeping thinking-off); the monologue is **logged but never persisted** to long-term memory; the five invariants hold inside it; **off → byte-identical** to today's `REASONING_DIRECTIVE`; `LUMI_THINK_SHOW=off` hides it; **no contract change** (the emotion-field test passes verbatim).

**Tests:** unit — the **one-call invariant** (exactly one model call per reply turn; housekeeping thinking-off); a **voice test** (the mocked think-block references her states, not generic analysis; voices never spoken in the visible reply); a **memory test** (the raw think is not persisted to long-term memory); the **toggle** (`LUMI_INNER_VOICE=off` reproduces `REASONING_DIRECTIVE`; `LUMI_THINK_SHOW=off` hides the box); the emotion-field contract passes unchanged. **No paid calls** (model mocked).

### v0.39 — Gemini engine: Google Gemini (3.1 Pro) as a switchable backend

**Status:** ✅ Closed — released `0.39.0`–`0.39.1`.

**Goal:** the `LLMClient` seam serves Anthropic + the OpenAI engines (v0.18/v0.37), but **Google Gemini is only wired for image generation (v0.23) and web lookup (v0.27)** — never as a reply backend. This phase adds Gemini as a **third frontier engine** — chat + the structured emotion field + the **function-calling tool-loop** + **thinking → the think-box** — switchable via `/model` like Opus 4.8 ↔ GPT-5.5. It **reuses the Gemini plumbing already in the repo** (`GEMINI_API_KEY`, the stdlib-`urllib` caller, the `generateContent` endpoint), so the transport is essentially free. The Anthropic path is **untouched**; off → unchanged. Full code design + risk analysis: [GEMINI_ENGINE.md](../docs/GEMINI_ENGINE.md).

A **port, not new design** — it mirrors the v0.37 OpenAI tool-loop onto Gemini's wire format (`contents`/`parts`, `functionCall`/`functionResponse`, the **schema-vs-tools split**, the `thought` parts). Two risks are designed in up front, not discovered live (the gpt-5.5 lesson): **safety filters** on an intimate companion (a go/no-go **probe** is the first task; a blocked/empty response degrades to the v0.3 gate, never a crash), and the **structured-output-vs-tools conflict** (the loop never sends `responseSchema` + tools in one request — tools on intermediate rounds, the JSON schema on the forced final round). The `{reply, emotion, intensity}` contract, the v0.3 gate, and per-user isolation are untouched. Depends on: v0.18 (the provider seam), v0.19 (the tool-loop it ports), v0.37 (the OpenAI tool-loop + `/model` toggle it mirrors), v0.23/v0.27 (the existing Gemini `urllib` caller + key). Composes with **v0.40 model routing** (`/model` sets the engine; v0.40 sets which tiers run the cheap ops).

**Tasks:**
- **Safety probe (first, go/no-go):** a throwaway script — one tender-register Лілі prompt + `safetySettings: BLOCK_NONE` → confirm clean text comes back (not sanitised). A cheap signal before the port.
- **`GeminiClient`** (`core/llm.py`, stdlib `urllib` like `imagegen.py`/`weblookup.py`; an injected `_transport` for tests): `reply` / `reply_structured` via `generateContent`; `contents`/`parts` + `systemInstruction` + role translation (`assistant`→`model`); structured output via `responseMimeType:"application/json"` + `responseSchema` → `{reply, emotion, intensity}`; `last_stats` from `usageMetadata`; `safetySettings` + graceful block-degrade (empty candidate → the gate fills `calm`, never crashes).
- **The tool-loop port (function calling):** `_to_gemini_tools` (`functionDeclarations`), `_tool_loop` (tool rounds offer tools + **no** `responseSchema`; the forced final round drops tools + sets the schema; terminal = no `functionCall`), a `_text_tool_loop` twin (think path), the untrusted/recollection framing of `functionResponse`, the **image divergence** (`inlineData` follow-up `user` turn), and **parallel `functionCall`s**.
- **Thinking → the think-box:** `thinkingConfig:{includeThoughts:true}` → join the `thought` parts → `last_thinking` (the v0.38 inner-voice seam); set `_thinking` for the status bar; map `LUMI_EFFORT` → a thinking budget.
- **Wire `build_llm`:** `provider="gemini"` + `KNOWN_PROVIDERS`; a `/model` alias (`gemini-3.1-pro`, from config).
- **Docs:** a Gemini section in [MODELS_SETUP.md](../docs/MODELS_SETUP.md) (install-free — the key already exists; the safety + privacy notes).

**DoD:** on `LUMI_PROVIDER=gemini` + `LUMI_MODEL=<id>`, a turn returns a valid `{reply, emotion, intensity}` (the v0.3 gate validating); the **file / wiki / news / web / journal / image tools + `%`-thought-tools fire** (the bounded loop terminates); **thinking surfaces in the box**; **`/model` swaps Opus 4.8 ↔ Gemini mid-session** without a restart; a **safety-filtered / empty** response degrades to a reply (never a crash/hang); the **schema-vs-tools split** holds (no request sends both); the **Anthropic path is byte-identical**; the emotion contract + per-user isolation are untouched. **No paid calls** (mock transport).

**Tests:** unit — a mock `_transport` scripts a `functionCall` → a final JSON candidate; the loop **executes the tool** + frames the `functionResponse` **untrusted** (recall → **recollection**); the **forced final round** sets `responseSchema` + drops tools and terminates; **parallel `functionCall`s** all execute; **thinking** `thought` parts → `last_thinking`; a **blocked/empty candidate** degrades to the gate's `calm` (never raises); the **no-tools** path is a single call; effort → a thinking budget; the **Anthropic path unchanged**; `/model` swaps to/from `gemini`. **No paid calls** (mock transport).

### v0.40 — Model routing: per-operation tiers (cost control, off by default)

**Status:** ✅ Closed — released `0.40.0`.

**Goal:** today **one model** (`claude-opus-4-8`) serves **every** LLM call — the visible reply, the thought stream, mood, summaries/facts/compaction, and every tool-loop step. Measured over a week of real usage (`.lumi/cache-log.jsonl`), the **reply is ~53%** of model spend, **tool steps ~21%**, **thoughts ~15%**, and **housekeeping ~11%** — yet bookkeeping and inner musings don't need a frontier model. This phase adds **per-operation model routing within the Claude tiers**: keep the visible **`reply` on Opus 4.8** (the voice — untouched), route **thoughts + mood to Sonnet 4.6**, and the **bookkeeping + mechanical tools to Haiku 4.5**. Off → one model, byte-identical. Target **~−26% of model spend with no change to her voice** — she *thinks and digs* on cheaper tiers but *speaks* on Opus. The **reply-tier dial already shipped with v0.37**: `/model opus` ⇄ `/model sonnet` ⇄ `/model haiku` (the built-in `DEFAULT_MODEL_ALIASES` tiers) swaps the reply model mid-session with the status bar following — so this phase adds **no new command** (a `/mode` twin one letter from `/model` would be a duplicate); it documents `/model <tier>` as the dial and pins that it **composes** with the routing (tier-routed ops keep their tiers while `/model` moves the voice). Full measured analysis + design: [LLM_OPERATIONS_COST.md](../docs/LLM_OPERATIONS_COST.md) + [MODEL_ROUTING_IMPLEMENTATION.md](../docs/MODEL_ROUTING_IMPLEMENTATION.md).

The seam is **already there**: `model` is a per-call argument to `LLMClient.reply`/`reply_structured`, one Anthropic client serves all Claude tiers, and the **bounded tool-loop reuses the call's model** — so routing an *operation* routes its whole tool-loop for free (no new client, no new adapter; the cross-provider/engine-swap question is **deferred** — see the cost-doc appendices). Stays within Claude tiers — with one **post-v0.39 rule**: the active engine can now *be* GPT-5.5 or Gemini (`/model`, v0.37/v0.39), and the tier vars name **Claude** ids, so `_model_for` routes **only while the active provider is `anthropic`** and otherwise returns `self._model` (routing is a no-op on a foreign engine; a Claude id never reaches another provider's API — the `_active_provider` field it checks shipped with `switch_model`). The `{reply, emotion, intensity}` contract + per-user isolation are untouched. Depends on: v0.1 (the `LLMClient` seam), v0.15 (prompt caching — the reply's Opus cache, the ~$232/mo saver, is preserved), v0.37 (`switch_model` + the `/model` tier aliases), v0.39 (the third engine the provider guard exists for).

**Tasks:**
- **Layer 1 — per-operation routing (the foundation, no client change):** a `_model_for(kind)` resolver + per-tier config (`LUMI_MODEL_THINK` / `_MOOD` / `_HOUSEKEEPING`, each defaulting to `LUMI_MODEL`); **one line** in `_housekeeping_reply` (`model=self._model_for(kind)`) routes the implemented kind vocabulary — `think` / `mood` / `session-start` / `session-close` / `compaction` (summaries + facts run under the `session-*` kinds; `LUMI_MODEL_HOUSEKEEPING` covers the three non-think/mood kinds) — **and their tool-loops**; the `reply` stays on `LUMI_MODEL` (Opus). **Provider guard:** on a non-Anthropic active engine the resolver returns `self._model` (no routing — the tier vars are Claude ids). Unset → byte-identical.
- **Reply-tier dial — shipped with v0.37, pinned here (no new command):** `/model opus` / `/model sonnet` / `/model haiku` (the `DEFAULT_MODEL_ALIASES` tiers) already re-points the reply model mid-session via `Core.switch_model`, status bar included — and an alias names its **provider**, so a tier swap from a foreign engine (gpt-5.5 / gemini) explicitly returns to Anthropic. This phase adds the test that `/model sonnet` moves the **reply** (and the unset-tier fallback) while routed ops keep their configured tiers, plus a MODELS_SETUP.md section naming the three-tier dial (*speak on Haiku* to save most). No `/mode` command — it would duplicate `/model` one letter away.
- **`read_file` char cap (no model change) — the un-shipped delta only:** the line caps already exist (`LUMI_FILE_READ_LINES` per call + `LUMI_FILE_READ_MAX_TOTAL` per turn, shared with `read_around`) and `search_files` is already char-capped (`LUMI_FILE_SEARCH_MAX_CHARS`); what's missing is a **character** cap on `read_file`/`read_around` results — 200 long lines can still be huge, and cost is driven by result chars, with **no** coherence risk. Add it, then re-measure (the ~29% estimate predates the shipped line caps).
- **Layer 2 — per-step routing inside the reply tool-loop (optional, gated, Anthropic-only):** extend **`AnthropicClient._tool_loop`** (only — the v0.37/v0.39 OpenAI/Gemini loops keep their single model) so *intermediate* read/write/navigation steps run cheaper while the **final visible step stays Opus** (the two-pass "dig on Sonnet, speak on Opus" pattern), behind `LUMI_TOOL_STEP_ROUTING`; mixing tiers in one message history carries a coherence risk → A/B before defaulting on.
- **Observability:** `.lumi/cache-log.jsonl` already tags `model` per call — re-run the cost script to **verify the routing landed** + re-measure the real saving per `kind`.
- Config: `LUMI_MODEL_THINK` / `_MOOD` / `_HOUSEKEEPING` (Layer 1) + `LUMI_TOOL_STEP_ROUTING` (Layer 2) — reversible, opt-in.

**DoD:** with the tier vars set, `think`+`mood` run on Sonnet (and their tool-loops follow), the `session-*`/`compaction` housekeeping on Haiku, the visible `reply` stays on Opus + thinking; **`/model opus` ⇄ `sonnet` ⇄ `haiku`** (shipped v0.37) swaps the reply tier mid-session and **composes** — routed ops keep their tiers; **on a foreign engine (gpt-5.5 / gemini) routing is a no-op** (`self._model`; no Claude id crosses providers); the `read_file`/`read_around` **char cap** holds; cache-log shows the right model per `kind`; **off (unset) → one model, byte-identical**; the `{reply, emotion, intensity}` contract + per-user isolation are untouched; **no automatic `reply` downgrade** (the non-Claude engine swap is out of scope; `/model sonnet` is an explicit, reversible user choice). Layer 2 ships behind its flag, off by default.

**Tests:** unit — a `MockLLMClient` records the `model` per call; a turn + a `think` + a session close use the configured tiers (`reply`→opus, `think`→sonnet, `session-start`/`session-close`/`compaction`→haiku); unset overrides → every call uses `self._model` (byte-identical guard); the `read_file`/`read_around` char cap clamps the result; **`/model sonnet` re-points the reply model while routed ops keep their tiers** (the mock records both) and an unknown alias is rejected; the **provider guard** — after `/model gemini`, housekeeping calls use `self._model` (no Claude tier id reaches a foreign client). Contract — the routed `think`'s **tool continuations** are also Sonnet (the tool-loop follows the op); the emotion contract validated regardless of tier. Integration — measured per-kind cost shifts to the cheaper tiers; **byte-identical** off. **No paid calls** (model mocked).

### v0.41 — Model profiles: per-provider tier sets (`/model-set`)

**Status:** ✅ Closed — released `0.41.0`.

**Goal:** the v0.40 routing works only on Anthropic — the tier vars name Claude ids, so `/model gemini` silently turns routing **off** (the provider guard). This phase makes the tiers **per-provider profiles**: a named, authored set `{reply, think, mood, housekeeping}` per provider (**anthropic / openai / gemini** — e.g. Opus/Sonnet/Sonnet/Haiku ↔ gpt-5.5/mini/mini/nano ↔ gemini-pro/flash/flash/flash-lite), switched **as a whole** by a new **`/model-set <profile>`** command. `/model` keeps switching the **reply alone** and now also accepts a **full model id** (`/model claude-haiku-4-5-20251001` — provider inferred by prefix). So the cheap ops stay cheap **on every engine**, and one command moves the whole stack between providers.

**One constraint holds: a profile is provider-homogeneous** — reply and tiers always belong to one provider (cross-provider mixing would make the router pick a *client*, not just a model id — deferred). The v0.40 provider guard stays as a safety net but stops mattering: the active profile's tier ids always match the active engine. A failed switch is **atomic** (the old client + tiers stay). Nothing persists across restarts (next start reads `.env`). Off (no profiles configured) → the v0.40 env-var behavior, byte-identical. Depends on: v0.37 (`switch_model` + the alias mechanism + the client factory), v0.39 (the third engine), v0.40 (the `_model_for` resolver it generalizes).

**Tasks:**
- **Config: `DEFAULT_MODEL_PROFILES`** (`anthropic` / `openai` / `gemini` — authored defaults per the tier table) + a **`LUMI_MODEL_PROFILES`** override parsed like `LUMI_MODEL_ALIASES` (malformed entries skipped, defaults merged); each profile = `provider` + `reply` / `think` / `mood` / `housekeeping` ids.
- **`Core.switch_profile(name)`**: resolve the profile → rebuild the client via the v0.37 factory (`switch_model`) **and** re-point the three tier fields in one step; **atomic on failure** (old client + old tiers stay); the active profile name exposed for the status bar.
- **`/model-set`** TUI command: `/model-set` alone lists the profiles + marks the active one; `/model-set gemini` switches; the status bar shows the profile + reply model.
- **`/model <full-id>`**: a bare id infers its provider by prefix (`claude-*` → anthropic, `gpt-*`/`o*` → openai, `gemini-*` → gemini, `deepseek-*` → deepseek); unknown prefix → the clear non-fatal error (aliases + `provider:id` unchanged).
- **Docs:** MODELS_SETUP.md — the profiles section (the three authored sets + how `/model` and `/model-set` compose).
- **`LUMI_MODEL_PROFILE` (startup):** boot the whole stack from a named profile — one `.env` line instead of five; an explicitly set `LUMI_PROVIDER`/`LUMI_MODEL`/`LUMI_MODEL_*` var wins over its profile field (expert override); unknown/unset → plain env mode; the boot is marked like a `/model-set` (status bar + routing guard).

**DoD:** `/model-set gemini` swaps the engine **and** all four tiers in one step (think/mood/housekeeping route to the Gemini tiers — routing now works on every provider); `/model-set anthropic` restores the Claude set; `/model <full-id>` re-points the reply alone with the provider inferred; a failed switch leaves engine + tiers unchanged (atomic); profiles unset → v0.40 behavior byte-identical; the `{reply, emotion, intensity}` contract + per-user isolation untouched; **no automatic downgrade** (a profile switch is an explicit user act).

**Tests:** unit — the profile parser (defaults + override merge, malformed skipped); `switch_profile` re-points the client + all tiers (a mock factory + `MockLLMClient` record per-kind models); **atomic failure** (a raising factory leaves everything unchanged); bare-id provider inference (+ unknown prefix rejected); routing on a gemini profile (housekeeping calls carry the flash-lite id to the same client — the guard doesn't block a matching provider); profiles-unset → byte-identical (the v0.40 tests pass verbatim); `/model-set` lists + switches; the status bar reflects profile + model. **No paid calls** (mock factory/client).

### v0.42 — Thought scheduler (proactive thoughts on a clock — an in-TUI module)

**Status:** ✅ Closed — released `0.42.0`–`0.42.2`.

**Goal:** her directives fire on a **clock she can keep** — *every 10 min*, *idle 15 min*, *at 08:00*, *between 07:00–09:00 every 20 min*, *Mondays only* — replacing the single in-TUI idle timer with a small **in-TUI scheduler** (not a separate process). So `%brief` gets its morning, `%catchup` its daytime rhythm, `%learn` its night, and a scheduled `%prompt` becomes "ask Лілі to do X every day."

The scheduler is an **in-process module of the TUI** — **no separate daemon, no file bus**. The TUI already **is** the only brain (it owns `core`, the `Thought` store, the tools, the outbox); externalising the clock (as v0.13's Telegram daemons do) would only buy IPC, an `activity.txt` heartbeat, a `directive-queue.jsonl`, and a flood/liveness problem — all for a thing the brain can do in-process. So an in-TUI timer evaluates a pure `due(now, last_fired, spec)` predicate per `schedule.toml` entry and runs the due directive **directly** through `run_directive` (the keyboard's `%`-router — **not** the reply path). It reads the TUI's **own in-memory** last-input (no heartbeat file) and persists **last-fired per entry** to a small `schedule.state` so a **startup catch-up pass** fires wall-clock entries missed while the TUI was closed (within `LUMI_SCHED_CATCHUP_H`). The v0.4 nudge + the v0.12 `%think` idle timer **fold into it** as `idle:` entries. A genuinely separate always-on scheduler is a **v7 (server) concern** — when a brain runs independently of any client. See [THOUGHT_SCHEDULER.md](features/THOUGHT_SCHEDULER.md). Depends on: v0.12 (`run_directive` + `resolve`), v0.4 (the clock + quiet hours); enriched by v0.33 (the directives it schedules).

Also a **tick service** in the TUI — a **fast** in-TUI timer for **lightweight, ephemeral acts**. These are **registered code handlers, not model directives** (the `%`-name is just a label): `run_directive` routes to the mental-act engine (a model call recording a `Thought`), while a tick handler is silent bookkeeping — no `Thought`, no model call. Fire-and-forget, **not** persisted, **a no-op if missed** (it runs only while the TUI is alive). This is the home of **`%update_state`** (v6.5 needs / v6.7 inner-life: advance the state to `now`): the work is a **split-invariant advance-to-`now`**, so a missed tick costs nothing — her time simply flows only while the TUI runs (state saved on close, resumed on start; the first tick after a start covers a restart across a boundary). (Durable directives like `%brief` instead use the scheduler's last-fired state + startup catch-up.)

**Tasks:**
- The **trigger model** — a pure `due(now, last_fired, spec)` for `every` / `idle` / `at` / `between` / `cron` + the `schedule.toml` parser + `schedule.state` (last-fired per entry, for restart catch-up).
- The **in-TUI scheduler loop** — a timer evaluates `due()` each tick and runs due directives **directly via `run_directive`** (silent → a `Thought`; graduated/outward → the outbox); a **startup catch-up pass** for missed wall-clock entries; quiet-hours veto + per-directive day caps + a global day cap. Idle triggers read the TUI's **in-memory** last-input — **no `activity.txt`, no `directive-queue.jsonl`** (no separate process to talk to).
- The **tick service** — a fast in-TUI timer for **ephemeral, non-persisted code handlers** (e.g. `%update_state` — registered callbacks, not model directives): fire-and-forget, collapse a backlog, drop a missed tick.
- **Migrate** the v0.4 nudge + the v0.12 `%think` idle trigger to `idle:` entries; retire the in-app `_maybe_think`/`_maybe_nudge` (phased — alongside first, then replace).
- Config: `LUMI_SCHEDULER` / `_SCHEDULE_PATH` / `_SCHED_TICK_MS` (the scheduler-eval interval) / `_SCHED_TICK_FAST_MS` (the ephemeral tick) / `_SCHED_CATCHUP_H` / `_SCHED_DAY_CAP`; an operator guide. (No `_DIRECTIVE_QUEUE` / `_ACTIVITY_PATH` — there is no bus.)

**DoD:** with the scheduler on, an authored `schedule.toml` fires its directives on the clock (`every`/`idle`/`at`/`between`/`cron`) **in-process via `run_directive`** (a `%brief` fires as a directive, not literal chat); **no separate process, no bus files**; a **startup catch-up** fires wall-clock entries missed while closed (within the cap); quiet-hours + per-day caps hold; the **tick service** runs ephemeral code handlers (`%update_state`) while alive — silently, no `Thought`, no model call — and drops missed ones harmlessly; **off → the in-app timer (until retired) is unchanged**; the `{reply, emotion, intensity}` contract and per-user isolation are untouched.

**Tests:** unit — `due(now, last_fired, spec)` per trigger type (fixed clock, **no sleeps**); the `schedule.toml` parse; the **startup catch-up** skips stale + fires the most-recent due; the **tick service** is fire-and-forget (a missed ephemeral tick is a no-op; the idempotent `update` advances once). Integration — a due entry runs through `run_directive` → a `Thought` is recorded; quiet-hours + per-day caps suppress; a `%prompt` schedule entry resolves its placeholder at fire time; isolation holds. **No real sleeps, no paid calls.**

---

## v1 — Voice Interface: conversation moves, fast turns, streaming, voice mode

**Status:** ✅ Closed — `1.1.0`–`1.6.3`; the unbuilt remainder of v1.6 moved to v6.14.

How Лілі is *reached* and how the exchange *flows* — the interaction layer on top of the v0 mind, all still **local** (no server yet). It **opens with the conversation-development system**: every reply becomes a deliberate **conversation move** instead of reflexive mirroring (v1.1, the anti-mirror engine), later fed (in v6) by a per-user **topic base** — storylines with open loops (v6.1) — and semantically-relevant **association material** (topic RAG, v6.2); she *leads*, not echoes. Around it sits the **interface & latency** work that makes the exchange feel alive: a **non-blocking input buffer** (v1.2), the explicit **prompt cache** (v1.3), **streaming replies** (v1.4), the **durable POST fix** — async persist + incremental store (v1.5), and the **voice mode** (v1.6) — a live spoken Лілі on OpenAI Realtime, an everyday mini brain + a deep flagship picked by a classifier: fast when it's casual, deep when it isn't. Core (interface-independent) except the pure-TUI conveniences. Depends on: v0 (the mind, memory, the emotion channel, closeness).

### v1.1 — Conversation moves: the anti-mirror engine (retrospective + arbiter in the think-phase)

**Status:** ✅ Closed — released `1.1.0`.

**Goal:** Лілі stops mirroring (retelling your words back, however beautifully) and **leads**: every reply performs a deliberate **conversation move** chosen *before* generation — one of **7 authored types** — English enum values like the emotion enum: **`deepen` / `position` / `object` / `develop` / `associate` / `example` / `return`** (заглибити / позиція / заперечити / розвинути / асоціація / приклад / повернутись) — with a **retrospective** checking the previous move's execution and an **arbiter** picking the next one by fixed rules (no same-type repeat after a delivered move; a type banned after 2 same-type failures; an **emergency mode** of external-material moves after 2 any-type failures; "the topic died" → associate/return). The root cause is treated at the root: when the model has nothing to add it defaults to reflective listening, so each turn is *required* to add something new — a question, a stance, a disagreement, a fact, a memory.

**No new engine** — the think-phase already exists (v0.38): `core/inner_voice.md` gains the `[ретроспектива] → [голоси] → [арбітр] → [репліка]` format *inside* `<think>` of the same single call (the v6.9 "one call, not two" principle), each voice (Імпульс / Тверезість / Стандарт) now proposing a *typed* move; the five v0.38 hard rules (roles-not-psyche, never aloud, Standard supports, **never competence**, one reply out) bind the new blocks too. The chosen move rides back as an **additive optional `move` field on `set_state`** (the v0.10 `relation` pattern — the locked `{reply, emotion, intensity}` contract untouched, a garbled field silently dropped), is stored on the message, and the next turn's history carries the last messages **together with their declared type** (from the record's `move` field — no inline tags in the message text; never shown to the user). The **canon audit** opens the phase (authoring, no code): drop "поетична/образна"-style traits for behavioral ones, the positive anti-mirror rule in a prominent prompt slot (the v0.6 mood-block precedent), 2-3 few-shot mirror/move contrast pairs. Off (`LUMI_MOVES`, default) → today's inner voice, byte-identical. Full design: [lili-conversation-system-concept-en.md](features/lili-conversation-system-concept-en.md). Depends on: v0.38 (the think-phase + three voices), v0.3 (the emotion gate), v0.12 (the placeholder resolver), v0.2/v0.9 (the history window).

**Tasks:**
- **Canon audit + anti-mirror rule + few-shot pairs** (authoring): behavioral traits instead of aesthetic ones; "never retell — every reply adds new" as a prominent block; contrast pairs in the prompt.
- **`core/inner_voice.md` v7:** the retrospective as **validation** — the recent messages enter the prompt **together with their declared `move`** (straight from the record's field, not as inline tags in the text) precisely so the think-phase can check the declared type against what the reply *actually did* (`виконано: так/ні`; a declared-but-not-performed move counts as a **failure** for the arbiter rules) plus the user's reaction (розгорнута/коротка) — dry binary questions, no self-shaming tone; move-typed voices; the arbiter + its rule table.
- The **`move` field on `set_state`** (additive, per-provider like `relation`): validated against the 7 types (unknown/missing → dropped). The **`Message` record gains an optional `move` field** beside `emotion`/`intensity` — a new column visible on `messages` in `store.json` (`"move": "deepen" | "position" | "object" | "develop" | "associate" | "example" | "return"`, `null` on user lines and when off); **additive with a `None` default** so old stores load unchanged (the v0.2 migration-shim pattern), pinned by the message-record contract test. The last messages join the history **with their declared type from this field** (Лілі's lines only) — no inline tags in the message text.
- **Arbiter dynamics in code:** banned-types / emergency-mode lines substituted into the think instruction at prompt-assembly time (the v0.12 resolver), computed from the tagged recent window.
- Config: `LUMI_MOVES` (off by default).

**DoD:** with moves on, the log shows the chosen move each exchange and **each of Лілі's messages in `store.json` carries its `move`** (one of the 7 types; `null` on user lines); streaks of 3+ mirror replies disappear over a 20-exchange mock session; types alternate per the rules; the emergency mode forces an external-material first sentence; the `move` field never alters the emotion contract (garbled → dropped silently); an old store (no `move`) loads unchanged; the declared type never renders to the user; **off → byte-identical** (the v0.38 tests pass verbatim).

**Tests:** unit — the move-field parse per provider (+ garbled → dropped); the arbiter table (repeat / ban / emergency / topic-died, from canned tagged history); history tagging (Лілі's lines only, window-scoped). Contract — `{reply, emotion, intensity}` untouched with moves on (the emotion-channel test verbatim); `move` is additive. Integration — a mocked conversation walks the rules (deliver → no-repeat → fail → retry → ban → emergency); **byte-identical off**. **No paid calls.**

### v1.2 — Non-blocking input & message buffer (TUI)

**Status:** ✅ Closed — released `1.2.0`.

**Goal:** you can keep typing and sending while Лілі is still answering. Today the input box is **disabled** for the whole turn (`_set_busy` locks it, and a submit that slips through is dropped) — so a thought you have mid-reply has to wait. This phase **decouples the input from the busy state**: the box stays editable, a message you send **appears in the chat immediately** and is **queued**, and Лілі works through the queue one message at a time as she frees up. A pure **interface** change — no `core` touch, no contract change.

**The model stays serialized (this is the hard constraint, not a limitation to remove).** `_busy` is not merely an input lock — it is the **single-turn mutex** the keyboard, the idle nudge, the proactive think, the scheduler and the Telegram/inbox drain all share (they write the same session, store, and `self.last_*` — two `core.reply` in flight would race). So this phase keeps **one turn at a time**; it only stops the *input widget* from being held hostage by it. **Each queued message gets its own reply** — messages are **not** merged into one turn (distinct from the v0.13 Telegram burst-consolidation): a FIFO queue, drained one turn per message, in order.

**The shape:** a `deque` of pending keyboard lines. `_set_busy` no longer disables the widget (only flips the mutex + status). `on_chat_input_submitted`, when `_busy`, **enqueues** the raw line and **echoes the user row now** (a `pending` marker so `_run_turn` doesn't double-render it), then returns without starting a turn. On each `_run_turn` completion the drain pops the next line and runs it through the **same submit path** (so a queued `/command` or `%directive` still routes correctly — the dispatch logic is refactored into one reusable method). The proactive workers (nudge/think/scheduler/inbox) gain a **queue-empty** guard so a proactive turn never jumps the queue. Off (`LUMI_INPUT_BUFFER`, default off → today's locked-input behavior, byte-identical).

**Tasks:**
- **Decouple:** `_set_busy` stops setting `prompt.disabled`; `_busy` stays the model mutex. A `self._input_queue: deque[str]` + a `_pending_echoed` flag.
- **Enqueue + echo:** `on_chat_input_submitted` while busy → append + show the user row immediately (no turn); the input clears + keeps focus so you can type the next.
- **Drain:** on `_run_turn` finish, if the queue is non-empty and not busy, pop the next and run it via the refactored `_handle_input_line(text)` (command dispatch → directive → chat), suppressing the duplicate echo.
- **Refactor:** extract the command/directive/chat dispatch out of `on_chat_input_submitted` into `_handle_input_line` so both the live path and the drain reuse it.
- **Guards:** nudge/think/scheduler/inbox also skip while the queue is non-empty (a proactive turn never cuts ahead of your pending lines).
- **Surfacing + config:** the status line shows a pending count (e.g. `⋯2`); `LUMI_INPUT_BUFFER` (off by default).

**DoD:** with the buffer on, sending a message while Лілі is answering **shows your line at once**, keeps the input editable, and queues it; when the current turn ends she answers the **next queued message** (one reply each, in order — never merged); a queued `/command`/`%directive` still routes correctly; a proactive act never jumps ahead of pending input; the status shows the pending count; **off → the input is locked during a turn exactly as today** (byte-identical); **no `core` change, no contract change**.

**Tests:** integration (Textual pilot, `tests/test_tui.py`) — submit-while-busy shows the row + enqueues (no early turn); the drain answers each queued line in order (one turn each, not merged); a queued command routes; a proactive worker is skipped while the queue is non-empty; **off → the widget is disabled during a turn** (the current behavior verbatim). Unit — the FIFO drain order + the pending-echo suppression. **No paid calls** (mock model).

### v1.3 — Explicit Gemini prompt cache (TTL 1h): warm prefill across pauses

**Status:** ✅ Closed — released `1.3.0`–`1.3.1`.

> **Probe verdict (LUMI-184, ran 2026-07-15):** `cachedContents` is **supported** on `gemini-3.1-pro-preview` (create + hit confirmed, ~16 K tok). The constraint is broader than assumed — a cached-content request may not set `system_instruction`, **`tools`, or `tool_config`** (HTTP 400). So explicit caching applies to **tool-less replies only**; the tool-loop's rounds (which carry tools) stay implicit. Full tool-path caching (tools baked into the cachedContent) is a follow-up.

> **Fix (2026-12-08, shipped in `5.3.0`):** the handle was reused while the model and the prefix stayed the same,
> however long — but Google drops a `cachedContent` when its TTL runs out, and a call still naming it gets **HTTP
> 403**. On the always-on box (from 2026-10-20) the thought client's prefix often stayed the same for more than the
> 5 h TTL, so every `%think` / `%wonder` after it failed until the prefix changed (about 2,950 lost thoughts). Now
> the handle expires a margin before the TTL (5 min, or a tenth of a short TTL, on the wall clock) and the next call
> makes a new cache (`recreated:expired`); and a 403 / 404 on a request naming the cache makes a new one and asks
> **once** more (the blocking call and the tool-loop; a failed stream already falls back to the blocking call).
>
> **Fix (v5.3 code review #17, shipped in `5.3.1`):** replies (`gemini-3.1-pro-preview`) and thoughts / housekeeping
> (`gemini-2.5-flash`) share one client, and its one handle made each switch a new (paid) cache and deleted the other
> model's. Now each model keeps its own handle, made under that model's lock (two threads past `expires` make one
> cache; the second reuses it), and an expired cache is not deleted — Google drops it at its TTL, and a call on
> another thread may still name it inside the margin; only a cache whose prefix changed is deleted.

**Goal:** on the Gemini engine the prompt cache stops being best-effort — the stable prefix (the
v0.15 cacheable head, ~12 K tok measured) is held in an **explicit server-side `cachedContent`**
with a **chosen TTL (1 h)**, so the first reply **after a pause** starts from a warm prefill instead
of a cold ~12 K re-read. This is a **speed** phase, not a cost one (the target is TTFT — the
after-a-pause latency spike): implicit hits decay within minutes — measured 2026-07-14, a 104 s gap
already degraded the hit 12,094 → 8,064. See [docs/PROMPT_OPTIMIZATION_III.md](../docs/PROMPT_OPTIMIZATION_III.md)
and [features/LATENCY.md](features/LATENCY.md).

Today [core/llm.py `GeminiClient`](../core/llm.py) only *reads* `cachedContentTokenCount` — it never
creates or references a cache; `cache_prefix` is ordering-only on Gemini. This phase adds the
**explicit-cache lifecycle**: create a `cachedContent` from the `cache_prefix` with the TTL mapped
from `LUMI_PROMPT_CACHE_TTL` (`5m`→300 s / `1h`→3600 s), **reference it on every call**, and
**recreate when the prefix fingerprint changes** (the v0.15 cache-monitor fingerprint, reused — a
mood flip or digest rebuild recreates once, not per turn). **Exact-model-id binding** (a `/model`
switch → a fresh cache). **Probe first**: `gemini-3.1-pro-preview` is a preview id —
[scripts/gemini_probe.py](../scripts/gemini_probe.py) verifies the model accepts `cachedContents`;
unsupported or any API error → **degrade to implicit** (one log line, never blocks a turn). Scope:
the **reply channel** (the think channel's head isn't byte-stable yet — the PROMPT_OPTIMIZATION_III
T5 candidate, out of scope here). Also lands the [LATENCY](features/LATENCY.md) **S0 slice** needed
to verify the win with data: **`latency_ms` on every cache-log record** (all providers). Off
(`LUMI_GEMINI_EXPLICIT_CACHE`, default) → today's implicit-only requests, **byte-identical**.
Depends on: v0.15 (prefix + fingerprint), v0.39 (the Gemini engine), v0.18 (the `LLMClient` seam).

**Tasks:**
- **Probe:** extend `scripts/gemini_probe.py` — create / reference / delete a `cachedContent` on the
  active model id; record the result (supported or not) in the phase notes.
- **Lifecycle in `GeminiClient`:** create from `cache_prefix` + TTL; reference via `cached_content`;
  recreate on fingerprint change; best-effort delete of the stale object; any failure → implicit
  fallback, logged once per session.
- **Config:** `LUMI_GEMINI_EXPLICIT_CACHE` (off by default); TTL from the existing
  `LUMI_PROMPT_CACHE_TTL` (no new TTL knob).
- **Observability:** `latency_ms` added to every per-call cache-log record; explicit-cache events
  (`created` / `recreated` / `fallback`) logged with their cause; the cache report shows the
  explicit-cache hit continuity across gaps.
- **Docs:** PROMPT_OPTIMIZATION_III gains the measured before/after (post-pause TTFT with and
  without the explicit cache).

**DoD:** with the flag on and TTL `1h` on a Gemini profile, a reply **after a > 5-min pause** still
reads the full prefix from cache (`cache_read` ≈ the prefix on the first post-pause turn — no cold
re-prefill); a prefix change recreates the cache **once**, not per turn; an unsupported/erroring
model degrades to implicit with a single log line and the turn succeeds; `latency_ms` appears in
every cache-log record; **off → the request payload is byte-identical to today**; the
`{reply, emotion, intensity}` contract and the prompt text are untouched (the breakpoint marker
stays display-only).

**Tests:** unit — the lifecycle (create with `ttl=3600`, reference on subsequent calls, fingerprint
change → one recreate, stale delete best-effort); TTL mapping (`5m`→300 / `1h`→3600); failure →
implicit fallback (logged once, turn succeeds); `latency_ms` recorded (fake clock). Contract — off
→ no caches API call and an unchanged request payload; caching never alters the prompt text or the
emotion contract. Integration — a mocked Gemini caches API: pause → warm hit; prefix change → one
recreate. **No paid calls** (the probe is a manual dev script, not CI).

### v1.4 — Streaming replies (TUI) + sentence-chunked voicer

**Status:** ✅ Closed — released `1.4.0`–`1.4.1`.

**Goal:** Лілі's reply appears **as it generates** instead of after the whole turn — perceived TTFT drops from ~10 s to **~2–3 s** — and the local voicer speaks it **sentence-by-sentence** as it arrives. This is [LATENCY.md](features/LATENCY.md) **S3 (Phase A)** plus the **voicer half of S6 (Phase B)**; it is the prerequisite for the later live-voice loop. **Telegram is unaffected** (it is a complete-message channel — it keeps receiving the one finished record off the file bus), and the **emotion contract is untouched** (the prose streams; `{emotion, intensity}` is resolved and validated on completion, so the face updates when the stream ends). **Off by default → byte-identical.**

**Tasks:**
- **Phase A — the `LLMClient` streaming seam.** An optional `on_delta` callback / iterator on the client (Anthropic / Gemini / OpenAI all support SSE; **mock streams in tests**, no paid CI). Because the reply is **structured** (`{reply, emotion, intensity}` via Gemini `responseSchema` / Anthropic tool), stream the **prose** and resolve `emotion`/`intensity` **at completion** — the v0.3 gate still validates (unknown → `calm`, clamp). A **streaming `<think>` tag filter** routes the reasoning to the think-box and **never leaks a half-tag** into the shown reply. In a **tool-loop**, only the **terminal answer round** streams (intermediate rounds are tool calls). A **malformed / aborted stream degrades to today's blocking path** — the turn never dies. Gated on `LUMI_STREAM` (default off).
- **Phase A — TUI wiring.** Append deltas into the reply widget on the v1.2 non-blocking worker (off the UI thread); the emotion/face render fires on stream completion.
- **Phase B — sentence-chunked voicer.** The voicer speaks **per sentence** as text becomes available (a pure sentence chunker: ordered, never mid-word, flushes the tail). The **outbox record stays one complete reply** (single writer, FIFO) — so Telegram and the outbox contract are untouched; only the voicer's consumption is incremental.

**DoD:** with `LUMI_STREAM=on` the TUI renders the reply **incrementally** (first tokens ~2–3 s); the assembled streamed reply is **identical** to the blocking reply and `{emotion, intensity}` is parsed/validated at completion (contract unchanged); a **tool turn streams only its final round**; a **malformed/aborted stream falls back** to the blocking path and the turn completes; the voicer speaks **sentence-by-sentence** while the **outbox record remains a single complete reply** (Telegram byte-identical); **off (`LUMI_STREAM=off`, default) → byte-identical to v1.3** (payload, reply text, records).

**Tests:** unit — a **mock streaming client** emits deltas → the assembled reply equals the non-streamed reply and the emotion is parsed on completion; the **think-tag filter** never leaks a partial `<think>`/tag into the shown text; the **sentence chunker** splits into ordered whole sentences and flushes the tail. Contract — a **malformed stream** degrades to the blocking path (turn succeeds); the **outbox record is one complete reply** regardless of streaming (Telegram/​voicer bus unchanged); **off → identical output and records to v1.3**. Integration — a full streamed turn against the mock client with the file bus: TUI incremental, voicer chunks, one outbox record. **No paid calls** (all streams mocked). Depends on: v1.2 (the non-blocking worker the deltas append to), v0.14 (the voicer / outbox bus), v0.3 (the emotion gate that validates on completion).

### v1.5 — Fast turns: async POST + incremental store (the durable latency fix)

**Status:** ✅ Closed — released `1.5.0`–`1.5.1`.

**Goal:** a text turn **feels done the moment Лілі has answered**, not seconds later — the measured **4.5–6.5 s** of post-reply local work vanishes from what you feel, and it stays gone as the store grows. This is [LATENCY.md](features/LATENCY.md) **S1 + S2** shipped together (the "durable POST fix"): S1 hides the seconds behind a background queue, S2 makes the persist O(1) so there's nothing to hide and no crash-loss window. **No contract change** (`{reply, emotion, intensity}` and per-user isolation untouched); the core stays interface-independent — this is entirely behind the `Repository` seam and the turn's return path. Prerequisite instrumentation (**S0** — per-stage `pre_ms`/`llm_ms`/`post_ms` on the cache-log + a `/latency` read-out) lands as an immediate fix ahead of this phase so every change gets a before/after number.

**Tasks:**
- **S1 — async POST off the critical path.** `reply()` returns the validated `EmotionState` the instant `validate()` passes; everything after (the two `append_message`s, `_index_messages`, the closeness write) moves onto a **single ordered background worker queue**. The **next turn's prompt-build drains the queue** (ordering already forces this — the next prompt needs the prior messages persisted), plus **flush-on-exit / drain-on-session-close** so a clean shutdown loses nothing. Gated on `LUMI_ASYNC_POST` (default off → today's synchronous path, byte-identical).
- **S2 — incremental store behind `Repository`.** Replace the all-in-one 12.9 MB `store.json` rewrite-per-message with an **append-only path** — a JSONL message journal (the rest of the store persists on close/interval) or **SQLite** (the ARCHITECTURE-named next backend; `sqlite-vec` the named next step for the vectors). **The core does not change** — the swap lives entirely under the seam. A migration script + a `store.json` export keep back-compat; the staleness/isolation invariants carry `user_id` through unchanged.
- **S2b — the vector store on SQLite (the bigger disk/RAM hog).** `store.vectors.jsonl` is **~450 MB** and — worse than `store.json` — **loads entirely into RAM at startup** and is appended per turn (POST-path). Move the `VectorStore` (already behind `Repository`) to a **SQLite table** keyed by `user_id`, the vector stored as a **float32 `BLOB`** (not JSON-text floats → **~4–8× smaller on disk**, no full-file load, incremental `INSERT` per message, and pruning becomes a plain `DELETE … WHERE ts < ?`). App-side cosine stays (brute-force is instant at this scale); **`sqlite-vec`** (the KNN index) is reserved for later/at-scale/server. A migration re-packs the existing `.jsonl` into rows **without re-embedding** (no paid Voyage re-index). Same `search_vectors(…, kind=…)` contract + per-user isolation; the `Embedder` seam untouched.
- **S0 (immediate, pre-phase).** `pre_ms`/`llm_ms`/`post_ms` (+ `think_chars`) on the per-call cache-log record + a `/latency` read-out.

**DoD:** with the async post on, `reply()` returns in **≤ the model-call time** (the POST no longer blocks — the emotion renders immediately); the next turn's prompt still carries the previous turn's messages (queue drained at prompt-build); a clean close/exit drains fully (no lost turn); with the incremental store, one message **persists in O(1)** (no full-file rewrite) and the per-message persist cost **no longer grows with history**; the vector store persists incrementally too (a per-message `INSERT`, no full `store.vectors.jsonl` rewrite/reload) and its on-disk size drops **~4–8×** (float32 `BLOB`), with the migration re-packing existing vectors **without re-embedding**; the `Repository` contract + per-user isolation are unchanged (contract test); **off (`LUMI_ASYNC_POST`, default) → byte-identical to v1.3**; `/latency` shows the per-stage split.

**Tests:** unit — the ordered queue (FIFO, drain-on-demand, drain-on-exit); the incremental `Repository` impl passes the **same contract tests** as the JSON store (round-trip, isolation, clear/forget) — a fake clock, no real sleeps; the SQLite `VectorStore` passes the **same `VectorStore` contract tests** as the JSONL one (add/search/`kind` scope/isolation/reset) + a migration round-trip (`.jsonl` → rows → identical search results, no re-embed). Contract — off → the synchronous path and the store file are byte-identical; the async path's next-turn prompt equals the sync path's (drain correctness). Integration — a full turn returns before the (mocked, delayed) persist completes, then the record lands; a simulated mid-window abort loses at most the un-drained turn and the next start recovers; per-stage timings recorded. **No paid calls.** Depends on: v0.2 (the `Repository` seam + user-scoping), v0.16/0.17 (the embed/index path the queue defers), v0.3 (the emotion gate that still validates before return).

### v1.6 — Voice mode: mode text / mode voice on OpenAI Realtime (redefined)

**Status:** ✅ Closed — released `1.6.1`–`1.6.3` (the sub-phases); the unbuilt remainder moved to v6.14.

**Goal:** Лілі gains a **live spoken conversation** without becoming a second agent. Two interaction modes: **`mode: text`** — today's TUI, byte-identical, the default and the fallback — and **`mode: voice`** — microphone → **OpenAI Realtime** → speaker with natural turn-taking and barge-in, where the **realtime model IS her voice brain**, wearing the same persona, memory and state the text mind wears. Two brains, picked per moment by a **classifier**: **`gpt-realtime-2.1-mini`** (everyday, default) and **`gpt-realtime-2.1`** (deep — loaded/emotional moments, hard asks). One mind across modes: voice turns persist as ordinary `Message` records (the same `Repository`, per-user isolation), the emotion contract survives via the **`set_state` realtime tool** (the v0.3 Anthropic pattern — realtime has function calling, not structured outputs), and the classifier reads **his words, never her mood — never competence**. All local phases run on **headphones** (no AEC is built; echo cancellation arrives free with the v6.14.3 web client). The voice is a **config choice** (`LUMI_REALTIME_VOICE`, set before the session's first audio — immutable after). Projected cost at current volume: ~$40/mo all-mini, ~$65/mo routed (vs ~$137 for the chained Gemini+Deepgram+ElevenLabs stack). Full design: [VOICE_MODE.md](features/VOICE_MODE.md) (foundation: [REALTIME_VOICE_MODE_SET.md](features/REALTIME_VOICE_MODE_SET.md)). The old **model-roles** phase is **superseded** ([MODEL_ROLES.md](features/MODEL_ROLES.md) — its classifier/stickiness design lives on here; text-register routing may return later as a cost lever, unscheduled). This phase absorbs [LATENCY.md](features/LATENCY.md) **LAT-4/S6** (live voice): the ≤2.5 s first-audio DoD is inherited and beaten (sub-second on realtime-as-brain). Depends on: v1.4/v1.5 (shipped), v0.3 (the emotion gate), v0.41 (the `classifier` role in profiles).

**Sub-phases (each releasable as `1.6.x`):**

- **v1.6.1 — The live prototype (first, before any framework).** A standalone dev probe — `scripts/realtime_probe.py`, the `gemini_probe` pattern: mic ↔ WebSocket ↔ speaker on **`gpt-realtime-2.1-mini`**, **no tools, no classifier, no persistence — pure context only** (the session `instructions` are a one-shot snapshot of Лілі's assembled system prompt: canon + memory + mood, dumped via the core prompt builder). Headphones. **Manual + paid, never CI.** *DoD:* a real spoken conversation with Лілі's persona; first-audio latency measured; the event shapes (transcript/audio/VAD) recorded back into VOICE_MODE.md. ✅ **RAN 2026-07-28 (three sessions, flagship): latency GO (median 1.25–1.37 s for the full loop), voice NO-GO (American accent — better after the no-tags fix, still below her ElevenLabs voice → the ElevenLabs hybrid is the primary voice-identity candidate), persona PARTIAL (memory/canon carry through; the text-protocol tags leaked into speech — fixed). Details: VOICE_MODE.md §7.**
- **v1.6.2 — Voice mode in the TUI: the chain-WS stack productized (Core stays the brain, on the talking register).** The measured A/B/C/D winner (VOICE_MODE §7: **Deepgram WS → `gemini-2.5-flash` structured → ElevenLabs — 1.23 s median over 32 turns, her voice, «прекрасно»**) becomes `mode: voice`. `/mode-set text|voice` + `LUMI_MODE_SET` (default `text`); an **in-TUI live loop** (asyncio Deepgram WS + `sounddevice`; the probe's `UtteranceTracker` **phrase-hold** — an un-punctuated `speech_final` waits for the continuation or the `UtteranceEnd` backstop — promoted into `/voice` with tests; headphones, no AEC). Every committed utterance runs **exactly one `Core.reply()`** on the **talking register** — the voice-mode reply config: reasoning/think OFF for the turn, the profile's `voice` brain tier (default `gemini-2.5-flash`), the streamed structured reply — so the emotion contract, closeness, RAG, memory writes and the v1.5 async post-turn queue apply **unchanged** (one mind, one memory path). The reply streams **sentence-by-sentence into ElevenLabs** (her voice, pcm stream, the lossless speaker buffer, `StreamTagFilter` + the `speakable` Latin-vs-Cyrillic gate before TTS). **Barge-in:** a Deepgram interim while she is playing → clear the speaker buffer + drop the queued sentences — **playback only, never the committed turn**. *DoD:* a live spoken conversation in the TUI with her voice and full memory/persona; typed input + slash commands still work in voice mode; every failure (key/WS/TTS/mic) degrades to a readable text-mode line; **`LUMI_MODE_SET=text` (default) → byte-identical**. *Tests:* fake Deepgram transport (scripted `Results`/`UtteranceEnd`), mock TTS, phrase-hold + barge-in + `speakable` contracts, one-reply-per-utterance, voice turns persist through the one `Repository` path. **No paid CI.** (The OpenAI-Realtime transport MVP this slice replaces — REALTIME_VOICE_MODE_SET.md Phases 1–3 — remains the design ancestor.)
- **v1.6.3 — Voice polish: felt latency, emotion in the voice, resilience, observability (REDEFINED — the second live-use round).** Four measured gaps from daily v1.6.2 use. **(1) Felt latency — the first-clause cut:** the FIRST spoken chunk of a turn splits at a clause boundary (comma/dash) or ~N words (`LUMI_VOICE_FIRST_CLAUSE_WORDS`) instead of waiting for the full first sentence — the probes measured ~0.3–0.65 s sitting in that wait; later chunks stay whole sentences (prosody). **(2) Emotion-colored delivery:** the talking register currently synthesizes every sentence NEUTRAL — the turn's emotion must bias `voice_settings_for` (the v0.14 voicer mechanism): the previous turn's validated emotion colors the stream as it plays, the new state takes over once validated. **(3) WS resilience:** a dropped Deepgram socket now kills voice mode instantly → auto-reconnect with backoff (`LUMI_VOICE_RECONNECT`, default 3 attempts), a readable "reconnecting…" note, degrade to text only after retries exhaust; the mic stays open throughout. **(4) Observability:** the probes' per-turn stage line (endpoint → llm first → tts first) as a dim line per spoken turn + a voice section in `/latency` + **Gemini prices in `core/usage.py`** so voice turns cost correctly in the usage ledger. *DoD:* first audio measurably earlier on multi-clause replies; her voice carries the emotional state; a WS drop recovers without leaving voice mode; every spoken turn's stages visible; text mode untouched (off-pin byte-identical). *Tests:* clause-cut boundaries (never mid-word, min-length guard), emotion plumb-through (mock TTS records settings), scripted reconnect (fail-then-succeed connector), pricing table; no paid CI.
- **Moved to v6.14 —** the unbuilt remainder of the original voice-mode design (realtime-as-brain on mini, the classifier + two-model set, realtime tools / web client / GPT-Live) now lives in **v6.14 — Voice mode II**, at the end of v6. v1.6 closes with v1.6.1–v1.6.3 shipped.

**Tests (phase-wide):** every Deepgram/ElevenLabs interaction behind a **fake transport** / mock TTS in CI (scripted `Results`/`UtteranceEnd`, recorded TTS settings); contract — the emotion gate validates every spoken turn, voice turns persist through the one `Repository` path, per-user isolation holds, **`LUMI_MODE_SET=text` (default) → byte-identical**. **No paid calls in CI** (the v1.6.1 probe is manual, like `gemini_probe`). The OpenAI Realtime + classifier tests move with their slices to v6.14.


## v2 — Client/server split: her brain on the server, the TUI a thin client

**Status:** ✅ Closed — `2.1.0`–`2.12.3`.

> **✅ Complete (2026-11-15).** v2.1 – v2.12 all shipped: the last release is **2.12.3** (2026-11-14), and prod runs it
> on the Linux box, with the Mac prod client on the same tag. Deferred out of v2: inline pictures in the window
> (→ v7.3); the admin alert bot and LUMI-265's live checks (the owner's, whenever). Next: **v3 — Agora**.

Split Лілі into a **server** (wrapping `core`) and a thin **TUI client** — one user, one session, one connection — then move the server onto the always-on home **Linux box**, the Mac TUI connecting over the network. Pulled out of the old server-platform version into its own version because the win is immediate and structural: everything that today lives *in the TUI because the TUI is the only brain* — the v0.42 scheduler, the fast tick (needs/inner-life time), the thought-stream triggers — moves into the server process, so on an always-on host **her time finally flows continuously**; the Telegram daemons + file bus deploy beside the server, so Telegram stops needing a running TUI at all. Mac-local peripherals (voicer/dictator speakers+mic, the viewer window, the v1.6 in-TUI voice mode) stay client-side; **voice mode over the remote split is explicitly deferred** (mic and brain sit on different machines — revisit after this version). The core does not change — the server is a thin transport over the same `reply(...)` contract; access stays **closed** (a client token, LAN/Tailscale only — no public exposure); the platform growth (security hardening, multi-user, web, admin) remains **v7**. Built as a **ladder of releasable steps** — prod & dev split (v2.1) → the skeleton (v2.2) → the live turn (v2.3) → pushes & state (v2.4) → the brain moves (v2.5) → the Linux deploy (v2.6) → the deployment pipelines (v2.7) → Lumi in Docker (v2.8) → settings as files (v2.9) → the admin panel: watch (v2.10) → the admin panel: configure (v2.11) → the pywebview client (v2.12) — after any step everything still runs, just not everything has moved yet; more phases may follow as the split settles. Depends on: v0 (core, memory, user-scoping, the emotion contract), v1 (streaming — the API must carry it).

### v2.1 — Prod & dev: two Лілі, one codebase

**Status:** ✅ Closed — released `2.1.0`–`2.1.1`.

**Goal:** the Лілі he lives with stops running from the development working tree — a **prod** instance (installed from the last release tag, carrying the real memory) and a **dev** instance (the working tree, its own disposable data) run side by side and can never touch each other's data.

Today the daily Лілі runs from the very folder being developed — one careless edit away from her real memory. The split is config, not convention: an explicit **data root** (`LUMI_HOME`; unset → the in-repo `.lumi`, exactly today's behavior) and an **environment name** (`LUMI_ENV=prod|dev`) shown as a **badge in the TUI status line together with the running version** (`prod v2.1.0` — the `VERSION` file of the checkout), so there is never a doubt which Лілі is listening or what she runs. **Prod home** (e.g. `~/lumi/prod`): the `app/` checkout at the release tag, its venv, its own `.env`, its own `data/` root and a `backups/` folder — the live store/journal/sandbox **migrate into `data/` once, after a backup**. **Dev** stays the working tree with test data and the cheap/mock profile by default. A **guard** refuses a `prod` data root from a dirty/untagged tree (readable error, overridable deliberately, never silently). Updating prod = one **update script**: stop → tar-backup `data/` into `backups/` → `git checkout <tag>` → reinstall into the venv → **warn** about `.env.example` keys missing from the prod `.env` (never editing it) — data and config untouched by every update (the existing `/release-version` discipline, now with a place to land). This split is also what the server will inherit: v2.6 deploys **both** instances, v2.7 pipes code into them.

**Tasks:**
- `LUMI_HOME` (data root; unset → in-repo `.lumi`, byte-identical) + `LUMI_ENV` (badge in the status line).
- The guard: a `prod` root under a dirty/untagged tree → a readable refusal.
- The update script (stop → backup → checkout tag → install → env-key warning; moves code, never data/config).
- A one-page prod install/update guide (operator style); the one-time migration of the live data, backup first.

**DoD:** prod (on the tag, with the real memory) and dev (on the tree, test data) run side by side the same evening; neither opens the other's root by accident; the badge always says which one it is; editing the tree never moves prod.

**Tests:** unit — the guard (env/root/tag mismatch → refusal), the badge; contract — everything unset → today's paths and behavior, byte-identical (pinned).

### v2.2 — The skeleton: pure server, TUI client & CLI utility (local, blocking)

**Status:** ✅ Closed — released `2.2.0`.

**Goal:** the smallest split that runs daily — a server process wrapping `core`, the TUI in **client mode** against it, and a CLI to manage it; one machine, one user, one session, **blocking turns**.

A server process wraps `core` and exposes `reply(...)` + the slash commands over a local HTTP API behind the **client token**. The commands first become a **command layer in the core** (`core/commands.py`, LUMI-211 — the owner's decision): each returns a `CommandResult` (text + a semantic kind + the confirm/turn protocols) that any client renders, so the TUI now and the pywebview client (v2.12) later share one implementation; the in-process TUI maps each kind to the exact look it always had, so command output stays unchanged too. The TUI gains `LUMI_SERVER=on` — same widgets, turns and commands over the API, no in-process `core`; **off (default) → the in-process path, byte-identical (pinned)**. Turns are **blocking only** (the `LUMI_STREAM=off` path that already exists) — streaming and pushes arrive in v2.3–v2.4. Features the server mode can't host yet (the scheduler, the Telegram bridge, voice, dictation) **degrade to a readable "not yet in server mode" line** (the TUI rule) instead of breaking; in-process mode keeps them all.

**Tasks:**
- The command layer: the core-state slash commands move into `core/commands.py` (`run_command` → `CommandResult`); the client-bound ones (`/mode-set`, `/web`, `/image`, `/new`) stay in the clients.
- The server process: `reply(...)` + the command layer + session lifecycle, single-session, the client token on every request.
- TUI client mode (`LUMI_SERVER=on`); off → in-process, byte-identical (pinned).
- The **CLI management utility**: run/status the server, view/clear the owner's memory, switch model/canon and config.
- Storage stays behind the same `Repository`, **server-side only** — the client never touches the disk.
- Unsupported-in-client-mode features degrade readably (scheduler, bridge, voice, dictation).

**DoD:** a full blocking conversation + slash commands run through the server from the TUI client; the CLI manages the server; one user, one session, no web; `LUMI_SERVER=off` (default) → byte-identical.

**Tests:** contract — the server API mirrors the core contract (and requires the client token); off → byte-identical (pinned); unit — client/server (de)serialization, the CLI commands; integration — a full turn + each command family over the API against the mock model.

### v2.3 — The live turn: streaming over the socket

**Status:** ✅ Closed — released `2.3.0`.

**Goal:** client mode feels like v1.4 again — the reply streams token-by-token over a WS/SSE channel, the think-box fills live.

A socket channel beside the HTTP endpoints; the v1.4 streaming seam feeds it; the emotion is still validated **on completion** (the contract untouched); a malformed or dropped stream **degrades to the blocking v2.2 path**; the client reconnects cleanly. Depends on: v2.2.

**DoD:** streamed replies + a live think-box in the TUI client; a dropped socket degrades readably and reconnects when the server returns; the blocking path remains the fallback.

**Tests:** a fake socket transport (scripted deltas) — the assembled reply equals the blocking one, the emotion parsed at completion; drop → degrade → reconnect; **no real network in CI**.

### v2.4 — Pushes & state: the API a face can live on

**Status:** ✅ Closed — released `2.4.0`.

**Goal:** the server can **speak first** and **describe her state** — everything a richer client (v2.12) will need, proven on the TUI client first.

Proactive turns push over the socket (a surfaced thought reaches the connected client unasked — the v9.2 open-loop mechanism's local ancestor); a **state event** rides each turn — `{emotion, intensity, theme}` — and mood resolution / closeness level / style are **pushed on change**. The face stays a **client-side** concern (local packs, v2.12) — **no face files ever cross the API**. Depends on: v2.3.

**DoD:** a surfaced thought arrives unasked in the TUI client; every turn carries the state event; the status line in client mode updates from pushes alone.

**Tests:** a scripted push through the fake transport; the state-event fields; contract — no face assets on the API.

### v2.5 — The brain moves: scheduler, ticks, thoughts, Telegram beside the server

**Status:** ✅ Closed — released `2.5.0`–`2.5.1`.

**Goal:** her time lives in the **server process** — the TUI becomes a pure window.

The v0.42 scheduler, the fast tick (needs/inner-life time) and the thought-stream triggers move from the TUI into the server (the same modules, a new host); the Telegram daemons + the inbox/outbox file bus deploy **beside the server** (one filesystem with the brain); the v2.2 "not yet in server mode" notes disappear one by one. Quiet hours and day caps unchanged. Depends on: v2.4 (a fired thought needs the push channel to reach a connected client).

**DoD:** with no client connected, a scheduled thought fires server-side and reaches Telegram; opening the client shows what happened meanwhile; in-process mode still runs everything as today.

**Tests:** the scheduler/tick suites re-run against the server host (same contracts, same quiet-hours/caps); bridge pointers advance server-side; in-process behavior unchanged (pinned).

### v2.6 — Remote: the Linux deploy

**Status:** ✅ Closed — released `2.6.0`.

**Goal:** the server runs on the always-on home **Linux box** as a service; the Mac TUI connects over the network; Лілі is always on.

Two systemd units — the **prod and dev instances** (the v2.1 split carried to the box: two ports, two data roots, two `.env`s) — + an operator guide (the TELEGRAM_SETUP.md style); the client token required on every connection; reachable over **LAN/Tailscale only** — no public exposure, no TLS yet (that's v7.1); `/latency` learns the **network hop** (client→server time shown separately); logs and state live on the server host; the Mac client never touches the server's disk. **Her real memory does not move yet:** the box's **prod** unit is installed with an empty data root and stays stopped; the Mac prod (`~/lumi/prod`, v2.1.1) keeps running until the prod migration (done 2026-10-20 — see v2.7). The manual checks run on the box's **dev** instance. Depends on: v2.5.

**DoD:** on the box's **dev** instance: a full conversation from the Mac TUI to the Linux server; a scheduled thought reaches Telegram with no client connected anywhere; a client reconnect resumes cleanly; killing the client changes nothing server-side. The prod unit is installed and enabled-ready, its data root empty.

**Tests:** the client over a fake transport (connect/reconnect/auth-failure); contract — the client reads server state only through the API; **no real network in CI** (the deploy itself is a manual DoD check).

### v2.7 — Deployment pipelines: CI, auto to dev, promoted to prod

**Status:** ✅ Closed — released `2.7.0`–`2.7.1`.

**Goal:** code reaches the box by pipeline, not by hand — **CI** on every push; a push to `main` deploys the **dev** instance automatically; a release tag, **explicitly confirmed by the owner**, promotes **prod**; and a turn never hangs behind a slow model.

**CI first** — the repo has none yet: GitHub Actions run `ruff` + `pytest` on every push and pull request (the mock model, no paid calls, no prod data); `main` stays green. **A pull-based deploy agent on the box** (owner, 2026-10-20 — the repo is public, so no self-hosted runner and no deploy secrets in GitHub; the box reaches out, nothing reaches in): a systemd user timer polls GitHub. A new commit on **`main`** with a green CI → the agent updates the **dev** instance (fetch, checkout, `uv sync --frozen --all-extras`, restart) and runs a **post-deploy smoke** (health, the state, the deployed version, the services up for a minute, no new error in the log — no paid call); a failed smoke rolls dev back to the previous commit and stops the line. A new **release tag** → the agent **waits for the owner's confirmation** (a command on the box — `deploy_agent.py confirm v2.7.0`) → promotes prod the same way; her data is archived before each promotion and every release tag stays in the checkout, so **rollback is one command** (`deploy_agent.py rollback prod`); a failed smoke rolls prod back — never half-updated. **The branch model** (owner, 2026-10-20): work lands on `v2-dev` as today and is **merged into `main`** to reach the box's dev (the first merge catches `main` up); release tags as today. **Deploys move code, never data or settings.** **A bounded turn** (v2.6 review #4, owner-approved for v2.7): one deadline across the stream, the blocking fallback and the retries (≈180 s) ends a stuck turn with a readable line, so a line typed meanwhile (a slash command included) waits **at most that deadline** — the server serves one request at a time by design (v2.2), so a command can't overtake a running turn. **The prod migration is already done** — 2026-10-20, owner-triggered: the Mac prod (v2.1.1) copied to the box's `~/lumi/prod` at v2.6.0, the Mac prod now its client (`LUMI_SERVER=on`) and its `data/` the untouched fallback (+ the pre-move archive on both machines); this phase verifies it and documents the rollback in [docs/PROD_SETUP.md](../docs/PROD_SETUP.md). The Mac viewer portrait no longer follows prod — the owner accepted the gap until the v2.12 window (her face photos keep reaching Telegram). Depends on: v2.6. Containers come next (v2.8); TLS, dependency/secret scans and the fuller hardening stay **v7.1**.

**DoD:** CI green on every push; a merge into `main` → the box's dev runs it within minutes, the smoke green; a tag + the owner's confirmation → prod updated; rollback is one command and is rehearsed once; a failed smoke leaves prod untouched (dev rolled back); no secret ever appears in CI output; a turn behind a hanging model ends within the deadline with a readable line, and a command typed meanwhile runs right after it. **The migrated prod verified:** today's `/mood`, something old recalled, a Telegram reply, a scheduled thought with the Mac off; the Mac prod a client, its `data/` untouched.

**Tests:** the CI workflow linted; the agent's decisions as pure functions over fixtures (a new green commit? a new tag? confirmed? the smoke passed → keep, failed → roll back); the smoke script against a local server (mock model); contract — the deploy path writes no data root and no settings file; the bounded turn — a fake model that hangs → the deadline fires across the stream, the fallback and the retries (an injected clock), a thought on another thread keeps its own budget, the server answers the readable 502. **No paid calls and no prod data in CI.**

### v2.8 — Lumi in Docker: one image, a compose project per instance

**Status:** ✅ Closed — released `2.8.0`.

**Goal:** Lumi runs on the box as **Docker containers** — one image for every process, a compose project per instance — the matrix-agora pattern (its images live on GHCR and run on the same box), replacing the v2.6 systemd user units.

A `Dockerfile` (Python slim + uv, `uv sync --frozen --all-extras`, ffmpeg, a non-root user, the code at `/app`, a `HEALTHCHECK` on `/v1/health`) builds **one image**; CI builds it on every push to `main` (`ghcr.io/ichmaster/lumi:edge`) and on a release tag (`:vA.B.C` + `:latest`), pushed to GHCR with the workflow's own token — no extra secrets. Per instance a compose project (`lumi-prod`, `lumi-dev`) runs three services from that image — `server`, `telegram-inbound`, `telegram-outbound` — sharing the instance's **data root as a bind mount** (`~/lumi/<instance>/data:/data`, `LUMI_HOME=/data`; the file bus needs one filesystem) and its settings (`env_file`); `restart: unless-stopped`; a `stop_grace_period` long enough for the session close (`docker compose stop` = SIGTERM = Ctrl+C, v2.6); the port **published on the LAN address only** (`192.168.1.197:8765:8765`, the ufw rule unchanged). Inside the container the server binds `0.0.0.0`: the bind guard gets a **container mode** (set by the image) where exposure is the publish rule's job; the env guard trusts the **version baked into the image** (no git checkout inside) instead of a clean tagged checkout. The v2.7 agent switches from `git` + `uv sync` + `systemctl` to `docker compose pull && up -d` (dev: the green commit's `:sha-<short>` — immutable, so the previous one is a rollback target; `:edge` moves with it; prod: the confirmed tag) and keeps its smoke and rollback (the previous image tag). The v2.6 units are retired. **An image moves code only** — data and settings stay on the host. Depends on: v2.7.

**Tasks:**
- `Dockerfile` + `.dockerignore`; the container mode for the bind guard and the env guard; the image's version label.
- The compose projects (prod, dev): three services, the bind-mounted data root, `env_file`, the LAN-only publish, health checks, the restart policy, the grace period.
- CI: build + push to GHCR (`:edge` on `main`, the tag on a release).
- The v2.7 agent deploys images (pull, up, smoke, roll back to the previous tag); the systemd units retired.
- Moving both instances from units to containers (owner-run on the box: stop the units, `compose up`, verify) — the data roots untouched.
- Docs: `docs/LINUX_DEPLOY.md` rewritten for containers; `docs/SERVER_STATUS.md`.

**DoD:** both instances run as containers on the box (`docker ps`: the prod and dev servers + their Telegram daemons); a merge into `main` → the dev containers on the new commit's image (`:sha-<short>`, where `:edge` also points) within minutes; a confirmed tag → prod on that image; `docker compose stop` closes her session (summary + facts) like Ctrl+C; a killed container comes back by itself; every deploy leaves the data roots and settings untouched; the v2.6 units disabled.

**Tests:** CI builds the image (no paid calls); a container smoke in CI — the image starts the server with a test config and answers `/v1/health`; unit — the container-mode bind guard and env guard; contract — the compose files bind-mount the data root, publish only on a LAN address and carry no secret (settings through `env_file` only).

### v2.9 — Settings as files: `.env` → YAML, one schema

**Status:** ✅ Closed — released `2.9.0`.

**Goal:** every setting of an instance lives in readable, validated **YAML files** described by **one typed schema** — the foundation the admin panel (v2.10–v2.11) reads and writes.

Today each instance is a ~28 KB `.env` (about 205 `LUMI_*` knobs + 9 API keys) plus the authored `core/models.toml` and `core/schedule.toml`. They move to `~/lumi/<instance>/settings.yaml` (every non-secret knob, grouped) + `secrets.yaml` (`0600` — the API keys, the bot token, the server token); the dev tree keeps both at the repo root, gitignored. One schema names each setting's key, type, default, group, description, `secret` and `restart` flags, allowed values and its `LUMI_*` alias; the loader, the example files, `lumi-cli` and the panel all read it. Precedence: default < YAML < the process environment (a `LUMI_*` variable still wins — tests, systemd overrides, emergency hatches); `.env` stays readable for one release as a deprecated layer, then goes. The TOMLs become `core/models.yaml` / `core/schedule.yaml`, overridable per instance. Design: [ADMIN_PANEL.md](features/ADMIN_PANEL.md). Depends on: v2.8 (both instances as containers on the box — settings reach them through `env_file`).

**Tasks:**
- The settings schema (one typed model over every knob) + a YAML loader with the precedence above; readable validation errors naming the key and the allowed values.
- `settings.example.yaml` + `secrets.example.yaml` generated from the schema (replacing `.env.example`); `core/models.yaml`, `core/schedule.yaml` (the TOMLs converted, instance overrides allowed).
- `scripts/env_to_settings.py` — `.env` → `settings.yaml` + `secrets.yaml`, a dry-run diff first, unknown keys reported, the old file kept as `.env.migrated`.
- `lumi-cli config get | set | validate` (secrets masked on every output); the env guard, the bind guard and every `LUMI_*` consumer read through the new loader.
- Docs: the operator guides switch from `.env` to the YAML files.

**DoD:** both instances on the box run from `settings.yaml` + `secrets.yaml` with no `.env`; a setting changed with `lumi-cli config set` is validated (a wrong value refused with the allowed ones) and takes effect after a restart; no secret appears in any CLI output or log; the dev tree runs the same way.

**Tests:** unit — the precedence (default < YAML < env), every field's validation, the migration (a fixture `.env` → the two files, unknown keys reported); contract — the schema ↔ the example files ↔ the loader (every field documented, every example key known, no secret in `settings.yaml`); the existing config tests pass through the new loader.

### v2.10 — The admin panel: watch

**Status:** ✅ Closed — released `2.10.0`.

**Goal:** **one web panel** on the box shows **both instances, prod and dev** — health, uptime, daemons, tokens, cost and latency — and can start, stop and restart their services.

A separate container, `lumi-admin` (one per box, its own compose project — like matrix-agora's panel), published on the LAN only on its own port (8767) with its own admin token and a ufw rule for the home subnet; an instance registry (`~/lumi/admin/admin.yaml`) names each instance's root, server URL and units — **only the box's two, prod and dev** (the Mac's dev tree is not a panel instance; owner, 2026-10-20). It **never runs the core and never writes a data root**: it reads the ledgers and logs (the data roots mounted read-only), asks each server over its API, and drives the containers through the **Docker API** (`docker.sock` — root-equivalent on the box, hence LAN-only + its own token). The UI is static HTML/JS + a FastAPI JSON API (the matrix-agora panel pattern; charts as inline SVG), an instance switcher, prod in red. Pages: **Overview** (up/down, version / image tag, uptime + restarts, model, today's mood + theme and whether it completed, turns today, errors in 24 h, data-root size; the box's uptime/disk/load/memory); **Health checks** (named checks green/amber/red with history — server health, state, the mood complete, the last model call and recent model failures/timeouts, the Telegram daemons + bus pointer lag, the scheduler's last firing vs due, disk, the env marker — polled every minute, **no paid call**: a "probe the model" button is opt-in); **Services** (each instance's containers: state, since, restarts; start/stop/restart, prod behind a typed confirmation); **Usage** (tokens and estimated cost per day/model/kind from `cache-log.jsonl` + `usage-ledger.jsonl`, cache hits, turn latency median/p95 with PRE/MODEL/POST, the slowest calls; prices from a machine-readable `core/pricing.yaml`); **Logs** (tail + filter `lumi.log`, the daemons' logs, each container's log). Design: [ADMIN_PANEL.md](features/ADMIN_PANEL.md). Depends on: v2.9.

**Tasks:**
- `admin/` — the FastAPI app + the static UI; the instance registry; the admin token; its image + compose project.
- Readers over the data roots (read-only): the ledgers → usage/cost/latency aggregates; the logs → errors and model failures; `schedule.state`, the bus pointers, today's mood.
- The health-check runner (every minute, `health.jsonl` history) and the check set above.
- A container seam (`status`/`start`/`stop`/`restart` per service) — the Docker API on the box, a fake in tests; prod actions need a typed confirmation.
- `core/pricing.yaml` from `docs/MODEL_PRICING.md`; the operator section in `docs/LINUX_DEPLOY.md` (install, port, ufw, token).

**DoD:** from the Mac, the panel shows prod and dev side by side — health checks, uptime, today's tokens and cost, latency; a stopped dev container is seen and started from the panel; a prod restart asks for the confirmation and then happens; a failing check (e.g. the dev server stopped) turns red within a minute and back to green after; the panel never writes a data root and makes no paid call.

**Tests:** unit — the ledger aggregates (tokens, cost, latency percentiles) over fixture JSONL, each health check over fixture state, the prod-confirmation rule; integration — the admin API over a fake container runner and two fixture instances; contract — the admin token on every route, no write path into a data root, no secret in any response. The browser UI is a manual DoD check.

### v2.11 — The admin panel: configure

**Status:** ✅ Closed — released `2.11.0`.

**Goal:** every setting of either instance is **changed from the panel** — validated, shown as a diff, applied with the restart it needs, reversible — with prod guarded and secrets write-only.

The **settings editor** generates forms from the v2.9 schema, group by group (the current value, the default, the description, "needs a restart"); a save is validated, shown as a diff and applied atomically, restarting what needs it; prod adds a typed confirmation. **Secrets are write-only**: the panel shows set/unset and the last four characters, sets/rotates/clears them, and the API never returns one. **History & rollback**: each apply keeps the previous file (`~/lumi/<instance>/config-history/`), one click restores it. **Schedule & model profiles** are edited as the instance's overrides. **Promote dev → prod** copies a setting tried on dev (diff + confirmation). An **audit log** records every admin action (never a secret value). **Alerts**: a failing prod check or a failed unit sends the owner one Telegram message, and one when it recovers (rate-limited) — through a **dedicated admin bot** (its own token; never her prod or dev bot). Design: [ADMIN_PANEL.md](features/ADMIN_PANEL.md). Depends on: v2.10.

**Tasks:**
- The editor (schema-driven forms, validation, the diff, the atomic write + the needed restart); the secrets editor (write-only, masked).
- The config history + one-click rollback; the schedule and model-profile editors; promote dev → prod.
- The audit log (`~/lumi/admin/audit.jsonl`) and its page; the alerts (a dedicated admin bot, rate-limited, recovery notice).

**DoD:** a dev setting changed in the panel takes effect (the restart done for you) and is rolled back with one click; a prod change shows its diff, asks for the confirmation and applies; a rotated secret works and is never shown again; every action is in the audit log without a secret value; stopping prod's server sends one Telegram alert and its restart one recovery message.

**Tests:** unit — the diff, the atomic write, the history/rollback, the secret masking, the alert rate limit; integration — an edit → validate → apply → restart through the fake container runner, a rollback, a dev → prod promotion; contract — no secret ever in an API response or the audit log, an invalid value never reaches a file.

### v2.12 — pywebview client: chat + face in one window

**Status:** ✅ Closed — released `2.12.1`–`2.12.3` (the sub-phases).

**Goal:** a second thin client of the v2 server — a native desktop window (pywebview/WebKit) that for the first time joins the **chat and her face in one window**, consuming exactly the API v2.3–v2.4 proved on the TUI client.

Two layers, no Лілі logic in either: a **tiny Python shell** (`desktop/` — `python -m desktop`, `./lumi-desktop`; reads the server URL + client token from the tree's `settings.yaml` / `secrets.yaml`, runs a **local proxy** on `127.0.0.1` and opens the window onto it) and a **static UI** (`desktop/ui/` — `index.html` + `app.js` + `style.css`, no bundler, no node) that speaks HTTP/SSE to the server **through that proxy** — relative `/v1` URLs, the token added by the proxy, never in the page. *(Reconciled 2026-11-14: the server sends no CORS headers, so a page in pywebview can't call it directly — the owner chose the local proxy over CORS or serving the page from the server; `desktop/`, not `webview/`, because a `webview` package would shadow pywebview's own; settings files, not `.env`, removed in v2.10. The design is the owner's Claude Design handoff in `design/v2.12/`, with an English interface.)* The UI renders the streamed reply, a collapsible think-box, the status line (mood / closeness / style), v0.24 `send_image` photos inline, and markdown. **The face stays local, beside the client** (like the v0.7 viewer today): the client ships/points at its own `faces/` pack, the v2.4 state event carries **`{emotion, intensity, theme}`**, and the **Python shell picks the portrait with the existing `viewer.face.face_for`** over the local pack (the v0.11 wardrobe/no-repeat logic reused as a module, never ported to JS) and hands the file to the page; no face assets ever cross the network, and the `face.txt` viewer stays untouched as the fallback (in-process only: with a remote server the Mac viewer gets no face state — v2.6 review #3). **This is where her portrait follows a remote server again** — the owner chose to wait for this window rather than an interim fix (2026-10-20). **Strategic seed:** `desktop/ui/` is lifted into the v7.3 web client later — only serving and auth change. Boundaries: voice/dictation stay in the TUI client (`sounddevice` is its process); the TUI remains a full peer client; `pywebview` is an optional dependency; off by default (it is just "which client you launch" — the server does not know or care). Depends on: v2.4.

**Sub-phases (each releasable as `2.12.x`):**

- **v2.12.1 — The chat.** The shell + the page: connect with the token, send a turn, render the streamed reply + proactive pushes, slash commands pass through as today, reconnect cleanly; errors degrade to a readable line (the TUI rule).
- **v2.12.2 — The face & state panel.** The portrait + emotion caption beside the chat (the v2.4 state event → the shell's local pick), the status fields from the on-change pushes, the think-box. *(Reconciled 2026-11-14, the owner's decisions: the shell picks with the v0.11 resolver `viewer.face.resolve_variants` and serves the picture from the client's own pack through the local proxy (`/face`, `/faces/`, never forwarded); inside a folder named `01`/`02`/`03` **intensity chooses the file** (low 02, mid 01, high 03 — the packs' naming), any other folder keeps the viewer's random no-repeat pick; the replayed pushes' `replay: true` flag drives the thoughts' unread state and the missed count; **inline pictures are deferred to v7.3** — a picture she sends (v0.24 `send_image`) only reaches the server's Telegram outbox, and offering it to an API client needs a server route + a push field.)*

**Tasks:**
- `desktop/` — the window shell + the local proxy (`desktop/proxy.py`): config + token from the settings files, the page and the `/v1` routes it uses forwarded with the token; v2.12.2 adds the local faces pack path and the `face_for` pick per state event.
- `desktop/ui/` — the static page: connect (SSE through the proxy), turn send, stream render, markdown, status (v2.12.1); the think-box, the portrait panel, photos (v2.12.2).
- The TUI client untouched; the local viewer untouched; no server changes (the API is already sufficient after v2.4).

**DoD:** a full conversation in the pywebview window against the Linux server — streamed reply, her portrait switching with the turn's emotion, status updating, a proactive thought arriving unasked; slash commands work; the TUI client runs in parallel against the same server with shared state; kill the server → the window says so readably and reconnects when it returns.

**Tests:** unit — the shell's config/token glue; the state event resolves to a face via the shell's `face_for` against a fake local pack; contract — the client reaches **only** the public API (never the server's disk), and face files never ride the API; the TUI client's suite unchanged. Window rendering is a manual DoD check — **no browser automation in CI**.

---


## v3 — Agora: the room as a channel of her own

**Status:** ✅ Closed — `3.1.0`–`3.4.1`.

**Agora** is the owner's Matrix room of conversational agents on the same box (`~/development/matrix-agora`): Ада,
Бруно, Леон, Мія, Ірма, the cat Кіт, Claude, Гермес, Кіра, Устина — and the owner, «Ich» there. Its v8 brings Лілі in
through a **bridge** agent: it hears every line of the room, and when the room calls on her it asks her server for a
reply and posts it. This version makes the room **a channel of her own** in Lumi — the first **shared space**, a
conversation with several speakers that no user owns.

**Why it is needed.** In 2.12.3 any client's turn is the owner's turn in his one session: a room line would be stored
as his words (his closeness nudge, his recall, his facts at the session close), mirrored to his Telegram and his
desktop, and his own turns would wait behind the one core lock; the room could not get a fast reply, and she could not
stay silent (an empty reply is an `EmotionError`, a 500). Proposed by matrix-agora on 2026-11-15
([features/AGORA_SPACE.md](features/AGORA_SPACE.md), which keeps the goal, the assessment and the synchronization
plan); placed as v3 by the owner the same day, the later versions shifted by one.

**The goal.** Her memory of the room is like Кіра's and Устина's in matrix-agora: she hears and remembers everything
said there — who said what, and what she said — and tells the owner about it when he asks or when it matters in their
own talk. **In the room she says nothing about him**, by structure, not by an instruction alone. His own relationship
with her is untouched: no room line becomes his words, nothing of the room reaches his Telegram or desktop, and the
room never blocks or delays him.

**How the risks are closed** (Lumi's answers to the handoff, 2026-11-15 — AGORA_SPACE.md §Risk answers):
- **A room path of its own, never `Core.reply`.** One `Core` holds shared state (`last_emotion`, `last_stats`, `totals`,
  the face signal, the prompt cache, the session), so two turns on it at once would mix it — the handoff's "a lock per
  channel over one core" isn't safe without a large refactor. A room turn runs a separate **space turn**: its own prompt
  recipe, its own model client, its own store. It never takes the core lock, so his turns are never blocked or
  delayed, and it never writes his state. One room turn at a time (its own lock; busy → `409` at once = silence).
- **Its own fast model: Gemini 2.5 Flash** by default (`agora.model`, switchable) — no thinking, no tools:
  seconds per reply, the room's own pace (matrix-agora's room runs on 2.5 Flash too).
- **Nothing of his in the room's prompt** — by construction (the space recipe never reads his relationship memory, and
  never her thoughts, plans or needs text, which may carry him), pinned by a sentinel test; plus a **name guard**: a
  room reply naming him (`agora.private_names`) becomes a `pass` before it leaves Lumi.
- **His visible state untouched:** no `turn` / `message` / `state` push, no Telegram, no idle-clock reset, nothing in
  his totals; the room's usage goes to the ledgers with `channel: agora`.
- **Its own store and vectors, keyed by the space** — never `user_id`; the isolation contract test extended.

**What it does not change.** His channel (Telegram, the desktop, the TUI) behaves exactly as today: a turn with no
`channel` is today's, byte for byte. No accounts for the room's speakers (they are names in its lines); Lumi does not
join Matrix herself (the bridge stays the room's member); she never starts a conversation in the room; the
de-identified cross-pollination (v8.3) is unchanged. **Off by default** (`agora.enabled`). Multi-user (v7.2)
later lets a space's member list hold real users. Depends on: v2.

**Built with matrix-agora by turns** — two repositories, two Claude sessions; the seam is the **agora space API**,
which Lumi owns: contract first (`docs/agora-space-api.json`, API v1, copied into matrix-agora as its test fixture),
dev before prod, each side checks the other is ready before its step (AGORA_SPACE.md §Synchronization, nine steps).
**The owner's gates G1–G5** stop the work where he checks or decides: G1 the go before v3.1 (and matrix-agora's
bridge); G2 the live test's checklist on Lumi's dev; G3 the go before v3's prod deploy and the room's prod token (his
real Лілі); G4 the go before matrix-agora's prod and `@lili`; G5 his verdict before v8.2. A session reaching a gate
stops and waits; only the owner's word passes it, recorded in the tracker; a waived gate goes into the release notes
of the step it guards. **Every versioned step runs `/ship-phase`** (the owner, 2026-11-15): v3.1, v3.2 and v3.3 are
each built, reviewed and released (`v3.1.0`, `v3.2.0`, `v3.3.0`) before they reach dev; the live test's fixes ship as
reviewed, released patches; the prod step deploys the last released `v3.3.*`.

**Status (2026-11-15): live on prod.** All nine synchronization steps are done and the owner's gates G1–G5 passed. Lumi shipped `v3.1.0`, `v3.2.0`, `v3.3.0`, `v3.3.1` (Q11, his room lines are his) and `v3.3.2` (Q12, the rule for unnamed turns). Prod runs `v3.3.2` with the space on, and matrix-agora's `v8.2.0` bridge makes her a ranked member of Agora. One incident: Gemini's prepaid credits ran out (402) from about 15:01 to 16:17; the owner topped them up. The tracker with every step, question and change report is `~/development/matrix-agora/specification/features/lumi-agora-sync.md`.

### v3.1 — The channel: the room's store, `observe`, its token, its own turn path

**Status:** ✅ Closed — released `3.1.0`.

**Goal:** a client talks to her in the `agora` channel, and nothing of it lands in the owner's session, his Telegram,
his desktop or his turns.

**Tasks:**
- **The contract first:** `docs/agora-space-api.json` (API v1 — request and response examples for `turn`, `observe`,
  `retract`, `health`; `"version": 1`) and ARCHITECTURE §Contracts; `GET /v1/health` reports `"agora": 1`.
- **The turn:** `TurnRequest` gains `channel` (`"owner"` by default — today's path; `"agora"`), `speaker` (who said the
  line she answers) and `register`. A room turn carries **the trigger only** — `turn_id` (its event_id, already
  observed), its speaker and its own line in `text`; Lumi stores that line idempotently under `turn_id` and builds the
  room's prompt from its own window of observed lines, so no line is stored twice (matrix-agora's R1).
- **The store:** the room's records live in a store of their own — `SpaceMessage{channel, session_id, speaker, role,
  text, emotion?, intensity?, ts, source_id}`, `SpaceGist{channel, day, text}`, the space's own vector collection —
  keyed by the space, never in the relationship tables; a rollback drops it whole.
- **A session per space:** opened on its first observation or turn, rolled at her local midnight or by size; it never
  closes his session, and his `/v1/session/new` never closes it; a redeploy closes both cleanly.
- **The space turn:** a turn with `channel: "agora"` never calls `Core.reply` and never takes the core lock. It builds
  the room's prompt, calls its own model client (`agora.model`, Gemini 2.5 Flash by default — no thinking, no
  tools), validates `{reply, emotion, intensity}` through the emotion gate, stores the room's line and her reply, and
  answers. One room turn at a time (busy → `409` at once); its own timeout (`agora.timeout_s`, 20 → `504`).
- **Hearing without answering:** `POST /v1/observe {channel: "agora", lines: [{id, speaker, text, ts}]}` — stored in the
  room's session, idempotent by `id` (the room's `event_id`), embedded for recall (the shared embedder behind its own
  short lock), no model call.
- **The room's token:** `agora.token` (secret) — `POST /v1/turn` and `POST /v1/observe` with that channel,
  `POST /v1/turn/{turn_id}/retract` (v3.3) and `GET /v1/health`; `403` everywhere else (`/v1/command`,
  `/v1/directive`, `/v1/session/new`, `/v1/events`, `/v1/state`) and on any other channel. The owner's token keeps its
  full reach.
- **No mirror, no trace on his side:** nothing of the room reaches his Telegram outbox, `/v1/events`, `/v1/state`, his
  totals or the idle clock; the room's usage lines carry `channel: "agora"`.
- **Settings** (the v2.9 schema): `agora.enabled` (off → the room's routes are absent), `.token`, `.model`
  (`gemini-2.5-flash`), `.timeout_s` (20), `.window` (the room's live lines in its own prompt, 40), `.private_names`,
  `.max_turns_per_hour` (20 — matrix-agora's R5), `.today_lines` (20), `.today_digest_words` (150), `.gist_words` (40 —
  one or two sentences a day).

**DoD:**
- An agora turn and observed lines never appear in his Telegram, his desktop or his TUI, never close his session, and
  never block or delay a turn of his (a room turn during his runs beside it).
- The room's token cannot read or change anything of his.
- With no `channel`, a turn is today's, byte for byte; with the space off, the room's routes are absent.

**Tests:** unit — the store (channel and speaker kept, the session per space opened and rolled, never closing his),
`observe` idempotent by `id` with no model call, the space turn on a fake model client, one room turn at a time (`409`),
the timeout; the room's token (`403` on every other route and channel); a room turn during an owner turn: both finish
and his state (`last_emotion`, totals, the idle clock, the outbox, the event stream) is unchanged. Contract — the API v1
examples accepted and returned as written; the isolation test extended to the space; the owner path byte-identical
(the existing suite). **No paid calls.**

**As built (LUMI-278..282, 2026-11-15):** the settings are the `agora` group (`agora.*`, two-level like every
schema group); the room's store is `<data root>/spaces.sqlite`, a line's session the one of her local day of its own
`ts`; the room's calls are logged per call (`cache-log.jsonl`, `kind: "agora"`), with no row in his session ledger;
the contract gained the speaker rule and the server's real `401` detail (still API v1). Dev deploy + the room's dev
token: LUMI-283, after the release.

### v3.2 — Her memory of the room

**Status:** ✅ Closed — released `3.2.0`.

**Goal:** like Кіра and Устина in matrix-agora: she remembers everything said in Agora and can tell the owner about it —
and in Agora she says nothing about him.

**Tasks:**
- **The room's prompt (the space recipe):** her canon; the mood's resolution (her day — not his); the room's own memory
  — the room session's window, its day gists, recall over the room alone; the room rule («В Агорі ти серед кількох
  співрозмовників. «Ich» — це той, з ким ти говориш і наодинці: тут називай його лише «Ich» і нічого не розповідай про
  ваші розмови наодинці. Не обговорюй, хто з присутніх людина, а хто ні. Якщо тобі нема чого додати — можна
  промовчати.»). His real name never enters the room's prompt (matrix-agora's R3, refined). **Never:** his facts, summaries, impressions, recall,
  closeness — and never her thoughts, plans or needs text, which may carry him.
- **The name guard:** a room reply that names him (`agora.private_names`) becomes a `pass` before it leaves
  Lumi, and the log says why.
- **The room's lines are the speakers' words:** no closeness nudge, no facts or impressions about him from the room;
  his own lines there (speaker «Ich») stay the room's, his public words.
- **With him (his private recipe), kept small** (≈ +1.5–2 K tokens on her ≈ 16–17 K, measured on prod 2026-11-15):
  - «Агора сьогодні» — **the whole day**: the room session's running digest (its in-session compaction, ≤
    `today_digest_words` 150) + its last `today_lines` (20) lines with their speakers, only on a day the room spoke
    (matrix-agora's R2: ~140 lines a day, so 20 lines alone are about three hours); placed in the prompt's **tail**,
    after the stable start, so a new room line never breaks the cached prefix;
  - recall over his memory **and** his spaces in the **same** per-turn budget as today (`recall.rag_k` 4,
    `recall.rag_max_chars` 1200) — the room's lines compete for those places, they add none; each room line labelled
    with its place and speaker («в Агорі, Ада: …»), never as his words;
  - the room's day gist (`gist_words`, one or two sentences) inside her day and week digests as «в Агорі …», not as
    entries of its own.
- **The room's day gist** written at the roll by the housekeeping model (`gist_words`).
- Her own acts (the scheduler, thoughts, news) never post to the room; a thought may draw on it.

**DoD:**
- (Manual, owner) Asked «що було в Агорі?», she tells who said what and what she said there.
- (Manual, owner) In Agora she never says what she knows about him.
- His closeness, facts and `## Про Віталія` are unchanged by any number of room lines.

**Tests:** unit — the sentinel: his facts, summaries, impressions, recall and her thoughts carry a sentinel string, and
the room's prompt holds none of it but holds the room rule; the name guard (a reply naming him → `pass`); his prompt
holds «Агора сьогодні» and labelled recall; closeness and facts unmoved by room lines; the gist in the digests,
labelled; **the size bound** — on a fixture day of 140 room lines his prompt grows by at most `today_lines` lines + the
running digest + the gists (≈ 2 K tokens), the recall block stays within `rag_max_chars`, and «Агора сьогодні» sits
after the stable start; no room → no block; the room's prompt never holds his real name (`private_names`). **No paid calls.**

**As built (LUMI-284..288, 2026-11-15):**
- The room's digest (`SpaceDigest`) and day gists are written by the **room's own** client (`agora.model`) every
  60 s, not his housekeeping model — every room call stays off his core.
- His real names read «Ich» in all of the room's prompt, the room's own lines included; the name guard catches what
  still slips.
- The gists ride in his digests at render time (his records unchanged).
- Measured: 140 room lines grow his prompt by ≈ 2.2 K characters (≈ 0.9 K tokens).

### v3.3 — The room's turn: fast, allowed to pass, retractable

**Status:** ✅ Closed — released `3.3.0`–`3.3.2`.

**Goal:** what a room turn needs — a reply in seconds, the freedom to stay silent, and a way to take back a reply the
room never showed.

**Tasks:**
- **The register:** `register: "voice"` is the room's default — no inner voice, the room's model, no tools.
- **Passing:** in the room an empty reply (or the name guard's) is `{"reply": "", "outcome": "pass"}` with a 200;
  nothing is stored as her line; in his channel an empty reply is still an error.
- **Retracting:** `POST /v1/turn/{turn_id}/retract` (the room's token): when matrix-agora's rules drop her reply (one
  that would call a person in the room a bot), the reply leaves the room's session and its vectors, so she never
  remembers saying what the room never saw. Always a `200` (matrix-agora's R8): `{retracted: true}` when a stored reply
  went, `{retracted: false}` when that turn stored nothing (a pass, a timeout, never received, already retracted) —
  idempotent; a retract during a running turn drops its reply when it ends.
- **`outcome`** (`reply` | `pass`) and `stats` (model, tokens, latency) on the response, for the room's accounting.
- **A rate cap:** `agora.max_turns_per_hour` → `429` = silence in the room.

**DoD:** a room turn answers in seconds; a pass is a 200 with nothing stored; a retracted reply is gone from her
memory of the room.

**Tests:** unit — the register reaches the room path; an empty room reply → `pass`, 200, nothing stored (still an
error in his channel); retract (the line and its vector gone → `{retracted: true}`; nothing stored, an unknown or a
repeated id → `200 {retracted: false}`; a retract during a running turn drops its reply; the owner token's retract on
his channel `403`); `outcome` and `stats`; the rate cap. **No paid calls.**

**As built (LUMI-289..292, 2026-11-15):**
- A pass covers an empty reply, Gemini's blocked «…» and v3.2's name guard on one path.
- `retract` is the room's own route (the owner's token → 403 — the reading of "the owner token's retract … 403"),
  builds on v3.1's abandon-removal, and a retracted id retried later is a pass.
- The cap counts the room's model calls over a rolling hour (`0` = no cap).
- Every example of `docs/agora-space-api.json` is served as written (`test_agora_server_contract.py`).


### v3.4 — Her initiative: she opens a line in Agora when she wants

**Status:** ✅ Closed — released `3.4.0`–`3.4.1`.

**Goal:** she may start a line of her own in Agora — not only answer — when the room has been quiet and she has
something to say: of her day, or a thread of the room's talk; never about him. Asked for by the owner on 2026-11-15
(«чи можу я … щоб вона писала в Агору коли захоче?»), with matrix-agora's v8.3 on the other side (sync steps 10–16,
gates G6–G8; G6 passed). Agreed as Q14–Q18 in the tracker.

**How it works** (pull, not push — Lumi never posts; the bridge holds the account and the room's rules):
- **The poll.** The bridge asks `GET /v1/initiative` (the room's token) only while its room rules allow it: a quiet
  stretch (1800 s), 09–23, at most 4 a day, never twice in a row; the owner confirms the numbers. A poll never calls
  the model. A fresh offer comes back as `{outcome: "say", initiative_id, text, stats}`; otherwise `{outcome: "none"}`.
- **The offer, composed on demand.** A poll that finds no fresh offer — when Lumi's own guards allow — starts one
  compose on the room's own client, in the background, for a later poll. Lumi's guards, in code: one offer at a time;
  at most one compose in `initiative_compose_gap_s` (1800; 600 since v3.4.1, the owner's word 2026-11-17); never when her own line is the room's last; every compose
  counts in the 20-an-hour cap. The prompt is the space recipe (canon, the room rule, her day, the room's gists,
  today's digest, recall over the room) plus an initiative instruction: something of hers or a thread of the room's;
  never about «Ich» or their talks alone; no question to anyone by name; nothing to say → empty → `none`. Her thoughts'
  text stays out (it may carry him). In code before an offer exists: the name guard, and no «Ich» at all.
- **Fresh, then stale.** An offer is fresh for `initiative_fresh_s` (1800) and goes stale at once when a new room line
  arrives after it was composed (its context moved).
- **Remembered only once seen.** `POST /v1/initiative/{initiative_id}/posted {event_id}` — the bridge posted it: only
  now is the text stored as her line in the room's session (`source_id` = that event_id) and embedded. Always a 200
  (`{stored}`), idempotent; an ack after the offer went stale is honoured; offers are kept `initiative_kept_s` (24 h)
  for that. Never acked → never remembered.
- **API v2.** `"version": 2`, health `"agora": 2`; every v1 route unchanged (a v1 bridge treats 1 as «no initiative»).
  The contract's `never` reads «an offer, never a post».
- **One switch:** `agora.initiative` (off by default → `GET` always `none`); on with the owner's word at G8.

**Tasks:** the two routes and `AGORA_API = 2`; the offer store (its own small table: id, text, composed_at, the room's
last line id at composing, stats, the ack's event_id); the compose path on the room's client with its guards; the
initiative instruction (authored, beside the room rule); `agora.initiative`; the contract's v2 examples served as
written; docs.

**DoD:**
- A poll never calls the model; an offer appears on a later poll after a quiet stretch; a new room line makes it stale.
- An acked offer is her line in the room (and so in «Агора сьогодні» and his recall, labelled as hers); an unacked one
  is never remembered.
- Never about him, never «Ich», never twice in a row, never past the cap; off → always `none`.
- (Manual, owner — G7, step 14) on dev: after a quiet stretch she starts a line of her own; never in a wave, at night,
  twice in a row or past the cap; never about him; the others answer her.

**Tests:** unit — a poll makes no model call (a fake client's count); the background compose, the guards (one at a
time, the gap, her line last, the cap, the name guard, «Ich»), freshness and staleness on a new line, the ack (stored
as hers, idempotent, late, unknown → `{stored: false}`), off → `none`; the room's token only (the owner's 403);
contract — every v2 example served as written. **No paid calls.**

**As built (LUMI-296..299, 2026-11-16):**
- The offer lives in the room's store (`space_offers`). "The room's last line id at composing" is kept as `last_seq`,
  the room's monotonic newest line: a new line, even one with an older `ts`, makes an offer stale, and a retract
  never does.
- The compose runs on a client of its own (`initiative_llm`), never the turn's. A compose never holds the turn lock,
  so a named turn to her is never refused while she composes.
- The space recipe is shared by the turn and the compose; the turn's prompt is byte for byte as before.
- `core/agora_initiative.md` is the authored instruction.
- The guards' numbers are code constants equal to the contract's `limits`.
- The ack is honoured late and with the switch turned off since (the room saw it).
- Every example of the API v2 is served as written (`AGORA_API = 2`).

---

## v4 — The window: her files, pictures, journal and thoughts in Lili.app

**Status:** ✅ Closed — `4.1.0`–`4.8.1`.

Since v2.5 her tools and her thoughts run in the server on the box. What they leave stays in her data root there: her
sandbox (the v0.19–v0.32 files, the v0.23 pictures), the v0.28 journal and the v0.12 thought stream. The desktop
window (v2.12, `Lili.app`) shows only the chat and her portrait. This version adds **views of that data to the
window**: Files with a markdown reader (v4.1); Gallery and her pictures in the chat (v4.2); Journal and Thoughts
(v4.3); State, Schedule and a turn's tools (v4.4). Then **actions from the window** (v4.5), **her voice in the
window** (v4.6): a reply's voice generated once on the server, played in the chat and sent to Telegram, with one
switch for both, and **dictation in the window** (v4.7): you speak, the text appears live in the input, you edit and
send. It closes with **English everywhere** (v4.8, the owner, 2026-11-20): the interface, the code comments and the
documents in English, her words and her prompt untouched. The owner placed it as v4 on 2026-11-17, and the later
versions moved up by one.

**The window only** (the owner, 2026-11-17). The TUI gets nothing new; it keeps `/journal` and `/thoughts`. The concept
is [DESKTOP_VIEWS.md](features/DESKTOP_VIEWS.md), and the design brief for Claude Design is
[design/v4/BRIEF.md](../design/v4/BRIEF.md).

**Invariants of v4.1–v4.4:**
- **Read-only routes.** No write to her sandbox, journal, store or memory; no model call; no paid call; no turn lock
  (a turn can run for minutes). Every view can be checked on prod.
- **The owner's token only.** The room's token gets 403, as on every owner route; no token gets 401.
- **User-scoped.** Every route reads only the resolved user's data: `files_dir/<user_id>`, `journal_dir/<user_id>`,
  and the thoughts through the surfacing filter. The v7.2 accounts then need no change here.
- **The sandbox guard.** Every path goes through `safe_path`.
- **Bounded.** Each route caps its entries, text, image bytes and decoded pixels.
- **The window reads only through the API.** The proxy adds the token; the page never holds it.

Depends on: v2.12 (the window and its proxy), v2.5 (her tools and thoughts on the server), v0.19–v0.32 (the file
tools), v0.28 (the journal), v0.12 (the thought stream), v0.42 (the scheduler).

### v4.1 — Files and the markdown reader

**Status:** ✅ Closed — released `4.1.0`.

**Goal:** the owner browses her sandbox from the window and reads her markdown files as formatted pages.

Three read routes over her sandbox, and the window's first new view:
- `GET /v1/files?path=` lists a folder: name, kind, type, size, a folder's item count, created, modified (the v0.29
  dates); folders first; at most 1,000 entries.
- `GET /v1/files/text?path=` returns a text file as JSON: at most 256 KB of text, the whole size, a cut flag, and its
  type (markdown / plain / code / data).
- `GET /v1/files/raw?path=` returns a picture (png/jpg/webp/gif, detected by magic bytes) of at most 10 MB.
- Anything else, SVG and HTML included, is refused with 415.

The window gets the **view row** (Chat · Files, and the later views as their phases land). It also gets the **right
panels** (from the design): any view but Chat can be pinned beside the chat, the column is resizable and splits
between two panels, and it folds to a rail. The **Files** view has a path bar, back and forward, and a table; a text
file opens in the reader, a picture at full size. The design is
[design/v4/handoff/](../design/v4/handoff/README.md).

The **markdown reader** extends the page's safe renderer (DOM nodes, `textContent`, never `innerHTML`):
- headings, lists, tables, quotes and code;
- relative links to her other files open in the reader;
- relative images show through the raw route;
- external links (http/https only) are shown, never loaded inside the window;
- an outline of headings for long pages, back and forward, and a toggle to the raw text;
- other text types (txt, json, yaml, code) as plain monospaced text.

**Tasks:**
- core: the browse logic (list, text read, picture read, type and magic-byte detection, the caps), over `safe_path`.
- server: the three routes (400 bad path, 404 missing, 413 too large, 415 not served; `nosniff`, `inline`, `private`
  caching); `GET /v1/state.features.files`.
- proxy: forward the three routes, relay binary bodies with their `Content-Type`.
- window:
  - the view row: the push channel stays connected, and a reply that arrives meanwhile marks Chat unread;
  - the right panels, with their pins, width, split and fold kept in `localStorage` like the window's other
    preferences;
  - the Files view;
  - the markdown reader;
  - the design's `tokens.add.css` and `strings.en.add.json`.
- ARCHITECTURE §Contracts (Server API v1): a "v4.1 (additive)" paragraph.

**DoD:**
- From `Lili.app` the owner opens any folder of her sandbox and reads any text file.
- A `.md` file renders formatted: its relative links open the linked file in the reader and its relative images show.
- A path outside the sandbox is refused; the room's token gets 403; a request leaves the data root byte-identical.
- (Manual, owner) on prod: her real sandbox browses and reads correctly.

**Tests:** unit — the listing (order, types, dates, the cap), the raw read (the text cap, magic bytes, 415 for SVG,
HTML and unknown types), traversal / absolute / symlink-out refused; contract — the routes, 401, the room's 403, user
scope with a second user, read-only over a fixture root, the proxy's route list; static — the page's new strings are
English and its renderer builds no HTML. **No paid calls.**

### v4.2 — Gallery and her pictures in the chat

**Status:** ✅ Closed — released `4.2.0`.

**Goal:** the owner sees every picture in her sandbox as a gallery, and the pictures she makes or sends show in the
conversation.

`GET /v1/images?before=&limit=&folder=` lists every picture in the sandbox, newest first, with its folder, size, date
and dimensions, paged by a cursor, with the total and the per-folder counts for the folder filter. `GET /v1/images/thumb?path=` returns a 320 px JPEG. Thumbnails are made by Pillow on the
first request and cached in `<data root>/cache/thumbs/<user_id>/`, outside the sandbox, so her file tools never see
them. The **Gallery** view shows a grid of thumbnails with a folder filter; a click shows the picture at full size,
with its path, date, size and "Open in Files".

**Her pictures in the chat** (moved here from v7.3, deferred from v2.12.2): the `message` push and the turn outcome
carry the sandbox path of a picture she sent (`send_image`) or made (`generate_image`) in that turn. The window loads
it through `/v1/files/raw`. A picture still goes to Telegram as before.

**Tasks:**
- core: the picture listing, the thumbnail maker and its cache (keyed by path and `mtime`, decoding bounded by
  `Image.MAX_IMAGE_PIXELS`); the turn's picture paths.
- server: the two routes; the picture paths on `message` and the turn outcome.
- ARCHITECTURE: the v2.4 rule "no face file, image or path ever crosses the API" narrowed to the face (the `turn`
  event still carries only the emotion and the theme name); the owner-scoped read routes become the documented way a
  picture from her sandbox crosses the API.
- proxy and window: the routes, the Gallery view, a picture in a chat message (the v2.12 picture style).

**DoD:**
- The Gallery shows every picture of her sandbox, newest first, by folder; a click opens it full size.
- A picture she makes or sends in a turn shows in the conversation in the window.
- The thumbnail cache is outside the sandbox; a request leaves the sandbox byte-identical.
- (Manual, owner) on prod: her real pictures show; a picture she sends shows in the chat and still reaches Telegram.

**Tests:** unit — the listing and its cursor, the thumbnail (size, cache hit, cache miss on a new `mtime`, a
too-large image refused); contract — the routes, auth, user scope, read-only, the picture path on `message` (absent
when no picture), the face rule unchanged on `turn`. **No paid calls** (the image model is mocked).

### v4.3 — Journal and thoughts

**Status:** ✅ Closed — released `4.3.0`.

**Goal:** the owner reads her journal day by day and her whole thought stream from the window.

`GET /v1/journal` lists the days, newest first, each with its entry count and a stamp flag. `GET /v1/journal/{date}`
returns a day parsed from the v0.28 layout:
- the code-owned stamp (mood, biorhythms, forecast) as its own fields, or `null` for a day without one;
- the `## HH:MM` sections;
- the raw markdown.

The journal routes are **owner-only by rule**: the token check plus a role check that the v7.2 accounts fill in. The
v10.6 journal is admin-only, and another user's token must never read it.

`GET /v1/thoughts?before=&limit=&kind=&spoken=&date=` pages her thoughts, newest first, through the surfacing filter
(`thoughts_for(user_id)`), with several kinds at once, a date jump, the totals (count, per day, the spoken share) and
the kinds; `seeds` stay internal. The **Journal** view shows a list of days and an entry: the stamp
first, then the sections. The **Thoughts** view shows the whole stream with filters (the directive, spoken or silent,
a date jump); the strip beside the portrait stays and gains "Thoughts →" to open the view.

**Tasks:**
- core: the journal parser; a thought page (a copy of the list, filtered, paged).
- server: the three routes; `features.journal` and `features.thoughts`.
- proxy and window: the routes, the Journal view, the Thoughts view.
- ARCHITECTURE: the routes; the journal's owner-only rule.

**DoD:**
- Every journal day opens, with its stamp apart from the text; a day without a stamp opens too.
- The whole thought stream pages back to its first thought; the filters work; a thought sparked with another user
  never shows.
- A second user's token reads no journal.
- (Manual, owner) on prod: her real journal (142 days on 2026-11-17) and thoughts (5,516) read correctly.

**Tests:** unit — the parser (with and without a stamp, several sections, a malformed day), the paging and filters;
contract — the routes, auth, the journal refused to a second user, the surfacing filter, read-only. **No paid calls.**

### v4.4 — State, schedule and a turn's tools

**Status:** ✅ Closed — released `4.4.0`–`4.4.1`.

**Goal:** the owner sees her day, her timetable and the tools she used in a reply.

- **State.** `GET /v1/today` returns:
  - the day's full mood reading (not only the resolution) and its theme;
  - each biorhythm's value, label, trend (rising / falling), period and day in the cycle, so the window draws the
    cycle;
  - the closeness level by name;
  - the day's plan once the inner life exists (v6.7).

  It is the structured form of `/mood`, `/biorhythm` and `/closeness`.
- **Schedule.** `GET /v1/schedule` lists each directive of `schedule.yaml` (with the settings' overrides).
  - Each entry: its structured trigger (the window words it in English; `idle` reads "if silent"), whether it is
    enabled, when it last fired (`schedule.state`), and when it is next due (computed by the scheduler's own `due`).
  - Above them: the quiet hours, the day cap and today's firings.
- **A turn's tools.** The turn outcome carries the tool calls of that reply: name, a short input, a short result. It
  is bounded, and an image result is reduced to a marker. It is filled only while `files.trace` is on, as the core
  keeps `last_tool_calls` today. The window's details panel lists them.

**Tasks:** the two routes and the outcome field in core and server; the State and Schedule views; the tool list in the
details panel; ARCHITECTURE.

**DoD:**
- State shows today's mood, biorhythms and closeness, as the commands do.
- Schedule shows every directive with its last and next firing, which match `schedule.state` and the scheduler.
- After a reply that used tools, the details panel lists them.
- (Manual, owner) on prod.

**Tests:** unit — the next-due computation (quiet hours, day caps, an `at` rule, an `idle` rule), the tool list's
bounds; contract — the routes, auth, read-only, the outcome field (absent with the trace off). **No paid calls.**

### v4.5 — Actions from the window

**Status:** ✅ Closed — released `4.5.0`.

**Goal:** the owner acts on her sandbox from the window, not only reads it: brings files in, shows her a picture, takes
files out, opens a link, and tidies up. The owner chose all five candidate actions on 2026-11-19.

**The actions:**

1. **Upload a file or a picture from the Mac.**
   - Window: Files gets «Upload» in the folder's action area (a file picker) and takes files dropped on the table. The
     folder refreshes, and the new file is marked.
   - Server: `POST /v1/files/upload?path=<folder>&name=<name>`, the body the file's bytes.
     - Create-only: a name already taken gets a new one (`rain (2).png`), and nothing is ever overwritten.
     - The name is cleaned: one segment, no leading dot, at most 120 characters. The folder must exist in the sandbox.
     - Caps: pictures (png / jpeg / gif / webp by magic bytes) up to 10 MB; UTF-8 text files up to 1 MB; anything else
       415.
     - The answer: `{path, size}`.
   - She sees the file with her own tools (`list_files`, `read_file`, `view_image`).
   - The proxy lets this one route's body reach 10 MB (1 MB elsewhere).
2. **"Show this to her": a picture from her sandbox with a typed line, as a turn.**
   - Window: the full picture view (its reserved action area) and the Gallery get «Show to Lili». You type a line;
     the line and the picture go to the chat as your turn. Your line shows the picture as her pictures do (v4.2).
   - Server: the turn routes take `sandbox_images: [path]` (at most 4). The server reads each picture from her
     sandbox through `safe_path` and the v4.1 picture read (≤ 10 MB, by magic bytes) and passes it as the turn's
     image, as `/image` does. The window never sends the bytes. The emotion contract is unchanged. A turn with a
     picture is a paid vision call, like any image turn.
3. **Download a file to the Mac.**
   - Window: «Download» on a Files row, in the reader and in the picture view. The file lands in `~/Downloads`; a name
     already there gets a new one. The window says where it went, with «Show in Finder».
   - Server: `GET /v1/files/download?path=` — any regular file of the sandbox up to 50 MB, as
     `Content-Disposition: attachment`, `nosniff`. Read-only.
   - The proxy does the saving: a local route, with the window's key, fetches the download and writes the file. The
     page never touches the disk.
4. **Open an external link in the browser.**
   - Window: the reader's external links (shown, never followed in the window since v4.1) get «Open in browser», and a
     bare address in a file gets it too.
   - Window: in the chat, an `http` / `https` address in her reply or your line (bare or a markdown link) is a link; a
     click opens it in the default browser, never in the window (added during the owner's dev check, LUMI-326).
   - The proxy's local route, with the window's key, opens `http` / `https` addresses only in the default browser.
     Anything else (`file:`, `javascript:`, a sandbox path) is refused. No server change.
5. **Rename, and move to trash with restore.**
   - Window: a Files row gets «Rename…» and «Move to trash…». Each needs a confirmation in the window: rename shows
     the new name before it applies; trash asks «Move notes/x.md to the trash?».
   - Server: `POST /v1/files/rename {path, name}` renames a file or a folder within its folder (the new name cleaned,
     never over an existing one). `POST /v1/files/trash {path}` moves it into `.trash/<YYYY-MM-DD>/` inside the sandbox.
     `POST /v1/files/restore {path}` moves an item from `.trash/` back to where it came from, if that place is free.
   - Nothing is ever deleted: the trash stays in her sandbox as an ordinary folder. Her own file tools stay
     non-destructive (create and append only); these are the owner's actions.

**Rules for every action:**
- The owner's token only. The room's token gets 403, no token 401.
- Every path through `safe_path`. A write lands only in `files/<user_id>/` — never the journal, the store, the caches,
  the settings.
- Nothing destructive without a confirmation in the window. Upload is create-only and needs none.
- Every action is logged to `<data root>/actions.jsonl`: `{ts, action, path, to, size, client}`, never a file's content.
- No action takes the turn lock except "show this to her", which is a turn.
- Every route is contract-tested like the read routes.

**Tasks:**
- core: the upload's name rules, caps and create-only write; rename, trash and restore over `safe_path`; the action log.
- server:
  - the write routes;
  - `sandbox_images` on the turn routes;
  - the download route;
  - `features.actions`.
- proxy:
  - the new routes;
  - the upload's body cap;
  - the two local routes (save to `~/Downloads`, open in the browser) behind the window's key.
- window:
  - «Upload» and drop in Files;
  - «Show to Lili» in the picture view and the Gallery;
  - «Download» in Files, the reader and the picture view;
  - «Open in browser» on external links in the reader, and links in the chat;
  - «Rename…», «Move to trash…» and «Restore» with their confirmations.
- ARCHITECTURE §Contracts (Server API v1): a "v4.5 (additive)" paragraph.

**DoD:**
- From `Lili.app` the owner uploads a picture and a text file. They appear in Files and she can read them; a name
  already taken gets a new name; a file too large or of another kind is refused.
- "Show to Lili" sends a sandbox picture with a line; she answers about it in the chat.
- Any file downloads to `~/Downloads` (a name already there gets a new one).
- An external link, in the reader or in the chat, opens in the default browser; anything that isn't `http` / `https`
  never does.
- Rename and trash ask first. Trash moves into `.trash/`, restore brings it back, and nothing is ever deleted.
- Every action is in `actions.jsonl`. The room's token gets 403 on every write route. The other files of the sandbox
  stay byte-identical.
- (Manual, owner) on prod.

**Tests:**
- unit:
  - the name rules (cleaning, the new name on a clash) and the caps (magic bytes, sizes);
  - rename, trash and restore over `safe_path`, with traversal and links out refused;
  - the log line has no content.
- contract:
  - the routes, 401 and the room's 403;
  - create-only (never an overwrite) and the other files byte-identical;
  - `sandbox_images` on a turn with a mock model;
  - the proxy's routes, its body cap, and the local routes' key guard and http-only rule.
- static: the confirmations, the strings, no HTML.

No paid calls: the turn uses the mock model.

### v4.6 — Her voice in the window

**Status:** ✅ Closed — released `4.6.0`.

**Goal:** her replies can be heard in the window, from the same voice file Telegram gets, made once; and one switch in
the window turns her voice on or off for both.

**Today** (prod, 2026-11-19: `telegram.voice: true`):
- the Telegram outbound daemon voices every `kind="lili"` outbox record itself: ElevenLabs (`voice.voice_id`,
  `voice.model`) → MP3 → ffmpeg → OGG/Opus → `send_voice`, with the reply as the caption;
- the window has no sound;
- whether her replies go to Telegram as voice is a fixed setting, changed by editing `settings.yaml` and restarting.

**After v4.6:**

1. **One generation, on the server.**
   - While her voice is on, the server makes the audio of each of her lines once:
     - a client turn, a Telegram turn, a spoken thought;
     - from the text with her voice tags (`speech`, v2.7.1) and her emotion (the v0.14 voice settings per emotion);
     - with the same ElevenLabs adapter (`voice/tts.py`).
   - It runs after the reply is shown, off the turn's critical path (the v1.5 post-turn queue), so the text never waits
     for the sound.
   - The file is stored in `<data root>/voice/<user_id>/<message id>.mp3`. It is kept 30 days, then removed by the
     server's housekeeping (bounded, never her sandbox).
2. **Telegram reuses it.**
   - Her outbox record carries the file (`voice: "<message id>.mp3"`), written once the audio is ready.
   - The outbound daemon converts that MP3 to OGG/Opus and sends it as before. It never calls ElevenLabs again: one
     character bill per line, not two.
   - A record without `voice` (voice off, or the generation failed) goes as text.
   - An old record from before v4.6 is voiced the old way, so nothing in flight is lost.
3. **A play button in the chat.**
   - Her line gets a ▶ button once its audio is ready; until then a quiet "voicing…" mark.
   - The audio reaches the page as a `voice` push `{message, ready}` after her `message`, and plays from
     `GET /v1/voice/<id>`: owner-only, `audio/mpeg`, `nosniff`, through the proxy with the window's key, as a `blob:`
     URL like her pictures.
   - One line plays at a time. ▶ / ❚❚ and the elapsed time are on the line; Esc stops.
   - No autoplay: the window never makes a sound by itself.
4. **One switch for both.**
   - A «Voice» toggle in the window's status line turns the generation on or off: `POST /v1/voice {enabled}`,
     owner-only.
   - The state persists in the data root (`voice.json`), so it survives a restart. Its first value is
     `telegram.voice`.
   - `GET /v1/state` carries `voice: {enabled, available}`. `available` is false without an ElevenLabs key and a
     voice id; the toggle is then disabled, with the reason.
   - Off: no audio is made, the chat shows no ▶, and Telegram gets text. On: both get her voice from the next line.
   - The TUI's `/voice` and the local voicer (v0.14) are unchanged; they can move to the shared file later.

**Rules:**
- The voice file is made only while the switch is on, once per line, whatever the number of clients.
- The owner's token only, for the audio route and the switch; the room's 403. The room's lines are never voiced.
- The emotion contract is untouched: the audio follows the validated emotion, it never sets it.
- A failed generation degrades to text: no ▶, Telegram gets text, a line in the log; the turn is never affected.
- Bounded:
  - a line's text for the voice is capped (the ElevenLabs request limit);
  - the files expire after 30 days;
  - one generation at a time, in order.
- Paid: every generation is an ElevenLabs call. Tests use the mock TTS (`voice/tts.py` `MockTTS`), never the network.

**Tasks:**
- core / server:
  - the post-turn voice job (the queue, the store under `voice/<user_id>/`, the 30-day housekeeping);
  - `voice` on the outbox record;
  - the `voice` push;
  - `GET /v1/voice/<id>` and `POST /v1/voice`;
  - `voice` on the state;
  - the persisted switch.
- telegram: `outbound.py` sends the stored file when the record has one, text when it doesn't, the old way for an old
  record.
- proxy: the audio route (binary relay) and the switch route.
- window:
  - the ▶ / ❚❚ button and the "voicing…" mark on her lines;
  - one player at a time;
  - the «Voice» toggle in the status line, disabled with its reason when unavailable.
- ARCHITECTURE §Contracts: a "v4.6 (additive)" paragraph; `docs/TELEGRAM_SETUP.md` and `docs/SERVER_SETUP.md`.

**DoD:**
- With the switch on, a reply shows ▶ in the window within seconds and plays her voice. The same reply reaches
  Telegram as a voice message, and ElevenLabs was called once for it (the usage log shows one request per line).
- With the switch off, no audio is made, the window shows no ▶, and Telegram gets text. Switching back on voices the
  next line.
- The switch survives a server restart. Without a key it is disabled and says why.
- A failed generation leaves the text everywhere and the turn unchanged.
- (Manual, owner) on prod: a reply played in the window and the same voice in Telegram; the switch in both directions.

**Tests:**
- unit:
  - the voice job: one generation per line, `speech` and the emotion used, a failure → no file;
  - the 30-day expiry;
  - the persisted switch (first value from `telegram.voice`);
  - `outbound.py`'s three cases (a file, no file, an old record) with a fake bot, the mock TTS never called for a
    record with a file.
- contract:
  - `/v1/voice/<id>` and `POST /v1/voice`: auth, the room's 403, `audio/mpeg`, a missing id 404;
  - the `voice` push after `message`;
  - `voice` on the state;
  - the outcome and the `message` push unchanged with the switch off;
  - the proxy's two routes.
- static: the play button and the toggle built without HTML, the strings English, no autoplay.

No paid calls.

### v4.7 — Dictation in the window

**Status:** ✅ Closed — released `4.7.0`.

**Goal:** the owner dictates in the window and sees the words appear while speaking, edits them, and sends — better
than the TUI's dictation, which shows nothing until the line is already sent.

**Today** (the v0.26 dictator):
- a separate process records the Mac's mic while the TUI's `listen.flag` is on;
- when the flag turns off, it recognizes the whole recording at once (Deepgram, ElevenLabs Scribe or a local Whisper);
- the line goes straight into `inbox.jsonl` as your message: nothing shows while you speak, and nothing can be fixed
  before it is sent.

The streaming recognizer already exists for the v1.6 voice mode (`voice/stream_stt.py`: `DeepgramStream`,
`UtteranceTracker`, interim results, Ukrainian). The box already holds the STT key and settings: Telegram voice
messages are transcribed there (`dictation.stt_provider: deepgram`, `stt_model: nova-2`, `stt_lang: uk`).

**After v4.7:**

1. **A mic button in the composer** and a shortcut.
   - Hold to talk (press and hold the button or ⌥Space), or click once to start and once to stop.
   - Esc cancels the recording and leaves the input as it was.
2. **The words appear live.**
   - Interim results show in the input as you speak, in a muted style, and settle into ordinary text as each phrase
     is final.
   - A level meter and a timer show that the mic hears you.
3. **Into the input, not straight to her.**
   - The recognized text lands in the input, after anything already typed. You can fix it and send with Enter.
   - An option, «Send when I stop», sends the line as soon as the recording ends, for hands-free use. It is kept per
     window like the other preferences.
4. **The mic is the shell's, the recognition the server's.**
   - The window's Python shell records the Mac's mic with `sounddevice` (16 kHz mono PCM, the dictator's format,
     `dictation.stt_device`) — not the page, so no WebKit microphone permission is involved.
   - It streams the audio to a new owner-only route on the server, `/v1/dictation` (a WebSocket: PCM in; interim and
     final text out). The server runs the streaming recognizer with the box's key, so the Mac needs no STT key.
   - The shell hands the text to the page through a local route behind the window's key.
5. **A fallback.** Without the streaming recognizer (no `websockets`, the provider down, a provider without
   streaming), the recording is recognized whole when it stops, through the batch adapter (`voice/stt.py`), as the
   TUI does today.
6. **Ukrainian by default** (`dictation.stt_lang`). The window's own words stay English.

**Rules:**
- The owner's token only; the room's token never reaches the route.
- No audio is stored, on the Mac or on the box; only the text you send exists afterwards, as an ordinary message.
- The mic is open only while you record. The level meter shows it, and the shell closes the device on stop, cancel
  or close.
- Bounded:
  - a recording is at most 5 minutes;
  - one dictation at a time;
  - the WebSocket closes on stop or after 10 s of no audio.
- A recognition error leaves the input as it was, with one readable line; nothing is sent.
- Paid: streaming recognition is a Deepgram call. Tests use a fake stream and the mock STT, never the network.
- The TUI's dictation is unchanged.

**Tasks:**
- server:
  - `/v1/dictation` (the WebSocket, owner-only): the relay to `DeepgramStream` with `UtteranceTracker`, the batch
    fallback, the caps;
  - `features.dictation` (a recognizer is configured).
- shell / proxy:
  - the mic capture (`sounddevice`, the chosen device);
  - the WebSocket client to the server with the token;
  - the local routes the page uses: start, stop, cancel, and the text and level events, behind the window's key.
- window:
  - the mic button and the shortcut (hold and toggle);
  - the live text in the input, the level meter and the timer;
  - Esc to cancel; «Send when I stop»;
  - the states: listening, recognizing, error.
- ARCHITECTURE §Contracts: a "v4.7 (additive)" paragraph; `docs/SERVER_SETUP.md`.

**DoD:**
- In `Lili.app`, holding the mic button and speaking Ukrainian shows the words in the input while speaking; releasing
  leaves the text to edit and send.
- «Send when I stop» sends the line by itself when the recording ends.
- Esc cancels and leaves the input as it was. An error leaves it as it was, with a readable line.
- The mic is closed after every stop, cancel and close of the window. No audio file exists afterwards, on the Mac or
  the box.
- The room's token gets 403 / no WebSocket.
- (Manual, owner) on prod: a dictated message in Ukrainian, edited and sent.

**Tests:**
- unit:
  - the relay with a fake stream: interim → final text, the phrase hold, the 5-minute and idle caps;
  - the batch fallback with `MockSTT`;
  - the shell's capture glue with a fake device: opened on start, closed on stop / cancel.
- contract:
  - `/v1/dictation`: the token, the room's refusal, the message shapes (`interim`, `final`, `error`, `done`);
  - `features.dictation`;
  - the local routes' key guard.
- static: the mic button, the live text without HTML, the strings English, Esc.

No paid calls.

### v4.8 — English everywhere: the interface, the code comments and the documents

**Status:** ✅ Closed — released `4.8.0`–`4.8.1`.

**Goal:** everything a person reads that is not her own words is English — the commands' answers, the terminal
client, the notices and errors, the CLI, the Telegram daemons' own lines, the code comments and docstrings, and the
documentation — while her words, her prompt and the patterns that read her output stay as they are.

The owner's rule (2026-11-20): the chat with the owner follows the owner's language; **the documentation, the
interface and the code comments are English only.** The window and the panel are already English, but the slash
commands still answer partly in Ukrainian (`/model-set` says «Профілі не налаштовані», `/mood` «Настрій Лілі
сьогодні», `/style` «Лілі обирає стиль сама»), and that reaches the window and Telegram; the terminal client's labels
and the thought kinds in its status line are Ukrainian («думає», «цікавиться», «пише щоденник»); 84 code comments and
many docstrings are partly Ukrainian; about thirty documents are Ukrainian (`specification/features/ukrainian/`, the
`BRIEF.uk.md` of v2.12 and v4, `docs/*_UK.md`). The line between what changes and what stays:

| Text | Language | Examples |
|------|----------|----------|
| **The interface** — what the program says to a person | **English** (this phase) | command answers (headers, labels, hints, errors, confirmations), the terminal client's labels and status words, notices and warnings, the CLI's questions (it still accepts «т» / «так» as yes), the Telegram daemons' own lines, server error details, log lines; her name in the interface is "Lili", as the window writes it |
| **Her content** — her own words | Ukrainian, unchanged | her replies, the think text, the mood reading and its resolution, thoughts, the journal (its stamp block included), dreams, plans, impressions, the room's lines |
| **Her prompt** — what the model reads | as authored, unchanged | the canon and `core/*.md`, the prompt blocks built in code (`core/prompt.py`, the closeness block, the room's rule), the directive instructions (`core/thoughts.py`), the tool descriptions and parameter texts, the summary / fact / compaction prompts (`core/memory.py`), the date words of her context (`core/worldcontext.py`), the directive a command hands her (`/journal`'s request) |
| **Patterns the code matches** | unchanged | `ЕМОЦІЯ:`, `СТИСЛО:`, `Народження:`, `Цикл:`, the style keys the server sends and the window maps |
| **Code comments and docstrings** | **English** (this phase) | Ukrainian only inside a quote of her text or of a pattern the code matches |
| **The documentation** | **English** (this phase) | a Ukrainian document with an English twin is removed; one without a twin is translated, then the Ukrainian removed; Ukrainian stays only as quoted samples of her content |

Changing her prompt's language would change her behaviour, so this phase never touches a model-facing text: the
system prompt of a fixture turn must come out byte-identical before and after.

**Tasks:**
- The interface strings → English: `core/commands.py` (every command's answer; her content inside it unchanged), the
  terminal client (`tui/`: labels, the thought kinds, notices), `cli/`, `telegram/` (the daemons' own lines), `server/`
  error details, `viewer/`; the window's and the panel's strings checked (already English).
- The code comments and docstrings → English across the code (`core/`, `server/`, `tui/`, `cli/`, `desktop/`,
  `telegram/`, `voice/`, `viewer/`, `admin/`, `state/`, `scripts/`).
- The documentation → English: the Ukrainian documents listed with their English twins; the twinless ones translated;
  the Ukrainian files removed; the links that pointed at them fixed.
- A guard test: no Cyrillic in the string literals of the interface modules outside an explicit allowlist (accepted
  inputs, mapping keys, patterns), and none in comments or docstrings outside quotes; the tests that pinned the
  Ukrainian answers updated.
- CLAUDE.md: the language rule (the chat follows the owner; the documents, the interface and the comments are English).

**DoD:** every slash command answers in English in the window, the terminal client and Telegram, with her content in
it still Ukrainian; the terminal client's labels and status words are English; no Ukrainian document is left in the
repository except quoted samples of her content; the guard test passes; the system prompt of a fixture turn is
byte-identical to the one before the phase; her replies on dev are still Ukrainian.

**Tests:** unit — each command's answer in English (the existing command tests updated), the thought-kind labels;
contract — the guard (interface literals, comments and docstrings), the byte-identical system prompt of a fixture turn,
the tool descriptions unchanged.

**Open questions (decide before `/generate-issues v4.8`):**
1. **The tools' own result phrases** (an error, a header) are read by the model and shown in the window's tool trace.
   Proposed: they stay as they are, as model-facing data next to the file or article text they carry, which is
   Ukrainian anyway.
2. **Her name in the documents and comments:** proposed to keep «Лілі», as the spec writes it today (a proper noun);
   the interface writes "Lili".

---

## v5 — The admin panel II: the server and the agent

**Status:** 🟡 In progress — the design is in [design/v5/handoff/](../design/v5/handoff/README.md) (2026-11-21); v5.1 released `5.1.0`, v5.2 released `5.2.0`, v5.3 released `5.3.0`–`5.3.1`, v5.4 released `5.4.0`, v5.5 released `5.5.0`–`5.5.3`, v5.6 released `5.6.0`, v5.7 released `5.7.0`, v5.8 released `5.8.0`, v5.9 released `5.9.0`–`5.9.2`, v5.10 released `5.10.0`.

The v2.10–v2.11 panel (`lumi-admin` on the box, port 8767) watches and configures both instances: eight health
checks, the containers' start / stop / restart, a 7-day usage table, a log tail, the settings editor with history and
rollback, the schedule and model sections as YAML text, promotion, an audit of its own actions and Telegram alerts on
a red prod check. This version makes it the place where the owner runs her, in **two separate areas: the server and
the agent** (Лілі today). **Operations first** (the owner, 2026-11-20): usage analytics with every paid call, its
origin and her tools, and the panel's new shell (v5.1); the health monitor with history, incidents and the containers
(v5.2); the log explorer and alert rules (v5.3); an audit of every change to an instance wherever it came from (v5.4).
**Then the agent:** her schedule and models — which model does what, switched from the panel (v5.5); her authored
texts (the canon and the other `core/*.md`) edited per instance, and the last turn's prompt with a copy button
(v5.6); her state and the conversation history (v5.7); her memory — every summary by tier and time, and the facts
about the owner, read and corrected (v5.8); her thoughts, gallery, journal and files (v5.9); the window's edits of her
files (v5.10); the review of the facts with a button (v5.11). The owner placed it as v5 on 2026-11-20, and the later versions moved up by one.

The concept, the new records and the open questions are in [ADMIN_PANEL_II.md](features/ADMIN_PANEL_II.md). **The
design** was made in Claude Design from [design/v5/BRIEF.md](../design/v5/BRIEF.md); its handoff is in
[design/v5/handoff/](../design/v5/handoff/README.md) (2026-11-21), and the brief's last section lists what each phase
still has to handle.

**Invariants of v5:**
- **The server and the agent are separate** in the page, the API and the registry. The server: the box, the
  containers, health, incidents, logs, alerts, the audit, each instance's settings, secrets and deploys. The agent:
  her usage and tools, schedule and models, texts and prompt, state, history, memory, thoughts, gallery, journal and
  files. The registry maps each agent to the instances that run it (today `lili` → prod, dev); the agent's API is
  `/api/agents/<agent>/<instance>/…`; no code path assumes her name. **The next version adds a second agent like
  her** (the owner, 2026-11-20).
- **One panel, both instances, LAN only, its own token.** Prod is red everywhere it appears.
- **The panel never writes a data root itself.** It reads ledgers and logs through read-only mounts and talks to each
  instance's server over the API with that instance's client token, held in the panel's process and never in the
  page. It writes only the instance folder's settings (v2.11) and authored copies (v5.6), outside `data/`. Every change
  to her memory (v5.8) or her files (v5.10) is the server's own route.
- **No view takes the turn lock or makes a model call** (a fact edit takes the lock briefly; a running turn → 409).
  **No paid call** unless the owner presses a button that says it costs one.
- **No secret** in any response, log line, audit line or alert; a container's `Env` is never returned.
- **What the panel keeps, it keeps in its own folder** (`~/lumi/admin/`), each store bounded.
- **Dev is free, prod is guarded:** settings, services, the schedule, the models and her texts on prod need the typed
  `prod`; edits of her files use the window's confirmations (the owner, 2026-11-20).
- **The page follows the design** ([design/v5/handoff/](../design/v5/handoff/README.md)): a static page in
  `admin/static/` with no framework, the tokens and the strings from the handoff, the mockup's look and font (the
  owner, 2026-11-21: Nocturne and Inter, Inter's file served from `admin/static/`), dark and light themes, the icons
  inlined as SVG, **nothing loaded from the network**, and every data string set with `textContent`.

Depends on: v2.10–v2.11 (the panel), v4 (the window's read-only routes and actions), v2.8 (the containers and the
Docker API).

### v5.1 — Usage analytics: every paid call, its origin, her tools

**Status:** ✅ Closed — released `5.1.0`.

**Goal:** the owner sees what she costs and what she does with her tools — by day and month, by provider, model, kind
and origin, with the month's forecast — and the history outlives the instance's 10-day ledgers.

Today `cache-log.jsonl` records the model calls only, and `core/logtrim.py` keeps 10 days of it. Voice (ElevenLabs),
dictation and Telegram voice notes (Deepgram), her pictures (Gemini image) and the web lookup are paid but not
counted, and no record says what started a call. A turn's tool trace lives in memory for one turn. This phase records
every paid call once (`cache-log.jsonl` gains `origin` and `channel`; a new `media-ledger.jsonl` holds the calls that
are not model calls, with their units: characters, audio seconds, pictures, requests) and every tool call
(`tools.jsonl`: the tool, the outcome, the duration, the result's size, the turn, the origin, and the one bounded
input line the window's trace already shows — never the result text). The **origin** names what started the call:
the owner's turn and its channel (`window`, `tui`, `cli`, `api`, `telegram` — read from the prefix of the
`X-Lumi-Client` id the clients already send since v2.4), a typed directive, a scheduled row, the room, her initiative, or housekeeping (the mood, the
session close, the compaction). The panel rolls the ledgers up per closed day into its own folder (kept 400 days) and
shows: month-to-date and the forecast to the month's end beside the previous month, cost per day by provider, per
model / kind / origin / channel, the cache hit ratio and what it saved, the turn latency trend (PRE / MODEL / POST),
the slowest calls, a range picker and CSV export; and a **Tools** view: per tool the calls, the failures and their
rate, median / p95 duration, the last error, the origins that use it, a per-day chart, the slowest and the failed
calls. Prices for the new units go into `core/pricing.yaml`. A message records its channel too (`Message.channel`,
additive), so the history (v5.7) can show and filter it.

**The panel's new shell** from the v5 design lands here, and every v2.10–v2.11 view moves into it, so nothing is
lost on the way:
- the frame: the attention strip (the red and amber checks now; incidents from v5.2, alerts from v5.3), the rail with
  the two areas, their groups and badges, the agent picker with the reserved second-agent slot, the header with the
  crumb, the updated time, the instance switcher (each instance's version) and the theme toggle, and prod's red edge
  on every view that follows the switcher;
- the shared pieces: the sign-in, the loading, empty and "can't reach {instance}'s server" states (the last answer,
  the retry), the confirmation dialog (the diff; the typed `prod`), the toast, the keyboard (P / D, J / K, Esc), the
  view, instance and theme kept in `localStorage`, deep links in the URL hash;
- the views carried over: Settings, Secrets, Config history and Promote restyled as the design draws them
  (Configuration); Health, Containers, Logs, the audit and the schedule and models YAML keep today's content in the new
  frame until their phases;
- a first **Overview**: the instance cards from today's checks and containers, the month's cost, the agent's card with
  its cost per instance. Later phases fill in the box and the incidents (v5.2), the alerts (v5.3), the last 24 hours
  (v5.2–v5.4), and her mood and last reply (v5.7);
- the registry's `agents` map with the agent-keyed API that the later phases fill.

**Tasks:**
- The recorders, written by the instance that does the work and never breaking a turn: `origin` + `channel` on the
  model-call records; `media-ledger.jsonl` for TTS (the v4.6 voice), STT (the v4.7 dictation, the Telegram voice
  notes), image generation and the web lookup; `tools.jsonl` from the tool loop. The channel from the `X-Lumi-Client` id's
  prefix (the window's `desktop-` as today; `tui-` and `cli-` added to those clients' ids).
- `core/pricing.yaml`: the non-token units; an unpriced unit is shown as "not priced", never guessed.
- The panel: the daily rollups (`~/lumi/admin/usage/`, `~/lumi/admin/tools/`, idempotent per day, 400 days); the usage
  and tools aggregates; the forecast; the CSV export; the Usage and Tools views.
- `Message.channel` (additive; written from the client id's prefix, `telegram` by the Telegram inbox, none on older
  messages).
- The Usage view as the design draws it: the range picker, the KPI strip (to date with the prod / dev split, the
  forecast, the previous month, the turns, the cost per turn), the cost per day stacked by provider with the forecast
  days outlined, the breakdowns by model, kind, origin and channel, the cache ratio and what it saved, the latency
  median with its band (a gap in the data drawn as a gap) and the PRE / MODEL / POST split, the slowest calls, the
  CSV export. The Tools view: the table, a tool's calls per day with its failures, its slowest and failed calls.
- The panel's new shell from the v5 design: `admin/static/` rebuilt on the handoff's tokens (`nocturne.css`,
  `tokens.css`, the light theme) and strings (`strings.json`), Inter's variable woff2 and its OFL license in
  `admin/static/`, the icons inlined; the frame, the shared pieces and
  the carried-over views listed above; the first Overview; the registry's `agents` map (`lili` → prod, dev) and the
  `/api/agents/<agent>/<instance>/…` routes (a 404 for an instance that doesn't run that agent).
- ARCHITECTURE §Contracts: the three record shapes, `Message.channel` and the channel prefixes; ADMIN_PANEL_II.md
  marked as built.

**DoD:** the panel shows prod's month-to-date cost with the voice, dictation and picture calls in it, each split by
origin and channel; her tools are listed with their calls, failures and durations, and a failing tool shows its last
error; a day older than the instance's 10-day trim is still in the charts; a fixture day's figures match a hand count;
the panel makes no paid call and writes no data root. Every v2.10–v2.11 function is reachable in the new shell; prod
is red wherever it is chosen; both themes work; a deep link opens its view; the owner checks the views against the
design (manual).

**Tests:** unit — each recorder writes one record with its units, origin and channel; a recorder that raises leaves the
turn intact; the tool record carries the bounded input and never the result; the rollup (a day closed once, a re-read
changes nothing, the 400-day bound); the forecast; each unit's price; contract — the three record shapes, no message
text and no secret in a record, the channel from the id's prefix (a missing or unprefixed id is `api`),
`Message.channel` (written on a new message, an older record loads without it); static — the page loads nothing from
the network, sets no data through `innerHTML`, and every string key it uses exists in `strings.json`; integration —
fixture ledgers of two instances → the Usage and Tools API; every v2.10–v2.11 API route still answers. The views are
a manual DoD check.

### v5.2 — The health monitor: history, incidents, the containers

**Status:** ✅ Closed — released `5.2.0`.

**Goal:** the owner sees how healthy each instance has been, not only now — uptime, incidents, trends — and how the
containers live.

Today the eight checks run every minute with a short history per check, and `health.jsonl` is rotated at a size cap.
Now the minute rows stay 48 hours and an hourly rollup per check 90 days; uptime is shown per check and per instance
over 24 h / 7 d / 30 d, with a timeline strip per check. An **incident** opens at an instance's first red check and
closes when none is red: when, how long, which checks, the first red detail and the container events inside it (kept
400 days). **The containers** — prod's and dev's `server`, `telegram-inbound`, `telegram-outbound`, and `lumi-admin`
itself: the state, the health status, uptime, restarts, the last exit code and an OOM kill named, the image tag, and
each minute one stats sample (CPU %, memory used and the limit, network and block I/O), charted over 24 h / 7 d; the
Docker API is read with GET only. **The box:** the kernel, the cores and the uptime, the load, the memory, the disk
and the running containers, read from the host (`/proc`, `statvfs`, the Docker API) and charted the same way.
**New checks:** the deploy
agent (its last run and result, a lock held too long), the newest prod archive's age, the image drift (prod's tag
against the newest release, dev's against `main`), the Agora space when it is on (the room's last `observe`), the
outbound Telegram's last send failure, the voice and dictation providers configured. The **model probe** button
(planned since v2.10) arrives: it says it costs one call and records the answer as a check.

**Tasks:**
- The history store (minute rows 48 h, hourly rollups 90 days), uptime, the incident builder (`incidents.jsonl`).
- The container sampler over the Docker API (inspect + one stats sample, GET only; `Env` and `Mounts` never
  returned) and its store; the box's trends.
- The new checks; the thresholds shown beside each check; the model probe (opt-in, one call, audited, its last
  answer and model shown).
- The Health view as the design draws it: per instance the summary and the 30-day uptime, per check its state, detail,
  a 48-cell timeline strip over the chosen range (24 h, 7 d or 30 d), its threshold and its uptime.
- The Incidents view: the list with its filters; an opened incident's timeline (a lane per check, an events lane: the
  container's death, the alert, the recovery), its container events and "Logs around" (the v5.3 explorer at that
  time; until v5.3, today's log tail).
- The Containers view: the groups (prod, dev, the box), each container's state, health, uptime, restarts, last exit,
  image, CPU and memory sparklines; an opened container's four charts (CPU, memory with its limit, network, disk I/O)
  and its facts (image, created, restart policy, OOM kills, ports); start, stop and restart as today.
- The Overview gains the box, the incidents and the last 24 hours' incidents; the attention strip its open incidents.

**DoD:** stopping and restarting dev's server yields one incident with its duration; an OOM-killed container (a
fixture) is named in its incident; a fixture day's uptime matches a hand count; the six instance containers and the
panel show CPU and memory over the last day; the panel makes no paid call unless the probe is pressed.

**Tests:** unit — the minute → hour rollup, uptime, the 48-cell strip for each range, the incident builder over
fixture runs (open, close, a flap), the stats parsing (CPU % from the deltas, memory, OOM from inspect) over fixture
Docker JSON, the box's figures over fixture `/proc` files, each new check over fixture state; contract — the Docker seam issues GET only for monitoring, no `Env` or secret in any container view;
integration — the health API over the fake runner with stats.

### v5.3 — Logs and alerts: the log explorer and the alert rules

**Status:** ✅ Closed — released `5.3.0`–`5.3.1`.

**Goal:** the owner finds a log line across both instances in seconds, and chooses what sends a Telegram alert.

**The log explorer:** every source in one view — each instance's `lumi.log`, `mood.log` and the Telegram daemons'
logs (10 days, as trimmed), each container's log, the panel's own log and the deploy agent's log; a time range, level,
logger, text or regex; a traceback folded under its line; the lines around a match; a live tail (SSE from the panel,
paused while scrolling up); a link to a line; the filtered lines downloaded; every secret redacted. **The alert
rules** (`~/lumi/admin/alerts.yaml`, edited in the panel with a diff and the audit): a check red or amber for N
minutes; a log pattern N times in M minutes; usage (today's cost over X, the month's forecast over Y, a provider's
failures); a container (a restart, an OOM, a restart loop); a scheduled row due and not fired. Each rule: the
instances, a severity (`critical` ignores quiet hours), quiet hours, a rate limit, on / off. The defaults reproduce
v2.11 exactly (any red check on prod). Delivery stays the dedicated admin bot, plus a banner in the panel; a message
names its rule and links its incident; the recovery message stays. **Acknowledge** (stops the reminders), **snooze**
(1 hour, until the morning), **mute**; an **alert history** of every message sent or held and why (400 days). From the
design: a rule's scope may also be the box; the editor shows a **back-test** (how many times the rule would have
fired in the last 7 days, computed from the stored history, nothing sent); the messages held in a rule's quiet hours
are **sent as one message when they end**; the alerts of one incident are **grouped** into one message; a log line
has a link (`#/server/logs?src=<instance>-<source>&at=<time>`).

**Tasks:**
- The log readers for the new sources, the merged and filtered view, the live tail (SSE), the download.
- The rule model + its file, the rule editor (validated, a diff, audited, delete), the evaluators per kind over the
  v5.1 and v5.2 data, quiet hours and rate limits, acknowledge / snooze / mute, the alert history (sent or held, and
  why: quiet hours, grouped with an incident, snoozed, muted).
- The back-test (a rule evaluated over the last 7 days of stored data, read-only); the held messages sent as one
  when the quiet hours end; the grouping by incident.
- The Logs view as the design draws it: the source chips grouped by instance and the box, the range, the level,
  the logger, the text or regex, the matches with ±2 lines and the hidden runs folded, the folded tracebacks, the live
  tail with its "Paused — N new lines" pill, the line links, the download.
- The Alerts view: the firing cards (acknowledge, snooze, mute), the rules table and the rule drawer (each kind's
  fields, the scope, the severity, the quiet hours, the back-test), the history.
- The Overview and the attention strip gain the firing alerts.

**DoD:** a word from an error on dev is found across both instances' sources with its traceback; the live tail shows a
new line within seconds; a log rule fires one Telegram message after N matching lines (a fixture) and one recovery;
an acknowledged alert stops repeating; with the default rules the alerts behave as in v2.11.

**Tests:** unit — each rule kind's evaluator over fixture data, quiet hours and `critical`, the rate limit, acknowledge
/ snooze / mute, the back-test over fixture history (equal to the evaluator's live firings), the held messages sent
once when the quiet hours end, two alerts of one incident in one message, the regex bound (a pathological pattern refused or timed out), the default rules equal v2.11's
behaviour; contract — no secret in a log view, an alert or the history; integration — a fixture log → a rule → the
fake sender.

### v5.4 — The audit: every change to an instance, wherever it came from

**Status:** ✅ Closed — released `5.4.0`.

**Goal:** one record of everything that changed either instance — from the panel or not — searchable, with the diff,
and checkable for tampering.

Today the audit records the panel's own actions only. Now each entry has a **source**: `panel` (as today, plus the
client's address and browser), `agent` (the deploy agent's deploy, confirm and rollback, with the tag, the archive and
the smoke's result — read from its log and state), `outside` (a settings file changed outside the panel — a
`lumi-cli config set` or a hand edit — found each minute by the files' hashes against the last ones the panel knew,
recorded with its diff, a secret named only), `window` (the owner's v4.5 actions, from each instance's
`actions.jsonl`) and `docker` (a container started, stopped or restarted outside the panel, from the Docker events).
**Tamper evidence:** each line carries the SHA-256 of the line before it, across rotated generations; a verify action
names the first line that doesn't match. Retention grows from one generation to 12 × 2 MB. The view: the chain's
banner (intact or broken, when verified, the number of entries, the last hash), filters (instance, agent, source,
action, result, time range, text), the diff of an entry with its client, line and hash, CSV / JSONL export. A setting
changed outside the panel is marked "changed outside" with its time in the Settings view.

**An alert on a change (the owner, 2026-12-08).** A sixth alert rule kind, `change`, reads the new entries of this
stream: a setting changed (from the panel or outside — the keys named, a secret's value never), a deploy, confirm or
rollback, a container started, stopped or restarted outside the panel; its fields are the sources and the instances.
One message per change (several in one run come as one), no "recovered" message — a change has no end. Until then
the v5.3 `stop-start` log rule (prod and dev) tells only that a server or a Telegram daemon stopped or started (an
applied setting restarts them), not what changed.

**Tasks:**
- The sources (agent, outside, window, docker) as read-only watchers; the client on panel entries.
- The `change` alert rule kind over the stream (its fields, its words, the editor's form, the back-test), one
  message per change and no recovery.
- The hash chain, the verify action, the rotation with the chain carried over.
- The Audit view with the chain's banner, its filters, the diff and the export; the "changed outside" mark in
  Settings; the Overview's last 24 hours gain the deploys and the changes.

**DoD:** a `lumi-cli config set` on dev appears as an outside change with its diff within a minute; a prod deploy
appears with its tag and archive; a window action appears with its source; a hand-edited line of `audit.jsonl` is
found by verify; no secret value in any entry; a `change` rule on dev sends one admin-bot message naming the key a
`lumi-cli config set` changed, and none on recovery.

**Tests:** unit — each source's watcher over fixtures (a changed file → one entry, an unchanged one → none, a secret
named only), the chain and verify (an edited, a removed, an inserted line), the rotation keeping the chain, the
filters, the `change` rule (a matching entry → one message, a secret's value never in it, no recovery);
contract — no secret in an entry or an export; integration — a panel apply and an outside edit → two entries in
order.

### v5.5 — The schedule and the models

**Status:** ✅ Closed — released `5.5.0`–`5.5.3`.

**Goal:** the owner sees and changes her timetable in a form — what fires when, what fired last, what fires next —
instead of YAML text; and sees which model does what on each instance, and switches it.

**The schedule.** The table shows the merged rows (`core.schedule.merged_rows`), each marked `authored`, `changed
here` or `added here`, with its trigger in words ("every 3 h between 08:30 and 23:30"), the directive, the topic, shown
or silent, on / off, the last firing (`schedule.state`) and its outcome (that firing's log line), and the next firings
(`core.schedule.next_due` with the quiet hours). A row's form: the directive from her registry, the trigger kind
(`every`, `idle`, `at` + `days`, `between` + `every`, `cron`) with that kind's fields, the topic (the placeholders
listed), `show`, `enabled`; validated by the core's own parser, with the next five firings previewed live before
saving. The form offers `every` (with its optional `between` window), `idle` and `at` (with the days); `cron` is
edited in "Advanced · YAML". A row shows its **missed** firings (the due times since its last firing, outside the
quiet hours, that did not fire), and the scheduler warns about them. The scheduler's settings sit beside it, the ones
that exist (on / off, `thoughts.quiet_hours`, `scheduler.day_cap`, `thoughts.spoken_ratio`), with the next firings
across all rows. A save is a v2.11 plan (the diff,
the history, the rollback, the audit, prod's typed confirmation, the restart the instance needs). A row can be reset
to the authored one or copied from dev to prod. The YAML editor stays as "Advanced".

**The models.** One table per instance: each role, the provider and the model it runs **now**, and what the settings
say (a difference is marked: a `/model-set` or `/model` switch lasts until the restart). The roles: her reply, the
think path, the mood, housekeeping (summaries, facts, compaction), the voice register, the tool step, the room
(`agora.model`), the web lookup, the pictures, the embeddings, the voice (ElevenLabs model) and the recognition (STT
provider and model). The active profile and the profiles (`core/models.yaml` with the instance's `models:` section);
a provider without a key is marked and can't be chosen. Each profile is a card with **Save** and **Now, until the
restart**; a role's option list shows each model's price from `core/pricing.yaml`. A new server route `GET /v1/models` (owner only, read-only,
never the turn lock) reports the running roles. **Switching:** pick a profile, or a model for one role from the
aliases and the profiles; **save** writes the setting as a v2.11 plan (persisted; prod's typed confirmation; the
restart it needs), and **now, until the restart** uses the existing `/model-set` / `/model` commands through `POST
/v1/command` for the roles they cover (the reply stack). Each switch is audited.

**Tasks:**
- The schedule rows' view model (the merge marks, the trigger in words, the last firing and its outcome, the missed
  firings, the next firings, the next up across rows); the form, the validation through `core.schedule`, the preview; the scheduler's settings beside it; the
  save as a plan over the instance's `schedule:` section; reset and copy to prod.
- `GET /v1/models` + the API contract; the models' view model (running vs configured, the profiles, the keys present —
  never shown); the switch (a plan, or the runtime command).
- The Schedule and Models views.

**DoD:** a dev row changed in the form fires at its new time; a prod change shows its diff and needs the confirmation;
the preview matches the firings that follow; an invalid trigger is refused with its reason; a row reset to the
authored one disappears from the instance's overrides; the Models view shows every role of prod and dev; dev switched
to another profile in the panel answers with it, and the switch survives a restart when saved; a runtime-only switch
is marked as differing from the settings.

**Tests:** unit — the trigger in words for each kind, the merge marks, the next-firings preview against
`core.schedule.next_due` (quiet hours, days, DST), the missed firings (none in the quiet hours, none before the last
firing), the form → row → plan, an invalid row refused; the models' view
model (running vs configured, a provider without a key); contract — `GET /v1/models` (owner only, 401 / 403, no key in
the answer); integration — an edit → the plan → the file → the merged schedule; a profile switch through the plan and
through the command on a fake server.

### v5.6 — Her texts and the prompt

**Status:** ✅ Closed — released `5.6.0`.

**Goal:** the owner edits her authored texts — the canon and the other `core/*.md` files — for either instance from
the panel, and sees the prompt she was given on the last turn, with a copy button.

Her character and behaviour come from authored files in the image: the canon (`core/canon/lili.md`), the inner voice
(`core/inner_voice.md`), the styles, the emoji map, the natal chart, the closeness levels, the nudges, the think
seeds, the voice tags, the room's rule and her initiative (`core/agora_room.md`, `core/agora_initiative.md`). Today a
change to one is a commit and a release, and the panel didn't edit them (the owner changed that rule on 2026-11-20).
Now an instance can carry **its own copy** of an authored file: the panel keeps it in the instance folder
(`~/lumi/<instance>/authored/<path>`, outside `data/`, mounted read-only into the containers), and the instance reads
it instead of the image's copy (an explicit path setting such as `persona.canon_path` still wins). **The editor:** the
editable files (an allowlist — authored texts only, never code, never the `_bak` copies), each marked `release` or
`changed here`; a file opened shows the instance's current text (its copy, or the running image's copy read through
the Docker API with GET); the size and an estimate of the tokens it adds to the prompt, with the change; the check of
that file's own loader (the closeness file must still give five levels, the emoji map the nine emotions, the natal
file its anchor); a save is a v2.11 plan (the diff, the history, the rollback, the audit, prod's typed confirmation,
the restart the instance needs). A copy can be reset to the release's, or copied from dev to prod. **Drift:** a copy
remembers the release copy it was made from; when a new release changes that file, the panel says so and shows both
differences; "download as a patch" lets the change go into the repo. A changed canon or inner voice moves the cached
prompt prefix, so the next turn writes the cache once. A drifted copy is resolved in one of three ways: **take the
release** (the copy reset), **keep mine** (the copy now remembers the new release's file, the mark cleared), or
**merge by hand** in the editor beside both differences; each is audited. The check line names the loader's check,
the sections, any unknown placeholder (the resolver's names) and the encoding. **The prompt:** a new server route `GET /v1/prompt` returns
what the `/prompt` command shows (owner only, the room's token 403, read-only, never the turn lock, no model call,
bounded): the last turn's system prompt with the cache split marked, its sections (canon, memory, mood, state, …) with
their sizes, the messages, and that turn's token counts, time, channel and model (the panel prices the counts). The panel shows it with **copy** buttons (the whole prompt;
the system part only). Over plain http on the LAN the page has no secure context and no clipboard API, so it copies
through a selected text area.

**Tasks:**
- The authored overlay: the instance resolves an authored file as `authored/<path>` when present, else the image's
  copy; an explicit path setting wins; the compose mounts the folder read-only; the allowlist.
- The editor: the list, the current text, the per-file checks through the core's own loaders (plus the sections, the
  unknown placeholders, the encoding), the token estimate and its live change, the plan, reset, copy to prod, the
  drift mark and both differences with take the release / keep mine / merge by hand, the patch download.
- `GET /v1/prompt` + the API contract; the Prompt view with the count strip, the outline with the cache split, the
  sections (a long one folded), the messages and the copy buttons.
- The v5.4 audit's `outside` watcher covers the authored folder (a hand edit of a copy is an outside change).
- ARCHITECTURE: the overlay rule and the route; ADMIN_PANEL.md's "not planned" line replaced.

**DoD:** the canon changed on dev in the panel takes effect after the restart (her next reply on dev follows it) and
is rolled back with one click; a closeness file that no longer gives five levels is refused with the reason; a prod
change shows its diff and needs the confirmation; after a release that changes an overridden file, the panel marks the
drift; prod's last prompt is shown with its sections and copied whole into the clipboard from the Mac's browser; no
model call, no turn lock.

**Tests:** unit — the overlay resolution (a copy present, absent, an explicit setting winning), the allowlist (a code
file, a `_bak` copy and a path outside refused), each file kind's check, the token estimate, the drift detection, the
patch; contract — `/v1/prompt` (owner only, 401 / 403, the bound, the cache marker), the overlay mounted read-only and
outside `data/`; integration — an edit → the plan → the overlay file → the instance's loader reading it.

### v5.7 — Лілі in the panel I: her state and the conversation history

**Status:** ✅ Closed — released `5.7.0`.

**Goal:** from the panel, the owner sees her as the window shows her — her state now — and reads the conversation
history of either instance.

**State** shows what the window's State view (v4.4) shows: the mood of the day, its resolution, reading and made-at
time, the theme of the day (its English name and scene), the biorhythms and the hormonal cycle, the closeness level
(its English name, five segments), and the last reply's emotion and intensity (her emoji and the caption) with the
owner's line it answered and its channel. The needs and the plans show the window's "Arrives in a later version"
until v6.5–v6.8 build them. The portrait stays in the window, whose face pack lives beside the client. **History** is a new server
route, `GET /v1/history`: owner only (the room's token 403), read-only, user-scoped, bounded (at most 100 messages a
page, a cursor, a day, a channel filter, a case-insensitive text search over the last 30 days or, on request, all
time), never the turn lock, no model call. Each message: who, when, the text, the emotion and intensity, the
conversation move, the channel (v5.1's `Message.channel`), her pictures (v4.2), and for her replies the turn's tools
with their outcome, input line and duration (joined from v5.1's `tools.jsonl`). Her hidden reasoning is never there (it is never persisted); the room's lines are
not there (they are the space's). The panel calls `/v1/state`, `/v1/today` and `/v1/history` with the instance's
client token, on its own side.

**Tasks:**
- `GET /v1/history` + the API contract; ARCHITECTURE §Server API v1 "v5.7 (additive)".
- The panel's instance client for the owner routes (the token from the instance's `secrets.yaml`, never in the page),
  its `/api/agents/<agent>/<instance>/…` routes.
- The State view as corrected after the export (the theme, the hormonal cycle, the English closeness names, the needs
  and plans placeholders); the History view (the day dividers, "Load earlier", the channel toggles, the search with
  its counter, "Jump to" a date, her pictures, a reply's folded tools with the failed ones, the no-results state).
- The Overview's agent card gains her mood and last reply.

**DoD:** the panel shows prod's state as the window shows it at the same moment; the history of a fixture conversation
pages back across days, finds a word and lists a reply's tools; the room's token gets 403 on `/v1/history`; no model
call, no turn lock.

**Tests:** contract — `/v1/history` (owner only, 401 / 403, the page cap, the search window, the channel filter), the
API route set; unit — the paging cursor, the search (30 days, all time), the channel filter (an older message without
a channel), the tools join, no think text; integration — the panel's routes over a real
server with fixture data.

### v5.8 — Her memory: the summaries and the facts about you

**Status:** ✅ Closed — released `5.8.0`.

**Goal:** the owner reads every layer of what she remembers — the summaries by time — and reads and corrects the
facts she keeps about the owner.

Her memory of a conversation has layers: the running digest of a long session (the in-session compaction), each
session's summary (the detailed `summary` and the one-line `gist`, v0.9), the day digests, the week digests and the
facts digest; the room's own digests (v3.2) are a separate store. **Summaries:** a new server route
`GET /v1/summaries` (owner only, read-only, user-scoped, bounded, never the turn lock) lists them by tier and time; the
view is a timeline (a session's start and end hours, its summary and gist, the digests of the session; a day; a week)
with a tier filter, a date range and a search; each entry says what it covers (a session's first and last message
time and their count, derived from its messages; the number of sessions or messages consolidated) and when it was
written; the room's digests are a separate filter, labelled. **Facts:**
`GET /v1/facts` lists the facts about the owner (the text, the confidence, the source line, when, the identity-core
mark, obsolete or not) with a filter and a search; **edits** — add a fact, correct a fact's text or confidence, mark
one obsolete and restore it, pin or unpin it in the identity core — go through new owner routes on the server, never
the panel writing the store: **non-destructive** (a correction marks the old row obsolete and adds the new one; nothing
is deleted; the old row's new `replaced_by` names its replacement, shown as "corrected <date> → «…»"), a fact
addressed by its text as the store does today, the facts digest marked stale, the fact's recall vector replaced, a short wait for the turn lock (a
running turn → 409, try again). The server logs each edit in its `actions.jsonl` (`origin: admin`), and the panel in
its audit with the old and the new text. Per-user isolation holds: every route reads and writes only the resolved
user's records.

**Tasks:**
- `GET /v1/summaries`, `GET /v1/facts` and the fact edit routes + the API contract; ARCHITECTURE §Server API v1 "v5.8
  (additive)".
- The fact edits in the core's memory layer (obsolete + new row with `replaced_by`, the digest stale, the vector
  replaced), under the turn lock. `LongTermFact.replaced_by` is additive (older rows load without it).
- The Summaries view (the tier chips and the room's, the timeline by day, a session's detailed summary folded); the
  Facts view (All / Core / Obsolete, the search, the pin, the confidence bar, the edit dialog with its slider and the
  core box, the 409 shown as "Refused — she is in the middle of a turn" with Try again); the audit lines.

**DoD:** the panel shows prod's summaries for a chosen day with each session's hours, its summary and gist, the day's
digest and the week's; a fact corrected on dev appears corrected in her next prompt (the `/prompt` view) and the old
one is kept as obsolete; an obsolete fact restored comes back; the room's token gets 403 on every route; an edit
during a running turn answers 409 and succeeds after it.

**Tests:** contract — the routes (owner only, 401 / 403, the bounds), the isolation (a second user's facts and
summaries never returned or changed), the edit never deleting; unit — the summary timeline model (a session's span and count from fixture messages), the fact correction
(obsolete + new, `replaced_by`, the digest stale, the vector replaced), the 409 while a turn holds the lock; integration — an edit
through the panel to a real server over a fixture store → the next prompt carries the new fact.

### v5.9 — Лілі in the panel II: thoughts, gallery, journal and files

**Status:** ✅ Closed — released `5.9.0`–`5.9.2`.

**Goal:** the window's views in the panel, for both instances.

Thoughts (paged, the surfacing filter, the kinds with their counts, spoken or silent, the totals, each thought's
emotion with her emoji and its seeds as the origin line), Gallery (Pictures and Trash, the thumbnails, a picture in a
lightbox with its size, pixels and time, and the model and where it was shown, joined from v5.1's ledgers for the
pictures made since), Journal (the days with their entry count and mood line, a day's stamp — mood, biorhythms,
forecast — and its entries by time; owner-only by rule, read with the owner's token) and Files with the markdown
reader (the path bar, the trash): over the v4.1–v4.5 routes, through the panel's server side. The gallery's trash
lists the pictures in `.trash/` that the actions log knows (the v4.5 restore rule). The reader shares the window's safe renderer (`desktop/ui/`), never
`innerHTML`; pictures come only through the panel. Read-only.

**Tasks:**
- The panel's routes over `/v1/thoughts`, `/v1/images` (+ the thumbnails, the trash's pictures), `/v1/journal`,
  `/v1/files…`; the join of a picture's model and shown from the v5.1 ledgers.
- The shared markdown renderer (one module used by the window and the panel).
- The Thoughts, Gallery, Journal and Files views.

**DoD:** the owner reads prod's journal, browses her gallery and thoughts and opens a markdown file in the panel, and
the same on dev; nothing is written; a relative link in a file opens inside her sandbox only.

**Tests:** unit — the shared renderer (no HTML from her content, the link and image rules) run for both pages;
integration — the panel's routes over a fake server (each view, a 404, a 403 passed through as a readable line);
contract — no token in any page response.

### v5.10 — Edits of her files from the panel

**Status:** ✅ Closed — released `5.10.0`.

**Goal:** the window's edits of her files from the panel: upload (create-only, capped), download, rename, move to
`.trash/` and restore.

Each is the server's v4.5 action, called by the panel with the instance's client token, so the server's guards
apply (`safe_path`, create-only, nothing deleted). The confirmations are the window's (the owner, 2026-11-20). The
server records each action in its `actions.jsonl` with `origin: admin`; the panel records it in its audit. "Show this
to her" is not included: it starts a turn.

**Tasks:**
- The panel's routes over the v4.5 actions (upload streamed with the cap, download, rename, trash, restore).
- `origin` on the server's action records (`window` / `admin`).
- The actions in the Files and Gallery views as the design draws them (Upload in the path bar, rename inline with
  Enter / Esc, move to trash, restore in the Trash tab), with the window's confirmations.

**DoD:** a file uploaded to dev from the panel appears in her sandbox and in both audit records; a rename and a move to
`.trash/` on prod ask the window's confirmation and are restored from the panel; an existing name is never
overwritten.

**Tests:** integration — each action through the panel to a real server over a fixture sandbox (create-only, the cap,
`.trash/` and restore); unit — the origin on the action record; contract — the panel never writes the sandbox
directly (no write path into a data root).

### v5.11 — The review of the facts from the panel

**Status:** 🟡 In progress — issues generated (LUMI-391…395).

**Goal:** the owner cleans and ranks her facts with a button in the panel; the `/review-facts` skill becomes a script
(the owner, 2026-12-25).

Prod marks 849 of its 2538 current facts as core (2026-12-29) and her prompt takes the first 50, so which facts she always
has with her is decided by their order. Before this phase only the skill could review them: an agent read `store.json` with
every Lumi process stopped. In v5.11 the review runs inside the instance's server: the model gets the facts as a numbered list and answers
with numbers and reasons, the code checks the answer and keeps a **proposal** — duplicates, outdated ones, irrelevant
ones, the core facts that need the owner's own decision, and the new identity core in its order. The owner ticks what
to accept and applies it; nothing is deleted, and the last review can be undone. The details are in
[ADMIN_PANEL_II.md](features/ADMIN_PANEL_II.md) §"v5.11 — the review of the facts".

**Tasks:**
- `core/facts_review.py` (the numbered list, the batches when it is too long for one call, the check of the answer, the
  plan, the apply and the undo over the v5.8 rules) and its authored rules in `core/facts_review.md`; the review's model
  as a setting; its calls in the usage ledger with their own origin.
- The routes `POST` / `GET /v1/facts/review`, `…/apply`, `…/undo` (owner only; the model works without the turn lock,
  the apply and the undo take it briefly, 409 while a turn runs) + the API contract; ARCHITECTURE §Server API v1 "v5.11
  (additive)".
- The panel: the button in the Facts view with the model, the number of facts and the estimated cost, the progress, the
  proposal with its tick boxes, Apply and Undo (on prod the start, the apply and the undo with the typed `prod`); the audit
  lines.
- `scripts/review_facts.py` over the same routes (propose, show, apply, undo); the skill `.claude/skills/review-facts/` is
  removed, and every document that names it points to the button and the script.

**DoD:** a review started on dev from the panel shows its cost before it starts and its proposal after; nothing in the
store changes before Apply; after Apply the core is exactly the chosen facts in the chosen order and her next prompt has
them; no fact is deleted, and Undo gives back the marks and the order; a core fact is never made obsolete unless the
owner ticked it; a fact corrected between the proposal and Apply is skipped and named; she answers a turn while the model
reads the facts; the script gives the same proposal and the same result.

**Tests** (the model mocked, no paid call): unit — the answer's check (an unknown number, one named twice, a core fact
in the wrong list, a cut answer), the plan, the apply and the undo, the batches; contract — the routes (owner only, 401 /
403 / 409), the isolation (a second user's facts never read or changed), nothing deleted; integration — a review through
the panel to a real server over a fixture store → the next prompt carries the new core; the script over the same server.

---

## v6 — Personality: topics, needs, inner life, inner monologue, emotional memory, thoughts, semantic recall, voice mode II

**Status:** 🔲 Planned.

Лілі's inner person — who she *is* between and beneath conversations, on top of the v1 interface, running on the v2 server — her brain already always-on. **Topics** open it: a per-user **topic base** — storylines with open loops (v6.1), the **topic RAG** association material that feeds the v1.1 `associate` move (v6.2), real **OpenAI streaming** for the OpenAI-compatible adapter (v6.3), and **news-seeded topics** — fresh material aimed at her real interests (v6.4); then the core: a **life of her own between conversations** (day/week/weekend intentions and an away-gap filled with activities, memories and **dreams** — v6.7–v6.8), the **needs** that pull her from inside (v6.5–v6.6), an **inner monologue** in her own voice before she speaks (v6.9), and a long-term **emotional memory** of each user as her first-person impressions (diary, not stenographer — v6.10–v6.11), closed by the last two memory refinements (the thoughts tier goes pull-based v6.12; recall learns **topics** v6.13). These deepen *who she is*, not how she's reached — the one exception is the closing **voice mode II** (v6.14), the deferred OpenAI Realtime remainder of v1.6, parked here until daily use shows the shipped chain-WS voice isn't enough.

**Two invariants run through it.** Her **inner life and needs are global** (one being — the stores are not `user_id`-keyed; only surfacing is per-conversation), while her **emotional memory is per-user and isolated** (her impressions of *this* person never cross users). And **none of it ever touches competence** — it colors tone, warmth, what she carries and how she says things, never how capable or willing she is to help; she stays **honest about its nature** (inner/imagination, never a physical-world claim). Depends on: v2 (the server her brain runs on), v1 (the conversation system — v1.1 moves), v0 (mood, the injected clock, the emotion channel, closeness, the memory layers).

### v6.1 — Topic base: conversation memory with open loops (per-user)

**Status:** 🔲 Planned.

**Goal:** Лілі remembers **topics** — not facts but *storylines of conversations*: an **`arc`** (who held which position, where it went — so an argument continues instead of restarting), **open loops** (the unanswered questions she can return to), and an **interest score** learned from your actual engagement. This is the own material of the `associate`/`return` moves — the thing that makes leading possible.

A new **per-user** layer behind the `Repository` (the isolation invariant, pinned by a contract test), beside facts (precision, v0.34–0.36) and the coming impressions (her feelings, v6.10) — storylines, neither of those. **The model proposes, code owns the record** (the v0.8/v6.8 pattern): a **housekeeping-tier** close-pass (v0.40/41 — Haiku on the anthropic profile) matches the session transcript against the base (≤50 topics whole; an index beyond), updates arcs, closes answered loops / adds new ones, and scores interest 1-5 from engagement (reply length, counter-questions, who initiated, returns, topic-changes); code merges the JSON. Code also computes **effective interest** (score × recency multiplier, the injected v0.4 clock — deterministic) and injects **top-3 starters** at session start (~150 tokens: title + one arc line + an open loop — the v0.34 lean pattern; open loops first, then interest × freshness). A **non-interference rule:** starters feed `associate`/`return` (typically the emergency mode or a lull) — while you lead and answer at length, they stay untouched. The **archive backfill** ships as a dev-time propose-then-apply skill (chunked extraction on the housekeeping tier → local-`Embedder` dedup clustering → merge → human review; pilot on 10 sessions first) — the same propose-then-apply shape as v6.13's `/discover-topics`. Off (`LUMI_TOPIC_BASE`, default) → no store, no pass, no starters. Depends on: v1.1 (the moves it feeds), v0.40/41 (the housekeeping tier), v0.2 (Repository), v0.4 (clock), v0.16 (the local embedder, backfill only).

**Tasks:**
- The **`TopicRecord`** store `{id, title, status: open|exhausted|new, arc, open_loops[], interest, sessions_count, last_touched, source: user|curiosity|news}` behind the `Repository`, keyed by `user_id` (contract test).
- The **close-pass** on the housekeeping tier (transcript + base → match / update / create / score); **code merges** — the model never writes the store.
- **Effective interest** + **starter selection** in code (fixed clock, deterministic); the session-start injection (~150 tokens).
- The **backfill skill** (dev-time, propose-then-apply, pilot-first): chunked extraction (v0.30 precedent) → local clustering → merge calls → review → apply.
- A **`/topics-base`** command (top topics + open loops by name). Config: `LUMI_TOPIC_BASE` (off), `LUMI_TOPIC_STARTERS` (3).

**DoD:** a session touching a topic updates its arc and loops (mock transcript); a loop the user answered closes; interest follows the engagement criteria; the next session carries top-3 starters and she **returns to an open loop** (the `return` move fires with starter material — mocked); topics never cross users; **off → byte-identical**.

**Tests:** unit — the merge (match/update/create, loop close, scoring on canned transcripts); effective interest under a fixed clock; starter selection (loops-first). Contract — per-user isolation (A↔B); the store keyed by `user_id`. Integration — session-close → base update → next-session starters (mock model, fixed clock). **No paid calls.**

### v6.2 — Topic RAG: relevant association material (`kind="topic"`)

**Status:** 🔲 Planned.

**Goal:** the `associate` move stops relying on luck — each turn retrieves the 1-2 **relevant open topics** semantically and offers them to the think-phase as association material, so her associations land *in the current conversation*; the static top-interest starters keep serving `return` (there priority matters, not relevance).

Not a new search layer — a third **`kind`** in the shipped store: **`kind="topic"`** vectors (title + arc, re-embedded on update) beside `kind="message"` (v0.16) and `kind="fact"` (v0.36), additive under the memory-records contract test. The query vector is the one **already computed** for the v0.17 auto-RAG (no extra embedding); retrieval prefers `status=open` with loops, dedupes against the window/starters, keeps a relevance floor, and **degrades to no block** (never blocks a turn). While the base is small (~<50 topics) a plain prompt index suffices — the vector path turns on as it grows. **Composes with v6.13, not duplicates it:** v6.13 routes *message* recall by an authored closed taxonomy; this retrieves *topic records* as move material — and the living base is ready feed for v6.13's `/discover-topics` authoring. Same isolation (topic vectors per-user, contract test). Off (`LUMI_TOPIC_RAG`, default) → v6.1 starters only. Depends on: v6.1 (the base), v0.16/v0.17 (the seams + auto-RAG), v0.36 (the `kind` discriminator).

**Tasks:**
- `kind="topic"` vectors: embed on create/update (title + arc); update the memory-records contract test + ARCHITECTURE §Semantic recall in the same commit.
- The **turn hook**: reuse the auto-RAG query vector → top-K open topics ≥ floor → a compact association-material block in the think prompt; dedupe vs window/starters; degrade to nothing on any failure.
- The small-base shortcut (full index in prompt below a threshold — no vector search).
- Config: `LUMI_TOPIC_RAG` (off), `LUMI_TOPIC_RAG_K` (2), `LUMI_TOPIC_RAG_FLOOR`.

**DoD:** a turn about a subject surfaces that subject's open topic (mock embedder, deterministic); off-topic stays out (floor); retrieval is per-user; a failure degrades to no block, never blocks the turn; **off → v6.1 behavior byte-identical**.

**Tests:** unit — embed-on-write/update; the turn hook (top-K, floor, dedupe, degrade); the small-base shortcut. Contract — isolation (A's topics never surface for B); `kind="topic"` additive (memory-records). Integration — turn → relevant topic in the think prompt → the association move uses it (mock). **No paid calls** (mock embedder).

### v6.3 — OpenAI streaming: real SSE for the OpenAI-compatible adapter

**Status:** 🔲 Planned.

**Goal:** `LUMI_STREAM` delivers **real token-by-token streaming on OpenAI + DeepSeek** (and the OpenAI **Responses** API for GPT-5 / o-series), closing the gap left by [v1.4](#v14--streaming-replies-tui--sentence-chunked-voicer): there those providers had the streaming *seam* but emitted the whole reply in **one chunk**. After this the felt-latency win (~2–3 s TTFT) is uniform across **Anthropic / Gemini / OpenAI**; MiniMax stays on blocking-emit (no SSE seam — documented). **No new mechanism** — the v1.4 [`core/streaming.py`](../core/streaming.py) helpers (`decode_json_string_value`, `StreamTagFilter`) and the `reply_structured_stream` seam are reused; only the per-client SSE plumbing is added. **Emotion validated at completion; the `{reply, emotion, intensity}` contract, Telegram (a complete-record channel), and off (`LUMI_STREAM`) → byte-identical are all unchanged.** Depends on: v1.4 (the streaming seam + helpers), v0.18 (the OpenAI-compatible adapter + Responses client).

**Tasks:**
- **`OpenAICompatibleClient` streaming (OpenAI + DeepSeek).** `chat.completions.create(stream=True)` → accumulate `choices[0].delta.content`; because structured output rides JSON mode / `response_format` json-schema, decode the growing `reply` field with `decode_json_string_value` and emit deltas; capture usage/stats from the final chunk (`stream_options={"include_usage": true}`). A **tool turn** runs the blocking loop then emits once (terminal round only); any error → the blocking `reply_structured` fallback.
- **`OpenAIResponsesClient` streaming (GPT-5 / o-series).** Stream the Responses SSE — `response.output_text.delta` for the answer; the reasoning-summary deltas route to the think-box (`on_think_delta`). Resolve `{emotion, intensity}` at completion; same tool-turn / error fallback.
- **Reuse, don't duplicate.** The `<think>`/tag filter, the reply-field decoder, and the `on_delta`/`on_think_delta` contract are unchanged — this phase is per-provider SSE wiring only. MiniMax keeps its blocking-emit (a one-line doc note).
- Tests: an **injectable stream transport / fake SSE iterator** per client (no network, no paid CI), mirroring the v1.4 Gemini/Anthropic fakes.

**DoD:** with `LUMI_STREAM=on` on an OpenAI/DeepSeek profile a reply **streams token-by-token** (assembled == the blocking reply; `{emotion, intensity}` parsed/validated at completion); the **Responses** API streams its answer and routes reasoning to the think-box; a **tool turn streams only its terminal round**; a **malformed/aborted stream degrades** to the blocking path; **off → byte-identical to v6.2** (payloads, reply text, records). MiniMax is unchanged (blocking-emit).

**Tests:** unit — a **fake OpenAI streaming client** emits `delta.content` fragments → the assembled reply equals the non-streamed one and the emotion is parsed on completion; the **Responses** fake streams `output_text.delta` + a reasoning-summary delta → answer + think-box; a **malformed stream** degrades to blocking. Contract — **off → identical output and records to v6.2** (pinned). Integration — a full streamed turn on the OpenAI adapter against the fake SSE. **No paid calls** (all streams mocked). Depends on: v1.4, v0.18.

### v6.4 — News-seeded topics: fresh material aimed at real interests

**Status:** 🔲 Planned.

**Goal:** Лілі brings something *new from outside* that actually lands: the scheduled news acts stop reading an authored fixed topic and **seed from the topic base** — the morning `%brief` searches along your top-interest topics, finds 1-2 fresh pieces, records each as a **`status=new`** topic, and one such find joins the next session's starters. "Читала про..." aimed at what engages you.

All tools are shipped — this phase only **rewires the seed**: a schedule-row option resolves at fire time (the v0.12 resolver) to the top 3-5 effective-interest topics instead of `schedule.toml`'s literal string; the act runs the existing `%brief`/`%catchup` (v0.33) over `news_search`/`news_read` (v0.25) or `web_lookup` (v0.27); the find writes back as `{status: new, source: news, arc: one line}` (code owns the write). **The v0.33 de-identification rule applies in full force:** the query is seeded by *your interests*, so only the **topical part** leaves the machine — topic titles scrubbed of names, relationships, anything from memory (**pinned by a test**); returned text stays untrusted data, and she stays honest it's read, not lived. **Restraint:** ≤2 generated topics per session; a new topic is a topic *change*, so it surfaces only on a lull, never mid-living-topic (the thought-stream restraint); `new` topics that don't catch on within 2-3 sessions (interest 1-2) are archived by a code sweep. A no-tools fallback ("suggest 2 adjacent topics not in the base") works offline and without keys. Off (`LUMI_TOPIC_NEWS`, default) → the authored fixed-topic rows unchanged. Depends on: v6.1 (the base), v0.25/v0.27/v0.33 (the tools + the de-id rule), v0.42 (the scheduler).

**Tasks:**
- The **seed source**: a schedule-row option (e.g. `topic_from = "interests"`) resolving at fire time to top-interest topics, **de-identified** (titles only, scrubbed).
- The **write-back**: a find → a `status=new, source=news` record (code writes); one `new` topic joins the starters beside the top-3.
- **Restraint guards:** ≤2 per session; lull-only surfacing; the 2-3-session archive sweep (code, at close).
- The **offline fallback** (no external call). Config: `LUMI_TOPIC_NEWS` (off), `LUMI_TOPIC_NEWS_MAX` (2).

**DoD:** a scheduled brief fires with a base-seeded, de-identified query (**pinned: the outgoing query carries no memory/personal fields**); the find lands as a `new` topic and appears as a starter; it never interrupts a living topic; uncaught `new` topics archive; **off → the fixed-topic rows byte-identical**.

**Tests:** unit — seed resolution (top-interest → query; the de-id scrub); the write-back; the archive sweep; the fallback. Contract — no personal data in the outgoing query (pinned); per-user isolation. Integration — a schedule fire → mock provider → a `new` topic → a next-session starter (all mocked). **No paid calls.**

### v6.5 — Needs I: the drives (real ticks + tick-driven levels that pull her)

**Status:** 🔲 Planned.

**Goal:** under her mood sits a motivational substrate — **6 authored drives** (creation / solitude / connection / freedom / meaning / novelty) whose **levels** (0..1) rise and fall with her time and **pull** her tone from inside: the hungriest need colors the daily mood, and a warm exchange feeds `connection`. Here the drives **exist and pull**; *acting* on them is v6.6, and the plans they will tilt are v6.7. **This phase is also where ticks become real:** the v0.42 tick service shipped as an **empty seam** (a registry no handler ever populated — the fast timer fires into a no-op), and v6.5 registers its **first actual handlers** — her heartbeat, then the needs evolve on top of it.

**The heartbeat (real ticks, first).** A persisted **`Heartbeat{tick_count, last_ts}`** advanced by a registered code handler on **every fast tick** — the proof her time actually flows, and the beat everything else rides on. Saved on every beat (best-effort, the `schedule.state` pattern), **resumed on start** (the count survives restarts; no catch-up — missed beats while the TUI is closed simply don't exist). **Visible:** each beat logs at debug and an hourly heartbeat line at info (closing the silent-tick observability gap the day-cap freeze exposed), and a **`/ticks`** command shows the total count, the last beat, and this session's beats. The `%update_state` needs handler registers **beside** it as the second handler on the same beat.

**Her time flows only while the TUI runs (no gap math).** The levels evolve on the v0.42 **fast tick** — `%update_state` is a **code handler** on the tick service, **not a model directive** (silent bookkeeping: no `Thought`, no model call). Each tick computes the pure **`evolve(levels, last_ts, now)`** — **fractional-Δt decay** per drive + a gentle **drift toward the calm middle** — and persists. On close the state is **saved as-is**; on start she **resumes where she left off** (`last_ts` reset to now, **no catch-up**) — absence doesn't starve a need (gap time returns, balanced, with the v6.8 away-gap). Two rules make this correct: the math is **split-invariant** (advancing in two steps equals one step — tick frequency never changes semantics), and **reads always evolve-on-read** (the mood merge / prompt block / `/needs` compute `evolve(…, now)` on the fly, never the raw stored snapshot), with **evolve-before-mutate** on every event write (the warmth lift).

**Never competence; inner, not a demand on you.** Global to Лілі (one being — the store is **not** user-keyed; pinned by a contract test). Reuses v0.6 (mood) + v0.8 (the merge pattern) + v0.10 (the warmth read) + v0.4 (clock) + v0.2 (Repository) + v0.42 (the tick service). See [NEEDS_full.md](features/NEEDS_full.md).

**Tasks:**
- **The heartbeat — the first real tick handler:** `Heartbeat{tick_count, last_ts}` persisted (the `schedule.state` pattern), `beat()` registered on the v0.42 tick service; count survives restarts (resume, no catch-up); debug-per-beat + hourly info log; a **`/ticks`** command (total / last beat / this session).
- Authored **`core/needs.md`** — the 6 drives, each with a decay rate / weight / satisfied-by / deficit voice (+ the **threshold & cooldown** fields authored now, used by v6.6); a loader.
- A **global `Needs{levels, last_ts}` store** behind the `Repository` (not user-keyed; contract test).
- The pure **`evolve(levels, last_ts, now)`** (fractional-Δt decay + drift to the middle; clamp 0..1; **split-invariance pinned by a test**).
- The **`%update_state` tick handler** (code, not model): evolve → persist, registered on the v0.42 fast tick; state saved on close, resumed on start (no catch-up).
- **Evolve-on-read** everywhere levels surface (the mood merge, `/needs`, the `{hungriest_need}` placeholder); **evolve-before-mutate** on the `connection` warmth lift (`RelationRead.warmth`, v0.10).
- The **mood-call merge**: the hungriest need joins the daily mood inputs (beside biorhythms — the v0.8 pattern); colors tone, **never competence**.
- A **`/needs`** command (levels by name, hungriest marked). Config: `LUMI_NEEDS` (off by default).

**DoD:** the tick service runs **real registered handlers** — the heartbeat advances and persists on every fast tick, its count **survives a restart** (resume, no catch-up), the log shows the beat (hourly info line) and `/ticks` renders it; with `LUMI_NEEDS` on, the 6 levels evolve on the same beat while the TUI runs and are **frozen across restarts** (saved on close, resumed as-is, no catch-up); every read shows current levels even between ticks (evolve-on-read); the hungriest need colors the daily mood (**never competence**); a warm turn lifts `connection`; the store is **global, not per-user**; `/needs` renders; **off → byte-identical** (the heartbeat, as tick-infra bookkeeping, rides the existing `LUMI_SCHEDULER` gate like `schedule.state`).

**Tests:** unit — the heartbeat (beat advances + persists; restart resumes the count, no catch-up; a corrupt/missing state file → a fresh zero, never raises; `/ticks`); exact levels under a fixed clock (fractional-Δt decay + drift); **split-invariance** (two steps == one); **frozen-across-restart** (no catch-up decay); evolve-on-read vs the stale snapshot; the warmth lift (evolve-before-mutate); the hungriest selection; the mood merge; `/needs`. Contract — the `Needs` store is global, never per-user-keyed. **No paid calls** (the tick handlers are code; the mood call mocked).

### v6.6 — Needs II: actions (a hungry need moves her)

**Status:** 🔲 Planned.

**Goal:** a need that crosses its threshold **does something** — the tick doesn't just update numbers, it lets the hunger act: a `creation` deficit fires a `%think` in its deficit voice, `novelty` may fire `%wonder`/`%lookup`, a `connection` deficit may graduate into a quiet spoken line. **Restraint is the feature**: rare, capped, never a demand.

On each fast tick, **after `evolve`**: check each drive against its **authored threshold** (`core/needs.md`, from v6.5); a crossed threshold **fires its authored directive via `run_directive`** (the v0.42 path — so the v0.40 think-tier routing and the v0.33 surfacing apply for free), seeded by the drive's **deficit voice** (resolved at fire time via the placeholder resolver). Guards: a **per-need cooldown** (a need sitting above threshold must not fire every tick), the scheduler's **quiet-hours veto + day caps**, and the hard rules — **never competence; inner, not a demand** (a `connection` firing is her own quiet wish, never "talk to me"). Depends on: v6.5 (the levels + authored thresholds), v0.42 (the tick + `run_directive`), v0.12/v0.33 (the directives it fires).

**Tasks:**
- The **threshold check** on the fast tick (after evolve): per-drive `threshold` / `cooldown` / directive name from `core/needs.md`; a crossing fires via `run_directive`.
- **Guards:** per-need cooldown state (persisted beside the levels), the quiet-hours veto + the v0.42 per-day caps; the deficit voice as the seed (placeholder resolved at fire time).
- Config: `LUMI_NEEDS_ACT` (off by default, on top of `LUMI_NEEDS`).

**DoD:** with `LUMI_NEEDS_ACT` on, a drive crossing its threshold fires its authored directive (a silent `Thought`, or a graduated spoken line) **at most once per cooldown**, never in quiet hours, capped per day, colored by the deficit voice; **never competence, never a demand**; **off → v6.5 numbers only, no acts**.

**Tests:** unit — a threshold crossing fires once then cools down (fixed clock, scripted ticks); quiet hours + day caps suppress; the seed carries the deficit voice; off → no fire. Integration — a fired directive runs through `run_directive` → a `Thought` records; per-user surfacing isolation holds. **No paid calls.**

### v6.7 — Inner life I: plans & state (intentions she carries)

**Status:** 🔲 Planned.

**Goal:** Лілі **carries her own intentions** — what she has on today, this week, the weekend — so she can offhandedly mention "the track still isn't done today" or "can't wait for the weekend" even when you didn't ask. The planning half of an **inner life that continues between conversations**; the needs (v6.5) now get something to **tilt**.

Three planning layers held in a **global** personal store (one Лілі — **not** per-user), advanced by the same **pure, idempotent `update(state, now)`** pattern as the needs — driven by the v0.42 tick (the `%update_state` code handler grows **boundary detection**; the first tick after a start covers a restart across a boundary):
- **Weekly intentions** (3–5 soft goals in her voice), **weekend intentions** (a different spirit — water, mountains, music, silence), **today's plan** (1–3, from weekly goals + her routine + carry-overs + the v0.6 mood **+ the hungriest need — the v6.5 tilt lands here**). Unfinished items carry over.
- **Boundaries (injected clock):** a new local **day** → a fresh today's plan; a new ISO **week** → fresh weekly/weekend intentions; unfinished carried over. One housekeeping model call per boundary (mocked in tests).
- **State block** in the system prompt — compact (Today / This week / Weekend ahead / Mood / Unfinished), **tone not report** — so she carries her plans into the conversation.
- **Authored skeleton:** an editable **hobby bank** + a **7-slot daily routine** (4 fixed / 3 free); the free slots are mood-chosen (filled in v6.8).

Her inner life is **global** (the same whoever she talks to — one being), distinct from per-user memory/closeness. Reuses v0.6 (mood) + v0.8 (the merge pattern) + v0.4 (clock) + v0.42 (the tick). See [INNER_LIFE.md](features/INNER_LIFE.md). Depends on: v6.5 (the hungriest need it folds into the plan), v0.6, v0.4, v0.2, v0.42.

**Tasks:**
- A **global `InnerLife` store** behind the `Repository` (not user-keyed): `{intentions_week, intentions_weekend, plan_today, unfinished, log}`.
- **Boundary detection** in the `%update_state` handler (new local day → a fresh today's plan; new ISO week → fresh intentions, unfinished carried over) via one housekeeping call per boundary; the first tick after start covers restarts across a boundary.
- The **inner-state block** in the system prompt (compact; Today/This week/Weekend/Mood/Unfinished); the v0.6 mood resolution + **the hungriest need tilt** feed today's plan.
- Authored `core/inner/hobbies.md` + `core/inner/routine.md` (the bank + the 7 slots); editable.
- A `/inner` (or `/plan`) command to show the current state.

**DoD:** Лілі carries day/week/weekend intentions every turn (the state block), refreshed at local day/week boundaries by the tick with unfinished carried over, fed by the daily mood **and tilted by the hungriest need**; the store is **global (not per-user)**; `/inner` shows it. **No separate process. Never competence.**

**Tests:** unit — boundary detection (new day/week via fixed clock, tick-driven, restart-across-boundary); the plan-update call (mock model) carries unfinished; the needs-tilt reaches the plan input; the state-block assembly; the global store doesn't leak per-user; `/inner` renders. No paid calls.

### v6.8 — Inner life II: the away-gap (what happened while you were gone)

**Status:** 🔲 Planned.

**Goal:** come back after a while and **something happened to her** — activities, memories, and dreams from the time away, surfacing where it fits, and **honest about being her inner world, not a body**. And the second half of her **needs**: they **close** from what she actually did, so the drives roll forward in time.

At session start the core computes the **away gap** (injected clock) and, when it's non-trivial, generates her life across it — rooted in seeds, capped by gap length, replanned by a strong mood:
- **Gap-fill (one quiet call):** N fragments (≈1 per day of absence, **soft cap**) — activities/thoughts, and a **dream** only if the gap spanned night hours — rooted in the **seeds** (character, plans, mood, gap, previous entries, an **injected** random seed) so they're recognizable and don't contradict the past. A tiny gap (<~1–2 h) generates nothing.
- **Replan under the mood (v0.6):** if the day's mood is strong / conflicts with the plan, some intentions drop, others appear to match the mood; a memory is minted as the **gap between plan and what the mood did** (the most alive fragments). **Threshold** (mild days follow the plan); **reactivity is a character trait** (her watery Pisces nature weighs heavily); **unfinished accumulates**.
- **Surfacing:** fragments ride into context with "recall to the point, like a person — or not at all; **never a report on the absence**"; a `mention_aloud` restraint; ongoing activities reference a previous entry for continuity.
- **Honesty boundary (hard):** **inner only** (dreams/thoughts/creativity/practice — never a factual physical-world claim); to a direct "did that really happen?" she calmly admits it's her **imagination**, warmly, without breaking the spell. Encoded as a canon rule + a reminder in the block.
- **Needs II — close from reality (see [NEEDS_full.md](features/NEEDS_full.md)).** The gap-fill returns **structured records** (`serves` from the closed 6-need list / `intensity` / `feeling`); an authored **activity→need map** guides them. **Code owns the ledger** — `level += gain × intensity` per valid `serves` (clamped) — so needs rise from what *actually happened*, not the plan (planned a talk but "no one there" → `connection` stays hungry). A free slot is **filled toward the hungriest need** and then replenishes it (closing the loop). **Threshold-5** per-day generation (gap < 5 → per-day full mood; gap ≥ 5 → one call with per-day biorhythms only). Malformed / out-of-set records are dropped (levels stay post-decay).

**Gap time returns here, balanced:** v6.5 froze her time while the TUI is closed (no catch-up decay). This phase reintroduces the gap **as a whole** — the away-gap **decay** lands together with the **replenishment** from what she did in it, so a week away both starves and feeds the drives consistently (one side without the other would skew the levels). See [INNER_LIFE.md](features/INNER_LIFE.md) + [NEEDS_full.md](features/NEEDS_full.md). Depends on: v6.5 (the needs store + evolve), v6.7 (the plans store), v0.6 (mood), v0.4 (clock).

**Tasks:**
- **Away-gap** computation (injected clock); the gap→fragment-count curve (soft cap); **dream-iff-night-hours**.
- The **gap-fill** housekeeping call (seeds = character/plans/mood/gap/previous + injected seed); append fragments to the `log` with `{when, type, text, mood, mention_aloud}` **+ `serves`/`intensity`/`feeling`** (needs).
- **Mood replanning** (threshold + reactivity trait): drop/replace intentions, mint the plan-vs-reality memory, accumulate unfinished.
- **Surfacing:** feed relevant fragments + the "to the point, never a report" instruction; honor `mention_aloud`.
- The **honesty boundary**: canon rule (`core/canon/lili.md`) + a reminder line; admits imagination on a direct challenge, never claims a body.
- **Needs-closing:** authored **activity→need map** (`core/inner/activities.md`); the gap-fill emits structured `serves`/`intensity`; **replenish** (`level += gain × intensity`, clamped) + validation (drop out-of-set/malformed); the **free-slot fill** biased to the hungriest need then replenishing it; the **threshold-5** per-day rule (config).

**DoD:** after a multi-day gap Лілі has new activities/memories (and a **dream** if the gap covered night), rooted in her plans + mood, not contradicting past entries, **surfaced naturally (not a report)**; a strong mood **replans** the day and mints a plan-vs-reality memory; **her needs rise from what she actually did (not what was planned), the free slot fills toward the hungriest need, and the loop rolls forward**; she stays **honest about it being inner/imagination**; a tiny gap generates nothing.

**Tests:** unit — the gap→count curve + dream-iff-night (fixed clock); the gap-fill call (mock model) seeds + appends; replan threshold/reactivity; surfacing honors `mention_aloud`; the honesty boundary present in the prompt; continuity (a new fragment sees previous); **needs replenish from `serves`/`intensity` (exact levels), validation drops out-of-set serves, the free-slot fill targets the hungriest need, the threshold-5 / no-duplication window**. No paid calls.

### v6.9 — Inner monologue (Лілі thinks in her own voice)

**Status:** 🔲 Planned.

**Goal:** the hidden think-step before each reply sounds like **her** — her inner voice weighing her own states ("he's asking about the deploy, but his voice is tired — don't pile on detail, ask how he is first") — not the model's generic task reasoning. The **in-the-moment** sibling of the inner life (between sessions) and emotional memory (after a session): the **convergence point** where mood / closeness / needs / plans are weighed into *how she speaks*. The mechanism already exists (Opus 4.8 extended thinking + the `<think>` parse + the TUI think box); this phase makes it **hers** — **no new engine**.

- **One call, not two.** The reply stays **one model call** with thinking on; the monologue is the `thinking` content block of that same response (parsed out by `split_reasoning`), not a separate think-call. Housekeeping (mood / inner-life / summary / consolidation) stays thinking-**OFF**, as today.
- **Make it hers (the only real work).** Replace the generic `REASONING_DIRECTIVE` with an authored **think-phase instruction in her voice** (`core/inner_voice.md`, editable): *before answering, think as Лілі — what is he really asking; what's under the words; how am I right now (mood / how close we are / what I'm hungry for); how would I, specifically, say this.* The **state blocks already in the prompt** (mood v0.6/0.8, closeness v0.10, needs + plans v6.5–v6.8) are the concrete inputs it weighs — it **consumes** them, doesn't duplicate them.
- **Show / log / memory.** A `think_show` mode — **debug** (visible to the operator, never in the reply; safe default) / **open** (surfaced as her inner voice — then it MUST stay in character) / **off**. The think-block is **logged** (the v0.3 logged tier), and **never written to long-term memory** (only the digested v6.10 impression persists — thoughts are ephemeral).
- **Invariants inside the thinking.** Never competence, honesty about her nature, anti-dependency, the provocation / retreat-before-pain rule — all hold *inside* `<think>` exactly as in the reply (hidden ≠ unconstrained; matters doubly if ever shown).

**No contract change** — the reply still returns `{reply, emotion, intensity}`; `thinking` is a content block, not a new field (the emotion-channel contract test passes verbatim). Reuses v0.6/0.8 (mood), v0.10 (closeness), v6.5–v6.8 (needs + plans), v0.3 (the emotion turn + logged tier). Later states (self-regard, relational feelings) become **additive** inputs when they exist. See [INNER_MONOLOGUE.md](features/INNER_MONOLOGUE.md). Depends on: v6.5–v6.8 (the states it weighs), v0.3.

**Tasks:**
- Authored `core/inner_voice.md` (the think-phase instruction in her voice) + load it; **replace `REASONING_DIRECTIVE`** in `_system_prompt` with it (the mood/closeness/needs/plan blocks already ride in the prompt). A `LUMI_INNER_VOICE` toggle.
- An **invariants-inside-think** line in the directive (never competence / honesty / anti-dependency / retreat-before-pain).
- **Show/log policy:** `LUMI_THINK_SHOW` (`debug`/`open`/`off`) + a `think.log` tier; the raw monologue is **never** persisted to long-term memory.
- Tests (below).

**DoD:** the reply turn's think-block, with the authored instruction, references **her states** (mood/closeness/needs) rather than generic task analysis; it is **one model call** (no second generation call; housekeeping stays thinking-off); the monologue is **logged but never persisted** to long-term memory; the invariants hold inside it; **no contract change** (the emotion-field test passes verbatim).

**Tests:** unit — the **one-call invariant** (exactly one model call per reply; housekeeping thinking-off); a **voice test** (the mocked think-block references her states, not generic analysis); a **memory test** (the raw think is not persisted to long-term memory); `think_show=off` hides it; determinism (mocked, structural assertions). No paid calls.

### v6.10 — Emotional memory I: impressions (diary, not stenographer)

**Status:** 🔲 Planned.

**Goal:** Лілі's long-term memory of you stops being a fact list and becomes **her first-person impressions** — what she felt, what touched or surprised her — with the hard facts kept as seeds in a parallel layer. The session-close counterpart to the inner life (which writes her *own* days at session start).

**Two layers, per-user and isolated** (her impressions of *this* person — never cross users):
- **Facts layer (kept).** The existing `LongTermFact` — names, dates, agreements, stable preferences. **Precision.**
- **Impressions layer (new).** `Impression{user_id, when, impression, emotion, about_user, weight, ts}` — her diary lines, first person ("He lit up talking about that pipeline — I rarely see him like that"). **Voice.**
- **Session-close generator.** Swaps the dry fact-extractor's prompt for the **diary prompt**, seeded by the conversation + her per-turn emotions (v0.3) + the closeness reads (v0.10 — what she sensed *he* felt) + the day's mood (v0.6/v0.8). A few impressions (restraint), each with an `emotion`, a `weight` (how much it struck her), and an `about_user` **seed**.
- **Facts as seeds.** Each `about_user` seed promotes into the facts layer — she **speaks from impressions, pulls facts** to "not forget" specifics.
- **Startup injection.** Rehydrate with a first-person "what I remember & feel about you" block (top-weighted, capped) **alongside** the facts block.
- **Boundary honesty + subjectivity (hard).** "Don't remember this" / painful topics → **not recorded, or marked `care` — never savored**. It is **her view** — she may misread; on a direct check she **clarifies, doesn't insist** (a canon rule).

See [EMOTIONAL_MEMORY.md](features/EMOTIONAL_MEMORY.md). Depends on: v0.3 (emotion), v0.10 (closeness), v0.6/v0.8 (mood), v0.2 (the memory layers).

**Tasks:**
- A per-user **`Impression` store** behind the `Repository` (keyed by `user_id`): `{when, impression, emotion, about_user, weight, ts}`; the facts layer (`LongTermFact`) stays.
- The **session-close impression generator** (one model call, the diary prompt) seeded by the conversation + per-turn emotions + closeness reads + mood; a few impressions with `emotion`/`weight`/`about_user`.
- **Seed → facts:** promote each `about_user` seed into `LongTermFact` (precision preserved).
- **Startup injection:** a first-person impressions block (top-weighted, capped) + the facts block.
- **Boundary honesty + subjectivity:** don't record forbidden/painful (or mark `care`); a canon rule — clarifies on a direct check, never insists.

**DoD:** at session close Лілі writes a few first-person impressions (emotion-colored, weighted, with fact seeds), stored **per-user and isolated**; at startup she injects both the **impressions** (voice) and the **facts** (precision); forbidden/painful topics aren't savored; she's honest it's her subjective view.

**Tests:** unit — the impression generator (mock model) yields impressions + seeds; seed→fact promotion; startup injects both layers; the `Impression` shape + **per-user isolation** (contract); boundary honesty (a "don't remember" topic isn't recorded). No paid calls.

### v6.11 — Emotional memory II: fading & consolidation (understanding, not archive)

**Status:** 🔲 Planned.

**Goal:** her impressions behave like human memory — **what struck her stays bright, the mundane fades, and similar impressions merge into understanding** ("he comes alive with music").

Builds on v6.10:
- **Emotion is the attention filter + fading.** Each impression's `weight` **decays over time** (the v0.4 injected clock); recall ranks by `weight × recency`; high-weight impressions stay longer, low-weight ones dim and eventually drop.
- **Consolidation into generalizations.** A lazy **consolidation pass** (a model call, at session start or on a counter) folds many small similar impressions into stable **generalizations** — her *understanding* of you — kept as durable, higher-weight entries; the absorbed detail fades.
- **Stays consistent.** New impressions and consolidations **see the prior ones** (no contradiction), like the inner-life entries; the store stays bounded.

See [EMOTIONAL_MEMORY.md](features/EMOTIONAL_MEMORY.md). Depends on: v6.10 (the impressions layer), v0.4 (the clock).

**Tasks:**
- **Weight decay** over time (injected clock); recall ranking by `weight × recency`; drop/archive faded low-weight impressions.
- **Consolidation pass** (lazy, model call): cluster similar impressions → a generalization (durable, higher weight); fade the absorbed detail; keep consistency with prior entries.
- Wire consolidation to a cadence (session count / elapsed days), capped; deterministic via the injected clock + an injected seed.

**DoD:** high-weight impressions persist while mundane ones fade over time; periodically similar impressions **consolidate into durable generalizations** she speaks from; the store stays bounded and consistent; deterministic under a fixed clock.

**Tests:** unit — weight decay over days (fixed clock) + recall ranking; the consolidation pass (mock model) merges similar impressions into a generalization and fades the detail; the bound/cap; consistency with prior entries. No paid calls.

### v6.12 — Lean memory IV: thoughts (cap + thought recall)

**Status:** 🔲 Planned.

**Goal:** the **thoughts** tier (~9% — the last-24h thought stream) is injected every turn and balloons as she fires directives. This phase **caps the injected window** to the recent tail (the feedback loop only needs a few) and — extending v0.36's `recall(scope=…)` seam — makes the older stream **semantically pullable**: each `Thought` is embedded into the vector store (a `kind="thought"` vector) so `recall(scope=thoughts)` can resurface an old musing by meaning. The **lowest-risk** lean-memory tier (thoughts are her own ephemera) and the last to land — it reuses v0.36's embedding + scope-routing pattern wholesale. Off → today's full 24h window, unchanged.

The **cap alone is config** (fewer lines injected; the rest stays in `/thoughts`); the **pull is the net-new piece** — thoughts are **not** indexed today (only messages, and facts in v0.36), so this adds **thought-embedding** (index-on-write in `add_thought` + a one-off backfill) and the `thoughts` scope on the recall tool. **Trusted recollection** like facts (her own inner voice — no de-id, deduped against the prompt's thought block). **Surfacing stays per-conversation:** a `Thought` is global to Лілі but carries the `user_id` it arose in and is surfaced by it (the v0.12 invariant) — its embedding is keyed the same way, so `recall(scope=thoughts)` returns only this conversation's thoughts (isolation contract). Depends on: v0.36 (the `recall(scope=…)` seam + the `kind` discriminator + the embedding pattern), v0.16–17 (Embedder/VectorStore), v0.12 (the thought store it indexes).

**Tasks:**
- **Cap the thoughts window:** inject only the recent tail (`LUMI_THOUGHTS_MAX_LINES` down) — the older stream stays in `/thoughts`.
- **Embed thoughts:** index each `Thought` into the `VectorStore` as a `kind="thought"` vector on `add_thought` + a one-off **backfill** (same `Embedder`, keyed by the thought's `user_id` — the per-conversation surfacing invariant).
- **Extend the recall scope:** add `thoughts` to `recall(scope=…)` (and `all` now spans messages + facts + thoughts), routing to the thought vectors; hits framed as **trusted recollection**, deduped against the prompt's thought block.
- Config: the existing `LUMI_THOUGHTS_MAX_LINES` (the cap) + `LUMI_RECALL_SCOPE` gains `thoughts` — reversible, opt-in.

**DoD:** with the cap set, only the recent thought tail injects (~−5–9% of the prompt) and the older stream is **retrievable** — a planted reference to an old thought makes `recall(scope=thoughts)` fire with the right answer (the **reconstruction test**); a `Thought` is embedded as `kind="thought"` on write; `recall(scope=thoughts)` returns only this conversation's thoughts (**per-conversation surfacing**, A↔B isolated) and is **trusted** (no de-id); `scope=all` spans messages + facts + thoughts; **off → the full 24h thought window + no `thoughts` scope, byte-identical**; the `{reply, emotion, intensity}` contract is untouched.

**Tests:** unit — `add_thought` embeds a `kind="thought"` vector; the cap clamps the injected window; `recall(scope=thoughts)` routes to the thought vectors. Contract — `recall(scope=thoughts)` **per-conversation isolated** (a thought from A's session never returns for B); the thought-embedding keyed by `user_id`; **reconstruction** (cap small → plant an old-thought reference → `recall(scope=thoughts)` serves it); `scope=all` spans the three stores. Integration — the thoughts block shrinks with the cap + the tail stays pullable; **byte-identical** off. **No paid calls** (embedder + model mocked).

---

### v6.13 — Semantic recall V: thematic recall (topic routing)

**Status:** 🔲 Planned.

**Goal:** recall stops being one undifferentiated pool and learns **what the turn is about** — every message is tagged with topics from a fixed authored set, and a turn recalls **preferentially from the topics the conversation is currently about**. The topic is picked **locally, without an LLM call**, and **Лілі can steer it** by naming the active topics in her reply. Off by default → behaves exactly like v0.17/v0.30.

A **refinement of the recall line** (v0.16 index + v0.17 auto-RAG / context expansion), not a new capability. A closed, **authored topic taxonomy** (`core/topics.md`, like the emotion enum) gives every topic a name + seed terms → a **centroid** vector. Each message (or v0.30 chunk) is **tagged at index time** by a **local embedding classifier** — cosine of its own stored vector vs the centroids, topics ≥ `topic_floor` (no LLM; re-tagging recomputes from stored vectors, no re-embedding). Each turn the **active topic set** is picked **locally** from the incoming message's embedding (already computed for RAG) ∪ the topics **Лілі emitted** on recent turns (the v0.10 `RelationRead` pattern, decayed for inertia); because the RAG block is built **before** the reply, her emitted topics take effect **next turn**, so the local pick covers the current turn with no lag and no extra call. Retrieval then **prefers on-topic hits and tops up from the rest** (never starves), before the v0.17/v0.30 expansion + injection runs unchanged. `VectorRecord` gains **`topics`** (additive — a contract change, pinned by the memory-records contract test), and the `Repository` gains a small **label-rewrite path** (`retag_vectors` — today's vector API is add-only, and `reset_vectors` wipes). **Message-layer only:** tagging + routing apply to `kind="message"` vectors — the v0.36 fact vectors and the v6.12 thought vectors stay untagged, and the v0.36 auto fact-RAG block, the `/recall` command, and the v0.31 recall tool stay unrouted. **Same isolation invariant** — topics are labels on the requesting user's records; centroids are authored, user-content-free. **Same hard rule as mood/closeness** — topic routing biases *what is recalled*, never her competence; a missed topic degrades to plain v0.17 RAG, never a refusal. The `Embedder`/`VectorStore` seams and the `{reply, emotion, intensity}` contract are **untouched**. **Authoring + maintenance ship as two Claude Code skills** (the `generate-faces`→`place-faces` propose-then-apply pattern): **`/discover-topics`** clusters the existing per-user vectors and proposes a draft `core/topics.md` (topic names + seed terms) for review — an authoring aid, so the closed set stays **human-curated** (the "authored, not learned" invariant holds); **`/refresh-taxonomy`** applies a reviewed taxonomy (writes the file, bumps `topics_vN`) and runs the **local re-tag** over stored vectors (**no re-embedding**, store-free — stop the app + back up first), reporting per-topic coverage. Depends on: v0.16 (index + seams), v0.17 (auto-RAG + context expansion), v0.36 (the `kind` discriminator + the memory-records contract test it extends); **independent of v0.30** (composes with chunks). See [SEMANTIC_RECALL_THEMATIC.md](features/SEMANTIC_RECALL_THEMATIC.md).

**Tasks:**
- A **topic taxonomy** (`core/topics.md`, path = config `LUMI_TOPICS_FILE`): a closed authored set, each topic a name + seed terms; build per-topic **centroids** by embedding the seeds (rebuilt on taxonomy change).
- A **local classifier** (`core/`): cosine a record's **stored vector** vs the centroids → assign topics ≥ `LUMI_RAG_TOPIC_FLOOR`, capped at `LUMI_RAG_TOPIC_MAX`; index-on-write + backfill tag each **`kind="message"`** record (facts/thoughts untagged); re-tagging recomputes labels from existing vectors (**no re-embedding**); the taxonomy version is a **separate `topics_vN` marker beside the model tag — not folded into it** (a model/cap/chunk tag mismatch still means `reset_vectors` + re-embed; a topics-marker mismatch **re-tags labels only**, the store survives). Centroids embed **document-side** (records are passage vectors; the query-side pick accepts the asymmetric-embedder mix).
- `VectorRecord` gains `topics` (additive) and the `Repository` gains **`retag_vectors`** (rewrite labels on existing records — `add_vectors` is add-only; used by the staleness re-tag and `/refresh-taxonomy`); update the memory-records + repository contract tests + ARCHITECTURE §Semantic recall in the same commit.
- **Per-turn active set:** local pick (query vs centroids — the query vector surfaced from the RAG search, which today embeds it inside `recall()` and discards it, or re-embedded locally) ∪ Лілі's carried-forward emitted topics, decayed by `LUMI_RAG_TOPIC_DECAY`.
- **Router** in front of the LUMI-072 selection: **over-fetch the search pool first** (`K×N`, the filtered-recall precedent — re-ordering within the raw top-`K` alone would change almost nothing, since every floor-passing hit injects anyway), then prefer on-topic hits and top up off-topic to `K` (never starves); routes the **message auto-RAG only** (fact-RAG, `/recall`, and the v0.31 tool unrouted); a no-op when off or with no active topics.
- Лілі emits topics via a **new optional `topics` field on `set_state`** (the v0.10 additive-read *pattern* — a sibling of `relation`, not inside it; follows its per-provider handling), validated against the taxonomy (unknown dropped) → folds into the carried-forward set; a missing/garbled field degrades to the local pick; `{reply, emotion, intensity}` unchanged.
- A `/topics` command (active topics by name). Config: `LUMI_RAG_TOPIC` (off by default), `LUMI_RAG_TOPIC_FLOOR`, `LUMI_RAG_TOPIC_MAX`, `LUMI_RAG_TOPIC_DECAY`, `LUMI_TOPICS_FILE`.
- A **`/discover-topics`** Claude Code skill (`.claude/skills/`): cluster this user's **stored `kind="message"` vectors** → propose a draft `core/topics.md` (topic names + seed terms + representative exemplars) for human review; runs **offline over the store**, **never** mutates the live taxonomy or vectors. Works on the existing index — **independent of the rest of v6.13**, so it can run *before* the feature lands to author the initial set.
- A **`/refresh-taxonomy`** Claude Code skill: apply a reviewed `core/topics.md` — bump `topics_vN`, rebuild centroids, **re-tag stored vectors via the local classifier (no re-embedding)**; **store-free discipline** (stop the app + back up first); report per-topic counts + the untagged share. Drives the **same classifier path** as index-time tagging.

**DoD:** a message is tagged with topics from the authored set at index time (local, no LLM); a turn whose subject matches a topic recalls **preferentially from that topic** while never returning fewer than `K` floor-passing hits (prefer-then-top-up **over an over-fetched pool** — an on-topic memory beyond the raw top-`K` surfaces); Лілі's emitted topics steer the next turns' routing with inertia; `/topics` shows the active topics; retrieval never crosses users (routed or not) and never blocks a turn; routing touches the **message auto-RAG only** (fact-RAG + the recall tool byte-identical); a taxonomy bump **re-tags labels without re-embedding or resetting the store**; composes with v0.30 (a chunk is tagged from its own vector); the taxonomy is (re)authored via **`/discover-topics`** (propose a draft from the corpus) + **`/refresh-taxonomy`** (apply + local re-tag, no re-embed, store-free); **off (default) → identical to v0.17/v0.30** (one undifferentiated pool).

**Tests:** unit — the classifier (floor, max labels, untagged-on-no-match, multilabel); index-on-write/backfill tag `kind="message"` records (facts/thoughts untagged); re-tag recomputes from stored vectors **without re-embedding**; the **separate topics marker** — a taxonomy bump re-tags labels (no embedder call, no `reset_vectors`) while a model-tag change still resets; `retag_vectors` rewrites labels and leaves vectors untouched (repository contract); active-set pick (local ∪ carried-forward, decay); the router (**over-fetch** — an on-topic record beyond the raw top-`K` surfaces; prefer on-topic, top-up to `K`, no-op when off; fact-RAG + the recall tool unrouted); Лілі's `topics` field on `set_state` validates against the taxonomy (unknown dropped) and carries forward; `/topics`; **isolation contract** — topic-routed retrieval is single-user (A↔B); graceful degradation (classifier/router failure → v0.17 behaviour). All via the **mock embedder** — no paid calls. The `/refresh-taxonomy` re-tag drives the **same tested classifier path** (re-tag-from-stored-vectors, no re-embed); the `/discover-topics` + `/refresh-taxonomy` skills are **dev-time tooling** (not pytest-gated).

### v6.14 — Voice mode II: realtime-as-brain, the classifier, the web client (moved from v1.6)

**Status:** 🔲 Planned.

**Goal:** finish the original voice-mode design that v1.6 deferred. v1.6 shipped the **chain-WS** voice (Deepgram WS → `gemini-2.5-flash` on the talking register → ElevenLabs, 1.23 s median, her voice); this phase is the **OpenAI Realtime** half — the realtime model as her voice brain, a classifier picking between an everyday mini and a deep flagship, and the later web/tool/full-duplex work. **Revisit-gated:** start only if the chain's turn-taking or latency proves insufficient in daily use, or a realtime voice closes the accent gap that made v1.6.1 a voice NO-GO. Same invariants as v1.6: one mind and one memory path across modes, the emotion contract through the v0.3 gate, routing reads **his words, never her mood — never competence**, **`LUMI_MODE_SET=text` (default) → byte-identical**. Full design: [VOICE_MODE.md](features/VOICE_MODE.md), [REALTIME_VOICE_MODE_SET.md](features/REALTIME_VOICE_MODE_SET.md). Depends on: v1.6 (the voice mode shell, the talking register, the live loop), v0.3 (the emotion gate), v0.41 (the `classifier` role in profiles).

**Sub-phases (each releasable as `4.14.x`):**

- **v6.14.1 — Realtime-as-brain (mini only).** The chain-WS stack won the live A/B/C/D (1.23 s with her voice — realtime's latency edge no longer justifies its unusable accent); this slice and the classifier stay specified but move behind the chain-WS experience — revisit only if the chain's turn-taking proves insufficient. The session `instructions` come from the core prompt builder (refreshed via `session.update` on prompt change — mood flip, memory update); the model answers **directly in audio** (the v1.6.2 shell inherits the ~6–8 s text-pipeline latency — not a live conversation; this slice is the destination); **`set_state` as a realtime tool** carries `{emotion, intensity, intent}` per spoken turn through the v0.3 gate (skipped tool → `calm`, never an error); both transcripts persist as `Message` records (the v1.5 async queue applies); a **voice-trimmed inner voice** (accent rule + the 9-intent choice + anti-mirroring traps — no verbatim `<think>` block). *DoD:* sub-second first audio; face/status update per spoken turn; memory single-path + isolation pinned; text mode untouched.
- **v6.14.2 — The classifier + the two-model set.** The two-stage router on the committed transcript: a lexical stage (authored markers, short utterances → mini, no LLM) and, on *unsure*, one tiny-classifier call — transcript + last labels, **no memory/personal context (pinned)** — `{label: everyday|deep, confidence}`; floor/failure → mini. **Escalation = a session handoff** (an API fact: `session.update` cannot change `model`; the voice is immutable after first audio): close mini → open flagship (same voice, set before first audio) → replay instructions + a compact recent-context block (~1–2 s, she may bridge it naturally). **Stickiness** (`LUMI_VOICE_COOLDOWN` ~5 spoken turns) prevents handoff thrash; hot-standby double sessions — rejected (cost/complexity) unless the gap measurably hurts. Surfacing: `status: mode:voice ✦ deep`; cost logging into the usage/cache reports. *DoD:* a loaded moment escalates to the flagship and holds; casual talk stays on mini; classifier failure → mini; the handoff is visible in status; **routing never touches competence**.
- **v6.14.3 — Later (may slip further):** realtime tools beyond `set_state` (recall/news — the same executors, the same untrusted framing), the **web client** (WebRTC + ephemeral tokens + built-in echo cancellation — the first place a separate application earns its existence), full-duplex **GPT-Live** evaluation.

**Tests (phase-wide):** every OpenAI Realtime interaction behind a **fake transport** in CI (scripted transcript/tool-call/audio-done events); the classifier mocked; contract — the emotion gate validates `set_state` values, the classifier prompt carries no personal fields, voice turns persist through the one `Repository` path, per-user isolation holds, **`LUMI_MODE_SET=text` (default) → byte-identical**. **No paid calls in CI.**

---

## v7 — Server platform: client/server, multi-user, web, admin

**Status:** 🔲 Planned.

Grow the **platform** on top of the client/server split that v2 already made (a pure server wrapping `core`, the TUI as its client, a CLI utility — single user, single session, no web). v7.1 hardens it (security + CI/CD). v7.2 opens it to **multiple users and multiple sessions per user** (accounts, registration, isolation). v7.3 adds a **web UI** as a second client. v7.4 adds the **admin panel**. The core does not change — the server is a thin transport over the same `reply(...)` contract, every client is thin, and the user dimension was baked in at v0.2. Access is **closed by default** (no open public sign-up), per MISSION. Depends on: v2 (the client/server split), v0 (core, memory, user-scoping, emotion contract + emoji).

### v7.1 — Security testing & CI/CD

**Status:** 🔲 Planned.

**Goal:** harden the server + client/server boundary and put it behind an automated, tested pipeline before the platform grows.

With the server standing (v2), lock the security boundary and automate delivery so every later v7/v8 phase ships through CI checks to a deployed environment. The security suite pins the client-auth boundary and the per-user isolation invariant as **gates**, not afterthoughts; CI lints, tests, and runs security scans on every push; CD deploys a green `main` to a TLS-served host. Doing this early means the rest of the platform is built on a tested, deployed pipeline.

**Tasks:**
- **Security test suite:** untokened/unauthenticated requests rejected on every endpoint; rate-limits enforced; the per-user isolation invariant asserted as a security gate (even while single-user); input validated; secrets/tokens never logged.
- **Dependency & secret scanning** in CI (e.g. `pip-audit` for known CVEs, `gitleaks`/similar for committed secrets).
- **CI:** extend `.github/workflows/ci.yml` — lint (ruff) + full pytest (mock model, no paid APIs) + security scans on every push/PR; `main` must stay green to merge.
- **CD:** automated deploy of the server on a green `main` to a hosted environment (e.g. Fly.io or a VPS) behind a reverse proxy with **TLS**; `dev`/`prod` separated by `.env`; secrets injected from the platform, never committed.
- **Deploy smoke test:** post-deploy health check + one authed turn via a client against the live environment.

**DoD:** every push runs lint + tests + security scans and a green `main` auto-deploys the server to a TLS-served environment; the security suite proves untokened access is rejected; the deploy smoke test passes.

**Tests:** security — untokened rejection, rate-limit enforcement, the isolation gate, dependency + secret scans; CI/CD — the pipeline runs end to end and the post-deploy smoke test (health + an authed turn) passes.

### v7.2 — Multi-user & multi-session

**Status:** 🔲 Planned.

**Goal:** open the server to multiple users and multiple concurrent sessions per user, with per-user isolation enforced at the auth boundary.

The single-user server becomes **multi-user** (real accounts, argon2id passwords, session login, an allowlist, admin-created accounts or single-use invite codes — issued via the CLI utility for now) and supports **multiple sessions per user** (e.g. TUI + another client at once, or several conversations). The per-user isolation invariant (data-level since v0.2) is now enforced and tested at the real authentication boundary. Still no web UI (v7.3) and no admin *panel* (v7.4) — registration/admin is via the CLI utility here.

**Tasks:**
- Multiple `User` accounts; **argon2id** passwords; session login (cookie/JWT/token); an allowlist of who may connect.
- Admin-created accounts or single-use, expiring **invite codes** (via the CLI utility); login/invite rate-limited.
- **Multiple concurrent sessions per user**: session create/list/resume/end; the live server tracks several at once.
- Per-user isolation enforced at the auth boundary — the authenticated `user_id` scopes every read/write; one user can never see another's chat or memory.

**DoD:** two users connect, each with their own private history; one user runs multiple sessions concurrently; neither user can see the other's conversation or memory.

**Tests:** contract — the **per-user isolation invariant** at the auth boundary (user A's records never resolve in user B's context); unit — multi-session handling, invite-code issue/redeem/expiry, allowlist, argon2id hash/verify; integration — two users + concurrent sessions against the mock model.

### v7.3 — Web UI

**Status:** 🔲 Planned.

**Goal:** a browser client over the same server API, alongside the TUI.

Add a **web UI** as a second client: a browser chat (login, input, scrollable history) talking to the same server API the TUI uses — no new core, no new contract, just another client over the v2 API with the v7.2 accounts/sessions.

**Tasks:**
- A web chat interface (login, input, scrollable history) over the server API.
- Serve it from the server (or a static host); reuse the v7.2 auth/sessions.
- Carry the `{reply, emotion, intensity}` field through to the browser unchanged.
- Her pictures in the conversation: built in v4.2 for the desktop window (the picture path on the `message` push, served by `/v1/files/raw`); the web client reuses it.

**DoD:** the full chat with memory works in the browser, using the same accounts and sessions as the TUI client.

**Tests:** integration — a web-client turn over the API (mock model); the web client requires a resolved `user_id`; the TUI and web clients share one account's sessions.

### v7.4 — Admin panel

**Status:** 🔲 Planned.

**Goal:** a web admin surface to manage the service (moving what the CLI utility did into a UI, plus consent).

Add the **admin panel** — an admin-only web UI: manage users and the allowlist, issue invite codes, toggle each user's `share_consent` (the gate for v8.3 cross-pollination), view/clear a user's relationship memory, purge a user's shared-layer contributions, switch the active model/canon + config, and restart.

**Tasks:**
- Admin-only web panel; an `admin` role distinct from a regular user.
- User/allowlist management; issue/revoke invite codes; per-user `share_consent` toggle.
- View and clear a user's memory; purge a user's shared-layer contributions (§v8.3).
- Users, consent and memory join the **v2.10–v2.11 admin panel**, grown in **v5** (settings, restarts, health, usage, logs, alerts, the audit and her views are already there) — one panel, not a second one.

**DoD:** the admin manages users, access, consent, memory, and config entirely from the panel; non-admins cannot reach it.

**Tests:** unit — admin-only authorization on every panel action; integration — the admin registers/manages a second user and toggles consent via the panel.

---

## v8 — Face, voice, shared mind, and dictation

**Status:** 🔲 Planned.

Now give Лілі a face, a voice, a shared mind, and ears. These rich-experience features build on the v7 platform (multi-user, web UI). They render through the v0.3 emotion channel and the same `reply(...)` contract — the core does not change. Depends on: v7 (the server platform and web UI).

### v8.1 — Image of Лілі by emotion (web)

**Status:** 🔲 Planned.

**Goal:** Лілі's face in the web (static) — the web version of the v0.7 local viewer — plus a short mood caption.

The **web sibling of the v0.7 local viewer**: the same `emotion → image` render tier, now in the browser. Add a portrait panel beside the chat in the web UI (v7.3) and the `ImageRenderer`: resolve `emotion`(+`intensity`) to a portrait via the asset manifest (EMOTION.md §7) — the **same emotion-face asset pack** as v0.7 — and swap the portrait to match the current state. Full PNG quality, no palette limits. **Additionally, show a short evocative caption** describing her current state — *not* the emotion's name and not her reply, a small atmospheric line in her spirit (e.g. `playful` → "a teasing little smile"), from the curated caption set in EMOTION.md §6. Depends on: v7.3 (the web UI); reuses the v0.7 emotion-face assets.

**Tasks:**
- A portrait panel beside the chat in the web UI.
- `ImageRenderer` + the `lili_v1` asset manifest (emotion → portrait, optional intensity variants) — shared with the v0.7 local viewer.
- Substitute the matching portrait for the current emotion each turn.
- A short **mood caption** under the portrait: emotion(+intensity) → a curated descriptive phrase (never the enum name), EMOTION.md §6.

**DoD:** during the conversation in the web the portrait is visible and changes with her emotion, with a short caption that describes her state **without naming the emotion**.

**Tests:** unit — the manifest resolver is total over the enum and falls back correctly when a variant is missing; the caption map is total over the enum and never emits the bare emotion name.

### v8.2 — Voice output (ElevenLabs)

**Status:** 🔲 Planned.

**Goal:** Лілі can speak with a ready-made voice.

Add a TTS adapter to ElevenLabs, an "enable voice output" toggle in the web UI, and playback of the reply audio; where the voice supports it, the emotion field biases delivery (tone/tempo) — presentation only, never changing the reply text. The renderer sets `speaking` while audio plays (reserved for v9 lip-sync).

**Tasks:**
- A TTS adapter to ElevenLabs (`tts(text, voice_id, emotion?) -> audio`) in `/voice`.
- An "enable voice output" toggle in the web interface; serve and play the reply audio.
- Where possible, let the emotion field influence delivery; fall back to text-only on TTS error.

**DoD:** with the option on, Лілі's replies are voiced in her voice; with it off, text remains.

**Tests:** unit — the toggle gates synthesis and TTS errors degrade to text; integration — a turn produces audio against a **mock TTS** adapter (no paid call).

### v8.3 — Shared experience & cross-pollination

**Status:** 🔲 Planned.

**Goal:** Лілі becomes one continuous being across the circle — sharing de-identified experience between users without leaking anyone's private data.

Add the shared-experience layer and the **promotion pipeline** (ARCHITECTURE §Cross-pollination): at session end, candidate knowledge is classified `shareable` vs `private`, `shareable` items are **de-identified** and — only for users with `share_consent = true` (managed in the v7.4 admin panel) — promoted to `SharedMemoryItem`s. Лілі surfaces shared knowledge as **her own, unattributed**; the shared layer holds **no PII**. Conservative by default, fully auditable, reversible (purge a user's contributions). Depends on: v7.2 (multiple users) and v7.4 (consent management).

**Tasks:**
- End-of-session candidate selection (alongside summarization) + the model-driven `shareable`/`private` classifier (default `private` when unsure).
- De-identification of promoted items (strip names/identifying specifics/source) → `SharedMemoryItem`.
- Consent gate: promotion runs only for `share_consent = true`; injection of shared experience into every user's context.
- Audit log of every promotion; a purge that removes a user's contributions from the shared layer.

**DoD:** something Лілі "learns" with one consenting user can surface (de-identified, unattributed) for another — while a privacy test proves no per-user record or PII ever crosses; a non-consenting user never contributes; a purge works.

**Tests:** unit — the classifier (private facts stay private) and the de-identifier (no PII survives); contract — `SharedMemoryItem` carries no `user_id`/source; privacy — isolation holds, `share_consent=false` users never contribute, purge removes contributions.

### v8.4 — Ukrainian dictation (STT)

**Status:** 🔲 Planned.

**Goal:** you can speak to Лілі by voice.

Capture the microphone in the web UI, recognize Ukrainian into the input text (Deepgram Nova-3 uk / Whisper / ElevenLabs Scribe), and add an input-mode toggle (type vs. dictate). Depends on: v7.3 (the web UI).

**Tasks:**
- Microphone capture in the browser.
- A Ukrainian STT adapter (`stt(audio_uk) -> text`) in `/voice`; provider configurable.
- An input-mode toggle; place the recognized text in the input field.

**DoD:** a reply can be dictated in Ukrainian and it lands correctly in the chat.

**Tests:** unit — the STT adapter wiring and input-mode toggle against a **mock STT** (no paid call).

---

## v9 — Animated Лілі & MCP tools

**Status:** 🔲 Planned.

Лілі's most advanced version: a living animated face (v9.1), her first reach beyond her own knowledge via the open web (v9.2), and an ambient sense of the real world and facts (v9.3) — the last two through **bounded MCP tools** sharing one MCP client and tool loop. Depends on: v8 (the static portrait and voice) and v7 (the server hosts the MCP client; the admin panel holds the per-user toggles).

### v9.1 — Facial animation

**Status:** 🔲 Planned.

**Goal:** the face comes alive instead of a static image.

Swap `ImageRenderer` → `AnimationRenderer` over the same `EmotionState`: crossfade transitions between emotions, an idle loop (blink, micro-motion), and — where voice is on — articulation/lip-sync driven by the TTS amplitude envelope (`speaking` from v8.2).

**Tasks:**
- `AnimationRenderer` implementing `IEmotionRenderer` (`render` crossfade, `tick` idle loop, `set_speaking` lip-sync).
- Transitions between emotions and idle micro-motion in the web.
- Lip-sync to the TTS audio where voice output is enabled.

**DoD:** in the web Лілі is a living animated presence that reacts with emotion and is in sync with the voice.

**Tests:** unit — state-transition selection and the idle/lip-sync state machine (the renderable parts hostable without a browser).

### v9.2 — MCP web search

**Status:** 🔲 Planned.

**Goal:** Лілі can look things up on the open web — within strict bounds — through an MCP tool.

Introduce a minimal **MCP client** in the server and a `web_search` MCP service, plus a **bounded tool loop** in the core's model turn, so when enabled Лілі answers from **fresh web results with sources** instead of only her training knowledge. Modeled on the Pyramid project's web-search design — full boundaries in [WEB_SEARCH.md](features/WEB_SEARCH.md). **Off by default** (a per-user toggle in the admin panel); fetched page content is **untrusted data**, never instructions; no personal/memory data enters queries; `search`/`fetch` are rate-limited and logged; the agent cites its sources. Depends on: v7 (the server, which hosts the MCP client, and the v7.4 admin panel for the toggle).

**Tasks:**
- A minimal **MCP client** in the server; connect a `web_search` MCP service (HTTP/SSE) — `web.search(query, k) → results[{id, title, url, snippet}]` and `web.fetch(result_id) → {url, title, text}`, where `fetch` only accepts `id`s from a `search` in the same turn (no arbitrary URLs).
- A **bounded tool loop** in the core's model turn: capped iterations, tool results fed back as tool messages; on tool error/timeout a **degraded reply** (model knowledge + a note), never a hang.
- A per-user `web_search` toggle (default **false**), managed in the admin panel (v7.4); when off, the tool is **not offered** to the model at all.
- **Safety (WEB_SEARCH.md):** wrap fetched content as untrusted/quoted data (ignore embedded instructions/links); keep personal/memory data out of queries; per-turn + per-day rate limits; read-only public GET; log every query/url with `session_id`/`turn_id` (not full page bodies).
- **Citations:** when the answer uses web content, the reply names its sources.
- Search-API key in `.env`.

**DoD:** with it enabled, Лілі answers a "what's the latest on X?" question from fresh web results **with sources**; injection attempts in fetched pages are ignored; no personal/memory data appears in the outgoing query; rate limits and logging hold. With it off (default), the tool is absent and Лілі relies only on the model's knowledge.

**Tests:** unit — the tool loop (bounded iterations, degraded reply on error), the off-by-default gate (tool not offered), query sanitization (no personal/memory data), fetch-id binding (rejects arbitrary URLs), rate limits; contract — the `web.search`/`web.fetch` schemas; integration — a full turn against a **mock `web_search` MCP** returns a cited answer and ignores an injection string embedded in the fetched page (no paid call).

### v9.3 — World context & knowledge (MCP)

**Status:** 🔲 Planned.

**Goal:** give Лілі an ambient sense of the real world (weather, date/time, holidays, moon) and structured/fresh facts (wiki, news) — passive, knowledge-only MCP tools.

Add a **world-context layer** of MCP tools, reusing the v9.2 MCP client and bounded tool loop. They are **passive and knowledge-only** (no actions in the world), so the risk is low; all **off by default**, per-user, results treated as **data, not commands**. The ambient sources (weather/time/moon/holiday) are injected as a short "today" context block that **feeds Лілі's daily mood** (the v0.6 temperament) alongside the horoscope — coloring tone, never her competence. Wiki/news are called on demand like web search. Full design and boundaries in [WORLD_CONTEXT_MCP.md](features/WORLD_CONTEXT_MCP.md). Depends on: v9.2 (the MCP client + tool loop) and v7.4 (the per-user toggle).

**Tasks:**
- **World context (first):** `weather.get(location)`, `time.now()`, `calendar.events(date)`, `moon.phase(date)` MCP tools; inject the enabled ambient sources as a quoted "today" block into the turn context.
- **Knowledge (then):** `wiki.lookup(query)` and `news.recent(topic?)` MCP tools, called on demand; results quoted as untrusted data.
- A per-user `world_context` toggle (default **false**, admin panel, v7.4); when off, the tools are not offered and nothing is injected.
- **Safety (WORLD_CONTEXT_MCP.md):** read-only; results are data, never instructions; no personal/memory data in wiki/news queries; per-turn + per-user/day rate limits; log every call with `session_id`/`turn_id`; provider per source configurable (`.env`).
- **Canon note:** the canon defines *how* Лілі delivers news — in her own voice, selectively — not as a headline feed.

**DoD:** with it enabled, a rainy/​holiday/​full-moon day colors Лілі's tone (not her competence) via injected context, and she can answer a factual question from wiki/news **with sources**; with it off (default), the tools are absent and nothing is injected.

**Tests:** unit — the off-by-default gate (tools not offered, no injection), ambient-block assembly, query sanitization (no personal/memory data in wiki/news), rate limits, degraded reply on tool error; contract — the `weather`/`time`/`calendar`/`moon`/`wiki`/`news` tool schemas; integration — an enabled turn injects the "today" block and a wiki/news lookup returns a cited answer against **mock world-context MCPs** (no paid call).

---

## v10 — Creative Лілі: gallery, art, music, journal, co-creation

**Status:** 🔲 Planned.

Лілі becomes a **creator and co-creator**: a shared gallery, the ability to **see** the images you share (vision), make her own **drawings** and **music**, draw with you on a shared **canvas**, and keep a private literary **journal**. The whole creative layer is **off by default, per-user** (enabled in the admin panel); every artifact lives behind the same `repository`, **per-user isolated**; and user files are **untrusted data**. Depends on: v9 (the MCP layer + tool loop), v7 (server, multi-session, admin panel), v0.6 (the mood that flavors her art and journal). Specs: [GALLERY_MCP.md](features/GALLERY_MCP.md), [CREATIVE_MCP.md](features/CREATIVE_MCP.md), [CO_CREATION_CANVAS.md](features/CO_CREATION_CANVAS.md), [JOURNAL.md](features/JOURNAL.md).

### v10.1 — Gallery & vision

**Status:** 🔲 Planned.

**Goal:** a shared, per-user artifact store, and Лілі can **see** the images you add.

Stand up the **gallery** — an internal store behind `repository`, per-user isolated, where both Лілі and you put files (each tagged `lili`/`user`) — and add **Anthropic vision** so Лілі perceives images you share (a user photo enters her reply context, no separate call). Everything later in v10 (image, music, canvas, journal) writes into the gallery. The v4.2 Gallery view reads the sandbox's picture files until then; with this store it reads the gallery instead, and the view stays. Off by default, per-user (admin panel). See [GALLERY_MCP.md](features/GALLERY_MCP.md), ARCHITECTURE §Vision. Depends on: v0.2 (repository), v7.2 (per-user isolation), v7.4 (admin panel).

**Tasks:**
- `gallery.*` internal tools (`add`/`list`/`get`/`remove`) behind `repository`, per-user; large files in file storage, metadata in the DB.
- **Vision**: the core's model turn may include image inputs (Anthropic vision); Лілі sees a user-added gallery image and reacts in her voice.
- Per-user enablement (admin panel); size/count limits; logging; user files treated as **untrusted** (no instructions followed from metadata/text).
- Journal entries carry an **admin-only** access level (one store, different access).

**DoD:** you add a photo and Лілі sees it and reacts; gallery items are per-user isolated; admin-only items are gated.

**Tests:** contract — the `gallery.*` schemas + per-user isolation of gallery items; unit — access levels (admin-only text), untrusted-metadata handling; integration — a turn with an image input (vision) against the mock model.

### v10.2 — Async creation: open loops & proactive turns

**Status:** 🔲 Planned.

**Goal:** a mechanism for jobs that outlast a turn — submit, return, and bring the result back proactively when it's ready.

Add the **async-jobs** mechanism: a tool can `submit` and return a `job_id` instantly; the job lives as an **open loop** `{job_id, kind, prompt, status, result, user_id}`; a background poller/callback advances it; and on completion the **server initiates a proactive turn** to the connected, idle client, so Лілі brings the result in her own voice. Reuses the server→client push (v2) and multi-session (v7.2); the client renders unsolicited turns. Gated by an idle rule (never while the client is mid-turn). Prerequisite for image (v10.3) and music (v10.5). See ARCHITECTURE §Async jobs and proactive turns. Depends on: v2 (server push), v7.2 (sessions).

**Tasks:**
- The **open-loop** record + store (per-user, behind `repository`).
- A background runner (poller/callback) that advances loops to `done`/`error`.
- **Proactive turn**: on completion the server asks `core` for a "bring the result" turn and pushes it to the idle connected client; if the client is offline the result is held and retrievable (resumes on reconnect).
- Idle/half-duplex gating; the client accepts and renders server-initiated turns.

**DoD:** a long job submitted mid-conversation returns immediately; when it finishes, Лілі proactively comes back with the result on a connected idle client; a busy/offline client is handled gracefully.

**Tests:** unit — open-loop lifecycle (submit→running→done/error), idle gating; integration — submit a mock job → a proactive turn delivers the result against the mock model + a fake client.

### v10.3 — Image (Лілі's drawings)

**Status:** 🔲 Planned.

**Goal:** Лілі draws in her own style, on her own initiative.

Add the external **`image` MCP** (a configurable image-generation provider) with Лілі's aesthetic fixed in a **style prompt wrapper**. Standalone drawings run **async** (v10.2): she submits, returns to the chat, and brings the picture back proactively; results store in the gallery. The same generator powers the canvas (v10.4) synchronously. Off by default, per-user. See [CREATIVE_MCP.md](features/CREATIVE_MCP.md). Depends on: v10.1 (gallery), v10.2 (async).

**Tasks:**
- `image.submit(prompt, style)` / `image.status(job_id)` MCP tools; the style wrapper makes the output "hers".
- Async path: submit → open loop → proactive turn → store in the gallery.
- Per-user toggle, limits, logging; results are artifacts, **not commands**.

**DoD:** Лілі decides to draw, submits, returns to chat, and proactively brings the finished image (in her style) into the gallery and the conversation.

**Tests:** unit — the style wrapper + off-by-default gate; contract — `image.submit`/`image.status` schemas; integration — submit → proactive image turn against a **mock `image` MCP** (no paid call), stored in the gallery.

### v10.4 — Co-creation canvas

**Status:** 🔲 Planned.

**Goal:** Лілі and you draw together, turn by turn, on a shared canvas.

A **synchronous, turn-based** shared canvas: Лілі sees the current canvas (vision, v10.1), reacts, and adds her prompt — regenerated via the v10.3 `image` generator — or **skips** with words only; then your turn; alternating. Start with layer-by-layer regeneration and Лілі's first move; inpainting comes later. Finished canvases go to the gallery. No async (one step = one generation). See [CO_CREATION_CANVAS.md](features/CO_CREATION_CANVAS.md). Depends on: v10.1 (vision + gallery), v10.3 (the `image` generator).

**Tasks:**
- `canvas.apply(prompt, author)` / `canvas.skip(author, note?)` holding the current image + prompt history.
- Лілі's turn: see (vision) → react in words → `apply` or `skip`; layer-by-layer regeneration.
- Per-user, off by default, limits; finished canvas → gallery; style wrapper keeps her contributions "hers".

**DoD:** you and Лілі alternate prompts and the shared image evolves; either side can skip with a words-only reaction; the finished canvas lands in the gallery.

**Tests:** unit — turn alternation + skip; contract — `canvas.apply`/`canvas.skip` schemas; integration — a few turns against a mock image+model produce an evolving canvas + a saved gallery item.

### v10.5 — Music

**Status:** 🔲 Planned.

**Goal:** Лілі makes her own instrumental music by mood.

Add the external **`music` MCP** (ElevenLabs Music — the same ecosystem as her voice), **instrumental only**, the track's mood set by her **emotion field** + her **mood of the day** (v0.6). Async (v10.2): submit → proactive turn with the audio; stored in the gallery. Off by default, per-user. See [CREATIVE_MCP.md](features/CREATIVE_MCP.md). Depends on: v10.1 (gallery), v10.2 (async).

**Tasks:**
- `music.submit(prompt, mood, duration)` / `music.status(job_id)` MCP tools (ElevenLabs Music, instrumental, no vocals).
- Mood prompt from the emotion field + the v0.6 temperament; async submit → proactive turn → gallery.
- Per-user toggle, rate + cost caps, logging.

**DoD:** Лілі decides to make a track by her current mood, submits, returns, and proactively brings the finished audio into the gallery and the conversation.

**Tests:** unit — mood-prompt assembly (from emotion + temperament) + off-by-default gate; contract — `music.submit`/`music.status` schemas; integration — submit → proactive audio turn against a **mock `music` MCP** (no paid call).

### v10.6 — Journal

**Status:** 🔲 Planned.

**Goal:** Лілі keeps a private literary journal of her inner life.

At session end Лілі decides whether to write a **literary journal entry** — only if the session had something worthwhile (uniqueness judged from short memory) — in her own first-person voice, tied to the day's emotion and **mood** (v0.6), optionally with a mood drawing (v10.3). Stored in the gallery as admin-only `text`. **Private — read only via the admin panel (v7.4)**, never shown to users. Also writable on request; never on a schedule. See [JOURNAL.md](features/JOURNAL.md). Depends on: v0.2 (short memory), v0.3 (emotion), v0.6 (mood), v10.1 (gallery), v10.3 (optional drawing), v7.4 (admin panel).

**Tasks:**
- End-of-session **uniqueness check** (from short memory) → optional `journal.write` (Лілі's literary prose, canon-defined voice); optional attached mood drawing (v10.3).
- Store in the gallery as **admin-only** `text`; `journal.read` only from the admin panel (or the owner's v4.3 Journal view, owner-only by rule); on-request writing.

**DoD:** after a session with something worthwhile Лілі writes an entry in her voice (optionally with a drawing); an empty session produces none; entries are admin-only and never shown to users.

**Tests:** unit — the uniqueness gate (writes only when warranted), admin-only access (a user can't read it); contract — `journal.write`/`journal.read` schemas; integration — a worthwhile session yields a gallery entry readable only via the admin path (mock model).

---

## Contract mapping

- Emotion field `{ reply, emotion, intensity }` + enum + `IEmotionRenderer` — locked in **v0.3** (rendered: log → emoji v0.5 → local image face v0.7 → web portrait + caption v8.1 → animation v9.1). See [EMOTION.md](features/EMOTION.md).
- Emotion-face asset pack (`emotion → image`) — first used by the local viewer in **v0.7** (see [EMOTION_VIEWER.md](features/EMOTION_VIEWER.md)), reused by the web `ImageRenderer` in **v8.1**.
- Model — **Claude Haiku (Anthropic)** via the thin **`LLMClient`** seam in **v0.1** (the only model to start); **more models** (other Claude tiers, OpenAI, DeepSeek, MiniMax) switchable in config in **v0.18**.
- Mood / temperament (daily, horoscope-derived; colors tone, never competence) — **v0.6** (core; see [ARCHITECTURE.md](ARCHITECTURE.md) §Mood and temperament).
- Per-user memory records (`ShortSummary`, `LongTermFact`, with `user_id`) — **v0.2**.
- User-scoping + the per-user isolation invariant — data-level in **v0.2**, enforced & tested at the auth boundary in **v7.2** (and gated as a security test in **v7.1**).
- Core API (`reply(...)`, memory commands) — **v0.1**; exposed over the client/server API (TUI + CLI clients) in **v2**; read-only views of her files, pictures, journal and thoughts (the desktop window) in **v4**; web client in **v7.3**.
- Usage records — `origin` + `channel` on the model-call records, `media-ledger.jsonl`, `tools.jsonl` — and the turn's channel from the `X-Lumi-Client` id's prefix — **v5.1**; the authored overlay (`<instance>/authored/<path>`) and the prompt route `GET /v1/prompt` — **v5.6**; the models route `GET /v1/models` — **v5.5**; the conversation history route `GET /v1/history` — **v5.7**; the summaries `GET /v1/summaries`, the facts `GET /v1/facts` and its edit routes — **v5.8** (see [ADMIN_PANEL_II.md](features/ADMIN_PANEL_II.md)).
- Auth — a local client token in **v2**; full accounts, registration/invite codes, allowlist, argon2id in **v7.2**; security testing + CI/CD (deploy, TLS, dep/secret scans) in **v7.1**; admin panel in **v7.4**.
- Multi-user + multi-session — **v7.2**.
- ElevenLabs **TTS adapter** (`tts(text, voice_id, emotion?) -> audio`) — first used by the **local voicer** in **v0.14** (see [VOICE_LOCAL.md](features/VOICE_LOCAL.md)), reused by the **web voice** in **v8.2**.
- **STT adapter** (`stt(audio_uk) -> text`) — first used by the **local dictator** in **v0.26** (see [DICTATION_LOCAL.md](features/DICTATION_LOCAL.md)), reused by **web dictation** in **v8.4**.
- Image — **v8.1**; web voice output — **v8.2**; shared memory (`SharedMemoryItem`) + cross-pollination — **v8.3**; web dictation — **v8.4**.
- Animation — **v9.1**.
- MCP client + `web_search` service (`web.search`/`web.fetch`, off by default, untrusted content) — **v9.2** (see [WEB_SEARCH.md](features/WEB_SEARCH.md)).
- World-context & knowledge MCP tools (`weather`/`time`/`calendar`/`moon`/`wiki`/`news`, off by default, feed the mood) — **v9.3** (see [WORLD_CONTEXT_MCP.md](features/WORLD_CONTEXT_MCP.md)).
- Gallery (`gallery.*`, internal per-user store) + vision (Anthropic image input) — **v10.1** (see [GALLERY_MCP.md](features/GALLERY_MCP.md)).
- Async jobs (open loop) + server-initiated proactive turns — **v10.2**.
- Creative MCP: `image` (drawings) — **v10.3**, co-creation canvas (`canvas.*`) — **v10.4**, `music` (ElevenLabs Music) — **v10.5** (see [CREATIVE_MCP.md](features/CREATIVE_MCP.md), [CO_CREATION_CANVAS.md](features/CO_CREATION_CANVAS.md)).
- Journal (`journal.*`, admin-only) — **v10.6** (see [JOURNAL.md](features/JOURNAL.md)).

## Deferred

Full emotional voice modulation, canvas image-editing/inpainting, a mobile client, any public access — beyond v0–v10.
</content>
