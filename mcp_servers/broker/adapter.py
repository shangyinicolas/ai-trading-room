"""The interface every broker adapter (fake, moomoo, later IBKR) implements."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from core.domain import AccountSnapshot, Fill, OrderStatus, Quote
from mcp_servers.broker.risk import OrderIntent


@dataclass(frozen=True)
class BrokerOrderUpdate:
    order_id: str
    status: OrderStatus
    fills: tuple[Fill, ...]
    raw: Mapping[str, str]


@dataclass(frozen=True)
class CashFlow:
    """Money moved into (positive) or out of the account by its owner."""

    flow_id: str
    """The broker's own id, unique across days; recording is keyed on it."""
    day: date
    amount_usd: Decimal
    kind: str
    """The broker's type text, kept for the record."""


class BrokerAdapter(Protocol):
    @property
    def kind(self) -> str: ...

    async def get_account(self) -> AccountSnapshot: ...

    async def get_quote(self, symbol: str) -> Quote | None: ...

    async def get_next_earnings_date(self, symbol: str) -> date | None: ...

    async def list_cash_flows(self, day: date) -> Sequence[CashFlow] | None:
        """Deposits and withdrawals the broker reports for ``day``.

        None when this broker cannot report them; the operator's cash-flow
        command is then the only way to record one.
        """
        ...

    async def submit_order(
        self, order_id: str, intent: OrderIntent
    ) -> BrokerOrderUpdate:
        """Send a limit order; ``intent.decision_id`` goes in the broker remark.

        May raise if the broker does not answer; the order may or may not exist.
        """
        ...

    async def cancel_order(self, order_id: str) -> BrokerOrderUpdate: ...

    async def get_order(self, order_id: str) -> BrokerOrderUpdate | None:
        """Current broker view of an order, or None if the broker never got it."""
        ...
