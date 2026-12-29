"""Token-usage ledger + estimated-cost report (per session → ``.lumi/``).

The core accumulates token usage across every model call (replies + background thinks/mood/
summaries) in :class:`~core.agent.UsageTotals`. This module turns the **per-session delta** of those
totals into a durable ledger (``.lumi/usage-ledger.jsonl``, one row per closed session) and renders a
human-readable markdown report (``.lumi/usage-report.md``) aggregated by **month / week / day /
session**, with an **estimated cost** from Anthropic list prices.

Costs are estimates: list prices, cache-read at 10 % of input, cache-write at 1.25× (5m TTL) or 2×
(1h TTL). They track real spend closely but are not a billing source of truth.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

# --- pricing (USD per 1,000,000 tokens) — v2.10: data in core/pricing.yaml ---------------------------------
PRICING_PATH = Path(__file__).resolve().parent / "pricing.yaml"

# The multipliers for cached input (core/pricing.yaml `cache:`), relative to the model's input price.
_CACHE = {"read": 0.10, "write_5m": 1.25, "write_1h": 2.0}


@dataclass(frozen=True)
class ModelPricing:
    """Per-1M-token list prices for one model. Cache prices are derived from ``input``."""

    input: float
    output: float

    @property
    def cache_read(self) -> float:
        return self.input * _CACHE["read"]  # cached input is billed at 10 % of the input rate

    def cache_write(self, ttl: str) -> float:
        return self.input * (_CACHE["write_1h"] if ttl == "1h" else _CACHE["write_5m"])  # 1h 2×, 5m 1.25×


# The table as it was before v2.10 — the fallback when core/pricing.yaml is missing or malformed.
_BUILTIN_PRICING: dict[str, ModelPricing] = {
    "claude-opus-5-6": ModelPricing(4.0, 20.0),
    "claude-opus-4-8": ModelPricing(5.0, 25.0),
    "claude-opus-4-7": ModelPricing(5.0, 25.0),
    "claude-opus-4-6": ModelPricing(5.0, 25.0),
    "claude-opus-4-5": ModelPricing(5.0, 25.0),
    "claude-sonnet-4-6": ModelPricing(3.0, 15.0),
    "claude-sonnet-4-5": ModelPricing(3.0, 15.0),
    "claude-haiku-4-5": ModelPricing(1.0, 5.0),
    # v1.6.3 LUMI-206: Gemini list prices — without these every gemini call cost the OPUS-tier
    # default estimate, wildly overstating the (all-Gemini) voice mode in the ledger and /usage.
    # Order matters for the prefix match: the more specific id first (flash-lite before flash).
    "gemini-3.1-pro": ModelPricing(2.0, 12.0),
    "gemini-3.7-flash": ModelPricing(0.75, 3.75),
    "gemini-3.6-flash": ModelPricing(0.75, 3.75),
    "gemini-3.5-flash": ModelPricing(1.5, 9.0),
    "gemini-2.5-flash-lite": ModelPricing(0.10, 0.40),
    "gemini-2.5-flash": ModelPricing(0.30, 2.50),
}
_BUILTIN_DEFAULT = ModelPricing(5.0, 25.0)  # unknown model → an opus-tier estimate


def load_pricing(path: Path = PRICING_PATH) -> tuple[dict[str, ModelPricing], ModelPricing, dict[str, float]]:
    """``(models, default, cache multipliers)`` from ``core/pricing.yaml``; a missing or malformed file → the
    built-in table (logged), never a crash."""
    import logging

    try:
        import yaml

        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        models = {str(k).strip().lower(): ModelPricing(float(v["input"]), float(v["output"]))
                  for k, v in data["models"].items()}
        default = ModelPricing(float(data["default"]["input"]), float(data["default"]["output"]))
        cache = {k: float(data.get("cache", {}).get(k, v)) for k, v in _CACHE.items()}
        if not models:
            raise ValueError("no models")
        return models, default, cache
    except Exception as exc:  # noqa: BLE001 — any unreadable/malformed file: the built-in table holds
        logging.getLogger("lumi.usage").warning("%s unusable (%s) — the built-in prices hold", path, exc)
        return dict(_BUILTIN_PRICING), _BUILTIN_DEFAULT, dict(_CACHE)


PRICING, _DEFAULT_PRICING, _loaded_cache = load_pricing()
_CACHE.update(_loaded_cache)


def pricing_for(model: str) -> ModelPricing:
    """Best-effort price lookup: exact id, then prefix (handles date/``[1m]``/``-preview``
    suffixes), then family."""
    m = (model or "").strip().lower()
    if m in PRICING:
        return PRICING[m]
    for key, price in PRICING.items():
        if m.startswith(key):
            return price
    if "haiku" in m:
        return PRICING["claude-haiku-4-5"]
    if "sonnet" in m:
        return PRICING["claude-sonnet-4-6"]
    if "flash-lite" in m:
        return PRICING["gemini-2.5-flash-lite"]
    if "flash" in m:
        return PRICING["gemini-2.5-flash"]
    return _DEFAULT_PRICING


# --- v5.1 (LUMI-341): the paid units that aren't tokens (core/pricing.yaml `units:`) -------------------------
@dataclass(frozen=True)
class UnitPrice:
    """USD per ``size`` units of ``per`` (``chars``, ``audio_s``, ``images``, ``requests``) for one provider · service,
    optionally one model (matched as a prefix) and one mode (``stream`` / ``batch``)."""

    provider: str
    service: str
    per: str
    size: float
    usd: float
    model: str = ""
    mode: str = ""


def load_unit_prices(path: Path = PRICING_PATH) -> list[UnitPrice]:
    """The ``units:`` rows of ``core/pricing.yaml``; a missing or malformed section → ``[]`` (every unit "not
    priced"), never a crash. A malformed row is skipped."""
    import logging

    try:
        import yaml

        rows = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("units") or []
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("lumi.usage").warning("%s units unusable (%s) — every unit is not priced", path, exc)
        return []
    out: list[UnitPrice] = []
    for row in rows if isinstance(rows, list) else []:
        try:
            out.append(UnitPrice(provider=str(row["provider"]).strip().lower(), service=str(row["service"]).strip(),
                                 per=str(row["per"]).strip(), size=float(row["size"]), usd=float(row["usd"]),
                                 model=str(row.get("model") or "").strip().lower(),
                                 mode=str(row.get("mode") or "").strip().lower()))
        except (KeyError, TypeError, ValueError):
            continue
    return out


UNIT_PRICES = load_unit_prices()


def unit_price(provider: str, service: str, model: str = "", mode: str = "",
               prices: list[UnitPrice] | None = None) -> UnitPrice | None:
    """The price row of a paid unit, or ``None`` — "not priced", never guessed. A row with a model matches a model
    that starts with it (the longest wins); a row without one matches any model; a row with a mode matches only it."""
    prov, mdl, md = (provider or "").strip().lower(), (model or "").strip().lower(), (mode or "").strip().lower()
    best: UnitPrice | None = None
    for row in UNIT_PRICES if prices is None else prices:
        if row.provider != prov or row.service != service:
            continue
        if row.mode and row.mode != md:
            continue
        if row.model and not mdl.startswith(row.model):
            continue
        if best is None or len(row.model) > len(best.model) or (len(row.model) == len(best.model) and row.mode):
            best = row
    return best


def media_cost(record: dict, prices: list[UnitPrice] | None = None) -> float | None:
    """The estimated USD of one media-ledger record, or ``None`` when its unit is not priced. Only an ``ok`` record
    costs (a failed call → ``0.0``); a web lookup adds its reported tokens at its model's token price."""
    if str(record.get("outcome", "")) != "ok":
        return 0.0
    units = record.get("units") or {}
    row = unit_price(str(record.get("provider", "")), str(record.get("service", "")), str(record.get("model", "")),
                     str(record.get("mode", "")), prices)
    if row is None or row.size <= 0:
        return None
    amount = units.get(row.per)
    if not isinstance(amount, (int, float)):
        return None
    cost = float(amount) / row.size * row.usd
    if record.get("service") == "search":
        p = pricing_for(str(record.get("model", "")))
        cost += (float(units.get("input") or 0) * p.input + float(units.get("output") or 0) * p.output) / 1_000_000
    return cost


# --- the per-session record ----------------------------------------------------------------------


@dataclass
class UsageRecord:
    """One closed session's token usage (the delta of the running totals over that session)."""

    session_id: str
    user_id: str
    model: str
    started_at: str
    ended_at: str
    turns: int
    input: int
    output: int
    cache_read: int
    cache_write: int
    cache_ttl: str = "5m"

    @property
    def total_tokens(self) -> int:
        return self.input + self.output + self.cache_read + self.cache_write

    @property
    def cost_usd(self) -> float:
        p = pricing_for(self.model)
        return (
            self.input * p.input
            + self.output * p.output
            + self.cache_read * p.cache_read
            + self.cache_write * p.cache_write(self.cache_ttl)
        ) / 1_000_000


# --- ledger I/O (append-only JSONL) --------------------------------------------------------------


def append_record(path: str | Path, record: UsageRecord) -> None:
    """Append one record to the JSONL ledger (creates the file/dir if needed)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")


def load_records(path: str | Path) -> list[UsageRecord]:
    """Read every record from the ledger (skips blank/corrupt lines; missing file → ``[]``)."""
    p = Path(path)
    if not p.is_file():
        return []
    out: list[UsageRecord] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
            out.append(UsageRecord(**{k: data[k] for k in _FIELDS if k in data}))
        except (json.JSONDecodeError, TypeError, KeyError):
            continue
    return out


_FIELDS = (
    "session_id", "user_id", "model", "started_at", "ended_at",
    "turns", "input", "output", "cache_read", "cache_write", "cache_ttl",
)


# --- report rendering ----------------------------------------------------------------------------


def _period_keys(iso_ts: str) -> tuple[str, str, str]:
    """(month ``YYYY-MM``, ISO week ``YYYY-Www``, day ``YYYY-MM-DD``) for a record's start time."""
    try:
        d = datetime.fromisoformat(iso_ts).date()
    except (ValueError, TypeError):
        return ("unknown", "unknown", "unknown")
    iso = d.isocalendar()
    return (f"{d.year:04d}-{d.month:02d}", f"{iso[0]:04d}-W{iso[1]:02d}", d.isoformat())


def _fmt_int(n: int) -> str:
    return f"{n:,}"


def _fmt_cost(c: float) -> str:
    return f"${c:,.4f}" if c < 1 else f"${c:,.2f}"


@dataclass
class _Agg:
    sessions: int = 0
    turns: int = 0
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    total: int = 0
    cost: float = 0.0

    def add(self, r: UsageRecord) -> None:
        self.sessions += 1
        self.turns += r.turns
        self.input += r.input
        self.output += r.output
        self.cache_read += r.cache_read
        self.cache_write += r.cache_write
        self.total += r.total_tokens
        self.cost += r.cost_usd


def _group(records: list[UsageRecord], which: int) -> dict[str, _Agg]:
    out: dict[str, _Agg] = {}
    for r in records:
        key = _period_keys(r.started_at)[which]
        out.setdefault(key, _Agg()).add(r)
    return out


_PERIOD_HEADER = (
    "| {label} | Sessions | Turns | Input | Output | Cache read | Cache write | Total tokens | Est. cost |\n"
    "|---|--:|--:|--:|--:|--:|--:|--:|--:|"
)


def _period_table(label: str, groups: dict[str, _Agg]) -> str:
    rows = [_PERIOD_HEADER.format(label=label)]
    for key in sorted(groups, reverse=True):  # most recent first
        a = groups[key]
        rows.append(
            f"| {key} | {a.sessions} | {_fmt_int(a.turns)} | {_fmt_int(a.input)} | "
            f"{_fmt_int(a.output)} | {_fmt_int(a.cache_read)} | {_fmt_int(a.cache_write)} | "
            f"{_fmt_int(a.total)} | {_fmt_cost(a.cost)} |"
        )
    return "\n".join(rows)


def _cost_breakdown(records: list[UsageRecord]) -> str:
    """Per-bucket cost table (input / output / cache read / cache write) + the net cache benefit.

    Each bucket's cost is summed per record at that record's model price (so mixed models are exact);
    the rate column shows the blended $/1M. The cache **saves** money when read-savings > write-cost.
    """
    cost = {"input": 0.0, "output": 0.0, "cache read": 0.0, "cache write": 0.0}
    tok = {"input": 0, "output": 0, "cache read": 0, "cache write": 0}
    read_at_full = 0.0  # what the cache-read tokens would have cost at the full input rate
    for r in records:
        p = pricing_for(r.model)
        cost["input"] += r.input * p.input
        cost["output"] += r.output * p.output
        cost["cache read"] += r.cache_read * p.cache_read
        cost["cache write"] += r.cache_write * p.cache_write(r.cache_ttl)
        read_at_full += r.cache_read * p.input
        tok["input"] += r.input
        tok["output"] += r.output
        tok["cache read"] += r.cache_read
        tok["cache write"] += r.cache_write
    cost = {k: v / 1_000_000 for k, v in cost.items()}
    read_at_full /= 1_000_000
    grand = sum(cost.values()) or 1.0

    rows = [
        "## Cost breakdown\n",
        "| Bucket | Tokens | Rate /1M | Cost | Share |\n|---|--:|--:|--:|--:|",
    ]
    for bucket in ("input", "output", "cache read", "cache write"):
        t, c = tok[bucket], cost[bucket]
        rate = f"${(c / t * 1_000_000):,.2f}" if t else "—"
        rows.append(f"| {bucket} | {_fmt_int(t)} | {rate} | {_fmt_cost(c)} | {c / grand * 100:.0f}% |")

    net = (read_at_full - cost["cache read"]) - cost["cache write"]
    rows.append(
        f"\n> Caching **saved ~{_fmt_cost(net)} net** here — the cache reads would have cost "
        f"{_fmt_cost(read_at_full)} at the full input rate but cost {_fmt_cost(cost['cache read'])} "
        f"cached, against {_fmt_cost(cost['cache write'])} in cache writes.\n"
    )
    return "\n".join(rows)


def render_report(records: list[UsageRecord], *, generated_at: str, recent_sessions: int = 50) -> str:
    """Render the full markdown usage report from the ledger records."""
    total = _Agg()
    for r in records:
        total.add(r)

    out: list[str] = []
    out.append("# Lumi — token usage & estimated cost\n")
    out.append(f"_Generated {generated_at} · {len(records)} sessions logged._\n")

    out.append("## Overall\n")
    out.append(
        f"- **Estimated cost:** **{_fmt_cost(total.cost)}**\n"
        f"- **Total tokens:** {_fmt_int(total.total)} "
        f"(input {_fmt_int(total.input)} · output {_fmt_int(total.output)} · "
        f"cache read {_fmt_int(total.cache_read)} · cache write {_fmt_int(total.cache_write)})\n"
        f"- **Sessions:** {total.sessions} · **User turns:** {_fmt_int(total.turns)}\n"
    )
    out.append(
        "> Costs are **estimates** from Anthropic list prices "
        "(cache read = 10% of input; cache write = 1.25× at 5m TTL, 2× at 1h TTL). "
        "Not a billing source of truth.\n"
    )

    out.append(_cost_breakdown(records))

    out.append("## By month\n" + _period_table("Month", _group(records, 0)) + "\n")
    out.append("## By week (ISO)\n" + _period_table("Week", _group(records, 1)) + "\n")
    out.append("## By day\n" + _period_table("Day", _group(records, 2)) + "\n")

    out.append(f"## Recent sessions (last {recent_sessions})\n")
    out.append(
        "| Started | Session | Model | Turns | Input | Output | Cache read | Cache write | "
        "Total | Est. cost |\n|---|---|---|--:|--:|--:|--:|--:|--:|--:|"
    )
    for r in sorted(records, key=lambda r: r.started_at, reverse=True)[:recent_sessions]:
        started = r.started_at[:16].replace("T", " ")
        out.append(
            f"| {started} | `{r.session_id[:8]}` | {r.model} | {r.turns} | {_fmt_int(r.input)} | "
            f"{_fmt_int(r.output)} | {_fmt_int(r.cache_read)} | {_fmt_int(r.cache_write)} | "
            f"{_fmt_int(r.total_tokens)} | {_fmt_cost(r.cost_usd)} |"
        )

    return "\n".join(out) + "\n"


def write_report(records: list[UsageRecord], path: str | Path, *, generated_at: str) -> None:
    """Render and write the markdown report (creates the dir if needed)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_report(records, generated_at=generated_at), encoding="utf-8")
