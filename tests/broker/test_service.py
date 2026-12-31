import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import aiosqlite
import pytest

from core.clock import FixedClock
from core.domain import OrderStatus
from core.settings import BrokerSettings
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.risk import RejectCode
from mcp_servers.broker.service import BrokerService, PlaceOrderResult
from mcp_servers.broker.store import TradingStore
from tests.broker.conftest import ServiceFactory


@pytest.fixture
async def service(make_service: ServiceFactory) -> BrokerService:
    return await make_service()


def order(**overrides: object) -> dict[str, object]:
    raw: dict[str, object] = {
        "decision_id": "decision-1",
        "symbol": "NVDA",
        "side": "buy",
        "qty": "2",
        "limit_price_usd": "180",
        "rating": "buy",
    }
    raw.update(overrides)
    return raw


def reject_codes(result: PlaceOrderResult) -> set[RejectCode]:
    return {rejection.code for rejection in result.rejections}


async def _count(path: Path, table: str) -> int:
    async with (
        aiosqlite.connect(path) as db,
        db.execute(f"SELECT COUNT(*) FROM {table}") as cursor,
    ):
        row = await cursor.fetchone()
        assert row is not None
        return int(row[0])


# --- the happy path and recording ------------------------------------------------


async def test_approved_buy_fills_and_records_order_fills_and_risk_event(
    service: BrokerService, db_path: Path
) -> None:
    result = await service.place_order(order())
    assert result.status is OrderStatus.FILLED
    assert result.order_id is not None
    orders = await service.list_orders()
    assert [(o.order_id, o.status) for o in orders] == [
        (result.order_id, OrderStatus.FILLED)
    ]
    assert await _count(db_path, "fills") == 1
    assert await _count(db_path, "risk_events") == 1
    assert await _count(db_path, "account_snapshots") == 1


