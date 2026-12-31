"""News tables in meetings.db (migration 010).

A second connection to the same file: WAL mode lets it write while the meeting
store reads, and the rows here are small. Nothing here touches the meeting
tables.
"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

import aiosqlite

from core.clock import require_aware
from core.sqlite import open_database
from newswatch.models import (
    Alert,
    AlertAction,
    BriefingEntry,
    BriefingReason,
    Category,
    Direction,
    NewsItem,
    Scope,
    StoredItem,
    Urgency,
    Verdict,
    headline_hash,
)

_MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "meeting" / "migrations"

_COLUMNS = (
    "item_id, source, category, headline, summary, symbols_json, url, "
    "published_at_utc, fetched_at_utc, official, passed_filter, filter_reason, "
    "verdict_json"
)


def _utc(moment: datetime) -> str:
    return require_aware(moment).astimezone(UTC).isoformat()


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def _stored(row: aiosqlite.Row) -> StoredItem:
    return StoredItem(
        item=NewsItem(
            item_id=row[0],
            source=row[1],
            category=Category(row[2]),
            headline=row[3],
            summary=row[4],
            symbols=tuple(json.loads(row[5])),
            url=row[6],
            published_at=_parse(row[7]),
            fetched_at=_parse(row[8]),
            official=bool(row[9]),
        ),
        passed_filter=bool(row[10]),
        filter_reason=row[11],
        verdict=None if row[12] is None else Verdict.model_validate_json(row[12]),
    )


def _alert(row: aiosqlite.Row) -> Alert:
    return Alert(
        alert_id=row[0],
        item_id=row[1],
        score=row[2],
        action=AlertAction(row[3]),
        note=row[4],
        meeting_id=row[5],
        at=_parse(row[6]),
    )


_BRIEFING_COLUMNS = (
    "b.score, b.scope, b.direction, b.urgency, b.affected_symbols_json, b.reason, "
    "b.reason_queued, b.created_at_utc, b.consumed_by_meeting_id, "
    "b.consumed_at_utc, "
    "n.item_id, n.source, n.category, n.headline, n.summary, n.symbols_json, "
    "n.url, n.published_at_utc, n.fetched_at_utc, n.official"
)
_BRIEFING_FROM = "FROM news_briefing b JOIN news_items n ON n.item_id = b.item_id"


def _briefing(row: aiosqlite.Row) -> BriefingEntry:
    return BriefingEntry(
        item=NewsItem(
            item_id=row[10],
            source=row[11],
            category=Category(row[12]),
            headline=row[13],
            summary=row[14],
            symbols=tuple(json.loads(row[15])),
            url=row[16],
            published_at=_parse(row[17]),
            fetched_at=_parse(row[18]),
            official=bool(row[19]),
        ),
        score=row[0],
        scope=Scope(row[1]),
        direction=Direction(row[2]),
        urgency=Urgency(row[3]),
        affected_symbols=tuple(json.loads(row[4])),
        reason=row[5],
        reason_queued=row[6],
        created_at=_parse(row[7]),
        consumed_by_meeting_id=row[8],
        consumed_at=None if row[9] is None else _parse(row[9]),
    )


class NewsStore:
    def __init__(self, db: aiosqlite.Connection) -> None:
        self._db = db
        self._lock = asyncio.Lock()

    @classmethod
    async def open(cls, path: Path) -> Self:
        return cls(await open_database(path, _MIGRATIONS_DIR))

    async def close(self) -> None:
        async with self._lock:
            await self._db.close()

    async def add_item(
        self, item: NewsItem, *, passed_filter: bool, filter_reason: str
    ) -> bool:
        """Store a new item; False when its id is already there."""
        async with self._lock:
            cursor = await self._db.execute(
                "INSERT OR IGNORE INTO news_items (item_id, source, category, "
                "headline, summary, symbols_json, url, published_at_utc, "
                "fetched_at_utc, official, headline_hash, passed_filter, "
                "filter_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item.item_id,
                    item.source,
                    item.category.value,
                    item.headline,
                    item.summary,
                    json.dumps(list(item.symbols)),
                    item.url,
                    _utc(item.published_at),
                    _utc(item.fetched_at),
                    int(item.official),
                    headline_hash(item.headline),
                    int(passed_filter),
                    filter_reason,
                ),
            )
            await self._db.commit()
            return cursor.rowcount == 1

    async def has_item(self, item_id: str) -> bool:
        async with (
            self._lock,
            self._db.execute(
                "SELECT 1 FROM news_items WHERE item_id = ?", (item_id,)
            ) as cursor,
        ):
            return await cursor.fetchone() is not None

    async def hash_seen_since(self, hash_: str, since: datetime) -> bool:
        async with (
            self._lock,
            self._db.execute(
                "SELECT 1 FROM news_items WHERE headline_hash = ? "
                "AND fetched_at_utc >= ? LIMIT 1",
                (hash_, _utc(since)),
            ) as cursor,
        ):
            return await cursor.fetchone() is not None

    async def recent_headlines(self, since: datetime) -> list[tuple[str, datetime]]:
        """(headline, fetched time) of items stored since ``since``; warms the
        near-duplicate window after a restart."""
        async with (
            self._lock,
            self._db.execute(
                "SELECT headline, fetched_at_utc FROM news_items "
                "WHERE fetched_at_utc >= ? ORDER BY fetched_at_utc",
                (_utc(since),),
            ) as cursor,
        ):
            return [(row[0], _parse(row[1])) for row in await cursor.fetchall()]

    async def set_verdict(self, item_id: str, verdict: Verdict) -> None:
        async with self._lock:
            await self._db.execute(
                "UPDATE news_items SET verdict_json = ?, score = ? WHERE item_id = ?",
                (verdict.model_dump_json(), verdict.score, item_id),
            )
            await self._db.commit()

    async def items(
        self,
        *,
        limit: int = 50,
        category: Category | None = None,
        min_score: int | None = None,
        since: datetime | None = None,
        passed_only: bool = False,
    ) -> list[StoredItem]:
        """Newest first by published time."""
        clauses: list[str] = []
        params: list[object] = []
        if category is not None:
            clauses.append("category = ?")
            params.append(category.value)
        if min_score is not None:
            clauses.append("score >= ?")
            params.append(min_score)
        if since is not None:
            clauses.append("published_at_utc >= ?")
            params.append(_utc(since))
        if passed_only:
            clauses.append("passed_filter = 1")
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        async with (
            self._lock,
            self._db.execute(
                f"SELECT {_COLUMNS} FROM news_items{where} "
                "ORDER BY published_at_utc DESC LIMIT ?",
                (*params, limit),
            ) as cursor,
        ):
            return [_stored(row) for row in await cursor.fetchall()]

    async def items_by_ids(self, item_ids: list[str]) -> list[StoredItem]:
        found: list[StoredItem] = []
        for item_id in item_ids:
            async with (
                self._lock,
                self._db.execute(
                    f"SELECT {_COLUMNS} FROM news_items WHERE item_id = ?",
                    (item_id,),
                ) as cursor,
            ):
                row = await cursor.fetchone()
            if row is not None:
                found.append(_stored(row))
        return found

    async def add_alert(self, alert: Alert) -> int:
        async with self._lock:
            cursor = await self._db.execute(
                "INSERT INTO news_alerts (item_id, score, action, note, "
                "meeting_id, at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    alert.item_id,
                    alert.score,
                    alert.action.value,
                    alert.note,
                    alert.meeting_id,
                    _utc(alert.at),
                ),
            )
            await self._db.commit()
            return int(cursor.lastrowid or 0)

    async def attach_meeting(self, alert_id: int, meeting_id: str) -> None:
        async with self._lock:
            await self._db.execute(
                "UPDATE news_alerts SET meeting_id = ?, action = ? WHERE alert_id = ?",
                (meeting_id, AlertAction.MEETING.value, alert_id),
            )
            await self._db.commit()

    async def alerts(
        self, limit: int = 50, since: datetime | None = None
    ) -> list[Alert]:
        where = " WHERE at_utc >= ?" if since is not None else ""
        params: tuple[object, ...] = (_utc(since),) if since is not None else ()
        async with (
            self._lock,
            self._db.execute(
                "SELECT alert_id, item_id, score, action, note, meeting_id, at_utc "
                f"FROM news_alerts{where} ORDER BY at_utc DESC LIMIT ?",
                (*params, limit),
            ) as cursor,
        ):
            return [_alert(row) for row in await cursor.fetchall()]

    async def purge_before(self, cutoff: datetime) -> int:
        """Delete items and alerts older than ``cutoff``; returns items deleted."""
        async with self._lock:
            cursor = await self._db.execute(
                "DELETE FROM news_items WHERE fetched_at_utc < ?", (_utc(cutoff),)
            )
            await self._db.execute(
                "DELETE FROM news_alerts WHERE at_utc < ?", (_utc(cutoff),)
            )
            await self._db.execute(
                "DELETE FROM news_briefing WHERE created_at_utc < ?", (_utc(cutoff),)
            )
            await self._db.commit()
            return cursor.rowcount

    # --- the briefing queue (migration 011) ---------------------------------------

    async def add_briefing(
        self,
        item_id: str,
        verdict: Verdict,
        reason_queued: BriefingReason,
        at: datetime,
    ) -> bool:
        """Queue an item; False when it is already queued or was shown."""
        async with self._lock:
            cursor = await self._db.execute(
                "INSERT OR IGNORE INTO news_briefing (item_id, score, scope, "
                "direction, urgency, affected_symbols_json, reason, reason_queued, "
                "created_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item_id,
                    verdict.score,
                    verdict.scope.value,
                    verdict.direction.value,
                    verdict.urgency.value,
                    json.dumps(list(verdict.affected_symbols)),
                    verdict.reason,
                    reason_queued,
                    _utc(at),
                ),
            )
            await self._db.commit()
            return cursor.rowcount == 1

    async def replace_briefing(
        self,
        old_item_id: str,
        item_id: str,
        verdict: Verdict,
        reason_queued: BriefingReason,
        at: datetime,
    ) -> None:
        """A better-scored version of a queued story takes its place."""
        async with self._lock:
            await self._db.execute(
                "DELETE FROM news_briefing WHERE item_id = ? "
                "AND consumed_by_meeting_id IS NULL",
                (old_item_id,),
            )
            await self._db.commit()
        await self.add_briefing(item_id, verdict, reason_queued, at)

    async def waiting_briefing(
        self, since: datetime, limit: int = 50
    ) -> list[BriefingEntry]:
        """Unseen queued items made since ``since``, best score first."""
        async with (
            self._lock,
            self._db.execute(
                f"SELECT {_BRIEFING_COLUMNS} {_BRIEFING_FROM} "
                "WHERE b.consumed_by_meeting_id IS NULL AND b.created_at_utc >= ? "
                "ORDER BY b.score DESC, b.created_at_utc DESC LIMIT ?",
                (_utc(since), limit),
            ) as cursor,
        ):
            return [_briefing(row) for row in await cursor.fetchall()]

    async def consumed_briefing(self, limit: int = 20) -> list[BriefingEntry]:
        """Items a meeting has shown, newest first."""
        async with (
            self._lock,
            self._db.execute(
                f"SELECT {_BRIEFING_COLUMNS} {_BRIEFING_FROM} "
                "WHERE b.consumed_by_meeting_id IS NOT NULL "
                "ORDER BY b.consumed_at_utc DESC LIMIT ?",
                (limit,),
            ) as cursor,
        ):
            return [_briefing(row) for row in await cursor.fetchall()]

    async def briefing_of(self, meeting_id: str) -> list[BriefingEntry]:
        """What a meeting was shown (and consumed), best score first."""
        async with (
            self._lock,
            self._db.execute(
                f"SELECT {_BRIEFING_COLUMNS} {_BRIEFING_FROM} "
                "WHERE b.consumed_by_meeting_id = ? "
                "ORDER BY b.score DESC, b.created_at_utc DESC",
                (meeting_id,),
            ) as cursor,
        ):
            return [_briefing(row) for row in await cursor.fetchall()]

    async def consume_briefing(
        self,
        meeting_id: str,
        at: datetime,
        *,
        since: datetime,
        limit: int,
        also: str | None = None,
    ) -> int:
        """Mark the best ``limit`` unseen items as shown by ``meeting_id`` (and
        ``also``, the item that started a news meeting); returns how many."""
        async with self._lock:
            cursor = await self._db.execute(
                "UPDATE news_briefing SET consumed_by_meeting_id = ?, "
                "consumed_at_utc = ? WHERE briefing_id IN ("
                "SELECT briefing_id FROM news_briefing "
                "WHERE consumed_by_meeting_id IS NULL AND created_at_utc >= ? "
                "ORDER BY score DESC, created_at_utc DESC LIMIT ?)",
                (meeting_id, _utc(at), _utc(since), limit),
            )
            taken = cursor.rowcount
            if also is not None:
                extra = await self._db.execute(
                    "UPDATE news_briefing SET consumed_by_meeting_id = ?, "
                    "consumed_at_utc = ? WHERE item_id = ? "
                    "AND consumed_by_meeting_id IS NULL",
                    (meeting_id, _utc(at), also),
                )
                taken += extra.rowcount
            await self._db.commit()
            return taken

    async def expire_briefing(self, before: datetime) -> int:
        """Drop unseen queued items made before ``before``."""
        async with self._lock:
            cursor = await self._db.execute(
                "DELETE FROM news_briefing WHERE consumed_by_meeting_id IS NULL "
                "AND created_at_utc < ?",
                (_utc(before),),
            )
            await self._db.commit()
            return cursor.rowcount
