"""The objects the web layer needs, built once by the entrypoint."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from backend.watchlist import ListService
from core.clock import NEW_YORK
from meeting.broker_gateway import McpBrokerGateway
from meeting.config import MeetingConfig, RolesConfig
from meeting.events import EventLog
from meeting.runner import MeetingRunner
from meeting.store import MeetingStore
from notify.settings import NotifyPrefs
from scheduler.budget import over_budget

if TYPE_CHECKING:
    from backend.config_admin.live import LiveConfig
    from backend.news_control import NewsControl
    from backend.scheduler_control import SchedulerControl
    from core.settings import UniverseSettings
    from meeting.breaker import ProviderBreakers
    from meeting.costs import PricingConfig
    from meeting.recovery_alerts import RecoveryAlerts
    from meeting.routing_llm import RoutingLlm
    from newswatch.service import NewsWatch
    from newswatch.store import NewsStore
    from reflection.coach import Reflector
    from scheduler.settings import SchedulerSettings


@dataclass
class AppServices:
    store: MeetingStore
    events: EventLog
    runner: MeetingRunner
    roles: RolesConfig
    meetings: MeetingConfig
    readonly: McpBrokerGateway
    """Read-only broker access for the summary bar; the web layer never trades."""
    allow_manual_meetings: bool
    lists: ListService
    """The consideration list: view, regenerate, undo."""
    scheduler: "SchedulerControl | None" = None
    """Runs the scheduler loop while config/local/scheduler.yaml enables it."""
    live: "LiveConfig | None" = None
    """Hands configs saved on the settings page to the running objects."""
    config_dir: Path | None = None
    project_root: Path | None = None
    config_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    """One config change at a time: settings, roles and coach proposals."""
    reflector: "Reflector | None" = None
    breakers: "ProviderBreakers | None" = None
    recovery_alerts: "RecoveryAlerts | None" = None
    """Key and balance pushes; reloads change their cooldown."""
    """Paused LLM providers; reloads change their thresholds."""
    """The coach's reflections (growth page)."""
    budget: "SchedulerSettings | None" = None
    """The LLM budget a reflection started by hand must respect."""
    news_store: "NewsStore | None" = None
    """News items and alerts; None while the news monitor is off."""
    newswatch: "NewsWatch | None" = None
    """The running news monitor, for source health."""
    news_control: "NewsControl | None" = None
    """Rebuilds the news monitor in place when its settings or prices change."""
    pricing: "PricingConfig | None" = None
    """The prices in force; the news monitor is rebuilt from them."""
    universe: "UniverseSettings | None" = None
    llm_router: "RoutingLlm | None" = None
    """Sends each request to its model's provider; reloads give it new prices."""
    notify_prefs: NotifyPrefs = field(default_factory=NotifyPrefs)
    """The push settings in force; a save of notify.yaml changes them in place."""

    @property
    def scheduler_task(self) -> asyncio.Task[None] | None:
        """The running scheduler loop, if any."""
        return self.scheduler.task if self.scheduler is not None else None


async def budget_refusal(services: AppServices) -> str | None:
    """Why no new LLM work may start now, or None (work started by
    hand respects the same budget as scheduled meetings)."""
    today = services.lists.clock.now().astimezone(NEW_YORK).date()
    return await over_budget(services.store, services.budget, today)
