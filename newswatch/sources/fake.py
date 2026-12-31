"""A source that replays synthetic, fictional items; for tests and the probe's
dry run. The items name made-up companies, never real third-party data."""

import asyncio
from collections.abc import Sequence

from core.clock import Clock
from newswatch.models import NewsItem
from newswatch.sources.base import Sink, Sleeper, SourceHealth


class FakeReplaySource:
    def __init__(
        self,
        items: Sequence[NewsItem],
        clock: Clock,
        *,
        name: str = "fake",
        gap_s: float = 0.0,
        sleep: Sleeper = asyncio.sleep,
        fail_after: int | None = None,
        hold: bool = False,
    ) -> None:
        self.name = name
        self.health = SourceHealth(name=name)
        self._items = list(items)
        self._clock = clock
        self._gap_s = gap_s
        self._sleep = sleep
        self._fail_after = fail_after
        self._hold = hold
        self.runs = 0

    async def run(self, sink: Sink) -> None:
        self.runs += 1
        for index, item in enumerate(self._items):
            if self._fail_after is not None and index >= self._fail_after:
                raise ConnectionError("scripted failure")
            self.health.ok(self._clock.now())
            self.health.saw([item])
            await sink([item])
            await self._sleep(self._gap_s)
        if self._hold:
            await asyncio.Event().wait()
