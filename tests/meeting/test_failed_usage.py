"""A paid answer that cannot be used still counts toward the budget."""

from typing import Any

import pytest
from pydantic import BaseModel

from meeting.llm import BookFailedUsage, LlmFailedWithUsage, LlmRequest, Usage
from meeting.openai_llm import OpenAiCompatibleLlm
from tests.meeting.test_openai_llm import _client, _reply, _request


class Decision(BaseModel):
    rating: str


async def test_unparseable_answers_carry_their_usage() -> None:
    client, _ = _client(_reply("not json"), _reply('{"rating": 1}'))
    with pytest.raises(LlmFailedWithUsage) as caught:
        await OpenAiCompatibleLlm(client).structured(_request(), Decision)
    assert caught.value.usage.input_tokens > 0
    assert caught.value.usage.model == "gpt-x"


class _Failing:
    def __init__(self, usage: Usage) -> None:
        self.usage = usage

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        raise LlmFailedWithUsage("unusable", self.usage)

    async def structured(self, request: LlmRequest, schema: Any) -> Any:
        raise LlmFailedWithUsage("unusable", self.usage)

    async def gather(self, request: LlmRequest, tools: Any, max_rounds: int = 6) -> Any:
        raise LlmFailedWithUsage("unusable", self.usage)


async def test_failed_call_is_booked_then_raised() -> None:
    usage = Usage(
        model="gpt-x", input_tokens=100, output_tokens=20, cache_read_tokens=0
    )
    booked: list[tuple[str, Usage]] = []

    async def book(role_id: str, spent: Usage) -> None:
        booked.append((role_id, spent))

    llm = BookFailedUsage(_Failing(usage), book)
    with pytest.raises(LlmFailedWithUsage):
        await llm.structured(_request(), Decision)
    assert booked == [("trader", usage)]
