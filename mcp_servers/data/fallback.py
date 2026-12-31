"""Quotes from the first source that can answer (moomoo first, then yfinance)."""

from collections.abc import Awaitable, Callable
from typing import Protocol

from mcp_servers.data.models import Bars, QuoteSnapshot, Unavailable


class QuoteSource(Protocol):
    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable: ...

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable: ...


async def _ask[T](call: Callable[..., Awaitable[T]], *args: object) -> T | Unavailable:
    """A source that raises counts as unavailable, so the next one is asked."""
    try:
        return await call(*args)
    except Exception as error:
        return Unavailable(reason=f"{type(error).__name__}: {error}", source="unknown")


class FallbackQuotes:
    """Asks each source in order; the answer names the source that gave it."""

    def __init__(self, *sources: QuoteSource) -> None:
        self._sources = sources

    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
        reasons: list[str] = []
        for source in self._sources:
            answer = await _ask(source.quote, symbol)
            if not isinstance(answer, Unavailable):
                return answer
            reasons.append(f"{answer.source}: {answer.reason}")
        return Unavailable(reason="; ".join(reasons), source="all")

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        reasons: list[str] = []
        for source in self._sources:
            answer = await _ask(source.bars, symbol, days)
            if not isinstance(answer, Unavailable):
                return answer
            reasons.append(f"{answer.source}: {answer.reason}")
        return Unavailable(reason="; ".join(reasons), source="all")
