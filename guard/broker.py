"""The guard's view of the broker gateway, over its MCP endpoints.

The guard reads through ``broker-readonly`` and sells through
``broker-trading`` with ``source="guard"``; the broker refuses any guard buy,
so the guard can only ever reduce positions (order rights).
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from mcp.client import Client

from guard.rules import Holding, SellAction
from mcp_servers.data.indicators import atr
from mcp_servers.data.models import Bars
from meeting.entry_plan import entry_plan

_ATR_DAYS = 14
_PLAN_DAYS = 120


class BrokerUnavailableError(Exception):
    """The gateway did not answer; counts toward the connection alert."""


@dataclass(frozen=True)
class RiskFlags:
    daily_loss_halted: bool
    drawdown_halted: bool
    stop_file_present: bool


@dataclass(frozen=True)
class BrokerOrder:
    order_id: str
    decision_id: str
    symbol: str
    side: str
    qty: Decimal
    limit_usd: Decimal
    status: str
    source: str
    reasons: tuple[str, ...]
    created_at: datetime | None = None
    codes: tuple[str, ...] = ()
    """Reject codes (mcp_servers/broker/risk.py RejectCode values)."""


@dataclass(frozen=True)
class PlaceResult:
    order_id: str | None
    status: str
    reasons: tuple[str, ...]
    codes: tuple[str, ...] = ()


class GuardBroker(Protocol):
    async def holdings(self) -> list[Holding]: ...

    async def equity(self) -> Decimal:
        """The whole account's value, as of the last ``holdings`` call."""
        ...

    async def risk_flags(self) -> RiskFlags: ...

    async def orders(self) -> list[BrokerOrder]: ...

    async def atr(self, symbol: str) -> Decimal | None: ...

    async def plan_levels(self, symbol: str) -> tuple[Decimal, Decimal] | None: ...

    async def sell(self, action: SellAction) -> PlaceResult: ...

    async def cancel(self, order_id: str) -> None: ...


async def _call(client: Client, tool: str, **arguments: Any) -> dict[str, Any]:
    try:
        result = await client.call_tool(tool, arguments)
    except Exception as error:
        raise BrokerUnavailableError(f"{tool}: {error}") from error
    if result.is_error or result.structured_content is None:
        raise BrokerUnavailableError(f"{tool} returned an error")
    return dict(result.structured_content)


class McpGuardBroker:
    def __init__(
        self, readonly: Client, trading: Client, market: Client | None = None
    ) -> None:
        self._readonly = readonly
        self._trading = trading
        self._market = market
        self._equity_usd = Decimal(0)

    async def equity(self) -> Decimal:
        return self._equity_usd

    async def holdings(self) -> list[Holding]:
        account = await _call(self._readonly, "get_account")
        self._equity_usd = Decimal(str(account["equity_usd"]))
        return [
            Holding(
                symbol=p["symbol"],
                qty=Decimal(str(p["qty"])),
                avg_cost_usd=Decimal(str(p["avg_cost_usd"])),
                price_usd=Decimal(str(p["price_usd"])) if p.get("price_usd") else None,
                value_usd=Decimal(str(p["market_value_usd"])),
            )
            for p in account["positions"]
        ]

    async def risk_flags(self) -> RiskFlags:
        status = await _call(self._readonly, "get_risk_status")
        return RiskFlags(
            daily_loss_halted=bool(status["is_daily_loss_halted"]),
            drawdown_halted=bool(status["is_drawdown_halted"]),
            stop_file_present=bool(status["is_stop_file_present"]),
        )

    async def orders(self) -> list[BrokerOrder]:
        listed = await _call(self._readonly, "get_orders")
        return [
            BrokerOrder(
                order_id=o["order_id"],
                decision_id=o["decision_id"],
                symbol=o["symbol"],
                side=o["side"],
                qty=Decimal(str(o["qty"])),
                limit_usd=Decimal(str(o["limit_price_usd"])),
                status=o["status"],
                source=o["source"],
                reasons=tuple(r["message"] for r in o["rejections"]),
                created_at=datetime.fromisoformat(o["created_at"]),
                codes=tuple(r["code"] for r in o["rejections"]),
            )
            for o in listed["orders"]
        ]

    async def atr(self, symbol: str) -> Decimal | None:
        """ATR(14) from the market-data server; None if it cannot be had."""
        if self._market is None:
            return None
        try:
            result = await self._market.call_tool(
                "get_bars", {"symbol": symbol, "days": _ATR_DAYS + 6}
            )
            content = result.structured_content
            if result.is_error or content is None or content.get("unavailable"):
                return None
            return atr(Bars.model_validate(content).bars, _ATR_DAYS)
        except Exception:
            return None

    async def plan_levels(self, symbol: str) -> tuple[Decimal, Decimal] | None:
        """(stop, target) of the meeting's entry plan for ``symbol``, from the
        same daily bars; None when the bars are missing or too short."""
        if self._market is None:
            return None
        try:
            result = await self._market.call_tool(
                "get_bars", {"symbol": symbol, "days": _PLAN_DAYS}
            )
            content = result.structured_content
            if result.is_error or content is None or content.get("unavailable"):
                return None
            plan = entry_plan(Bars.model_validate(content))
        except Exception:
            return None
        if plan is None:
            return None
        return Decimal(str(round(plan.stop, 4))), Decimal(str(round(plan.target, 4)))

    async def cancel(self, order_id: str) -> None:
        await _call(self._trading, "cancel_order", order_id=order_id)

    async def sell(self, action: SellAction) -> PlaceResult:
        placed = await _call(
            self._trading,
            "place_order",
            decision_id=action.decision_id,
            symbol=action.symbol,
            side="sell",
            qty=str(action.qty),
            limit_price_usd=str(action.limit_usd),
            rating="sell",
            source="guard",
        )
        return PlaceResult(
            order_id=placed["order_id"],
            status=placed["status"],
            reasons=tuple(r["message"] for r in placed["rejections"]),
            codes=tuple(r["code"] for r in placed["rejections"]),
        )
