"""meetings.db access; the backend is its only writer."""

import asyncio
import functools
import json
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Self

import aiosqlite
from pydantic import BaseModel

from core.clock import require_aware
from core.domain import Rating, Side
from core.sqlite import open_database
from meeting.events import Event, EventType
from reflection.records import Lesson, LessonPlan
from trackrecord.models import Call, CallKind, SourceRow
from universe.consideration import SEED_SOURCE, ListAction, ListChange

_MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_KEEP_TRACK_RECORDS = 30
_KEEP_STRATEGY_SNAPSHOTS = 30


@dataclass(frozen=True)
class CoreReview:
    """One review of the core ETF's weight: what the rule said and what the
    meeting chose, kept side by side so the two can be compared later."""

    meeting_id: str
    day: date
    reduce_only: bool
    """A review called by a sharp fall, which may only cut or keep the weight."""
    suggested_pct: Decimal
    target_pct: Decimal
    reason: str
    benchmark_usd: Decimal
    average_usd: Decimal


_SELECT_MEETINGS = (
    "SELECT meeting_id, kind, trigger, symbols_json, status, started_at_utc, "
    "ended_at_utc FROM meetings"
)
_SELECT_EVENTS = (
    "SELECT meeting_id, seq, at_utc, sender, type, symbol, decision_id, parent_seq, "
    "content_json FROM events"
)
_SELECT_QUEUED = (
    "SELECT queue_id, meeting_id, decision_id, symbol, side, qty, limit_price_usd, "
    "rating, status, created_at_utc FROM queued_orders"
)


class MeetingStatus(StrEnum):
    RUNNING = "running"
    FINISHED = "finished"
    ABANDONED = "abandoned"


class QueuedOrderStatus(StrEnum):
    QUEUED = "queued"
    SENDING = "sending"
    SENT = "sent"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    FAILED = "failed"
    """The send raised and the broker has no order for it."""
    UNCERTAIN = "uncertain"
    """The send raised and the broker could not be asked; check by hand."""


@dataclass(frozen=True)
class MeetingRecord:
    meeting_id: str
    kind: str
    trigger: str
    symbols: tuple[str, ...]
    status: MeetingStatus
    started_at: datetime
    ended_at: datetime | None


@dataclass(frozen=True)
class QueuedOrder:
    """A pre-market order waiting for the open."""

    queue_id: str
    meeting_id: str
    decision_id: str
    symbol: str
    side: Side
    qty: Decimal
    limit_price_usd: Decimal
    rating: Rating
    status: QueuedOrderStatus
    created_at: datetime


@dataclass(frozen=True)
class LlmUsageRow:
    """One LLM call's tokens and cost, as recorded in llm_usage."""

    meeting_id: str
    role_id: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: Decimal
    cost_aud: Decimal


@dataclass(frozen=True)
class JobRun:
    key: str
    day: date
    status: str
    meeting_id: str | None
    reason: str | None
    at: datetime


@dataclass(frozen=True)
class QuietBaseline:
    """The state after a full pre-market meeting and its release;
    a None price was unavailable when recorded."""

    day: date
    meeting_id: str
    recorded_at: datetime
    holdings: dict[str, Decimal]
    list_symbols: tuple[str, ...]
    prices: dict[str, Decimal | None]


def _utc(moment: datetime) -> str:
    return require_aware(moment).astimezone(UTC).isoformat()


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def _meeting(row: aiosqlite.Row) -> MeetingRecord:
    return MeetingRecord(
        meeting_id=row[0],
        kind=row[1],
        trigger=row[2],
        symbols=tuple(json.loads(row[3])),
        status=MeetingStatus(row[4]),
        started_at=_parse(row[5]),
        ended_at=None if row[6] is None else _parse(row[6]),
    )


def _event(row: aiosqlite.Row) -> Event:
    return Event(
        meeting_id=row[0],
        seq=row[1],
        at=_parse(row[2]),
        sender=row[3],
        type=EventType(row[4]),
        symbol=row[5],
        decision_id=row[6],
        parent_seq=row[7],
        content=json.loads(row[8]),
    )


def _queued(row: aiosqlite.Row) -> QueuedOrder:
    return QueuedOrder(
        queue_id=row[0],
        meeting_id=row[1],
        decision_id=row[2],
        symbol=row[3],
        side=Side(row[4]),
        qty=Decimal(row[5]),
        limit_price_usd=Decimal(row[6]),
        rating=Rating(row[7]),
        status=QueuedOrderStatus(row[8]),
        created_at=_parse(row[9]),
    )


@dataclass(frozen=True)
class NewProposal:
    """A proposal the coach filed; invalid ones are stored as ``failed``."""

    kind: str
    role_id: str
    payload: dict[str, Any]
    reason: str
    base_fingerprint: str
    status: str = "pending"
    result: str | None = None


@dataclass(frozen=True)
class ProposalRecord:
    proposal_id: int
    reflection_id: int
    kind: str
    role_id: str
    payload: dict[str, Any]
    reason: str
    base_fingerprint: str
    status: str
    result: str | None
    decided_at: datetime | None


@dataclass(frozen=True)
class ReflectionRecord:
    reflection_id: int
    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    headline: str | None
    summary: str | None
    interviews: list[dict[str, Any]]
    notes: list[str]
    lesson_changes: list[dict[str, Any]]
    error: str | None
    proposals: list[ProposalRecord]


_SELECT_PROPOSALS = (
    "SELECT proposal_id, reflection_id, kind, role_id, payload_json, reason, "
    "base_fingerprint, status, result, decided_at FROM proposals"
)


def _proposal_record(row: aiosqlite.Row) -> ProposalRecord:
    return ProposalRecord(
        proposal_id=row[0],
        reflection_id=row[1],
        kind=row[2],
        role_id=row[3],
        payload=json.loads(row[4]),
        reason=row[5],
        base_fingerprint=row[6],
        status=row[7],
        result=row[8],
        decided_at=None if row[9] is None else _parse(row[9]),
    )


def _proposal_row(reflection_id: int, proposal: NewProposal) -> tuple[Any, ...]:
    return (
        reflection_id,
        proposal.kind,
        proposal.role_id,
        json.dumps(proposal.payload),
        proposal.reason,
        proposal.base_fingerprint,
        proposal.status,
        proposal.result,
    )


@dataclass(frozen=True)
class AttendanceReviewRecord:
    meeting_id: str
    kind: str
    created_at: datetime
    review: dict[str, Any]


class ConfigVersion(BaseModel):
    version_id: int
    target: str
    """A config group name, or prompt:<key> for a role prompt."""
    saved_at: datetime
    before_text: str | None
    """The file before the save; None when it did not exist."""
    after_text: str
    changes: list[str]
    """Dotted paths of the values that changed."""


