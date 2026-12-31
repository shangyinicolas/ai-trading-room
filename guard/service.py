"""The guard loop: no LLM, rules only.

Every tick it reads the account, risk flags and orders from the broker
gateway, keeps its ledger of entry levels, sells what the rules say, and then
pushes fills, rejections, halts, the STOP file and connection trouble. Sells
always go out before any push, and a failing push or sell never stops the loop.
"""

import asyncio
import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from core.calendar import TradingCalendar
from core.clock import Clock
from guard.broker import BrokerOrder, GuardBroker, RiskFlags
from guard.rules import Holding, SellAction, plan_sells, refresh_lots
from guard.settings import GuardSettings
from guard.store import GuardStore, Lot
from notify.models import Notice, NoticeKind

logger = logging.getLogger(__name__)

_PRIMED = "primed"
_WORKING = {"submitting", "submitted"}
_NOTIFIED_STATUSES = {"filled": NoticeKind.FILL, "rejected": NoticeKind.REJECTED}
FINAL_REJECTIONS = frozenset(
    {"no_position_to_sell", "sell_exceeds_position", "invalid_order", "not_in_universe"}
)
"""Refusals that retrying cannot fix; only these use up max_attempts.
Every other code (quotes, deviation, context, uncertain orders) is temporary."""


def _is_final(codes: tuple[str, ...]) -> bool:
    # An order refused without any code (e.g. unparsed input) is treated as final.
    return not codes or any(code in FINAL_REJECTIONS for code in codes)


def _detail(codes: tuple[str, ...]) -> str:
    """Push text: codes only, never the messages, which carry cash and equity
    ."""
    return ", ".join(codes) or "refused"


def _rejection_key(
    order_id: str | None, decision_id: str, codes: tuple[str, ...]
) -> str:
    """Temporary refusals of one guard sell push once, not on every retry."""
    if _is_final(codes):
        return f"rejected:{order_id or decision_id}"
    return f"rejected-temporary:{decision_id.split('#')[0]}"


class GatewaySessionLostError(Exception):
    """The gateway has not answered for alert_after_s; reconnect from scratch."""


class Sender(Protocol):
    async def send(self, notice: Notice) -> bool: ...


@dataclass(frozen=True)
class _Attempt:
    action: SellAction
    cancel: tuple[str, ...]
    """Order ids to cancel first: other working orders on the symbol, or the
    guard's own stale order being repriced."""


