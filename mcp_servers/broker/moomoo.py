"""moomoo OpenD adapter.

Trades the paper environment (SIMULATE) or, when the settings say so, a real
account (REAL). This code never unlocks trading: the owner does that in OpenD,
and until then moomoo refuses every real order.

With a virtual capital the account the risk checks see is the virtual ledger
rebuilt from the system's own fills; the rest of the account is ignored, and a
ledger position larger than what moomoo holds is logged. Without one it is the
whole moomoo account.

The moomoo SDK is synchronous. Every call runs on one dedicated worker thread
under a timeout, so a hung OpenD cannot use up threads the gateway needs.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from core.clock import NEW_YORK, UTC, Clock
from core.domain import AccountSnapshot, Fill, OrderStatus, Position, Quote, Side
from mcp_servers.broker.adapter import BrokerOrderUpdate, CashFlow
from mcp_servers.broker.ledger import virtual_account
from mcp_servers.broker.risk import OrderIntent
from mcp_servers.broker.store import TradingStore

logger = logging.getLogger(__name__)

_RET_OK = 0
_SIMULATE = "SIMULATE"
_REMARK_MAX = 64
_RECONCILE_EVERY = timedelta(seconds=60)
_REFRESH_EVERY = timedelta(seconds=6)
_WANTED_FOR = timedelta(seconds=120)
"""A symbol asked about within this long is fetched along with the next miss."""
_BATCH_MAX = 50
_STALE_FALLBACK = timedelta(seconds=60)
"""When a snapshot request fails (moomoo allows 60 per 30 s for the whole
account), a cached quote this young is still returned; it keeps its own time."""
"""Account queries ask moomoo's servers at most this often and read OpenD's
cache in between: refreshed queries are limited to 10 per 30 seconds."""
_TRANSFER_WORDS = ("deposit", "withdraw")
"""Cash-flow types that are the owner's money moving in or out. moomoo does not
document the full list of types (unverified until a real deposit is seen)."""

type ContextFactory = Callable[[], Any]

_STATUS: dict[str, OrderStatus] = {
    "UNSUBMITTED": OrderStatus.SUBMITTING,
    "WAITING_SUBMIT": OrderStatus.SUBMITTING,
    "SUBMITTING": OrderStatus.SUBMITTING,
    "SUBMITTED": OrderStatus.SUBMITTED,
    "FILLED_PART": OrderStatus.SUBMITTED,
    "CANCELLING_PART": OrderStatus.SUBMITTED,
    "CANCELLING_ALL": OrderStatus.SUBMITTED,
    "FILLED_ALL": OrderStatus.FILLED,
    "CANCELLED_PART": OrderStatus.CANCELLED,
    "CANCELLED_ALL": OrderStatus.CANCELLED,
    "FILL_CANCELLED": OrderStatus.CANCELLED,
    "DELETED": OrderStatus.CANCELLED,
    "FAILED": OrderStatus.REJECTED,
    "SUBMIT_FAILED": OrderStatus.REJECTED,
    "DISABLED": OrderStatus.REJECTED,
}


class MoomooError(Exception):
    """OpenD answered with an error code."""


def map_status(moomoo_status: str) -> OrderStatus:
    """Our order status for a moomoo one; anything unknown is uncertain."""
    return _STATUS.get(str(moomoo_status), OrderStatus.UNCERTAIN)


def to_usd(amount: Decimal, usd_per_unit: Decimal) -> Decimal:
    """The one conversion into USD, at a rate the caller got
    from the broker."""
    return amount * usd_per_unit


def _number(value: Any, what: str) -> Decimal:
    """A finite Decimal from a moomoo field; anything else raises."""
    try:
        number = Decimal(str(value))
    except InvalidOperation as error:
        raise MoomooError(f"{what} is not a number: {value!r}") from error
    if not number.is_finite():
        raise MoomooError(f"{what} is not a number: {value!r}")
    return number


def _code(symbol: str) -> str:
    return f"US.{symbol}"


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


class MoomooAdapter:
    def __init__(
        self,
        *,
        quote_ctx_factory: ContextFactory,
        trade_ctx_factory: ContextFactory,
        store: TradingStore,
        capital_usd: Decimal | None,
        clock: Clock,
        trd_env: str = _SIMULATE,
        acc_id: int = 0,
        earnings: Callable[[str], Awaitable[date | None]] | None = None,
        call_timeout_s: float = 10.0,
        quote_cache_s: float = 0.0,
    ) -> None:
        self._quote_factory = quote_ctx_factory
        self._trade_factory = trade_ctx_factory
        self._quote_ctx: Any = None
        self._trade_ctx: Any = None
        self._store = store
        self._capital = capital_usd
        self._clock = clock
        self._env = trd_env
        self._acc_id = acc_id
        self._earnings = earnings
        self._timeout = call_timeout_s
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="moomoo")
        self._reconciled_at: datetime | None = None
        self._refreshed_at: dict[str, datetime] = {}
        self._ignored_flow_ids: set[str] = set()
        # Quotes are cached briefly and fetched in one snapshot request for all
        # recently asked symbols, so valuing four holdings costs one request,
        # not four (moomoo's limit is 60 snapshot requests per 30 s).
        self._quote_ttl = timedelta(seconds=quote_cache_s)
        self._quotes: dict[str, tuple[datetime, Quote]] = {}
        self._wanted: dict[str, datetime] = {}

    @property
    def kind(self) -> str:
        return f"moomoo-{self._env.lower()}"

    # --- plumbing -------------------------------------------------------------

    async def _run[T](self, work: Callable[[], T]) -> T:
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(self._timeout):
            return await loop.run_in_executor(self._worker, work)

    def _quote(self) -> Any:
        if self._quote_ctx is None:
            self._quote_ctx = self._quote_factory()
        return self._quote_ctx

    def _trade(self) -> Any:
        if self._trade_ctx is None:
            self._trade_ctx = self._trade_factory()
        return self._trade_ctx

    async def _trade_call(
        self, what: str, call: Callable[[Any], tuple[int, Any]]
    ) -> Any:
        ret, data = await self._run(lambda: call(self._trade()))
        if ret != _RET_OK:
            raise MoomooError(f"{what}: {data}")
        return data

    async def close(self) -> None:
        def close_all() -> None:
            for ctx in (self._quote_ctx, self._trade_ctx):
                if ctx is not None:
                    ctx.close()

        try:
            await self._run(close_all)
        finally:
            self._worker.shutdown(wait=False, cancel_futures=True)

    # --- account and quotes ---------------------------------------------------

    async def get_account(self) -> AccountSnapshot:
        if self._capital is None:
            return await self._whole_account()
        account = virtual_account(self._capital, await self._store.list_trades())
        await self._reconcile(account)
        return account

    async def _whole_account(self) -> AccountSnapshot:
        """The whole moomoo account: its US positions, and as cash everything
        else in its total assets (other currencies' cash included), so the
        equity matches moomoo's own total. Any unreadable number raises."""
        refresh_info = self._refresh_due("accinfo")
        total = await self._total_assets("USD", refresh=refresh_info)
        if refresh_info:
            self._refreshed("accinfo")
        refresh = self._refresh_due("positions")
        rows = await self._trade_call(
            "position_list_query",
            lambda ctx: ctx.position_list_query(
                trd_env=self._env, acc_id=self._acc_id, refresh_cache=refresh
            ),
        )
        if refresh:
            self._refreshed("positions")
        held: dict[str, tuple[Decimal, Decimal]] = {}
        held_value = Decimal(0)
        for _, row in rows.iterrows():
            code = str(row["code"])
            if not code.startswith("US."):
                continue
            qty = _number(row["qty"], "qty")
            if qty == 0:
                continue
            if qty < 0:
                raise MoomooError(f"short position in {code}; not supported")
            held_value += _number(row["market_val"], "market_val")
            cost = qty * _number(row["average_cost"], "average_cost")
            symbol = code.removeprefix("US.")
            old_qty, old_cost = held.get(symbol, (Decimal(0), Decimal(0)))
            held[symbol] = (old_qty + qty, old_cost + cost)
        positions = tuple(
            Position(symbol, qty, cost / qty)
            for symbol, (qty, cost) in sorted(held.items())
        )
        return AccountSnapshot(cash_usd=total - held_value, positions=positions)

    def _refresh_due(self, what: str) -> bool:
        last = self._refreshed_at.get(what)
        return last is None or self._clock.now() - last >= _REFRESH_EVERY

    def _refreshed(self, what: str) -> None:
        """Only a refresh that succeeded counts; a failed one is retried."""
        self._refreshed_at[what] = self._clock.now()

    async def _total_assets(self, currency: str, *, refresh: bool) -> Decimal:
        rows = await self._trade_call(
            "accinfo_query",
            lambda ctx: ctx.accinfo_query(
                trd_env=self._env,
                acc_id=self._acc_id,
                refresh_cache=refresh,
                currency=currency,
            ),
        )
        if len(rows) == 0:
            raise MoomooError("accinfo_query returned no account")
        return _number(rows.iloc[0]["total_assets"], "total_assets")

    async def list_cash_flows(self, day: date) -> Sequence[CashFlow] | None:
        """Deposits and withdrawals on ``day`` (its clearing date).

        moomoo's documentation says paper accounts cannot query cash flows, so
        SIMULATE answers None without asking. Other currencies are converted at
        moomoo's own rate now (total assets in USD over total assets in that
        currency), also for a flow from an earlier day read after a restart.
        """
        if self._env == _SIMULATE:
            return None
        rows = await self._trade_call(
            "get_acc_cash_flow",
            lambda ctx: ctx.get_acc_cash_flow(
                clearing_date=day.isoformat(), trd_env=self._env, acc_id=self._acc_id
            ),
        )
        flows: list[CashFlow] = []
        usd_per: dict[str, Decimal] = {}
        for _, row in rows.iterrows():
            flow_id = f"moomoo:{row['cashflow_id']}"
            kind = str(row["cashflow_type"])
            if not any(word in kind.lower() for word in _TRANSFER_WORDS):
                if flow_id not in self._ignored_flow_ids:
                    self._ignored_flow_ids.add(flow_id)
                    logger.info(
                        "moomoo cash flow %s of type %r counts as gain or loss",
                        flow_id,
                        kind,
                    )
                continue
            amount = _number(row["cashflow_amount"], "cashflow_amount")
            if str(row["cashflow_direction"]) == "OUT":
                amount = -abs(amount)
            currency = str(row["currency"]).upper()
            if currency not in usd_per:
                usd_per[currency] = await self._usd_per(currency)
            flows.append(
                CashFlow(flow_id, day, to_usd(amount, usd_per[currency]), kind)
            )
        return flows

    async def _usd_per(self, currency: str) -> Decimal:
        if currency == "USD":
            return Decimal(1)
        usd = await self._total_assets("USD", refresh=False)
        local = await self._total_assets(currency, refresh=False)
        if local <= 0 or usd == local:
            # Equal totals mean the account ignored the display currency (a
            # single-market account); no rate can be read from it.
            raise MoomooError(f"no moomoo rate from {currency} to USD")
        return usd / local

    async def _reconcile(self, account: AccountSnapshot) -> None:
        """Warn when moomoo holds less than the ledger says (at most once a minute)."""
        now = self._clock.now()
        if self._reconciled_at and now - self._reconciled_at < _RECONCILE_EVERY:
            return
        self._reconciled_at = now
        try:
            rows = await self._trade_call(
                "position_list_query",
                lambda ctx: ctx.position_list_query(
                    trd_env=self._env, acc_id=self._acc_id, refresh_cache=True
                ),
            )
        except Exception as error:
            logger.warning("could not compare with moomoo positions: %s", error)
            return
        held = {
            str(row["code"]).removeprefix("US."): _dec(row["qty"])
            for _, row in rows.iterrows()
        }
        for position in account.positions:
            actual = held.get(position.symbol, Decimal(0))
            if actual < position.qty:
                logger.warning(
                    "ledger holds %s %s but moomoo holds %s; check by hand",
                    position.qty,
                    position.symbol,
                    actual,
                )

    async def get_quote(self, symbol: str) -> Quote | None:
        if self._quote_ttl <= timedelta(0):
            return await self._fetch_one(symbol)
        now = self._clock.now()
        self._wanted[symbol] = now
        cached = self._quotes.get(symbol)
        if cached is not None and now - cached[0] < self._quote_ttl:
            return cached[1]
        for stale in [s for s, at in self._wanted.items() if now - at > _WANTED_FOR]:
            del self._wanted[stale]
        batch = [symbol, *(s for s in self._wanted if s != symbol)][:_BATCH_MAX]
        fetched = await self._fetch_many(batch)
        if fetched is None:
            if cached is not None and now - cached[0] < _STALE_FALLBACK:
                return cached[1]
            return None
        for name, quote in fetched.items():
            self._quotes[name] = (now, quote)
        if symbol in fetched:
            return fetched[symbol]
        quote = await self._fetch_one(symbol)
        if quote is not None:
            self._quotes[symbol] = (now, quote)
        return quote

    async def _fetch_many(self, symbols: list[str]) -> dict[str, Quote] | None:
        """One snapshot request for ``symbols``; None when the request failed.
        A symbol missing from the answer is simply absent."""
        codes = {_code(symbol): symbol for symbol in symbols}
        ret, data = await self._run(
            lambda: self._quote().get_market_snapshot(list(codes))
        )
        if ret != _RET_OK:
            logger.warning("no moomoo quotes for %s: %s", ",".join(symbols), data)
            return None
        quotes: dict[str, Quote] = {}
        for _, row in data.iterrows():
            symbol = codes.get(str(row.get("code")))
            if symbol is None:
                continue
            quote = _row_quote(symbol, row)
            if quote is not None:
                quotes[symbol] = quote
        return quotes

    async def _fetch_one(self, symbol: str) -> Quote | None:
        ret, data = await self._run(
            lambda: self._quote().get_market_snapshot([_code(symbol)])
        )
        if ret != _RET_OK or len(data) == 0:
            logger.warning("no moomoo quote for %s: %s", symbol, data)
            return None
        return _row_quote(symbol, data.iloc[0])

    async def get_next_earnings_date(self, symbol: str) -> date | None:
        return None if self._earnings is None else await self._earnings(symbol)

    # --- orders ---------------------------------------------------------------

    async def submit_order(
        self, order_id: str, intent: OrderIntent
    ) -> BrokerOrderUpdate:
        side = "BUY" if intent.side is Side.BUY else "SELL"
        qty = intent.qty
        notes: dict[str, str] = {}
        if intent.side is Side.SELL:
            held = await self._moomoo_holding(intent.symbol)
            if held is not None and held < qty:
                if held <= 0:
                    return BrokerOrderUpdate(
                        order_id,
                        OrderStatus.REJECTED,
                        (),
                        {"message": f"moomoo holds no {intent.symbol} to sell"},
                    )
                logger.warning(
                    "selling %s %s, not %s: moomoo holds less than the ledger",
                    held,
                    intent.symbol,
                    qty,
                )
                notes["capped_qty"] = str(held)
                qty = held
        ret, data = await self._run(
            lambda: self._trade().place_order(
                price=float(intent.limit_price_usd),
                qty=float(qty),
                code=_code(intent.symbol),
                trd_side=side,
                order_type="NORMAL",
                trd_env=self._env,
                acc_id=self._acc_id,
                remark=intent.decision_id[:_REMARK_MAX],
                time_in_force="DAY",
                fill_outside_rth=False,
            )
        )
        if ret != _RET_OK:
            # moomoo refused outright: the order does not exist there.
            return BrokerOrderUpdate(
                order_id, OrderStatus.REJECTED, (), {"message": str(data)}
            )
        broker_id = str(data.iloc[0]["order_id"])
        await self._store.save_broker_ref(order_id, broker_id)
        status = map_status(data.iloc[0].get("order_status", "SUBMITTED"))
        return BrokerOrderUpdate(
            order_id, status, (), {"broker_order_id": broker_id, **notes}
        )

    async def _moomoo_holding(self, symbol: str) -> Decimal | None:
        """What moomoo itself holds of ``symbol``; None when it cannot be read.

        A sell never asks for more: a manual sell in the moomoo app
        would otherwise turn the ledger's sell into a short. A failed read falls
        back to the ledger so a flaky query never blocks a guard stop.
        """
        try:
            rows = await self._trade_call(
                "position_list_query",
                lambda ctx: ctx.position_list_query(
                    trd_env=self._env, acc_id=self._acc_id, refresh_cache=True
                ),
            )
        except Exception as error:
            logger.warning("could not read moomoo positions: %s", error)
            return None
        held = Decimal(0)
        for _, row in rows.iterrows():
            if str(row["code"]).removeprefix("US.") == symbol:
                held += _dec(row["qty"])
        return held

    async def get_order(self, order_id: str) -> BrokerOrderUpdate | None:
        """The order as moomoo sees it, from today's list or, for an order from
        an earlier day, the order history. An order whose placement reply was
        lost has no saved moomoo id; it is found by the decision id in its
        remark, and the id is saved."""
        record = await self._store.get_order(order_id)
        if record is None:
            return None
        broker_id = await self._store.broker_ref(order_id)
        code = _code(record.symbol)
        today = await self._trade_call(
            "order_list_query",
            lambda ctx: ctx.order_list_query(
                order_id=broker_id or "",
                code=code,
                trd_env=self._env,
                acc_id=self._acc_id,
                refresh_cache=True,
            ),
        )
        row = await self._pick(order_id, broker_id, record.decision_id, today)
        if row is None:
            start = (record.created_at - timedelta(days=1)).date().isoformat()
            end = self._clock.now().date().isoformat()
            history = await self._trade_call(
                "history_order_list_query",
                lambda ctx: ctx.history_order_list_query(
                    code=code,
                    start=start,
                    end=end,
                    trd_env=self._env,
                    acc_id=self._acc_id,
                ),
            )
            row = await self._pick(order_id, broker_id, record.decision_id, history)
        if row is None:
            return None
        found = str(row["order_id"])
        if broker_id is None:
            await self._store.save_broker_ref(order_id, found)
        return await self._update(order_id, found, row)

    async def _pick(
        self, order_id: str, broker_id: str | None, decision_id: str, rows: Any
    ) -> Any:
        """Our row: by saved moomoo id, else the newest unclaimed remark match."""
        if len(rows) == 0:
            return None
        if broker_id is not None:
            mine = rows[rows["order_id"].astype(str) == broker_id]
            return None if len(mine) == 0 else mine.iloc[0]
        if "remark" not in rows.columns:
            return None
        candidates = rows[rows["remark"] == decision_id[:_REMARK_MAX]]
        if "create_time" in candidates.columns:
            candidates = candidates.sort_values("create_time", ascending=False)
        for _, row in candidates.iterrows():
            owner = await self._store.owner_of_broker_order(str(row["order_id"]))
            if owner is None or owner == order_id:
                return row
        return None

    async def cancel_order(self, order_id: str) -> BrokerOrderUpdate:
        broker_id = await self._store.broker_ref(order_id)
        if broker_id is None:
            raise MoomooError(f"no moomoo order for {order_id}")
        await self._trade_call(
            "modify_order",
            lambda ctx: ctx.modify_order(
                "CANCEL", broker_id, 0, 0, trd_env=self._env, acc_id=self._acc_id
            ),
        )
        update = await self.get_order(order_id)
        if update is None:
            return BrokerOrderUpdate(
                order_id, OrderStatus.UNCERTAIN, (), {"broker_order_id": broker_id}
            )
        return update

    async def _update(
        self, order_id: str, broker_id: str, row: Any
    ) -> BrokerOrderUpdate:
        """Status plus fills: this reads only the cumulative filled
        quantity and average price, so a new fill is the difference from the
        fills already recorded. The fill id names the cumulative quantity, so
        a repeated poll inserts nothing new."""
        dealt = _dec(row["dealt_qty"])
        recorded = await self._store.list_fills(order_id)
        recorded_qty = sum((f.qty for f in recorded), Decimal(0))
        fills: tuple[Fill, ...] = ()
        if dealt > recorded_qty:
            recorded_value = sum((f.qty * f.price_usd for f in recorded), Decimal(0))
            new_qty = dealt - recorded_qty
            price = (_dec(row["dealt_avg_price"]) * dealt - recorded_value) / new_qty
            fills = (
                Fill(
                    fill_id=f"{broker_id}:{dealt}",
                    order_id=order_id,
                    qty=new_qty,
                    price_usd=price,
                    filled_at=self._clock.now(),
                ),
            )
        return BrokerOrderUpdate(
            order_id,
            map_status(row["order_status"]),
            fills,
            {"broker_order_id": broker_id, "moomoo_status": str(row["order_status"])},
        )


_NEVER = datetime(1970, 1, 1, tzinfo=UTC)
"""The time given to a quote that cannot be traded on (suspended or undated)."""


def _row_quote(symbol: str, row: Any) -> Quote | None:
    price = _dec(row["last_price"])
    if price <= 0:
        return None
    as_of = _snapshot_time(row.get("update_time"))
    if bool(row.get("suspension", False)) or as_of is None:
        # Final review I2: keep the price so the holding can still be
        # valued (other symbols' stops must not stall), but stamp it so old
        # that any order in this symbol is refused as stale.
        logger.warning("moomoo quote for %s is suspended or undated", symbol)
        as_of = _NEVER
    return Quote(symbol=symbol, price_usd=price, as_of=as_of)


def _snapshot_time(raw: object) -> datetime | None:
    """The snapshot's own time (US quotes are stamped in New York time), so the
    risk check sees how old the price really is."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        stamped = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    if stamped.tzinfo is not None:
        return stamped
    return stamped.replace(tzinfo=NEW_YORK)
