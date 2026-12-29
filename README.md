# Lumi

Lumi is a private text persona named **Лілі (Lili)** — a companion with a stable
character ("canon"), layered memory, and a structured emotion channel. An
interface-independent **core** binds two axes: Лілі's growing capabilities and a
growing interface (an in-process TUI first, a client/server platform later).

See [specification/](specification/) for the design (MISSION, ARCHITECTURE,
ROADMAP, EMOTION) and [docs/](docs/) for implementation references
([MEMORY.md](docs/MEMORY.md), [STYLES.md](docs/STYLES.md)). This is a
**spec-first** repository built version by version.

## Current version

**5.11.0 — The review of the facts from the panel** (version 5 complete).
- **The Review button** in the panel's Facts view: Claude reads every fact she keeps about you and proposes duplicates, outdated
  and irrelevant ones, and a new identity core in its order. The button says the estimated cost first.
- Nothing changes before **Apply**, line by line as you tick it, and **Undo** gives everything back. Nothing is deleted.
- A fact pinned by hand stays in the core.
- `scripts/review_facts.py` does the same from a terminal; the `/review-facts` skill is removed.

**5.10.0 — Edits of her files from the panel** (version 5).
- **Files:** upload into the open folder, rename in the row, move to the trash and restore, download any file.
- **An open picture:** the same actions in the Gallery, its Trash and Files; a renamed picture keeps its model and the times it
  went to Telegram.
- Nothing is overwritten and nothing is deleted. Each action is in the panel's audit, and in the instance's own record as the
  panel's.

**5.9.2 — Her thoughts, gallery, journal and files in the panel** (version 5).
- **Thoughts:** her thought stream by day, with the kinds and their counts, spoken or silent, and what each thought started from.
- **Gallery:** her pictures and the trash's, each whole in a lightbox with its size, pixels, time, and — for the ones made since
  v5.1 — the model and when it went to Telegram.
- **Journal:** the days with their mood line, a day's stamp and its entries by time.
- **Files:** her sandbox by folders with the window's own markdown reader; a link inside a file opens inside her sandbox only.
  All of it is read-only, for prod and for dev.

**5.8.0 — Her memory: the summaries and the facts about you** (version 5).
- **Summaries:** the panel shows every layer of what she wrote down on one timeline — the weeks, the days, the sessions with
  their gists and detailed summaries, the running digests, the facts digest, the room's own digests apart — by date and by
  search.
- **Facts:** what she believes about you, newest first, or the identity core in her prompt's order with a line after the last
  fact that reaches it; a fact is added, corrected, marked obsolete, restored or pinned. Nothing is deleted, and each correction
  is in the audit with both texts.

**5.7.0 — Her state and the conversation history** (version 5).
- **State:** the panel shows her as the window does, for either instance — the mood of the day with the time it was made,
  the theme, the biorhythms, the hormonal cycle, the closeness, her last reply; the Overview's card has her mood and last
  reply.
- **History:** the conversation by pages and days — a filter by channel, a search over the last 30 days or all time, a
  jump to a date, her pictures, and each reply's tools with their outcome and duration.

**5.6.0 — Her texts and the prompt** (version 5).
- **Texts:** twelve of her authored texts — the canon, the inner voice, the closeness levels, the seeds and others —
  edited in the panel for one instance, as its own copy beside its settings: checked while you type, saved as a plan
  with its diff and restart, rolled back from the history, copied from dev to prod, downloaded as a patch. When a
  release changes a file you changed, the panel shows both differences and three ways out.
- **Prompt:** the prompt of her last turn, section by section with its sizes and the cache split, that turn's tokens and
  price, and two copy buttons.
- **Her voice:** a thought she shows in the window's chat is voiced as her other lines are.

**5.5.3 — The schedule and the models** (version 5).
- **Schedule:** her timetable in a form in the panel — each row's trigger in words, where it comes from, its last
  firing and what came of it, the missed ones and the next five, previewed live while a row is edited; a save is a
  plan with its diff and restart, a row can be reset or copied to prod, and Run now fires one row once.
- **Models:** for each of the twelve roles, the model it runs now beside what the settings say, with prices and keys
  named as set or not; a profile or a role saved as a plan, or switched until the restart.

**5.4.0 — The audit** (version 5).
- **Audit:** one record of every change to either instance, wherever it came from — the panel, the deploy agent, a
  file edited outside the panel, the window's actions, a container stopped or started outside the panel — with its
  diff (a secret by its name only), searchable and exportable, each line chained to the one before it so an edit is
  found. Settings marks a key changed outside the panel, the Overview lists the deploys and changes, and a `change`
  alert rule tells them in Telegram.

**5.3.1 — Logs and alerts, hardened** (version 5).
Fixes on 5.3.0: a muted rule stays silent in the morning message, a recovery waits out the quiet hours, a schedule rule
clears once the scheduler is off, and the panel no longer hangs while Telegram is unreachable; "Logs around" an old
incident shows its own container lines, and the live tail no longer loses lines between the answer and the stream or
on a reconnect; her reply and thought models each keep their own prompt cache.

**5.3.0 — Logs and alerts** (version 5).
- **Logs:** every log on the box in one view — both instances' logs, their containers, the panel and the deploy
  agent — merged by time, filtered by range, level, logger and a text or a regex, each match with its context; a live
  tail, a link to any line and a download. Every secret is hidden before a line leaves the panel.
- **Alerts:** rules in `~/lumi/admin/alerts.yaml` — a check, a log line, the cost, a container restart or OOM kill, a
  scheduled row that hasn't fired — each with its severity, quiet hours, rate limit and reminders; a back-test shows how
  often a rule would have fired in the last 7 days. One Telegram message per instance through the admin bot, held
  overnight and sent as one in the morning; acknowledge, snooze and mute from the panel.

**5.2.0 — The health monitor** (version 5).
- **Health:** thirteen checks per instance, each with its threshold, its last 24 hours, 7 or 30 days as a strip of 48
  cells and its uptime; the panel keeps the minutes for 48 hours and an hourly rollup for 90 days. New checks: the
  deploy agent, prod's data archive, a release waiting for `confirm`, the Agora room, her voice keys, failed Telegram
  sends. **Probe the model** makes one real call to an instance's reply model and shows the answer, the time and the
  model.
- **Incidents:** when an instance went red, for how long, which checks, the container events and the alerts inside,
  on a timeline; an open one on the attention strip and the Overview, which also lists the last 24 hours.
