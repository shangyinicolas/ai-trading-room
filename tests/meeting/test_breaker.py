import asyncio
from datetime import UTC, datetime

import anthropic
import httpx2
import openai
import pytest
from pydantic import ValidationError

from core.clock import FixedClock
from meeting.breaker import (
    ProviderBreakers,
    ProviderPaused,
    is_provider_failure,
)
from meeting.config import ProviderBreakerConfig
from meeting.llm import LlmRefusalError

START = datetime(2026, 11, 30, 14, 0, tzinfo=UTC)
_REQUEST = httpx2.Request("POST", "https://api.example.test")


def _status(code: int) -> anthropic.APIStatusError:
    return anthropic.APIStatusError(
        "boom", response=httpx2.Response(code, request=_REQUEST), body=None
    )


class _Calls:
    def __init__(self) -> None:
        self.count = 0

    async def fail(self) -> str:
        self.count += 1
        raise anthropic.APIConnectionError(request=_REQUEST)

    async def ok(self) -> str:
        self.count += 1
        return "ok"


def _breakers(clock: FixedClock, notices: list[str] | None = None) -> ProviderBreakers:
    async def on_pause(provider: str) -> None:
        if notices is not None:
            notices.append(provider)

    return ProviderBreakers(ProviderBreakerConfig(), clock, on_pause)


async def _fail(breakers: ProviderBreakers, provider: str, calls: _Calls) -> None:
    with pytest.raises((anthropic.APIConnectionError, ProviderPaused)):
        await breakers.call(provider, calls.fail)


def test_provider_errors_count_and_others_do_not() -> None:
    assert is_provider_failure(anthropic.APIConnectionError(request=_REQUEST))
    assert is_provider_failure(anthropic.APITimeoutError(request=_REQUEST))
    assert is_provider_failure(_status(500))
    assert is_provider_failure(_status(529))
    assert is_provider_failure(_status(429))
    assert is_provider_failure(openai.APIConnectionError(request=_REQUEST))
    assert not is_provider_failure(_status(400))
    assert not is_provider_failure(LlmRefusalError("no"))
    assert not is_provider_failure(ValueError("bad schema"))
    assert not is_provider_failure(asyncio.CancelledError())
    with pytest.raises(ValidationError) as caught:
        ProviderBreakerConfig(failures=0)
    assert not is_provider_failure(caught.value)


async def test_three_provider_errors_pause_that_provider_only() -> None:
    clock = FixedClock(START)
    breakers = _breakers(clock)
    calls = _Calls()
    for _ in range(3):
        await _fail(breakers, "anthropic", calls)
    assert breakers.paused() == {"anthropic"}
    with pytest.raises(ProviderPaused):
        await breakers.call("anthropic", calls.ok)
    assert calls.count == 3
    assert await breakers.call("openai", calls.ok) == "ok"


async def test_refusals_do_not_count() -> None:
    breakers = _breakers(FixedClock(START))

    async def refuse() -> str:
        raise LlmRefusalError("no")

    for _ in range(5):
        with pytest.raises(LlmRefusalError):
            await breakers.call("anthropic", refuse)
    assert breakers.paused() == set()


async def test_success_resets_the_count() -> None:
    breakers = _breakers(FixedClock(START))
    calls = _Calls()
    await _fail(breakers, "anthropic", calls)
    await _fail(breakers, "anthropic", calls)
    await breakers.call("anthropic", calls.ok)
    await _fail(breakers, "anthropic", calls)
    await _fail(breakers, "anthropic", calls)
    assert breakers.paused() == set()


async def test_after_the_pause_one_trial_call_goes_through() -> None:
    clock = FixedClock(START)
    breakers = _breakers(clock)
    calls = _Calls()
    for _ in range(3):
        await _fail(breakers, "anthropic", calls)
    clock.advance(15 * 60)
    assert breakers.paused() == set()
    await _fail(breakers, "anthropic", calls)  # the trial fails: paused again
    assert breakers.paused() == {"anthropic"}
    clock.advance(15 * 60)
    assert await breakers.call("anthropic", calls.ok) == "ok"
    assert breakers.paused() == set()
    await _fail(breakers, "anthropic", calls)  # closed: one failure is not a pause
    assert breakers.paused() == set()


