"""Earnings: tag results headlines, and announce near earnings dates."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import Protocol

from core.calendar import TradingCalendar
from core.clock import Clock
from mcp_servers.data.models import Unavailable
from newswatch.models import Category, NewsItem
from newswatch.rules import WatchSets
from newswatch.settings import EarningsSettings
from newswatch.sources.base import Sink, Sleeper, SourceHealth

logger = logging.getLogger(__name__)


class EarningsDates(Protocol):
    async def next_earnings(self, symbol: str) -> date | Unavailable | None: ...


class EarningsClassifier:
    """Marks stock items whose headline reads like a results announcement."""

    def __init__(self, settings: EarningsSettings) -> None:
        self._patterns = [
            re.compile(p, re.IGNORECASE) for p in settings.result_patterns
        ]

    def is_results(self, item: NewsItem) -> bool:
        if not item.symbols:
            return False
        text = f"{item.headline} {item.summary}"
        return any(pattern.search(text) for pattern in self._patterns)

    def classify(self, item: NewsItem) -> NewsItem:
        if item.category is Category.STOCK and self.is_results(item):
            return item.model_copy(update={"category": Category.EARNINGS})
        return item


type WatchProvider = Callable[[], Awaitable[WatchSets]]


def earnings_label(day: date, today: date) -> str | None:
    gap = (day - today).days
    return {0: "today", 1: "tomorrow"}.get(gap)


class EarningsWatch:
    """Emits one calendar item per symbol and date: results are due today or
    tomorrow. Item ids are fixed, so a restart never repeats one."""

    name = "earnings_calendar"

    def __init__(
        self,
        dates: EarningsDates,
        watch: WatchProvider,
        settings: EarningsSettings,
        clock: Clock,
        calendar: TradingCalendar,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        self.health = SourceHealth(name=self.name)
        self._dates = dates
        self._watch = watch
        self._settings = settings
        self._clock = clock
        self._calendar = calendar
        self._sleep = sleep

    async def due_items(self) -> list[NewsItem]:
        now = self._clock.now()
        today = self._calendar.ny_date(now)
        watch = await self._watch()
        items: list[NewsItem] = []
        for symbol in sorted(watch.holdings | watch.listed):
            found = await self._dates.next_earnings(symbol)
            if found is None or isinstance(found, Unavailable):
                continue
            label = earnings_label(found, today)
            if label is None or (label == "tomorrow" and self._settings.days_ahead < 1):
                continue
            items.append(_calendar_item(symbol, found, label, now))
        return items

    async def run(self, sink: Sink) -> None:
        while True:
            items = await self.due_items()
            self.health.ok(self._clock.now())
            if items:
                self.health.saw(items)
                await sink(items)
            await self._sleep(self._settings.check_every_minutes * 60)


def _calendar_item(symbol: str, day: date, label: str, now: datetime) -> NewsItem:
    return NewsItem(
        item_id=f"earnings_calendar:{symbol}:{day.isoformat()}:{label}",
        source="earnings_calendar",
        category=Category.CALENDAR,
        headline=f"{symbol} reports earnings {label} ({day.isoformat()})",
        symbols=(symbol,),
        published_at=now,
        fetched_at=now,
        official=True,
    )
