"""The briefing queue: news worth knowing that did not wake the room.

Items enter from the waker, wait here, and are handed to the next meeting that
starts. Everything is data for the meeting; nothing here can start one.
"""

import logging
from datetime import timedelta

from core.clock import Clock
from meeting.context import BriefingNote
from newswatch.context import BRIEFING_HEADER, format_news
from newswatch.models import (
    BriefingEntry,
    BriefingReason,
    NewsItem,
    Verdict,
    headline_tokens,
    similarity,
)
from newswatch.settings import BriefingSettings
from newswatch.store import NewsStore

logger = logging.getLogger(__name__)

TRIGGER_PREFIX = "news:"
_PEEK_LIMIT = 50


class Briefing:
    def __init__(
        self,
        store: NewsStore,
        settings: BriefingSettings,
        clock: Clock,
        *,
        same_story_similarity: float,
    ) -> None:
        self._store = store
        self._settings = settings
        self._clock = clock
        self._similarity = same_story_similarity

    def update_config(
        self, settings: BriefingSettings, same_story_similarity: float
    ) -> None:
        """Settings saved on the settings page; the next call uses them."""
        self._settings = settings
        self._similarity = same_story_similarity

    @property
    def _since(self):
        return self._clock.now() - timedelta(hours=self._settings.expire_hours)

    async def enqueue(
        self, item: NewsItem, verdict: Verdict, reason: BriefingReason
    ) -> bool:
        """Queue an item. A story already waiting is not queued twice; a
        better-scored version replaces the one waiting. True when queued."""
        tokens = headline_tokens(item.headline)
        for waiting in await self._store.waiting_briefing(self._since, _PEEK_LIMIT):
            if (
                similarity(tokens, headline_tokens(waiting.item.headline))
                < self._similarity
            ):
                continue
            if verdict.score <= waiting.score:
                return False
            await self._store.replace_briefing(
                waiting.item.item_id,
                item.item_id,
                verdict,
                reason,
                self._clock.now(),
            )
            return True
        return await self._store.add_briefing(
            item.item_id, verdict, reason, self._clock.now()
        )

    async def expire(self) -> int:
        return await self._store.expire_briefing(self._since)

    async def claim(self, meeting_id: str, trigger: str) -> list[str]:
        """Hand the waiting items to a meeting that is starting: mark the best
        ones as shown by it and return them as prompt lines. Asking again for
        the same meeting (a resume) returns the same lines."""
        also = (
            trigger[len(TRIGGER_PREFIX) :]
            if trigger.startswith(TRIGGER_PREFIX)
            else None
        )
        await self._store.consume_briefing(
            meeting_id,
            self._clock.now(),
            since=self._since,
            limit=self._settings.max_items,
            also=also,
        )
        shown = [
            entry
            for entry in await self._store.briefing_of(meeting_id)
            if entry.item.item_id != also
        ]
        return render(shown)

    async def peek(self) -> list[BriefingNote]:
        """The waiting items without taking them (the quiet pre-market check)."""
        return [
            BriefingNote(
                score=entry.score,
                urgent_blocked=entry.blocked,
                line=_line(entry),
            )
            for entry in await self._store.waiting_briefing(self._since, _PEEK_LIMIT)
        ]


def _line(entry: BriefingEntry) -> str:
    return format_news(entry.item, score=entry.score, reason=entry.reason, intro=False)


def render(entries: list[BriefingEntry]) -> list[str]:
    """A header and one quoted-data line per item; empty when there is none."""
    if not entries:
        return []
    return [BRIEFING_HEADER, *(f"- {_line(entry)}" for entry in entries)]
