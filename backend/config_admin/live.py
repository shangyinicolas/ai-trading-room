"""After a save, hand the backend's own configs to the running objects.

Meeting, roles, risk, pricing and universe reach meetings started afterwards; a
meeting already running keeps the configs it started with. The scheduler starts,
stops or retunes. The news monitor is rebuilt in place (settings, prices), except
its master switch. Risk and universe in the broker process, guard settings, and
the backend, broker and data files need a restart of the process that reads them;
reload does nothing for those.
"""

import asyncio
from pathlib import Path

from backend.scheduler_control import SchedulerControl
from backend.services import AppServices
from core.settings import (
    ConfigMissingError,
    RiskSettings,
    UniverseSettings,
    load_settings,
)
from meeting.config import MeetingConfig, RolesConfig, validate_meeting_safety
from meeting.costs import PricingConfig
from meeting.runner import MeetingRunner
from newswatch.settings import NewsWatchSettings
from notify.settings import NotifySettings
from scheduler.settings import SchedulerSettings


class LiveConfig:
    def __init__(
        self,
        config_dir: Path,
        runner: MeetingRunner,
        scheduler: SchedulerControl,
        services: AppServices,
    ) -> None:
        self._config_dir = config_dir
        self._runner = runner
        self._scheduler = scheduler
        self._services = services

    def _load_meeting_configs(self) -> tuple[RolesConfig, MeetingConfig, RiskSettings]:
        roles = load_settings(RolesConfig, "roles", self._config_dir)
        meetings = load_settings(MeetingConfig, "meeting", self._config_dir)
        validate_meeting_safety(meetings, roles)
        return roles, meetings, load_settings(RiskSettings, "risk", self._config_dir)

    async def reload(self, name: str) -> None:
        if name in ("meeting", "roles", "risk"):
            roles, meetings, risk = await asyncio.to_thread(self._load_meeting_configs)
            self._runner.update_config(roles=roles, meetings=meetings, risk=risk)
            self._services.roles = roles
            self._services.meetings = meetings
            if self._services.reflector is not None:
                self._services.reflector.update_config(
                    roles=roles, meetings=meetings, risk=risk
                )
            if self._services.breakers is not None:
                self._services.breakers.update_config(meetings.provider_breaker)
            if self._services.recovery_alerts is not None:
                self._services.recovery_alerts.update_config(meetings.recovery)
        elif name == "scheduler":
            try:
                settings = await asyncio.to_thread(
                    load_settings, SchedulerSettings, "scheduler", self._config_dir
                )
            except ConfigMissingError:
                settings = None
            self._services.budget = settings
            try:
                await self._scheduler.apply(settings)
            finally:
                # Even if starting or stopping raised, show what is running.
                self._services.lists.scheduler_on = self._scheduler.running
        elif name == "pricing":
            pricing = await asyncio.to_thread(
                load_settings, PricingConfig, "pricing", self._config_dir
            )
            self._services.pricing = pricing
            self._runner.update_config(pricing=pricing)
            if self._services.reflector is not None:
                self._services.reflector.update_config(
                    roles=self._services.roles,
                    meetings=self._services.meetings,
                    pricing=pricing,
                )
            if self._services.llm_router is not None:
                self._services.llm_router.update_pricing(pricing)
            await self._rebuild_news()
        elif name == "universe":
            universe = await asyncio.to_thread(
                load_settings, UniverseSettings, "universe", self._config_dir
            )
            self._services.universe = universe
            self._runner.update_config(universe=universe)
            self._services.lists.universe = universe
            self._scheduler.update_universe(universe)
        elif name == "newswatch":
            await self._rebuild_news()
        elif name == "notify":
            try:
                notify = await asyncio.to_thread(
                    load_settings, NotifySettings, "notify", self._config_dir
                )
            except ConfigMissingError:
                notify = NotifySettings()
            self._services.notify_prefs.update(notify)

    async def _rebuild_news(self) -> None:
        """Rebuild the running news monitor from the file; off stays off (turning
        it on needs a restart, which opens the news store)."""
        control = self._services.news_control
        if control is None:
            return
        try:
            settings = await asyncio.to_thread(
                load_settings, NewsWatchSettings, "newswatch", self._config_dir
            )
        except ConfigMissingError:
            return
        await control.rebuild(settings)
        self._services.newswatch = control.monitor
