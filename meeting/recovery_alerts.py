"""Tell the user when a key or a balance, not chance, is what broke a call.

Only an auth or quota failure is pushed: those need a person, and retrying them
helps nothing. One push per provider and problem within the cooldown, kept in
memory (a restart may repeat one). The message names the provider and what to
do, never a key or any error text. Nothing here raises.
"""

import logging
from datetime import datetime, timedelta
from typing import Protocol

from core.clock import Clock
from meeting.config import RecoveryConfig
from meeting.recovery import Reason
from notify.models import Notice, NoticeKind, RichMessage
from notify.render import render_provider_alert, safe_message
from notify.settings import NotifyPrefs

logger = logging.getLogger(__name__)

_ALERTED = {Reason.AUTH, Reason.QUOTA}


class Sender(Protocol):
    async def send(self, notice: Notice | RichMessage) -> bool: ...


class RecoveryAlerts:
    def __init__(
        self,
        notifier: Sender,
        prefs: NotifyPrefs,
        clock: Clock,
        config: RecoveryConfig,
    ) -> None:
        self._notifier = notifier
        self._prefs = prefs
        self._clock = clock
        self._config = config
        self._last: dict[tuple[str, Reason], datetime] = {}

    def update_config(self, config: RecoveryConfig) -> None:
        self._config = config

    async def provider_failed(self, provider: str | None, reason: Reason) -> None:
        if reason not in _ALERTED:
            return
        name = provider or "?"
        now = self._clock.now()
        last = self._last.get((name, reason))
        cooldown = timedelta(minutes=self._config.alert_cooldown_minutes)
        if last is not None and now - last < cooldown:
            return
        self._last[(name, reason)] = now
        try:
            message = safe_message(
                lambda: render_provider_alert(provider=name, reason=reason.value),
                lambda: Notice(
                    kind=NoticeKind.PROVIDER_PAUSED,
                    title="LLM provider needs attention",
                    detail=f"{name}: {reason.value}",
                ),
            )
            await self._notifier.send(message)
        except Exception:
            logger.exception("provider alert for %s did not go out", name)
