from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from meeting.store import MeetingStore

NOW = datetime(2026, 11, 18, 13, 30, tzinfo=UTC)
DAY = date(2026, 11, 18)


async def test_claim_is_once_per_key(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    try:
        assert await store.claim_job("premarket:2026-11-18", DAY, NOW)
        assert not await store.claim_job("premarket:2026-11-18", DAY, NOW)
        assert await store.job_keys(DAY) == {"premarket:2026-11-18"}
        assert await store.job_keys(date(2026, 11, 19)) == set()
    finally:
        await store.close()


async def test_finish_records_meeting_and_reason(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    try:
        await store.claim_job("premarket:2026-11-18", DAY, NOW)
        await store.finish_job(
            "premarket:2026-11-18", "started", meeting_id="m-1", reason="6 symbols"
        )
        run = await store.job("premarket:2026-11-18")
        assert run is not None
        assert (run.status, run.meeting_id, run.reason) == (
            "started",
            "m-1",
            "6 symbols",
        )
        assert await store.job("release:2026-11-18") is None
    finally:
        await store.close()


async def test_cost_since_counts_only_later_usage(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    try:
        for at, cost in ((NOW - timedelta(days=1), "1.50"), (NOW, "0.25")):
            await store.record_llm_usage(
                meeting_id="m",
                role_id="r",
                model="x",
                input_tokens=1,
                output_tokens=1,
                cache_read_tokens=0,
                cost_usd=Decimal(cost),
                cost_aud=Decimal(cost),
                at=at,
            )
        assert await store.llm_cost_since(NOW - timedelta(hours=1)) == Decimal("0.25")
        assert await store.llm_cost_since(NOW - timedelta(days=2)) == Decimal("1.75")
    finally:
        await store.close()