_VERSION_COLUMNS = "version_id, target, saved_at, before_text, after_text, changes_json"


def _version(row: aiosqlite.Row) -> ConfigVersion:
    return ConfigVersion(
        version_id=row[0],
        target=row[1],
        saved_at=_parse(row[2]),
        before_text=row[3],
        after_text=row[4],
        changes=json.loads(row[5]),
    )


def _serialized[**P, R](
    method: Callable[P, Awaitable[R]],
) -> Callable[P, Awaitable[R]]:
    """Run one store call at a time on the shared connection.

    Stages run concurrently (the analysts), and SQLite refuses to commit while
    another task's statement is still open on the same connection.
    """

    @functools.wraps(method)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        store = args[0]
        assert isinstance(store, MeetingStore)
        async with store._lock:
            return await method(*args, **kwargs)

    return wrapper


class MeetingStore:
    def __init__(self, db: aiosqlite.Connection) -> None:
        self._db = db
        self._lock = asyncio.Lock()

    @classmethod
    async def open(cls, path: Path) -> Self:
        return cls(await open_database(path, _MIGRATIONS_DIR))

    @_serialized
    async def close(self) -> None:
        await self._db.close()

    # --- meetings ---------------------------------------------------------------

    @_serialized
    async def create_meeting(self, record: MeetingRecord) -> None:
        await self._db.execute(
            "INSERT INTO meetings (meeting_id, kind, trigger, symbols_json, status, "
            "started_at_utc, ended_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                record.meeting_id,
                record.kind,
                record.trigger,
                json.dumps(list(record.symbols)),
                record.status.value,
                _utc(record.started_at),
                None if record.ended_at is None else _utc(record.ended_at),
            ),
        )
        await self._db.commit()

    @_serialized
    async def set_meeting_symbols(
        self, meeting_id: str, symbols: Sequence[str]
    ) -> None:
        await self._db.execute(
            "UPDATE meetings SET symbols_json = ? WHERE meeting_id = ?",
            (json.dumps(list(symbols)), meeting_id),
        )
        await self._db.commit()

    @_serialized
    async def set_meeting_status(
        self, meeting_id: str, status: MeetingStatus, at: datetime
    ) -> None:
        ended = None if status is MeetingStatus.RUNNING else _utc(at)
        await self._db.execute(
            "UPDATE meetings SET status = ?, ended_at_utc = ? WHERE meeting_id = ?",
            (status.value, ended, meeting_id),
        )
        await self._db.commit()

    @_serialized
    async def get_meeting(self, meeting_id: str) -> MeetingRecord | None:
        async with self._db.execute(
            _SELECT_MEETINGS + " WHERE meeting_id = ?", (meeting_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else _meeting(row)

    @_serialized
    async def list_meetings(
        self,
        limit: int,
        before: datetime | None = None,
        status: MeetingStatus | None = None,
    ) -> list[MeetingRecord]:
        """Newest first; ``before`` pages back through older meetings."""
        clauses: list[str] = []
        params: list[str | int] = []
        if before is not None:
            clauses.append("started_at_utc < ?")
            params.append(_utc(before))
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        async with self._db.execute(
            _SELECT_MEETINGS + where + " ORDER BY started_at_utc DESC LIMIT ?",
            params,
        ) as cursor:
            rows = await cursor.fetchall()
        return [_meeting(row) for row in rows]

    @_serialized
    async def meetings_started_since(self, at: datetime) -> list[MeetingRecord]:
        """Meetings started strictly after ``at``, oldest first."""
        async with self._db.execute(
            _SELECT_MEETINGS + " WHERE started_at_utc > ? ORDER BY started_at_utc",
            (_utc(at),),
        ) as cursor:
            rows = await cursor.fetchall()
        return [_meeting(row) for row in rows]

    # --- quiet pre-market baselines ---------------------------------------------

    @_serialized
    async def record_baseline(self, baseline: QuietBaseline) -> None:
        await self._db.execute(
            "INSERT INTO quiet_baselines (day, meeting_id, recorded_at_utc, "
            "holdings_json, list_symbols_json, prices_json) VALUES (?, ?, ?, ?, ?, ?)",
            (
                baseline.day.isoformat(),
                baseline.meeting_id,
                _utc(baseline.recorded_at),
                json.dumps({s: str(q) for s, q in baseline.holdings.items()}),
                json.dumps(list(baseline.list_symbols)),
                json.dumps(
                    {
                        s: None if p is None else str(p)
                        for s, p in baseline.prices.items()
                    }
                ),
            ),
        )
        await self._db.commit()

    @_serialized
    async def latest_baseline(self) -> QuietBaseline | None:
        async with self._db.execute(
            "SELECT day, meeting_id, recorded_at_utc, holdings_json, "
            "list_symbols_json, prices_json FROM quiet_baselines "
            "ORDER BY recorded_at_utc DESC, baseline_id DESC LIMIT 1"
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        holdings: dict[str, str] = json.loads(row[3])
        prices: dict[str, str | None] = json.loads(row[5])
        return QuietBaseline(
            day=date.fromisoformat(str(row[0])),
            meeting_id=str(row[1]),
            recorded_at=_parse(str(row[2])),
            holdings={s: Decimal(q) for s, q in holdings.items()},
            list_symbols=tuple(json.loads(row[4])),
            prices={s: None if p is None else Decimal(p) for s, p in prices.items()},
        )

    # --- events -----------------------------------------------------------------

    @_serialized
    async def append_event(
        self,
        *,
        meeting_id: str,
        at: datetime,
        sender: str,
        type: EventType,
        symbol: str | None,
        decision_id: str | None,
        parent_seq: int | None,
        content: dict[str, Any],
        key: str | None = None,
    ) -> tuple[Event, bool]:
        """Insert with the next sequence number in one statement, so concurrent
        appends can never share a number.

        With a ``key`` already used in this meeting, nothing is written and the
        earlier event is returned; the flag says whether a new event was made.
        """
        if key is not None:
            async with self._db.execute(
                _SELECT_EVENTS + " WHERE meeting_id = ? AND event_key = ?",
                (meeting_id, key),
            ) as cursor:
                existing = await cursor.fetchone()
            if existing is not None:
                return _event(existing), False
        content_json = json.dumps(content, sort_keys=True, default=str)
        async with self._db.execute(
            "INSERT INTO events (meeting_id, seq, at_utc, sender, type, symbol, "
            "decision_id, parent_seq, content_json, event_key) "
            "SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ?, ?, ?, ?, ? "
            "FROM events WHERE meeting_id = ? RETURNING seq",
            (
                meeting_id,
                _utc(at),
                sender,
                type.value,
                symbol,
                decision_id,
                parent_seq,
                content_json,
                key,
                meeting_id,
            ),
        ) as cursor:
            row = await cursor.fetchone()
        await self._db.commit()
        if row is None:
            raise RuntimeError("event insert returned no sequence number")
        event = Event(
            meeting_id=meeting_id,
            seq=row[0],
            at=_parse(_utc(at)),
            sender=sender,
            type=type,
            symbol=symbol,
            decision_id=decision_id,
            parent_seq=parent_seq,
            content=json.loads(content_json),
        )
        return event, True

    @_serialized
    async def get_event(self, meeting_id: str, seq: int) -> Event | None:
        async with self._db.execute(
            _SELECT_EVENTS + " WHERE meeting_id = ? AND seq = ?", (meeting_id, seq)
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else _event(row)

    @_serialized
    async def event_by_key(self, meeting_id: str, key: str) -> Event | None:
        async with self._db.execute(
            _SELECT_EVENTS + " WHERE meeting_id = ? AND event_key = ?",
            (meeting_id, key),
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else _event(row)

    @_serialized
    async def events(self, meeting_id: str, after_seq: int = 0) -> list[Event]:
        async with self._db.execute(
            _SELECT_EVENTS + " WHERE meeting_id = ? AND seq > ? ORDER BY seq",
            (meeting_id, after_seq),
        ) as cursor:
            rows = await cursor.fetchall()
        return [_event(row) for row in rows]

    # --- decisions, modifications, usage -------------------------------------------

    @_serialized
    async def save_decision(
        self,
        *,
        decision_id: str,
        meeting_id: str,
        symbol: str,
        content: dict[str, Any],
        at: datetime,
    ) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO decisions (decision_id, meeting_id, symbol, "
            "content_json, at_utc) VALUES (?, ?, ?, ?, ?)",
            (decision_id, meeting_id, symbol, json.dumps(content), _utc(at)),
        )
        await self._db.commit()

    @_serialized
    async def get_decision(self, decision_id: str) -> dict[str, Any] | None:
        async with self._db.execute(
            "SELECT content_json FROM decisions WHERE decision_id = ?", (decision_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else json.loads(row[0])

    @_serialized
    async def meeting_decisions(
        self, meeting_id: str
    ) -> list[tuple[str, dict[str, Any]]]:
        """(symbol, content) of every decision a meeting made, in order."""
        async with self._db.execute(
            "SELECT symbol, content_json FROM decisions WHERE meeting_id = ? "
            "ORDER BY at_utc, symbol",
            (meeting_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [(str(row[0]), json.loads(row[1])) for row in rows]

    @_serialized
    async def symbol_history(
        self, symbol: str, *, before_meeting: str, limit: int
    ) -> list[tuple[datetime, dict[str, Any]]]:
        """The symbol's most recent decisions from other meetings, newest first.

        Decisions of the running meeting are left out: its own stages already
        see them.
        """
        async with self._db.execute(
            "SELECT at_utc, content_json FROM decisions WHERE symbol = ? "
            "AND meeting_id != ? ORDER BY at_utc DESC LIMIT ?",
            (symbol, before_meeting, limit),
        ) as cursor:
            rows = await cursor.fetchall()
        return [(datetime.fromisoformat(row[0]), json.loads(row[1])) for row in rows]

    @_serialized
    async def save_modification(
        self,
        *,
        meeting_id: str,
        symbol: str,
        source_seq: int,
        content: dict[str, Any],
        at: datetime,
    ) -> None:
        await self._db.execute(
            "INSERT INTO modifications (meeting_id, symbol, source_seq, content_json, "
            "at_utc) VALUES (?, ?, ?, ?, ?)",
            (meeting_id, symbol, source_seq, json.dumps(content), _utc(at)),
        )
        await self._db.commit()

    @_serialized
    async def record_llm_usage(
        self,
        *,
        meeting_id: str,
        role_id: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int,
        cost_usd: Decimal,
        cost_aud: Decimal,
        at: datetime,
    ) -> None:
        await self._db.execute(
            "INSERT INTO llm_usage (meeting_id, role_id, model, input_tokens, "
            "output_tokens, cache_read_tokens, cost_usd, cost_aud, at_utc) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                meeting_id,
                role_id,
                model,
                input_tokens,
                output_tokens,
                cache_read_tokens,
                str(cost_usd),
                str(cost_aud),
                _utc(at),
            ),
        )
        await self._db.commit()

    @_serialized
    async def llm_usage_count(self, meeting_id: str) -> int:
        async with self._db.execute(
            "SELECT COUNT(*) FROM llm_usage WHERE meeting_id = ?", (meeting_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return 0 if row is None else int(row[0])

    @_serialized
    async def llm_cost_totals(
        self, meeting_id: str | None = None
    ) -> tuple[Decimal, Decimal]:
        """(USD, AUD) spent on LLM calls in one meeting, or in all of them."""
        if meeting_id is None:
            query, params = "SELECT cost_usd, cost_aud FROM llm_usage", ()
        else:
            query = "SELECT cost_usd, cost_aud FROM llm_usage WHERE meeting_id = ?"
            params = (meeting_id,)
        async with self._db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
        usd = sum((Decimal(row[0]) for row in rows), Decimal(0))
        aud = sum((Decimal(row[1]) for row in rows), Decimal(0))
        return usd, aud

    @_serialized
    async def llm_usage_since(self, start: datetime | None) -> list[LlmUsageRow]:
        """Every LLM call at or after ``start`` (all of them when None), for the
        spending breakdown by model and role."""
        async with self._db.execute(
            "SELECT meeting_id, role_id, model, input_tokens, output_tokens, "
            "cache_read_tokens, cost_usd, cost_aud, at_utc FROM llm_usage"
        ) as cursor:
            rows = await cursor.fetchall()
        since = None if start is None else require_aware(start).astimezone(UTC)
        return [
            LlmUsageRow(
                meeting_id=row[0],
                role_id=row[1],
                model=row[2],
                input_tokens=int(row[3]),
                output_tokens=int(row[4]),
                cache_read_tokens=int(row[5]),
                cost_usd=Decimal(row[6]),
                cost_aud=Decimal(row[7]),
            )
            for row in rows
            if since is None or _parse(row[8]) >= since
        ]

    @_serialized
    async def llm_cost_since(self, start: datetime) -> Decimal:
        """USD spent on LLM calls at or after ``start`` (budget checks)."""
        since = require_aware(start).astimezone(UTC)
        async with self._db.execute("SELECT cost_usd, at_utc FROM llm_usage") as cursor:
            rows = await cursor.fetchall()
        return sum(
            (Decimal(row[0]) for row in rows if _parse(row[1]) >= since), Decimal(0)
        )

    # --- config versions --------------------------------------------------------------

    @_serialized
    async def record_config_version(
        self,
        target: str,
        before_text: str | None,
        after_text: str,
        changes: list[str],
        at: datetime,
    ) -> int:
        """Keep one settings-page save; returns its version id."""
        cursor = await self._db.execute(
            "INSERT INTO config_versions "
            "(target, saved_at, before_text, after_text, changes_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (target, _utc(at), before_text, after_text, json.dumps(changes)),
        )
        await self._db.commit()
        assert cursor.lastrowid is not None
        return cursor.lastrowid

    @_serialized
    async def config_versions(
        self, target: str, limit: int = 50
    ) -> list[ConfigVersion]:
        """Saves of ``target``, newest first."""
        async with self._db.execute(
            f"SELECT {_VERSION_COLUMNS} FROM config_versions WHERE target = ? "
            "ORDER BY version_id DESC LIMIT ?",
            (target, limit),
        ) as cursor:
            return [_version(row) for row in await cursor.fetchall()]

    @_serialized
    async def config_version(self, version_id: int) -> ConfigVersion | None:
        async with self._db.execute(
            f"SELECT {_VERSION_COLUMNS} FROM config_versions WHERE version_id = ?",
            (version_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else _version(row)

    # --- attendance -----------------------------------------------------------------

    @_serialized
    async def save_attendance_review(
        self, meeting_id: str, kind: str, review: dict[str, Any], at: datetime
    ) -> None:
        await self._db.execute(
            "INSERT INTO attendance_reviews (meeting_id, kind, created_at, "
            "review_json) VALUES (?, ?, ?, ?)",
            (meeting_id, kind, _utc(at), json.dumps(review)),
        )
        await self._db.commit()

    @_serialized
    async def attendance_reviews(
        self, kind: str, limit: int = 10
    ) -> list[AttendanceReviewRecord]:
        """The manager's reviews for ``kind``, newest first."""
        async with self._db.execute(
            "SELECT meeting_id, kind, created_at, review_json FROM "
            "attendance_reviews WHERE kind = ? ORDER BY review_id DESC LIMIT ?",
            (kind, limit),
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            AttendanceReviewRecord(
                str(row[0]), str(row[1]), _parse(str(row[2])), json.loads(row[3])
            )
            for row in rows
        ]

    async def latest_attendance_review(
        self, kind: str
    ) -> AttendanceReviewRecord | None:
        reviews = await self.attendance_reviews(kind, limit=1)
        return reviews[0] if reviews else None

    @_serialized
    async def attendance_pins(self, kind: str) -> tuple[str, ...]:
        """Roles the user pinned for ``kind``; they attend every symbol."""
        async with self._db.execute(
            "SELECT roles_json FROM attendance_pins WHERE kind = ?", (kind,)
        ) as cursor:
            row = await cursor.fetchone()
        return () if row is None else tuple(json.loads(row[0]))

    @_serialized
    async def set_attendance_pins(
        self, kind: str, roles: Sequence[str], at: datetime
    ) -> None:
        await self._db.execute(
            "INSERT INTO attendance_pins (kind, roles_json, updated_at) "
            "VALUES (?, ?, ?) ON CONFLICT(kind) DO UPDATE SET "
            "roles_json = excluded.roles_json, updated_at = excluded.updated_at",
            (kind, json.dumps(list(roles)), _utc(at)),
        )
        await self._db.commit()

    @_serialized
    async def remove_from_pins(self, role_id: str, at: datetime) -> None:
        """Drop a deleted role from every kind's pins."""
        async with self._db.execute(
            "SELECT kind, roles_json FROM attendance_pins"
        ) as cursor:
            rows = await cursor.fetchall()
        for row in rows:
            roles = [r for r in json.loads(row[1]) if r != role_id]
            await self._db.execute(
                "UPDATE attendance_pins SET roles_json = ?, updated_at = ? "
                "WHERE kind = ?",
                (json.dumps(roles), _utc(at), str(row[0])),
            )
        await self._db.commit()

    # --- reflection -------------------------------------------------------------------

    @_serialized
    async def start_reflection(self, trigger: str, at: datetime) -> int | None:
        """A new running reflection, or None while another one runs."""
        async with self._db.execute(
            "SELECT 1 FROM reflections WHERE status = 'running' LIMIT 1"
        ) as cursor:
            if await cursor.fetchone() is not None:
                return None
        cursor = await self._db.execute(
            "INSERT INTO reflections (trigger, status, started_at) "
            "VALUES (?, 'running', ?)",
            (trigger, _utc(at)),
        )
        await self._db.commit()
        assert cursor.lastrowid is not None
        return cursor.lastrowid

    @_serialized
    async def fail_running_reflections(self, reason: str, at: datetime) -> int:
        cursor = await self._db.execute(
            "UPDATE reflections SET status = 'failed', error = ?, finished_at = ? "
            "WHERE status = 'running'",
            (reason, _utc(at)),
        )
        await self._db.commit()
        return cursor.rowcount

    @_serialized
    async def finish_reflection(
        self,
        reflection_id: int,
        *,
        status: Literal["done", "no_material", "failed"],
        at: datetime,
        headline: str | None = None,
        summary: str | None = None,
        interviews: Sequence[dict[str, Any]] = (),
        notes: Sequence[str] = (),
        plan: LessonPlan | None = None,
        expire: Sequence[int] = (),
        proposals: Sequence[NewProposal] = (),
        error: str | None = None,
    ) -> None:
        """Apply the lessons and file the proposals in one transaction."""
        plan = plan or LessonPlan()
        now = _utc(at)
        try:
            changes = await self._apply_lessons(reflection_id, plan, expire, now)
            for proposal in proposals:
                if proposal.status == "pending":
                    await self._db.execute(
                        "UPDATE proposals SET status = 'stale', decided_at = ? "
                        "WHERE status = 'pending' AND kind = ? AND role_id = ?",
                        (now, proposal.kind, proposal.role_id),
                    )
            for proposal in proposals:
                await self._db.execute(
                    "INSERT INTO proposals (reflection_id, kind, role_id, "
                    "payload_json, reason, base_fingerprint, status, result) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    _proposal_row(reflection_id, proposal),
                )
            await self._db.execute(
                "UPDATE reflections SET status = ?, finished_at = ?, headline = ?, "
                "summary = ?, interviews_json = ?, notes_json = ?, "
                "lesson_changes_json = ?, error = ? WHERE reflection_id = ?",
                (
                    status,
                    now,
                    headline,
                    summary,
                    json.dumps(list(interviews)),
                    json.dumps(list(notes)),
                    json.dumps(changes),
                    error,
                    reflection_id,
                ),
            )
            await self._db.commit()
        except BaseException:
            await self._db.rollback()
            raise

    async def _apply_lessons(
        self, reflection_id: int, plan: LessonPlan, expire: Sequence[int], now: str
    ) -> list[dict[str, Any]]:
        changes: list[dict[str, Any]] = []
        texts: dict[int, tuple[str, str, str | None]] = {}
        async with self._db.execute(
            "SELECT lesson_id, role_id, text, symbol FROM lessons "
            "WHERE status = 'active'"
        ) as cursor:
            for row in await cursor.fetchall():
                texts[int(row[0])] = (
                    str(row[1]),
                    str(row[2]),
                    None if row[3] is None else str(row[3]),
                )

        async def insert(role_id: str, text: str, symbol: str | None) -> int:
            cursor = await self._db.execute(
                "INSERT INTO lessons (role_id, text, status, reflection_id, "
                "created_at, confirmed_at, symbol) VALUES (?, ?, 'active', ?, ?, ?, ?)",
                (role_id, text, reflection_id, now, now, symbol),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

        async def end(lesson_id: int, status: str) -> None:
            await self._db.execute(
                "UPDATE lessons SET status = ?, ended_at = ? WHERE lesson_id = ?",
                (status, now, lesson_id),
            )

        def change(
            action: str, role_id: str, lesson_id: int, text: str, symbol: str | None
        ) -> None:
            changes.append(
                {
                    "action": action,
                    "role_id": role_id,
                    "lesson_id": lesson_id,
                    "text": text,
                    "symbol": symbol,
                }
            )

        for old_id, text in plan.replace:
            role_id, _, symbol = texts[old_id]
            await end(old_id, "replaced")
            change(
                "replace", role_id, await insert(role_id, text, symbol), text, symbol
            )
        for lesson_id in plan.remove:
            role_id, text, symbol = texts[lesson_id]
            await end(lesson_id, "removed")
            change("remove", role_id, lesson_id, text, symbol)
        for role_id, text in plan.add:
            change("add", role_id, await insert(role_id, text, None), text, None)
        for symbol, text in plan.symbol_add:
            change("add", "", await insert("", text, symbol), text, symbol)
        for lesson_id in plan.confirm:
            await self._db.execute(
                "UPDATE lessons SET confirmed_at = ? WHERE lesson_id = ?",
                (now, lesson_id),
            )
        for lesson_id in expire:
            if lesson_id in texts:
                role_id, text, symbol = texts[lesson_id]
                await end(lesson_id, "expired")
                change("expire", role_id, lesson_id, text, symbol)
        return changes

    @_serialized
    async def reflections(self, limit: int = 20) -> list[ReflectionRecord]:
        """Newest first, each with its proposals."""
        async with self._db.execute(
            "SELECT reflection_id, trigger, status, started_at, finished_at, "
            "headline, summary, interviews_json, notes_json, lesson_changes_json, "
            "error FROM reflections ORDER BY reflection_id DESC LIMIT ?",
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
        by_reflection: dict[int, list[ProposalRecord]] = {int(r[0]): [] for r in rows}
        if rows:
            oldest = min(by_reflection)
            async with self._db.execute(
                _SELECT_PROPOSALS + " WHERE reflection_id >= ? ORDER BY proposal_id",
                (oldest,),
            ) as cursor:
                for row in await cursor.fetchall():
                    record = _proposal_record(row)
                    if record.reflection_id in by_reflection:
                        by_reflection[record.reflection_id].append(record)
        return [
            ReflectionRecord(
                reflection_id=int(row[0]),
                trigger=row[1],
                status=row[2],
                started_at=_parse(row[3]),
                finished_at=None if row[4] is None else _parse(row[4]),
                headline=row[5],
                summary=row[6],
                interviews=json.loads(row[7]),
                notes=json.loads(row[8]),
                lesson_changes=json.loads(row[9]),
                error=row[10],
                proposals=by_reflection[int(row[0])],
            )
            for row in rows
        ]

    @_serialized
    async def reflection_running(self) -> bool:
        async with self._db.execute(
            "SELECT 1 FROM reflections WHERE status = 'running' LIMIT 1"
        ) as cursor:
            return await cursor.fetchone() is not None

    @_serialized
    async def proposal(self, proposal_id: int) -> ProposalRecord | None:
        async with self._db.execute(
            _SELECT_PROPOSALS + " WHERE proposal_id = ?", (proposal_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else _proposal_record(row)

    @_serialized
    async def set_proposal_status(
        self, proposal_id: int, status: str, result: str | None, at: datetime
    ) -> None:
        await self._db.execute(
            "UPDATE proposals SET status = ?, result = ?, decided_at = ? "
            "WHERE proposal_id = ?",
            (status, result, _utc(at), proposal_id),
        )
        await self._db.commit()

    @_serialized
    async def pending_proposal_count(self) -> int:
        async with self._db.execute(
            "SELECT COUNT(*) FROM proposals WHERE status = 'pending'"
        ) as cursor:
            row = await cursor.fetchone()
        return 0 if row is None else int(row[0])

    @_serialized
    async def active_lessons(self) -> list[Lesson]:
        """Every active role lesson, oldest first (symbol lessons excluded)."""
        return await self._lessons("symbol IS NULL")

    @_serialized
    async def active_symbol_lesson_rows(self) -> list[Lesson]:
        """Every active lesson on a stock, oldest first."""
        return await self._lessons("symbol IS NOT NULL")

    @_serialized
    async def active_symbol_lessons(self) -> dict[str, tuple[str, ...]]:
        """Active lesson texts per symbol, oldest first."""
        out: dict[str, list[str]] = {}
        for lesson in await self._lessons("symbol IS NOT NULL"):
            out.setdefault(str(lesson.symbol), []).append(lesson.text)
        return {symbol: tuple(texts) for symbol, texts in out.items()}

    async def _lessons(self, where: str) -> list[Lesson]:
        async with self._db.execute(
            "SELECT lesson_id, role_id, text, created_at, confirmed_at, symbol "
            f"FROM lessons WHERE status = 'active' AND {where} ORDER BY lesson_id"
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            Lesson(
                int(row[0]),
                str(row[1]),
                str(row[2]),
                _parse(row[3]),
                _parse(row[4]),
                None if row[5] is None else str(row[5]),
            )
            for row in rows
        ]

    @_serialized
    async def accept_lesson_proposal(
        self, proposal_id: int, *, max_per_role: int, at: datetime
    ) -> tuple[str, str | None]:
        """Turn a pending ``lesson`` proposal into an active lesson, in one
        transaction. Returns the proposal's new status and result: stale when
        the lesson it replaces is gone, failed when the role is full."""
        now = _utc(at)
        async with self._db.execute(
            _SELECT_PROPOSALS + " WHERE proposal_id = ? AND status = 'pending'",
            (proposal_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None or row[2] != "lesson":
            raise LookupError(f"no pending lesson proposal {proposal_id}")
        record = _proposal_record(row)
        replaces = record.payload.get("replaces")
        async with self._db.execute(
            "SELECT lesson_id FROM lessons WHERE status = 'active' AND role_id = ? "
            "AND symbol IS NULL",
            (record.role_id,),
        ) as cursor:
            active = {int(r[0]) for r in await cursor.fetchall()}
        status, result = "accepted", None
        if replaces is not None and int(replaces) not in active:
            status, result = "stale", "the lesson it replaces is no longer active"
        elif replaces is None and len(active) >= max_per_role:
            status = "failed"
            result = (
                f"{record.role_id} already has {max_per_role} lessons; delete one first"
            )
        try:
            if status == "accepted":
                if replaces is not None:
                    await self._db.execute(
                        "UPDATE lessons SET status = 'replaced', ended_at = ? "
                        "WHERE lesson_id = ?",
                        (now, int(replaces)),
                    )
                await self._db.execute(
                    "INSERT INTO lessons (role_id, text, status, reflection_id, "
                    "created_at, confirmed_at, symbol) "
                    "VALUES (?, ?, 'active', ?, ?, ?, NULL)",
                    (
                        record.role_id,
                        str(record.payload["text"]),
                        record.reflection_id,
                        now,
                        now,
                    ),
                )
            await self._db.execute(
                "UPDATE proposals SET status = ?, result = ?, decided_at = ? "
                "WHERE proposal_id = ?",
                (status, result, now, proposal_id),
            )
            await self._db.commit()
        except BaseException:
            await self._db.rollback()
            raise
        return status, result

    @_serialized
    async def remove_lesson(self, lesson_id: int, at: datetime) -> bool:
        """The user deletes a lesson on the growth page."""
        cursor = await self._db.execute(
            "UPDATE lessons SET status = 'removed', ended_at = ? "
            "WHERE lesson_id = ? AND status = 'active'",
            (_utc(at), lesson_id),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    @_serialized
    async def llm_cost_by_role_since(self, start: datetime) -> dict[str, Decimal]:
        since = require_aware(start).astimezone(UTC)
        async with self._db.execute(
            "SELECT role_id, cost_usd, at_utc FROM llm_usage"
        ) as cursor:
            rows = await cursor.fetchall()
        costs: dict[str, Decimal] = {}
        for row in rows:
            if _parse(row[2]) >= since:
                costs[row[0]] = costs.get(row[0], Decimal(0)) + Decimal(row[1])
        return costs

    # --- consideration list -----------------------------------------------------------

    @_serialized
    async def seed_list(self, entries: Sequence[tuple[str, str]], at: datetime) -> str:
        """Write a freshly generated list as one batch; returns its batch id."""
        batch_id = uuid.uuid4().hex[:12]
        await self._db.executemany(
            "INSERT INTO watchlist_changes (symbol, action, reason, source, "
            "batch_id, created_at_utc) VALUES (?, 'add', ?, ?, ?, ?)",
            [
                (symbol, reason, SEED_SOURCE, batch_id, _utc(at))
                for symbol, reason in entries
            ],
        )
        await self._db.commit()
        return batch_id

    @_serialized
    async def add_list_change(
        self, symbol: str, action: ListAction, reason: str, source: str, at: datetime
    ) -> ListChange:
        cursor = await self._db.execute(
            "INSERT INTO watchlist_changes (symbol, action, reason, source, "
            "batch_id, created_at_utc) VALUES (?, ?, ?, ?, NULL, ?)",
            (symbol, action.value, reason, source, _utc(at)),
        )
        await self._db.commit()
        assert cursor.lastrowid is not None
        return ListChange(
            cursor.lastrowid, symbol, action, reason, source, None, _parse(_utc(at))
        )

    @_serialized
    async def list_changes(self) -> list[ListChange]:
        async with self._db.execute(
            "SELECT change_id, symbol, action, reason, source, batch_id, "
            "created_at_utc FROM watchlist_changes ORDER BY change_id"
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            ListChange(
                int(row[0]),
                str(row[1]),
                ListAction(row[2]),
                str(row[3]),
                str(row[4]),
                None if row[5] is None else str(row[5]),
                _parse(str(row[6])),
            )
            for row in rows
        ]

    @_serialized
    async def has_list(self) -> bool:
        async with self._db.execute(
            "SELECT 1 FROM watchlist_changes WHERE source = ? LIMIT 1", (SEED_SOURCE,)
        ) as cursor:
            return await cursor.fetchone() is not None

    # --- conclusions and their push ---------------------------------------------------

    @_serialized
    async def save_conclusion(
        self, meeting_id: str, conclusion: dict[str, Any], at: datetime
    ) -> None:
        """Keep what the meeting concluded; the first one saved stays."""
        await self._db.execute(
            "INSERT OR IGNORE INTO meeting_conclusions (meeting_id, "
            "conclusion_json, created_at_utc) VALUES (?, ?, ?)",
            (meeting_id, json.dumps(conclusion), _utc(at)),
        )
        await self._db.commit()

    @_serialized
    async def conclusion(self, meeting_id: str) -> dict[str, Any] | None:
        async with self._db.execute(
            "SELECT conclusion_json FROM meeting_conclusions WHERE meeting_id = ?",
            (meeting_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else json.loads(row[0])

    @_serialized
    async def claim_conclusion_push(
        self, meeting_id: str, outcome: str, at: datetime
    ) -> bool:
        """Record that the finished-meeting push is being sent; False if it was
        already claimed, so a resumed meeting never pushes twice."""
        cursor = await self._db.execute(
            "INSERT OR IGNORE INTO meeting_pushes (meeting_id, outcome, "
            "pushed_at_utc) VALUES (?, ?, ?)",
            (meeting_id, outcome, _utc(at)),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    # --- Telegram -----------------------------------------------------------------

    @_serialized
    async def record_push_message(
        self, message_id: int, meeting_id: str, at: datetime
    ) -> None:
        """Remember that Telegram message ``message_id`` was ``meeting_id``'s push."""
        await self._db.execute(
            "INSERT OR REPLACE INTO push_messages (message_id, meeting_id, "
            "sent_at_utc) VALUES (?, ?, ?)",
            (message_id, meeting_id, _utc(at)),
        )
        await self._db.commit()

    @_serialized
    async def meeting_for_push_message(self, message_id: int) -> str | None:
        async with self._db.execute(
            "SELECT meeting_id FROM push_messages WHERE message_id = ?",
            (message_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else row[0]

    @_serialized
    async def telegram_state(self, key: str) -> str | None:
        async with self._db.execute(
            "SELECT value FROM telegram_state WHERE key = ?", (key,)
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else row[0]

    @_serialized
    async def set_telegram_state(self, key: str, value: str) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO telegram_state (key, value) VALUES (?, ?)",
            (key, value),
        )
        await self._db.commit()

    # --- scheduler runs ---------------------------------------------------------------

    @_serialized
    async def claim_job(self, key: str, day: date, at: datetime) -> bool:
        """Record that ``key`` is being handled; False if it already was."""
        cursor = await self._db.execute(
            "INSERT OR IGNORE INTO scheduler_runs (job_key, day, status, at_utc) "
            "VALUES (?, ?, 'running', ?)",
            (key, day.isoformat(), _utc(at)),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    @_serialized
    async def finish_job(
        self,
        key: str,
        status: str,
        *,
        meeting_id: str | None = None,
        reason: str | None = None,
    ) -> None:
        await self._db.execute(
            "UPDATE scheduler_runs SET status = ?, meeting_id = ?, reason = ? "
            "WHERE job_key = ?",
            (status, meeting_id, reason, key),
        )
        await self._db.commit()

    @_serialized
    async def release_stale_jobs(
        self, day: date, claimed_before: datetime
    ) -> list[str]:
        """Free claims of ``day`` still running without a meeting since before
        ``claimed_before``: their process died between claim and start."""
        cutoff = require_aware(claimed_before).astimezone(UTC)
        async with self._db.execute(
            "SELECT job_key, at_utc FROM scheduler_runs WHERE day = ? "
            "AND status = 'running' AND meeting_id IS NULL",
            (day.isoformat(),),
        ) as cursor:
            rows = await cursor.fetchall()
        stale = [row[0] for row in rows if _parse(row[1]) < cutoff]
        for key in stale:
            await self._db.execute(
                "DELETE FROM scheduler_runs WHERE job_key = ?", (key,)
            )
        await self._db.commit()
        return stale

    @_serialized
    async def release_job(self, key: str) -> None:
        """Forget a claim whose job failed before doing anything, so it is retried."""
        await self._db.execute("DELETE FROM scheduler_runs WHERE job_key = ?", (key,))
        await self._db.commit()

    @_serialized
    async def job(self, key: str) -> JobRun | None:
        async with self._db.execute(
            "SELECT job_key, day, status, meeting_id, reason, at_utc "
            "FROM scheduler_runs WHERE job_key = ?",
            (key,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        return JobRun(
            key=row[0],
            day=date.fromisoformat(row[1]),
            status=row[2],
            meeting_id=row[3],
            reason=row[4],
            at=_parse(row[5]),
        )

    @_serialized
    async def job_keys(self, day: date) -> set[str]:
        """Keys of every job claimed for ``day``, whatever its status."""
        async with self._db.execute(
            "SELECT job_key FROM scheduler_runs WHERE day = ?", (day.isoformat(),)
        ) as cursor:
            rows = await cursor.fetchall()
        return {row[0] for row in rows}

    # --- queued pre-market orders -----------------------------------------------------

    @_serialized
    async def add_queued_order(self, order: QueuedOrder) -> None:
        await self._db.execute(
            "INSERT OR IGNORE INTO queued_orders (queue_id, meeting_id, decision_id, "
            "symbol, side, qty, limit_price_usd, rating, status, created_at_utc) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                order.queue_id,
                order.meeting_id,
                order.decision_id,
                order.symbol,
                order.side.value,
                str(order.qty),
                str(order.limit_price_usd),
                order.rating.value,
                order.status.value,
                _utc(order.created_at),
            ),
        )
        await self._db.commit()

    @_serialized
    async def cancel_older_queued(self, symbol: str, meeting_id: str) -> int:
        """Cancel orders for ``symbol`` still queued by other meetings: the
        newer decision replaces them, so the open never sends both."""
        cursor = await self._db.execute(
            "UPDATE queued_orders SET status = ? "
            "WHERE symbol = ? AND meeting_id != ? AND status = ?",
            (
                QueuedOrderStatus.CANCELLED.value,
                symbol,
                meeting_id,
                QueuedOrderStatus.QUEUED.value,
            ),
        )
        await self._db.commit()
        return cursor.rowcount

    @_serialized
    async def meetings_with_queued_orders(self) -> list[str]:
        """Meetings with orders still waiting for the open, oldest first."""
        async with self._db.execute(
            "SELECT DISTINCT q.meeting_id, m.started_at_utc FROM queued_orders q "
            "JOIN meetings m ON m.meeting_id = q.meeting_id "
            "WHERE q.status IN (?, ?) ORDER BY m.started_at_utc, q.meeting_id",
            # SENDING rows were left by a crash; the release settles them (A3).
            (QueuedOrderStatus.QUEUED.value, QueuedOrderStatus.SENDING.value),
        ) as cursor:
            rows = await cursor.fetchall()
        return [str(row[0]) for row in rows]

    @_serialized
    async def queued_orders(self, meeting_id: str) -> list[QueuedOrder]:
        async with self._db.execute(
            _SELECT_QUEUED + " WHERE meeting_id = ? ORDER BY rowid", (meeting_id,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [_queued(row) for row in rows]

    async def _move_queued(
        self, queue_id: str, to: QueuedOrderStatus, only_from: QueuedOrderStatus
    ) -> bool:
        cursor = await self._db.execute(
            "UPDATE queued_orders SET status = ? WHERE queue_id = ? AND status = ?",
            (to.value, queue_id, only_from.value),
        )
        await self._db.commit()
        return cursor.rowcount == 1

    @_serialized
    async def claim_queued_order(self, queue_id: str) -> bool:
        """Atomically move a queued order to sending; False if it was not queued.

        Releasing and cancelling both go through compare-and-set, so a cancel
        and a release can never both succeed (final review I1).
        """
        return await self._move_queued(
            queue_id, QueuedOrderStatus.SENDING, QueuedOrderStatus.QUEUED
        )

    @_serialized
    async def cancel_queued_order(self, queue_id: str) -> bool:
        """Atomically cancel a queued order; False if it was not queued."""
        return await self._move_queued(
            queue_id, QueuedOrderStatus.CANCELLED, QueuedOrderStatus.QUEUED
        )

    @_serialized
    async def set_queued_order_status(
        self, queue_id: str, status: QueuedOrderStatus
    ) -> None:
        await self._db.execute(
            "UPDATE queued_orders SET status = ? WHERE queue_id = ?",
            (status.value, queue_id),
        )
        await self._db.commit()

    # --- track record ---------------------------------------------------------------

    @_serialized
    async def track_record_sources(self) -> tuple[list[SourceRow], list[SourceRow]]:
        """Analyst speeches that carry a view and every decision, from finished
        meetings that cost something (a zero-cost meeting ran on a fake LLM)."""
        real = (
            "SELECT meeting_id FROM meetings WHERE status = ? AND meeting_id IN "
            "(SELECT meeting_id FROM llm_usage GROUP BY meeting_id "
            "HAVING SUM(CAST(cost_usd AS REAL)) > 0)"
        )
        status = MeetingStatus.FINISHED.value
        async with self._db.execute(
            "SELECT meeting_id, sender, symbol, at_utc, content_json FROM events "
            f"WHERE type = ? AND symbol IS NOT NULL AND meeting_id IN ({real}) "
            "AND json_type(content_json, '$.view') IS NOT NULL "
            "ORDER BY at_utc, meeting_id, seq",
            (EventType.SPEECH.value, status),
        ) as cursor:
            speech_rows = await cursor.fetchall()
        async with self._db.execute(
            "SELECT meeting_id, symbol, at_utc, content_json FROM decisions "
            f"WHERE meeting_id IN ({real}) ORDER BY at_utc, decision_id",
            (status,),
        ) as cursor:
            decision_rows = await cursor.fetchall()
        speeches = [
            SourceRow(r[0], r[1], r[2], _parse(r[3]), json.loads(r[4]))
            for r in speech_rows
        ]
        decisions = [
            SourceRow(r[0], "", r[1], _parse(r[2]), json.loads(r[3]))
            for r in decision_rows
        ]
        return speeches, decisions

    @_serialized
    async def upsert_calls(self, calls: Sequence[Call]) -> None:
        await self._db.executemany(
            "INSERT INTO calls (call_id, meeting_id, role_id, symbol, kind, "
            "made_at_utc, entry_day, label, signal, detail_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(call_id) DO UPDATE SET meeting_id = excluded.meeting_id, "
            "role_id = excluded.role_id, symbol = excluded.symbol, "
            "kind = excluded.kind, made_at_utc = excluded.made_at_utc, "
            "entry_day = excluded.entry_day, label = excluded.label, "
            "signal = excluded.signal, detail_json = excluded.detail_json",
            [
                (
                    c.call_id,
                    c.meeting_id,
                    c.role_id,
                    c.symbol,
                    c.kind.value,
                    _utc(c.made_at),
                    c.entry_day.isoformat(),
                    c.label,
                    str(c.signal),
                    json.dumps(c.detail, sort_keys=True),
                )
                for c in calls
            ],
        )
        await self._db.commit()

    @_serialized
    async def calls(self) -> list[Call]:
        async with self._db.execute(
            "SELECT call_id, meeting_id, role_id, symbol, kind, made_at_utc, "
            "entry_day, label, signal, detail_json FROM calls "
            "ORDER BY made_at_utc, call_id"
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            Call(
                call_id=r[0],
                meeting_id=r[1],
                role_id=r[2],
                symbol=r[3],
                kind=CallKind(r[4]),
                made_at=_parse(r[5]),
                entry_day=date.fromisoformat(r[6]),
                label=r[7],
                signal=Decimal(r[8]),
                detail=json.loads(r[9]),
            )
            for r in rows
        ]

    @_serialized
    async def save_track_record(self, at: datetime, content: dict[str, Any]) -> None:
        await self._db.execute(
            "INSERT INTO track_record_snapshots (at_utc, content_json) VALUES (?, ?)",
            (_utc(at), json.dumps(content)),
        )
        await self._db.execute(
            "DELETE FROM track_record_snapshots WHERE snapshot_id NOT IN ("
            "SELECT snapshot_id FROM track_record_snapshots "
            "ORDER BY snapshot_id DESC LIMIT ?)",
            (_KEEP_TRACK_RECORDS,),
        )
        await self._db.commit()

    @_serialized
    async def latest_track_record(self) -> tuple[datetime, dict[str, Any]] | None:
        async with self._db.execute(
            "SELECT at_utc, content_json FROM track_record_snapshots "
            "ORDER BY snapshot_id DESC LIMIT 1"
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else (_parse(row[0]), json.loads(row[1]))

    @_serialized
    async def save_core_review(self, review: CoreReview, at: datetime) -> None:
        """Keep a meeting's core ETF review; a resumed meeting writes it once."""
        await self._db.execute(
            "INSERT OR IGNORE INTO core_etf_reviews (meeting_id, day, reduce_only, "
            "suggested_pct, target_pct, reason, benchmark_usd, average_usd, at_utc) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                review.meeting_id,
                review.day.isoformat(),
                int(review.reduce_only),
                str(review.suggested_pct),
                str(review.target_pct),
                review.reason,
                str(review.benchmark_usd),
                str(review.average_usd),
                _utc(at),
            ),
        )
        await self._db.commit()

    @_serialized
    async def latest_core_review(self) -> CoreReview | None:
        async with self._db.execute(
            "SELECT meeting_id, day, reduce_only, suggested_pct, target_pct, reason, "
            "benchmark_usd, average_usd FROM core_etf_reviews "
            "ORDER BY at_utc DESC LIMIT 1"
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None
        return CoreReview(
            meeting_id=row[0],
            day=date.fromisoformat(row[1]),
            reduce_only=bool(row[2]),
            suggested_pct=Decimal(row[3]),
            target_pct=Decimal(row[4]),
            reason=row[5],
            benchmark_usd=Decimal(row[6]),
            average_usd=Decimal(row[7]),
        )

    @_serialized
    async def save_strategy_snapshot(
        self, at: datetime, content: dict[str, Any]
    ) -> None:
        await self._db.execute(
            "INSERT INTO strategy_snapshots (at_utc, content_json) VALUES (?, ?)",
            (_utc(at), json.dumps(content)),
        )
        await self._db.execute(
            "DELETE FROM strategy_snapshots WHERE snapshot_id NOT IN ("
            "SELECT snapshot_id FROM strategy_snapshots "
            "ORDER BY snapshot_id DESC LIMIT ?)",
            (_KEEP_STRATEGY_SNAPSHOTS,),
        )
        await self._db.commit()

    @_serialized
    async def latest_strategy_snapshot(self) -> tuple[datetime, dict[str, Any]] | None:
        async with self._db.execute(
            "SELECT at_utc, content_json FROM strategy_snapshots "
            "ORDER BY snapshot_id DESC LIMIT 1"
        ) as cursor:
            row = await cursor.fetchone()
        return None if row is None else (_parse(row[0]), json.loads(row[1]))
