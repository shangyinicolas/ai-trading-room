"""The client shared by OpenAI, Gemini and DeepSeek, against a recording fake
of the OpenAI SDK; no real API is called."""

import json
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic import BaseModel

from meeting.llm import LlmRefusalError, LlmRequest
from meeting.openai_llm import AnswerCutOffError, OpenAiCompatibleLlm, openai_tool
from meeting.toolbox import RoleTools, ToolOutcome


def _usage(prompt: int = 100, completion: int = 20, **extra: Any) -> SimpleNamespace:
    return SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, **extra)


def _reply(
    content: str | None = "hello",
    *,
    tool_calls: list[tuple[str, str, dict[str, Any]]] | None = None,
    refusal: str | None = None,
    usage: Any = None,
) -> SimpleNamespace:
    calls = [
        SimpleNamespace(
            id=call_id,
            type="function",
            function=SimpleNamespace(name=name, arguments=json.dumps(args)),
        )
        for call_id, name, args in tool_calls or []
    ]
    message = SimpleNamespace(
        content=content, tool_calls=calls or None, refusal=refusal
    )
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=message, finish_reason="tool_calls" if calls else "stop"
            )
        ],
        usage=usage if usage is not None else _usage(),
    )


class _Completions:
    def __init__(self, replies: list[SimpleNamespace]) -> None:
        self.replies = replies
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        return self.replies.pop(0)


def _client(*replies: SimpleNamespace) -> tuple[Any, _Completions]:
    completions = _Completions(list(replies))
    return SimpleNamespace(chat=SimpleNamespace(completions=completions)), completions


def _request() -> LlmRequest:
    return LlmRequest(
        role_id="trader", model="gpt-x", system="be brief", messages=["a", "b"]
    )


class _Tools:
    def __init__(self) -> None:
        self.out_of_time = False
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def specs(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "get_quote",
                "description": "quote",
                "input_schema": {"type": "object", "properties": {}},
            }
        ]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        self.calls.append((name, arguments))
        return ToolOutcome(
            call_id=f"c-{len(self.calls)}",
            server="market-data",
            tool=name,
            arguments=arguments,
            result={"price": "100"},
            is_error=False,
        )


async def test_speak_sends_system_and_one_user_message() -> None:
    client, completions = _client(_reply("hi there"))
    text, usage = await OpenAiCompatibleLlm(client).speak(_request())
    assert text == "hi there"
    sent = completions.calls[0]
    assert sent["model"] == "gpt-x"
    assert sent["messages"] == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "a\n\nb"},
    ]
    assert (usage.model, usage.input_tokens, usage.output_tokens) == ("gpt-x", 100, 20)
    assert usage.cache_read_tokens == 0


async def test_cached_tokens_from_openai_and_deepseek_fields() -> None:
    openai_usage = _usage(
        100, 5, prompt_tokens_details=SimpleNamespace(cached_tokens=60)
    )
    client, _ = _client(_reply(usage=openai_usage))
    _, usage = await OpenAiCompatibleLlm(client).speak(_request())
    assert (usage.input_tokens, usage.cache_read_tokens) == (40, 60)
    deepseek_usage = _usage(100, 5, prompt_cache_hit_tokens=30)
    client, _ = _client(_reply(usage=deepseek_usage))
    _, usage = await OpenAiCompatibleLlm(client).speak(_request())
    assert (usage.input_tokens, usage.cache_read_tokens) == (70, 30)


async def test_missing_usage_counts_as_zero() -> None:
    reply = _reply()
    reply.usage = None
    client, _ = _client(reply)
    _, usage = await OpenAiCompatibleLlm(client).speak(_request())
    assert (usage.input_tokens, usage.output_tokens) == (0, 0)


async def test_refusal_raises() -> None:
    client, _ = _client(_reply(None, refusal="no"))
    with pytest.raises(LlmRefusalError, match="trader"):
        await OpenAiCompatibleLlm(client).speak(_request())


def test_tool_spec_converts_to_function_format() -> None:
    spec = {"name": "n", "description": "d", "input_schema": {"type": "object"}}
    assert openai_tool(spec) == {
        "type": "function",
        "function": {"name": "n", "description": "d", "parameters": {"type": "object"}},
    }


