"""The only interface meeting code uses to talk to a language model."""

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel

if TYPE_CHECKING:
    from meeting.toolbox import RoleTools, ToolOutcome

MAX_TOOL_ROUNDS = 6
MAX_OUTPUT_TOKENS = 16000
"""The longest answer any provider may write in one call."""


class LlmRefusalError(Exception):
    """The model declined to answer; the meeting treats the role as absent or
    the decision as Hold."""


class Usage(BaseModel):
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int = 0
    """Tokens written to the prompt cache (Anthropic charges more for these)."""


class LlmRequest(BaseModel):
    role_id: str
    model: str
    system: str
    messages: list[str]
    """Context blocks in order: briefing, earlier reports, the question."""
    symbol: str | None = None
    cache_block: int | None = None
    """Index of the last message block to cache: the same role will ask again
    with every block up to it unchanged (blocks after it may differ)."""


class LlmClient(Protocol):
    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        """Free-text answer from the role."""
        ...

    async def structured[T: BaseModel](
        self, request: LlmRequest, schema: type[T]
    ) -> tuple[T, Usage]:
        """Answer validated against ``schema``; never parsed out of free text."""
        ...

    async def gather(
        self, request: LlmRequest, tools: "RoleTools", max_rounds: int = MAX_TOOL_ROUNDS
    ) -> tuple[str, Usage, list["ToolOutcome"]]:
        """Let the role call its tools, then answer in text.

        After ``max_rounds`` rounds of tool calls no more are run and the role
        must answer with what it has.
        """
        ...


class LlmFailedWithUsage(ValueError):
    """The provider answered, and charged for it, but the answer could not be
    used. Carries the usage so it still counts toward the budget."""

    def __init__(self, message: str, usage: Usage) -> None:
        super().__init__(message)
        self.usage = usage


class BookFailedUsage:
    """Wraps a client so a paid but unusable answer is booked before the error
    reaches the caller; every stage keeps its own error handling."""

    def __init__(
        self, inner: LlmClient, book: Callable[[str, Usage], Awaitable[None]]
    ) -> None:
        self._inner = inner
        self._book = book

    async def _booked[R](self, request: LlmRequest, call: Awaitable[R]) -> R:
        try:
            return await call
        except LlmFailedWithUsage as error:
            await self._book(request.role_id, error.usage)
            raise

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        return await self._booked(request, self._inner.speak(request))

    async def structured[T: BaseModel](
        self, request: LlmRequest, schema: type[T]
    ) -> tuple[T, Usage]:
        return await self._booked(request, self._inner.structured(request, schema))

    async def gather(
        self, request: LlmRequest, tools: "RoleTools", max_rounds: int = MAX_TOOL_ROUNDS
    ) -> tuple[str, Usage, list["ToolOutcome"]]:
        return await self._booked(
            request, self._inner.gather(request, tools, max_rounds)
        )
