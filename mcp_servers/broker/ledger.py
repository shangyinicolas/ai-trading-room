"""The virtual account.

On a paper account holding about a million dollars, the system's own capital
is a number in the config. Cash and positions are rebuilt from the system's
own fills only, so its gains and losses move the equity the daily-loss and
drawdown halts watch, and holdings outside the system are ignored.
"""

import logging
from collections.abc import Sequence
from decimal import Decimal

from core.domain import AccountSnapshot, Position, Side
from mcp_servers.broker.store import Trade

logger = logging.getLogger(__name__)


def realised_usd(trades: Sequence[Trade], symbol: str) -> Decimal:
    """What the sells of ``symbol`` gained or lost against the average cost."""
    gained = Decimal(0)
    qty = Decimal(0)
    avg = Decimal(0)
    for trade in sorted(trades, key=lambda t: t.filled_at):
        if trade.symbol != symbol:
            continue
        if trade.side is Side.BUY:
            total = qty + trade.qty
            avg = (qty * avg + trade.qty * trade.price_usd) / total
            qty = total
            continue
        sold = min(trade.qty, qty)
        gained += sold * (trade.price_usd - avg)
        qty -= sold
    return gained


def virtual_account(capital_usd: Decimal, trades: Sequence[Trade]) -> AccountSnapshot:
    """Replay fills oldest first: buys average the cost, sells keep it."""
    cash = capital_usd
    held: dict[str, tuple[Decimal, Decimal]] = {}
    for trade in sorted(trades, key=lambda t: t.filled_at):
        qty, avg = held.get(trade.symbol, (Decimal(0), Decimal(0)))
        if trade.side is Side.BUY:
            total = qty + trade.qty
            avg = (qty * avg + trade.qty * trade.price_usd) / total
            held[trade.symbol] = (total, avg)
            cash -= trade.qty * trade.price_usd
            continue
        sold = trade.qty
        if sold > qty:
            logger.warning(
                "ledger: sold %s %s, more than the %s it holds; capping",
                sold,
                trade.symbol,
                qty,
            )
            sold = qty
        cash += sold * trade.price_usd
        held[trade.symbol] = (qty - sold, avg)
    positions = tuple(
        Position(symbol, qty, avg)
        for symbol, (qty, avg) in sorted(held.items())
        if qty > 0
    )
    return AccountSnapshot(cash_usd=cash, positions=positions)
