"""What every news source implements, and the supervisor that keeps it alive.

One source failing never reaches another: the supervisor catches everything a
source raises, records it in the source's health, waits (exponential backoff
with jitter) and starts it again.
"""

import asyncio
import logging
import random
import statistics
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from core.clock import Clock
from newswatch.models import NewsItem

logger = logging.getLogger(__name__)

type Sink = Callable[[Sequence[NewsItem]], Awaitable[None]]
type Sleeper = Callable[[float], Awaitable[None]]

BACKOFF_START_S = 5.0
BACKOFF_MAX_S = 300.0
_MAX_LATENCIES = 200
_MAX_DELIVERED = 5000


@dataclass
class SourceHealth:
    """What the probe, the API and the logs show about one source."""

    name: str
    enabled: bool = True
    note: str = ""
    """Why a source is off or what it is waiting for (no secrets in it)."""
    connected: bool = False
    consecutive_failures: int = 0
    last_ok_at: datetime | None = None
    last_error: str | None = None
    items_seen: int = 0
    newest_item_at: datetime | None = None
    latencies_s: list[float] = field(default_factory=list[float])

    def ok(self, now: datetime) -> None:
        self.connected = True
        self.consecutive_failures = 0
        self.last_ok_at = now
        self.last_error = None

    def failed(self, error: BaseException) -> None:
        self.connected = False
        self.consecutive_failures += 1
        self.last_error = f"{type(error).__name__}: {str(error)[:120]}"

    def saw(self, items: Sequence[NewsItem], *, live: bool = True) -> None:
        """Count items; ``live`` False (a backlog read at start-up or after a
        reconnect) keeps them out of the latency figure."""
        self.items_seen += len(items)
        for item in items:
            if self.newest_item_at is None or item.published_at > self.newest_item_at:
                self.newest_item_at = item.published_at
            latency = (item.fetched_at - item.published_at).total_seconds()
            if live and latency >= 0:
                self.latencies_s.append(latency)
        del self.latencies_s[:-_MAX_LATENCIES]

    @property
    def median_latency_s(self) -> float | None:
        return statistics.median(self.latencies_s) if self.latencies_s else None

    @property
    def state(self) -> str:
        if not self.enabled:
            return "off"
        if self.connected and self.consecutive_failures == 0:
            return "ok"
        return "down" if self.consecutive_failures >= 3 else "degraded"


class NewsSource(Protocol):
    name: str
    health: SourceHealth

    async def run(self, sink: Sink) -> None:
        """Deliver items to ``sink`` until cancelled. Raising (or returning)
        means the source stopped; the supervisor starts it again."""
        ...


def backoff_s(
    failures: int,
    rng: random.Random,
    start_s: float = BACKOFF_START_S,
    max_s: float = BACKOFF_MAX_S,
) -> float:
    """Exponential from ``start_s`` (5 s) up to ``max_s`` (5 minutes), with up to
    25% jitter added."""
    base = min(max_s, start_s * 2 ** max(0, failures - 1))
    return base * (1 + rng.random() * 0.25)


async def supervise(
    source: NewsSource,
    sink: Sink,
    *,
    sleep: Sleeper = asyncio.sleep,
    rng: random.Random | None = None,
    max_restarts: int | None = None,
    backoff_start_s: float = BACKOFF_START_S,
    backoff_max_s: float = BACKOFF_MAX_S,
) -> None:
    """Run ``source`` forever, restarting it with backoff after any failure.

    ``max_restarts`` exists for tests; production leaves it None.
    """
    generator = rng or random.Random()
    restarts = 0
    while max_restarts is None or restarts <= max_restarts:
        try:
            await source.run(sink)
            source.health.failed(RuntimeError("source stopped"))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            source.health.failed(error)
            logger.warning(
                "news source %s failed (%s)", source.name, source.health.last_error
            )
        restarts += 1
        await sleep(
            backoff_s(
                source.health.consecutive_failures,
                generator,
                backoff_start_s,
                backoff_max_s,
            )
        )


def source_off(name: str, note: str) -> SourceHealth:
    """Health row of a source that is configured off or missing a prerequisite."""
    return SourceHealth(name=name, enabled=False, note=note)


class PollingSource:
    """A source that fetches on an interval. Subclasses implement ``fetch``."""

    name: str

    def __init__(
        self,
        name: str,
        interval_s: float,
        clock: Clock,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        self.name = name
        self.health = SourceHealth(name=name)
        self._interval_s = interval_s
        self._clock = clock
        self._sleep = sleep
        self._delivered: dict[str, None] = {}
        self._first_poll = True

    async def fetch(self) -> list[NewsItem]:
        raise NotImplementedError

    async def poll_once(self, sink: Sink) -> int:
        """One poll: fetch, record health, deliver the items this source has not
        delivered before. Returns how many were new."""
        fetched = await self.fetch()
        self.health.ok(self._clock.now())
        items = [item for item in fetched if item.item_id not in self._delivered]
        for item in items:
            self._delivered[item.item_id] = None
        while len(self._delivered) > _MAX_DELIVERED:
            del self._delivered[next(iter(self._delivered))]
        self.health.saw(items, live=not self._first_poll)
        self._first_poll = False
        if items:
            await sink(items)
        return len(items)

    async def run(self, sink: Sink) -> None:
        while True:
            await self.poll_once(sink)
            await self._sleep(self._interval_s)
