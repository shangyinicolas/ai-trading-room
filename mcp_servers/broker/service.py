"""The broker gateway: the only path from a decision to a broker order.

place_order validates, de-duplicates, builds the risk context from the broker
and trading.db (never from the caller), runs every hard risk check, records the
outcome and only then talks to the broker.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from core.calendar import TradingCalendar
from core.clock import Clock
from core.domain import AccountSnapshot, OrderStatus, Quote, Side
from core.settings import BrokerSettings, RiskSettings, UniverseSettings
from mcp_servers.broker.adapter import BrokerAdapter, BrokerOrderUpdate, CashFlow
from mcp_servers.broker.ledger import realised_usd
from mcp_servers.broker.risk import (
    OrderIntent,
    PendingOrder,
    RejectCode,
    Rejection,
    RiskContext,
    evaluate_order,
    parse_order_intent,
)
from mcp_servers.broker.state import (
    RiskState,
    apply_cash_flow,
    apply_equity,
    apply_flow_after_jump,
    apply_seen_cash_flow,
    clear_drawdown_halt,
    initial_state,
    is_flow_seen,
    rebase_equity,
    record_opening_order,
)
from mcp_servers.broker.store import JumpUpdate, OrderRecord, Trade, TradingStore
from sizing.orders import effective_equity_usd

logger = logging.getLogger(__name__)

_UNRESOLVED = (OrderStatus.SUBMITTING, OrderStatus.SUBMITTED, OrderStatus.UNCERTAIN)
_GUARD_STOP_PREFIX = "guard:stop:"
"""Decision ids of guard stop-loss sells (guard/rules.py), with an optional #n."""
_CASH_FLOW_EVERY = timedelta(seconds=6)
"""Each check reads at most two days, so at most 10 queries in 30 seconds;
moomoo allows 20 (get_acc_cash_flow)."""
_CASH_FLOW_RETRY = timedelta(seconds=30)
"""Wait after a failed check, so a rate-limit error is not repeated at once."""
_CASH_FLOW_CATCH_UP_DAYS = 7
"""How far back the first checks after a start read, at most."""
_FLOW_WAIT = timedelta(days=1)
"""How long a reported flow the equity does not show yet may wait for it."""
_JUMP_PCT = Decimal("0.005")
"""An equity move this large between two observations is kept as a jump; a
smaller flow is matched by the last equity alone (its error stays below it)."""
_JUMP_MATCH_PCT = Decimal("0.0025")
"""How far a jump may differ from a flow and still be that flow."""
_LEDGER = "ledger"
_WHOLE_ACCOUNT = "whole_account"


@dataclass(frozen=True)
class PlaceOrderResult:
    order_id: str | None
    status: OrderStatus
    rejections: tuple[Rejection, ...]


@dataclass(frozen=True)
class PositionView:
    symbol: str
    qty: Decimal
    avg_cost_usd: Decimal
    price_usd: Decimal
    market_value_usd: Decimal
    weight_pct: Decimal
    """Fraction of account equity, 0.18 for 18%."""


@dataclass(frozen=True)
class AccountView:
    cash_usd: Decimal
    equity_usd: Decimal
    effective_equity_usd: Decimal
    positions: tuple[PositionView, ...]


@dataclass(frozen=True)
class RiskStatusView:
    trading_date: date
    day_baseline_equity_usd: Decimal
    peak_equity_usd: Decimal
    opening_orders_today: int
    remaining_opening_orders: int
    is_daily_loss_halted: bool
    is_drawdown_halted: bool
    is_stop_file_present: bool


@dataclass(frozen=True)
class _Valuation:
    account: AccountSnapshot
    quotes: dict[str, Quote]
    equity_usd: Decimal
    effective_equity_usd: Decimal
    risk_equity_usd: Decimal
    """What the daily-loss and drawdown halts watch: the capped equity, except
    on a virtual ledger (moomoo), whose own equity is the system's capital
    and must show gains and losses above the capital. The core
    ETF's gains and losses are left out: a falling market lowers its weight by
    rule and must not sell the stocks."""


