"""MCP endpoints of the broker gateway.

Two servers share one BrokerService: ``broker-readonly`` for every role that may
look, ``broker-trading`` for the execution role and the guard only. Amounts are
returned as decimal strings, never floats, and no account number is exposed.
"""

import hmac
from datetime import datetime
from decimal import Decimal

from mcp.server import MCPServer
from pydantic import BaseModel
from starlette.types import ASGIApp, Receive, Scope, Send

from core.domain import OrderStatus
from mcp_servers.broker.risk import Rejection
from mcp_servers.broker.service import (
    BrokerService,
    PlaceOrderResult,
    PositionView,
)
from mcp_servers.broker.store import OrderRecord


class RejectionOut(BaseModel):
    code: str
    message: str


class PlaceOrderOut(BaseModel):
    order_id: str | None
    status: str
    rejections: list[RejectionOut]


class PositionOut(BaseModel):
    symbol: str
    qty: Decimal
    avg_cost_usd: Decimal
    price_usd: Decimal
    market_value_usd: Decimal
    weight_pct: Decimal


class AccountOut(BaseModel):
    cash_usd: Decimal
    equity_usd: Decimal
    effective_equity_usd: Decimal
    positions: list[PositionOut]
    broker: str


class PositionsOut(BaseModel):
    positions: list[PositionOut]


class QuoteOut(BaseModel):
    symbol: str
    price_usd: Decimal | None
    as_of: datetime | None


class OrderOut(BaseModel):
    order_id: str
    decision_id: str
    symbol: str
    side: str
    qty: Decimal
    limit_price_usd: Decimal
    rating: str
    source: str
    status: str
    rejections: list[RejectionOut]
    created_at: datetime
    updated_at: datetime


class OrdersOut(BaseModel):
    orders: list[OrderOut]


class FillOut(BaseModel):
    order_id: str
    symbol: str
    side: str
    qty: Decimal
    price_usd: Decimal
    filled_at: datetime


class FillsOut(BaseModel):
    fills: list[FillOut]


class RiskStatusOut(BaseModel):
    trading_date: str
    day_baseline_equity_usd: Decimal
    peak_equity_usd: Decimal
    opening_orders_today: int
    remaining_opening_orders: int
    is_daily_loss_halted: bool
    is_drawdown_halted: bool
    is_stop_file_present: bool


def _rejections(rejections: tuple[Rejection, ...]) -> list[RejectionOut]:
    return [RejectionOut(code=r.code.value, message=r.message) for r in rejections]


def _position(view: PositionView) -> PositionOut:
    return PositionOut(
        symbol=view.symbol,
        qty=view.qty,
        avg_cost_usd=view.avg_cost_usd,
        price_usd=view.price_usd,
        market_value_usd=view.market_value_usd,
        weight_pct=view.weight_pct,
    )


