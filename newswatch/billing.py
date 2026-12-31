"""Booking the triage's LLM cost and checking its budgets."""

import logging
from collections.abc import Callable
from datetime import datetime, time
from decimal import Decimal
from typing import Protocol

from core.clock import NEW_YORK, Clock
from meeting.costs import PricingConfig, cost_usd, usd_to_aud
from meeting.llm import Usage
from meeting.store import MeetingStore
from scheduler.budget import over_budget
from scheduler.settings import SchedulerSettings

logger = logging.getLogger(__name__)

NEWS_TRIAGE = "news-triage"
"""Pseudo meeting id the triage's usage is booked under."""
TRIAGE_ROLE = "news_triage"


class UsageBook(Protocol):
    async def record(self, usage: Usage) -> None: ...


class Budget(Protocol):
    async def refusal(self) -> str | None:
        """Why no LLM work may start now, or None."""
        ...


class SharedBudget:
    """The shared budgets only. A meeting the waker starts is not held back by
    the triage's own small cap."""

    def __init__(self, billing: "StoreBilling") -> None:
        self._billing = billing

    async def refusal(self) -> str | None:
        return await self._billing.shared_refusal()


class StoreBilling:
    """Books usage in the meeting store and answers the budget questions."""

    def __init__(
        self,
        store: MeetingStore,
        pricing: PricingConfig,
        clock: Clock,
        shared: Callable[[], SchedulerSettings | None],
        daily_cap_usd: Decimal,
    ) -> None:
        self._store = store
        self._pricing = pricing
        self._clock = clock
        self._shared = shared
        self._daily_cap_usd = daily_cap_usd

    async def record(self, usage: Usage) -> None:
        try:
            usd = cost_usd(usage, self._pricing)
        except KeyError:
            logger.warning("no price for model %s; recording zero cost", usage.model)
            usd = Decimal(0)
        await self._store.record_llm_usage(
            meeting_id=NEWS_TRIAGE,
            role_id=TRIAGE_ROLE,
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cost_usd=usd,
            cost_aud=usd_to_aud(usd, self._pricing),
            at=self._clock.now(),
        )

    async def shared_refusal(self) -> str | None:
        """The daily and monthly LLM budgets every LLM use shares."""
        day = self._clock.now().astimezone(NEW_YORK).date()
        return await over_budget(self._store, self._shared(), day)

    async def refusal(self) -> str | None:
        """Why the triage may not call the model: the shared budgets, or its
        own daily cap."""
        shared = await self.shared_refusal()
        if shared is not None:
            return shared
        day = self._clock.now().astimezone(NEW_YORK).date()
        start: datetime = datetime.combine(day, time(0), tzinfo=NEW_YORK)
        spent = (await self._store.llm_cost_by_role_since(start)).get(
            TRIAGE_ROLE, Decimal(0)
        )
        if spent >= self._daily_cap_usd:
            return f"daily news triage budget reached ({spent:.4f} USD)"
        return None
