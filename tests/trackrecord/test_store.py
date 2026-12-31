from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from core.clock import UTC
from meeting.events import EventType
from meeting.store import MeetingRecord, MeetingStatus, MeetingStore
from trackrecord.models import Call, CallKind

T0 = datetime(2026, 12, 15, 14, 0, tzinfo=UTC)


async def seed(
    store: MeetingStore, meeting_id: str, status: MeetingStatus, cost: str
) -> None:
    await store.create_meeting(
        MeetingRecord(meeting_id, "regular", "scheduled", ("XLC",), status, T0, None)
    )
    await store.append_event(
        meeting_id=meeting_id,
        at=T0,
        sender="technical_analyst",
        type=EventType.SPEECH,
        symbol="XLC",
        decision_id=None,
        parent_seq=None,
        content={"text": "t", "view": "bullish"},
    )
    await store.append_event(
        meeting_id=meeting_id,
        at=T0,
        sender="manager",
        type=EventType.SPEECH,
        symbol="XLC",
        decision_id=None,
        parent_seq=None,
        content={"text": "hello"},
    )
    await store.save_decision(
        decision_id=f"d-{meeting_id}",
        meeting_id=meeting_id,
        symbol="XLC",
        content={"trader": {"rating": "buy"}},
        at=T0,
    )
    await store.record_llm_usage(
        meeting_id=meeting_id,
        role_id="manager",
        model="m",
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cost_usd=Decimal(cost),
        cost_aud=Decimal(cost),
        at=T0,
    )


async def test_sources_skip_fake_and_unfinished_meetings(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    await seed(store, "real", MeetingStatus.FINISHED, "0.3")
    await seed(store, "fake", MeetingStatus.FINISHED, "0")
    await seed(store, "running", MeetingStatus.RUNNING, "0.3")
    speeches, decisions = await store.track_record_sources()
    assert [(s.meeting_id, s.role_id) for s in speeches] == [
        ("real", "technical_analyst")
    ]
    assert speeches[0].content["view"] == "bullish"
    assert speeches[0].symbol == "XLC"
    assert speeches[0].at == T0
    assert [d.meeting_id for d in decisions] == ["real"]
    assert decisions[0].role_id == ""
    assert decisions[0].content == {"trader": {"rating": "buy"}}
    await store.close()


def make_call(label: str = "bullish") -> Call:
    return Call(
        call_id="m1:technical_analyst:XLC",
        meeting_id="m1",
        role_id="technical_analyst",
        symbol="XLC",
        kind=CallKind.ANALYST,
        made_at=T0,
        entry_day=date(2026, 12, 16),
        label=label,
        signal=Decimal("0.1250"),
        detail={"view": label, "stance_known": True},
    )


async def test_upsert_calls_is_idempotent(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    call = make_call()
    await store.upsert_calls([call])
    await store.upsert_calls([call])
    assert await store.calls() == [call]
    changed = make_call("bearish")
    await store.upsert_calls([changed])
    assert await store.calls() == [changed]
    await store.close()


async def test_latest_track_record_returns_newest(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    assert await store.latest_track_record() is None
    t2 = T0 + timedelta(days=1)
    await store.save_track_record(T0, {"n": 1})
    await store.save_track_record(t2, {"n": 2})
    assert await store.latest_track_record() == (t2, {"n": 2})
    await store.close()


async def test_save_track_record_keeps_only_newest_30(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    for n in range(35):
        await store.save_track_record(T0 + timedelta(days=n), {"n": n})
    async with store._db.execute(  # pyright: ignore[reportPrivateUsage]
        "SELECT COUNT(*), MIN(content_json) FROM track_record_snapshots"
    ) as cursor:
        row = await cursor.fetchone()
    assert row is not None
    assert row[0] == 30
    latest = await store.latest_track_record()
    assert latest is not None
    assert latest[1] == {"n": 34}
    await store.close()
