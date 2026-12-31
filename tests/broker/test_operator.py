"""Operator commands, applied by the broker at its next start."""

from decimal import Decimal
from pathlib import Path

import pytest

from core.settings import BrokerSettings
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.operator import OperatorError, request
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.store import TradingStore
from tests.broker.conftest import ServiceFactory
from tests.broker.test_service import order


def _stopped(port: int) -> bool:
    return False


def _running(port: int) -> bool:
    return True


async def test_command_refused_while_broker_running(
    broker_settings: BrokerSettings, db_path: Path
) -> None:
    with pytest.raises(OperatorError, match="stop the broker first"):
        await request(broker_settings, db_path, ["clear-drawdown"], is_running=_running)


async def test_cash_flow_refused_on_the_virtual_ledger(
    broker_settings: BrokerSettings, db_path: Path
) -> None:
    ledger = broker_settings.model_copy(
        update={"adapter": "moomoo", "virtual_capital_usd": Decimal(5000)}
    )
    with pytest.raises(OperatorError, match="virtual_capital_usd"):
        await request(ledger, db_path, ["cash-flow", "500"], is_running=_stopped)


async def test_cash_flow_accepted_on_the_whole_moomoo_account(
    broker_settings: BrokerSettings, db_path: Path
) -> None:
    whole = broker_settings.model_copy(update={"adapter": "moomoo"})
    answer = await request(whole, db_path, ["cash-flow", "500"], is_running=_stopped)
    assert "cash_flow recorded" in answer
    store = await TradingStore.open(db_path)
    try:
        assert await store.pending_operator_requests() == [
            (1, "cash_flow", Decimal(500))
        ]
    finally:
        await store.close()


async def test_bad_arguments_show_usage(
    broker_settings: BrokerSettings, db_path: Path
) -> None:
    with pytest.raises(OperatorError, match="usage"):
        await request(broker_settings, db_path, ["reset"], is_running=_stopped)
    with pytest.raises(OperatorError, match="not an amount"):
        await request(
            broker_settings, db_path, ["cash-flow", "lots"], is_running=_stopped
        )


async def _halted(make_service: ServiceFactory, adapter: FakeAdapter) -> BrokerService:
    service = await make_service()
    await service.place_order(order(decision_id="d-1", qty="11"))
    adapter.set_quote("NVDA", Decimal("89"))  # loses 1001 USD, over 10%
    assert (await service.get_risk_status()).is_drawdown_halted
    return service


async def test_clear_drawdown_applied_at_start(
    make_service: ServiceFactory,
    adapter: FakeAdapter,
    broker_settings: BrokerSettings,
    db_path: Path,
) -> None:
    await _halted(make_service, adapter)
    await request(broker_settings, db_path, ["clear-drawdown"], is_running=_stopped)
    restarted = await make_service()
    assert await restarted.apply_startup_requests() == ["drawdown halt cleared"]
    status = await restarted.get_risk_status()
    assert not status.is_drawdown_halted
    assert status.peak_equity_usd == Decimal("8999")
    assert await restarted.apply_startup_requests() == []


async def test_virtual_capital_change_is_a_cash_flow(
    make_service: ServiceFactory, broker_settings: BrokerSettings, db_path: Path
) -> None:
    capped = broker_settings.model_copy(update={"virtual_capital_usd": Decimal(5000)})
    first = await make_service(capped)
    await first.apply_startup_requests()
    before = await first.get_risk_status()
    raised = broker_settings.model_copy(update={"virtual_capital_usd": Decimal(6000)})
    second = await make_service(raised)
    assert await second.apply_startup_requests() == [
        "virtual capital changed by 1000 USD"
    ]
    store = await TradingStore.open(db_path)
    try:
        assert await store.last_virtual_capital() == Decimal(6000)
    finally:
        await store.close()
    after = await second.get_risk_status()
    assert after.peak_equity_usd == before.peak_equity_usd + 1000
    assert not after.is_daily_loss_halted
