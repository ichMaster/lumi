"""Her authored texts (v5.6, LUMI-366): which files may be edited per instance, where an instance reads each from, and
the check each must pass.

An instance may carry **its own copy** of an authored file in ``authored/<path>`` beside its settings files (on the box
``~/lumi/<instance>/authored/``, mounted read-only at ``/settings/authored``). :func:`resolve` gives the copy when it is
there **and passes its own check**, else the file of the running code: a copy broken by hand never stops her server
(:func:`broken` names it, for the log). An explicit path setting (``persona.canon_path`` …) is applied by
:func:`core.config.load_config` before either. The admin panel writes the copies; no container does.

:data:`FILES` is the allowlist — texts only, never code. :func:`check` reads a text the way its own loader does, so a
copy that passes is a copy the instance can start with. The module takes no clock, makes no call and writes nothing.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FOLDER = "authored"  # beside settings.yaml / secrets.yaml, never inside the data root
REPO_ROOT = Path(__file__).resolve().parent.parent
TEXT_MAX_BYTES = 64 * 1024  # the largest shipped text is under 13 KB
# Measured on seven of her files (2026-12-24, 23 755 characters → 8 514 tokens, the Gemini tokenizer her replies run
# on): 2.79 characters a token, 2.63–3.14 by file. Another family's tokenizer counts Ukrainian differently.
CHARS_PER_TOKEN = 2.8

_HEADING = re.compile(r"^#{1,6}\s+\S")


@dataclass(frozen=True)
class AuthoredFile:
    """One editable text: its path in the repository, how it reaches her prompt (English, for the panel), and the
    :class:`core.config.Config` field that holds the path it is read from (``None`` — read by the scheduler's rows)."""

    path: str
    use: str
    config_field: str | None


FILES: tuple[AuthoredFile, ...] = (
    AuthoredFile("core/canon/lili.md", "whole, at the start of every turn's prompt", "canon_path"),
    AuthoredFile("core/inner_voice.md", "whole, in every turn's prompt but a voice-mode turn's", "inner_voice_path"),
    AuthoredFile("core/styles.md", "the chosen style's section, in every turn's prompt; the combined styles' "
                                   "descriptions when she picks the style herself", "styles_path"),
    AuthoredFile("core/closeness.md", "the current level's section, in every turn's prompt", "closeness_path"),
    AuthoredFile("core/voice_tags.md", "whole, in every turn's prompt while a voice speaks her replies",
                 "voice_tags_path"),
    AuthoredFile("core/natal.md", "whole, in the one call a day that writes her mood", "natal_path"),
    AuthoredFile("core/think_seeds.md", "one line per firing of the schedule's rows that name it", "think_seeds_path"),
    AuthoredFile("core/think_seeds2.md", "one line per firing of the schedule's rows that name it", None),
    AuthoredFile("core/nudges.md", "one line per idle nudge", "nudge_path"),
    AuthoredFile("core/agora_room.md", "whole, in every prompt of her turns in the Agora room", "agora_room_path"),
    AuthoredFile("core/agora_initiative.md", "whole, in the prompt that composes her own line for the room",
                 "agora_initiative_path"),
    AuthoredFile("core/emoji.md", "never in a prompt — the emoji Telegram and the terminal show; the window on the Mac "
                                  "reads its own copy of the code", "emoji_path"),
)
BY_PATH = {f.path: f for f in FILES}


def _copy(path: str, folder: Path | None) -> tuple[Path | None, str | None]:
    """The instance's copy of ``path`` and why it can't be used (``None`` — it can); ``(None, None)`` without one."""
    if folder is None or not (copy := Path(folder) / path).is_file():
        return None, None
    try:
        text = copy.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return copy, "it isn't valid UTF-8"
    except OSError as exc:
        return copy, f"it can't be read: {exc.strerror or type(exc).__name__}"
    return copy, "; ".join(check(path, text).problems) or None


def resolve(path: str, folder: Path | None) -> Path:
    """The file an instance reads for the allowlisted ``path``: its copy in ``folder`` when there is one that passes its
    check, else the running code's."""
    if path not in BY_PATH:
        raise ValueError(f"{path!r} is not one of her editable texts")
    copy, why = _copy(path, folder)
    return copy if copy is not None and why is None else REPO_ROOT / path


def resolve_seeds(seeds: str, folder: Path | None) -> str:
    """The seeds file of a schedule row: the instance's copy of an allowlisted one that passes its check, else the row's
    path as written."""
    if seeds not in BY_PATH:
        return seeds
    copy, why = _copy(seeds, folder)
    return str(copy) if copy is not None and why is None else seeds


def broken(folder: Path | None) -> dict[str, str]:
    """The instance's copies that aren't used, each with the reason — made or changed by hand, since the panel refuses
    such a text."""
    return {f.path: why for f in FILES if (why := _copy(f.path, folder)[1]) is not None}


# --- the figures ---------------------------------------------------------------------------------------------------


def tokens(text: str) -> int:
    """An estimate of a text's tokens (:data:`CHARS_PER_TOKEN`)."""
    return round(len(text) / CHARS_PER_TOKEN)


def normalize(text: str) -> str:
    """A text as it is stored: ``\\n`` line ends, no byte-order mark, everything else as typed."""
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


# --- the checks ----------------------------------------------------------------------------------------------------


@dataclass
class Check:
    """What a text's own loader makes of it: ``problems`` refuse it, ``warnings`` don't, ``found`` names what is there
    ("5 levels")."""

    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    found: str = ""

    @property
    def ok(self) -> bool:
        return not self.problems

    def public(self) -> dict[str, Any]:
        return {"ok": self.ok, "problems": self.problems, "warnings": self.warnings, "found": self.found}


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _headings(text: str) -> str:
    return _count(sum(1 for line in text.splitlines() if _HEADING.match(line)), "section")


def _canon(text: str, c: Check) -> None:
    c.found = _headings(text)


def _inner_voice(text: str, c: Check) -> None:
    c.found = _headings(text)
    if "<think>" not in text or "</think>" not in text:
        c.problems.append("the instruction to wrap her thinking in <think>…</think> is gone — without it her thoughts "
                          "would land in the reply")


def _styles(text: str, c: Check) -> None:
    from core.styles import DEFAULT_STYLE, parse_meta_styles, parse_styles

    base, metas = parse_styles(text), parse_meta_styles(text)
    c.found = f"{_count(len(base), 'style')}, {_count(len(metas), 'combined style')}"
    if not base:
        c.problems.append("no style left — a style is a `## name` line and the text under it")
    for name, parts in metas.items():
        missing = [p for p in parts if p not in base and p != DEFAULT_STYLE]
        if missing:
            c.problems.append(f"the combined style `{name}` names {', '.join(f'`{m}`' for m in missing)} — no such "
                              "style in the file")
        elif not parts:
            c.problems.append(f"the combined style `{name}` names no style")


def _closeness(text: str, c: Check) -> None:
    from core.closeness import LEVELS, level_numbers, parse_levels

    levels, numbers = parse_levels(text), level_numbers(text)
    c.found = _count(len(levels), "level")
    twice = sorted({n for n in numbers if numbers.count(n) > 1})
    if twice:
        c.problems.append(f"level {', '.join(map(str, twice))} is there more than once — only the last one would count")
    missing = [n for n in range(1, LEVELS + 1) if n not in levels]
    extra = [n for n in sorted(levels) if not 1 <= n <= LEVELS]
    if missing or extra:
        why = [f"no level {', '.join(map(str, missing))}"] if missing else []
        why += [f"an unknown level {', '.join(map(str, extra))}"] if extra else []
        c.problems.append(f"the file must give {LEVELS} levels, each a `## N. name` line and the text under it — "
                          + "; ".join(why))


def _emoji(text: str, c: Check) -> None:
    from core.emoji import parse_emoji_rows
    from core.emotion import Emotion

    rows = parse_emoji_rows(text)
    c.found = _count(len(rows), "emotion")
    missing = [e.value for e in Emotion if e not in rows]
    if missing:
        c.problems.append(f"no emoji for {', '.join(missing)} — a row is `emotion = low | mid | high`")


def _natal(text: str, c: Check) -> None:
    from core.biorhythm import parse_birth_date
    from core.cycle import parse_cycle_anchor
    from core.mood import parse_natal

    body = parse_natal(text)
    c.found = _count(len([line for line in body.splitlines() if line.strip()]), "line")
    if not body:
        c.problems.append("only comment lines are left — her daily mood would be off")
        return
    if parse_birth_date(body) is None:
        c.problems.append("no birth date the biorhythms can read (DD.MM.YYYY on its own line, as in the release's file)")
    if parse_cycle_anchor(body) is None:
        c.problems.append("no cycle anchor the hormonal cycle can read (day 1 as DD.MM.YYYY, as in the release's file)")


def _lines(text: str, c: Check) -> list[str]:
    from core.nudge import parse_nudges

    lines = parse_nudges(text)
    c.found = _count(len(lines), "line")
    if not lines:
        c.problems.append("only comments and empty lines are left — there would be nothing to pick from")
    return lines


def _seeds(text: str, c: Check) -> None:
    from core.thoughts import parse_directive

    bad = [line for line in _lines(text, c) if parse_directive(line) is None]
    for line in bad[:5]:
        c.problems.append(f"`{line[:60]}` is not a directive of hers — a line is `%name topic`")
    if len(bad) > 5:
        c.problems.append(f"and {len(bad) - 5} more such lines")


def _nudges(text: str, c: Check) -> None:
    _lines(text, c)


def _voice_tags(text: str, c: Check) -> None:
    from core.voice_tags import TAG_RE

    tags = {m.group(1).lower() for m in TAG_RE.finditer(text)}
    c.found = _count(len(tags), "tag")
    if not tags:
        c.problems.append("no tag left — a tag is a direction in square brackets, like [laughs]")


def _room(text: str, c: Check) -> None:
    from core.space import parse_room_rule

    body = parse_room_rule(text)
    c.found = _count(len([p for p in body.split("\n\n") if p.strip()]), "paragraph")
    if not body:
        c.problems.append("only comment lines are left — the room's prompt would have no rule")


_CHECKS: dict[str, Callable[[str, Check], None]] = {
    "core/canon/lili.md": _canon, "core/inner_voice.md": _inner_voice, "core/styles.md": _styles,
    "core/closeness.md": _closeness, "core/voice_tags.md": _voice_tags, "core/natal.md": _natal,
    "core/think_seeds.md": _seeds, "core/think_seeds2.md": _seeds, "core/nudges.md": _nudges,
    "core/agora_room.md": _room, "core/agora_initiative.md": _room, "core/emoji.md": _emoji,
}
_HEADED = ("core/canon/lili.md", "core/inner_voice.md")  # a `#` line is a heading of the text, not a comment


def check(path: str, text: str) -> Check:
    """What the loader of the allowlisted ``path`` makes of ``text``."""
    from core.placeholders import PLACEHOLDER_NAMES, placeholders_in

    if path not in BY_PATH:
        raise ValueError(f"{path!r} is not one of her editable texts")
    c = Check()
    if not text.strip():
        c.problems.append("the file is empty")
        return c
    if (size := len(text.encode("utf-8"))) > TEXT_MAX_BYTES:
        c.problems.append(f"{size // 1024} KB — a text of hers is at most {TEXT_MAX_BYTES // 1024} KB")
        return c
    if "\0" in text:
        c.problems.append("the text holds a NUL character")
        return c
    _CHECKS[path](text, c)
    if path not in _HEADED:  # their `#` lines are comments, never read
        text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    unknown = sorted(placeholders_in(text) - PLACEHOLDER_NAMES)
    if unknown:
        c.warnings.append(f"unknown placeholder {', '.join('{' + n + '}' for n in unknown)} — it stays as written")
    return c


# --- is it read? ---------------------------------------------------------------------------------------------------


def unread(path: str, cfg: Any, rows: Any = ()) -> str | None:
    """Why the instance configured by ``cfg`` (a :class:`core.config.Config`) doesn't read ``path`` now, or ``None``
    when it does. ``rows`` — its merged schedule rows (dicts), for the seeds files."""
    from core.voice_tags import renders_tags

    f = BY_PATH[path]
    seeds = path in ("core/think_seeds.md", "core/think_seeds2.md")
    if f.config_field is not None and not (seeds and cfg.scheduler):  # a row names its seeds file itself
        used = Path(getattr(cfg, f.config_field))
        if path in getattr(cfg, "authored_named", ()) or used not in {REPO_ROOT / path, resolve(
                path, getattr(cfg, "authored_dir", None))}:
            return f"a setting names another file: {used}"
    off = "{} is off on this instance"
    if path == "core/inner_voice.md":
        for on, key in ((cfg.reasoning, "model.reasoning"), (cfg.inner_voice, "persona.inner_voice")):
            if not on:
                return off.format(key)
    elif path == "core/closeness.md" and not cfg.closeness:
        return off.format("closeness.enabled")
    elif path == "core/natal.md" and not (cfg.mood or cfg.biorhythms or cfg.cycle):  # both cycles start from its dates
        return off.format("mood.enabled")
    elif path == "core/voice_tags.md":
        if not (cfg.telegram_voice or cfg.voice):
            return off.format("telegram.voice")
        if not renders_tags(cfg.voice_model):
            return f"the voice model {cfg.voice_model} doesn't perform tags"
    elif path == "core/nudges.md":
        if not cfg.idle_nudge:
            return off.format("nudge.enabled")
        if cfg.scheduler:
            return "the scheduler runs instead of the idle nudge (scheduler.enabled)"
    elif seeds:
        if cfg.scheduler:
            if not any(r.get("seeds") == path and r.get("enabled", True) for r in rows if isinstance(r, dict)):
                return "no schedule row that is on names it"
        elif path == "core/think_seeds2.md":
            return off.format("scheduler.enabled")
        elif not cfg.thoughts:
            return off.format("thoughts.enabled")
    elif path in ("core/agora_room.md", "core/agora_initiative.md"):
        if not cfg.agora:
            return off.format("agora.enabled")
        if path == "core/agora_initiative.md" and not cfg.agora_initiative:
            return off.format("agora.initiative")
    return None
