"""Quiet pre-market baselines in the store."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from meeting.store import MeetingRecord, MeetingStatus, MeetingStore, QuietBaseline

AT = datetime(2026, 11, 30, 14, 31, tzinfo=UTC)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[MeetingStore]:
    opened = await MeetingStore.open(tmp_path / "meetings.db")
    yield opened
    await opened.close()


def _baseline(at: datetime, meeting_id: str = "m-1") -> QuietBaseline:
    return QuietBaseline(
        day=date(2026, 11, 30),
        meeting_id=meeting_id,
        recorded_at=at,
        holdings={"NVDA": Decimal("10.5")},
        list_symbols=("AAPL", "NVDA"),
        prices={"NVDA": Decimal("180.25"), "AAPL": None},
    )


async def test_baseline_round_trip_keeps_decimals_and_null_prices(
    store: MeetingStore,
) -> None:
    await store.record_baseline(_baseline(AT))
    assert await store.latest_baseline() == _baseline(AT)


async def test_no_baseline_is_none(store: MeetingStore) -> None:
    assert await store.latest_baseline() is None


async def test_latest_baseline_is_the_newest(store: MeetingStore) -> None:
    await store.record_baseline(_baseline(AT + timedelta(days=1), "m-2"))
    await store.record_baseline(_baseline(AT, "m-1"))
    latest = await store.latest_baseline()
    assert latest is not None
    assert latest.meeting_id == "m-2"


async def test_meetings_started_since_excludes_earlier_ones(
    store: MeetingStore,
) -> None:
    for meeting_id, started in (("old", AT), ("new", AT + timedelta(minutes=5))):
        await store.create_meeting(
            MeetingRecord(
                meeting_id=meeting_id,
                kind="lite",
                trigger="test",
                symbols=("NVDA",),
                status=MeetingStatus.FINISHED,
                started_at=started,
                ended_at=None,
            )
        )
    since = await store.meetings_started_since(AT)
    assert [m.meeting_id for m in since] == ["new"]
