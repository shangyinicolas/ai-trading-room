"""Pre-market orders are re-priced at the open."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from meeting.events import EventType
from meeting.graph import quote_ready_check, release_queued_orders
from meeting.store import QueuedOrderStatus
from tests.meeting.harness import (
    BEFORE_OPEN,
    Harness,
    buy,
    fake_llm,
    meeting_harness,
    of_type,
)

OPEN = datetime(2026, 11, 18, 14, 31, tzinfo=UTC)  # 9:31 in New York
CAP = Decimal("0.05")


async def _queue(h: Harness) -> Decimal:
    h.clock.set(BEFORE_OPEN)
    llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
    await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    (queued,) = await h.store.queued_orders("m-1")
    h.clock.set(OPEN)
    return queued.limit_price_usd


async def test_gap_up_is_re_priced_at_the_open(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        before = await _queue(h)
        h.adapter.set_quote("NVDA", before * Decimal("1.03"))
        outcomes = await release_queued_orders(
            h.store, h.events, h.trading, "m-1", reprice_max_gap_pct=CAP
        )
        events = await h.store.events("m-1")
        refused, order = await h.broker.list_orders()
    assert [o.status for o in outcomes] == ["filled"]
    assert refused.qty == Decimal(11)
    assert refused.status.value == "rejected"
    new_limit = (before * Decimal("1.03")).quantize(Decimal("0.01"))
    assert order.limit_price_usd == new_limit
    # 11 shares were sized at the position cap, so 11 at the higher price is
    # refused; the release retries once with the same money: 10 shares.
    assert order.qty == Decimal(10)
    released = of_type(events, EventType.ORDER_STATUS)[-1].content
    assert released["repriced_from_usd"] == str(before)
    assert released["requantified_from"] == "11"
    assert released["first_try_rejected"]


async def test_big_gap_is_not_chased(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        before = await _queue(h)
        h.adapter.set_quote("NVDA", before * Decimal("1.08"))
        outcomes = await release_queued_orders(
            h.store, h.events, h.trading, "m-1", reprice_max_gap_pct=CAP
        )
        (queued,) = await h.store.queued_orders("m-1")
        orders = await h.broker.list_orders()
        events = await h.store.events("m-1")
    assert outcomes == []
    assert orders == []
    assert queued.status is QueuedOrderStatus.CANCELLED
    last = of_type(events, EventType.ORDER_STATUS)[-1].content
    assert last["status"] == "cancelled"
    assert "8.0%" in last["reasons"][0]


async def test_without_repricing_the_queued_limit_is_kept(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        before = await _queue(h)
        h.adapter.set_quote("NVDA", before * Decimal("1.03"))
        await release_queued_orders(h.store, h.events, h.trading, "m-1")
        (order,) = await h.broker.list_orders()
    assert order.limit_price_usd == before


async def test_gap_down_keeps_the_buy_quantity(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        before = await _queue(h)
        h.adapter.set_quote("NVDA", before * Decimal("0.98"))
        await release_queued_orders(
            h.store, h.events, h.trading, "m-1", reprice_max_gap_pct=CAP
        )
        (order,) = await h.broker.list_orders()
    assert order.qty == Decimal(11)
    assert order.limit_price_usd == (before * Decimal("0.98")).quantize(Decimal("0.01"))


async def test_stale_quote_keeps_only_that_order_queued(tmp_path: Path) -> None:
    """2026-12-23: a sell went out on yesterday's close and was refused for good."""
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(
            trader=[buy("NVDA", "0.05"), buy("MSFT", "0.05")],
            portfolio_manager=[buy("NVDA", "0.05"), buy("MSFT", "0.05")],
        )
        await h.run(h.context("m-1", "premarket", llm), ["NVDA", "MSFT"])
        h.clock.set(OPEN)
        ready = quote_ready_check(h.trading, h.clock, max_age_s=30)
        price = await h.trading.get_quote("NVDA")
        assert price is not None
        h.adapter.set_quote("NVDA", price, as_of=OPEN - timedelta(hours=17))

        async def release() -> dict[str, QueuedOrderStatus]:
            await release_queued_orders(
                h.store,
                h.events,
                h.trading,
                "m-1",
                reprice_max_gap_pct=CAP,
                quote_ready=ready,
            )
            return {q.symbol: q.status for q in await h.store.queued_orders("m-1")}

        first = await release()
        h.adapter.set_quote("NVDA", price, as_of=OPEN)
        second = await release()
        orders = await h.broker.list_orders()
    assert first == {
        "NVDA": QueuedOrderStatus.QUEUED,
        "MSFT": QueuedOrderStatus.SENT,
    }
    assert set(second.values()) == {QueuedOrderStatus.SENT}
    assert sorted(o.symbol for o in orders) == ["MSFT", "NVDA"]


async def test_quote_check_failure_keeps_the_order_queued(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue(h)

        async def broken(symbol: str) -> bool:
            raise ConnectionError("broker down")

        await release_queued_orders(
            h.store, h.events, h.trading, "m-1", quote_ready=broken
        )
        (queued,) = await h.store.queued_orders("m-1")
    assert queued.status is QueuedOrderStatus.QUEUED