async def _paused_then_due(clock: FixedClock) -> ProviderBreakers:
    breakers = _breakers(clock)
    calls = _Calls()
    for _ in range(3):
        await _fail(breakers, "anthropic", calls)
    clock.advance(15 * 60)
    return breakers


async def test_parallel_calls_wait_for_the_trial_then_go_through() -> None:
    clock = FixedClock(START)
    breakers = await _paused_then_due(clock)
    gate = asyncio.Event()
    sent: list[str] = []

    async def slow() -> str:
        sent.append("trial")
        await gate.wait()
        return "ok"

    async def quick() -> str:
        sent.append("second")
        return "ok"

    trial = asyncio.create_task(breakers.call("anthropic", slow))
    await asyncio.sleep(0)
    second = asyncio.create_task(breakers.call("anthropic", quick))
    await asyncio.sleep(0)
    assert sent == ["trial"]  # the second call waits, it is not refused
    gate.set()
    assert await trial == "ok"
    assert await second == "ok"
    assert sent == ["trial", "second"]


async def test_parallel_calls_are_refused_when_the_trial_fails() -> None:
    clock = FixedClock(START)
    breakers = await _paused_then_due(clock)
    gate = asyncio.Event()

    async def slow_fail() -> str:
        await gate.wait()
        raise anthropic.APIConnectionError(request=_REQUEST)

    trial = asyncio.create_task(breakers.call("anthropic", slow_fail))
    await asyncio.sleep(0)
    second = asyncio.create_task(breakers.call("anthropic", _Calls().ok))
    await asyncio.sleep(0)
    gate.set()
    with pytest.raises(anthropic.APIConnectionError):
        await trial
    with pytest.raises(ProviderPaused):
        await second


async def test_a_call_cut_off_after_a_long_wait_counts_as_a_failure() -> None:
    clock = FixedClock(START)
    breakers = _breakers(clock)

    async def hang() -> str:
        clock.advance(31)
        await asyncio.Event().wait()
        return "never"

    async def quick_hang() -> str:
        await asyncio.Event().wait()
        return "never"

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(breakers.call("anthropic", quick_hang), 0.01)
    for _ in range(3):
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(breakers.call("anthropic", hang), 0.01)
    assert breakers.paused() == {"anthropic"}


async def test_a_quickly_cancelled_call_does_not_count() -> None:
    breakers = _breakers(FixedClock(START))

    async def quick_hang() -> str:
        await asyncio.Event().wait()
        return "never"

    for _ in range(5):
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(breakers.call("anthropic", quick_hang), 0.01)
    assert breakers.paused() == set()


async def test_on_pause_fires_once_per_outage() -> None:
    clock = FixedClock(START)
    notices: list[str] = []
    breakers = _breakers(clock, notices)
    calls = _Calls()
    for _ in range(6):
        await _fail(breakers, "anthropic", calls)
    clock.advance(15 * 60)
    await _fail(breakers, "anthropic", calls)  # trial fails: same outage
    assert notices == ["anthropic"]
    clock.advance(15 * 60)
    await breakers.call("anthropic", calls.ok)
    for _ in range(3):
        await _fail(breakers, "anthropic", calls)
    assert notices == ["anthropic", "anthropic"]


async def test_update_config_keeps_counts() -> None:
    breakers = _breakers(FixedClock(START))
    calls = _Calls()
    await _fail(breakers, "anthropic", calls)
    await _fail(breakers, "anthropic", calls)
    breakers.update_config(ProviderBreakerConfig(failures=2, pause_minutes=5))
    assert breakers.paused() == set()
    await _fail(breakers, "anthropic", calls)
    assert breakers.paused() == {"anthropic"}
