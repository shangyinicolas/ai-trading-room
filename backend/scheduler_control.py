"""Start, stop or retune the scheduler loop while the backend runs."""

import asyncio
import contextlib
from collections.abc import Callable
from typing import Protocol, runtime_checkable

from core.settings import UniverseSettings
from scheduler.settings import SchedulerSettings


class SchedulerLoop(Protocol):
    settings: SchedulerSettings

    async def run_forever(self) -> None: ...


@runtime_checkable
class HasUniverse(Protocol):
    universe: UniverseSettings


class SchedulerControl:
    def __init__(self, build: Callable[[SchedulerSettings], SchedulerLoop]) -> None:
        self._build = build
        self._loop: SchedulerLoop | None = None
        self.task: asyncio.Task[None] | None = None
        self._universe: UniverseSettings | None = None

    def update_universe(self, universe: UniverseSettings) -> None:
        """The next list review reads the new pool; a loop built later gets it too."""
        self._universe = universe
        if isinstance(self._loop, HasUniverse):
            self._loop.universe = universe

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    async def apply(self, settings: SchedulerSettings | None) -> None:
        """Run when ``settings`` enables it, stop otherwise; a running loop reads
        new settings on its next tick."""
        if settings is None or not settings.enabled:
            await self.close()
            return
        if self.running and self._loop is not None:
            self._loop.settings = settings
            return
        self._loop = self._build(settings)
        if self._universe is not None and isinstance(self._loop, HasUniverse):
            self._loop.universe = self._universe
        self.task = asyncio.create_task(self._loop.run_forever(), name="scheduler")

    async def close(self) -> None:
        task, self.task, self._loop = self.task, None, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
