from pathlib import Path

import anthropic
import httpx2
import pytest

from meeting.breaker import ProviderBreakers
from meeting.config import ProviderBreakerConfig
from meeting.quiet import QUIET_CHECK, QuietVerdict
from meeting.runner import MeetingRunner
from tests.meeting.harness import Harness, fake_llm, meeting_harness
from tests.meeting.test_runner import runner_for

_REQUEST = httpx2.Request("POST", "https://api.example.test")


async def _pause(breakers: ProviderBreakers, provider: str) -> None:
    async def down() -> None:
        raise anthropic.APIConnectionError(request=_REQUEST)

    for _ in range(3):
        with pytest.raises(anthropic.APIConnectionError):
            await breakers.call(provider, down)


def _with_news_on_deepseek(h: Harness, breakers: ProviderBreakers) -> MeetingRunner:
    roles = h.roles.model_copy(
        update={
            "roles": tuple(
                r.model_copy(update={"model": "deepseek-flash"})
                if r.id == "news_analyst"
                else r
                for r in h.roles.roles
            )
        }
    )
    runner = runner_for(h, fake_llm())
    runner.update_config(roles=roles, meetings=h.meetings, risk=h.risk)
    runner._breakers = breakers  # pyright: ignore[reportPrivateUsage]
    return runner


async def test_quiet_check_asks_the_manager_and_books_usage(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(manager=[QuietVerdict(escalate=False, reason="Nothing moved.")])
        runner = runner_for(h, llm)
        verdict = await runner.quiet_check(["NVDA moved 0.4%", "Holdings: NVDA 10"])
        usage_rows = await h.store.llm_usage_count(QUIET_CHECK)
        await runner.close()
    assert verdict == QuietVerdict(escalate=False, reason="Nothing moved.")
    assert usage_rows == 1
    (call,) = llm.calls
    assert call.role_id == "manager"
    assert call.messages[:2] == ["NVDA moved 0.4%", "Holdings: NVDA 10"]
    assert "escalate" in call.messages[-1]


async def test_paused_providers_lists_only_core_roles_of_that_kind(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        breakers = ProviderBreakers(ProviderBreakerConfig(), h.clock)
        runner = _with_news_on_deepseek(h, breakers)
        await _pause(breakers, "deepseek")
        bench_only = runner.paused_providers("premarket")
        await _pause(breakers, "anthropic")
        core = runner.paused_providers("premarket")
        await runner.close()
    assert bench_only == []
    assert core == ["anthropic"]


async def test_paused_providers_without_breakers_is_empty(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm())
        assert runner.paused_providers("premarket") == []
        await runner.close()
