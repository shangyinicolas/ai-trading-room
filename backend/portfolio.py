"""Profit and loss of the account and of each symbol, for the P&L page.

Built from the gateway's account and fills; the page only displays it. Nothing
here feeds sizing or risk checks.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from backend.auth import Session
from backend.services import AppServices
from meeting.broker_gateway import AccountInfo, BrokerGatewayError, PositionInfo

_ZERO = Decimal(0)
_CENT = Decimal("0.01")
_RATIO = Decimal("0.0001")


class TradeOut(BaseModel):
    at: datetime
    side: str
    qty: str
    price_usd: str
    realised_usd: str | None
    """What a sell gained or lost against the average cost; None for a buy and
    for a sell of shares the system never bought."""


class SymbolPnlOut(BaseModel):
    symbol: str
    is_core: bool
    """The core index ETF rather than a stock pick."""
    qty: str
    """What the account holds now; 0 once sold out."""
    avg_cost_usd: str | None
    price_usd: str | None
    market_value_usd: str | None
    weight_pct: str | None
    unrealised_usd: str
    unrealised_pct: str | None
    """Price against average cost; None once sold out."""
    realised_usd: str
    total_usd: str
    total_pct: str | None
    """total_usd against all the money that went into buying the symbol."""
    matches_fills: bool
    """False when the quantity held differs from the system's own fills, so
    trades made outside it are missing from realised_usd."""
    trades: list[TradeOut]
    """Newest first."""


class PortfolioOut(BaseModel):
    available: bool
    """False while the broker gateway does not answer; the rest is then empty."""
    net_usd: str | None = None
    """realised + unrealised - LLM cost: the headline number."""
    net_pct: str | None = None
    """net_usd against capital_usd."""
    realised_usd: str | None = None
    unrealised_usd: str | None = None
    llm_cost_usd: str | None = None
    capital_usd: str | None = None
    """Money put in: equity less everything trading gained or lost."""
    equity_usd: str | None = None
    cash_usd: str | None = None
    stocks_usd: str | None = None
    core_usd: str | None = None
    """The core ETF's share of the trading result; None without a core ETF."""
    holdings: list[SymbolPnlOut]
    """Best result first."""
    closed: list[SymbolPnlOut]
    """Sold out; best result first."""


@dataclass
class _Ledger:
    """One symbol's fills replayed: buys average the cost, sells keep it (the
    virtual account's rule, mcp_servers/broker/ledger.py)."""

    qty: Decimal = _ZERO
    avg: Decimal = _ZERO
    bought_usd: Decimal = _ZERO
    realised: Decimal = _ZERO
    oversold: bool = False
    """Sold more than the fills had bought: the rest came from outside."""
    trades: list[TradeOut] = field(default_factory=list[TradeOut])

    def add(self, side: str, qty: Decimal, price: Decimal, at: datetime) -> None:
        gained: Decimal | None = None
        if side == "buy":
            total = self.qty + qty
            self.avg = (self.qty * self.avg + qty * price) / total
            self.qty = total
            self.bought_usd += qty * price
        else:
            sold = min(qty, self.qty)
            self.oversold = self.oversold or qty > sold
            if sold > 0:
                gained = sold * (price - self.avg)
                self.qty -= sold
                self.realised += gained
        self.trades.append(
            TradeOut(
                at=at,
                side=side,
                qty=_plain(qty),
                price_usd=_usd(price),
                realised_usd=None if gained is None else _usd(gained),
            )
        )


def _usd(value: Decimal) -> str:
    # Adding zero turns "-0.00" into "0.00".
    return str(value.quantize(_CENT) + 0)


def _plain(value: Decimal) -> str:
    """A quantity without trailing zeros: 951.0 reads 951."""
    return f"{value.normalize():f}"


def _share(part: Decimal, whole: Decimal) -> str | None:
    return str((part / whole).quantize(_RATIO) + 0) if whole > 0 else None


def _replay(fills: Sequence[dict[str, Any]]) -> dict[str, _Ledger]:
    ledgers: dict[str, _Ledger] = {}
    for at, fill in sorted(
        ((datetime.fromisoformat(str(f["filled_at"])), f) for f in fills),
        key=lambda pair: pair[0],
    ):
        ledgers.setdefault(str(fill["symbol"]), _Ledger()).add(
            str(fill["side"]),
            Decimal(str(fill["qty"])),
            Decimal(str(fill["price_usd"])),
            at,
        )
    return ledgers


