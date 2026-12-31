"""One client for providers with an OpenAI-compatible API: OpenAI, Google
Gemini and DeepSeek, on the official ``openai`` SDK with each provider's base
URL and the user's own key.

Only features all three document are used: chat completions, function tools,
and ``json_object`` answers (DeepSeek has no json_schema mode). A structured
answer is validated with pydantic, retried once with the error, and never
guessed out of free text.
"""

import json
import re
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError

from meeting.llm import (
    MAX_OUTPUT_TOKENS,
    MAX_TOOL_ROUNDS,
    LlmFailedWithUsage,
    LlmRefusalError,
    LlmRequest,
    Usage,
)

if TYPE_CHECKING:
    from meeting.toolbox import RoleTools, ToolOutcome

_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def openai_tool(spec: dict[str, Any]) -> dict[str, Any]:
    """A RoleTools spec (name, description, input_schema) as an OpenAI function."""
    return {
        "type": "function",
        "function": {
            "name": spec["name"],
            "description": spec.get("description", ""),
            "parameters": spec.get("input_schema", {"type": "object"}),
        },
    }


def _usage(response: Any, model: str) -> Usage:
    usage = getattr(response, "usage", None)
    if usage is None:
        return Usage(model=model, input_tokens=0, output_tokens=0, cache_read_tokens=0)
    prompt = getattr(usage, "prompt_tokens", 0) or 0
    completion = getattr(usage, "completion_tokens", 0) or 0
    total = getattr(usage, "total_tokens", None)
    if isinstance(total, int):
        # Some providers leave hidden thinking tokens out of completion_tokens
        # but bill them; never count less than the total says.
        completion = max(completion, total - prompt)
    details = getattr(usage, "prompt_tokens_details", None)
    cached = (
        getattr(details, "cached_tokens", None)
        or getattr(usage, "prompt_cache_hit_tokens", None)
        or 0
    )
    return Usage(
        model=model,
        input_tokens=max(prompt - cached, 0),
        output_tokens=completion,
        cache_read_tokens=cached,
    )


def _add(a: Usage, b: Usage) -> Usage:
    return Usage(
        model=a.model,
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        cache_read_tokens=a.cache_read_tokens + b.cache_read_tokens,
        cache_write_tokens=a.cache_write_tokens + b.cache_write_tokens,
    )


def _assistant_turn(message: Any, uses: list[Any]) -> dict[str, Any]:
    """The assistant turn to send back, with the provider extras the next
    request needs: Gemini's per-call ``extra_content`` (thought signatures)
    and DeepSeek's ``reasoning_content``. Other SDK fields stay out, since a
    provider may refuse fields it does not know."""
    turn: dict[str, Any] = {
        "role": "assistant",
        "content": message.content,
        "tool_calls": [
            {
                "id": use.id,
                "type": "function",
                "function": {
                    "name": use.function.name,
                    "arguments": use.function.arguments,
                },
            }
            for use in uses
        ],
    }
    dump = getattr(message, "model_dump", None)
    dumped = dump(exclude_none=True) if callable(dump) else {}
    raw: dict[str, Any] = dumped if isinstance(dumped, dict) else {}
    if "reasoning_content" in raw:
        turn["reasoning_content"] = raw["reasoning_content"]
    for built, sent in zip(turn["tool_calls"], raw.get("tool_calls", []), strict=False):
        if isinstance(sent, dict) and "extra_content" in sent:
            built["extra_content"] = sent["extra_content"]
    return turn


def _arguments(raw: str | None) -> dict[str, Any] | None:
    """The tool arguments as an object, or None when the model sent anything
    else (bad JSON, a list, a number)."""
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _tool_reply(outcome: "ToolOutcome") -> str:
    """The id the role must cite, then the data; a failed call says so first."""
    text = f"call_id={outcome.call_id}\n" + json.dumps(outcome.result, sort_keys=True)
    return f"error: {text}" if outcome.is_error else text


class AnswerCutOffError(Exception):
    """The answer stopped at the output limit; half an answer is not used."""


def _whole(request: LlmRequest, response: Any) -> Any:
    """The response, unless it was cut off at MAX_OUTPUT_TOKENS."""
    if getattr(response.choices[0], "finish_reason", None) == "length":
        raise AnswerCutOffError(
            f"{request.role_id}'s answer was cut off at the output limit "
            f"({MAX_OUTPUT_TOKENS} tokens)"
        )
    return response


def _zero(model: str) -> Usage:
    return Usage(model=model, input_tokens=0, output_tokens=0, cache_read_tokens=0)