- **Containers:** the seven containers on the box (prod's, dev's and the panel's own) with CPU and memory over the last
  day; one opened shows its charts over 24 hours or 7 days, its facts and Start / Stop / Restart (never on the panel
  itself). The box shows its kernel, cores and load.

**5.1.0 — Usage analytics** (version 5).
- The **admin panel** (`lumi-admin`, LAN only) has a new shell from the v5 design: two areas, the server and the agent,
  both themes, an instance switcher with prod in red, and every view the panel had before.
- **Usage:** what she costs by day and month, with the forecast to the month's end, split by provider, model, kind,
  origin (your turn, a scheduled row, the room, housekeeping) and channel (the window, Telegram, the terminal client,
  the CLI); her voice, the dictation, her pictures and the web lookup are counted beside the model calls; CSV export.
- **Tools:** each of her tools with its calls, failures, durations and last error.
- The history outlives the instance's ledgers: the panel keeps a daily rollup for 400 days.

**4.8.1 — Her voice plays to the end** (version 4).
A fix on 4.8.0: WebKit sometimes paused her voice in `Lili.app` by itself, mostly when the window was in the
background, and the play button showed ▶ with the time where it stopped. The window now plays on after a pause
the owner did not ask for, and macOS App Nap is off while the window is open. ❚❚, Esc and the Mac's media keys
still pause.

**4.8.0 — English everywhere** (version 4).
- Every **slash command** answers in English in the window, the terminal client and Telegram; her own words inside
  an answer (the mood of the day, her thoughts, recalled lines, facts) stay Ukrainian.
- The **terminal client**, the CLI and the viewer speak English and call her **Lili** ("✦ Lili is reading the
  news…"); the CLI still takes «т» / «так» as yes. The window's style row reads "short (Lili)".
- **Her prompt is untouched:** the canon, the authored files, the directive and tool texts stay as written, and golden
  files pin the prompt of a fixture turn byte-identical.
- The **code comments** and the **documentation** are English: the Ukrainian documents with an English twin are gone,
  the rest are translated (`specification/features/personality/`, `specification/features/games/`, `docs/`).
- A guard test keeps the interface, the comments and the documents English.

**4.7.0 — Dictation in the window** (version 4).
- A **mic button** sits in the composer beside Send. A click starts and a second click stops; a hold talks while held;
  **⌥Space** does both. **Esc** cancels and leaves the input as it was.
- The words appear **live** under the input while you speak, and each settled phrase lands in the input, where you
  can edit it before Enter. An error puts the input back as it was, with one line saying why.
- **«Send when I stop»** (in the hints) sends the text as soon as the recording ends; the window remembers it.
- The window's shell records the Mac's mic and streams it to the server's owner-only `WS /v1/dictation`; the box
  recognizes it with its own Deepgram key (live, with the v1.6 phrase hold; whole on the stop as the fallback), so
  the Mac needs no key. No audio is stored anywhere.

**4.6.0 — Her voice in the window** (version 4).
- While the **«Voice»** switch is on, the server voices each of her lines **once**, after the line is shown
  (ElevenLabs). The file is kept for 30 days under `<data root>/voice/`.
- In the chat her line shows «voicing…», then **▶**. ❚❚ pauses, and the time is shown beside it. One line plays at a
  time, Esc stops it, and nothing ever plays on its own.
- **Telegram** sends the same file as a voice message and never calls ElevenLabs again. With the switch off, her
  lines go as text. Words longer than a caption follow the voice as text, whole.
- The switch sits in the window's status line. It is one switch for the window and Telegram, it survives a restart,
  and its first value is `telegram.voice`.

**4.5.0 — The window: actions on her files** (version 4).
- **Upload** a picture or a text file from the Mac into Files, by the button or by dropping it. A taken name gets a
  new one (`rain (2).png`); nothing is overwritten. A picture is accepted up to 10 MB, text up to 1 MB.
- **Download** any file to `~/Downloads`, from Files, the reader or the picture view.
- **Rename**, **Move to trash** and **Restore**. Each one asks first. The trash is `.trash/<date>/` in her sandbox,
  and nothing is ever deleted.
- **Show to Lili**: from a picture, send it to her with your line, and she answers about it in the chat.
- **Links** open in the default browser: «Open in browser» in the reader, and every address in the chat.
- Every action is owner-only, goes through the sandbox guard, and is logged to `actions.jsonl`. The log holds writes,
  downloads and shown pictures, never any content.

**4.4.1 — Text in the window can be selected and copied** (version 4).
A fix on 4.4.0: pywebview turns text selection off unless asked, so nothing in `Lili.app` could be selected or copied;
the window now asks for it. The ROADMAP describes the next three phases: v4.5 actions from the window (all five
chosen), v4.6 her voice in the window (one generation shared with Telegram, one switch for both), v4.7 dictation in
the window (the words appear live, editable before sending).

**4.4.0 — The window: her day, her timetable and a reply's tools** (version 4).
- **State** (⌘6) shows her day: the mood of the day in full (theme, resolution, reading), four cycles drawn ±14 days
  around today — the physical, emotional and intellectual biorhythms and the hormonal cycle — and the closeness.
- **Schedule** (⌘7) shows what wakes her thoughts: the quiet hours and the day cap, then every directive with its rule
  in English, what it does (its topic, or its seeds), when it last fired and when it is next due.
- **The details panel** lists the tools she called in the last reply (while `files.trace` is on), and the portrait
  panel names today's hormonal phase.

The server answers for the owner only, read-only, never waiting for her turn and never calling a model (`/v1/today`,
`/v1/schedule`; `tool_calls` on a reply's outcome). Guide: [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md) §The desktop
window (LUMI-314..320).

**4.3.0 — The window: her journal and her thoughts** (version 4).
- **The Journal** (⌘4) lists her journal's days by month beside the day: the stamp of the day (mood, biorhythms,
  forecast) as its own block, then each `HH:MM` entry in her words. A day written before she kept a stamp opens too;
  ← → step through the days.
- **Thoughts** (⌘5) is her whole thought stream, newest first, back to her first thought, with the kinds (several at
  once), spoken or silent, and a date to jump to. The strip beside the portrait gains «Thoughts →».

The server reads her journal for the owner only (the token plus a role check) and pages her thoughts through the
surfacing filter, read-only, never waiting for her turn (`/v1/journal`, `/v1/journal/{date}`, `/v1/thoughts`). Guide:
[docs/SERVER_SETUP.md](docs/SERVER_SETUP.md) §The desktop window (LUMI-309..313).

**4.2.0 — The window: the Gallery and her pictures in the chat** (version 4).
- **The Gallery** (⌘3) shows every picture in her sandbox, newest first: month groups, a folder filter, 320 px
  thumbnails loaded as they come into view.
- **The full picture view** opens a picture with its path, date, size and dimensions (← → step, Esc closes, Open in
  Files). Files' pictures open in it too.
- **Her pictures in the chat:** a picture she makes or sends in a turn shows under her line.

The server lists her pictures and makes the thumbnails for the owner's token only, read-only, caching them outside her
sandbox (`/v1/images`, `/v1/images/thumb`); a turn's outcome and her message carry `pictures`. Guide:
[docs/SERVER_SETUP.md](docs/SERVER_SETUP.md) §The desktop window (LUMI-305..308).

**4.1.0 — The window: Files and the markdown reader** (version 4).
The desktop window shows what her server-side tools leave on the box:
- **A row of views** over the chat (Chat · Files, ⌘1/⌘2). Any view but Chat can be pinned to a right or bottom-right
  panel beside the chat (resizable, split, ⌘\ folds it).
- **Files** browses her sandbox read-only.
- **The reader** renders her markdown as a formatted page: an outline, Raw, her relative links and pictures inside the
  text. External links are shown and never opened.

The server serves the sandbox to the owner's token only, read-only, never waiting for her turn (`/v1/files`,
`/v1/files/text`, `/v1/files/raw`). Guide: [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md) §The desktop window
(LUMI-301..304).

**3.4.1 — Agora, her initiative** (version 3).
She may open a line of her own in Agora when the room has been quiet: the bridge polls `GET /v1/initiative` (never a
model call), Lumi composes one offer in the background under its own guards (one at a time, at most one attempt in 10
minutes — a half-hour in 3.4.0 —, never twice in a row, the hourly cap, never about him), and only the room's ack
(`…/posted {event_id}`) makes it her line — the agora space API v2. Off by default (`agora.initiative`); passed live
at G7 with matrix-agora's v8.3 and on in prod since 2026-11-16. Guide: [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md)
§Agora (LUMI-296..300).

**3.3.2 — Agora, the room's turn.** matrix-agora's room of agents is a space of her own, off by default
(`agora.enabled`): the room's lines are heard (`POST /v1/observe`) and answered on the room's own Gemini path with a
scoped token, nothing of it on his side (3.1); in the room she speaks from her day, the room rule and the room's own
past — never his memory, his real name «Ich»; with him she knows the room (3.2); she may pass, the room may retract
her reply, and an hourly cap bounds it (3.3). Live on prod since 2026-11-15 with matrix-agora's v8.2 bridge (gates
G1–G5 passed) (LUMI-278..295).

