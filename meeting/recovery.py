"""Why a role's call failed, and whether another try is worth it.

The table is code, not a model: the same reason always gets the same handling.
Only the retry counts and waits for the reasons worth another try are settings;
a rejected key or an empty balance never retries. Nothing here touches orders.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from enum import StrEnum

import anthropic
import openai

from core.secrets import Secrets
from meeting.breaker import ProviderPaused
from meeting.config import RecoveryConfig, RecoveryRule
from meeting.costs import PricingConfig
from meeting.llm import LlmFailedWithUsage
from meeting.openai_llm import AnswerCutOffError
from meeting.routing_llm import (
    PROVIDER_KEYS,
    MissingKeyError,
    provider_key,
)


class Reason(StrEnum):
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    OVERLOADED = "overloaded"
    CONNECTION = "connection"
    BAD_ANSWER = "bad_answer"
    AUTH = "auth"
    QUOTA = "quota"
    PROVIDER_PAUSED = "provider_paused"
    NO_DATA = "no_data"
    UNKNOWN = "unknown"


class EmptyAnswer(ValueError):
    """The model returned no text."""


_QUOTA_WORDS = ("credit", "balance", "billing", "quota", "insufficient")
_STATUS_ERRORS = (anthropic.APIStatusError, openai.APIStatusError)
_TIMEOUT_ERRORS = (TimeoutError, anthropic.APITimeoutError, openai.APITimeoutError)
_CONNECTION_ERRORS = (anthropic.APIConnectionError, openai.APIConnectionError)


def _by_status(error: BaseException, status: int) -> Reason:
    if status == 429:
        return Reason.RATE_LIMIT
    if status in (401, 403):
        return Reason.AUTH
    if status == 402:
        return Reason.QUOTA
    if status == 400 and any(w in str(error).lower() for w in _QUOTA_WORDS):
        return Reason.QUOTA
    if status == 408:
        return Reason.TIMEOUT
    if status >= 500:
        return Reason.OVERLOADED
    return Reason.UNKNOWN


def classify(error: BaseException) -> Reason:
    """The reason for a failure, from its type and status code only."""
    if isinstance(error, ProviderPaused):
        return Reason.PROVIDER_PAUSED
    if isinstance(error, MissingKeyError):
        return Reason.AUTH
    if isinstance(error, _STATUS_ERRORS):
        return _by_status(error, error.status_code)
    # APITimeoutError is a connection error subclass: check timeouts first.
    if isinstance(error, _TIMEOUT_ERRORS):
        return Reason.TIMEOUT
    if isinstance(error, _CONNECTION_ERRORS):
        return Reason.CONNECTION
    if isinstance(error, (EmptyAnswer, LlmFailedWithUsage, AnswerCutOffError)):
        return Reason.BAD_ANSWER
    return Reason.UNKNOWN


FALLBACK_REASONS = frozenset(
    {
        Reason.TIMEOUT,
        Reason.RATE_LIMIT,
        Reason.OVERLOADED,
        Reason.CONNECTION,
        Reason.PROVIDER_PAUSED,
        Reason.AUTH,
        Reason.QUOTA,
    }
)
"""Failures that say the provider, not the answer, is the problem."""


def fallback_models_for(
    config: RecoveryConfig,
    pricing: PricingConfig,
    model: str,
    reason: Reason | None,
    available: Collection[str] | None = None,
) -> list[str]:
    """The backup models to try, in order, after ``reason`` hit ``model``.

    Only for provider-level failures. A backup is skipped when it is unpriced,
    when its provider is the one that just failed (it would fail the same way),
    when its provider has no key (``available`` lists the providers that have
    one; None means do not check), or when an earlier backup already uses that
    provider."""
    if not config.enabled or reason not in FALLBACK_REASONS:
        return []
    failed = pricing.models.get(model)
    tried = {failed.provider} if failed is not None else set[str]()
    chain: list[str] = []
    for name in config.fallback_models:
        price = pricing.models.get(name)
        if price is None or price.provider in tried:
            continue
        if available is not None and price.provider not in available:
            continue
        tried.add(price.provider)
        chain.append(name)
    return chain


def available_providers(secrets: Secrets) -> frozenset[str]:
    """The providers whose key in .env has a value."""
    return frozenset(
        provider for provider in PROVIDER_KEYS if provider_key(secrets, provider)
    )


def provider_of(error: BaseException) -> str | None:
    """The provider the failing call went to, when the router recorded it."""
    provider = getattr(error, "provider", None)
    return provider if isinstance(provider, str) else None


class RetryBudget:
    """Seconds one meeting may still spend retrying, shared by its roles."""

    def __init__(self, seconds: float) -> None:
        self.remaining = float(seconds)

    def spend(self, seconds: float) -> bool:
        """Take ``seconds`` from the pool; False (and nothing taken) if short."""
        if seconds > self.remaining:
            return False
        self.remaining -= seconds
        return True

    def charge(self, seconds: float) -> None:
        """Take time already used, never below zero."""
        self.remaining = max(0.0, self.remaining - seconds)


def _rule(config: RecoveryConfig, reason: Reason) -> RecoveryRule | None:
    """The retry rule for ``reason``; None for reasons that never retry."""
    rules = config.rules
    return {
        Reason.TIMEOUT: rules.timeout,
        Reason.RATE_LIMIT: rules.rate_limit,
        Reason.OVERLOADED: rules.overloaded,
        Reason.CONNECTION: rules.connection,
        Reason.BAD_ANSWER: rules.bad_answer,
    }.get(reason)


@dataclass
class Recovered[T]:
    value: T | None
    error: BaseException | None
    attempts: int
    reason: Reason | None


async def run_with_recovery[T](
    call: Callable[[], Awaitable[T]],
    *,
    config: RecoveryConfig,
    budget: RetryBudget,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Recovered[T]:
    """Run ``call``, retrying by the rule for each failure's reason.

    ``CancelledError`` is never caught. The pool is charged for each wait and
    for the time the failed call took; with too little left, the failure stands.
    """
    attempts = 0
    retried = 0
    while True:
        attempts += 1
        started = time.monotonic()
        try:
            return Recovered(await call(), None, attempts, None)
        except Exception as error:
            reason = classify(error)
            rule = _rule(config, reason) if config.enabled else None
            if rule is None or retried >= rule.retries:
                return Recovered(None, error, attempts, reason)
            if budget.remaining <= 0 or not budget.spend(rule.wait_s):
                return Recovered(None, error, attempts, reason)
            budget.charge(time.monotonic() - started)
            retried += 1
            if rule.wait_s:
                await sleep(rule.wait_s)
