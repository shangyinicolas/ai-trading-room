"""Deposits and withdrawals the broker reports reach the risk state once each,
on the whole account only (fake broker)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from core.clock import FixedClock
from core.settings import BrokerSettings
from mcp_servers.broker.adapter import CashFlow
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.risk import RejectCode
from mcp_servers.broker.store import TradingStore
from tests.broker.conftest import ServiceFactory
from tests.broker.test_service import order, reject_codes

WAIT = 6
"""Seconds between cash-flow checks."""


async def test_reported_deposit_is_not_a_gain(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    await service.get_risk_status()
    adapter.deposit(Decimal("1000"), reported=True)
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("11000")
    assert status.peak_equity_usd == Decimal("11000")
    assert not status.is_daily_loss_halted
    assert not status.is_drawdown_halted


async def test_deposit_does_not_hide_a_loss(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    placed = await service.place_order(order(qty="10"))
    assert not placed.rejections
    await service.get_risk_status()
    adapter.set_quote("NVDA", Decimal("155"))  # 250 lost, 2.5% of 10000
    adapter.deposit(Decimal("5000"), reported=True)
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("15000")
    assert status.is_daily_loss_halted  # 250 of the day's 10000 is still 2.5%


async def test_each_flow_is_recorded_once_across_checks_and_restarts(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    await service.get_risk_status()
    adapter.deposit(Decimal("1000"), reported=True)
    for _ in range(3):
        clock.advance(WAIT)
        await service.get_risk_status()
    restarted = await make_service()
    await restarted.apply_startup_requests()
    status = await restarted.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("11000")
    assert status.peak_equity_usd == Decimal("11000")


async def test_a_deposit_seen_before_it_is_reported_trips_nothing(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    await service.get_risk_status()
    adapter.deposit(Decimal("1000"))  # cash moved, statement not yet
    clock.advance(WAIT)
    early = await service.get_risk_status()
    assert early.peak_equity_usd == Decimal("11000")
    adapter.report_cash_flow(Decimal("1000"))
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("11000")
    assert status.peak_equity_usd == Decimal("11000")
    assert not status.is_drawdown_halted
    assert not status.is_daily_loss_halted


async def test_a_new_peak_after_a_seen_deposit_then_a_dip_trips_nothing(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    assert not (await service.place_order(order(qty="10"))).rejections
    await service.get_risk_status()  # 10000
    adapter.deposit(Decimal("1000"))
    clock.advance(WAIT)
    await service.get_risk_status()  # 11000, the deposit counted as a gain
    adapter.set_quote("NVDA", Decimal("230"))
    clock.advance(WAIT)
    assert (await service.get_risk_status()).peak_equity_usd == Decimal("11500")
    adapter.set_quote("NVDA", Decimal("200"))
    adapter.report_cash_flow(Decimal("1000"))
    clock.advance(WAIT)
    status = await service.get_risk_status()  # 11200
    assert status.peak_equity_usd == Decimal("11500")
    assert status.day_baseline_equity_usd == Decimal("11000")
    assert not status.is_drawdown_halted
    assert not status.is_daily_loss_halted


async def test_a_deposit_seen_yesterday_and_reported_today_is_not_counted_twice(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    await service.get_risk_status()
    adapter.deposit(Decimal("1000"))
    clock.advance(WAIT)
    await service.get_risk_status()
    clock.advance(86400)
    adapter.report_cash_flow(Decimal("1000"), day=date(2026, 11, 18))
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("11000")
    assert status.peak_equity_usd == Decimal("11000")
    assert not status.is_daily_loss_halted


async def test_a_flow_reported_before_the_equity_shows_it_waits(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    clock: FixedClock,
    db_path: Path,
) -> None:
    service = await make_service()
    await service.get_risk_status()
    adapter.report_cash_flow(Decimal("1000"))
    clock.advance(WAIT)
    waiting = await service.get_risk_status()
    assert waiting.day_baseline_equity_usd == Decimal("10000")
    assert not waiting.is_daily_loss_halted
    adapter.deposit(Decimal("1000"))
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("11000")
    assert status.peak_equity_usd == Decimal("11000")
    store = await TradingStore.open(db_path)
    try:
        assert await store.has_cash_flow("fake-flow-1")
    finally:
        await store.close()


async def test_a_failed_cash_flow_read_refuses_buys_but_not_sells(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = await make_service()
    assert not (await service.place_order(order(qty="10"))).rejections

    async def broken(day: date) -> Sequence[CashFlow]:
        raise ConnectionError("statement unavailable")

    monkeypatch.setattr(adapter, "list_cash_flows", broken)
    clock.advance(WAIT)
    buy = await service.place_order(order(decision_id="d-2", qty="1"))
    assert reject_codes(buy) == {RejectCode.CONTEXT_UNAVAILABLE}
    sell = await service.place_order(
        order(decision_id="d-3", side="sell", qty="10", rating="sell")
    )
    assert not sell.rejections
    await service.get_risk_status()


async def test_two_deposits_seen_before_reported_both_lift_the_peak(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    assert not (await service.place_order(order(qty="10"))).rejections
    adapter.set_quote("NVDA", Decimal("160"))
    await service.get_risk_status()  # 9800, peak 10000
    for _ in range(2):
        adapter.deposit(Decimal("500"))
        clock.advance(WAIT)
        await service.get_risk_status()
    adapter.report_cash_flow(Decimal("500"))
    clock.advance(WAIT)
    await service.get_risk_status()
    adapter.report_cash_flow(Decimal("500"))
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert status.peak_equity_usd == Decimal("11000")
    assert status.day_baseline_equity_usd == Decimal("11000")


async def test_a_seen_deposit_after_a_recorded_withdrawal_trips_nothing(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    await service.get_risk_status()
    adapter.deposit(Decimal("1000"))
    clock.advance(WAIT)
    await service.get_risk_status()  # 11000, the deposit counted as a gain
    adapter.deposit(Decimal("-1200"), reported=True)
    clock.advance(WAIT)
    await service.get_risk_status()  # 9800, the withdrawal recorded in time
    adapter.report_cash_flow(Decimal("1000"))
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert status.peak_equity_usd == Decimal("9800")
    assert not status.is_drawdown_halted


async def test_a_cleared_drawdown_halt_stays_cleared_when_a_seen_deposit_arrives(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    assert not (await service.place_order(order(qty="11"))).rejections
    adapter.set_quote("NVDA", Decimal("89"))  # loses 1001, over 10%
    assert (await service.get_risk_status()).is_drawdown_halted
    adapter.deposit(Decimal("2000"))
    clock.advance(WAIT)
    await service.get_risk_status()
    await service.clear_drawdown_halt()
    adapter.report_cash_flow(Decimal("2000"))
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert not status.is_drawdown_halted


async def test_buys_stay_refused_until_a_cash_flow_read_succeeds(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = await make_service()
    working = adapter.list_cash_flows

    async def broken(day: date) -> Sequence[CashFlow]:
        raise ConnectionError("statement unavailable")

    monkeypatch.setattr(adapter, "list_cash_flows", broken)
    await service.get_risk_status()  # the poller's read fails
    clock.advance(1)
    buy = await service.place_order(order(qty="1"))
    assert reject_codes(buy) == {RejectCode.CONTEXT_UNAVAILABLE}
    monkeypatch.setattr(adapter, "list_cash_flows", working)
    clock.advance(30)
    assert not (await service.place_order(order(decision_id="d-2", qty="1"))).rejections


async def test_reported_withdrawal_is_not_a_loss(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    await service.get_risk_status()
    adapter.deposit(Decimal("-3000"), reported=True)
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("7000")
    assert status.peak_equity_usd == Decimal("7000")
    assert not status.is_drawdown_halted


async def test_two_flows_in_one_check_are_both_recorded(
    make_service: ServiceFactory, adapter: FakeAdapter, clock: FixedClock
) -> None:
    service = await make_service()
    await service.get_risk_status()
    adapter.deposit(Decimal("1000"), reported=True)
    adapter.deposit(Decimal("500"), reported=True)
    clock.advance(WAIT)
    status = await service.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("11500")
    assert status.peak_equity_usd == Decimal("11500")


async def test_first_check_after_a_start_reads_the_days_missed(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    clock: FixedClock,
    db_path: Path,
) -> None:
    service = await make_service()
    await service.get_risk_status()
    clock.advance(3 * 86400)  # stopped over three days
    adapter.deposit(Decimal("1000"))
    adapter.report_cash_flow(Decimal("1000"), day=date(2026, 11, 19))
    store = await TradingStore.open(db_path)
    await store.save_cash_flow_day(date(2026, 11, 18))
    await store.close()
    restarted = await make_service()
    await restarted.get_risk_status()
    store = await TradingStore.open(db_path)
    try:
        assert await store.has_cash_flow("fake-flow-1")
    finally:
        await store.close()


async def test_a_broker_that_cannot_report_is_asked_once(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[date] = []

    async def unreported(day: date) -> Sequence[CashFlow] | None:
        asked.append(day)
        return None

    monkeypatch.setattr(adapter, "list_cash_flows", unreported)
    service = await make_service()
    for _ in range(3):
        await service.get_risk_status()
        clock.advance(WAIT)
    assert len(asked) == 1


async def test_the_virtual_ledger_never_reads_cash_flows(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    broker_settings: BrokerSettings,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[date] = []

    async def spy(day: date) -> Sequence[CashFlow]:
        asked.append(day)
        return []

    monkeypatch.setattr(adapter, "list_cash_flows", spy)
    # The fake refuses a virtual capital in settings; model_copy skips the check.
    ledger = broker_settings.model_copy(update={"virtual_capital_usd": Decimal(5000)})
    service = await make_service(ledger)
    await service.get_risk_status()
    assert asked == []


async def test_a_basis_change_restarts_baseline_and_peak(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    broker_settings: BrokerSettings,
) -> None:
    ledger = broker_settings.model_copy(update={"virtual_capital_usd": Decimal(5000)})
    service = await make_service(ledger)
    await service.apply_startup_requests()
    await service.get_risk_status()
    adapter.deposit(Decimal("2000"))
    whole = await make_service()
    done = await whole.apply_startup_requests()
    assert any("basis" in line for line in done)
    status = await whole.get_risk_status()
    assert status.day_baseline_equity_usd == Decimal("12000")
    assert status.peak_equity_usd == Decimal("12000")
    assert not status.is_drawdown_halted
