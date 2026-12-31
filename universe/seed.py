"""Generate the consideration list by rules, without an LLM.

Broad-market ETFs always; the strongest sector ETFs by 20-day return against
SPY; haven ETFs when breadth is weak or unknown; and the strongest stocks of
those sectors that trade above their 50-day average.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from core.settings import UniverseSettings
from mcp_servers.data.breadth_source import BreadthScore
from mcp_servers.data.indicators import sma
from mcp_servers.data.models import Bars, Unavailable

_BENCHMARK = "SPY"


class SeedData(Protocol):
    async def bars(self, symbol: str, days: int) -> Bars | Unavailable: ...

    async def breadth(self) -> BreadthScore | Unavailable: ...


@dataclass(frozen=True)
class SectorStrength:
    symbol: str
    excess: Decimal
    """20-day return minus SPY's, or the plain return when SPY has no data."""
    versus_spy: bool


@dataclass(frozen=True)
class SeedResult:
    entries: tuple[tuple[str, str], ...]
    """(symbol, reason) in list order."""
    breadth: float | None
    missing: tuple[str, ...]
    """Symbols skipped for lack of data."""


def _days(universe: UniverseSettings) -> int:
    rules = universe.seed
    return max(rules.trend_sma_days, rules.return_days + 1) * 2


def _closes(answer: Bars | Unavailable) -> list[Decimal] | None:
    if isinstance(answer, Unavailable) or not answer.bars:
        return None
    return [bar.close_usd for bar in answer.bars]


def _return(closes: Sequence[Decimal], days: int) -> Decimal | None:
    if len(closes) <= days or closes[-1 - days] == 0:
        return None
    return closes[-1] / closes[-1 - days] - 1


async def _all_closes(
    data: SeedData, symbols: Sequence[str], days: int
) -> dict[str, list[Decimal] | None]:
    answers = await asyncio.gather(*(data.bars(s, days) for s in symbols))
    return {s: _closes(a) for s, a in zip(symbols, answers, strict=True)}


def _rank_sectors(
    universe: UniverseSettings, closes: dict[str, list[Decimal] | None]
) -> list[SectorStrength]:
    days = universe.seed.return_days
    spy = closes.get(_BENCHMARK)
    benchmark = None if spy is None else _return(spy, days)
    ranked: list[SectorStrength] = []
    for etf in universe.etfs_in("sector"):
        series = closes.get(etf)
        change = None if series is None else _return(series, days)
        if change is None:
            continue
        excess = change if benchmark is None else change - benchmark
        ranked.append(SectorStrength(etf, excess, benchmark is not None))
    order = {s: i for i, s in enumerate(universe.etfs_in("sector"))}
    return sorted(ranked, key=lambda s: (-s.excess, order[s.symbol]))


async def sector_strength(
    universe: UniverseSettings, data: SeedData
) -> list[SectorStrength]:
    """Sector ETFs, strongest first."""
    symbols = [_BENCHMARK, *universe.etfs_in("sector")]
    return _rank_sectors(universe, await _all_closes(data, symbols, _days(universe)))


def _pct(value: Decimal) -> str:
    return f"{value * 100:+.1f}%"


def _sector_name(universe: UniverseSettings, etf: str) -> str:
    return universe.etfs[etf].name or etf


async def build_seed(universe: UniverseSettings, data: SeedData) -> SeedResult:
    rules = universe.seed
    days = _days(universe)
    symbols = list(dict.fromkeys([_BENCHMARK, *universe.list_pool()]))
    closes_task = _all_closes(data, symbols, days)
    breadth_answer, closes = await asyncio.gather(data.breadth(), closes_task)
    breadth = None if isinstance(breadth_answer, Unavailable) else breadth_answer.score
    missing = [s for s in universe.list_pool() if closes.get(s) is None]

    entries: list[tuple[str, str]] = []
    for symbol in rules.always:
        if closes.get(symbol) is not None:
            entries.append((symbol, "Broad index, always watched"))

    ranked = _rank_sectors(universe, closes)
    top = ranked[: rules.top_sectors]
    for place, sector in enumerate(top, start=1):
        name = _sector_name(universe, sector.symbol)
        days_text = f"{name} sector, {rules.return_days} days:"
        if sector.versus_spy:
            why = f"{days_text} {_pct(sector.excess)} against SPY, rank {place}"
        else:
            why = f"{days_text} {_pct(sector.excess)}, rank {place} (no SPY data)"
        entries.append((sector.symbol, why))

    if breadth is None or breadth < rules.havens_below_breadth:
        why = (
            "Market breadth is missing, so havens are added"
            if breadth is None
            else f"Market breadth {breadth:.1f} is below "
            f"{rules.havens_below_breadth:.0f}, so havens are added"
        )
        for haven in universe.etfs_in("haven"):
            if closes.get(haven) is not None:
                entries.append((haven, why))

    picks: list[tuple[Decimal, str, str]] = []
    for sector in top:
        candidates: list[tuple[Decimal, str]] = []
        for stock in universe.stocks:
            series = closes.get(stock)
            if universe.sector_of(stock) != sector.symbol or series is None:
                continue
            average = sma(series, rules.trend_sma_days)
            change = _return(series, rules.return_days)
            if average is None or change is None or series[-1] <= average:
                continue
            candidates.append((change, stock))
        candidates.sort(key=lambda c: -c[0])
        for change, stock in candidates[: rules.stocks_per_sector]:
            picks.append((change, stock, sector.symbol))
    picks.sort(key=lambda p: -p[0])
    for change, stock, sector in picks[: rules.max_stocks]:
        name = _sector_name(universe, sector)
        entries.append(
            (
                stock,
                f"Strong {name} sector: {_pct(change)} in {rules.return_days} days, "
                f"above its {rules.trend_sma_days}-day average",
            )
        )

    first: dict[str, str] = {}
    for symbol, why in entries:
        first.setdefault(symbol, why)
    return SeedResult(tuple(first.items()), breadth, tuple(missing))
