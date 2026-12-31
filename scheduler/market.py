"""Quotes, bars and breadth for the scheduler and the consideration list,
read through the market-data MCP server."""

from datetime import date
from typing import Any

from mcp.client import Client
from pydantic import ValidationError

from mcp_servers.data.breadth_source import BreadthScore
from mcp_servers.data.models import Bars, News, QuoteSnapshot, Unavailable

_SOURCE = "market-data"


class NoMarketData:
    """Used when no market-data server runs: every answer is unavailable."""

    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
        return Unavailable(reason="no market-data server", source=_SOURCE)

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        return Unavailable(reason="no market-data server", source=_SOURCE)

    async def breadth(self) -> BreadthScore | Unavailable:
        return Unavailable(reason="no market-data server", source=_SOURCE)


class McpMarketData:
    def __init__(self, client: Client) -> None:
        self._client = client

    async def _call(
        self, tool: str, arguments: dict[str, Any]
    ) -> dict[str, Any] | Unavailable:
        try:
            result = await self._client.call_tool(tool, arguments)
        except Exception as error:
            return Unavailable(reason=f"{tool} failed: {error}", source=_SOURCE)
        content = result.structured_content
        if result.is_error or content is None:
            return Unavailable(reason=f"{tool} returned an error", source=_SOURCE)
        if content.get("unavailable"):
            return Unavailable.model_validate(content)
        return dict(content)

    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
        content = await self._call("get_quote", {"symbol": symbol})
        if isinstance(content, Unavailable):
            return content
        try:
            return QuoteSnapshot.model_validate(content)
        except ValidationError as error:
            return Unavailable(reason=f"bad quote: {error}", source=_SOURCE)

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        content = await self._call("get_bars", {"symbol": symbol, "days": days})
        if isinstance(content, Unavailable):
            return content
        try:
            return Bars.model_validate(content)
        except ValidationError as error:
            return Unavailable(reason=f"bad bars: {error}", source=_SOURCE)

    async def breadth(self) -> BreadthScore | Unavailable:
        content = await self._call("get_market_breadth", {})
        if isinstance(content, Unavailable):
            return content
        try:
            return BreadthScore.model_validate(content)
        except ValidationError as error:
            return Unavailable(reason=f"bad breadth: {error}", source=_SOURCE)


async def _tool(
    client: Client | None, server: str, tool: str, arguments: dict[str, Any]
) -> dict[str, Any] | Unavailable:
    if client is None:
        return Unavailable(reason=f"no {server} server", source=server)
    try:
        result = await client.call_tool(tool, arguments)
    except Exception as error:
        return Unavailable(reason=f"{tool} failed: {error}", source=server)
    content = result.structured_content
    if result.is_error or content is None:
        return Unavailable(reason=f"{tool} returned an error", source=server)
    if content.get("unavailable"):
        return Unavailable.model_validate(content)
    return dict(content)


class McpReference:
    """Headlines and earnings dates for the quiet pre-market check, read
    through the news and fundamentals MCP servers; either may be missing."""

    def __init__(self, *, news: Client | None, fundamentals: Client | None) -> None:
        self._news = news
        self._fundamentals = fundamentals

    async def news(self, symbol: str, limit: int) -> News | Unavailable:
        content = await _tool(
            self._news, "news", "get_news", {"symbol": symbol, "limit": limit}
        )
        if isinstance(content, Unavailable):
            return content
        try:
            return News.model_validate(content)
        except ValidationError as error:
            return Unavailable(reason=f"bad news: {error}", source="news")

    async def next_earnings(self, symbol: str) -> date | Unavailable | None:
        content = await _tool(
            self._fundamentals,
            "fundamentals",
            "get_earnings_date",
            {"symbol": symbol},
        )
        if isinstance(content, Unavailable):
            return content
        upcoming = content.get("next_earnings")
        try:
            return None if upcoming is None else date.fromisoformat(str(upcoming))
        except ValueError:
            return Unavailable(reason="bad earnings date", source="fundamentals")