def _row(
    symbol: str, held: PositionInfo | None, ledger: _Ledger, core_symbol: str | None
) -> tuple[Decimal, Decimal, SymbolPnlOut]:
    """(unrealised, total, the row) with the two sums unrounded."""
    qty = held.qty if held is not None else _ZERO
    unrealised = _ZERO if held is None else qty * (held.price_usd - held.avg_cost_usd)
    total = ledger.realised + unrealised
    # A holding bought by hand has no fills; its cost is what the broker says.
    spent = ledger.bought_usd
    if held is not None:
        spent = max(spent, qty * held.avg_cost_usd)
    return (
        unrealised,
        total,
        SymbolPnlOut(
            symbol=symbol,
            is_core=symbol == core_symbol,
            qty=_plain(qty),
            avg_cost_usd=None if held is None else _usd(held.avg_cost_usd),
            price_usd=None if held is None else _usd(held.price_usd),
            market_value_usd=None if held is None else _usd(qty * held.price_usd),
            weight_pct=None if held is None else str(held.weight_pct.quantize(_RATIO)),
            unrealised_usd=_usd(unrealised),
            unrealised_pct=(
                None
                if held is None
                else _share(held.price_usd - held.avg_cost_usd, held.avg_cost_usd)
            ),
            realised_usd=_usd(ledger.realised),
            total_usd=_usd(total),
            total_pct=_share(total, spent),
            matches_fills=qty == ledger.qty and not ledger.oversold,
            trades=ledger.trades[::-1],
        ),
    )


def build_portfolio(
    account: AccountInfo,
    fills: Sequence[dict[str, Any]],
    *,
    llm_cost_usd: Decimal,
    core_symbol: str | None,
) -> PortfolioOut:
    ledgers = _replay(fills)
    held = {p.symbol: p for p in account.positions if p.qty != 0}
    rows = [
        _row(symbol, held.get(symbol), ledgers.get(symbol, _Ledger()), core_symbol)
        for symbol in sorted(held.keys() | ledgers.keys())
    ]
    rows.sort(key=lambda row: row[1], reverse=True)
    unrealised = sum((row[0] for row in rows), _ZERO)
    trading = sum((row[1] for row in rows), _ZERO)
    core = sum((row[1] for row in rows if row[2].is_core), _ZERO)
    capital = account.equity_usd - trading
    net = trading - llm_cost_usd
    return PortfolioOut(
        available=True,
        net_usd=_usd(net),
        net_pct=_share(net, capital),
        realised_usd=_usd(trading - unrealised),
        unrealised_usd=_usd(unrealised),
        llm_cost_usd=_usd(llm_cost_usd),
        capital_usd=_usd(capital),
        equity_usd=_usd(account.equity_usd),
        cash_usd=_usd(account.cash_usd),
        stocks_usd=_usd(trading - core),
        core_usd=None if core_symbol is None else _usd(core),
        holdings=[row[2] for row in rows if row[2].symbol in held],
        closed=[row[2] for row in rows if row[2].symbol not in held],
    )


async def read_portfolio(
    services: AppServices, account: AccountInfo, llm_cost_usd: Decimal
) -> PortfolioOut:
    """Raises BrokerGatewayError when the fills cannot be read."""
    universe = services.universe
    core = universe.core if universe is not None else None
    return build_portfolio(
        account,
        await services.readonly.get_fills(),
        llm_cost_usd=llm_cost_usd,
        core_symbol=core.symbol if core is not None and core.enabled else None,
    )


def portfolio_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/portfolio")
    async def portfolio(request: Request, _: Session) -> PortfolioOut:  # pyright: ignore[reportUnusedFunction]
        services: AppServices = request.app.state.services
        llm_cost_usd, _aud = await services.store.llm_cost_totals()
        try:
            account = await services.readonly.get_account()
            return await read_portfolio(services, account, llm_cost_usd)
        except BrokerGatewayError:
            return PortfolioOut(available=False, holdings=[], closed=[])

    return router
