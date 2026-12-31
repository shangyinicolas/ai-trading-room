"""The read-only accessor the finished-meeting push uses for the next release."""

from datetime import UTC, datetime
from pathlib import Path

from newswatch.sources.bls import BlsCalendarSource
from tests.newswatch.helpers import FakeFetcher, clock
from tests.newswatch.test_service import rig
from tests.newswatch.test_sources import BLS_CALENDAR_URL, ICS


async def test_the_monitor_reports_the_next_high_impact_release(
    tmp_path: Path,
) -> None:
    fake_clock = clock(datetime(2026, 12, 1, 12, 0, tzinfo=UTC))
    source = BlsCalendarSource(
        FakeFetcher({BLS_CALENDAR_URL: ICS}),
        fake_clock,
        refresh_minutes=360,
        lead_minutes=30,
        high_impact=("Employment Situation",),
    )
    async with rig(tmp_path, [source], llm=None) as r:
        assert r.monitor.next_release() is None
        await source._refresh_if_due()  # pyright: ignore[reportPrivateUsage]
        event = r.monitor.next_release()
    assert event is not None
    assert event.starts_at == datetime(2026, 12, 4, 13, 30, tzinfo=UTC)


async def test_without_a_calendar_source_there_is_none(tmp_path: Path) -> None:
    async with rig(tmp_path, [], llm=None) as r:
        assert r.monitor.next_release() is None