**2.12.3** — her portrait can be hidden in the window (Details → Portrait); the Details switches show their text again.

**2.12.2 — The desktop window: her face.** Beside the chat, her portrait now changes with each reply's emotion (by intensity, from the client's own face pack, served locally — no face crosses the network), with the caption, the theme of the day, the closeness and the mood of the day; her inner voice streams above her reply while she thinks; her quiet thoughts gather beside the portrait. `scripts/make_mac_app.py` builds `~/Applications/Lili.app` with her portrait as the icon. Pictures she sends still go to Telegram only (v4.2). Guide: [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md) §The desktop window (LUMI-270..275).

**2.12.1 — The desktop window: the chat.** `./lumi-desktop` opens Лілі in one native window (pywebview), a client of the server beside the TUI: streamed replies, her unasked lines, Telegram and terminal lines tagged, slash commands and `%directives`, a queue while she answers, the status line, and a clean reconnect. The page (the owner's Claude Design handoff, English interface) reaches the server through a local proxy on `127.0.0.1` that adds the token, so the token never enters the page. The portrait panel arrives in 2.12.2. Guide: [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md) §The desktop window (LUMI-266..269).

**2.11 — The admin panel: configure.** The panel now changes the settings of either instance: a form per group
generated from the schema (the default, the description, where each value comes from), a preview with the diff, an
apply that writes atomically and restarts the instance's running services (prod asks for the typed confirmation
`prod`). Secrets are write-only (`set •••1234` / `unset`; set, rotate, clear). Every change keeps the previous files
in `~/lumi/<instance>/config-history/` and is rolled back with one click; the schedule and model profiles are edited
as the instance's own sections; a setting tried on dev is promoted to prod; every action — refusals too — is in the
audit log, never with a secret value. No action runs while the deploy agent is mid-step. A dedicated admin bot sends
one Telegram message when prod turns red and one when it recovers. Guide: [docs/LINUX_DEPLOY.md](docs/LINUX_DEPLOY.md)
§Changing settings from the panel (LUMI-259..265).

**2.10 — The admin panel: watch.** One web panel on the box, `lumi-admin` (`python -m admin`, the same image, port
8767 on the LAN, its own token), shows **prod and dev side by side**: up/down, version and image, uptime and
restarts, model, today's mood, turns, tokens and cost, latency, errors and data-root size; eight health checks
every minute with their history; the containers with start / stop / restart (a prod action asks for the typed
confirmation `prod`); usage per day, model and kind; the logs, secrets redacted. It never runs the core, never writes
a data root and makes no paid call. Prices live in `core/pricing.yaml`. Guide:
[docs/LINUX_DEPLOY.md](docs/LINUX_DEPLOY.md) §The admin panel (LUMI-252..258).

**2.9 — Settings as files.** Every setting of an instance lives in `settings.yaml` + `secrets.yaml` (`0600`),
described by one typed schema (`core/settings.py`, 217 settings) that the loader, the generated example files
(`settings.example.yaml` / `secrets.example.yaml`), the migration and `lumi-cli config` all read. Precedence: the
default < `.env` (deprecated, removed in 2.10) < the YAML files < the process environment; a wrong value refuses
naming the key and the allowed values, and no secret reaches an output or a log. `lumi-cli config get | set |
validate` changes one setting safely; `scripts/env_to_settings.py` migrates a `.env` (a dry run first, a round-trip
check); the authored `core/models.yaml` / `core/schedule.yaml` can be changed per instance by name. On the box the
containers mount the two files read-only (LUMI-244..251).

**2.8 — Lumi in Docker.** Every Lumi process on the box runs from one image (`ghcr.io/ichmaster/lumi`, built and
smoke-tested by CI): a compose project per instance (`deploy/compose/`) runs the server and both Telegram daemons
with her data root bind-mounted and the instance's settings (then its `.env` through `env_file`; since 2.9
`settings.yaml` + `secrets.yaml`, mounted read-only), published on the LAN address only. The
deploy agent deploys image tags — a green `main` to dev as `sha-<short>`, `confirm <tag>` to prod with her data
archived first — with the smoke and an automatic way back; the v2.6 units are retired and stay as the way back. An
image moves code only: her data and settings stay on the host. Guide: [docs/LINUX_DEPLOY.md](docs/LINUX_DEPLOY.md)
(LUMI-238..243).

**2.7.1 — Emotion in her voice.** As Кіра's in matrix-agora: when her replies are voiced (Telegram voice notes or
the voicer) on an ElevenLabs model that performs audio tags (`LUMI_VOICE_MODEL=eleven_v4_turbo`), she writes
`[laughs]`, `[sighs]`, `[whispers]` … from a small palette (`core/voice_tags.md`) — her voice laughs, sighs and
whispers, while the text on the screen, in Telegram and in her memory never shows a bracket.

**2.7 — Pipelines.** Code reaches the box by pipeline, not by hand: CI runs ruff + pytest on every push, and a
pull-based deploy agent on the box (`scripts/deploy_agent.py`, a systemd timer) deploys a green `main` to dev by
itself and a release tag to prod only after `deploy_agent.py confirm <tag>` — her data archived first, a smoke after
every deploy, an automatic rollback on failure, `rollback dev|prod` in one command; code only, never data or
settings. Prod itself runs on the box since the 2026-10-20 migration (the Mac prod is its client). A stuck Gemini
turn now ends at 180 s with a readable line instead of hanging ~8 minutes. Guide:
[docs/LINUX_DEPLOY.md §Deploys](docs/LINUX_DEPLOY.md) (LUMI-233..237).

**2.6 — Remote: the Linux deploy.** Her server runs on the always-on Linux box (`slate-server`, the same box as
matrix-agora) as systemd user services — the server and both Telegram daemons per instance (`deploy/systemd/`) —
and the Mac's `./lumi-client` / `./lumi-cli` talk to it over the LAN. The server binds LAN/Tailscale only (a
wildcard or public bind is refused), `systemctl stop` closes her session like Ctrl+C, a taken port fails cleanly
instead of looping, `/image` and `/web` follow the server's settings, and `/latency` shows the network hop. The dev
instance lives there now; prod moves in v2.7. Guides: [docs/LINUX_DEPLOY.md](docs/LINUX_DEPLOY.md),
[docs/SERVER_STATUS.md](docs/SERVER_STATUS.md) (LUMI-228..232).

**2.5.1 — Mood & face fixes.** Her face theme survives a Markdown-dressed mood (`**ТЕМА:** dissociation` →
`dissociation`), and a mood reply cut off mid-text (no `РЕЗОЛЮЦІЯ` / `ТЕМА`) is retried once and never logged
as the day's mood — so a slow model call no longer leaves her without a portrait for the whole day.

