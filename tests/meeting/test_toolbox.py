from datetime import UTC, datetime

import pytest
from mcp.client import Client

from core.calendar import TradingCalendar
from core.clock import FixedClock
from core.settings import load_example_settings
from mcp_servers.data.servers import build_market_data_server, build_news_server
from meeting.config import (
    MeetingConfig,
    RoleConfig,
    RoleKind,
    RolesConfig,
    UnsafeMeetingConfigError,
    validate_meeting_safety,
)
from meeting.time_context import time_context
from meeting.toolbox import Toolbox
from tests.data.test_servers import FakeBreadth, FakeQuotes, FakeYf
from tests.meeting.harness import CONFIG_DIR


def _role(**overrides: object) -> RoleConfig:
    values: dict[str, object] = {
        "id": "portfolio_manager",
        "display_name": "PM",
        "kind": RoleKind.LLM,
        "model": "m",
        "prompt": "prompts/portfolio_manager.md",
        "mcp_servers": ("market-data", "news"),
        "tools": {"market-data": ("get_market_breadth",)},
    }
    values.update(overrides)
    return RoleConfig.model_validate(values)


async def test_role_gets_only_configured_servers_and_tools() -> None:
    async with (
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
        Client(build_news_server(FakeYf())) as news,
    ):
        tools = Toolbox({"market-data": market, "news": news}).for_role(_role())
        names = {spec["name"] for spec in await tools.specs()}
    assert names == {"market_data__get_market_breadth", "news__get_news"}


async def test_call_returns_outcome_with_id() -> None:
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(
            _role(mcp_servers=("market-data",), tools={})
        )
        first = await tools.call("market_data__get_quote", {"symbol": "NVDA"})
        second = await tools.call("market_data__get_market_breadth", {})
    assert first.call_id != second.call_id
    assert first.result["price_usd"] == "180"
    assert not first.is_error


async def test_disallowed_tool_is_refused() -> None:
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(
            _role(mcp_servers=("market-data",))
        )
        outcome = await tools.call("market_data__get_quote", {"symbol": "NVDA"})
    assert outcome.is_error
    assert "not allowed" in outcome.result["error"]


async def test_missing_server_gives_no_tools() -> None:
    tools = Toolbox({}).for_role(_role())
    assert await tools.specs() == []


def test_trading_tool_in_llm_role_allowlist_is_refused() -> None:
    roles = load_example_settings(RolesConfig, "roles", CONFIG_DIR)
    meetings = load_example_settings(MeetingConfig, "meeting", CONFIG_DIR)
    trader = roles.get("trader").model_copy(
        update={"tools": {"broker-readonly": ("place_order",)}}
    )
    patched = roles.model_copy(
        update={"roles": tuple(trader if r.id == "trader" else r for r in roles.roles)}
    )
    with pytest.raises(UnsafeMeetingConfigError, match="place_order"):
        validate_meeting_safety(meetings, patched)


def test_time_context_regular_session() -> None:
    clock = FixedClock(datetime(2026, 11, 18, 15, 30, tzinfo=UTC))  # 10:30 New York
    text = time_context(clock, TradingCalendar())
    assert "2026-11-18" in text
    assert "regular session" in text
    assert "10:30 New York (15:30 UTC)" in text


def test_time_context_weekend_is_closed() -> None:
    clock = FixedClock(datetime(2026, 11, 21, 15, 30, tzinfo=UTC))  # Saturday
    assert "market closed" in time_context(clock, TradingCalendar())


def test_time_context_pre_market() -> None:
    clock = FixedClock(datetime(2026, 11, 18, 13, 0, tzinfo=UTC))  # 08:00 New York
    assert "pre-market" in time_context(clock, TradingCalendar())


async def test_calls_after_the_budget_are_refused_and_all_calls_are_kept() -> None:
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(
            _role(mcp_servers=("market-data",), tools={}), budget_s=0
        )
        outcome = await tools.call("market_data__get_quote", {"symbol": "NVDA"})
    assert tools.out_of_time
    assert outcome.is_error
    assert "out of time" in outcome.result["error"]
    assert tools.outcomes == [outcome]
