"""The waker: turns a high verdict into an alert, a push, and maybe a meeting.

An item wakes the meeting room only if every gate lets it through: the score
and urgency, the alert window, the daily cap, the cooldown, the same-story check
and the budget. A verdict can never place an order; at most it starts the
manager's cheap check, and the manager may start a meeting, which keeps all its
own risk gates.
"""

import asyncio
import logging
from collections.abc import Callable, Collection
from datetime import datetime, time, timedelta
from typing import Protocol

from core.calendar import TradingCalendar
from core.clock import NEW_YORK, Clock
from meeting.news_check import NewsCheckVerdict
from newswatch.billing import Budget
from newswatch.briefing import Briefing
from newswatch.context import format_news
from newswatch.earnings import WatchProvider
from newswatch.models import (
    Alert,
    AlertAction,
    BriefingReason,
    Category,
    NewsItem,
    Verdict,
    headline_tokens,
    similarity,
)
from newswatch.rules import WatchSets
from newswatch.settings import WakerSettings
from newswatch.store import NewsStore
from notify.models import Notice, NoticeKind, RichMessage
from notify.render import WakeStatus, render_news_wake, safe_message
from notify.settings import NotifyPrefs

logger = logging.getLogger(__name__)

_TITLE_LIMIT = 110
_WAKES = (AlertAction.NOTIFIED, AlertAction.MEETING)


class Sender(Protocol):
    async def send(self, notice: Notice | RichMessage) -> bool: ...


class NewsChecker(Protocol):
    async def news_check(self, material: list[str]) -> NewsCheckVerdict: ...


class MeetingStarter(Protocol):
    async def start(self, kind: str, symbols: list[str], trigger: str) -> str: ...


