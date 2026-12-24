"""Answer styles — named system-prompt overlays that shape *how* Лілі answers.

A style colors the **form** of a reply — length, structure, expressiveness
(short / explain / emotional / …) — not what she knows. It's injected into the
system prompt like the canon's other overlays. Styles are authored in
``core/styles.md`` (editable). The active style is **per-session** (resets to
``normal`` each session).

A **meta-style** is a preset whose body is an alias line ``= a, b, c`` — choosing
it selects several base styles at once (e.g. ``teacher = explain, eli5, example``).
"""

from __future__ import annotations

import re
from pathlib import Path

# The default style — Лілі's plain answers, with no overlay.
DEFAULT_STYLE = "normal"


def _sections(path: str | Path) -> dict[str, str]:
    """The ``## name`` sections of the file (``{}`` when it is missing)."""
    p = Path(path)
    return _parse_sections(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _parse_sections(text: str) -> dict[str, str]:
    """Parse ``## name`` sections into ``{name: body}`` (``normal``/empty dropped)."""
    sections: dict[str, str] = {}
    name: str | None = None
    buf: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if name is not None:
                sections[name] = "\n".join(buf).strip()
            name = line[3:].strip().lower()
            buf = []
        elif line.startswith("#"):
            continue  # comment / category header
        elif name is not None:
            buf.append(line)
    if name is not None:
        sections[name] = "\n".join(buf).strip()
    return {k: v for k, v in sections.items() if v and k != DEFAULT_STYLE}


def load_styles(path: str | Path) -> dict[str, str]:
    """Base styles ``{name: overlay_text}`` — prose sections only (no meta aliases).

    A missing file yields ``{}`` (styles are optional); only ``normal`` is then
    available.
    """
    return _base(_sections(path))


def parse_styles(text: str) -> dict[str, str]:
    """The base styles in a file's text (v5.6: the panel checks a text before it is a file)."""
    return _base(_parse_sections(text))


def _base(sections: dict[str, str]) -> dict[str, str]:
    return {n: b for n, b in sections.items() if not b.startswith("=")}


def load_meta_styles(path: str | Path) -> dict[str, list[str]]:
    """Meta-styles ``{name: [base style names]}`` — the **first** ``= a, b, c`` line of each
    alias section (a following description line, if any, is ignored here)."""
    return _metas(_sections(path))


def parse_meta_styles(text: str) -> dict[str, list[str]]:
    """The meta-styles in a file's text (v5.6)."""
    return _metas(_parse_sections(text))


def _metas(sections: dict[str, str]) -> dict[str, list[str]]:
    metas: dict[str, list[str]] = {}
    for name, body in sections.items():
        if body.startswith("="):
            alias = body.splitlines()[0]
            metas[name] = [n for n in re.split(r"[\s,+]+", alias[1:].strip()) if n]
    return metas


def load_meta_descriptions(path: str | Path) -> dict[str, str]:
    """Meta-style descriptions ``{name: text}`` — the line(s) AFTER the ``= a, b, c`` alias.

    This concise per-mega description is what rides in the prompt's style palette (the base
    styles themselves are no longer dumped there). Metas without a description are omitted.
    """
    descs: dict[str, str] = {}
    for name, body in _sections(path).items():
        if body.startswith("="):
            desc = "\n".join(body.splitlines()[1:]).strip()
            if desc:
                descs[name] = desc
    return descs
