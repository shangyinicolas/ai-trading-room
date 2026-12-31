"""The meeting engine's view of the broker gateway, over MCP.

Only the execution role is given a gateway connected to broker-trading; the
others get one connected to broker-readonly, whose server has no order tools.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client  # pyright: ignore[reportPrivateUsage]

from core.domain import Rating, Side


class BrokerGatewayError(Exception):
    """The broker gateway could not be reached or refused the tool call."""


@dataclass(frozen=True)
class PositionInfo:
    symbol: str
    qty: Decimal
    avg_cost_usd: Decimal
    price_usd: Decimal
    weight_pct: Decimal


@dataclass(frozen=True)
class AccountInfo:
    cash_usd: Decimal
    equity_usd: Decimal
    effective_equity_usd: Decimal
    positions: tuple[PositionInfo, ...]
    broker: str | None = None
    """"fake", "moomoo-simulate" or "moomoo-real", as the gateway says."""

    def position(self, symbol: str) -> PositionInfo | None:
        for position in self.positions:
            if position.symbol == symbol:
                return position
        return None


@dataclass(frozen=True)
class OrderOutcome:
    order_id: str | None
    status: str
    reasons: tuple[str, ...]


class BrokerGateway(Protocol):
    async def get_account(self) -> AccountInfo: ...

    async def get_quote(self, symbol: str) -> Decimal | None: ...

    async def get_orders(self) -> list[dict[str, Any]]: ...

    async def place_order(
        self,
        *,
        decision_id: str,
        symbol: str,
        side: Side,
        qty: Decimal,
        limit_price_usd: Decimal,
        rating: Rating,
    ) -> OrderOutcome: ...


class McpBrokerGateway:
    def __init__(self, client: Client) -> None:
        self._client = client

    async def _call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            result = await self._client.call_tool(tool, arguments)
        except Exception as error:
            raise BrokerGatewayError(f"{tool} failed: {error}") from error
        if result.is_error or result.structured_content is None:
            raise BrokerGatewayError(f"{tool} returned an error: {result.content}")
        return result.structured_content

    async def get_account(self) -> AccountInfo:
        data = await self._call("get_account", {})
        return AccountInfo(
            cash_usd=Decimal(data["cash_usd"]),
            equity_usd=Decimal(data["equity_usd"]),
            effective_equity_usd=Decimal(data["effective_equity_usd"]),
            positions=tuple(
                PositionInfo(
                    symbol=p["symbol"],
                    qty=Decimal(p["qty"]),
                    avg_cost_usd=Decimal(p["avg_cost_usd"]),
                    price_usd=Decimal(p["price_usd"]),
                    weight_pct=Decimal(p["weight_pct"]),
                )
                for p in data["positions"]
            ),
            broker=data.get("broker"),
        )

    async def get_orders(self) -> list[dict[str, Any]]:
        """Every order the broker has, as JSON (the coach's material)."""
        data = await self._call("get_orders", {})
        return list(data["orders"])

    async def get_fills(self) -> list[dict[str, Any]]:
        """Every fill of the system's own orders, as JSON (the coach's material)."""
        data = await self._call("get_fills", {})
        return list(data["fills"])

    async def get_quote(self, symbol: str) -> Decimal | None:
        data = await self._call("get_quote", {"symbol": symbol})
        price = data.get("price_usd")
        return None if price is None else Decimal(price)

    async def quote_as_of(self, symbol: str) -> datetime | None:
        """When the broker's latest quote was struck; None without a quote."""
        data = await self._call("get_quote", {"symbol": symbol})
        as_of = data.get("as_of")
        if data.get("price_usd") is None or as_of is None:
            return None
        return datetime.fromisoformat(as_of)

    async def place_order(
        self,
        *,
        decision_id: str,
        symbol: str,
        side: Side,
        qty: Decimal,
        limit_price_usd: Decimal,
        rating: Rating,
    ) -> OrderOutcome:
        data = await self._call(
            "place_order",
            {
                "decision_id": decision_id,
                "symbol": symbol,
                "side": side.value,
                "qty": str(qty),
                "limit_price_usd": str(limit_price_usd),
                "rating": rating.value,
            },
        )
        return OrderOutcome(
            order_id=data["order_id"],
            status=data["status"],
            reasons=tuple(f"{r['code']}: {r['message']}" for r in data["rejections"]),
        )


@asynccontextmanager
async def _with_bearer(url: str, token: str) -> AsyncIterator[Any]:
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        create_mcp_http_client(headers=headers) as http,
        streamable_http_client(url, http_client=http) as streams,
    ):
        yield streams


def trading_client(url: str, token: str) -> Client:
    """A client for the broker's trading endpoint, sending its token."""
    return Client(_with_bearer(url, token))  # pyright: ignore[reportArgumentType]
