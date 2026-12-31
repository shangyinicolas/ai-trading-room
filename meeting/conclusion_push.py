"""The push for a finished meeting: what it concluded, in plain words.

Sent exactly once per meeting (the claim in ``meeting_pushes`` survives a restart
and a resume). The text comes from the stored conclusion: the manager's own
summary and follow-ups (model-written), the real final decisions and order
results, and lines code computes (the next scheduled meeting, the next
high-impact release, orders queued for the open). A meeting that ended without a
conclusion gets one short honest line, or nothing when the kind has no close
stage. Nothing is invented to fill a gap, and nothing here can raise.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Protocol

from core.clock import Clock
from meeting.conclusion import Conclusion
from meeting.data_status import DataStatus
from meeting.events import EventType
from meeting.role_lines import build_role_lines
from meeting.store import MeetingRecord, MeetingStore, QueuedOrderStatus
from notify.models import Notice, NoticeKind, RichMessage
from notify.render import (
    AbsenceLine,
    DataProblemLine,
    SymbolLine,
    render_absence_lines,
    render_conclusion,
    render_data_lines,
    render_incomplete,
    render_role_lines,
    render_switch_lines,
    safe_message,
)
from notify.settings import NotifyPrefs

logger = logging.getLogger(__name__)

type NextMeeting = Callable[[datetime], Awaitable[datetime | None]]
type NextRelease = Callable[[datetime], tuple[str, datetime] | None]
"""The title and start of the next high-impact release after the given time."""


class Sender(Protocol):
    """The part of the notifier this module uses."""

    async def send(self, notice: Notice | RichMessage) -> bool: ...


_INCOMPLETE = {"timeout", "failed", "interrupted"}


class ConclusionPusher:
    def __init__(
        self,
        *,
        store: MeetingStore,
        notifier: Sender,
        prefs: NotifyPrefs,
        clock: Clock,
        next_meeting: NextMeeting | None = None,
        next_release: NextRelease | None = None,
        scheduler_running: Callable[[], bool] = lambda: False,
        role_names: Callable[[], Mapping[str, str]] = lambda: {},
    ) -> None:
        self._store = store
        self._notifier = notifier
        self._prefs = prefs
        self._clock = clock
        self._next_meeting = next_meeting
        self._next_release = next_release
        self._scheduler_running = scheduler_running
        self._role_names = role_names

    async def conclude(self, meeting_id: str, outcome: str) -> None:
        """Push once for ``meeting_id``; ``outcome`` is how the runner ended it.
        Never raises."""
        try:
            await self._conclude(meeting_id, outcome)
        except Exception:
            logger.exception("finished-meeting push failed for %s", meeting_id)

    async def _conclude(self, meeting_id: str, outcome: str) -> None:
        record = await self._store.get_meeting(meeting_id)
        if record is None:
            return
        stored = await self._store.conclusion(meeting_id)
        if stored is None and outcome not in _INCOMPLETE:
            logger.info("no conclusion for %s; no push", meeting_id)
            return
        if not await self._store.claim_conclusion_push(
            meeting_id,
            "conclusion" if stored is not None else outcome,
            self._clock.now(),
        ):
            return
        if stored is not None:
            message = await self._conclusion_message(record, stored)
        else:
            message = safe_message(
                lambda: render_incomplete(kind=record.kind, reason=outcome),
                lambda: _fallback(record, "Meeting did not finish."),
            )
        await self._send(record.meeting_id, message)

    async def _send(self, meeting_id: str, message: Notice | RichMessage) -> None:
        """Send it; when Telegram carried it, remember which meeting it was for,
        so a reply to it finds the meeting."""
        deliver = getattr(self._notifier, "deliver", None)
        if deliver is None:
            await self._notifier.send(message)
            return
        delivery = await deliver(message)
        if delivery.message_id is None:
            return
        try:
            await self._store.record_push_message(
                delivery.message_id, meeting_id, self._clock.now()
            )
        except Exception:
            logger.exception("could not remember the push of %s", meeting_id)

    async def _conclusion_message(
        self, record: MeetingRecord, stored: dict[str, object]
    ) -> Notice | RichMessage:
        now = self._clock.now()

        try:
            conclusion = Conclusion.model_validate(stored)
        except Exception:
            logger.exception("unreadable conclusion for %s", record.meeting_id)
            return _fallback(record, "Meeting finished.")
        # Each extra is optional: one that fails is left out, the push still goes.
        next_meeting = await self._next_scheduled(now)
        queued = await self._queued_or_none(record.meeting_id)
        release = self._release(now)
        duration = (
            None
            if record.ended_at is None
            else int((record.ended_at - record.started_at).total_seconds() / 60 + 0.5)
        )
        role_lines = await self._role_lines(record.meeting_id, conclusion)
        data_lines = await self._data_lines(record.meeting_id)
        return safe_message(
            lambda: render_conclusion(
                kind=record.kind,
                duration_min=duration,
                summary=conclusion.summary,
                symbols=[
                    SymbolLine(
                        symbol=s.symbol,
                        rating=s.rating,
                        target_weight=s.target_weight_pct,
                        order_status=s.order_status,
                    )
                    for s in conclusion.symbols
                ],
                model_steps=conclusion.next_steps,
                next_meeting=next_meeting,
                next_release=release,
                queued_symbols=queued,
                absent_lines=_diagnosis(conclusion),
                data_lines=data_lines,
                switch_lines=render_switch_lines(
                    [(s.role, s.model) for s in conclusion.switches]
                ),
                role_lines=role_lines,
                reply_hint=self._prefs.telegram.inbound.enabled,
            ),
            lambda: _fallback(record, "Meeting finished."),
        )

    async def _role_lines(self, meeting_id: str, conclusion: Conclusion) -> list[str]:
        """Each role's line, or nothing; a failure here is left out."""
        try:
            events = await self._store.events(meeting_id)
            lines = build_role_lines(events, conclusion, self._role_names())
            return render_role_lines(
                lines,
                chars=self._prefs.telegram.role_line_chars,
            )
        except Exception:
            logger.exception("role lines failed for %s", meeting_id)
            return []

    async def _data_lines(self, meeting_id: str) -> list[str]:
        """The stale and missing data sources of this meeting, each once, or
        nothing; a failure here is left out."""
        try:
            problems: list[DataProblemLine] = []
            for event in await self._store.events(meeting_id):
                if event.type is not EventType.DATA_STATUS:
                    continue
                status = DataStatus.model_validate(event.content)
                problems.extend(
                    DataProblemLine(
                        symbol=status.symbol,
                        source=item.source,
                        state=item.state.value,
                        detail=item.detail,
                    )
                    for item in status.problems
                )
            return render_data_lines(problems)
        except Exception:
            logger.exception("data problems failed for %s", meeting_id)
            return []

    async def _next_scheduled(self, now: datetime) -> datetime | None:
        if self._next_meeting is None:
            return None
        try:
            return await self._next_meeting(now)
        except Exception:
            logger.exception("could not read the next scheduled meeting")
            return None

    async def _queued_or_none(self, meeting_id: str) -> list[str]:
        try:
            return await self._queued_symbols(meeting_id)
        except Exception:
            logger.exception("could not read the queued orders of %s", meeting_id)
            return []

    def _release(self, now: datetime) -> tuple[str, datetime] | None:
        if self._next_release is None:
            return None
        try:
            return self._next_release(now)
        except Exception:
            logger.exception("could not read the next release")
            return None

    async def _queued_symbols(self, meeting_id: str) -> list[str]:
        """Symbols with an order still waiting for the open; empty unless the
        scheduler is running, because only it sends them."""
        if not self._scheduler_running():
            return []
        orders = await self._store.queued_orders(meeting_id)
        return [o.symbol for o in orders if o.status is QueuedOrderStatus.QUEUED]


def _fallback(record: MeetingRecord, text: str) -> Notice:
    return Notice(
        kind=NoticeKind.MEETING,
        title=f"Meeting {record.kind}",
        detail=f"{text} Open the web page for details.",
    )


def _diagnosis(conclusion: Conclusion) -> list[str]:
    """Who was absent and what to do, or nothing; a failure here is left out."""
    try:
        return render_absence_lines(
            [AbsenceLine(a.role, a.code, a.attempts) for a in conclusion.absences],
        )
    except Exception:
        logger.exception("absence diagnosis failed")
        return []
