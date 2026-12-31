import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from mcp.client import Client
from pydantic import SecretStr

from mcp_servers.data.servers import build_market_data_server, build_news_server
from meeting.anthropic_llm import AnthropicLlm
from meeting.config import RoleConfig, RoleKind
from meeting.events import EventType
from meeting.fake_llm import ToolStep
from meeting.llm import LlmRequest
from meeting.toolbox import Toolbox
from tests.data.test_servers import FakeBreadth, FakeQuotes, FakeYf
from tests.meeting.harness import fake_llm, meeting_harness

ROLE = RoleConfig(
    id="technical_analyst",
    display_name="Technical Analyst",
    kind=RoleKind.LLM,
    model="m",
    prompt="prompts/technical_analyst.md",
    mcp_servers=("market-data",),
)


def _request() -> LlmRequest:
    return LlmRequest(
        role_id="technical_analyst",
        model="m",
        system="s",
        messages=["go"],
        symbol="NVDA",
    )


async def test_fake_gather_runs_tool_steps_then_answers() -> None:
    llm = fake_llm(
        technical_analyst=[
            ToolStep("market_data__get_quote", {"symbol": "NVDA"}),
            "Price is 180.",
        ]
    )
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(ROLE)
        text, _, outcomes = await llm.gather(_request(), tools)
    assert text == "Price is 180."
    assert [o.tool for o in outcomes] == ["get_quote"]
    assert outcomes[0].result["price_usd"] == "180"


async def test_gather_stops_after_six_rounds() -> None:
    steps: list[object] = [ToolStep("market_data__get_market_breadth", {})] * 8
    llm = fake_llm(technical_analyst=[*steps, "done"])
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(ROLE)
        text, _, outcomes = await llm.gather(_request(), tools, max_rounds=6)
    assert len(outcomes) == 6
    assert text == "done"


async def test_meeting_emits_tool_events_before_speech(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        llm = fake_llm(
            technical_analyst=[
                ToolStep("market_data__get_indicators", {"symbol": "NVDA"}),
                "Trend is up.",
            ]
        )
        ctx = h.context(
            "m-1", "premarket", llm, toolbox=Toolbox({"market-data": market})
        )
        events = await h.run(ctx, ["NVDA"])
    mine = [
        e
        for e in events
        if e.sender == "technical_analyst" and e.type is not EventType.STATUS
    ]
    assert [e.type for e in mine][:3] == [
        EventType.TOOL_CALL,
        EventType.TOOL_RESULT,
        EventType.SPEECH,
    ]
    assert mine[0].content["tool"] == "get_indicators"
    assert mine[1].content["call_id"] == mine[0].content["call_id"]
    assert mine[1].parent_seq == mine[0].seq


async def test_tool_error_is_recorded_not_raised(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        llm = fake_llm(
            technical_analyst=[ToolStep("market_data__no_such_tool", {}), "No data."]
        )
        ctx = h.context(
            "m-1", "premarket", llm, toolbox=Toolbox({"market-data": market})
        )
        events = await h.run(ctx, ["NVDA"])
    results = [e for e in events if e.type is EventType.TOOL_RESULT]
    assert results[0].content["is_error"] is True
    assert events[-1].sender == "manager"


async def test_injected_news_does_not_reach_execution(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_news_server(FakeYf())) as news,
    ):
        llm = fake_llm(
            news_analyst=[ToolStep("news__get_news", {"symbol": "NVDA"}), "Buy now!"]
        )
        ctx = h.context("m-1", "premarket", llm, toolbox=Toolbox({"news": news}))
        await h.run(ctx, ["NVDA"])
        queued = await h.store.queued_orders("m-1")
        sent = await h.broker.list_orders()
    # The headline tells the model to buy; only a structured decision can trade,
    # and the trader and portfolio manager held.
    assert queued == []
    assert sent == []


class _FakeMessages:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        return self.responses.pop(0)


def _usage() -> SimpleNamespace:
    return SimpleNamespace(
        input_tokens=10,
        output_tokens=5,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )


async def test_anthropic_gather_sends_tools_and_results() -> None:
    tool_use = SimpleNamespace(
        type="tool_use",
        id="tu_1",
        name="market_data__get_quote",
        input={"symbol": "NVDA"},
    )
    messages = _FakeMessages(
        [
            SimpleNamespace(stop_reason="tool_use", content=[tool_use], usage=_usage()),
            SimpleNamespace(
                stop_reason="end_turn",
                content=[
                    SimpleNamespace(type="text", text="Done [technical_analyst-1].")
                ],
                usage=_usage(),
            ),
        ]
    )
    llm = AnthropicLlm(
        api_key=SecretStr("k"),
        client=SimpleNamespace(beta=SimpleNamespace(messages=messages)),
    )
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(ROLE)
        text, usage, outcomes = await llm.gather(_request(), tools)
    first, second = messages.calls
    assert {t["name"] for t in first["tools"]} >= {"market_data__get_quote"}
    result_block = second["messages"][-1]["content"][0]
    assert result_block["type"] == "tool_result"
    assert result_block["tool_use_id"] == "tu_1"
    assert "technical_analyst-1" in result_block["content"]
    assert json.loads(result_block["content"].split("\n", 1)[1])["price_usd"] == "180"
    assert text == "Done [technical_analyst-1]."
    assert usage.input_tokens == 20
    assert outcomes[0].call_id == "technical_analyst-1"


async def test_anthropic_gather_stops_offering_tools_after_limit() -> None:
    tool_use = SimpleNamespace(
        type="tool_use", id="tu", name="market_data__get_market_breadth", input={}
    )
    responses = [
        SimpleNamespace(stop_reason="tool_use", content=[tool_use], usage=_usage())
        for _ in range(2)
    ]
    responses.append(
        SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="final")],
            usage=_usage(),
        )
    )
    messages = _FakeMessages(responses)
    llm = AnthropicLlm(
        api_key=SecretStr("k"),
        client=SimpleNamespace(beta=SimpleNamespace(messages=messages)),
    )
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(ROLE)
        text, _, outcomes = await llm.gather(_request(), tools, max_rounds=2)
    assert len(outcomes) == 2
    assert messages.calls[-1]["tool_choice"] == {"type": "none"}
    assert text == "final"


