"""Failures are classified by type and status; the rule table retries only the
reasons worth another try, within a shared budget, and never swallows a cancel."""

import asyncio
from pathlib import Path

import anthropic
import httpx2
import pytest

from meeting.breaker import ProviderPaused
from meeting.config import (
    RecoveryConfig,
    RecoveryRule,
    RecoveryRules,
)
from meeting.costs import PricingConfig
from meeting.llm import LlmFailedWithUsage, LlmRefusalError, Usage
from meeting.openai_llm import AnswerCutOffError
from meeting.recovery import (
    EmptyAnswer,
    Reason,
    RetryBudget,
    classify,
    provider_of,
    run_with_recovery,
)
from meeting.routing_llm import MissingKeyError

_REQUEST = httpx2.Request("POST", "https://example.invalid/v1/messages")


def _status(code: int, message: str = "x") -> anthropic.APIStatusError:
    response = httpx2.Response(code, request=_REQUEST)
    return anthropic.APIStatusError(message, response=response, body=None)


def _usage() -> Usage:
    return Usage(model="m", input_tokens=1, output_tokens=1, cache_read_tokens=0)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TimeoutError("slow"), Reason.TIMEOUT),
        (anthropic.APITimeoutError(request=_REQUEST), Reason.TIMEOUT),
        (_status(429), Reason.RATE_LIMIT),
        (_status(500), Reason.OVERLOADED),
        (_status(529), Reason.OVERLOADED),
        (anthropic.APIConnectionError(request=_REQUEST), Reason.CONNECTION),
        (_status(401), Reason.AUTH),
        (_status(403), Reason.AUTH),
        (MissingKeyError("set a key"), Reason.AUTH),
        (_status(402), Reason.QUOTA),
        (_status(400, "Your credit balance is too low"), Reason.QUOTA),
        (_status(400, "bad field"), Reason.UNKNOWN),
        (ProviderPaused("paused"), Reason.PROVIDER_PAUSED),
        (LlmFailedWithUsage("unusable", _usage()), Reason.BAD_ANSWER),
        (AnswerCutOffError("cut"), Reason.BAD_ANSWER),
        (EmptyAnswer("empty"), Reason.BAD_ANSWER),
        (LlmRefusalError("no"), Reason.UNKNOWN),
        (ValueError("?"), Reason.UNKNOWN),
    ],
)
def test_classify_each_reason(error: BaseException, reason: Reason) -> None:
    assert classify(error) is reason


def test_the_provider_comes_from_the_router_tag() -> None:
    error = _status(401)
    assert provider_of(error) is None
    error.provider = "anthropic"  # pyright: ignore[reportAttributeAccessIssue]
    assert provider_of(error) == "anthropic"


class Flaky:
    def __init__(self, *errors: BaseException) -> None:
        self.errors = list(errors)
        self.calls = 0

    async def __call__(self) -> str:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


class Sleeps:
    def __init__(self) -> None:
        self.waited: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waited.append(seconds)


async def test_a_timeout_retries_once_then_gives_up() -> None:
    call = Flaky(TimeoutError("a"), TimeoutError("b"))
    result = await run_with_recovery(
        call, config=RecoveryConfig(), budget=RetryBudget(90), sleep=Sleeps()
    )
    assert call.calls == 2
    assert result.value is None
    assert result.attempts == 2
    assert result.reason is Reason.TIMEOUT


async def test_success_on_the_retry_returns_the_value() -> None:
    call = Flaky(TimeoutError("a"))
    result = await run_with_recovery(
        call, config=RecoveryConfig(), budget=RetryBudget(90), sleep=Sleeps()
    )
    assert (result.value, result.attempts, result.error) == ("ok", 2, None)


async def test_rate_limit_waits_the_configured_seconds() -> None:
    sleeps = Sleeps()
    await run_with_recovery(
        Flaky(_status(429)),
        config=RecoveryConfig(),
        budget=RetryBudget(90),
        sleep=sleeps,
    )
    assert sleeps.waited == [10]


@pytest.mark.parametrize(
    "error",
    [
        _status(401),
        _status(402),
        ProviderPaused("p"),
        LlmRefusalError("no"),
        ValueError("?"),
    ],
)
async def test_reasons_that_never_retry_make_one_attempt(
    error: BaseException,
) -> None:
    rules = RecoveryRules(
        timeout=RecoveryRule(retries=3), rate_limit=RecoveryRule(retries=3)
    )
    call = Flaky(error, error)
    result = await run_with_recovery(
        call,
        config=RecoveryConfig(rules=rules),
        budget=RetryBudget(90),
        sleep=Sleeps(),
    )
    assert call.calls == 1
    assert result.attempts == 1


