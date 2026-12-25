"""v5.9 (LUMI-383): how a picture of hers was made and whether she sent it, as far as the v5.1 ledgers say.

Neither ledger names the file she made: ``media-ledger.jsonl`` has the model and the time a picture was ready, and the
file is written right after. So a picture and its record are matched **by time** — the last ``image`` record with the
outcome ``ok`` that ended in the :data:`MADE_WITHIN_S` seconds before the picture's own time (a rename and a copy keep that
time). What she sent to Telegram is named: a ``send_image`` line of ``tools.jsonl`` carries ``path=…``.

A picture older than the ledger, or one no record fits (the owner's upload), is **not recorded** — which is not the same
as "not made by her" or "never shown", and the answer says which it is. Read-only and bounded: the ledgers' last
:data:`LEDGER_READ` bytes, and only the lines that can matter are parsed.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path

from admin import readers as rd
from core.ledgers import MEDIA_LEDGER, TOOLS_LEDGER

MADE_WITHIN_S = 5
LEDGER_READ = 16_000_000
SENT_MAX = 5  # of one picture's sendings, the last ones
_SENT_PATH = re.compile(r"(?:^| )path=(.+?)(?= caption=|$)")


def _records(path: Path, word: str) -> tuple[list[tuple[datetime, dict]], datetime | None]:
    """The ledger's records that hold ``word``, with their times, oldest first, and the time of the first record read."""
    first, out = None, []
    for line in rd.tail_bytes(path, LEDGER_READ).decode("utf-8", errors="replace").split("\n"):
        if first is not None and word not in line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        when = rd._when(rec.get("ts")) if isinstance(rec, dict) else None
        if when is None:
            continue
        first = first or when
        if word in line:
            out.append((when.replace(microsecond=0), rec))  # a picture's own time is to the second
    return sorted(out, key=lambda r: r[0]), first


def described(data: Path, items: Iterable[dict]) -> tuple[list[dict], str | None]:
    """``items`` (of ``GET /v1/images``) each with ``made`` — ``{model, origin, channel}`` or ``None`` —, ``sent`` — the
    times she sent it to Telegram, the last first — and ``recorded``: whether the ledger reaches back to the picture's
    time; and since when it does (``None``: there is no ledger)."""
    images, since = _records(data / MEDIA_LEDGER, '"image"')
    images = [(when, r) for when, r in images if r.get("service") == "image" and r.get("outcome") == "ok"]
    ends = [when for when, _ in images]
    sent: dict[str, list[str]] = {}
    for _, r in _records(data / TOOLS_LEDGER, '"send_image"')[0]:
        found = _SENT_PATH.search(str(r.get("input") or "")) if r.get("tool") == "send_image" and r.get("outcome") == "ok" else None
        if found:
            sent.setdefault(found.group(1), []).append(str(r["ts"]))
    out = []
    for item in items:
        when, made = rd._when(item.get("ts")), None
        if when is not None and (at := bisect_right(ends, when)):
            ended, rec = images[at - 1]
            if when - ended <= timedelta(seconds=MADE_WITHIN_S):
                made = {k: str(rec.get(k) or "") for k in ("model", "origin", "channel")}
        sendings = [ts for path in {item.get("path"), item.get("from")} for ts in sent.get(path, ())]
        out.append(item | {"made": made, "sent": sorted(sendings, reverse=True)[:SENT_MAX],
                           "recorded": since is not None and when is not None and when >= since.replace(microsecond=0)})
    return out, since.isoformat(timespec="seconds") if since else None
