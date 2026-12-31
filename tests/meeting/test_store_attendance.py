"""Attendance reviews and user pins in the store."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from meeting.store import MeetingStore

AT = datetime(2026, 11, 29, 12, tzinfo=UTC)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[MeetingStore]:
    opened = await MeetingStore.open(tmp_path / "meetings.db")
    yield opened
    await opened.close()


async def test_latest_review_per_kind(store: MeetingStore) -> None:
    assert await store.latest_attendance_review("premarket") is None
    await store.save_attendance_review("m-1", "premarket", {"next_invites": []}, AT)
    await store.save_attendance_review(
        "m-2", "premarket", {"next_invites": ["news_analyst"]}, AT + timedelta(1)
    )
    await store.save_attendance_review("m-3", "lite", {"next_invites": ["x"]}, AT)
    latest = await store.latest_attendance_review("premarket")
    assert latest is not None
    assert latest.meeting_id == "m-2"
    assert latest.review == {"next_invites": ["news_analyst"]}
    assert latest.created_at == AT + timedelta(1)
    history = await store.attendance_reviews("premarket", limit=1)
    assert [r.meeting_id for r in history] == ["m-2"]
    assert len(await store.attendance_reviews("premarket")) == 2


async def test_pins(store: MeetingStore) -> None:
    assert await store.attendance_pins("premarket") == ()
    await store.set_attendance_pins(
        "premarket", ["news_analyst", "bull_researcher"], AT
    )
    await store.set_attendance_pins("lite", ["news_analyst"], AT)
    assert await store.attendance_pins("premarket") == (
        "news_analyst",
        "bull_researcher",
    )
    await store.remove_from_pins("news_analyst", AT)
    assert await store.attendance_pins("premarket") == ("bull_researcher",)
    assert await store.attendance_pins("lite") == ()