class OpenAiCompatibleLlm:
    def __init__(
        self, client: Any, max_tokens_field: str = "max_completion_tokens"
    ) -> None:
        """``client`` is an ``openai.AsyncOpenAI`` (or a test double with the
        same ``chat.completions.create``). ``max_tokens_field`` names the
        output limit as the provider documents it: OpenAI wants
        ``max_completion_tokens``, DeepSeek and Gemini ``max_tokens``."""
        self._client = client
        self._max_tokens_field = max_tokens_field

    @staticmethod
    def _messages(request: LlmRequest) -> list[dict[str, Any]]:
        return [
            {"role": "system", "content": request.system},
            {"role": "user", "content": "\n\n".join(request.messages)},
        ]

    async def _create(self, request: LlmRequest, **kwargs: Any) -> Any:
        response = await self._client.chat.completions.create(
            model=request.model,
            **{self._max_tokens_field: MAX_OUTPUT_TOKENS},
            **kwargs,
        )
        if not response.choices:
            raise LlmRefusalError(f"{request.role_id} got no answer (blocked prompt)")
        choice = response.choices[0]
        if getattr(choice.message, "refusal", None):
            raise LlmRefusalError(
                f"{request.role_id} refused ({choice.message.refusal})"
            )
        if getattr(choice, "finish_reason", None) == "content_filter":
            raise LlmRefusalError(f"{request.role_id} refused (content_filter)")
        return response

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        response = _whole(
            request, await self._create(request, messages=self._messages(request))
        )
        return response.choices[0].message.content or "", _usage(
            response, request.model
        )

    async def gather(
        self,
        request: LlmRequest,
        tools: "RoleTools",
        max_rounds: int = MAX_TOOL_ROUNDS,
    ) -> tuple[str, Usage, list["ToolOutcome"]]:
        """The manual tool loop; past ``max_rounds`` (or out of time) the last
        call goes without tools, so the role must answer in text."""
        specs = [openai_tool(spec) for spec in await tools.specs()]
        conversation = self._messages(request)
        outcomes: list[ToolOutcome] = []
        totals = _zero(request.model)
        rounds = 0
        while True:
            done = rounds >= max_rounds or tools.out_of_time
            call: dict[str, Any] = {"messages": conversation}
            if specs and not done:
                call["tools"] = specs
            response = _whole(request, await self._create(request, **call))
            totals = _add(totals, _usage(response, request.model))
            message = response.choices[0].message
            uses = list(getattr(message, "tool_calls", None) or [])
            if not uses or done:
                return message.content or "", totals, outcomes
            rounds += 1
            conversation.append(_assistant_turn(message, uses))
            for use in uses:
                arguments = _arguments(use.function.arguments)
                if arguments is None:
                    # Not run: the model hears why and may retry next round.
                    content = (
                        "error: invalid arguments, send one JSON object "
                        "matching the tool's parameters"
                    )
                else:
                    outcome = await tools.call(use.function.name, arguments)
                    outcomes.append(outcome)
                    content = _tool_reply(outcome)
                conversation.append(
                    {"role": "tool", "tool_call_id": use.id, "content": content}
                )

    async def structured[T: BaseModel](
        self, request: LlmRequest, schema: type[T]
    ) -> tuple[T, Usage]:
        instruction = (
            "Answer with one JSON object only, matching this JSON schema:\n"
            + json.dumps(schema.model_json_schema(), sort_keys=True)
        )
        conversation = self._messages(request)
        conversation[-1] = {
            "role": "user",
            "content": f"{conversation[-1]['content']}\n\n{instruction}",
        }
        totals = _zero(request.model)
        for attempt in range(2):
            response = await self._create(
                request,
                messages=conversation,
                response_format={"type": "json_object"},
            )
            totals = _add(totals, _usage(response, request.model))
            text = response.choices[0].message.content or ""
            fenced = _FENCE.match(text)
            try:
                return schema.model_validate_json(
                    fenced.group(1) if fenced else text
                ), totals
            except ValidationError as error:
                if attempt == 1:
                    raise LlmFailedWithUsage(
                        f"{request.role_id} returned no valid {schema.__name__}",
                        totals,
                    ) from error
                # An empty assistant turn is refused by some providers.
                conversation.append(
                    {"role": "assistant", "content": text or "(empty answer)"}
                )
                conversation.append(
                    {
                        "role": "user",
                        "content": "That answer did not match the schema: "
                        f"{error.errors(include_url=False)}. {instruction}",
                    }
                )
        raise AssertionError("unreachable")