async def test_an_empty_pool_stops_retries_that_need_no_wait() -> None:
    call = Flaky(TimeoutError("a"), TimeoutError("b"))
    result = await run_with_recovery(
        call, config=RecoveryConfig(), budget=RetryBudget(0), sleep=Sleeps()
    )
    assert call.calls == 1
    assert result.attempts == 1
    assert result.reason is Reason.TIMEOUT


async def test_the_budget_pool_runs_out() -> None:
    pool = RetryBudget(12)
    first = Flaky(_status(429), _status(429))
    second = Flaky(_status(429), _status(429))
    one = await run_with_recovery(
        first, config=RecoveryConfig(), budget=pool, sleep=Sleeps()
    )
    two = await run_with_recovery(
        second, config=RecoveryConfig(), budget=pool, sleep=Sleeps()
    )
    assert one.attempts == 2
    assert two.attempts == 1
    assert second.calls == 1


async def test_a_cancel_is_never_swallowed() -> None:
    async def cancelled() -> str:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_with_recovery(
            cancelled,
            config=RecoveryConfig(),
            budget=RetryBudget(90),
            sleep=Sleeps(),
        )


async def test_disabled_means_a_single_attempt() -> None:
    call = Flaky(TimeoutError("a"))
    result = await run_with_recovery(
        call,
        config=RecoveryConfig(enabled=False),
        budget=RetryBudget(90),
        sleep=Sleeps(),
    )
    assert call.calls == 1
    assert result.value is None


def test_defaults_match_the_spec() -> None:
    config = RecoveryConfig()
    assert config.enabled
    assert config.retry_budget_s == 90
    assert config.alert_cooldown_minutes == 60
    assert config.rules.rate_limit == RecoveryRule(retries=1, wait_s=10)
    assert config.rules.overloaded == RecoveryRule(retries=1, wait_s=5)
    assert config.rules.connection == RecoveryRule(retries=1, wait_s=2)


def _pricing() -> "PricingConfig":
    from decimal import Decimal

    from meeting.costs import ModelPrice, PricingConfig

    def price(provider: str) -> ModelPrice:
        return ModelPrice(
            provider=provider,  # type: ignore[arg-type]
            input_per_mtok_usd=Decimal(1),
            output_per_mtok_usd=Decimal(1),
            cache_read_per_mtok_usd=Decimal(1),
        )

    return PricingConfig(
        models={
            "a": price("anthropic"),
            "a2": price("anthropic"),
            "o": price("openai"),
            "d": price("deepseek"),
            "d2": price("deepseek"),
        },
        usd_to_aud=Decimal("1.5"),
    )


def test_the_chain_is_ordered_and_only_for_provider_level_reasons() -> None:
    from meeting.recovery import fallback_models_for

    pricing = _pricing()
    on = RecoveryConfig(fallback_models=["o", "d"])
    assert fallback_models_for(on, pricing, "a", Reason.OVERLOADED) == ["o", "d"]
    assert fallback_models_for(on, pricing, "a", Reason.AUTH) == ["o", "d"]
    assert fallback_models_for(on, pricing, "a", Reason.BAD_ANSWER) == []
    assert fallback_models_for(on, pricing, "a", Reason.UNKNOWN) == []
    assert fallback_models_for(RecoveryConfig(), pricing, "a", Reason.AUTH) == []
    off = RecoveryConfig(enabled=False, fallback_models=["o"])
    assert fallback_models_for(off, pricing, "a", Reason.AUTH) == []


def test_the_chain_skips_the_failed_provider_unpriced_and_keyless_models() -> None:
    from meeting.recovery import fallback_models_for

    pricing = _pricing()
    config = RecoveryConfig(fallback_models=["a2", "ghost", "o", "d"])
    # a2 is the failed provider and ghost has no price.
    assert fallback_models_for(config, pricing, "a", Reason.AUTH) == ["o", "d"]
    # Only deepseek has a key: openai is skipped.
    assert fallback_models_for(
        config, pricing, "a", Reason.AUTH, available={"anthropic", "deepseek"}
    ) == ["d"]
    # A second model from an earlier backup's provider is skipped too.
    twice = RecoveryConfig(fallback_models=["d", "d2", "o"])
    assert fallback_models_for(twice, pricing, "a", Reason.AUTH) == ["d", "o"]
    assert fallback_models_for(config, pricing, "a", Reason.AUTH, available=set()) == []


def test_blank_env_values_count_as_not_set(tmp_path: "Path") -> None:
    from core.secrets import load_secrets
    from meeting.recovery import available_providers

    env = tmp_path / ".env"
    values = {
        "ANTHROPIC": "x1",
        "OPENAI": "",
        "GEMINI": "   ",
        "DEEPSEEK": "x2",
    }
    lines = [f"{name}_API_{'KEY'}={value}" for name, value in values.items()]
    env.write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
    assert available_providers(load_secrets(env)) == {"anthropic", "deepseek"}
