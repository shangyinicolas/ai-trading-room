"""Refresh the track record: sync calls, fetch opens, score, save a snapshot."""

import asyncio
import logging
from collections.abc import Collection
from typing import Protocol

import pandas as pd

from core.calendar import TradingCalendar
from core.clock import Clock
from core.settings import UniverseSettings
from mcp_servers.data.models import Bars, Unavailable
from meeting.store import MeetingStore
from trackrecord.ledger import build_calls
from trackrecord.models import TrackRecord
from trackrecord.scoring import BENCHMARK, score

logger = logging.getLogger(__name__)

_NY = "America/New_York"
_MAX_DAYS = 300
_MARGIN_DAYS = 40


def absolute_symbols_for(universe: UniverseSettings | None) -> frozenset[str]:
    """SPY, the broad index ETFs and the inverse ETFs: scored on their own move."""
    if universe is None:
        return frozenset({BENCHMARK})
    return frozenset({BENCHMARK, *universe.etfs_in("index"), *universe.inverse_etfs})


class BarSource(Protocol):
    async def bars(self, symbol: str, days: int) -> Bars | Unavailable: ...


class TrackRecordService:
    def __init__(
        self,
        store: MeetingStore,
        prices: BarSource,
        *,
        calendar: TradingCalendar,
        clock: Clock,
        absolute_symbols: Collection[str] = (BENCHMARK,),
    ) -> None:
        self._absolute = tuple(absolute_symbols)
        self._store = store
        self._prices = prices
        self._calendar = calendar
        self._clock = clock

    async def refresh(self) -> TrackRecord | None:
        speeches, decisions = await self._store.track_record_sources()
        await self._store.upsert_calls(build_calls(speeches, decisions, self._calendar))
        calls = await self._store.calls()
        now = self._clock.now()
        if not calls:
            return await self._save(score([], pd.DataFrame(), computed_at=now))

        today = self._calendar.ny_date(now)
        days = min(
            _MAX_DAYS, (today - min(c.entry_day for c in calls)).days + _MARGIN_DAYS
        )
        symbols = sorted({c.symbol for c in calls} | {BENCHMARK})
        columns: dict[str, pd.Series] = {}
        skipped: list[str] = []
        for symbol in symbols:
            answer = await self._prices.bars(symbol, days)
            if isinstance(answer, Unavailable):
                if symbol == BENCHMARK:
                    logger.warning(
                        "track record skipped: no %s prices (%s)",
                        BENCHMARK,
                        answer.reason,
                    )
                    return None
                skipped.append(symbol)
                continue
            columns[symbol] = pd.Series(
                {
                    pd.Timestamp(bar.day, tz=_NY): float(bar.open_usd)
                    for bar in answer.bars
                }
            ).sort_index()
        if skipped:
            logger.info("track record skipped symbols without prices: %s", skipped)
        opens = pd.DataFrame(columns).sort_index()
        scored = [c for c in calls if c.symbol not in skipped]
        record = await asyncio.to_thread(
            score,
            scored,
            opens,
            computed_at=now,
            skipped_symbols=skipped,
            absolute_symbols=self._absolute,
        )
        return await self._save(record)

    async def _save(self, record: TrackRecord) -> TrackRecord:
        await self._store.save_track_record(
            record.computed_at, record.model_dump(mode="json")
        )
        return record
