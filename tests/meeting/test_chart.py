"""Daily K-line data recorded in the meeting for the page to display."""

from decimal import Decimal
from pathlib import Path

import pytest
from mcp.client import Client

from mcp_servers.data.servers import build_market_data_server
from meeting.events import EventType
from meeting.toolbox import Toolbox
from tests.data.test_servers import FakeBreadth, FakeQuotes
from tests.meeting.harness import BEFORE_OPEN, buy, fake_llm, meeting_harness, of_type


async def test_analysts_stage_records_the_daily_chart(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        ctx = h.context(
            "m-1", "premarket", fake_llm(), toolbox=Toolbox({"market-data": market})
        )
        events = await h.run(ctx, ["NVDA"])
    (chart,) = of_type(events, EventType.CHART)
    content = chart.content
    assert chart.symbol == "NVDA"
    assert chart.sender == "system"
    assert len(content["bars"]) >= 50
    first = content["bars"][0]
    assert set(first) == {"day", "open", "high", "low", "close", "volume"}
    assert len(content["sma20"]) == len(content["bars"]) - 19
    assert len(content["sma50"]) == len(content["bars"]) - 49
    assert Decimal(content["atr_usd"]) > 0
    # The chart comes before the analysts speak about the symbol.
    analysts = [
        e.seq
        for e in events
        if e.sender == "technical_analyst" and e.type is not EventType.STATUS
    ]
    assert chart.seq < min(analysts)


async def test_no_market_data_no_chart(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        events = await h.run(h.context("m-1", "premarket", fake_llm()), ["NVDA"])
    assert of_type(events, EventType.CHART) == []


async def test_buy_order_carries_guide_stop_and_take_profit(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        ctx = h.context(
            "m-1", "premarket", llm, toolbox=Toolbox({"market-data": market})
        )
        events = await h.run(ctx, ["NVDA"])
    (chart,) = of_type(events, EventType.CHART)
    order = of_type(events, EventType.ORDER_STATUS)[0].content
    atr = Decimal(chart.content["atr_usd"])
    limit = Decimal(order["limit_price_usd"])
    assert (
        Decimal(order["guide_stop_usd"]) == limit - h.risk.stop_loss_atr_multiple * atr
    )
    assert Decimal(order["guide_take_profit_usd"]) == (
        limit + h.risk.take_profit_atr_multiple * atr
    )


async def test_guide_prices_follow_the_entry_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def plan(ctx: object, symbol: str) -> tuple[Decimal, Decimal]:
        return Decimal("1"), Decimal("100000")

    monkeypatch.setattr("meeting.stages._plan_levels", plan)
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        ctx = h.context(
            "m-1", "premarket", llm, toolbox=Toolbox({"market-data": market})
        )
        events = await h.run(ctx, ["NVDA"])
    order = of_type(events, EventType.ORDER_STATUS)[0].content
    assert order["guide_stop_usd"] == "1"
    assert order["guide_take_profit_usd"] == "100000"