def _order(record: OrderRecord) -> OrderOut:
    return OrderOut(
        order_id=record.order_id,
        decision_id=record.decision_id,
        symbol=record.symbol,
        side=record.side.value,
        qty=record.qty,
        limit_price_usd=record.limit_price_usd,
        rating=record.rating.value,
        source=record.source.value,
        status=record.status.value,
        rejections=_rejections(record.rejections),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _place_result(result: PlaceOrderResult) -> PlaceOrderOut:
    return PlaceOrderOut(
        order_id=result.order_id,
        status=result.status.value,
        rejections=_rejections(result.rejections),
    )


def _add_read_tools(server: MCPServer, service: BrokerService) -> None:
    @server.tool(structured_output=True)
    async def get_account() -> AccountOut:
        """Cash, equity and positions of the trading account, in USD."""
        view = await service.get_account_view()
        return AccountOut(
            cash_usd=view.cash_usd,
            equity_usd=view.equity_usd,
            effective_equity_usd=view.effective_equity_usd,
            positions=[_position(p) for p in view.positions],
            broker=service.broker_kind,
        )

    @server.tool(structured_output=True)
    async def get_positions() -> PositionsOut:
        """Current positions with price, market value and weight of equity."""
        view = await service.get_account_view()
        return PositionsOut(positions=[_position(p) for p in view.positions])

    @server.tool(structured_output=True)
    async def get_quote(symbol: str) -> QuoteOut:
        """Latest quote for a symbol; price_usd is null when none is available."""
        quote = await service.get_quote(symbol)
        if quote is None:
            return QuoteOut(symbol=symbol.strip().upper(), price_usd=None, as_of=None)
        return QuoteOut(
            symbol=quote.symbol, price_usd=quote.price_usd, as_of=quote.as_of
        )

    @server.tool(structured_output=True)
    async def get_orders(status: str | None = None) -> OrdersOut:
        """Orders recorded by the gateway, optionally filtered by status."""
        wanted = None if status is None else OrderStatus(status)
        return OrdersOut(orders=[_order(o) for o in await service.list_orders(wanted)])

    @server.tool(structured_output=True)
    async def get_fills() -> FillsOut:
        """Every fill of the system's own orders, oldest first."""
        return FillsOut(
            fills=[
                FillOut(
                    order_id=t.order_id,
                    symbol=t.symbol,
                    side=t.side.value,
                    qty=t.qty,
                    price_usd=t.price_usd,
                    filled_at=t.filled_at,
                )
                for t in await service.list_trades()
            ]
        )

    @server.tool(structured_output=True)
    async def get_risk_status() -> RiskStatusOut:
        """Circuit breakers, today's opening-order budget and the STOP file."""
        status = await service.get_risk_status()
        return RiskStatusOut(
            trading_date=status.trading_date.isoformat(),
            day_baseline_equity_usd=status.day_baseline_equity_usd,
            peak_equity_usd=status.peak_equity_usd,
            opening_orders_today=status.opening_orders_today,
            remaining_opening_orders=status.remaining_opening_orders,
            is_daily_loss_halted=status.is_daily_loss_halted,
            is_drawdown_halted=status.is_drawdown_halted,
            is_stop_file_present=status.is_stop_file_present,
        )


def build_readonly_server(service: BrokerService) -> MCPServer:
    server = MCPServer(name="broker-readonly")
    _add_read_tools(server, service)
    return server


def build_trading_server(service: BrokerService) -> MCPServer:
    server = MCPServer(name="broker-trading")
    _add_read_tools(server, service)

    @server.tool(structured_output=True)
    async def place_order(
        decision_id: str,
        symbol: str,
        side: str,
        qty: str,
        limit_price_usd: str,
        rating: str,
        source: str = "execution",
    ) -> PlaceOrderOut:
        """Place a limit order; every hard risk rule is checked first.

        Numbers are decimal strings. side is buy or sell; rating is buy,
        overweight, hold, underweight, sell or review; source is execution or
        guard. A rejected order lists every reason.
        """
        result = await service.place_order(
            {
                "decision_id": decision_id,
                "symbol": symbol,
                "side": side,
                "qty": qty,
                "limit_price_usd": limit_price_usd,
                "rating": rating,
                "source": source,
            }
        )
        return _place_result(result)

    @server.tool(structured_output=True)
    async def cancel_order(order_id: str) -> PlaceOrderOut:
        """Cancel an open order."""
        return _place_result(await service.cancel_order(order_id))

    return server


def require_bearer(app: ASGIApp, token: str) -> ASGIApp:
    """Wrap the trading endpoint so only callers sending ``token`` reach it
    : any local process could otherwise place or cancel orders."""
    expected = f"Bearer {token}".encode()

    async def guarded(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)  # lifespan events pass through
            return
        sent = dict(scope.get("headers", [])).get(b"authorization", b"")
        if not hmac.compare_digest(sent, expected):
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"text/plain")],
                }
            )
            await send({"type": "http.response.body", "body": b"token required"})
            return
        await app(scope, receive, send)

    return guarded
