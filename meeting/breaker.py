"""Pause an LLM provider that keeps failing.

After ``failures`` provider errors in a row, calls to that provider fail at once
with ProviderPaused for ``pause_minutes``, so roles are marked absent without
waiting out their timeout. After the pause one trial call goes through: success
closes the breaker, failure pauses it again. State lives in memory only.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import anthropic
import openai

from core.clock import Clock
from meeting.config import ProviderBreakerConfig

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = 408, 409, 429
SLOW_CANCEL = timedelta(seconds=30)
"""A call cut off by a stage timeout after this long counts as a failure."""


class ProviderPaused(Exception):
    """The provider failed repeatedly and is paused; the call was not sent."""


def is_provider_failure(error: BaseException) -> bool:
    """Connection errors, timeouts, rate limits, overload and server errors.

    Refusals, bad answers and missing keys say nothing about the provider being
    down, so they neither count nor reset the count.
    """
    if isinstance(error, (anthropic.APIConnectionError, openai.APIConnectionError)):
        return True
    if isinstance(error, (anthropic.APIStatusError, openai.APIStatusError)):
        return error.status_code >= 500 or error.status_code in _RETRYABLE_STATUS
    return False


@dataclass
class _State:
    failures: int = 0
    paused_until: datetime | None = None
    trial_running: bool = False
    trial_done: asyncio.Event | None = None
    notified: bool = False


class ProviderBreakers:
    def __init__(
        self,
        config: ProviderBreakerConfig,
        clock: Clock,
        on_pause: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._config = config
        self._clock = clock
        self._on_pause = on_pause
        self._states: dict[str, _State] = {}
        self._notices: set[asyncio.Task[None]] = set()

    @property
    def config(self) -> ProviderBreakerConfig:
        return self._config

    def update_config(self, config: ProviderBreakerConfig) -> None:
        self._config = config

    def paused(self) -> set[str]:
        """Providers whose pause has not ended yet; once it ends, the next
        call is the trial and parallel callers wait for it."""
        now = self._clock.now()
        return {
            provider
            for provider, state in self._states.items()
            if state.paused_until is not None and now < state.paused_until
        }

    async def call[T](self, provider: str, work: Callable[[], Awaitable[T]]) -> T:
        state = self._states.setdefault(provider, _State())
        # Callers that arrive while the trial call runs wait for its outcome
        # instead of being refused, so a recovered provider serves them all.
        while state.trial_running and state.trial_done is not None:
            await state.trial_done.wait()
        trial = False
        if state.paused_until is not None:
            if self._clock.now() < state.paused_until:
                raise ProviderPaused(f"{provider} is paused after repeated failures")
            state.trial_running = True
            state.trial_done = asyncio.Event()
            trial = True
        started = self._clock.now()
        try:
            result = await work()
        except asyncio.CancelledError:
            # A stage timeout cancels a call to a provider that never answers;
            # a long wait before the cut counts as a failure. Shutdown also
            # cancels, but the state dies with the process.
            if self._clock.now() - started >= SLOW_CANCEL:
                self._background_notice(provider, self._failed(provider, state, trial))
            raise
        except BaseException as error:
            if is_provider_failure(error) and self._failed(provider, state, trial):
                await self._notify(provider)
            raise
        finally:
            if trial:
                state.trial_running = False
                assert state.trial_done is not None
                state.trial_done.set()
        state.failures = 0
        state.paused_until = None
        state.notified = False
        return result

    def _failed(self, provider: str, state: _State, trial: bool) -> bool:
        """Count a failure; True when this pause should send the notice."""
        state.failures += 1
        if not trial and state.failures < self._config.failures:
            return False
        state.paused_until = self._clock.now() + timedelta(
            minutes=self._config.pause_minutes
        )
        logger.warning(
            "%s paused for %s minutes after %s failures",
            provider,
            self._config.pause_minutes,
            state.failures,
        )
        first = not state.notified
        state.notified = True
        return first and self._on_pause is not None

    def _background_notice(self, provider: str, needed: bool) -> None:
        if needed:
            task = asyncio.create_task(self._notify(provider))
            self._notices.add(task)
            task.add_done_callback(self._notices.discard)

    async def _notify(self, provider: str) -> None:
        if self._on_pause is None:
            return
        try:
            await self._on_pause(provider)
        except Exception:
            logger.exception("could not send the provider pause notice")
