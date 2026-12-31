"""The daily search that adds symbols to the pool (no LLM, rules only).

Candidates come from the S&P 500. A symbol must pass the hard filters (price,
dollar volume, market value, a sector ETF to belong to), then be either an
event (a jump on volume, such as an earnings reaction) or a strength leader
(20-day and 60-day return against SPY both in the top share of the index, above
its 50-day average). Finds are kept for a few days; the list review still only
picks from the pool, and the broker still only buys from it.
"""

import asyncio
import csv
import io
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import httpx

from core.dynamic_pool import DynamicEntry, load_dynamic, save_dynamic
from core.settings import DynamicPoolSettings
from mcp_servers.data.indicators import returns_pct, sma
from mcp_servers.data.models import Bar, Bars
from meeting.entry_plan import entry_plan
from meeting.store import MeetingStore
from universe.consideration import ListAction, current_list

logger = logging.getLogger(__name__)

CONSTITUENTS_URL = (
    "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/"
    "main/data/constituents.csv"
)
CONSTITUENTS_MAX_AGE = timedelta(days=7)
SECTOR_ETF = {
    "Information Technology": "XLK",
    "Communication Services": "XLC",
    "Consumer Discretionary": "XLY",
    "Financials": "XLF",
    "Health Care": "XLV",
    "Consumer Staples": "XLP",
    "Energy": "XLE",
    "Industrials": "XLI",
    "Utilities": "XLU",
    "Materials": "XLB",
    "Real Estate": "XLRE",
}
BENCHMARK = "SPY"
HISTORY_DAYS = 130
MIN_BARS = 61


@dataclass(frozen=True)
class Candidate:
    symbol: str
    sector: str
    kind: str
    reason: str
    score: float


class DynamicSource(Protocol):
    async def constituents(self) -> dict[str, str]:
        """Symbol to sector ETF."""
        ...

    async def bars(self, symbols: Sequence[str]) -> dict[str, Bars]: ...

    async def market_cap_billion(self, symbol: str) -> float | None: ...