class _ContextUnavailableError(Exception):
    pass


@dataclass(frozen=True)
class _FlowRead:
    flows: tuple[CashFlow, ...]
    read_up_to: date | None
    """The day to save as read, under the lock; None when nothing was read."""


def _rejected(
    code: RejectCode, message: str, order_id: str | None = None
) -> PlaceOrderResult:
    return PlaceOrderResult(order_id, OrderStatus.REJECTED, (Rejection(code, message),))


class BrokerService:
    def __init__(
        self,
        *,
        adapter: BrokerAdapter,
        store: TradingStore,
        calendar: TradingCalendar,
        clock: Clock,
        universe: UniverseSettings,
        risk: RiskSettings,
        broker: BrokerSettings,
        stop_file: Path,
    ) -> None:
        self._adapter = adapter
        self._store = store
        self._calendar = calendar
        self._clock = clock
        self._universe = universe
        self._risk = risk
        self._broker = broker
        self._stop_file = stop_file
        # One lock for every state change, so concurrent orders cannot both pass
        # the daily opening-order limit or spend the same cash.
        self._lock = asyncio.Lock()
        self._last_quotes: dict[str, Quote] = {}
        """Last quote seen per symbol; values another holding for a sell (A8)."""
        self._flows_due_at: datetime | None = None
        self._flows_read_ok = True
        """False from a failed statement read until one succeeds; buys are
        refused meanwhile."""
        self._flows_reading = False
        self._flows_read_from: date | None = None
        """Next day to read while catching up after a start; None once caught up."""
        self._flows_caught_up = False
        self._broker_reports_flows = True
        self._waiting_flows: dict[str, tuple[CashFlow, datetime]] = {}
        """Reported flows the equity does not show yet, with when first seen."""

    @property
    def broker_kind(self) -> str:
        """ "fake", "moomoo-simulate" or "moomoo-real"."""
        return self._adapter.kind

    # --- trading ------------------------------------------------------------------

    async def place_order(self, raw: Mapping[str, object]) -> PlaceOrderResult:
        parsed = parse_order_intent(raw)
        if isinstance(parsed, Rejection):
            logger.info("invalid order input: %s", parsed.message)
            return PlaceOrderResult(None, OrderStatus.REJECTED, (parsed,))
        async with self._lock:
            return await self._place(parsed)

    async def _place(self, intent: OrderIntent) -> PlaceOrderResult:
        existing = await self._store.find_active_order_by_decision(intent.decision_id)
        if existing is not None:
            if existing.status is OrderStatus.UNCERTAIN:
                return _rejected(
                    RejectCode.ORDER_UNCERTAIN,
                    f"order {existing.order_id} for this decision is unconfirmed; "
                    "reconcile before retrying",
                    existing.order_id,
                )
            return _rejected(
                RejectCode.DUPLICATE_DECISION,
                f"decision already has order {existing.order_id}",
                existing.order_id,
            )

        now = self._clock.now()
        try:
            ctx = await self._build_context(intent, now)
        except Exception:
            logger.exception("could not build risk context for %s", intent.decision_id)
            return _rejected(
                RejectCode.CONTEXT_UNAVAILABLE,
                "account, quotes or risk state unavailable; order refused",
            )

        decision = evaluate_order(intent, ctx)
        await self._store.insert_risk_event(now, intent, decision)
        order_id = uuid.uuid4().hex
        if not decision.is_approved:
            await self._store.insert_order(
                self._record(
                    order_id, intent, OrderStatus.REJECTED, now, decision.rejections
                )
            )
            return PlaceOrderResult(order_id, OrderStatus.REJECTED, decision.rejections)

        # Persist before sending so a crash or lost reply leaves a trace that
        # blocks a duplicate (pattern borrowed from an earlier prototype).
        await self._store.insert_order(
            self._record(order_id, intent, OrderStatus.SUBMITTING, now, ())
        )
        if intent.side is Side.BUY:
            await self._store.save_risk_state(record_opening_order(ctx.state))
        try:
            update = await self._call_broker(
                self._adapter.submit_order(order_id, intent)
            )
        except asyncio.CancelledError:
            # The caller went away mid-send; the broker may still have the order.
            await self._mark_uncertain(order_id)
            raise
        except Exception:
            logger.exception("broker did not confirm order %s", order_id)
            await self._mark_uncertain(order_id)
            return PlaceOrderResult(order_id, OrderStatus.UNCERTAIN, ())
        await self._apply_update(update)
        return PlaceOrderResult(order_id, update.status, ())

    async def cancel_order(self, order_id: str) -> PlaceOrderResult:
        async with self._lock:
            record = await self._store.get_order(order_id)
            if record is None:
                return _rejected(RejectCode.INVALID_ORDER, f"unknown order {order_id}")
            update = await self._call_broker(self._adapter.cancel_order(order_id))
            await self._apply_update(update)
            return PlaceOrderResult(order_id, update.status, ())

    async def sync_orders(self) -> list[BrokerOrderUpdate]:
        """Poll the broker for every unresolved order and record what it says.

        Broker facts win: local state only moves to what the broker reports.
        """
        updates: list[BrokerOrderUpdate] = []
        async with self._lock:
            for status in _UNRESOLVED:
                for record in await self._store.list_orders(status):
                    update = await self._call_broker(
                        self._adapter.get_order(record.order_id)
                    )
                    if update is None:
                        age_s = (self._clock.now() - record.created_at).total_seconds()
                        # A broker can lag right after a lost reply; only an
                        # order unknown for the whole grace period is lost.
                        if (
                            record.status is not OrderStatus.SUBMITTED
                            and age_s >= self._broker.unconfirmed_order_grace_s
                        ):
                            await self._store.update_order_status(
                                record.order_id,
                                OrderStatus.REJECTED,
                                self._clock.now(),
                                {"note": "broker has no record of this order"},
                            )
                        continue
                    # Partial fills arrive while the status stays submitted.
                    if update.status is not record.status or update.fills:
                        await self._apply_update(update)
                        updates.append(update)
        return updates

    async def run_poller(self, interval_s: float) -> None:
        """Reconcile orders and refresh risk state until cancelled.

        No adapter pushes fills, so polling is how resting orders resolve.
        Refreshing also keeps the last observed equity current for tomorrow's
        loss baseline. A failed round is logged and retried; it must not stop
        the loop.
        """
        while True:
            try:
                await self.sync_orders()
                await self.get_risk_status()
            except Exception:
                logger.exception("order poll failed; retrying next round")
            await asyncio.sleep(interval_s)

    async def _call_broker[T](self, call: Awaitable[T]) -> T:
        """Await a broker call, giving up after the configured timeout.

        Every call runs under the gateway lock, so a hung broker must not be
        allowed to freeze the guard's protective orders.
        """
        async with asyncio.timeout(self._broker.broker_call_timeout_s):
            return await call

    async def _mark_uncertain(self, order_id: str) -> None:
        await self._store.update_order_status(
            order_id, OrderStatus.UNCERTAIN, self._clock.now(), {}
        )

    async def _apply_update(self, update: BrokerOrderUpdate) -> None:
        now = self._clock.now()
        await self._store.update_order_status(
            update.order_id, update.status, now, update.raw
        )
        if update.fills:
            await self._store.insert_fills(update.fills)
            await self._record_stop_out(update.order_id, now)
            # The order is already done; a missing quote must not fail the update.
            valuation = await self._value_account(allow_last_known=True)
            await self._store.insert_account_snapshot(
                now, valuation.account, valuation.equity_usd, Decimal(0)
            )

    async def _record_stop_out(self, order_id: str, now: datetime) -> None:
        """A filled guard stop starts the symbol's cooldown."""
        record = await self._store.get_order(order_id)
        if record is None or not record.decision_id.startswith(_GUARD_STOP_PREFIX):
            return
        day = self._calendar.ny_date(now)
        if await self._store.last_stop_out(record.symbol) == day:
            return
        await self._store.record_stop_out(record.symbol, day)

    # --- read-only views ----------------------------------------------------------

    async def get_account_view(self) -> AccountView:
        valuation = await self._value_account()
        equity_usd = valuation.equity_usd
        positions = tuple(
            PositionView(
                symbol=p.symbol,
                qty=p.qty,
                avg_cost_usd=p.avg_cost_usd,
                price_usd=valuation.quotes[p.symbol].price_usd,
                market_value_usd=p.qty * valuation.quotes[p.symbol].price_usd,
                weight_pct=(
                    p.qty * valuation.quotes[p.symbol].price_usd / equity_usd
                    if equity_usd > 0
                    else Decimal(0)
                ),
            )
            for p in valuation.account.positions
        )
        return AccountView(
            cash_usd=valuation.account.cash_usd,
            equity_usd=equity_usd,
            effective_equity_usd=valuation.effective_equity_usd,
            positions=positions,
        )

    async def get_quote(self, symbol: str) -> Quote | None:
        return await self._call_broker(self._adapter.get_quote(symbol.strip().upper()))

    async def list_orders(self, status: OrderStatus | None = None) -> list[OrderRecord]:
        return await self._store.list_orders(status)

    async def list_trades(self) -> list[Trade]:
        return await self._store.list_trades()

    async def get_risk_status(self) -> RiskStatusView:
        # Read outside the lock, so a slow statement never holds up a guard stop.
        read = await self._read_cash_flows(strict=False)
        async with self._lock:
            valuation = await self._value_account()
            await self._record_cash_flows(read, valuation)
            state = await self._refreshed_state(valuation.risk_equity_usd)
        return RiskStatusView(
            trading_date=state.trading_date,
            day_baseline_equity_usd=state.day_baseline_equity_usd,
            peak_equity_usd=state.peak_equity_usd,
            opening_orders_today=state.opening_orders_today,
            remaining_opening_orders=max(
                0, self._risk.max_opening_orders_per_day - state.opening_orders_today
            ),
            is_daily_loss_halted=state.is_daily_loss_halted,
            is_drawdown_halted=state.is_drawdown_halted,
            is_stop_file_present=await asyncio.to_thread(self._stop_file.exists),
        )

    # --- operator actions (not exposed as MCP tools) ------------------------------

    async def record_cash_flow(self, amount_usd: Decimal) -> None:
        """Record a deposit (positive) or withdrawal after the broker cash moved."""
        async with self._lock:
            valuation = await self._value_account()
            found = await self._state_with_flow(
                amount_usd, valuation.risk_equity_usd, may_wait=False
            )
            if found is None:
                raise RuntimeError("a flow that may not wait was left waiting")
            state, jumps = found
            await self._store.save_cash_flow_with_state(
                None, state, self._clock.now(), jumps=jumps
            )
            await self._store.insert_account_snapshot(
                self._clock.now(), valuation.account, valuation.equity_usd, amount_usd
            )

    async def clear_drawdown_halt(self) -> None:
        read = await self._read_cash_flows(strict=False)
        async with self._lock:
            valuation = await self._value_account()
            await self._record_cash_flows(read, valuation)
            state = await self._refreshed_state(valuation.risk_equity_usd)
            cleared = clear_drawdown_halt(state, valuation.risk_equity_usd)
            # A kept jump would bring back the old peak when its flow arrives.
            await self._store.save_risk_state(cleared, clear_jumps=True)
            logger.warning("drawdown halt cleared by operator")

    async def apply_startup_requests(self) -> list[str]:
        """Apply what the operator asked for while the broker was stopped, and
        record a change of virtual capital as a cash flow.

        Returns one line per thing done, for the startup log.
        """
        done: list[str] = []
        capital = self._broker.virtual_capital_usd
        basis = _WHOLE_ACCOUNT if capital is None else _LEDGER
        last_basis = await self._store.account_basis()
        if last_basis is None:
            # A database from before the basis was stored: a stored capital
            # means the ledger was in use.
            stored_capital = await self._store.last_virtual_capital()
            last_basis = _WHOLE_ACCOUNT if stored_capital is None else _LEDGER
        if last_basis != basis:
            if await self._rebase():
                done.append(
                    f"equity basis changed from {last_basis} to {basis}; "
                    "baseline and peak restart from current equity"
                )
        elif capital is not None:
            last = await self._store.last_virtual_capital()
            if last is not None and last != capital:
                await self.record_cash_flow(capital - last)
                done.append(f"virtual capital changed by {capital - last} USD")
        if capital is not None:
            await self._store.save_virtual_capital(capital)
        await self._store.save_account_basis(basis)
        for request_id, kind, amount in await self._store.pending_operator_requests():
            if kind == "clear_drawdown":
                await self.clear_drawdown_halt()
                done.append("drawdown halt cleared")
            elif kind == "cash_flow" and amount is not None:
                await self.record_cash_flow(amount)
                done.append(f"cash flow of {amount} USD recorded")
            await self._store.mark_operator_request_applied(
                request_id, self._clock.now()
            )
        return done

    async def _rebase(self) -> bool:
        """Restart baseline and peak from current equity; False with no state yet."""
        async with self._lock:
            stored = await self._store.load_risk_state()
            if stored is None:
                return False
            valuation = await self._value_account()
            equity_usd = valuation.risk_equity_usd
            today = self._calendar.ny_date(self._clock.now())
            state = apply_equity(
                rebase_equity(stored, equity_usd), today, equity_usd, self._risk
            )
            await self._store.save_risk_state(state, clear_jumps=True)
            logger.warning("equity basis changed; breakers restart from current equity")
            return True

    # --- deposits and withdrawals -------------------------------------------------

    async def _read_cash_flows(self, *, strict: bool) -> _FlowRead:
        """New deposits and withdrawals the broker reports (final review I4).

        Only on the whole account: the virtual ledger never holds a deposit.
        Checks run at most every few seconds and read yesterday and today (New
        York dates); after a start they first read on from the last day read,
        two days per check. Flows still waiting for the equity to show them
        come back too. Nothing is written here, so it may run outside the lock.
        A failed read is logged and retried after a pause. With ``strict``
        (before a buy) a failure raises, so the buy is refused, until a read
        succeeds again; a strict read does not skip a check another caller has
        in flight.
        """
        waiting = tuple(flow for flow, _ in self._waiting_flows.values())
        if self._broker.virtual_capital_usd is not None:
            return _FlowRead((), None)
        if not self._broker_reports_flows:
            return _FlowRead(waiting, None)
        now = self._clock.now()
        is_due = self._flows_due_at is None or now >= self._flows_due_at
        if strict and not self._flows_read_ok and not is_due:
            raise ConnectionError("the broker's cash-flow statement is unavailable")
        if not is_due and not (strict and self._flows_reading):
            return _FlowRead(waiting, None)
        self._flows_due_at = now + _CASH_FLOW_EVERY
        self._flows_reading = True
        today = self._calendar.ny_date(now)
        try:
            if not self._flows_caught_up and self._flows_read_from is None:
                last = await self._store.last_cash_flow_day()
                oldest = today - timedelta(days=_CASH_FLOW_CATCH_UP_DAYS)
                self._flows_read_from = (
                    today - timedelta(days=1)
                    if last is None
                    else max(min(last, today - timedelta(days=1)), oldest)
                )
            first = (
                today - timedelta(days=1)
                if self._flows_read_from is None
                else self._flows_read_from
            )
            new: dict[str, CashFlow] = {}
            day = first
            while day <= min(first + timedelta(days=1), today):
                flows = await self._call_broker(self._adapter.list_cash_flows(day))
                if flows is None:
                    self._broker_reports_flows = False
                    logger.info(
                        "the broker does not report deposits or withdrawals; "
                        "record them with the cash-flow command"
                    )
                    return _FlowRead(waiting, None)
                for flow in flows:
                    if not await self._store.has_cash_flow(flow.flow_id):
                        new[flow.flow_id] = flow
                day += timedelta(days=1)
        except Exception:
            self._flows_due_at = now + _CASH_FLOW_RETRY
            self._flows_read_ok = False
            if strict:
                raise
            logger.warning(
                "could not read cash flows from the broker; retrying", exc_info=True
            )
            return _FlowRead(waiting, None)
        finally:
            self._flows_reading = False
        self._flows_read_ok = True
        if day > today:
            self._flows_read_from = None
            self._flows_caught_up = True
        else:
            self._flows_read_from = day
        # Days before the oldest unrecorded flow must be read again after a
        # restart, which forgets the waiting ones.
        read_up_to = min(
            [
                day - timedelta(days=1),
                *(f.day for f in waiting),
                *(f.day for f in new.values()),
            ]
        )
        for flow in waiting:
            new.setdefault(flow.flow_id, flow)
        return _FlowRead(tuple(new.values()), read_up_to)

    async def _record_cash_flows(self, read: _FlowRead, valuation: _Valuation) -> None:
        """Record ``flows`` before the risk state sees the equity. Under the lock.

        The equity holds every flow it shows; each is recorded against the
        equity without the ones recorded after it. A flow the equity does not
        show yet waits (up to a day) instead of moving the breakers early.
        """
        if read.read_up_to is not None:
            await self._store.save_cash_flow_day(read.read_up_to)
        pending = [
            f for f in read.flows if not await self._store.has_cash_flow(f.flow_id)
        ]
        unrecorded_usd = sum((f.amount_usd for f in pending), Decimal(0))
        now = self._clock.now()
        for flow in pending:
            unrecorded_usd -= flow.amount_usd
            equity_usd = valuation.risk_equity_usd - unrecorded_usd
            first_seen = self._waiting_flows.get(flow.flow_id, (flow, now))[1]
            found = await self._state_with_flow(
                flow.amount_usd, equity_usd, may_wait=now - first_seen < _FLOW_WAIT
            )
            if found is None:
                self._waiting_flows[flow.flow_id] = (flow, first_seen)
                continue
            self._waiting_flows.pop(flow.flow_id, None)
            state, jumps = found
            await self._store.save_cash_flow_with_state(flow, state, now, jumps=jumps)
            await self._store.insert_account_snapshot(
                now, valuation.account, valuation.equity_usd, flow.amount_usd
            )
            logger.warning(
                "broker reported a %s of %s USD on %s; recorded, not a gain or loss",
                flow.kind,
                flow.amount_usd,
                flow.day,
            )

    async def _state_with_flow(
        self, amount_usd: Decimal, equity_usd: Decimal, *, may_wait: bool
    ) -> tuple[RiskState, JumpUpdate] | None:
        """The risk state after a flow, and what it does to the kept jumps.

        1. The last observation is nearer the equity before the flow: the flow
           is showing up just now. The day rolls over against the equity before
           it, then everything moves by it, so a first-of-day deposit is not
           counted twice.
        2. Otherwise the equity showed it earlier, as a jump of about its size:
           the breakers are put back as if it had been recorded then.
        3. A small flow with no jump: the last equity alone decides (an error
           smaller than the jump threshold).
        4. Otherwise the equity may not show it yet: None, to wait, while
           ``may_wait``; after that it is recorded as already counted, with a
           warning.
        """
        today = self._calendar.ny_date(self._clock.now())
        stored = await self._store.load_risk_state()
        before_usd = equity_usd - amount_usd
        if stored is None or not is_flow_seen(
            stored.last_equity_usd, equity_usd, amount_usd
        ):
            state = stored or initial_state(today, before_usd)
            state = apply_equity(state, today, before_usd, self._risk)
            return apply_cash_flow(state, amount_usd), JumpUpdate(shift_usd=amount_usd)
        # The closest jump in size; among equals the oldest, as flows are
        # reported in the order they arrived.
        matches = [
            (abs(jump.after_usd - jump.before_usd - amount_usd), jump.jump_id, jump)
            for jump in await self._store.equity_jumps()
        ]
        matches = [
            m
            for m in matches
            if m[0] <= max(_JUMP_MATCH_PCT * m[2].before_usd, Decimal(1))
        ]
        if matches:
            jump = min(matches, key=lambda m: (m[0], m[1]))[2]
            state = apply_flow_after_jump(
                stored,
                amount_usd,
                jump_day=jump.day,
                peak_before_usd=jump.peak_before_usd,
                max_after_usd=jump.max_after_usd,
            )
            update = JumpUpdate(
                used_jump_id=jump.jump_id,
                later_peak_floor_usd=jump.peak_before_usd + amount_usd,
            )
            return apply_equity(state, today, equity_usd, self._risk), update
        if abs(amount_usd) < _JUMP_PCT * stored.last_equity_usd:
            state = apply_seen_cash_flow(stored, amount_usd)
            return apply_equity(state, today, equity_usd, self._risk), JumpUpdate()
        if may_wait:
            return None
        logger.warning(
            "a %s USD flow is recorded without a matching equity move; "
            "the breakers count it as already in the equity",
            amount_usd,
        )
        return apply_equity(stored, today, equity_usd, self._risk), JumpUpdate()

    # --- context assembly ---------------------------------------------------------

    async def _value_account(
        self, extra_symbol: str | None = None, *, allow_last_known: bool = False
    ) -> _Valuation:
        account = await self._call_broker(self._adapter.get_account())
        symbols = {p.symbol for p in account.positions}
        if extra_symbol is not None:
            symbols.add(extra_symbol)
        quotes: dict[str, Quote] = {}
        for symbol in sorted(symbols):
            quote = await self._call_broker(self._adapter.get_quote(symbol))
            if quote is not None:
                quotes[symbol] = quote
                self._last_quotes[symbol] = quote
        equity_usd = account.cash_usd
        for held in account.positions:
            if (
                held.symbol not in quotes
                and allow_last_known
                and held.symbol != extra_symbol
            ):
                # A sell only lowers risk, so one other symbol without
                # a quote right now is valued at its last known price rather
                # than blocking a protective sell.
                last = self._last_quotes.get(held.symbol)
                if last is not None:
                    quotes[held.symbol] = last
            if held.symbol not in quotes:
                raise _ContextUnavailableError(f"no quote for held {held.symbol}")
            equity_usd += held.qty * quotes[held.symbol].price_usd
        effective = effective_equity_usd(equity_usd, self._broker.virtual_capital_usd)
        return _Valuation(
            account=account,
            quotes=quotes,
            equity_usd=equity_usd,
            effective_equity_usd=effective,
            risk_equity_usd=(
                equity_usd if self._broker.adapter == "moomoo" else effective
            )
            - await self._core_gain_usd(account, quotes),
        )

    async def _core_gain_usd(
        self, account: AccountSnapshot, quotes: Mapping[str, Quote]
    ) -> Decimal:
        """The core ETF's gain or loss so far, sold and still held.

        The held part uses the broker's average cost, so a fill the store has not
        recorded yet cannot look like a loss of the whole position.
        """
        core = self._universe.core
        if not core.enabled:
            return Decimal(0)
        gain_usd = realised_usd(await self._store.list_trades(), core.symbol)
        held = account.position(core.symbol)
        if held is not None and held.qty > 0:
            price_usd = quotes[core.symbol].price_usd
            gain_usd += held.qty * (price_usd - held.avg_cost_usd)
        return gain_usd

    async def _refreshed_state(self, equity_usd: Decimal) -> RiskState:
        today = self._calendar.ny_date(self._clock.now())
        stored = await self._store.load_risk_state()
        if stored is not None and self._broker.virtual_capital_usd is None:
            await self._track_jumps(stored, today, equity_usd)
        state = stored or initial_state(today, equity_usd)
        state = apply_equity(state, today, equity_usd, self._risk)
        await self._store.save_risk_state(state)
        return state

    async def _track_jumps(
        self, stored: RiskState, today: date, equity_usd: Decimal
    ) -> None:
        """Keep large moves and the highest equity since each (whole account)."""
        higher = [
            jump.jump_id
            for jump in await self._store.equity_jumps()
            if equity_usd > jump.max_after_usd
        ]
        if higher:
            await self._store.raise_jump_maxima(higher, equity_usd)
        last_usd = stored.last_equity_usd
        if last_usd > 0 and abs(equity_usd - last_usd) >= _JUMP_PCT * last_usd:
            await self._store.add_equity_jump(
                today,
                last_usd,
                equity_usd,
                stored.peak_equity_usd,
                keep_from=today - timedelta(days=_CASH_FLOW_CATCH_UP_DAYS + 1),
            )

    async def _build_context(self, intent: OrderIntent, now: datetime) -> RiskContext:
        valuation = await self._value_account(
            intent.symbol, allow_last_known=intent.side is Side.SELL
        )
        if intent.side is Side.BUY:
            # A sell (a guard stop) never waits on the cash-flow query; a buy
            # is refused when it fails.
            read = await self._read_cash_flows(strict=True)
            await self._record_cash_flows(read, valuation)
        state = await self._refreshed_state(valuation.risk_equity_usd)
        today = state.trading_date

        # Only buys check the earnings blackout; a sell (a stop) never waits on
        # the earnings lookup. A failed lookup refuses the buy. The core ETF has
        # no earnings to ask about.
        earnings = (
            await self._call_broker(self._adapter.get_next_earnings_date(intent.symbol))
            if intent.side is Side.BUY and not self._universe.is_core(intent.symbol)
            else None
        )
        days_to_earnings = (
            None
            if earnings is None or earnings < today
            else self._calendar.trading_days_after(today, earnings)
        )
        stopped_out = await self._store.last_stop_out(intent.symbol)
        days_since_stop = (
            None
            if stopped_out is None
            else self._calendar.trading_days_after(stopped_out, today)
        )
        unresolved: list[OrderRecord] = []
        for status in _UNRESOLVED:
            unresolved.extend(await self._store.list_orders(status))
        pending_orders = tuple(
            PendingOrder(
                symbol=record.symbol,
                side=record.side,
                qty=record.qty,
                limit_price_usd=record.limit_price_usd,
            )
            for record in unresolved
        )
        return RiskContext(
            now=now,
            account=valuation.account,
            quotes=valuation.quotes,
            equity_usd=valuation.effective_equity_usd,
            state=state,
            universe=self._universe,
            risk=self._risk,
            trading_days_to_earnings=days_to_earnings,
            trading_days_since_stop_out=days_since_stop,
            is_stop_file_present=await asyncio.to_thread(self._stop_file.exists),
            allow_fractional_shares=self._broker.allow_fractional_shares,
            pending_orders=pending_orders,
        )

    @staticmethod
    def _record(
        order_id: str,
        intent: OrderIntent,
        status: OrderStatus,
        now: datetime,
        rejections: tuple[Rejection, ...],
    ) -> OrderRecord:
        return OrderRecord(
            order_id=order_id,
            decision_id=intent.decision_id,
            symbol=intent.symbol,
            side=intent.side,
            qty=intent.qty,
            limit_price_usd=intent.limit_price_usd,
            rating=intent.rating,
            source=intent.source,
            status=status,
            rejections=rejections,
            created_at=now,
            updated_at=now,
        )