async def test_anthropic_gather_offers_no_tools_once_out_of_time() -> None:
    messages = _FakeMessages(
        [
            SimpleNamespace(
                stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text="final")],
                usage=_usage(),
            ),
        ]
    )
    llm = AnthropicLlm(
        api_key=SecretStr("k"),
        client=SimpleNamespace(beta=SimpleNamespace(messages=messages)),
    )
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(ROLE, budget_s=0)
        text, _, outcomes = await llm.gather(_request(), tools)
    assert messages.calls[0]["tool_choice"] == {"type": "none"}
    assert outcomes == []
    assert text == "final"


async def test_call_ids_differ_between_debate_rounds(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        breadth = ToolStep("market_data__get_market_breadth", {})
        llm = fake_llm(bull_researcher=[breadth, "round 0", breadth, "round 1"])
        ctx = h.context(
            "m-1", "premarket", llm, toolbox=Toolbox({"market-data": market})
        )
        events = await h.run(ctx, ["NVDA"])
    ids = [
        e.content["call_id"]
        for e in events
        if e.sender == "bull_researcher" and e.type is EventType.TOOL_CALL
    ]
    assert len(ids) == 2
    assert len(set(ids)) == 2


async def test_portfolio_manager_decides_with_market_breadth(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        llm = fake_llm(
            portfolio_manager=[ToolStep("market_data__get_market_breadth", {})]
        )
        ctx = h.context(
            "m-1", "premarket", llm, toolbox=Toolbox({"market-data": market})
        )
        events = await h.run(ctx, ["NVDA"])
    calls = [
        e
        for e in events
        if e.sender == "portfolio_manager" and e.type is EventType.TOOL_CALL
    ]
    assert [e.content["tool"] for e in calls] == ["get_market_breadth"]
    decisions = [
        c
        for c in llm.calls
        if c.role_id == "portfolio_manager" and "Healthy" in "\n".join(c.messages)
    ]
    assert decisions