async def test_gather_runs_tools_and_feeds_results_back() -> None:
    client, completions = _client(
        _reply(None, tool_calls=[("t1", "get_quote", {"symbol": "NVDA"})]),
        _reply("NVDA looks fine [c-1]"),
    )
    tools = _Tools()
    text, usage, outcomes = await OpenAiCompatibleLlm(client).gather(
        _request(),
        cast(RoleTools, tools),
    )
    assert text == "NVDA looks fine [c-1]"
    assert tools.calls == [("get_quote", {"symbol": "NVDA"})]
    assert [o.call_id for o in outcomes] == ["c-1"]
    assert usage.input_tokens == 200
    second = completions.calls[1]["messages"]
    assert second[-2]["role"] == "assistant"
    assert second[-2]["tool_calls"][0]["id"] == "t1"
    assert second[-1]["role"] == "tool"
    assert second[-1]["tool_call_id"] == "t1"
    assert second[-1]["content"].startswith("call_id=c-1\n")
    assert completions.calls[0]["tools"][0]["function"]["name"] == "get_quote"


async def test_gather_stops_at_max_rounds_with_a_call_without_tools() -> None:
    looping = [_reply(None, tool_calls=[(f"t{i}", "get_quote", {})]) for i in range(2)]
    client, completions = _client(*looping, _reply("done"))
    tools = _Tools()
    text, _, outcomes = await OpenAiCompatibleLlm(client).gather(
        _request(),
        cast(RoleTools, tools),
        max_rounds=2,
    )
    assert text == "done"
    assert len(outcomes) == 2
    assert "tools" in completions.calls[1]
    assert "tools" not in completions.calls[2]


class Decision(BaseModel):
    rating: str
    weight: float


async def test_structured_validates_json() -> None:
    client, completions = _client(_reply('{"rating": "buy", "weight": 0.1}'))
    decision, _ = await OpenAiCompatibleLlm(client).structured(_request(), Decision)
    assert decision == Decision(rating="buy", weight=0.1)
    sent = completions.calls[0]
    assert sent["response_format"] == {"type": "json_object"}
    assert "rating" in sent["messages"][-1]["content"]
    assert "json" in sent["messages"][-1]["content"].lower()


async def test_structured_accepts_code_fences() -> None:
    fenced = '```json\n{"rating": "hold", "weight": 0}\n```'
    client, _ = _client(_reply(fenced))
    decision, _ = await OpenAiCompatibleLlm(client).structured(_request(), Decision)
    assert decision.rating == "hold"


async def test_structured_retries_once_with_the_error() -> None:
    client, completions = _client(
        _reply('{"rating": "buy"}'), _reply('{"rating": "buy", "weight": 0.2}')
    )
    decision, usage = await OpenAiCompatibleLlm(client).structured(_request(), Decision)
    assert decision.weight == 0.2
    retry = completions.calls[1]["messages"]
    assert "weight" in retry[-1]["content"]
    assert usage.input_tokens == 200


async def test_structured_gives_up_after_two_bad_answers() -> None:
    client, _ = _client(_reply("not json"), _reply('{"rating": 1}'))
    with pytest.raises(ValueError, match="Decision"):
        await OpenAiCompatibleLlm(client).structured(_request(), Decision)


class _SdkMessage:
    """Like the SDK's message model: extra provider fields survive model_dump."""

    def __init__(self) -> None:
        self.content = None
        self.refusal = None
        self.tool_calls = [
            SimpleNamespace(
                id="t1",
                type="function",
                function=SimpleNamespace(name="get_quote", arguments="{}"),
            )
        ]

    def model_dump(self, **_: Any) -> dict[str, Any]:
        return {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "t1",
                    "type": "function",
                    "function": {"name": "get_quote", "arguments": "{}"},
                    "extra_content": {"google": {"thought_signature": "sig"}},
                }
            ],
        }