class Waker:
    def __init__(
        self,
        *,
        settings: WakerSettings,
        store: NewsStore,
        clock: Clock,
        calendar: TradingCalendar,
        watch: WatchProvider,
        budget: Budget,
        notifier: Sender | None = None,
        checker: NewsChecker | None = None,
        starter: MeetingStarter | None = None,
        meeting_kinds: Callable[[], Collection[str]] = lambda: (),
        briefing: Briefing | None = None,
        prefs: NotifyPrefs | None = None,
    ) -> None:
        self._prefs = prefs or NotifyPrefs()
        self._briefing = briefing
        self.settings = settings
        self._store = store
        self._clock = clock
        self._calendar = calendar
        self._watch = watch
        self._budget = budget
        self._notifier = notifier
        self._checker = checker
        self._starter = starter
        self._meeting_kinds = meeting_kinds
        self._lock = asyncio.Lock()

    def _in_window(self, now: datetime) -> bool:
        local = now.astimezone(NEW_YORK)
        if self.settings.trading_days_only and not self._calendar.is_trading_day(
            local.date()
        ):
            return False
        return self.settings.window_start <= local.time() < self.settings.window_end

    def _qualifies(self, verdict: Verdict) -> bool:
        return verdict.score >= self.settings.threshold and (
            verdict.urgency.value in self.settings.urgencies
        )

    async def _wakes_today(self, now: datetime) -> list[Alert]:
        day = now.astimezone(NEW_YORK).date()
        start = datetime.combine(day, time(0), tzinfo=NEW_YORK)
        alerts = await self._store.alerts(limit=200, since=start)
        return [a for a in alerts if a.action in _WAKES]

    async def _same_story(self, item: NewsItem, wakes: list[Alert]) -> bool:
        earlier = await self._store.items_by_ids([a.item_id for a in wakes])
        tokens = headline_tokens(item.headline)
        limit = self.settings.same_story_similarity
        return any(
            similarity(tokens, headline_tokens(e.item.headline)) >= limit
            for e in earlier
        )

    async def consider(self, item: NewsItem, verdict: Verdict) -> Alert | None:
        """Handle one rated item; None when it does not qualify to alert. An
        item that does not wake the room but scored high enough waits in the
        briefing queue for the next meeting."""
        if not self._qualifies(verdict):
            if (
                item.category is not Category.CALENDAR
                and verdict.score >= self.settings.briefing_threshold
            ):
                await self._queue(
                    item,
                    verdict,
                    "not_urgent"
                    if verdict.score >= self.settings.threshold
                    else "below_threshold",
                )
            return None
        async with self._lock:
            return await self._decide(item, verdict)

    async def _record(
        self, item: NewsItem, verdict: Verdict, action: AlertAction, note: str
    ) -> Alert:
        alert = Alert(
            item_id=item.item_id,
            score=verdict.score,
            action=action,
            note=note,
            at=self._clock.now(),
        )
        alert_id = await self._store.add_alert(alert)
        return alert.model_copy(update={"alert_id": alert_id})

    async def _decide(self, item: NewsItem, verdict: Verdict) -> Alert:
        now = self._clock.now()
        if item.category is Category.CALENDAR:
            return await self._heads_up(item, verdict, now)
        wakes = await self._wakes_today(now)
        blocked = await self._blocked(item, now, wakes)
        if blocked is not None:
            text, code = blocked
            if code is not None:
                await self._queue(item, verdict, code)
            return await self._record(item, verdict, AlertAction.RECORDED, text)
        alert = await self._record(item, verdict, AlertAction.NOTIFIED, "")
        wakes_today = len(wakes) + 1
        meeting_id, why, pushed = await self._escalate_and_push(
            item, verdict, wakes_today
        )
        queued = False
        if meeting_id is None or alert.alert_id is None:
            if why is not None:
                queued = await self._queue(item, verdict, why)
            if not pushed:
                await self._push_wake(
                    item,
                    verdict,
                    WakeStatus.QUEUED if queued else WakeStatus.NOTHING,
                    wakes_today,
                )
            return alert
        await self._store.attach_meeting(alert.alert_id, meeting_id)
        if not pushed:
            await self._push_wake(item, verdict, WakeStatus.STARTING, wakes_today)
        return alert.model_copy(
            update={"action": AlertAction.MEETING, "meeting_id": meeting_id}
        )

    async def _heads_up(self, item: NewsItem, verdict: Verdict, now: datetime) -> Alert:
        """A scheduled event is near: a push only. It starts no meeting and does
        not count against the cap or the cooldown, which are for news."""
        if not self._in_window(now):
            return await self._record(
                item, verdict, AlertAction.RECORDED, "outside the alert window"
            )
        alert = await self._record(
            item, verdict, AlertAction.HEADS_UP, "heads-up only, no meeting"
        )
        await self._push_wake(item, verdict, WakeStatus.NOTHING, None, heads_up=True)
        return alert

    async def _queue(
        self, item: NewsItem, verdict: Verdict, reason: BriefingReason
    ) -> bool:
        """True when the item now waits in the briefing for the next meeting."""
        if self._briefing is None:
            return False
        try:
            await self._briefing.enqueue(item, verdict, reason)
        except Exception:
            logger.exception("could not queue %s for the next meeting", item.item_id)
            return False
        return True

    async def _blocked(
        self, item: NewsItem, now: datetime, wakes: list[Alert]
    ) -> tuple[str, BriefingReason | None] | None:
        """Why the item may not wake the room, and the queue reason for it. A
        story that already woke the room today is not queued again."""
        if not self._in_window(now):
            return "outside the alert window", "blocked_window"
        if len(wakes) >= self.settings.max_per_day:
            return "daily alert cap reached", "blocked_cap"
        cooldown = timedelta(minutes=self.settings.cooldown_minutes)
        if wakes and now - max(a.at for a in wakes) < cooldown:
            return "cooldown after the last alert", "blocked_cooldown"
        if await self._same_story(item, wakes):
            return "same story as an earlier alert today", None
        return None

    async def _escalate_and_push(
        self, item: NewsItem, verdict: Verdict, wakes_today: int
    ) -> tuple[str | None, BriefingReason | None, bool]:
        """Run the manager's check and meeting start. The push waits for the
        answer so it can say truthfully whether a meeting is coming; if the check
        is slower than ``push_wait_s`` the push goes out first, saying the room is
        still deciding (the third value is True then). The push is never skipped."""
        task = asyncio.ensure_future(self._escalate(item, verdict))
        pushed = False
        try:
            if self.settings.notify and self._notifier is not None:
                done, _ = await asyncio.wait({task}, timeout=self.settings.push_wait_s)
                if not done:
                    await self._push_wake(
                        item, verdict, WakeStatus.DECIDING, wakes_today
                    )
                    pushed = True
            meeting_id, why = await task
        except BaseException:
            task.cancel()
            raise
        return meeting_id, why, pushed

    async def _held_affected(self, item: NewsItem, verdict: Verdict) -> list[str]:
        """Held symbols the item or the rating names; none when the holdings
        cannot be read. Names only: never a quantity or a value."""
        try:
            holdings = (await self._watch()).holdings
        except Exception:
            logger.exception("could not read holdings for the push")
            return []
        named = dict.fromkeys([*item.symbols, *verdict.affected_symbols])
        return [symbol for symbol in named if symbol in holdings]

    async def _push_wake(
        self,
        item: NewsItem,
        verdict: Verdict,
        status: WakeStatus,
        wakes_today: int | None,
        *,
        heads_up: bool = False,
    ) -> None:
        if not self.settings.notify or self._notifier is None:
            return
        title = item.headline
        if len(title) > _TITLE_LIMIT:
            title = title[: _TITLE_LIMIT - 3].rstrip() + "..."
        try:
            held = await self._held_affected(item, verdict)
            message = safe_message(
                lambda: render_news_wake(
                    headline=verdict.headline_local or item.headline,
                    source=item.source,
                    published_at=item.published_at,
                    now=self._clock.now(),
                    reason=verdict.reason,
                    score=verdict.score,
                    held_affected=held,
                    status=status,
                    wakes_today=wakes_today,
                    max_per_day=self.settings.max_per_day,
                    heads_up=heads_up,
                    tickers=list(
                        dict.fromkeys([*item.symbols, *verdict.affected_symbols])
                    ),
                    direction=verdict.direction.value,
                    urgency=verdict.urgency.value,
                    url=item.url,
                ),
                lambda: Notice(
                    kind=NoticeKind.NEWS,
                    title=f"News: {title}",
                    detail=f"Source: {item.source}",
                ),
            )
            await self._notifier.send(message)
        except Exception:
            logger.exception("news push failed")

    async def _escalate(
        self, item: NewsItem, verdict: Verdict
    ) -> tuple[str | None, BriefingReason | None]:
        """Run the manager's check and, if it says so, start a news meeting.
        Any failure or refusal means no meeting; the second value is then why,
        for the briefing queue."""
        if self._checker is None or self._starter is None:
            return None, "not_escalated"
        kind = next(
            (k for k in self.settings.meeting_kinds if k in self._meeting_kinds()),
            None,
        )
        if kind is None:
            logger.warning(
                "no meeting kind from %s exists", self.settings.meeting_kinds
            )
            return None, "not_escalated"
        try:
            if await self._budget.refusal() is not None:
                logger.info("news meeting skipped: budget reached")
                return None, "blocked_budget"
            watch = await self._watch()
            symbols = self._symbols(item, verdict, watch)
            if not symbols:
                logger.info("news meeting skipped: no symbol to discuss")
                return None, "not_escalated"
            material = [
                format_news(item, score=verdict.score, reason=verdict.reason),
                f"Held symbols: {', '.join(sorted(watch.holdings)) or 'none'}. "
                f"Listed symbols: {', '.join(sorted(watch.listed)) or 'none'}.",
            ]
            check = await self._checker.news_check(material)
            if not check.escalate:
                logger.info("news check held: %s", check.reason)
                return None, "check_declined"
            meeting_id = await self._starter.start(
                kind, symbols, trigger=f"news:{item.item_id}"
            )
            return meeting_id, None
        except Exception:
            logger.exception("news check or meeting start failed")
            return None, "not_escalated"

    def _symbols(self, item: NewsItem, verdict: Verdict, watch: WatchSets) -> list[str]:
        """Symbols the item or the rating names that a meeting may take up; for
        a broad item with none, the held symbols."""
        named = [*item.symbols, *verdict.affected_symbols]
        picked = list(dict.fromkeys(s for s in named if s in watch.tradable))
        if not picked:
            picked = sorted(watch.holdings)
        return picked[: self.settings.max_symbols]
