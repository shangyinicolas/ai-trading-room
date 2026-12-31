import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from mcp.client import Client

from core.calendar import TradingCalendar
from core.clock import FixedClock
from core.settings import (
    BrokerSettings,
    ConfigMissingError,
    RiskSettings,
    UniverseSettings,
)
from mcp_servers.broker.__main__ import main
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.server import build_readonly_server, build_trading_server
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.store import TradingStore
from tests.broker.conftest import NOW
from tests.conftest import CONFIG_DIR

TRADING_TOOLS = {"place_order", "cancel_order"}
READ_TOOLS = {
    "get_account",
    "get_positions",
    "get_quote",
    "get_orders",
    "get_fills",
    "get_risk_status",
}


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


async def _call(client: Client, tool: str, **arguments: Any) -> dict[str, Any]:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    assert result.structured_content is not None
    return result.structured_content


async def test_readonly_server_has_no_trading_tools(service: BrokerService) -> None:
    async with Client(build_readonly_server(service)) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
    assert names == READ_TOOLS


async def test_trading_server_has_read_and_trading_tools(
    service: BrokerService,
) -> None:
    async with Client(build_trading_server(service)) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
    assert names == READ_TOOLS | TRADING_TOOLS


async def test_trading_server_place_order_round_trip(service: BrokerService) -> None:
    async with Client(build_trading_server(service)) as client:
        placed = await _call(
            client,
            "place_order",
            decision_id="decision-1",
            symbol="NVDA",
            side="buy",
            qty="2",
            limit_price_usd="180",
            rating="buy",
        )
        assert placed["status"] == "filled"
        assert placed["rejections"] == []
        positions = await _call(client, "get_positions")
        orders = await _call(client, "get_orders", status="filled")
    assert [(p["symbol"], p["qty"]) for p in positions["positions"]] == [("NVDA", "2")]
    assert [o["order_id"] for o in orders["orders"]] == [placed["order_id"]]


async def test_get_fills_lists_each_fill_with_its_order(
    service: BrokerService,
) -> None:
    async with Client(build_trading_server(service)) as client:
        placed = await _call(
            client,
            "place_order",
            decision_id="decision-1",
            symbol="NVDA",
            side="buy",
            qty="2",
            limit_price_usd="180",
            rating="buy",
        )
    async with Client(build_readonly_server(service)) as client:
        fills = (await _call(client, "get_fills"))["fills"]
    assert [(f["order_id"], f["symbol"], f["side"], f["qty"]) for f in fills] == [
        (placed["order_id"], "NVDA", "buy", "2")
    ]
    assert fills[0]["price_usd"]
    assert fills[0]["filled_at"]


async def test_place_order_rejection_lists_reasons(service: BrokerService) -> None:
    async with Client(build_trading_server(service)) as client:
        placed = await _call(
            client,
            "place_order",
            decision_id="decision-1",
            symbol="NVDA",
            side="buy",
            qty="100",
            limit_price_usd="180",
            rating="buy",
        )
    assert placed["status"] == "rejected"
    assert {r["code"] for r in placed["rejections"]} == {
        "position_cap",
        "cash_floor",
    }


async def test_place_order_with_nan_qty_returns_invalid_order(
    service: BrokerService,
) -> None:
    async with Client(build_trading_server(service)) as client:
        placed = await _call(
            client,
            "place_order",
            decision_id="decision-1",
            symbol="NVDA",
            side="buy",
            qty="NaN",
            limit_price_usd="180",
            rating="buy",
        )
        still_alive = await _call(client, "get_risk_status")
    assert placed["order_id"] is None
    assert [r["code"] for r in placed["rejections"]] == ["invalid_order"]
    assert still_alive["opening_orders_today"] == 0


async def test_place_order_with_numeric_qty_is_a_tool_error(
    service: BrokerService,
) -> None:
    async with Client(build_trading_server(service)) as client:
        result = await client.call_tool(
            "place_order",
            {
                "decision_id": "decision-1",
                "symbol": "NVDA",
                "side": "buy",
                "qty": 1.5,
                "limit_price_usd": "180",
                "rating": "buy",
            },
        )
        assert result.is_error
        assert (await _call(client, "get_orders"))["orders"] == []


async def test_decimal_fields_serialized_as_strings(service: BrokerService) -> None:
    async with Client(build_readonly_server(service)) as client:
        account = await _call(client, "get_account")
        quote = await _call(client, "get_quote", symbol="nvda")
    assert account["cash_usd"] == "10000"
    assert account["equity_usd"] == "10000"
    assert quote["price_usd"] == "180.00"
    assert quote["symbol"] == "NVDA"


async def test_get_quote_unknown_symbol_returns_null_price(
    service: BrokerService,
) -> None:
    async with Client(build_readonly_server(service)) as client:
        quote = await _call(client, "get_quote", symbol="ZZZZ")
    assert quote["price_usd"] is None


async def test_cancel_order_round_trip(service: BrokerService) -> None:
    async with Client(build_trading_server(service)) as client:
        placed = await _call(
            client,
            "place_order",
            decision_id="decision-1",
            symbol="NVDA",
            side="buy",
            qty="2",
            limit_price_usd="179",
            rating="buy",
        )
        cancelled = await _call(client, "cancel_order", order_id=placed["order_id"])
    assert cancelled["status"] == "cancelled"


async def test_main_fails_with_clear_message_when_local_config_missing(
    tmp_path: Path,
) -> None:
    for name in ("risk", "universe", "broker"):
        shutil.copy(CONFIG_DIR / f"{name}.example.yaml", tmp_path)
    with pytest.raises(ConfigMissingError, match=r"config/local/"):
        await main(tmp_path)
