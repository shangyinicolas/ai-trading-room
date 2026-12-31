"""Refresh the strategy library: fetch the pool's bars, run the shadow ledger,
rank, save a snapshot."""

import asyncio
import logging
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Protocol

import pandas as pd

from core.calendar import TradingCalendar
from core.clock import Clock
from mcp_servers.data.models import Bars, Unavailable
from meeting.store import MeetingStore
from scheduler.settings import StrategyLabSettings
from strategylab.base import Strategy, col, frame_from_bars
from strategylab.models import StrategyInfo, StrategyLabSnapshot
from strategylab.ranking import Thresholds, rank
from strategylab.simulate import HIT_HORIZON, Market, run
from strategylab.strategies import STRATEGIES

logger = logging.getLogger(__name__)

BENCHMARK = "SPY"
WARMUP_DAYS = 260
"""Sessions before the backtest so every rule is ready; 12-month momentum
needs the most (252)."""
_MARGIN_DAYS = 10
_MAX_DAYS = 2000


class BarSource(Protocol):
    async def bars(self, symbol: str, days: int) -> Bars | Unavailable: ...


def history_days(
    strategies: Sequence[Strategy],
    settings: StrategyLabSettings,
    calendar: TradingCalendar,
    today: date,
) -> int:
    first_live = min(s.live_since for s in strategies)
    live = calendar.trading_days_after(first_live, today)
    return min(_MAX_DAYS, WARMUP_DAYS + settings.backtest_days + live + _MARGIN_DAYS)


def snapshot_of(
    strategies: Sequence[Strategy],
    market: Market,
    settings: StrategyLabSettings,
    *,
    computed_at: datetime,
    price_source: str,
    skipped: Sequence[str],
) -> StrategyLabSnapshot:
    limits = Thresholds(
        min_live_days=settings.min_live_days,
        min_entries=settings.min_entries,
        demote_hit_rate=float(settings.demote_hit_rate),
    )
    results = []
    for strategy in strategies:
        backtest, live = run(
            strategy,
            market,
            cost_bps=float(settings.cost_bps),
            backtest_days=settings.backtest_days,
        )
        results.append((StrategyInfo.of(strategy), backtest, live))
    return StrategyLabSnapshot(
        computed_at=computed_at,
        price_source=price_source,
        cost_bps=float(settings.cost_bps),
        hit_horizon_days=HIT_HORIZON,
        min_live_days=limits.min_live_days,
        min_entries=limits.min_entries,
        demote_hit_rate=limits.demote_hit_rate,
        symbols=sorted(market.frames),
        skipped_symbols=list(skipped),
        strategies=rank(results, limits),
    )


class StrategyLabService:
    def __init__(
        self,
        store: MeetingStore,
        prices: BarSource,
        *,
        pool: Callable[[], Sequence[str]],
        settings: Callable[[], StrategyLabSettings],
        calendar: TradingCalendar,
        clock: Clock,
        strategies: Sequence[Strategy] = STRATEGIES,
        price_source: str = "yfinance",
    ) -> None:
        self._store = store
        self._prices = prices
        self._pool = pool
        self._settings = settings
        self._calendar = calendar
        self._clock = clock
        self._strategies = tuple(strategies)
        self._price_source = price_source

    async def refresh(self) -> StrategyLabSnapshot | None:
        """None when SPY has no prices; the previous snapshot then stays."""
        now = self._clock.now()
        today = self._calendar.ny_date(now)
        settings = self._settings()
        days = history_days(self._strategies, settings, self._calendar, today)
        spy = await self._prices.bars(BENCHMARK, days)
        if isinstance(spy, Unavailable):
            logger.warning(
                "strategy lab skipped: no %s prices (%s)", BENCHMARK, spy.reason
            )
            return None
        frames: dict[str, pd.DataFrame] = {}
        skipped: list[str] = []
        for symbol in dict.fromkeys(self._pool()):
            answer = (
                spy if symbol == BENCHMARK else await self._prices.bars(symbol, days)
            )
            if isinstance(answer, Unavailable) or not answer.bars:
                skipped.append(symbol)
                continue
            frames[symbol] = frame_from_bars(answer.bars)
        if skipped:
            logger.info("strategy lab skipped symbols without prices: %s", skipped)
        market = Market(frames=frames, spy_open=col(frame_from_bars(spy.bars), "open"))
        snapshot = await asyncio.to_thread(
            snapshot_of,
            self._strategies,
            market,
            settings,
            computed_at=now,
            price_source=self._price_source,
            skipped=skipped,
        )
        await self._store.save_strategy_snapshot(
            snapshot.computed_at, snapshot.model_dump(mode="json")
        )
        return snapshot
