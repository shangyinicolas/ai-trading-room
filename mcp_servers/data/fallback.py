"""Quotes and news from the first source that can answer.

Quotes: moomoo, then yfinance. News: yfinance, then Alpaca.
"""

from collections.abc import Awaitable, Callable
from typing import Protocol

from mcp_servers.data.models import Bars, News, QuoteSnapshot, Unavailable


class QuoteSource(Protocol):
    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable: ...

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable: ...


class NewsReader(Protocol):
    async def news(self, symbol: str, limit: int) -> News | Unavailable: ...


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


class FallbackNews:
    """Asks each source in order. No headlines also sends the question on, since
    Yahoo sometimes answers with an empty list; it is the answer only when no
    later source has any."""

    def __init__(self, *sources: NewsReader) -> None:
        self._sources = sources

    async def news(self, symbol: str, limit: int) -> News | Unavailable:
        reasons: list[str] = []
        empty: News | None = None
        for source in self._sources:
            answer = await _ask(source.news, symbol, limit)
            if isinstance(answer, Unavailable):
                reasons.append(f"{answer.source}: {answer.reason}")
            elif answer.items:
                return answer
            else:
                empty = empty or answer
        return empty or Unavailable(reason="; ".join(reasons), source="all")
