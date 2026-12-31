from datetime import date, timedelta
from decimal import Decimal

import pytest

from core.calendar import TradingCalendar
from core.clock import FixedClock
from core.domain import OrderStatus, Position, Side
from core.settings import BrokerSettings, FakeBrokerSettings
from mcp_servers.broker.fake import FakeAdapter
from tests.broker.conftest import NOW, make_intent


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(NOW)


@pytest.fixture
def fake_settings(broker_settings: BrokerSettings) -> FakeBrokerSettings:
    assert broker_settings.fake is not None
    return broker_settings.fake.model_copy(
        update={"earnings_dates": {"NVDA": date(2026, 11, 25)}}
    )


@pytest.fixture
def adapter(fake_settings: FakeBrokerSettings, clock: FixedClock) -> FakeAdapter:
    return FakeAdapter(fake_settings, clock)


async def test_starts_with_configured_cash_and_no_positions(
    adapter: FakeAdapter,
) -> None:
    account = await adapter.get_account()
    assert account.cash_usd == Decimal("10000")
    assert account.positions == ()
    assert adapter.kind == "fake"


async def test_marketable_buy_fills_at_quote_and_updates_cash(
    adapter: FakeAdapter,
) -> None:
    update = await adapter.submit_order("o-1", make_intent(qty="2", limit="181"))
    assert update.status is OrderStatus.FILLED
    assert [(f.qty, f.price_usd) for f in update.fills] == [
        (Decimal("2"), Decimal("180"))
    ]
    account = await adapter.get_account()
    assert account.cash_usd == Decimal("9640")
    assert account.positions == (Position("NVDA", Decimal("2"), Decimal("180")),)


async def test_non_marketable_order_stays_submitted_until_quote_moves(
    adapter: FakeAdapter,
) -> None:
    update = await adapter.submit_order("o-1", make_intent(qty="2", limit="179"))
    assert update.status is OrderStatus.SUBMITTED
    adapter.set_quote("NVDA", Decimal("178.50"))
    polled = await adapter.get_order("o-1")
    assert polled is not None
    assert polled.status is OrderStatus.FILLED
    assert polled.fills[0].price_usd == Decimal("178.50")


async def test_average_cost_is_weighted_across_buys(adapter: FakeAdapter) -> None:
    await adapter.submit_order("o-1", make_intent(qty="2", limit="180"))
    adapter.set_quote("NVDA", Decimal("190"))
    await adapter.submit_order("o-2", make_intent(qty="2", limit="190"))
    position = (await adapter.get_account()).position("NVDA")
    assert position == Position("NVDA", Decimal("4"), Decimal("185"))


async def test_full_sell_removes_position(adapter: FakeAdapter) -> None:
    await adapter.submit_order("o-1", make_intent(qty="2", limit="180"))
    sell = make_intent(side=Side.SELL, qty="2", limit="180", decision_id="d-2")
    update = await adapter.submit_order("o-2", sell)
    assert update.status is OrderStatus.FILLED
    account = await adapter.get_account()
    assert account.positions == ()
    assert account.cash_usd == Decimal("10000")


async def test_buy_without_enough_cash_is_rejected(adapter: FakeAdapter) -> None:
    update = await adapter.submit_order("o-1", make_intent(qty="100", limit="180"))
    assert update.status is OrderStatus.REJECTED
    assert (await adapter.get_account()).cash_usd == Decimal("10000")


async def test_sell_more_than_held_is_rejected(adapter: FakeAdapter) -> None:
    sell = make_intent(side=Side.SELL, qty="1", limit="180")
    assert (await adapter.submit_order("o-1", sell)).status is OrderStatus.REJECTED


async def test_cancel_open_order(adapter: FakeAdapter) -> None:
    await adapter.submit_order("o-1", make_intent(qty="2", limit="170"))
    assert (await adapter.cancel_order("o-1")).status is OrderStatus.CANCELLED
    adapter.set_quote("NVDA", Decimal("160"))
    polled = await adapter.get_order("o-1")
    assert polled is not None
    assert polled.status is OrderStatus.CANCELLED
    assert (await adapter.get_account()).positions == ()


async def test_cancel_filled_order_keeps_it_filled(adapter: FakeAdapter) -> None:
    await adapter.submit_order("o-1", make_intent(qty="2", limit="180"))
    assert (await adapter.cancel_order("o-1")).status is OrderStatus.FILLED


async def test_unknown_order_returns_none(adapter: FakeAdapter) -> None:
    assert await adapter.get_order("nope") is None