async def test_rejected_order_is_recorded_with_reasons(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    adapter.set_quote("ZZZZ", Decimal("50"))
    result = await service.place_order(order(symbol="ZZZZ", limit_price_usd="50"))
    assert result.status is OrderStatus.REJECTED
    assert reject_codes(result) == {RejectCode.NOT_IN_UNIVERSE}
    (recorded,) = await service.list_orders()
    assert recorded.status is OrderStatus.REJECTED
    assert {r.code for r in recorded.rejections} == {RejectCode.NOT_IN_UNIVERSE}


async def test_invalid_input_returns_invalid_order_without_db_row(
    service: BrokerService,
) -> None:
    result = await service.place_order(order(qty="NaN"))
    assert result.status is OrderStatus.REJECTED
    assert result.order_id is None
    assert reject_codes(result) == {RejectCode.INVALID_ORDER}
    assert await service.list_orders() == []


# --- idempotency and uncertain orders --------------------------------------------


async def test_duplicate_decision_id_rejected(service: BrokerService) -> None:
    await service.place_order(order())
    again = await service.place_order(order())
    assert reject_codes(again) == {RejectCode.DUPLICATE_DECISION}
    assert len(await service.list_orders()) == 1


async def test_decision_id_can_retry_after_rejection(
    service: BrokerService, stop_file: Path
) -> None:
    await asyncio.to_thread(stop_file.touch)
    first = await service.place_order(order())
    assert reject_codes(first) == {RejectCode.STOP_FILE}
    await asyncio.to_thread(stop_file.unlink)
    assert (await service.place_order(order())).status is OrderStatus.FILLED


async def test_adapter_exception_marks_uncertain_and_blocks_retry(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    adapter.fail_next_submit(TimeoutError("reply lost"), is_accepted=True)
    first = await service.place_order(order())
    assert first.status is OrderStatus.UNCERTAIN
    retry = await service.place_order(order())
    assert reject_codes(retry) == {RejectCode.ORDER_UNCERTAIN}


async def test_sync_orders_resolves_uncertain_to_broker_status(
    service: BrokerService, adapter: FakeAdapter, db_path: Path
) -> None:
    adapter.fail_next_submit(TimeoutError("reply lost"), is_accepted=True)
    first = await service.place_order(order())
    await service.sync_orders()
    (recorded,) = await service.list_orders()
    assert recorded.order_id == first.order_id
    assert recorded.status is OrderStatus.FILLED
    assert await _count(db_path, "fills") == 1


async def test_sync_orders_waits_out_grace_before_freeing_lost_order(
    service: BrokerService, adapter: FakeAdapter, clock: FixedClock
) -> None:
    # Final review I3: a real broker can lag after a timeout, so "unknown" right
    # away must not free the decision for a duplicate.
    adapter.fail_next_submit(ConnectionError("broker down"))
    first = await service.place_order(order())
    assert first.status is OrderStatus.UNCERTAIN
    await service.sync_orders()
    (recorded,) = await service.list_orders()
    assert recorded.status is OrderStatus.UNCERTAIN
    assert reject_codes(await service.place_order(order())) == {
        RejectCode.ORDER_UNCERTAIN
    }
    clock.advance(119)
    await service.sync_orders()
    assert (await service.list_orders())[0].status is OrderStatus.UNCERTAIN
    clock.advance(1)
    await service.sync_orders()
    assert (await service.list_orders())[0].status is OrderStatus.REJECTED
    assert (await service.place_order(order())).status is OrderStatus.FILLED


async def test_sync_orders_picks_up_later_fill(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    result = await service.place_order(order(limit_price_usd="179"))
    assert result.status is OrderStatus.SUBMITTED
    adapter.set_quote("NVDA", Decimal("178.50"))
    updates = await service.sync_orders()
    assert [u.status for u in updates] == [OrderStatus.FILLED]
    (recorded,) = await service.list_orders()
    assert recorded.status is OrderStatus.FILLED


async def test_cancel_open_order(service: BrokerService) -> None:
    placed = await service.place_order(order(limit_price_usd="179"))
    assert placed.order_id is not None
    cancelled = await service.cancel_order(placed.order_id)
    assert cancelled.status is OrderStatus.CANCELLED
    (recorded,) = await service.list_orders()
    assert recorded.status is OrderStatus.CANCELLED


async def test_cancel_unknown_order_is_rejected(service: BrokerService) -> None:
    result = await service.cancel_order("nope")
    assert result.status is OrderStatus.REJECTED
    assert reject_codes(result) == {RejectCode.INVALID_ORDER}


# --- risk state over time --------------------------------------------------------


async def test_concurrent_buys_respect_max_opening_orders(
    service: BrokerService,
) -> None:
    results = await asyncio.gather(
        *(service.place_order(order(decision_id=f"d-{i}", qty="1")) for i in range(6))
    )
    statuses = sorted(r.status for r in results)
    assert statuses.count(OrderStatus.FILLED) == 5
    rejected = [r for r in results if r.status is OrderStatus.REJECTED]
    assert [reject_codes(r) for r in rejected] == [{RejectCode.MAX_OPENING_ORDERS}]


async def test_risk_state_survives_restart(make_service: ServiceFactory) -> None:
    first = await make_service()
    await first.place_order(order(decision_id="d-1", qty="1"))
    await first.place_order(order(decision_id="d-2", qty="1"))
    restarted = await make_service()
    assert (await restarted.get_risk_status()).opening_orders_today == 2


async def test_new_ny_day_resets_opening_count(
    service: BrokerService, clock: FixedClock
) -> None:
    await service.place_order(order(decision_id="d-1", qty="1"))
    assert (await service.get_risk_status()).opening_orders_today == 1
    clock.advance(timedelta(days=1).total_seconds())
    status = await service.get_risk_status()
    assert status.opening_orders_today == 0
    assert status.remaining_opening_orders == 5


async def test_daily_loss_halt_blocks_buy_after_price_drop(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    await service.place_order(order(decision_id="d-1", qty="11"))
    adapter.set_quote("NVDA", Decimal("160"))  # loses 220 USD, 2.2% of 10000
    buy = await service.place_order(
        order(decision_id="d-2", symbol="AAPL", qty="1", limit_price_usd="230")
    )
    assert reject_codes(buy) == {RejectCode.DAILY_LOSS_HALT}
    sell = await service.place_order(
        order(decision_id="d-3", side="sell", qty="11", limit_price_usd="160")
    )
    assert sell.status is OrderStatus.FILLED
    assert (await service.get_risk_status()).is_daily_loss_halted


async def test_drawdown_halt_and_manual_clear(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    await service.place_order(order(decision_id="d-1", qty="11"))
    adapter.set_quote("NVDA", Decimal("89"))  # loses 1001 USD, over 10%
    assert (await service.get_risk_status()).is_drawdown_halted
    await service.clear_drawdown_halt()
    status = await service.get_risk_status()
    assert not status.is_drawdown_halted
    assert status.peak_equity_usd == Decimal("8999")


async def test_record_cash_flow_moves_baseline_and_peak(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    await service.get_risk_status()
    adapter.deposit(Decimal("1000"))
    await service.record_cash_flow(Decimal("1000"))
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("11000")
    assert status.peak_equity_usd == Decimal("11000")
    assert not status.is_daily_loss_halted


async def test_record_cash_flow_on_first_call_of_new_day(
    service: BrokerService, adapter: FakeAdapter, clock: FixedClock
) -> None:
    await service.get_risk_status()
    clock.advance(timedelta(days=1).total_seconds())
    adapter.deposit(Decimal("1000"))
    await service.record_cash_flow(Decimal("1000"))
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("11000")


# --- context the service assembles ------------------------------------------------


async def test_stop_file_blocks_buy(service: BrokerService, stop_file: Path) -> None:
    await asyncio.to_thread(stop_file.touch)
    assert reject_codes(await service.place_order(order())) == {RejectCode.STOP_FILE}
    assert (await service.get_risk_status()).is_stop_file_present


async def test_missing_quote_for_held_position_rejects_with_context_unavailable(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    await service.place_order(order(decision_id="d-1"))
    adapter.remove_quote("NVDA")
    result = await service.place_order(
        order(decision_id="d-2", symbol="AAPL", qty="1", limit_price_usd="230")
    )
    assert reject_codes(result) == {RejectCode.CONTEXT_UNAVAILABLE}


async def test_earnings_date_from_broker_blocks_buy(service: BrokerService) -> None:
    # MSFT reports 2026-11-20, two trading days after 2026-11-18.
    result = await service.place_order(
        order(symbol="MSFT", qty="1", limit_price_usd="480")
    )
    assert reject_codes(result) == {RejectCode.EARNINGS_BLACKOUT}


async def test_recent_stop_out_blocks_buy(
    make_service: ServiceFactory, db_path: Path
) -> None:
    service = await make_service()
    other = await TradingStore.open(db_path)
    await other.record_stop_out("NVDA", date(2026, 11, 17))
    await other.close()
    assert reject_codes(await service.place_order(order())) == {RejectCode.COOLDOWN}


async def test_virtual_capital_caps_effective_equity(
    make_service: ServiceFactory, broker_settings: BrokerSettings
) -> None:
    capped = broker_settings.model_copy(update={"virtual_capital_usd": Decimal("5000")})
    service = await make_service(capped)
    too_big = await service.place_order(order(decision_id="d-1", qty="6"))
    assert reject_codes(too_big) == {RejectCode.POSITION_CAP}
    fits = await service.place_order(order(decision_id="d-2", qty="5"))
    assert fits.status is OrderStatus.FILLED
    view = await service.get_account_view()
    assert view.effective_equity_usd == Decimal("5000")


async def test_account_view_values_positions(service: BrokerService) -> None:
    await service.place_order(order(qty="10"))
    view = await service.get_account_view()
    assert view.cash_usd == Decimal("8200")
    assert view.equity_usd == Decimal("10000")
    (nvda,) = view.positions
    assert nvda.market_value_usd == Decimal("1800")
    assert nvda.weight_pct == Decimal("0.18")


async def test_resting_buys_cannot_add_up_past_the_position_cap(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    # Final review C1: three resting AAPL buys of 1824 USD each used to all pass.
    placed = [
        await service.place_order(
            order(decision_id=f"d-{i}", symbol="AAPL", qty="8", limit_price_usd="228")
        )
        for i in range(3)
    ]
    assert [p.status for p in placed] == [
        OrderStatus.SUBMITTED,
        OrderStatus.REJECTED,
        OrderStatus.REJECTED,
    ]
    assert reject_codes(placed[1]) == {RejectCode.POSITION_CAP}
    adapter.set_quote("AAPL", Decimal("228"))
    await service.sync_orders()
    (aapl,) = (await service.get_account_view()).positions
    assert aapl.weight_pct <= Decimal("0.20")


async def test_second_full_sell_of_same_position_is_rejected(
    service: BrokerService,
) -> None:
    await service.place_order(order(decision_id="d-buy", qty="5"))
    first = await service.place_order(
        order(decision_id="d-s1", side="sell", qty="5", limit_price_usd="181.5")
    )
    assert first.status is OrderStatus.SUBMITTED
    second = await service.place_order(
        order(decision_id="d-s2", side="sell", qty="5", limit_price_usd="181.5")
    )
    assert reject_codes(second) == {RejectCode.SELL_EXCEEDS_POSITION}


# --- hung broker calls (final review I1) ---------------------------------------


async def test_hung_submit_times_out_to_uncertain_and_frees_the_gateway(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    broker_settings: BrokerSettings,
) -> None:
    quick = broker_settings.model_copy(update={"broker_call_timeout_s": 0.05})
    service = await make_service(quick)
    adapter.hang_next_call("submit_order")
    result = await service.place_order(order())
    assert result.status is OrderStatus.UNCERTAIN
    status = await asyncio.wait_for(service.get_risk_status(), timeout=1)
    assert status.opening_orders_today == 1


async def test_hung_account_read_rejects_order(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    broker_settings: BrokerSettings,
) -> None:
    quick = broker_settings.model_copy(update={"broker_call_timeout_s": 0.05})
    service = await make_service(quick)
    adapter.hang_next_call("get_account")
    result = await service.place_order(order())
    assert reject_codes(result) == {RejectCode.CONTEXT_UNAVAILABLE}


async def test_cancelled_place_order_leaves_order_uncertain(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    started = adapter.hang_next_call("submit_order")
    task = asyncio.create_task(service.place_order(order()))
    await asyncio.wait_for(started.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    (recorded,) = await service.list_orders()
    assert recorded.status is OrderStatus.UNCERTAIN
    retry = await service.place_order(order())
    assert reject_codes(retry) == {RejectCode.ORDER_UNCERTAIN}


async def test_overnight_gap_down_counts_toward_daily_loss(
    service: BrokerService, adapter: FakeAdapter, clock: FixedClock
) -> None:
    # Final review I5: equity seen last on day one is the next day's baseline.
    await service.place_order(order(qty="11"))
    await service.get_risk_status()
    clock.advance(timedelta(days=1).total_seconds())
    adapter.set_quote("NVDA", Decimal("153"))  # 11 x 27 = 297 USD, 2.97% gap
    status = await service.get_risk_status()
    assert status.is_daily_loss_halted
    assert status.day_baseline_equity_usd == Decimal("10000")


# --- background reconciliation (final review I2) --------------------------------


async def _wait_for_status(service: BrokerService, wanted: OrderStatus) -> None:
    async def poll() -> None:
        # The poller under test writes only to the database; there is no event
        # to await, so the test polls the same way a client would.
        while (await service.list_orders())[0].status is not wanted:  # noqa: ASYNC110
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout=2)


async def test_poller_picks_up_a_resting_fill(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    await service.place_order(order(limit_price_usd="179"))
    poller = asyncio.create_task(service.run_poller(interval_s=0.01))
    try:
        adapter.set_quote("NVDA", Decimal("178.50"))
        await _wait_for_status(service, OrderStatus.FILLED)
    finally:
        poller.cancel()


async def test_poller_survives_a_failed_poll(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    broker_settings: BrokerSettings,
) -> None:
    quick = broker_settings.model_copy(update={"broker_call_timeout_s": 0.05})
    service = await make_service(quick)
    await service.place_order(order(limit_price_usd="179"))
    adapter.hang_next_call("get_order")
    adapter.set_quote("NVDA", Decimal("178.50"))
    poller = asyncio.create_task(service.run_poller(interval_s=0.01))
    try:
        await _wait_for_status(service, OrderStatus.FILLED)
    finally:
        poller.cancel()


# --- guard stop fills start the cooldown -----------------------------------


async def _guard_sell_after_buy(service: BrokerService, reason: str) -> None:
    bought = await service.place_order(order(decision_id="buy-1"))
    assert bought.status is OrderStatus.FILLED
    sold = await service.place_order(
        order(
            decision_id=f"guard:{reason}:NVDA:2026-11-18",
            side="sell",
            rating="sell",
            source="guard",
        )
    )
    assert sold.status is OrderStatus.FILLED


async def test_guard_stop_fill_starts_cooldown(service: BrokerService) -> None:
    await _guard_sell_after_buy(service, "stop")
    again = await service.place_order(order(decision_id="buy-2"))
    assert RejectCode.COOLDOWN in reject_codes(again)


async def test_guard_take_fill_no_cooldown(service: BrokerService) -> None:
    await _guard_sell_after_buy(service, "take")
    again = await service.place_order(order(decision_id="buy-2"))
    assert RejectCode.COOLDOWN not in reject_codes(again)


# --- one missing quote does not block a protective sell --------------------


async def test_guard_sell_priced_with_last_known_quote_for_other_symbol(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    await service.place_order(order(decision_id="d-1"))  # 2 NVDA
    await service.place_order(
        order(decision_id="d-2", symbol="AAPL", qty="1", limit_price_usd="230")
    )
    await service.get_account_view()  # quotes for both are seen
    adapter.remove_quote("NVDA")
    sold = await service.place_order(
        order(
            decision_id="guard:stop:AAPL:2026-11-18",
            symbol="AAPL",
            side="sell",
            qty="1",
            limit_price_usd="230",
            rating="sell",
            source="guard",
        )
    )
    assert sold.status is not OrderStatus.REJECTED, sold.rejections
    bought = await service.place_order(
        order(decision_id="d-3", symbol="AAPL", qty="1", limit_price_usd="230")
    )
    assert reject_codes(bought) == {RejectCode.CONTEXT_UNAVAILABLE}


async def test_stale_quote_on_another_holding_does_not_block_a_sell(
    service: BrokerService, adapter: FakeAdapter
) -> None:
    # Final review I2: a suspended holding (stale quote) is still valued.
    await service.place_order(order(decision_id="d-1"))  # 2 NVDA
    await service.place_order(
        order(decision_id="d-2", symbol="AAPL", qty="1", limit_price_usd="230")
    )
    adapter.set_quote("NVDA", Decimal("180"), as_of=datetime(1970, 1, 1, tzinfo=UTC))
    sold = await service.place_order(
        order(
            decision_id="guard:stop:AAPL:2026-11-18",
            symbol="AAPL",
            side="sell",
            qty="1",
            limit_price_usd="230",
            rating="sell",
            source="guard",
        )
    )
    assert sold.status is not OrderStatus.REJECTED, sold.rejections
    stale = await service.place_order(order(decision_id="d-3"))
    assert RejectCode.QUOTE_STALE in reject_codes(stale)
