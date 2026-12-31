"""In-memory fake broker for the fake-broker phase and for tests.

Like the moomoo paper account it pushes no fills: callers poll get_order.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from core.calendar import TradingCalendar
from core.clock import NEW_YORK, Clock
from core.domain import AccountSnapshot, Fill, OrderStatus, Position, Quote, Side
from core.settings import FakeBrokerSettings
from mcp_servers.broker.adapter import BrokerOrderUpdate, CashFlow
from mcp_servers.broker.risk import OrderIntent

_OPEN = OrderStatus.SUBMITTED


@dataclass
class _FakeOrder:
    order_id: str
    intent: OrderIntent
    status: OrderStatus
    fills: list[Fill] = field(default_factory=list[Fill])
    note: str = ""
    expires_at: datetime | None = None
    """The close of the session the DAY order belongs to."""

    def update(self) -> BrokerOrderUpdate:
        raw = {"remark": self.intent.decision_id, "note": self.note}
        return BrokerOrderUpdate(self.order_id, self.status, tuple(self.fills), raw)


@dataclass
class _FakeQuote:
    price_usd: Decimal
    pinned_as_of: datetime | None


class FakeAdapter:
    """A single cash account that fills limit orders against settable quotes.

    Quotes are live by default (timestamped when read) so a running fake gateway
    does not trip the stale-quote check; tests can pin a timestamp to make one
    go stale.
    """

    def __init__(self, settings: FakeBrokerSettings, clock: Clock) -> None:
        self._clock = clock
        self._calendar = TradingCalendar()
        self._cash_usd = settings.initial_cash_usd
        self._positions: dict[str, Position] = {}
        self._quotes = {
            symbol: _FakeQuote(price, None)
            for symbol, price in settings.quotes_usd.items()
        }
        self._earnings_dates = dict(settings.earnings_dates)
        self._orders: dict[str, _FakeOrder] = {}
        self._next_failure: tuple[Exception, bool] | None = None
        self._hangs: dict[str, asyncio.Event] = {}
        self._cash_flows: list[CashFlow] = []

    @property
    def kind(self) -> str:
        return "fake"

    # --- test and demo controls -------------------------------------------------

    def set_quote(
        self, symbol: str, price_usd: Decimal, as_of: datetime | None = None
    ) -> None:
        """Move a quote and fill any open orders it makes marketable."""
        self._quotes[symbol] = _FakeQuote(price_usd, as_of)
        for order in self._orders.values():
            if order.status is _OPEN and order.intent.symbol == symbol:
                self._try_fill(order)

    def remove_quote(self, symbol: str) -> None:
        self._quotes.pop(symbol, None)

    def deposit(self, amount_usd: Decimal, *, reported: bool = False) -> None:
        """Move cash in (negative: out). With ``reported`` the broker also lists
        it as a cash flow for today, as a real broker's statement would."""
        self._cash_usd += amount_usd
        if reported:
            self.report_cash_flow(amount_usd)

    def report_cash_flow(self, amount_usd: Decimal, day: date | None = None) -> None:
        """List a cash flow (today by default) without moving cash, as when the
        statement lags the cash."""
        self._cash_flows.append(
            CashFlow(
                flow_id=f"fake-flow-{len(self._cash_flows) + 1}",
                day=day or self._calendar.ny_date(self._clock.now()),
                amount_usd=amount_usd,
                kind="Deposit" if amount_usd > 0 else "Withdrawal",
            )
        )

    def hang_next_call(self, method: str) -> asyncio.Event:
        """Make the next call of ``method`` never return; the event marks its start."""
        started = asyncio.Event()
        self._hangs[method] = started
        return started

    async def _maybe_hang(self, method: str) -> None:
        started = self._hangs.pop(method, None)
        if started is not None:
            started.set()
            await asyncio.Event().wait()

    def fail_next_submit(self, exc: Exception, *, is_accepted: bool = False) -> None:
        """Make the next submit raise ``exc``.

        With ``is_accepted`` the order is processed first, as when the broker
        takes the order but the reply is lost.
        """
        self._next_failure = (exc, is_accepted)

    # --- BrokerAdapter ----------------------------------------------------------------

    async def get_account(self) -> AccountSnapshot:
        await self._maybe_hang("get_account")
        return AccountSnapshot(
            cash_usd=self._cash_usd, positions=tuple(self._positions.values())
        )

    async def get_quote(self, symbol: str) -> Quote | None:
        await self._maybe_hang("get_quote")
        quote = self._quotes.get(symbol)
        if quote is None:
            return None
        as_of = quote.pinned_as_of or self._clock.now()
        return Quote(symbol=symbol, price_usd=quote.price_usd, as_of=as_of)

    async def get_next_earnings_date(self, symbol: str) -> date | None:
        return self._earnings_dates.get(symbol)

    async def list_cash_flows(self, day: date) -> Sequence[CashFlow]:
        await self._maybe_hang("list_cash_flows")
        return [flow for flow in self._cash_flows if flow.day == day]

    async def submit_order(
        self, order_id: str, intent: OrderIntent
    ) -> BrokerOrderUpdate:
        await self._maybe_hang("submit_order")
        failure, self._next_failure = self._next_failure, None
        if failure is not None and not failure[1]:
            raise failure[0]
        order = _FakeOrder(order_id, intent, _OPEN, expires_at=self._session_close())
        self._orders[order_id] = order
        self._try_fill(order)
        if failure is not None:
            raise failure[0]
        return order.update()

    async def cancel_order(self, order_id: str) -> BrokerOrderUpdate:
        await self._maybe_hang("cancel_order")
        order = self._orders[order_id]
        if order.status is _OPEN:
            order.status = OrderStatus.CANCELLED
        return order.update()

    async def get_order(self, order_id: str) -> BrokerOrderUpdate | None:
        await self._maybe_hang("get_order")
        order = self._orders.get(order_id)
        if order is None:
            return None
        self._expire(order)
        return order.update()

    # --- DAY orders -------------------------------------------------------------------

    def _session_close(self) -> datetime | None:
        """Close of today's session, or of the next one after today's close.

        Like moomoo's DAY orders, an order left unfilled at the close is
        cancelled, so it can never fill the next day at a stale price.
        """
        now = self._clock.now()
        day = self._calendar.ny_date(now)
        for _ in range(10):
            close = self._calendar.close_time(day)
            if close is not None:
                moment = datetime.combine(day, close, tzinfo=NEW_YORK)
                if moment > now:
                    return moment
            day += timedelta(days=1)
        return None

    def _expire(self, order: _FakeOrder) -> None:
        if (
            order.status is _OPEN
            and order.expires_at is not None
            and self._clock.now() >= order.expires_at
        ):
            order.status = OrderStatus.CANCELLED
            order.note = "DAY order expired at the close"

    # --- matching ---------------------------------------------------------------------

    def _try_fill(self, order: _FakeOrder) -> None:
        self._expire(order)
        if order.status is not _OPEN:
            return
        intent = order.intent
        quote = self._quotes.get(intent.symbol)
        if quote is None:
            return
        price_usd = quote.price_usd
        is_marketable = (
            intent.limit_price_usd >= price_usd
            if intent.side is Side.BUY
            else intent.limit_price_usd <= price_usd
        )
        if not is_marketable:
            return
        held = self._positions.get(intent.symbol)
        cost_usd = intent.qty * price_usd
        if intent.side is Side.BUY:
            if cost_usd > self._cash_usd:
                order.status = OrderStatus.REJECTED
                order.note = "insufficient cash"
                return
            self._cash_usd -= cost_usd
            if held is None:
                self._positions[intent.symbol] = Position(
                    intent.symbol, intent.qty, price_usd
                )
            else:
                qty = held.qty + intent.qty
                avg_cost_usd = (held.qty * held.avg_cost_usd + cost_usd) / qty
                self._positions[intent.symbol] = Position(
                    intent.symbol, qty, avg_cost_usd
                )
        else:
            if held is None or held.qty < intent.qty:
                order.status = OrderStatus.REJECTED
                order.note = "not enough shares"
                return
            self._cash_usd += cost_usd
            remaining = held.qty - intent.qty
            if remaining == 0:
                del self._positions[intent.symbol]
            else:
                self._positions[intent.symbol] = Position(
                    intent.symbol, remaining, held.avg_cost_usd
                )
        order.status = OrderStatus.FILLED
        order.fills.append(
            Fill(
                fill_id=f"{order.order_id}-fill-1",
                order_id=order.order_id,
                qty=intent.qty,
                price_usd=price_usd,
                filled_at=self._clock.now(),
            )
        )