async def test_quote_timestamp_comes_from_clock(
    adapter: FakeAdapter, clock: FixedClock
) -> None:
    clock.advance(120)
    quote = await adapter.get_quote("NVDA")
    assert quote is not None
    assert quote.as_of == NOW + timedelta(seconds=120)


async def test_pinned_quote_time_goes_stale(
    adapter: FakeAdapter, clock: FixedClock
) -> None:
    adapter.set_quote("NVDA", Decimal("181"), as_of=NOW)
    clock.advance(120)
    quote = await adapter.get_quote("NVDA")
    assert quote is not None
    assert quote.as_of == NOW
    assert quote.price_usd == Decimal("181")


async def test_unknown_quote_is_none(adapter: FakeAdapter) -> None:
    assert await adapter.get_quote("ZZZZ") is None


async def test_remove_quote(adapter: FakeAdapter) -> None:
    adapter.remove_quote("NVDA")
    assert await adapter.get_quote("NVDA") is None


async def test_next_earnings_date_from_settings(adapter: FakeAdapter) -> None:
    assert await adapter.get_next_earnings_date("NVDA") == date(2026, 11, 25)
    assert await adapter.get_next_earnings_date("SPY") is None


async def test_deposit_adds_cash(adapter: FakeAdapter) -> None:
    adapter.deposit(Decimal("500"))
    assert (await adapter.get_account()).cash_usd == Decimal("10500")


async def test_only_a_reported_deposit_is_listed_on_its_day(
    adapter: FakeAdapter, clock: FixedClock
) -> None:
    today = TradingCalendar().ny_date(clock.now())
    adapter.deposit(Decimal("500"))
    adapter.deposit(Decimal("300"), reported=True)
    adapter.deposit(Decimal("-100"), reported=True)
    flows = await adapter.list_cash_flows(today)
    assert [(f.amount_usd, f.kind) for f in flows] == [
        (Decimal("300"), "Deposit"),
        (Decimal("-100"), "Withdrawal"),
    ]
    assert len({f.flow_id for f in flows}) == 2
    assert await adapter.list_cash_flows(today - timedelta(days=1)) == []


async def test_fail_next_submit_raises_once(adapter: FakeAdapter) -> None:
    adapter.fail_next_submit(TimeoutError("broker did not answer"))
    with pytest.raises(TimeoutError):
        await adapter.submit_order("o-1", make_intent())
    assert await adapter.get_order("o-1") is None
    update = await adapter.submit_order("o-2", make_intent(decision_id="d-2"))
    assert update.status is OrderStatus.FILLED


async def test_fail_after_accept_keeps_the_order(adapter: FakeAdapter) -> None:
    adapter.fail_next_submit(TimeoutError("reply lost"), is_accepted=True)
    with pytest.raises(TimeoutError):
        await adapter.submit_order("o-1", make_intent())
    polled = await adapter.get_order("o-1")
    assert polled is not None
    assert polled.status is OrderStatus.FILLED


async def test_hang_next_call_blocks_until_cancelled(adapter: FakeAdapter) -> None:
    import asyncio

    started = adapter.hang_next_call("get_account")
    task = asyncio.create_task(adapter.get_account())
    await asyncio.wait_for(started.wait(), timeout=1)
    assert not task.done()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (await adapter.get_account()).cash_usd == Decimal("10000")


async def test_day_order_expires_at_the_close(
    adapter: FakeAdapter, clock: FixedClock
) -> None:
    # NOW is 15:00 in New York; the limit is below the 180 quote.
    resting = await adapter.submit_order("o-1", make_intent(qty="2", limit="170"))
    assert resting.status is OrderStatus.SUBMITTED
    clock.advance(65 * 60)  # 16:05, after the close
    expired = await adapter.get_order("o-1")
    assert expired is not None
    assert expired.status is OrderStatus.CANCELLED
    clock.advance(18 * 3600)  # the next morning the price falls through the limit
    adapter.set_quote("NVDA", Decimal("165"))
    again = await adapter.get_order("o-1")
    assert again is not None
    assert again.status is OrderStatus.CANCELLED
    assert again.fills == ()
    assert (await adapter.get_account()).positions == ()


async def test_day_order_still_fills_before_the_close(
    adapter: FakeAdapter, clock: FixedClock
) -> None:
    await adapter.submit_order("o-1", make_intent(qty="2", limit="170"))
    clock.advance(30 * 60)  # 15:30
    adapter.set_quote("NVDA", Decimal("169"))
    update = await adapter.get_order("o-1")
    assert update is not None
    assert update.status is OrderStatus.FILLED
