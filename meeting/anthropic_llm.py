"""The real LLM client, on the official Anthropic SDK.

Only the user's personal key is used. Every request caches the role's
system prompt, which is identical on every call of that role. Sonnet and Opus
requests opt into server-side refusal fallbacks; Haiku has none, so a Haiku
refusal surfaces as LlmRefusalError and the meeting treats the role as absent
or the decision as Hold.
"""

import json
from typing import TYPE_CHECKING, Any

from anthropic import AsyncAnthropic
from pydantic import BaseModel, SecretStr

from meeting.llm import (
    MAX_OUTPUT_TOKENS,
    MAX_TOOL_ROUNDS,
    LlmFailedWithUsage,
    LlmRefusalError,
    LlmRequest,
    Usage,
)

__all__ = ["AnthropicLlm", "LlmRefusalError"]

if TYPE_CHECKING:
    from meeting.toolbox import RoleTools, ToolOutcome

_EPHEMERAL = {"type": "ephemeral"}
SDK_TIMEOUT_S = 120.0
SDK_MAX_RETRIES = 1
"""Long enough for a slow but healthy answer; a provider that never answers is
cut off by the stage timeout first, and the breaker counts that long wait."""
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FALLBACK_MODELS = frozenset(
    {"claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-2"}
)


class AnthropicLlm:
    def __init__(self, api_key: SecretStr | None, client: Any = None) -> None:
        if api_key is None:
            raise ValueError("set ANTHROPIC_API_KEY in .env to use the real LLM")
        self._client: Any = client or AsyncAnthropic(
            api_key=api_key.get_secret_value(),
            timeout=SDK_TIMEOUT_S,
            max_retries=SDK_MAX_RETRIES,
        )

    def _params(self, request: LlmRequest) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": request.model,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "system": [
                {
                    "type": "text",
                    "text": request.system,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [{"role": "user", "content": _blocks(request)}],
        }
        if request.model in _FALLBACK_MODELS:
            params["betas"] = [_FALLBACK_BETA]
            params["fallbacks"] = "default"
        return params

    @staticmethod
    def _check(response: Any, request: LlmRequest) -> None:
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None)
            raise LlmRefusalError(f"{request.role_id} refused ({category})")

    @staticmethod
    def _usage(response: Any, model: str) -> Usage:
        usage = response.usage
        return Usage(
            model=model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            cache_write_tokens=usage.cache_creation_input_tokens or 0,
        )

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        response = await self._client.beta.messages.create(**self._params(request))
        self._check(response, request)
        text = "".join(block.text for block in response.content if block.type == "text")
        return text, self._usage(response, request.model)

    async def gather(
        self,
        request: LlmRequest,
        tools: "RoleTools",
        max_rounds: int = MAX_TOOL_ROUNDS,
    ) -> tuple[str, Usage, list["ToolOutcome"]]:
        """The manual tool loop: run every tool_use, return all results in one
        user message, and after ``max_rounds`` forbid further tool calls."""
        params = self._params(request)
        specs = await tools.specs()
        conversation: list[dict[str, Any]] = list(params["messages"])
        outcomes: list[ToolOutcome] = []
        totals = Usage(
            model=request.model, input_tokens=0, output_tokens=0, cache_read_tokens=0
        )
        rounds = 0
        while True:
            _mark_newest_round(conversation)
            call: dict[str, Any] = {**params, "messages": conversation}
            if specs:
                call["tools"] = specs
                if rounds >= max_rounds or tools.out_of_time:
                    call["tool_choice"] = {"type": "none"}
            response = await self._client.beta.messages.create(**call)
            self._check(response, request)
            totals = _add(totals, self._usage(response, request.model))
            uses = [b for b in response.content if b.type == "tool_use"]
            done = rounds >= max_rounds or tools.out_of_time
            if response.stop_reason != "tool_use" or not uses or done:
                text = "".join(b.text for b in response.content if b.type == "text")
                return text, totals, outcomes
            rounds += 1
            results: list[dict[str, Any]] = []
            for use in uses:
                outcome = await tools.call(use.name, dict(use.input))
                outcomes.append(outcome)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": use.id,
                        # The id the role must cite, then the data itself.
                        "content": f"call_id={outcome.call_id}\n"
                        + json.dumps(outcome.result, sort_keys=True),
                        "is_error": outcome.is_error,
                    }
                )
            conversation.append({"role": "assistant", "content": response.content})
            conversation.append({"role": "user", "content": results})

    async def structured[T: BaseModel](
        self, request: LlmRequest, schema: type[T]
    ) -> tuple[T, Usage]:
        response = await self._client.beta.messages.parse(
            **self._params(request), output_format=schema
        )
        self._check(response, request)
        parsed = response.parsed_output
        if not isinstance(parsed, schema):
            raise LlmFailedWithUsage(
                f"{request.role_id} returned no valid {schema.__name__}",
                self._usage(response, request.model),
            )
        return parsed, self._usage(response, request.model)


def _blocks(request: LlmRequest) -> list[dict[str, Any]]:
    """One text block per context entry; ``cache_block`` marks the last block the
    role's next call repeats, so that call reads it from the cache."""
    blocks: list[dict[str, Any]] = [
        {"type": "text", "text": text} for text in request.messages
    ]
    index = request.cache_block
    if index is not None and 0 <= index < len(blocks):
        blocks[index]["cache_control"] = _EPHEMERAL
    return blocks


def _mark_newest_round(conversation: list[dict[str, Any]]) -> None:
    """Cache the conversation up to the newest tool results; older rounds lose
    their mark so a request never carries more than three (system, prefix,
    newest round)."""
    rounds = [
        message
        for message in conversation[1:]
        if message["role"] == "user" and isinstance(message["content"], list)
    ]
    for message in rounds:
        for block in message["content"]:
            block.pop("cache_control", None)
    if rounds:
        rounds[-1]["content"][-1]["cache_control"] = _EPHEMERAL


def _add(a: Usage, b: Usage) -> Usage:
    return Usage(
        model=a.model,
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        cache_read_tokens=a.cache_read_tokens + b.cache_read_tokens,
        cache_write_tokens=a.cache_write_tokens + b.cache_write_tokens,
    )