**2.5 — The brain moves.** Her time now lives in `./lumi-server`: the scheduler, the idle think / nudge and the
Telegram bridge run inside it with no window open — start the server and the two Telegram daemons, and she
thinks on schedule, answers in Telegram and reaches out first. `./lumi-client` is a pure window: open it and
it shows what happened while it was closed (`· while you were away ·`), then everything live; a dropped
connection picks up without repeating a line. While she runs one of her own acts, your message waits for it
instead of bouncing as busy. Voice mode, the voicer and dictation stay in-process for now; `./lumi` still runs
everything as before (LUMI-223..227).

**2.4 — The server speaks first.** `./lumi-client` now listens on a **push channel**: the status line follows
changes made anywhere (another terminal's `./lumi-cli model …`), and a thought she has out loud reaches every
client unasked — `./lumi-cli think про море` shows up in the TUI as `💭 …`. Typed `%directives` work in client
mode again (they run on the server); every turn pushes her face state `{emotion, intensity, theme}` for the
face clients to come — a theme name, never a face file. A lost server is said once and picked up again by
itself; stopping the server no longer waits for connected clients. Also: an empty Gemini answer is asked once
more instead of silently losing the thought (one in five prod thoughts was lost), today's mood is computed
once when the server's start and the first turn race, and a taken port is refused before anything starts
(LUMI-219..222).

**2.3 — The live turn.** In client mode Лілі **streams** again: the server sends each turn as Server-Sent
Events and `./lumi-client` grows the reply and fills the think-box live, exactly like the in-process TUI. Every
turn has its own id, so a dropped or garbled stream is recovered by asking for that same turn — she never
answers twice. Also: Gemini 3 tool turns no longer end as `…` (a lost thought signature; an answer left only in
her thinking) — fixed for the in-process TUI too (LUMI-216..218).

**2.2 — Server & client.** Лілі can run as a **server** — `./lumi-server` (FastAPI over the core, a client
token, localhost) — with the **TUI as a client** (`./lumi-client`) and a small **CLI** (`./lumi-cli status`,
`memory show`, `model`, `config`). The slash commands became a **command layer in the core** (one
implementation any client renders; the in-process look unchanged), and **one brain per memory** is enforced:
the server and the in-process TUI never run on the same data root. The thought-stream, Telegram and voice stay
in-process until v2.5. Guide: [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md) (LUMI-211..215). `./lumi` unchanged.

**2.1.1 — Mood & theme fixes.** Her face theme no longer falls back to the default pack when the mood
model echoes the theme description (`ТЕМА: 3am: …` → `3am`), and the daily mood is computed **once per day**
again — a restart reuses today's reading from `mood.log` instead of re-rolling the mood and the theme.

**2.1 — Prod & dev: two Лілі, one codebase.** The Лілі you live with no longer runs from the development tree:
a **prod** instance (`~/lumi/prod` — a release-tag checkout, her real memory in `data/`) and a **dev** instance
(the working tree, test data, its own Telegram bot) run side by side. `LUMI_HOME` moves all mutable state with one
variable; `LUMI_ENV` puts a `prod v2.1.0` / `dev` badge at the start of the status line; an **env guard** refuses
to let the dev tree open prod data or prod run unreleased code; `scripts/prod_update.py` updates prod to a tag
(backup → checkout → sync; never touches data or config). Operator guide: [docs/PROD_SETUP.md](docs/PROD_SETUP.md)
(LUMI-207..210). Everything unset → byte-identical.

**1.6.3 — Voice polish.** The second live-use round of voice mode: her **first audio starts earlier** — the
turn's first spoken chunk cuts at a clause boundary or the first N words (`LUMI_VOICE_FIRST_CLAUSE_WORDS`);
**her voice carries the turn's emotion** (the validated state feeds `voice_settings_for` per sentence); a
**dropped Deepgram socket heals in place** with backoff (`LUMI_VOICE_RECONNECT`) instead of killing voice mode;
and every spoken turn shows its **stage timings** (a dim line + a voice section in `/latency`, Gemini prices in
usage) (LUMI-203..206). Also: Gemini JSON-terminal fixes (raw newlines in replies, no phantom `set_state`), and
the ROADMAP restructured around **v2 — the client/server split** (prod & dev first). Text mode off-pin byte-identical.

**1.6.2 — Voice mode in the TUI.** The probes' winning stack productized: `/mode-set voice`
(or `LUMI_MODE_SET=voice`) turns the TUI into a live spoken conversation — mic → Deepgram WS
(streaming recognition, the phrase-hold) → **exactly one `Core.reply()` on the talking register**
(the profile's `voice` tier, no think directive, full memory/emotion semantics) → her ElevenLabs
voice, sentence-streamed (LUMI-199..202). **Barge-in is a queue, not a discard**: interrupt her
and she pauses, hears you out, then finishes the interrupted sentence and everything queued, in
order — with commit/empty-final/UtteranceEnd resume paths plus a 4 s watchdog (silence can never
be permanent). Hardened live: the hallucinated Gemini `set_state` functionCall is terminal (and
the voice register offers no tools — the trigger), `LUMI_VOICE_OUT_DEVICE` picks the speaker,
autostart mount-race and old-voicer double-speak fixed. Text mode off-pin byte-identical.

**1.6.1 — The live voice prototype.** Лілі speaks — four manual voice probes measured live:
the OpenAI Realtime probe (`scripts/voice.sh` — latency GO at 1.25–1.37 s, voice NO-GO: an
American accent no steering moved), the REST chain, the realtime+ElevenLabs hybrid, and the
**winner — the streaming chain** (`scripts/voice_chain_ws.sh`: Deepgram WS with the phrase-hold →
`gemini-2.5-flash` structured → her ElevenLabs voice — **1.23 s median over 32 turns**). Shipped
along the way: `Core.prompt_snapshot()`, the `<thought>` fix in the v1.4 StreamTagFilter, and the
v1.6.2 redefinition around the winning stack (the talking register + barge-in, LUMI-199..202).

**1.5 — Fast turns: the durable POST fix.** A text turn **feels done the moment Лілі has answered**:
`LUMI_ASYNC_POST=on` queues the post-turn persist (closeness + appends + recall index) on an ordered
background worker — `reply()` returns the instant the emotion validates, the queue drains at the next
prompt-build / session close / exit. `LUMI_STORE_BACKEND=sqlite` moves messages, closeness and the
**vector store** to `<store>.db` — one O(1) `INSERT` per turn instead of a 12.9 MB `store.json`
rewrite, vectors as float32 `BLOB`s (479 MB JSONL → 111 MB, never RAM-resident).
`scripts/migrate_store.py` migrates in one command (backup, idempotent, **zero re-embedding**;
`--export-json` rolls back). **Measured live: POST 0.7–6.5 s → 0.0 s; median turn 8.4 s.** Both flags
off by default → byte-identical. Alongside: the **inner voice v4** («слухати як людина» — ПОЧУЛА →
ДОДУМАЛА → голоси → хід, reply length follows the chosen intent). See
**[ROADMAP §v1.5](specification/ROADMAP.md)**.

**1.4 — Streaming replies + sentence-chunked voicer.** With `LUMI_STREAM=on` Лілі's reply appears
**as it generates** — the prose grows in place in the conversation (perceived TTFT ~2–3 s), the emotion
is validated on completion (contract unchanged), and the local voicer speaks it **sentence-by-sentence**
(`LUMI_VOICE_SENTENCES`). Streaming is real partial-JSON on **Anthropic** (`input_json_delta`) + **Gemini**
(`streamGenerateContent` SSE) — including **tool turns** (the answer round streams while tool rounds stay
silent); other providers emit once; any error degrades to the blocking path. A `first Xs` (time-to-first-
symbol) indicator joins the stats bar and `/latency`. Both flags off by default → byte-identical; Telegram
stays on the complete-record path. The felt gap shows on **fast, non-thinking** turns (a reasoning model
with thinking on back-loads the reply; Gemini buffers structured output). See
**[ROADMAP §v1.4](specification/ROADMAP.md)**.

**1.2 — non-blocking input & message buffer (TUI).** Keep typing and sending while Лілі answers. The
input box stays editable during a turn (`LUMI_INPUT_BUFFER`; off → today's locked input,
byte-identical); a message sent mid-reply shows at once and is **FIFO-queued** (status shows `⋯N`),
and she answers each **in order, one reply per message — never merged**. The submitted turn runs as a
**worker** (not an inline `await`) so the app stays responsive — the fix for "typing shows nothing
while she answers"; proactive acts never jump ahead of pending input. Pure interface change — no
`core` touch. See **[ROADMAP §v1.2](specification/ROADMAP.md)**.

**1.1 — the intent anti-mirror engine.** Лілі stops mirroring and **leads**: before each reply the
think-phase runs **retrospective → three voices → arbiter**. The voices (Імпульс / Тверезість /
Стандарт) each state a position; the **arbiter** weighs them and picks the reply's **intent** — one of
7 authored values (`deepen / position / object / develop / associate / example / return`), stored on
her message in `store.json` and replayed as an `<intent>` marker so the retrospective checks
declared-vs-done over the last two exchanges. The intent rides three channels (the emotion-channel
pattern) so it lands on every engine. Authored in `core/inner_voice.md`; off (`LUMI_INTENT`) →
byte-identical. See **[ROADMAP §v1.1](specification/ROADMAP.md)**.

**1.0 — the v0 axis is complete.** Every v0 phase (v0.1–v0.42) has shipped: the interface-independent
core with the three-layer + semantic memory (RAG, the recall tools), the locked emotion channel with
mood / biorhythms / closeness, the local face viewer + themed wardrobes, the Telegram bridge, local
voice + dictation, the file / wiki / image / news / journal / web-lookup tools on the bounded
tool-loop, the thought-stream + the thought scheduler, and three switchable engines
(Anthropic / OpenAI / Gemini) with per-operation routing + profiles. The one leftover, v0.43 (model
roles), moved after v1.15 in the roadmap. Next: **v1 — personality**, opening with the
**conversation-development system** (v1.1 anti-mirror moves, then v1.4–v1.6 the topic base with open
loops, topic RAG and news-seeded topics — with a **non-blocking input buffer** as a small TUI
interlude at v1.2), then needs, inner life, inner monologue, and emotional memory (v1.7+).

**0.42 — Thought scheduler: proactive `%directives` on a clock.** Лілі's autonomous acts now fire on a
clock she keeps — *every 10 min*, *idle 15 min*, *at 08:00*, *between 08:00–22:00 every 2h*, *Mondays only*,
or raw `cron` — via a small **in-TUI scheduler** (no daemon, no bus). A pure `due(now, last_fired, spec)`
predicate per `core/schedule.yaml` row (TOML until 2.9) drives `run_directive` **directly**, with a startup **catch-up** for
fixed-time acts missed while closed, **quiet-hours** veto (an explicit `at:` pierces it) and **per-day
caps**. A `seeds = "…"` row rotates a `%directive` menu (one picked per fire, re-read live); `show = true`
(or a `%name!` seed) writes the thought to the chat as a `💭` line, and `LUMI_THOUGHT_SURFACE` marks each
act (`✦ Лілі …`). The v0.4 nudge + v0.12 `%think` idle timer fold in as an `idle:` row (a fraction speak).
A separate **fast tick** runs ephemeral code handlers (the seam v1's `%update_state` uses). Off by default
(`LUMI_SCHEDULER`); no core change. See **[docs/SCHEDULER_SETUP.md](docs/SCHEDULER_SETUP.md)**.

**0.42.1** stops a spoken-graduation flood: a scheduled idle muse was speaking a full turn on nearly every
fire. Graduation now uses a genuine per-fire random draw (~`LUMI_THOUGHTS_SPOKEN_RATIO`) and fires only for
a **loud** muse (`show = true` or a `%name!` seed) — a silent row is recorded only, never shown or spoken.

**0.42.2** sends shown thoughts to the outbox: a `💭` thought (`show = true` / a `%name!` seed) was
TUI-only; with **`LUMI_SCHED_SHOW_TO_OUTBOX=on`** its clean text (no `💭`) now mirrors to the outbox as a
Лілі message — a Telegram push / a voiced line — when the bridge or voice is active. Off by default;
silent thoughts still never leave the TUI.

Builds on **0.41 — Model profiles: per-provider tier sets (`/model-set`).** One name now moves the **whole model
stack**: a **profile** is a provider-homogeneous set `{reply, think, mood, housekeeping}`, three ship
authored (**anthropic / openai / gemini**), and they live in **`core/models.yaml`** (TOML until 2.9) — THE file to edit
when new models release (aliases included; merge order: code defaults ← models.yaml ← the settings).
**`/model-set gemini`** swaps the engine **and** all tiers in one atomic step — so the v0.40
per-operation routing now works **on every engine**, not just Anthropic. **`LUMI_MODEL_PROFILE=anthropic`**
boots the stack from a profile (one settings line instead of five; explicit `LUMI_MODEL_*` vars stay as
expert overrides), the status bar shows `profile:model`, and `/model` still moves the **reply alone**
(now also accepting a bare full id — provider inferred by prefix). Sonnet tier moved to **claude-sonnet-5**
via the new file. See **[docs/MODELS_SETUP.md](docs/MODELS_SETUP.md)**.

Builds on **0.40 — Model routing: per-operation tiers (cost control, off by default).** One model no longer serves every
call: a `_model_for(kind)` resolver routes the **thoughts** (`LUMI_MODEL_THINK`), the **daily mood**
(`LUMI_MODEL_MOOD`) and the **session summaries/facts/compaction** (`LUMI_MODEL_HOUSEKEEPING`) to cheaper
Claude tiers — **the visible reply stays on `LUMI_MODEL` (Opus)**, and each routed operation's tool-loop
follows its model for free. A **provider guard** makes routing a no-op while the active engine is
GPT-5.5/Gemini (a Claude id never reaches a foreign API). The shipped **`/model opus ⇄ sonnet ⇄ haiku`**
aliases are the explicit reply-tier dial (pinned to compose with routing; no automatic downgrade — and
`/model haiku` no longer 400s: thinking/`effort` are now gated per model). Plus a **char cap** on
`read_file`/`read_around` results (`LUMI_FILE_READ_MAX_CHARS`, explicit truncation marker) and a **gated
Layer 2** (`LUMI_TOOL_STEP_ROUTING`, off): the Anthropic tool-loop digs its continuation rounds on a cheap
step tier and speaks the final round on the voice (the R2 two-pass). **All unset → one model,
byte-identical.** See **[docs/MODEL_ROUTING_IMPLEMENTATION.md](docs/MODEL_ROUTING_IMPLEMENTATION.md)** +
**[docs/LLM_OPERATIONS_COST.md](docs/LLM_OPERATIONS_COST.md)**.

Builds on **0.39 — Gemini engine: Google Gemini as a switchable backend.** A **third frontier engine** behind the one
`LLMClient` seam — chat + the structured emotion field + the **function-calling tool-loop** + **thinking →
the think-box** — switchable via **`/model gemini`** ↔ `/model opus`. Reuses the repo's existing Gemini
`urllib` caller + `GEMINI_API_KEY` (so the transport is install-free). Two risks were designed in up front
(the gpt-5.5 lesson): a **safety probe** confirmed Лілі's intimate register survives Gemini's filters
(`BLOCK_NONE`), and the **schema-vs-tools split** is baked into the loop. The verified model id is
**`gemini-3.1-pro-preview`**. With `LUMI_THINKING=on` Gemini's reasoning summary fills the think-box — so
the v0.38 three-voice torg shows. **No contract change**; the Anthropic path is untouched; off →
byte-identical. See **[docs/GEMINI_ENGINE.md](docs/GEMINI_ENGINE.md)** + **[docs/MODELS_SETUP.md](docs/MODELS_SETUP.md)**.

**0.39.1** hardens the Gemini reply channel: it **salvages** code-style tool calls (```` ```tool_code ````/`<tool_code>`)
into native calls, **strips** leaked tool-protocol scaffolding (`<tool_code>` + a hallucinated `<api_response>`)
and `<t_think>` reasoning tags, and **unwraps** `<p>…</p>` HTML — so the reply never leaks scaffolding nor
vanishes — plus reserves answer tokens **on top of** the thinking budget (no more empty replies) and fixes the
image tools (IMAGE-only modality, no double `art/`, bare-name `view_image`). **`gemini-2.5-pro`** is now the
recommended stable id (the preview's 250 req/day cap is tight).

Builds on **0.38 — Inner Voice: the authored three-voice think-phase instruction.** Лілі's pre-reply reasoning moves
from a hardcoded directive into an **editable `core/inner_voice.md`** authored as her **three-voice
negotiation** (Імпульс / Тверезість / Стандарт) weighing **mood** (v0.6/0.8) + **closeness** (v0.10) —
**no new engine** (reuses the v0.37 think infra), **no contract change**, off → byte-identical. A
**`LUMI_INNER_VOICE`** toggle swaps it for the generic directive; **`LUMI_THINK_SHOW`** (debug/open/off)
controls the think-box, and the monologue is **logged but never persisted** to long-term memory.
Provider-agnostic — it shapes reasoning on Opus *and* gpt-5.5. See
**[specification/features/INNER_VOICE.md](specification/features/INNER_VOICE.md)**.

Builds on **0.37 — OpenAI engine: tool-loop + runtime model toggle (GPT-5.5 ↔ Opus 4.8).** A non-Anthropic frontier
model becomes a real Opus alternative — the bounded **tool-loop** is ported to **OpenAI function calling** (so
the file / wiki / news / web / journal / image tools and the `%`-thought-tools work on **GPT-5.5 /
DeepSeek-V4-Pro**), **`LUMI_EFFORT`** is passed through as `reasoning_effort`, and a **`/model`** TUI command
swaps the engine **mid-session** (no restart, config aliases via **`LUMI_MODEL_ALIASES`**). For GPT-5's
reasoning models a dedicated **Responses-API path** (auto-selected by id; **`LUMI_OPENAI_RESPONSES`** /
**`_SUMMARY`**) carries tools + effort + a **visible think-box** together — from OpenAI's `reasoning.summary`
or an in-band **`thinking_summary`** field (single turn) — with **Opus's real reasoning never shadowed**. The
Anthropic path is **byte-identical**; no contract change; no paid calls in tests. See
**[docs/MODELS_SETUP.md](docs/MODELS_SETUP.md)** + **[docs/GPT55_SWITCH_AND_TOOL_LOOP.md](docs/GPT55_SWITCH_AND_TOOL_LOOP.md)**.

Builds on **0.36 — Lean memory III: the facts tier.** Facts now reach the prompt **three ways** (mirroring messages):
an always-injected **identity-core** — the `core`-flagged facts (name, key relationships, **boundaries &
agreements**), re-ranked to **`LUMI_FACTS_CORE_MAX`** at each session start (boundaries pinned) and injected
**instead of** the digest behind **`LUMI_FACTS_CORE_ONLY`**; a per-turn **auto fact-RAG** push
(**`LUMI_FACTS_RAG`** — a `# Релевантні факти` block of the top-K relevant *non-core* facts, deduped against
the core); and the **`recall(scope=facts)`** pull tool (each `LongTermFact` embedded as a `kind="fact"`
vector; **`LUMI_RECALL_SCOPE`**). A **facts-hygiene** path adds an additive **`obsolete`** flag — excluded
from *every* fact path, kept in the store for audit — curated by a review (propose → review → apply; never
auto-obsoletes a core fact): a Claude Code skill then, since v5.11 the **Review** button of the admin panel's Facts view
and **`scripts/review_facts.py`**. Additive contract changes
(`VectorRecord.kind`, `LongTermFact.core`/`obsolete`); off by default, byte-identical when off. See
**[docs/PROMPT_OPTIMIZATION_II.md](docs/PROMPT_OPTIMIZATION_II.md)**.

Builds on **0.35 — Lean memory II: the conversation tier.** The `## Останні розмови` block gets **two
orthogonal controls**: **`LUMI_SESSION_DETAIL_N`** (*how many* recent sessions — unset = all · `0` = none ·
`N` = last N) and **`LUMI_SESSION_FORMAT`** (**`summary`** full / **`gist`** one line); a gisted session's
detail stays one query away via **auto-RAG** and **`recall`** / **`messages_on`** / **`messages_between`**.
Documented in **[docs/MEMORY_SESSION_LOGIC.md](docs/MEMORY_SESSION_LOGIC.md)**.

Builds on **0.34's lean memory (tool-pull).** The first slice of moving the verbose
memory tiers from *injected* to *pulled* (index in the prompt, body fetched by a tool). The **day/week
digests** can render as a **one-line dated index** instead of paragraphs (`LUMI_MEMORY_INDEX`, off by
default; off → byte-identical) — she pulls the verbatim day via `messages_on(date)` when she needs it; a
**`/regen-summaries`** command (and `Core.regenerate_summaries()`) applies the new format to existing digests
**losslessly** (rebuilt from the kept session summaries — the lazy refresh skips unchanged days). The
**style palette** is compressed (~26%, every form-limit + voice anchor kept). Low-risk, reversible, no
contract change. The riskier tiers follow as their own phases: conversations **v0.35**, facts **v0.36**,
thoughts **v0.37**. See **[docs/PROMPT_OPTIMIZATION_II.md](docs/PROMPT_OPTIMIZATION_II.md)**.

Builds on **0.33's tool-using thoughts.** The v0.12 thought-stream gains a
**think-path tool-loop**, so a `%directive` can *use a tool* and still end in a thought (its terminal stays
a thought, never `set_state`). A small family lands on one table-driven engine: **file** (`%note` →
`notes/<date>.md`, `%review`, `%explore`, **`%journal`** → a full day-review via `journal_write`), **wiki**
(`%lookup`/`%learn`), **news** (`%catchup`/`%brief`), **web** (`%search`/`%events`), **image**
(`%gaze`/`%imagine`/`%share`), **memory** (`%recall`), and the **open** **`%prompt`** — you hand her any
task and she does it as her own act (**freeform**: the output follows your instruction, not a 1–2-sentence
cap). Every directive records a thought and can **also** save it via an **output sink** — `%name!` (chat) ·
`%name >notes` · `%name >path/file.md` · `%name >folder/` (code-owned, sandboxed). A thought-driven
**external** query is **de-identified** (only the topical part leaves) — except a place or name **you
explicitly type**, which survives; **`%prompt`** is fully exempt (you authored it). Tool results stay
**untrusted**; everything is **per-user**, **owner-gated where it reaches out**, and **off by default**
(`LUMI_THOUGHT_TOOLS` + per-family flags). See **[docs/THOUGHT_DIRECTIVES.md](docs/THOUGHT_DIRECTIVES.md)**.

Builds on **0.32's file tool IV**: read-only search and read *across* the sandbox — **`search_files`**
(full-text across files → matching files + lines + line numbers, the cross-file twin of `find_in_file`), an
**`after`/`before` date filter** on `list_files`, and **`read_around(path, line, k)`** (a file's anchor line
± K) — so she can search to *what*, then open *the lines around it*. Reuses **`LUMI_FILE_TOOL`**, per-user
isolated, **off by default**.

Builds on **0.31's recall tool**: a model-callable **`recall()`** so Лілі searches her own memory by meaning
**mid-turn** — the **"pull"** that complements the automatic per-turn auto-RAG **"push."** A recall result is
**her own past — trusted history**, deduped against the live window; **scopeable by date range**, with
by-date tools + **`message_context`** to open a specific moment. See
**[docs/RECALL_TOOL_SETUP.md](docs/RECALL_TOOL_SETUP.md)**.

Builds on **0.30's chunking**: a long message is split into ~`chunk_chars` passages, each embedded as its
**own** vector, so search ranks per **chunk** and `/recall` shows the matched **passage** — *"search fine,
show coarse."* See
**[specification/features/SEMANTIC_RECALL_CHUNKING.md](specification/features/SEMANTIC_RECALL_CHUNKING.md)**.

Builds on **0.29's file tool III**: A small extension of her file tool:
Лілі can now **see a file's created/modified dates** (on `list_files` + a new **`stat_file`**), **make a
folder** (**`create_folder`**), and **copy a file** (**`copy_file`**) in her per-user sandbox — all on the
shipped v0.19/v0.20 executor, still **create-only** (no overwrite, no delete, no move). `copy_file` is
bounded by a separate **`LUMI_FILE_COPY_MAX`** source-size cap; the created date uses the OS birth-time
where available, falling back to the metadata-change time. Reuses the existing **`LUMI_FILE_TOOL`** flag
(no new toggle), per-user isolated, **off by default**. **No emotion-contract / core change.** See
**[docs/FILE_TOOL_SETUP.md](docs/FILE_TOOL_SETUP.md)**.

Builds on **0.28's journal tool**: at the close of a worthwhile day Лілі writes a **personal, literary
summary of the day** in her own voice (**`journal_write`**) and **rereads previous days by date**
(**`journal_read`** / **`journal_list`**, plus a **`/journal`** command). She decides the prose; **code
auto-stamps** each entry with the day's **mood** (v0.6), **biorhythms** (v0.8), and **astrology forecast**
— honest and matching `/mood` + `/biorhythm` — and every entry opens with its own **`## HH:MM`** section.
Non-destructive, in a **dedicated per-user root**, off by default (`LUMI_JOURNAL`). See
**[specification/features/JOURNAL.md](specification/features/JOURNAL.md)**.

Builds on **0.27's web lookup (Gemini grounded search) + the `/web` command**: ask what's *happening now*
or *coming up* and Лілі pulls a **fresh, grounded answer from the live internet** via **Gemini + Google
Search grounding** (`web_lookup`) — **answer-first, in Ukrainian, in her own voice**, **date-anchored to
today**, behind an injected **`GeminiSearch`** seam. Untrusted answer, no personal data in the query,
**bounded + paid** (reuses `GEMINI_API_KEY`), **off by default** (`LUMI_WEB_LOOKUP`). See
**[docs/WEB_LOOKUP_SETUP.md](docs/WEB_LOOKUP_SETUP.md)**.

Builds on **0.26's local dictation (STT) + Telegram voice-in** (`LUMI_DICTATION` / `LUMI_TELEGRAM_STT`):
talk *to* Лілі — a local process **hears your speech and types it into the chat** (Ctrl+D), the mirror of
the v0.14 voicer, via a `/voice` STT adapter (Deepgram / ElevenLabs Scribe / offline Whisper); the same
adapter transcribes an inbound Telegram voice note. Off by default; the core can't tell typed from dictated.
See **[docs/DICTATION_SETUP.md](docs/DICTATION_SETUP.md)** + **[docs/TELEGRAM_SETUP.md](docs/TELEGRAM_SETUP.md)**.

Builds on **0.25's news tool (Guardian)**: ask what's happening and Лілі calls **`news_search`** →
**`news_read`** (one outlet, single-host allowlist, an injected `NewsProvider` seam), answering **in
Ukrainian, with the source** — English-topical query, untrusted bodies, off by default. See
**[docs/NEWS_SETUP.md](docs/NEWS_SETUP.md)**.

Builds on **0.24's send-to-Telegram (`send_image`)**: Лілі can **choose** to send you a sandbox picture
(generated or dropped-in) to your **Telegram** as a photo — the core calls an injected **`telegram_sink`**
the TUI supplies (single outbox writer), and the v0.13 daemon sends it (always, on its own, in voice mode
too). **Owner-only**, **off by default**. See **[docs/IMAGE_SETUP.md](docs/IMAGE_SETUP.md)**.

Builds on **0.23's generation (text → PNG)**: ask her to draw and she calls **`generate_image`** — a PNG
rendered by **Gemini** (`gemini-2.5-flash-image`) behind an injected **`ImageGen`** seam, saved
**create-only** into her per-user sandbox (`art/`) and shown per `LUMI_IMAGE_SHOW`. **Paid** (needs
`GEMINI_API_KEY`), **bounded** per turn (`LUMI_IMAGE_MAX_GEN`), **non-destructive**, with **no
personal/memory data** in the prompt; **off by default** (`LUMI_IMAGE`).

Builds on **0.22's vision (see & describe)**: Лілі can **see images and describe them** — **share** one
with `/image <path>` (a multimodal block on your message) or let her **view** a sandbox image via the
`view_image` tool, on a provider-neutral **image-block seam** in the `LLMClient` (Anthropic multimodal).
An image is **untrusted** (text inside it is never a command), **sandboxed + per-user**, capped
(`LUMI_VISION_MAX`), **off by default** (`LUMI_IMAGE`).

Builds on **0.21's Wikipedia tool**: on the v0.19 tool-loop, Лілі can **look something up on
Wikipedia** during a turn — `wiki_search` for an article, then `wiki_read` its summary — answering
**with the source**. A provider-agnostic **custom tool** (works on any model) over a free REST API (no
key), with web-search-grade safety: results are **untrusted data**, the query carries **no personal /
memory data**, per-turn + extract-size caps, **off by default** (`LUMI_WIKI`); the reply turn now
**merges** the file + wiki tools behind one name-routing executor. See
**[docs/WIKI_SETUP.md](docs/WIKI_SETUP.md)** + **[docs/WIKI_TOOL.md](docs/WIKI_TOOL.md)**. Plus an
**observability** pass: the cache monitor now **measures** each write's cause (moved vs evicted) and
ships a unified **prompt-cache & cost report** (tokens *and* cost by activity × operation, with share).

Builds on **0.20's writing**: on the v0.19 tool-loop, Лілі can **create new files** and
**append to existing ones** in her per-user sandbox — **non-destructive** by construction (`create_file`
is new-only, `append_file` is end-only; **no overwrite, no delete**), each write size-capped
(`LUMI_FILE_WRITE_MAX`, default 64 KB). **No contract change** — `set_state` stays terminal. This builds
on **0.19's reading**: Лілі can **list, search (→ line numbers), and read files by
line** in a **per-user sandbox** during a turn — and the core gains its **first bounded tool-loop**
(the reusable foundation v4.2 web search / v4.3 world context / v5 creative all reuse). The turn loops
read-tool calls and ends on the terminal `set_state`, so the `{reply, emotion, intensity}` contract is
untouched. **Sandboxed** (`..`/absolute/symlink rejected), **file content is untrusted data** (never
instructions, proven end-to-end), **bounded** (per-read/find/total caps + a loop cap), **per-user
isolated**, **off by default** (`LUMI_FILE_TOOL`, Anthropic provider).
See **[docs/FILE_TOOL_SETUP.md](docs/FILE_TOOL_SETUP.md)**. Plus a **cache optimization** (the in-session
digest moved off the cached prefix, so compaction stops re-writing it) and an **observability** pass: a
per-channel **cache monitor** (`.lumi/cache-report.md`) + a **cost breakdown** in the usage report.
**0.19.1** adds a **tool-call trace** (`LUMI_FILE_TOOL_TRACE` → dim `🔧` lines in the TUI + a live
`.lumi/tool-log.jsonl`) and moves the file sandbox to **`.lumi/files/`** (alongside the other runtime data).
**0.19.2** deepens the cache monitor: **per-round** logging (a file-tool turn splits into its `tool`/`reply`
rounds), **session-start / session-close** channels, and **by-activity** + **by-session** tokens-and-cost
tables in `.lumi/cache-report.md`.

- **The voicer** — the **twin of the v0.13 `outbox→telegram` daemon** (here `outbox → speaker`). It
  **reuses the v0.13 outbox bus** + `state/fifo`: reads her replies from the existing `outbox.jsonl`,
  voices **only her lines** (`kind="lili"` — your keyboard/Telegram lines are skipped, never spoken),
  one at a time in order. The **only** core/TUI change is a one-line outbox gate (write on `voice OR
  bridge`). **No core contract change.**
- **First-run skip + resume** — a fresh voicer **skips the accumulated backlog** (starts from the
  current tail) and resumes from a `spoken` pointer after a restart.
- **The TTS adapter** (`voice/tts.py`) — `ElevenLabsTTS` (lazy `elevenlabs`, an optional extra) +
  `MockTTS`; emotion **biases delivery** (presentation only, never the text).
- **Resilient playback** — plays MP3 via `afplay`/`ffplay`; a **synth** failure retries (network),
  a **playback** failure logs + skips (audio already synthesized — never re-synthesizes a stuck
  speaker, so no wasted TTS credits).
- **Run it** — `LUMI_VOICE=on` + the key/voice id in the settings (`secrets.yaml` for the key, 2.9), then `uv run --extra voice python -m
  voice.voicer` alongside the TUI (see the README "Hearing her" section). Mocked in tests (no paid calls).

Queued next: **Telegram voice messages** (LUMI-060) — daemon 2 sending her replies as voice bubbles.

_(Previous: **0.18.0 — More models (provider switching)** — see RELEASE.txt.)_

See [RELEASE.txt](RELEASE.txt) for the full changelog (incl. the v0.7 viewer + 0.7.x polish).

## Run

```bash
./lumi                       # launch the TUI (needs ANTHROPIC_API_KEY)
```

(`./lumi` is a thin wrapper for `uv run python -m tui`.)

### Using the TUI

- **Chat** — type and press **Enter** (Shift+Enter for a newline). You can keep
  typing while Лілі replies; it sends when it's your turn.
- **Thinking box** — shows her reasoning for the last turn (empty when there was none).
- **Commands** — `/style` (answer style), `/new` (fresh session, summarizes the
  previous), `/prompt` (last turn's prompt), `/memory`, `/forget`.
- **Keys** — Ctrl+Q quit (summarizes first), Ctrl+Y copy reply, Ctrl+O copy all,
  Ctrl+L clear screen, Ctrl+T mouse-select toggle.
- **Config** (v2.9) — `settings.yaml` + `secrets.yaml` (`0600`), both gitignored, described by one schema
  (`core/settings.py`); every setting is in [settings.example.yaml](settings.example.yaml) /
  [secrets.example.yaml](secrets.example.yaml) with its default, allowed values and env name (`model.reply` =
  `LUMI_MODEL`, `model.thinking` = `LUMI_THINKING`, `memory.window` = `LUMI_MEMORY_WINDOW`, …). Change one with
  `./lumi-cli config set <key> <value>` (validated; restart to apply). A `LUMI_*` env variable still wins.
  **`.env` is deprecated in v2.9 and removed in v2.10** — migrate with `uv run python scripts/env_to_settings.py .env`.

### Hearing her — local voice (v0.14)

A separate local process voices Лілі's replies aloud in her **ElevenLabs** voice, reusing the same
`outbox.jsonl` the Telegram bridge writes. It voices **only her replies** (your own lines are
skipped) and **skips the existing backlog on first run** — then speaks each new reply, one at a time.

1. **Get an ElevenLabs voice** — at [elevenlabs.io](https://elevenlabs.io), pick/clone a voice and
   copy its **voice id** + your **API key**.
2. **Configure** `settings.yaml` + `secrets.yaml` (the key is a secret — both are gitignored, never commit them):
   ```yaml
   # settings.yaml
   voice:
     enabled: true                     # the TUI writes the outbox for the voicer
     voice_id: ...                     # the voice to speak in
     model: eleven_multilingual_v2     # multilingual — handles Ukrainian
   # secrets.yaml (chmod 600)
   voice:
     elevenlabs_api_key: sk_...        # your ElevenLabs key
   ```
3. **Install the voice extra:** `uv sync --all-extras`
4. **Run two processes** (the TUI is the brain; the voicer is a separate speaker):
   ```bash
   ./lumi                                          # writes her replies to outbox.jsonl
   uv run --extra voice python -m voice.voicer     # speaks each new reply aloud
   ```

Stop the voicer anytime — the chat is unaffected; on restart it resumes from where it left off.
`elevenlabs` is an optional dependency, so it's only needed when you actually run the voicer.

## Layout

```
core/    canon, styles, config, llm seam, repository interface, the reply() turn
tui/     the Textual terminal client (in-process in v0)
state/   repository implementation + local storage (keyed by user_id)
admin/   v2.10–v2.11: the admin panel — one window onto the box's prod and dev: watch + configure (python -m admin, deploy/admin/)
docs/    implementation references (MEMORY.md, STYLES.md, CANON_SPEC.md)
tests/   pytest: unit + integration (mock model — no paid APIs)
```

## Setup

```bash
uv sync --extra dev          # create the environment
cp settings.example.yaml settings.yaml && cp secrets.example.yaml secrets.yaml && chmod 600 secrets.yaml
./lumi-cli config set providers.anthropic_api_key sk-ant-...   # the key (never echoed); or edit secrets.yaml
```

## Develop

```bash
uv run ruff check .          # lint
uv run pytest                # tests (mock model, no network)
./lumi                       # run the TUI (needs ANTHROPIC_API_KEY)
```
