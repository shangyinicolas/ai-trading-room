import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from mcp.client import Client
from pydantic import SecretStr

from mcp_servers.data.servers import build_market_data_server
from meeting.anthropic_llm import AnthropicLlm
from meeting.config import StageConfig, StageKind
from meeting.llm import LlmRequest
from meeting.stages import MeetingState, run_debate, run_risk_debate
from meeting.toolbox import Toolbox
from tests.data.test_servers import FakeBreadth, FakeQuotes
from tests.meeting.harness import fake_llm, meeting_harness
from tests.meeting.test_tool_loop import ROLE

EPHEMERAL = {"type": "ephemeral"}


class _Messages:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        # Copy: the client mutates its conversation between rounds.
        self.calls.append({**kwargs, "messages": copy.deepcopy(kwargs["messages"])})
        return self.responses.pop(0)


def _usage() -> SimpleNamespace:
    return SimpleNamespace(
        input_tokens=10,
        output_tokens=5,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )


def _text(text: str) -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=text)],
        usage=_usage(),
    )


def _llm(messages: _Messages) -> AnthropicLlm:
    return AnthropicLlm(
        api_key=SecretStr("k"),
        client=SimpleNamespace(beta=SimpleNamespace(messages=messages)),
    )


def _request(messages: list[str], cache_block: int | None = None) -> LlmRequest:
    return LlmRequest(
        role_id=ROLE.id,
        model="claude-haiku-5-5",
        system="system",
        messages=messages,
        cache_block=cache_block,
    )


def _marks(call: dict[str, Any]) -> int:
    count = sum(1 for block in call["system"] if "cache_control" in block)
    for message in call["messages"]:
        content = message["content"]
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and "cache_control" in block:
                    count += 1
    return count


async def test_messages_go_out_as_separate_blocks_in_order() -> None:
    messages = _Messages([_text("ok")])
    await _llm(messages).speak(_request(["a", "b", "c"]))
    (call,) = messages.calls
    assert call["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "a"},
                {"type": "text", "text": "b"},
                {"type": "text", "text": "c"},
            ],
        }
    ]


async def test_cache_block_marks_exactly_that_block() -> None:
    messages = _Messages([_text("ok")])
    await _llm(messages).speak(_request(["a", "b", "time", "go"], cache_block=1))
    blocks = messages.calls[0]["messages"][0]["content"]
    assert [("cache_control" in block) for block in blocks] == [
        False,
        True,
        False,
        False,
    ]


async def test_no_cache_block_marks_nothing() -> None:
    messages = _Messages([_text("ok")])
    await _llm(messages).speak(_request(["only"]))
    assert "cache_control" not in messages.calls[0]["messages"][0]["content"][0]


async def test_gather_marks_only_the_newest_tool_round() -> None:
    def tool_round(n: int) -> SimpleNamespace:
        use = SimpleNamespace(
            type="tool_use",
            id=f"tu{n}",
            name="market_data__get_quote",
            input={"symbol": "NVDA"},
        )
        return SimpleNamespace(stop_reason="tool_use", content=[use], usage=_usage())

    messages = _Messages([tool_round(1), tool_round(2), _text("done")])
    async with Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market:
        tools = Toolbox({"market-data": market}).for_role(ROLE)
        await _llm(messages).gather(_request(["a", "b"], cache_block=0), tools)
    first, second, third = messages.calls
    assert _marks(first) == 2  # system and the message prefix
    round_one = second["messages"][-1]["content"]
    assert round_one[-1]["cache_control"] == EPHEMERAL
    old_round, new_round = third["messages"][2], third["messages"][-1]
    assert all("cache_control" not in block for block in old_round["content"])
    assert new_round["content"][-1]["cache_control"] == EPHEMERAL
    assert all(_marks(call) <= 4 for call in messages.calls)


def _state(notes: list[str]) -> MeetingState:
    return MeetingState(
        meeting_id="m-1",
        symbols=["NVDA"],
        symbol_index=0,
        work={"NVDA": {"reports": {"technical_analyst": "trend up"}}},
        notes=notes,
    )


async def test_debate_round_two_shares_round_one_prefix(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        ctx = h.context("m-1", "premarket", llm)
        stage = StageConfig(
            kind=StageKind.DEBATE, roles=("bull_researcher", "bear_researcher")
        )
        await run_debate(ctx, stage, _state(["watch the gap"]))
    bull = [call for call in llm.calls if call.role_id == "bull_researcher"]
    assert len(bull) == 2
    first, second = bull
    assert first.cache_block is not None
    assert second.cache_block is not None
    # The marked block is the last one before the time block, and round 2
    # repeats every block up to it, so round 2 reads round 1's cache entry.
    assert first.cache_block == len(first.messages) - 3
    marked = first.messages[: first.cache_block + 1]
    assert second.messages[: len(marked)] == marked
    prefix = first.messages[:-2]
    assert second.messages[: len(prefix)] == prefix
    assert "User note: watch the gap" in prefix
    assert first.messages[-1] == second.messages[-1] == "Make your argument."
    assert first.messages[-2].startswith(second.messages[-2][:10])  # time block


async def test_risk_debate_is_not_marked(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        ctx = h.context("m-1", "premarket", llm)
        stage = StageConfig(kind=StageKind.RISK_DEBATE, roles=("neutral_risk",))
        await run_risk_debate(ctx, stage, _state([]))
    assert llm.calls
    assert all(call.cache_block is None for call in llm.calls)