class Guard:
    def __init__(
        self,
        *,
        settings: GuardSettings,
        broker: GuardBroker,
        store: GuardStore,
        notifier: Sender,
        calendar: TradingCalendar,
        clock: Clock,
        inverse: Collection[str],
        core: str | None = None,
        on_tick: Callable[[], None] | None = None,
    ) -> None:
        self._on_tick = on_tick
        self._settings = settings
        self._broker = broker
        self._store = store
        self._notifier = notifier
        self._calendar = calendar
        self._clock = clock
        self._inverse = frozenset(inverse)
        self._core = core
        self._down_since: datetime | None = None
        self._alerted = False
        self._outbox: list[Notice] = []
        self._seen: set[str] = set()
        self._unrecorded: list[BrokerOrder] = []
        """Sells refused before the broker stored an order; counted as attempts."""
        self.session_lost = False

    # --- connection ------------------------------------------------------------------

    def connect(self, broker: GuardBroker) -> None:
        """Use a fresh gateway session; alert state carries over."""
        self._broker = broker
        self.session_lost = False

    async def connection_failed(self) -> None:
        """A reconnect attempt failed; alerts after alert_after_s like a tick."""
        await self._gateway_down()
        await self._flush()

    async def run_forever(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                logger.exception("guard tick failed")
            if self._on_tick is not None:
                self._on_tick()
            if self.session_lost:
                raise GatewaySessionLostError("broker gateway not answering")
            await asyncio.sleep(self._settings.tick_s)

    # --- one round ------------------------------------------------------------

    async def tick(self) -> None:
        try:
            holdings = await self._broker.holdings()
            equity_usd = await self._broker.equity()
            flags = await self._broker.risk_flags()
            orders = await self._broker.orders()
        except Exception as error:
            logger.warning("broker gateway unavailable: %s", error)
            await self._gateway_down()
            await self._flush()
            return
        await self._gateway_up()
        today = self._calendar.ny_date(self._clock.now())
        # The core ETF has no stop or target, so it needs no entry levels.
        lots = await self._update_ledger(
            [h for h in holdings if h.symbol != self._core], today
        )
        actions = plan_sells(
            holdings,
            lots,
            inverse=self._inverse,
            drawdown_halted=flags.drawdown_halted,
            today=today,
            calendar=self._calendar,
            settings=self._settings,
            core=self._core,
        )
        known = [*orders, *self._unrecorded]
        for planned in actions:
            attempt = self._next_attempt(planned, known)
            if attempt is not None:
                await self._send(attempt)
        await self._queue_flags(flags, today.isoformat())
        await self._queue_account_drawdown(equity_usd, today.isoformat())
        await self._queue_orders(orders)
        await self._flush()

    def _next_attempt(
        self, action: SellAction, orders: list[BrokerOrder]
    ) -> _Attempt | None:
        """The sell to send now and the orders to cancel first, or None."""
        base = action.decision_id
        mine = [o for o in orders if o.decision_id.split("#")[0] == base]
        others = [
            o.order_id
            for o in orders
            if o.symbol == action.symbol
            and o.status in _WORKING
            and o.decision_id.split("#")[0] != base
        ]
        if any(o.status == "filled" for o in mine):
            return None
        now = self._clock.now()
        working = [o for o in mine if o.status in _WORKING]
        if working:
            # Reprice a guard order the market has run away from (stops are
            # virtual: a resting limit above the price may never fill).
            latest = max(working, key=lambda o: o.created_at or now)
            age = (now - (latest.created_at or now)).total_seconds()
            if (
                age < self._settings.retry_after_s
                or action.limit_usd >= latest.limit_usd
            ):
                return None
            cancel = (*others, *(o.order_id for o in working))
            return _Attempt(self._numbered(action, len(mine)), cancel)
        refused = [o for o in mine if o.status not in _WORKING]
        final = sum(o.status == "rejected" and _is_final(o.codes) for o in refused)
        if final >= self._settings.max_attempts:
            return None
        stamps = [o.created_at for o in refused if o.created_at is not None]
        if (
            stamps
            and (now - max(stamps)).total_seconds() < self._settings.retry_after_s
        ):
            return None
        return _Attempt(self._numbered(action, len(mine)), tuple(others))

    @staticmethod
    def _numbered(action: SellAction, earlier: int) -> SellAction:
        if earlier == 0:
            return action
        return replace(action, decision_id=f"{action.decision_id}#{earlier + 1}")

    async def _send(self, attempt: _Attempt) -> None:
        action = attempt.action
        for order_id in attempt.cancel:
            try:
                await self._broker.cancel(order_id)
            except Exception as error:
                logger.warning("could not cancel %s: %s", order_id, error)
        try:
            result = await self._broker.sell(action)
        except Exception as error:
            logger.warning("guard sell of %s failed: %s", action.symbol, error)
            return
        rejected = result.status == "rejected"
        if rejected and result.order_id is None:
            self._unrecorded.append(
                BrokerOrder(
                    order_id=f"unrecorded:{action.decision_id}",
                    decision_id=action.decision_id,
                    symbol=action.symbol,
                    side="sell",
                    qty=action.qty,
                    limit_usd=action.limit_usd,
                    status="rejected",
                    source="guard",
                    reasons=result.reasons,
                    created_at=self._clock.now(),
                    codes=result.codes,
                )
            )
        await self._queue(
            Notice(
                kind=NoticeKind.REJECTED if rejected else NoticeKind.GUARD_ACTION,
                title=f"Guard {action.reason}: sell {action.symbol}",
                symbol=action.symbol,
                side="sell",
                qty=action.qty,
                price_usd=action.limit_usd,
                detail=_detail(result.codes) if rejected else "",
            ),
            key=_rejection_key(result.order_id, action.decision_id, result.codes)
            if rejected
            else None,
        )

    # --- ledger --------------------------------------------------------------------

    async def _update_ledger(
        self, holdings: list[Holding], today: date
    ) -> dict[str, Lot]:
        known = await self._store.lots()
        atrs: dict[str, Decimal | None] = {}
        plans: dict[str, tuple[Decimal, Decimal] | None] = {}
        for holding in holdings:
            lot = known.get(holding.symbol)
            if (
                lot is None
                or lot.atr_usd is None
                or lot.avg_cost_usd != holding.avg_cost_usd
            ):
                atrs[holding.symbol] = await self._broker.atr(holding.symbol)
                plans[holding.symbol] = await self._broker.plan_levels(holding.symbol)
        fresh = refresh_lots(holdings, known, atrs, plans, today, self._settings)
        for symbol in known.keys() - fresh.keys():
            await self._store.drop_lot(symbol)
        for symbol, lot in fresh.items():
            if known.get(symbol) != lot:
                await self._store.save_lot(lot)
        return fresh

    # --- notifications ----------------------------------------------------------------

    async def _first_time(self, key: str) -> bool:
        if key in self._seen:
            return False
        self._seen.add(key)
        return await self._store.mark_notified(key)

    async def _queue(self, notice: Notice, key: str | None = None) -> None:
        if key is None or await self._first_time(key):
            self._outbox.append(notice)

    async def _flush(self) -> None:
        outbox, self._outbox = self._outbox, []
        for notice in outbox:
            try:
                await self._notifier.send(notice)
            except Exception:
                logger.exception("push failed: %s", notice.title)

    async def _queue_orders(self, orders: list[BrokerOrder]) -> None:
        # On the very first run, earlier history is recorded but not pushed.
        primed = _PRIMED in self._seen or not await self._first_time(_PRIMED)
        self._seen.add(_PRIMED)
        for order in orders:
            kind = _NOTIFIED_STATUSES.get(order.status)
            if kind is None:
                continue
            key = f"{order.status}:{order.order_id}"
            if order.status == "rejected" and order.source == "guard":
                key = _rejection_key(order.order_id, order.decision_id, order.codes)
            if not primed:
                await self._first_time(key)
                continue
            title = "Filled" if kind is NoticeKind.FILL else "Order rejected"
            await self._queue(
                Notice(
                    kind=kind,
                    title=f"{title}: {order.side} {order.symbol}",
                    symbol=order.symbol,
                    side=order.side,
                    qty=order.qty,
                    price_usd=order.limit_usd,
                    detail=_detail(order.codes) if order.status == "rejected" else "",
                ),
                key=key,
            )

    async def _queue_account_drawdown(self, equity_usd: Decimal, day: str) -> None:
        """Tell the user, once a day, that the whole account is far below its
        peak. The push names no amount (repo rule on notifications)."""
        peak_usd = await self._store.raise_peak(equity_usd)
        limit = self._settings.account_alert_drawdown_pct
        if peak_usd <= 0 or (peak_usd - equity_usd) / peak_usd < limit:
            return
        await self._queue(
            Notice(
                kind=NoticeKind.HALT,
                title=f"Account is {limit:.0%} or more below its peak",
                detail="Nothing was sold because of this; have a look.",
            ),
            key=f"account-drawdown:{day}",
        )

    async def _queue_flags(self, flags: RiskFlags, day: str) -> None:
        if flags.drawdown_halted:
            await self._queue(
                Notice(
                    kind=NoticeKind.HALT,
                    title="Drawdown halt: closing all positions"
                    if self._core is None
                    else f"Drawdown halt: closing all positions but {self._core}",
                    detail="Buying stays halted until cleared by hand.",
                ),
                key=f"halt:drawdown:{day}",
            )
        if flags.daily_loss_halted:
            await self._queue(
                Notice(
                    kind=NoticeKind.HALT,
                    title="Daily loss halt: no new buys today",
                    detail="Stops stay active; buying resumes next trading day.",
                ),
                key=f"halt:daily:{day}",
            )
        if flags.stop_file_present:
            await self._queue(
                Notice(
                    kind=NoticeKind.STOP_FILE, title="STOP file present: no new buys"
                ),
                key=f"stop-file:{day}",
            )

    async def _gateway_down(self) -> None:
        now = self._clock.now()
        if self._down_since is None:
            self._down_since = now
        elapsed = (now - self._down_since).total_seconds()
        if elapsed >= self._settings.alert_after_s:
            self.session_lost = True
            if not self._alerted:
                self._alerted = True
                await self._queue(
                    Notice(
                        kind=NoticeKind.CONNECTION_LOST,
                        title="Broker gateway unreachable",
                        detail=f"No answer for {int(elapsed)} s; positions unguarded.",
                    )
                )

    async def _gateway_up(self) -> None:
        if self._alerted:
            await self._queue(
                Notice(kind=NoticeKind.CONNECTION_RESTORED, title="Broker gateway back")
            )
        self._down_since = None
        self._alerted = False
