"""Meeting events and the write-then-publish event log.

Every event is stored in meetings.db before any subscriber sees it, so a replay
from the database is exactly what was shown live.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from core.clock import Clock

if TYPE_CHECKING:
    from meeting.store import MeetingStore

logger = logging.getLogger(__name__)

USER = "user"
SYSTEM = "system"


class EventType(StrEnum):
    SPEECH = "speech"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    STATUS = "status"
    DECISION = "decision"
    MODIFICATION = "modification"
    USER_MESSAGE = "user_message"
    COUNTDOWN = "countdown"
    ORDER_STATUS = "order_status"
    ABSENCE = "absence"
    ERROR = "error"
    LIST_REVIEW = "list_review"
    CHART = "chart"
    INVITATION = "invitation"
    DATA_STATUS = "data_status"


class Event(BaseModel):
    model_config = ConfigDict(
        frozen=True, json_schema_serialization_defaults_required=True
    )

    meeting_id: str
    seq: int
    at: datetime
    sender: str
    """A role id, ``user`` or ``system``."""
    type: EventType
    symbol: str | None = None
    decision_id: str | None = None
    parent_seq: int | None = None
    content: dict[str, Any]


_CLOSED = object()


class EventSubscription:
    """Live events in order; ends when closed or dropped for falling behind."""

    def __init__(self, log: "EventLog", queue_size: int) -> None:
        self._log = log
        self._queue: asyncio.Queue[Event | object] = asyncio.Queue(queue_size)
        self.is_dropped = False

    def _offer(self, event: Event) -> bool:
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            self.is_dropped = True
            return False
        return True

    def close(self) -> None:
        """Stop receiving; a consumer waiting on this subscription ends."""
        self._log._remove(self)
        # Wake a consumer already waiting on this queue: clear it, then post
        # the end marker on the same queue (a fresh queue would never wake it).
        while not self._queue.empty():
            self._queue.get_nowait()
        self._queue.put_nowait(_CLOSED)

    def __aiter__(self) -> AsyncIterator[Event]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[Event]:
        while True:
            item = await self._queue.get()
            if item is _CLOSED or not isinstance(item, Event):
                return
            yield item
            if self.is_dropped and self._queue.empty():
                return


class EventLog:
    def __init__(
        self, store: "MeetingStore", clock: Clock, queue_size: int = 1000
    ) -> None:
        self._store = store
        self._clock = clock
        self._queue_size = queue_size
        self._subscriptions: list[EventSubscription] = []

    @property
    def subscriber_count(self) -> int:
        return len(self._subscriptions)

    async def append(
        self,
        meeting_id: str,
        sender: str,
        type: EventType,
        content: dict[str, Any],
        *,
        symbol: str | None = None,
        decision_id: str | None = None,
        parent_seq: int | None = None,
        key: str | None = None,
    ) -> Event:
        """Store an event, then hand it to every live subscriber.

        An event with a ``key`` this meeting has already used is not stored or
        published again; the earlier one is returned (crash resume).
        """
        event, created = await self._store.append_event(
            meeting_id=meeting_id,
            at=self._clock.now(),
            sender=sender,
            type=type,
            symbol=symbol,
            decision_id=decision_id,
            parent_seq=parent_seq,
            content=content,
            key=key,
        )
        if not created:
            return event
        for subscription in list(self._subscriptions):
            if not subscription._offer(event):
                # A slow viewer must never hold up a meeting; it can catch up
                # from the database by sequence number after reconnecting.
                logger.warning("dropping a subscriber that fell behind")
                self._remove(subscription)
        return event

    def subscribe(self) -> EventSubscription:
        subscription = EventSubscription(self, self._queue_size)
        self._subscriptions.append(subscription)
        return subscription

    def _remove(self, subscription: EventSubscription) -> None:
        if subscription in self._subscriptions:
            self._subscriptions.remove(subscription)
