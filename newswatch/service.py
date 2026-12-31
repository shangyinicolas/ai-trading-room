"""The news monitor loop: sources in, triage and the waker out.

Runs as asyncio tasks inside the backend. Every source has its own supervised
task, so one failing source never reaches another; the pipeline task catches
everything per item, so one bad item never stops the rest.
"""

import asyncio
import contextlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from core.clock import Clock
from newswatch.briefing import Briefing
from newswatch.earnings import WatchProvider
from newswatch.hub import Candidate, NewsHub
from newswatch.models import Alert, NewsItem
from newswatch.parsers import CalendarEvent
from newswatch.rules import OFFICIAL_CATEGORIES, WatchSets
from newswatch.settings import NewsWatchSettings
from newswatch.sources.base import NewsSource, SourceHealth, source_off, supervise
from newswatch.sources.bls import BlsCalendarSource
from newswatch.store import NewsStore
from newswatch.triage import Triage
from newswatch.waker import Waker

logger = logging.getLogger(__name__)


@dataclass
class Stats:
    received: int = 0
    passed_filter: int = 0
    rated_by_model: int = 0
    rated_by_rules: int = 0
    alerts: int = 0
    dropped_queue_full: int = 0


class CachedWatch:
    """Wraps a watch provider so a burst of items asks the broker once."""

    def __init__(self, inner: WatchProvider, clock: Clock, ttl_s: float = 60.0) -> None:
        self._inner = inner
        self._clock = clock
        self._ttl = timedelta(seconds=ttl_s)
        self._value: WatchSets | None = None
        self._at: datetime | None = None

    async def __call__(self) -> WatchSets:
        now = self._clock.now()
        if self._value is None or self._at is None or now - self._at > self._ttl:
            try:
                self._value = await self._inner()
            except Exception:
                logger.exception("could not read holdings; using the last watch sets")
                if self._value is None:
                    self._value = WatchSets()
            self._at = now
        return self._value


class NewsWatch:
    def __init__(
        self,
        *,
        settings: NewsWatchSettings,
        sources: Sequence[NewsSource],
        off: Sequence[SourceHealth],
        hub: NewsHub,
        triage: Triage,
        waker: Waker,
        store: NewsStore,
        watch: WatchProvider,
        clock: Clock,
        briefing: Briefing | None = None,
    ) -> None:
        self._briefing = briefing
        self.settings = settings
        self._sources = list(sources)
        self._off = list(off)
        self._hub = hub
        self._triage = triage
        self._waker = waker
        self._store = store
        self._watch = watch
        self._clock = clock
        self._queue: asyncio.Queue[Candidate] = asyncio.Queue(settings.queue_size)
        self._tasks: list[asyncio.Task[None]] = []
        self.stats = Stats()

    def health(self) -> list[SourceHealth]:
        return [*(source.health for source in self._sources), *self._off]

    def next_release(self, now: datetime | None = None) -> CalendarEvent | None:
        """The next high-impact BLS release after ``now``, if the calendar source
        has fetched its list; read-only."""
        events = [
            event
            for source in self._sources
            if isinstance(source, BlsCalendarSource)
            if (event := source.next_release(now)) is not None
        ]
        return min(events, key=lambda e: e.starts_at, default=None)

    def add_off(self, name: str, note: str) -> None:
        self._off.append(source_off(name, note))

    @property
    def running(self) -> bool:
        return any(not task.done() for task in self._tasks)

    def start(self) -> None:
        if self._tasks:
            return
        for source in self._sources:
            self._tasks.append(
                asyncio.create_task(
                    supervise(
                        source,
                        self.on_items,
                        backoff_start_s=self.settings.backoff_start_s,
                        backoff_max_s=self.settings.backoff_max_s,
                    ),
                    name=f"news-{source.name}",
                )
            )
        self._tasks.append(asyncio.create_task(self._worker(), name="news-triage"))
        self._tasks.append(asyncio.create_task(self._retention(), name="news-purge"))

    def take_over(self, old: "NewsWatch") -> None:
        """Carry the counters and the items still waiting for triage over from
        the monitor this one replaces (a settings change rebuilds it in place)."""
        self.stats = old.stats
        while True:
            try:
                candidate = old._queue.get_nowait()  # pyright: ignore[reportPrivateUsage]
            except asyncio.QueueEmpty:
                return
            try:
                self._queue.put_nowait(candidate)
            except asyncio.QueueFull:
                self.stats.dropped_queue_full += 1

    async def close(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def on_items(self, items: Sequence[NewsItem]) -> None:
        """The sink every source delivers to; never raises into a source."""
        self.stats.received += len(items)
        try:
            candidates = await self._hub.ingest(items)
        except Exception:
            logger.exception("news hub failed on a batch of %s items", len(items))
            return
        self.stats.passed_filter += len(candidates)
        for candidate in candidates:
            try:
                self._queue.put_nowait(candidate)
            except asyncio.QueueFull:
                self.stats.dropped_queue_full += 1

    async def process(self, candidates: Sequence[Candidate]) -> list[Alert]:
        """Rate a batch, store the verdicts and let the waker act; never raises."""
        alerts: list[Alert] = []
        try:
            watch = await self._watch()
            rated = await self._triage.judge(candidates, watch)
        except Exception:
            logger.exception("news triage failed on a batch")
            return alerts
        for item, verdict in rated:
            if verdict.origin == "llm":
                self.stats.rated_by_model += 1
            else:
                self.stats.rated_by_rules += 1
            try:
                await self._store.set_verdict(item.item_id, verdict)
                alert = await self._waker.consider(item, verdict)
            except Exception:
                logger.exception("news item %s could not be finished", item.item_id)
                continue
            if alert is not None:
                self.stats.alerts += 1
                alerts.append(alert)
        return alerts

    async def _next_batch(self) -> list[Candidate]:
        size = self.settings.triage.batch_size
        batch = [await self._queue.get()]
        first = batch[0]
        urgent = first.decision.priority >= 2 and first.item.category in (
            OFFICIAL_CATEGORIES
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + (0 if urgent else self.settings.triage.batch_wait_s)
        while len(batch) < size:
            remaining = deadline - loop.time()
            try:
                if remaining <= 0:
                    batch.append(self._queue.get_nowait())
                else:
                    batch.append(await asyncio.wait_for(self._queue.get(), remaining))
            except (asyncio.QueueEmpty, TimeoutError):
                break
        return batch

    async def _worker(self) -> None:
        while True:
            batch = await self._next_batch()
            await self.process(batch)

    async def _retention(self) -> None:
        while True:
            try:
                cutoff = self._clock.now() - timedelta(
                    days=self.settings.retention_days
                )
                if self._briefing is not None:
                    await self._briefing.expire()
                removed = await self._store.purge_before(cutoff)
                if removed:
                    logger.info("news retention removed %s old items", removed)
            except Exception:
                logger.exception("news retention failed")
            await asyncio.sleep(self.settings.purge_every_minutes * 60)