def parse_constituents(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for row in csv.DictReader(io.StringIO(text)):
        symbol = row.get("Symbol", "").strip()
        etf = SECTOR_ETF.get(row.get("GICS Sector", "").strip())
        # Share classes (BRK.B) trade under other names at the data vendors.
        if symbol and etf and symbol.isalpha():
            result[symbol] = etf
    return result


def _returns(bars: Bars) -> tuple[float, float] | None:
    closes = [bar.close_usd for bar in bars.bars]
    twenty, sixty = returns_pct(closes, 20), returns_pct(closes, 60)
    if twenty is None or sixty is None:
        return None
    return float(twenty), float(sixty)


def _dollar_volume(bars: Bars) -> float:
    last = bars.bars[-20:]
    return sum(float(b.close_usd) * b.volume for b in last) / len(last)


def screen(
    bars: Mapping[str, Bars],
    sectors: Mapping[str, str],
    rules: DynamicPoolSettings,
    exclude: set[str],
) -> list[Candidate]:
    """Candidates in rank order: events first, then strength leaders."""
    spy = bars.get(BENCHMARK)
    spy_returns = None if spy is None else _returns(spy)
    if spy_returns is None:
        return []
    usable: dict[str, tuple[float, float]] = {}
    for symbol, series in bars.items():
        if symbol in exclude or symbol not in sectors or len(series.bars) < MIN_BARS:
            continue
        if float(series.bars[-1].close_usd) < rules.min_price_usd:
            continue
        if _dollar_volume(series) < rules.min_dollar_volume_million * 1e6:
            continue
        returns = _returns(series)
        if returns is not None:
            usable[symbol] = (returns[0] - spy_returns[0], returns[1] - spy_returns[1])
    if not usable:
        return []
    keep = max(1, round(len(usable) * rules.strength_top_pct / 100))
    top20 = set(sorted(usable, key=lambda s: -usable[s][0])[:keep])
    top60 = set(sorted(usable, key=lambda s: -usable[s][1])[:keep])

    found: list[Candidate] = []
    for symbol, (rs20, rs60) in usable.items():
        series = bars[symbol]
        plan = entry_plan(series)
        closes = [bar.close_usd for bar in series.bars]
        average = sma(closes, 50)
        text = (
            f"{rs20 * 100:+.1f} points against SPY in 20 days, "
            f"{rs60 * 100:+.1f} in 60 days"
        )
        if plan is not None and plan.kind == "event":
            reason = f"Event: {plan.note}; {text}"
            found.append(
                Candidate(symbol, sectors[symbol], "event", reason, 100 + rs20)
            )
        elif (
            symbol in top20
            and symbol in top60
            and average is not None
            and closes[-1] > average
        ):
            reason = f"Leads on strength: {text}, above its 50-day average"
            found.append(
                Candidate(symbol, sectors[symbol], "strength", reason, rs20 + rs60)
            )
    return sorted(found, key=lambda c: -c.score)


def _expiry(today: date, valid_days: int) -> date:
    return today + timedelta(days=-(-valid_days * 7 // 5))  # trading days as calendar


@dataclass(frozen=True)
class RefreshResult:
    entries: tuple[DynamicEntry, ...]
    new: tuple[DynamicEntry, ...]
    screened: int


async def refresh(
    source: DynamicSource,
    rules: DynamicPoolSettings,
    sector_etfs: set[str],
    exclude: set[str],
    today: date,
) -> RefreshResult:
    """Search, filter, and write the pool file. Raises when the data is missing,
    leaving the previous file (and its expiry dates) in place."""
    sectors = await source.constituents()
    symbols = [s for s in sectors if s not in exclude]
    bars = await source.bars([BENCHMARK, *symbols])
    candidates = screen(bars, sectors, rules, exclude)

    chosen: list[Candidate] = []
    for candidate in candidates:
        if len(chosen) >= rules.max_entries:
            break
        cap = await source.market_cap_billion(candidate.symbol)
        if cap is not None and cap >= rules.min_market_cap_billion:
            chosen.append(candidate)
    expires = _expiry(today, rules.valid_days)
    fresh = [
        DynamicEntry(c.symbol, c.sector, c.kind, c.reason, expires) for c in chosen
    ]
    earlier = [
        e
        for e in load_dynamic(rules.file, sector_etfs, today).values()
        if e.symbol not in {f.symbol for f in fresh}
    ]
    entries = [*fresh, *earlier][: rules.max_entries]
    before = set(load_dynamic(rules.file, sector_etfs, today))
    save_dynamic(rules.file, entries, today)
    return RefreshResult(
        tuple(entries),
        tuple(e for e in entries if e.symbol not in before),
        len(bars),
    )


DYNAMIC_SOURCE = "dynamic"


async def sync_list(
    store: MeetingStore,
    entries: Mapping[str, DynamicEntry],
    at: datetime,
    declined_days: int = 10,
) -> tuple[list[str], list[str]]:
    """Put today's finds on the consideration list and take off earlier finds
    that are gone. Returns (added, removed). Symbols someone else put on the
    list (the review, the user, the seed) are left alone, and a find the review
    or the user took off is not put back for ``declined_days``."""
    changes = await store.list_changes()
    listed = {item.symbol for item in current_list(changes)}
    ours: set[str] = set()
    declined: dict[str, datetime] = {}
    for change in changes:
        symbol = change.symbol
        if change.source == DYNAMIC_SOURCE:
            if change.action is ListAction.ADD:
                ours.add(symbol)
            else:
                ours.discard(symbol)
        elif symbol in ours and change.action is ListAction.REMOVE:
            ours.discard(symbol)
            declined[symbol] = change.created_at
        elif symbol in ours:
            ours.discard(symbol)  # someone else listed it: no longer ours to remove
    cutoff = at - timedelta(days=declined_days)
    added: list[str] = []
    for symbol, entry in entries.items():
        if symbol in listed or declined.get(symbol, cutoff) > cutoff:
            continue
        await store.add_list_change(
            symbol, ListAction.ADD, f"Dynamic pool: {entry.reason}", DYNAMIC_SOURCE, at
        )
        added.append(symbol)
    removed: list[str] = []
    for symbol in sorted(listed & ours):
        if symbol not in entries:
            await store.add_list_change(
                symbol,
                ListAction.REMOVE,
                "Dynamic pool entry expired",
                DYNAMIC_SOURCE,
                at,
            )
            removed.append(symbol)
    return added, removed


class YahooSource:
    """The real data: a CSV of S&P 500 members and yfinance for prices."""

    def __init__(self, cache_dir: str = "data") -> None:
        self._cache = Path(cache_dir) / "sp500_constituents.csv"

    async def constituents(self) -> dict[str, str]:
        file = self._cache
        fresh = file.exists() and (
            datetime.now(UTC) - datetime.fromtimestamp(file.stat().st_mtime, UTC)
            < CONSTITUENTS_MAX_AGE
        )
        if not fresh:
            try:
                async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
                    response = await c.get(CONSTITUENTS_URL)
                    response.raise_for_status()
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(response.text, encoding="utf-8")
            except httpx.HTTPError:
                if not file.exists():
                    raise
                logger.warning("S&P 500 list not refreshed; using the cached copy")
        return parse_constituents(file.read_text(encoding="utf-8"))

    async def bars(self, symbols: Sequence[str]) -> dict[str, Bars]:
        return await asyncio.to_thread(_download, list(symbols))

    async def market_cap_billion(self, symbol: str) -> float | None:
        return await asyncio.to_thread(_market_cap, symbol)


def _download(symbols: list[str]) -> dict[str, Bars]:
    import yfinance as yf  # pyright: ignore[reportMissingTypeStubs]

    frame: Any = yf.download(
        symbols,
        period=f"{HISTORY_DAYS * 2}d",
        interval="1d",
        group_by="ticker",
        progress=False,
        threads=True,
        auto_adjust=False,
    )
    now = datetime.now(UTC)
    result: dict[str, Bars] = {}
    for symbol in symbols:
        try:
            rows: Any = frame[symbol].dropna()
        except KeyError:
            continue
        bars = tuple(
            Bar(
                day=index.date(),
                open_usd=Decimal(str(row["Open"])),
                high_usd=Decimal(str(row["High"])),
                low_usd=Decimal(str(row["Low"])),
                close_usd=Decimal(str(row["Close"])),
                volume=int(row["Volume"]),
            )
            for index, row in rows.tail(HISTORY_DAYS).iterrows()
        )
        if bars:
            result[symbol] = Bars(
                symbol=symbol, bars=bars, as_of=now, source="yfinance"
            )
    return result


def _market_cap(symbol: str) -> float | None:
    import yfinance as yf  # pyright: ignore[reportMissingTypeStubs]

    try:
        cap = yf.Ticker(symbol).fast_info["market_cap"]
    except Exception:
        return None
    return None if cap is None else float(cap) / 1e9
