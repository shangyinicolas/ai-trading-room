"""BLS release calendar: a heads-up before high-impact releases.

The iCalendar file lists when each release comes out. This source fetches it
every few hours and, once a high-impact release is within ``lead`` of its start,
emits one calendar item for it (once per release).
"""

import asyncio
import logging
from datetime import datetime, timedelta

from core.clock import Clock
from newswatch.fetch import Fetcher
from newswatch.models import Category, NewsItem
from newswatch.parsers import CalendarEvent, heads_up_due, parse_ics
from newswatch.sources.base import Sink, Sleeper, SourceHealth

logger = logging.getLogger(__name__)

BLS_CALENDAR_URL = "https://www.bls.gov/schedule/news_release/bls.ics"
TICK_S = 30.0


class BlsCalendarSource:
    name = "bls"

    def __init__(
        self,
        fetcher: Fetcher,
        clock: Clock,
        *,
        refresh_minutes: int,
        lead_minutes: int,
        high_impact: tuple[str, ...],
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        self.health = SourceHealth(name=self.name)
        self._fetcher = fetcher
        self._clock = clock
        self._refresh = timedelta(minutes=refresh_minutes)
        self._lead = timedelta(minutes=lead_minutes)
        self._high_impact = tuple(term.lower() for term in high_impact)
        self._sleep = sleep
        self._events: list[CalendarEvent] = []
        self._fetched_at: datetime | None = None
        self._announced: set[str] = set()

    def _is_high_impact(self, event: CalendarEvent) -> bool:
        title = event.title.lower()
        return any(term in title for term in self._high_impact)

    async def _refresh_if_due(self) -> None:
        now = self._clock.now()
        if self._fetched_at is not None and now - self._fetched_at < self._refresh:
            return
        result = await self._fetcher.get(BLS_CALENDAR_URL)
        self._events = [e for e in parse_ics(result.body) if self._is_high_impact(e)]
        self._fetched_at = now
        self.health.ok(now)

    def next_release(self, now: datetime | None = None) -> CalendarEvent | None:
        """The earliest known high-impact release starting after ``now`` (the
        clock's time by default); None before the first fetch or when none is
        listed. Read-only: it announces nothing."""
        moment = now if now is not None else self._clock.now()
        upcoming = [e for e in self._events if e.starts_at > moment]
        return min(upcoming, key=lambda e: e.starts_at, default=None)

    def due_items(self) -> list[NewsItem]:
        now = self._clock.now()
        items: list[NewsItem] = []
        for event in self._events:
            key = f"{event.uid}:{event.starts_at.isoformat()}"
            if key in self._announced or not heads_up_due(event, now, self._lead):
                continue
            self._announced.add(key)
            minutes = max(1, round((event.starts_at - now).total_seconds() / 60))
            items.append(
                NewsItem(
                    item_id=f"{self.name}:{key}"[:200],
                    source=self.name,
                    category=Category.CALENDAR,
                    headline=f"{event.title} release in {minutes} minutes",
                    url=None,
                    published_at=now,
                    fetched_at=now,
                    official=True,
                )
            )
        return items

    async def run(self, sink: Sink) -> None:
        while True:
            await self._refresh_if_due()
            items = self.due_items()
            if items:
                self.health.saw(items)
                await sink(items)
            await self._sleep(TICK_S)
