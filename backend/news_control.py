"""Rebuild the news monitor in place when its settings or the prices change.

The monitor's parts (filter, triage, waker, sources) read their settings once,
so a change builds a new monitor, stops the old one, then starts the new one
(never both: Alpaca allows one stream per account). A build that raises leaves
the old monitor running. Items still waiting for
triage and the counters move to the new monitor; items stored earlier are
never fetched twice because the hub checks the store.
"""

from collections.abc import Callable

from newswatch.service import NewsWatch
from newswatch.settings import NewsWatchSettings


class NewsControl:
    def __init__(
        self, build: Callable[[NewsWatchSettings], NewsWatch], monitor: NewsWatch
    ) -> None:
        self._build = build
        self.monitor = monitor

    async def rebuild(self, settings: NewsWatchSettings) -> NewsWatch:
        """Replace the monitor with one built from ``settings``."""
        new = self._build(settings)
        old, self.monitor = self.monitor, new
        await old.close()
        new.take_over(old)
        new.start()
        return new

    async def close(self) -> None:
        await self.monitor.close()
