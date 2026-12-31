"""Puts the monitor together from the backend's pieces."""

import logging
from collections.abc import Awaitable, Callable, Collection
from pathlib import Path

import httpx

from core.calendar import TradingCalendar
from core.clock import Clock
from core.secrets import Secrets
from meeting.costs import PricingConfig
from meeting.llm import LlmClient
from meeting.prompts import prompt_file
from meeting.store import MeetingStore
from newswatch.billing import SharedBudget, StoreBilling
from newswatch.briefing import Briefing
from newswatch.build import build_sources
from newswatch.earnings import (
    EarningsClassifier,
    EarningsDates,
    EarningsWatch,
    WatchProvider,
)
from newswatch.hub import NewsHub
from newswatch.rules import RuleFilter, WatchSets
from newswatch.service import CachedWatch, NewsWatch
from newswatch.settings import NewsWatchSettings
from newswatch.store import NewsStore
from newswatch.triage import Triage, triage_model
from newswatch.waker import MeetingStarter, NewsChecker, Sender, Waker
from notify.settings import NotifyPrefs
from scheduler.settings import SchedulerSettings
from universe.consideration import current_list

logger = logging.getLogger(__name__)

TRIAGE_PROMPT = "prompts/news_triage.md"


class StoreWatch:
    """The watch sets: holdings from the read-only broker, the consideration
    list from the meeting store, and the configured benchmarks and mega caps."""

    def __init__(
        self,
        held: Callable[[], Awaitable[frozenset[str]]],
        store: MeetingStore,
        settings: NewsWatchSettings,
    ) -> None:
        self._held = held
        self._store = store
        self._settings = settings

    async def __call__(self) -> WatchSets:
        listed = current_list(await self._store.list_changes())
        return WatchSets(
            holdings=await self._held(),
            listed=frozenset(entry.symbol for entry in listed),
            benchmarks=frozenset(self._settings.filter.benchmarks),
            mega_caps=frozenset(self._settings.filter.mega_caps),
        )


def assemble(
    *,
    settings: NewsWatchSettings,
    secrets: Secrets,
    client: httpx.AsyncClient,
    clock: Clock,
    news_store: NewsStore,
    meeting_store: MeetingStore,
    watch: WatchProvider,
    llm: LlmClient | None,
    pricing: PricingConfig,
    shared_budget: Callable[[], SchedulerSettings | None],
    notifier: Sender | None,
    checker: NewsChecker,
    starter: MeetingStarter,
    meeting_kinds: Callable[[], Collection[str]],
    dates: EarningsDates,
    project_root: Path,
    briefing: Briefing | None = None,
    prefs: NotifyPrefs | None = None,
) -> NewsWatch:
    prefs = prefs or NotifyPrefs()
    cached = CachedWatch(watch, clock, settings.holdings_cache_s)
    rules = RuleFilter(settings.filter)
    built = build_sources(settings, secrets, client, clock, cached)
    billing = StoreBilling(
        meeting_store, pricing, clock, shared_budget, settings.triage.daily_budget_usd
    )
    model: str | None = None
    try:
        model = triage_model(settings.triage, pricing)
    except ValueError as error:
        logger.warning("news triage will use rules only: %s", error)
    path = prompt_file(project_root, "news_triage", TRIAGE_PROMPT)
    prompt = path.read_text(encoding="utf-8") if path is not None else ""
    triage = Triage(
        llm=llm if model is not None and prompt else None,
        model=model,
        settings=settings.triage,
        prompt=prompt,
        book=billing,
        budget=billing,
        rules=rules,
        clock=clock,
        prefs=prefs,
    )
    hub = NewsHub(
        news_store,
        settings,
        clock,
        cached,
        EarningsClassifier(settings.earnings),
        rules,
    )
    briefing = briefing or Briefing(
        news_store,
        settings.briefing,
        clock,
        same_story_similarity=settings.waker.same_story_similarity,
    )
    waker = Waker(
        settings=settings.waker,
        store=news_store,
        clock=clock,
        calendar=TradingCalendar(),
        watch=cached,
        budget=SharedBudget(billing),
        notifier=notifier,
        checker=checker,
        starter=starter,
        meeting_kinds=meeting_kinds,
        briefing=briefing,
        prefs=prefs,
    )
    sources = list(built.sources)
    if settings.earnings.enabled:
        sources.append(
            EarningsWatch(dates, cached, settings.earnings, clock, TradingCalendar())
        )
    return NewsWatch(
        settings=settings,
        sources=sources,
        off=built.off,
        hub=hub,
        triage=triage,
        waker=waker,
        store=news_store,
        watch=cached,
        clock=clock,
        briefing=briefing,
    )
