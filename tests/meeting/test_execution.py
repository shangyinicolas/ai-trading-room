from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

import pytest
from mcp.client import Client

from core.calendar import TradingCalendar
from core.clock import FixedClock
from core.domain import Rating, Side
from core.settings import BrokerSettings, RiskSettings, UniverseSettings
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.server import build_readonly_server, build_trading_server
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.store import TradingStore
from meeting.broker_gateway import BrokerGatewayError, McpBrokerGateway, OrderOutcome
from meeting.decisions import TradeDecision
from meeting.execution import PreparedOrder, execute_decision, prepare_order
from tests.broker.conftest import NOW


def decision(
    rating: Rating, weight: str = "0.20", symbol: str = "NVDA"
) -> TradeDecision:
    return TradeDecision(
        symbol=symbol,
        rating=rating,
        target_weight_pct=weight,
        rationale="test",
        confidence="0.5",
    )


@pytest.fixture
async def service(
    tmp_path: Path,
    universe: UniverseSettings,
    risk: RiskSettings,
    broker_settings: BrokerSettings,
) -> AsyncIterator[BrokerService]:
    assert broker_settings.fake is not None
    clock = FixedClock(NOW)
    store = await TradingStore.open(tmp_path / "trading.db")
    yield BrokerService(
        adapter=FakeAdapter(broker_settings.fake, clock),
        store=store,
        calendar=TradingCalendar(),
        clock=clock,
        universe=universe,
        risk=risk,
        broker=broker_settings,
        stop_file=tmp_path / "STOP",
    )
    await store.close()


@asynccontextmanager
async def trading_gateway(service: BrokerService) -> AsyncIterator[McpBrokerGateway]:
    # The MCP client's cancel scope must open and close in one task, so it cannot
    # live in a pytest-asyncio fixture (setup and teardown run in different tasks).
    async with Client(build_trading_server(service)) as client:
        yield McpBrokerGateway(client)


async def _execute(
    gateway: McpBrokerGateway,
    made: TradeDecision,
    universe: UniverseSettings,
    risk: RiskSettings,
    decision_id: str = "d-1",
) -> OrderOutcome | None:
    return await execute_decision(
        gateway,
        made,
        decision_id,
        universe=universe,
        risk=risk,
        allow_fractional_shares=False,
    )


async def test_gateway_reads_account_and_quote(
    service: BrokerService,
) -> None:
    async with trading_gateway(service) as gateway:
        account = await gateway.get_account()
        assert account.cash_usd == Decimal("10000")
        assert account.effective_equity_usd == Decimal("10000")
        assert await gateway.get_quote("NVDA") == Decimal("180.00")
        assert await gateway.get_quote("ZZZZ") is None


async def test_buy_decision_places_sized_limit_order(
    service: BrokerService, universe: UniverseSettings, risk: RiskSettings
) -> None:
    async with trading_gateway(service) as gateway:
        outcome = await _execute(gateway, decision(Rating.BUY), universe, risk)
        assert outcome is not None
        assert outcome.status == "filled"
        (position,) = (await gateway.get_account()).positions
        assert (position.symbol, position.qty) == ("NVDA", Decimal("11"))


async def test_llm_weight_below_rating_target_wins(
    service: BrokerService, universe: UniverseSettings, risk: RiskSettings
) -> None:
    async with trading_gateway(service) as gateway:
        await _execute(gateway, decision(Rating.BUY, "0.05"), universe, risk)
        (position,) = (await gateway.get_account()).positions
        assert position.qty == Decimal("2")


async def test_llm_weight_above_rating_target_is_ignored(
    service: BrokerService,
    universe: UniverseSettings,
    risk: RiskSettings,
) -> None:
    async with trading_gateway(service) as gateway:
        account = await gateway.get_account()
        prepared = prepare_order(
            decision(Rating.OVERWEIGHT, "0.90"),
            account,
            Decimal("180"),
            universe=universe,
            risk=risk,
            allow_fractional_shares=False,
        )
        # Overweight is 60% of the 20% cap: 1200 USD, 6 shares at 180.
        assert prepared == PreparedOrder(
            symbol="NVDA",
            side=Side.BUY,
            qty=Decimal("6"),
            limit_price_usd=Decimal("180.00"),
            rating=Rating.OVERWEIGHT,
        )


async def test_hold_decision_places_nothing(
    service: BrokerService, universe: UniverseSettings, risk: RiskSettings
) -> None:
    async with trading_gateway(service) as gateway:
        assert await _execute(gateway, decision(Rating.HOLD), universe, risk) is None
        assert (await gateway.get_account()).positions == ()


async def test_sell_decision_closes_position(
    service: BrokerService, universe: UniverseSettings, risk: RiskSettings
) -> None:
    async with trading_gateway(service) as gateway:
        await _execute(gateway, decision(Rating.BUY), universe, risk)
        outcome = await _execute(
            gateway, decision(Rating.SELL, "0"), universe, risk, decision_id="d-2"
        )
        assert outcome is not None
        assert (await gateway.get_account()).positions == ()


async def test_risk_rejection_is_reported_not_raised(
    service: BrokerService,
    universe: UniverseSettings,
    risk: RiskSettings,
    tmp_path: Path,
) -> None:
    async with trading_gateway(service) as gateway:
        (tmp_path / "STOP").touch()
        outcome = await _execute(gateway, decision(Rating.BUY), universe, risk)
        assert outcome is not None
        assert outcome.status == "rejected"
        assert any("STOP" in reason for reason in outcome.reasons)


async def test_missing_quote_reports_rejection(
    service: BrokerService, universe: UniverseSettings, risk: RiskSettings
) -> None:
    async with trading_gateway(service) as gateway:
        outcome = await _execute(
            gateway, decision(Rating.BUY, symbol="MSFT"), universe, risk
        )
        assert outcome is not None
        assert outcome.status == "filled"
        no_quote = await _execute(
            gateway, decision(Rating.BUY, symbol="ZZZZ"), universe, risk, "d-2"
        )
        assert no_quote is not None
        assert no_quote.status == "rejected"


async def test_gateway_tool_error_raises_gateway_error(service: BrokerService) -> None:
    async with Client(build_readonly_server(service)) as client:
        readonly = McpBrokerGateway(client)
        with pytest.raises(BrokerGatewayError):
            await readonly.place_order(
                decision_id="d-1",
                symbol="NVDA",
                side=Side.BUY,
                qty=Decimal("1"),
                limit_price_usd=Decimal("180"),
                rating=Rating.BUY,
            )