async def test_gather_echoes_provider_fields_of_the_assistant_turn() -> None:
    first = SimpleNamespace(
        choices=[SimpleNamespace(message=_SdkMessage(), finish_reason="tool_calls")],
        usage=_usage(),
    )
    client, completions = _client(first, _reply("done"))
    await OpenAiCompatibleLlm(client).gather(_request(), cast(RoleTools, _Tools()))
    echoed = completions.calls[1]["messages"][-2]
    assert (
        echoed["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "sig"
    )


async def test_hidden_thinking_tokens_are_counted_as_output() -> None:
    usage = _usage(100, 20, total_tokens=180)
    client, _ = _client(_reply(usage=usage))
    _, counted = await OpenAiCompatibleLlm(client).speak(_request())
    assert counted.output_tokens == 80


async def test_content_filter_and_no_choices_are_refusals() -> None:
    blocked = _reply(None)
    blocked.choices[0].finish_reason = "content_filter"
    client, _ = _client(blocked)
    with pytest.raises(LlmRefusalError, match="content_filter"):
        await OpenAiCompatibleLlm(client).speak(_request())
    empty = SimpleNamespace(choices=[], usage=_usage())
    client, _ = _client(empty)
    with pytest.raises(LlmRefusalError, match="no answer"):
        await OpenAiCompatibleLlm(client).speak(_request())


async def test_structured_retry_after_an_empty_answer_sends_no_empty_turn() -> None:
    client, completions = _client(
        _reply(""), _reply('{"rating": "buy", "weight": 0.2}')
    )
    await OpenAiCompatibleLlm(client).structured(_request(), Decision)
    retry = completions.calls[1]["messages"]
    assistant = [m for m in retry if m["role"] == "assistant"]
    assert all(m["content"] for m in assistant)


async def test_bad_tool_arguments_are_refused_back_to_the_model() -> None:
    bad_json = SimpleNamespace(
        id="t1",
        type="function",
        function=SimpleNamespace(name="get_quote", arguments="{nope"),
    )
    not_object = SimpleNamespace(
        id="t2",
        type="function",
        function=SimpleNamespace(name="get_quote", arguments="[1]"),
    )
    first = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=None, tool_calls=[bad_json, not_object], refusal=None
                ),
                finish_reason="tool_calls",
            )
        ],
        usage=_usage(),
    )
    client, completions = _client(first, _reply("fine"))
    tools = _Tools()
    text, _, outcomes = await OpenAiCompatibleLlm(client).gather(
        _request(), cast(RoleTools, tools)
    )
    assert text == "fine"
    assert tools.calls == []
    assert outcomes == []
    replies = [m for m in completions.calls[1]["messages"] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in replies] == ["t1", "t2"]
    assert all("invalid arguments" in m["content"] for m in replies)


async def test_every_call_sets_a_max_output_length() -> None:
    from meeting.llm import MAX_OUTPUT_TOKENS

    client, completions = _client(
        _reply("hi"),
        _reply('{"rating": "buy", "weight": 0.1}'),
        _reply("done"),
    )
    llm = OpenAiCompatibleLlm(client)
    await llm.speak(_request())
    await llm.structured(_request(), Decision)
    await llm.gather(_request(), cast(RoleTools, _Tools()))
    assert [c["max_completion_tokens"] for c in completions.calls] == [
        MAX_OUTPUT_TOKENS
    ] * 3


class _FailingTools(_Tools):
    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        outcome = await super().call(name, arguments)
        return ToolOutcome(
            call_id=outcome.call_id,
            server=outcome.server,
            tool=name,
            arguments=arguments,
            result={"error": "timeout"},
            is_error=True,
        )


async def test_a_failed_tool_is_marked_as_an_error_to_the_model() -> None:
    client, completions = _client(
        _reply(None, tool_calls=[("t1", "get_quote", {})]), _reply("ok")
    )
    await OpenAiCompatibleLlm(client).gather(
        _request(), cast(RoleTools, _FailingTools())
    )
    tool_message = completions.calls[1]["messages"][-1]
    assert tool_message["content"].startswith("error: ")
    assert "call_id=c-1" in tool_message["content"]


async def test_an_answer_cut_off_at_the_limit_is_not_used() -> None:
    cut = _reply("half an ans")
    cut.choices[0].finish_reason = "length"
    client, _ = _client(cut)
    with pytest.raises(AnswerCutOffError, match="output limit"):
        await OpenAiCompatibleLlm(client).speak(_request())
    cut = _reply("half")
    cut.choices[0].finish_reason = "length"
    client, _ = _client(cut)
    with pytest.raises(AnswerCutOffError):
        await OpenAiCompatibleLlm(client).gather(_request(), cast(RoleTools, _Tools()))


async def test_a_cut_off_structured_answer_is_retried() -> None:
    cut = _reply('{"rating": "bu')
    cut.choices[0].finish_reason = "length"
    client, _ = _client(cut, _reply('{"rating": "buy", "weight": 0.1}'))
    decision, _ = await OpenAiCompatibleLlm(client).structured(_request(), Decision)
    assert decision.rating == "buy"
