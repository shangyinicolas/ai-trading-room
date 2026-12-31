"""The daily and monthly LLM budget, shared by the scheduler
and reflections started by hand."""

from datetime import date, datetime, time

from core.clock import NEW_YORK
from meeting.store import MeetingStore
from scheduler.settings import SchedulerSettings


def _ny_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=NEW_YORK)


async def over_budget(
    store: MeetingStore,
    settings: SchedulerSettings | None,
    day: date,
    *,
    reflection: bool = False,
) -> str | None:
    """Why no new LLM work may start on ``day``, or None (no settings, no cap).
    A reflection may spend ``reflection_budget_usd`` above the daily budget."""
    if settings is None:
        return None
    today = await store.llm_cost_since(_ny_midnight(day))
    cap = settings.daily_budget_usd
    if reflection:
        cap += settings.reflection_budget_usd
    if today >= cap:
        return f"daily LLM budget reached ({today:.2f} USD)"
    month = await store.llm_cost_since(_ny_midnight(day.replace(day=1)))
    if month >= settings.monthly_budget_usd:
        return f"monthly LLM budget reached ({month:.2f} USD)"
    return None
