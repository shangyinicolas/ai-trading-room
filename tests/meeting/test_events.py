import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from core.clock import FixedClock
from core.domain import Rating, Side
from meeting.events import Event, EventLog, EventType
from meeting.store import (
    MeetingRecord,
    MeetingStatus,
    MeetingStore,
    QueuedOrder,
    QueuedOrderStatus,
)

T0 = datetime(2026, 11, 18, 13, 30, tzinfo=UTC)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[MeetingStore]:
    opened = await MeetingStore.open(tmp_path / "meetings.db")
    yield opened
    await opened.close()


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(T0)


@pytest.fixture
def log(store: MeetingStore, clock: FixedClock) -> EventLog:
    return EventLog(store, clock)


def _meeting(meeting_id: str = "m-1", started: datetime = T0) -> MeetingRecord:
    return MeetingRecord(
        meeting_id=meeting_id,
        kind="premarket",
        trigger="schedule",
        symbols=("NVDA", "SPY"),
        status=MeetingStatus.RUNNING,
        started_at=started,
        ended_at=None,
    )


async def _speak(log: EventLog, meeting_id: str, text: str) -> Event:
    return await log.append(
        meeting_id, "manager", EventType.SPEECH, {"text": text}, symbol="NVDA"
    )


async def test_append_assigns_increasing_seq_per_meeting(log: EventLog) -> None:
    first = await _speak(log, "m-1", "a")
    second = await _speak(log, "m-1", "b")
    other = await _speak(log, "m-2", "c")
    assert (first.seq, second.seq, other.seq) == (1, 2, 1)
    assert first.at == T0
    assert first.symbol == "NVDA"


async def test_events_after_seq_returns_only_newer(
    log: EventLog, store: MeetingStore
) -> None:
    for text in "abc":
        await _speak(log, "m-1", text)
    newer = await store.events("m-1", after_seq=1)
    assert [e.content["text"] for e in newer] == ["b", "c"]


async def test_event_is_stored_before_published(
    log: EventLog, store: MeetingStore
) -> None:
    subscription = log.subscribe()
    await _speak(log, "m-1", "hello")
    received = await asyncio.wait_for(anext(aiter(subscription)), timeout=1)
    stored = await store.events("m-1")
    assert received in stored
    subscription.close()


async def test_replay_equals_live_stream(log: EventLog, store: MeetingStore) -> None:
    subscription = log.subscribe()
    await log.append("m-1", "user", EventType.USER_MESSAGE, {"text": "hi"})
    await log.append(
        "m-1", "trader", EventType.DECISION, {"rating": "buy"}, decision_id="d-1"
    )
    await log.append(
        "m-1", "trader", EventType.SPEECH, {"text": "because"}, parent_seq=1
    )
    live = [await anext(aiter(subscription)) for _ in range(3)]
    subscription.close()
    assert live == await store.events("m-1")


async def test_slow_subscriber_is_dropped_without_blocking(
    store: MeetingStore, clock: FixedClock
) -> None:
    log = EventLog(store, clock, queue_size=2)
    slow = log.subscribe()
    for text in "abcde":
        await asyncio.wait_for(_speak(log, "m-1", text), timeout=1)
    assert slow.is_dropped
    assert len(await store.events("m-1")) == 5


async def test_closed_subscription_stops_receiving(log: EventLog) -> None:
    subscription = log.subscribe()
    subscription.close()
    await _speak(log, "m-1", "after close")
    assert log.subscriber_count == 0


async def test_concurrent_appends_get_unique_seq(
    log: EventLog, store: MeetingStore
) -> None:
    await asyncio.gather(*(_speak(log, "m-1", str(i)) for i in range(40)))
    seqs = [event.seq for event in await store.events("m-1")]
    assert seqs == list(range(1, 41))


async def test_meeting_records_round_trip(store: MeetingStore) -> None:
    await store.create_meeting(_meeting("m-old", T0 - timedelta(hours=1)))
    await store.create_meeting(_meeting("m-new"))
    await store.set_meeting_status("m-new", MeetingStatus.FINISHED, T0)
    finished = await store.get_meeting("m-new")
    assert finished is not None
    assert finished.status is MeetingStatus.FINISHED
    assert finished.ended_at == T0
    assert finished.symbols == ("NVDA", "SPY")
    listed = await store.list_meetings(limit=10)
    assert [m.meeting_id for m in listed] == ["m-new", "m-old"]
    assert await store.get_meeting("nope") is None


async def test_queued_orders_round_trip(store: MeetingStore) -> None:
    order = QueuedOrder(
        queue_id="q-1",
        meeting_id="m-1",
        decision_id="d-1",
        symbol="NVDA",
        side=Side.BUY,
        qty=Decimal("11"),
        limit_price_usd=Decimal("180.00"),
        rating=Rating.BUY,
        status=QueuedOrderStatus.QUEUED,
        created_at=T0,
    )
    await store.add_queued_order(order)
    await store.set_queued_order_status("q-1", QueuedOrderStatus.CANCELLED)
    (loaded,) = await store.queued_orders("m-1")
    assert loaded.status is QueuedOrderStatus.CANCELLED
    assert loaded.qty == Decimal("11")


async def test_llm_usage_and_decisions_are_recorded(store: MeetingStore) -> None:
    await store.record_llm_usage(
        meeting_id="m-1",
        role_id="trader",
        model="claude-sonnet-5-5",
        input_tokens=1000,
        output_tokens=200,
        cache_read_tokens=0,
        cost_usd=Decimal("0.004"),
        cost_aud=Decimal("0.006"),
        at=T0,
    )
    await store.save_decision(
        decision_id="d-1",
        meeting_id="m-1",
        symbol="NVDA",
        content={"rating": "buy", "target_weight_pct": "0.20"},
        at=T0,
    )
    totals = await store.llm_cost_totals("m-1")
    assert totals == (Decimal("0.004"), Decimal("0.006"))
    decision = await store.get_decision("d-1")
    assert decision == {"rating": "buy", "target_weight_pct": "0.20"}


async def test_close_wakes_a_waiting_consumer(log: EventLog) -> None:
    subscription = log.subscribe()
    received: list[Event] = []

    async def consume() -> None:
        async for event in subscription:
            received.append(event)

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0)
    subscription.close()
    await asyncio.wait_for(consumer, timeout=1)
    assert received == []
