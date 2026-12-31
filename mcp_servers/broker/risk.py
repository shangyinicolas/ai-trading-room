"""Hard risk checks run inside place_order.

Every check is a pure function of the order and a context the gateway builds
itself. Any error while checking rejects the order: the gateway fails closed.
Order amounts are always valued at the limit price.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from core.domain import AccountSnapshot, AssetClass, OrderSource, Quote, Rating, Side
from core.settings import RiskSettings, UniverseSettings
from mcp_servers.broker.state import RiskState
from sizing.targets import max_weight_pct

logger = logging.getLogger(__name__)

_QTY_AND_PRICE_STEP = Decimal("0.0001")


class RejectCode(StrEnum):
    INVALID_ORDER = "invalid_order"
    NOT_IN_UNIVERSE = "not_in_universe"
    NO_POSITION_TO_SELL = "no_position_to_sell"
    SELL_EXCEEDS_POSITION = "sell_exceeds_position"
    FRACTIONAL_NOT_ALLOWED = "fractional_not_allowed"
    QUOTE_MISSING = "quote_missing"
    QUOTE_STALE = "quote_stale"
    LIMIT_DEVIATION = "limit_deviation"
    POSITION_CAP = "position_cap"
    STOCKS_TOTAL_CAP = "stocks_total_cap"
    CASH_FLOOR = "cash_floor"
    EARNINGS_BLACKOUT = "earnings_blackout"
    ADD_TO_LOSING_POSITION = "add_to_losing_position"
    COOLDOWN = "cooldown"
    MAX_POSITIONS = "max_positions"
    INVERSE_TOTAL_CAP = "inverse_total_cap"
    NET_SHORT = "net_short"
    MAX_OPENING_ORDERS = "max_opening_orders"
    DAILY_LOSS_HALT = "daily_loss_halt"
    DRAWDOWN_HALT = "drawdown_halt"
    STOP_FILE = "stop_file"
    GUARD_BUY_FORBIDDEN = "guard_buy_forbidden"
    DUPLICATE_DECISION = "duplicate_decision"
    ORDER_UNCERTAIN = "order_uncertain"
    CONTEXT_UNAVAILABLE = "context_unavailable"
    BROKER_ERROR = "broker_error"
    INTERNAL_ERROR = "internal_error"


@dataclass(frozen=True)
class Rejection:
    code: RejectCode
    message: str


@dataclass(frozen=True)
class RiskDecision:
    rejections: tuple[Rejection, ...]

    @property
    def is_approved(self) -> bool:
        return not self.rejections


@dataclass(frozen=True)
class OrderIntent:
    decision_id: str
    symbol: str
    side: Side
    qty: Decimal
    limit_price_usd: Decimal
    rating: Rating
    source: OrderSource


@dataclass(frozen=True)
class PendingOrder:
    """An order the gateway sent that has not reached a final state."""

    symbol: str
    side: Side
    qty: Decimal
    limit_price_usd: Decimal


@dataclass(frozen=True)
class RiskContext:
    """Everything the checks may look at, assembled by the gateway.

    ``equity_usd`` is the effective equity (capped by virtual capital). The two
    trading-day counts refer to the order's symbol only. ``pending_orders`` are
    open or unconfirmed orders; checks treat them as filled at their limit so
    resting orders cannot add up past a limit.
    """

    now: datetime
    account: AccountSnapshot
    quotes: Mapping[str, Quote]
    equity_usd: Decimal
    state: RiskState
    universe: UniverseSettings
    risk: RiskSettings
    trading_days_to_earnings: int | None
    trading_days_since_stop_out: int | None
    is_stop_file_present: bool
    allow_fractional_shares: bool
    pending_orders: tuple[PendingOrder, ...]


class _InvalidField(ValueError):
    pass


def parse_order_intent(raw: Mapping[str, object]) -> OrderIntent | Rejection:
    """Validate untrusted tool input into an OrderIntent.

    Numbers must arrive as strings so they never pass through float.
    """
    try:
        decision_id = _text(raw, "decision_id").strip()
        if not decision_id:
            raise _InvalidField("decision_id is empty")
        symbol = _text(raw, "symbol").strip().upper()
        if not symbol or not symbol.replace(".", "").isalnum():
            raise _InvalidField(f"bad symbol {symbol!r}")
        source_raw = raw.get("source", OrderSource.EXECUTION.value)
        return OrderIntent(
            decision_id=decision_id,
            symbol=symbol,
            side=Side(_text(raw, "side")),
            qty=_positive_decimal(raw, "qty"),
            limit_price_usd=_positive_decimal(raw, "limit_price_usd"),
            rating=Rating(_text(raw, "rating")),
            source=OrderSource(_as_text("source", source_raw)),
        )
    except (_InvalidField, ValueError) as error:
        return Rejection(RejectCode.INVALID_ORDER, str(error))


def _text(raw: Mapping[str, object], key: str) -> str:
    if key not in raw:
        raise _InvalidField(f"missing {key}")
    return _as_text(key, raw[key])


def _as_text(key: str, value: object) -> str:
    if not isinstance(value, str):
        raise _InvalidField(f"{key} must be a string")
    return value


def _positive_decimal(raw: Mapping[str, object], key: str) -> Decimal:
    text = _text(raw, key)
    try:
        value = Decimal(text)
        if not value.is_finite() or value <= 0:
            raise _InvalidField(f"{key} must be a positive number, got {text!r}")
        if value != value.quantize(_QTY_AND_PRICE_STEP):
            raise _InvalidField(f"{key} has more than 4 decimal places: {text!r}")
    except InvalidOperation as error:
        raise _InvalidField(f"{key} is not a usable number: {text!r}") from error
    return value


def evaluate_order(intent: OrderIntent, ctx: RiskContext) -> RiskDecision:
    """Run every check and return all the reasons the order fails, if any."""
    try:
        rejections = tuple(
            rejection
            for check in _CHECKS
            if (rejection := check(intent, ctx)) is not None
        )
    except Exception:
        logger.exception("risk check crashed for decision %s", intent.decision_id)
        return RiskDecision(
            (Rejection(RejectCode.INTERNAL_ERROR, "risk check failed; order refused"),)
        )
    return RiskDecision(rejections)


# --- helpers ------------------------------------------------------------------


def _held_qty(ctx: RiskContext, symbol: str) -> Decimal:
    position = ctx.account.position(symbol)
    return Decimal(0) if position is None else position.qty


def _order_value_usd(intent: OrderIntent) -> Decimal:
    return intent.qty * intent.limit_price_usd


def _pending_qty(ctx: RiskContext, symbol: str, side: Side) -> Decimal:
    return sum(
        (p.qty for p in ctx.pending_orders if p.symbol == symbol and p.side is side),
        Decimal(0),
    )


def _pending_buy_value_usd(ctx: RiskContext, symbol: str | None = None) -> Decimal:
    """Value at limit of resting buys, for one symbol or all of them."""
    return sum(
        (
            p.qty * p.limit_price_usd
            for p in ctx.pending_orders
            if p.side is Side.BUY and (symbol is None or p.symbol == symbol)
        ),
        Decimal(0),
    )


# --- order-level checks -----------------------------------------


def _check_universe(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.side is Side.BUY:
        if not ctx.universe.is_buyable(intent.symbol):
            return Rejection(
                RejectCode.NOT_IN_UNIVERSE,
                f"{intent.symbol} is not in the candidate pool or inverse whitelist",
            )
        return None
    held = _held_qty(ctx, intent.symbol)
    if held <= 0:
        return Rejection(
            RejectCode.NO_POSITION_TO_SELL, f"no {intent.symbol} position to sell"
        )
    sellable = held - _pending_qty(ctx, intent.symbol, Side.SELL)
    if intent.qty > sellable:
        return Rejection(
            RejectCode.SELL_EXCEEDS_POSITION,
            f"selling {intent.qty} {intent.symbol} but only {sellable} of {held} "
            "held is not already in open sell orders",
        )
    return None


def _check_fractional(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if ctx.allow_fractional_shares or intent.qty == intent.qty.to_integral_value():
        return None
    return Rejection(
        RejectCode.FRACTIONAL_NOT_ALLOWED,
        f"fractional quantity {intent.qty} is not allowed",
    )


_FUTURE_TOLERANCE_S = 5
"""Clock skew allowed between the broker's quote time and ours."""


def _check_quote(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    quote = ctx.quotes.get(intent.symbol)
    if quote is None:
        return Rejection(RejectCode.QUOTE_MISSING, f"no quote for {intent.symbol}")
    age_s = (ctx.now - quote.as_of).total_seconds()
    if age_s < -_FUTURE_TOLERANCE_S:
        return Rejection(
            RejectCode.QUOTE_STALE,
            f"{intent.symbol} quote is stamped {-age_s:.0f}s in the future",
        )
    if age_s > ctx.risk.quote_max_age_s:
        return Rejection(
            RejectCode.QUOTE_STALE,
            f"{intent.symbol} quote is {age_s:.0f}s old "
            f"(limit {ctx.risk.quote_max_age_s}s)",
        )
    return None


def _check_limit_deviation(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    quote = ctx.quotes.get(intent.symbol)
    if quote is None:
        return None
    deviation_pct = abs(intent.limit_price_usd - quote.price_usd) / quote.price_usd
    if deviation_pct > ctx.risk.limit_price_max_deviation_pct:
        return Rejection(
            RejectCode.LIMIT_DEVIATION,
            f"limit {intent.limit_price_usd} is {deviation_pct:.2%} from quote "
            f"{quote.price_usd}",
        )
    return None


def _check_position_cap(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.side is not Side.BUY:
        return None
    asset_class = ctx.universe.asset_class(intent.symbol)
    quote = ctx.quotes.get(intent.symbol)
    if asset_class is None or quote is None:
        return None
    cap_pct = (
        ctx.universe.core.strong_weight_pct
        if ctx.universe.is_core(intent.symbol)
        else max_weight_pct(asset_class, ctx.risk)
    )
    cap_usd = cap_pct * ctx.equity_usd
    value_after_usd = (
        _held_qty(ctx, intent.symbol) * quote.price_usd
        + _pending_buy_value_usd(ctx, intent.symbol)
        + _order_value_usd(intent)
    )
    if value_after_usd > cap_usd:
        return Rejection(
            RejectCode.POSITION_CAP,
            f"{intent.symbol} would be {value_after_usd} USD, above its cap "
            f"of {cap_usd} USD",
        )
    return None


def _check_stocks_total(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    """The core ETF and the stocks share the account; neither may crowd out the
    other."""
    cap_pct = ctx.risk.stocks_total_max_pct
    if (
        cap_pct >= 1
        or intent.side is not Side.BUY
        or not _counts_as_stock(ctx, intent.symbol)
    ):
        return None
    total_usd = _order_value_usd(intent)
    for held in ctx.account.positions:
        if _counts_as_stock(ctx, held.symbol):
            total_usd += held.qty * ctx.quotes[held.symbol].price_usd
    for order in ctx.pending_orders:
        if order.side is Side.BUY and _counts_as_stock(ctx, order.symbol):
            total_usd += order.qty * order.limit_price_usd
    cap_usd = cap_pct * ctx.equity_usd
    if total_usd > cap_usd:
        return Rejection(
            RejectCode.STOCKS_TOTAL_CAP,
            f"stocks would total {total_usd} USD, above their cap of {cap_usd} USD",
        )
    return None


def _counts_as_stock(ctx: RiskContext, symbol: str) -> bool:
    """Everything but the core ETF and the inverse ETFs, sector ETFs included."""
    return (
        not ctx.universe.is_core(symbol)
        and ctx.universe.asset_class(symbol) is not AssetClass.INVERSE_ETF
    )


def _check_cash_floor(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.side is not Side.BUY:
        return None
    # Old design 7.2.1: only Buy-rated openings may spend the reserve layer.
    floor_pct = ctx.risk.cash_hard_floor_pct
    if intent.rating is not Rating.BUY:
        floor_pct += ctx.risk.cash_reserve_pct
    floor_usd = floor_pct * ctx.equity_usd
    cash_after_usd = (
        ctx.account.cash_usd - _pending_buy_value_usd(ctx) - _order_value_usd(intent)
    )
    if cash_after_usd < floor_usd:
        return Rejection(
            RejectCode.CASH_FLOOR,
            f"cash would fall to {cash_after_usd} USD, below the floor of "
            f"{floor_usd} USD for a {intent.rating} rating",
        )
    return None


def _check_earnings(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    days = ctx.trading_days_to_earnings
    if intent.side is not Side.BUY or days is None:
        return None
    if days <= ctx.risk.earnings_blackout_trading_days:
        return Rejection(
            RejectCode.EARNINGS_BLACKOUT,
            f"{intent.symbol} reports earnings in {days} trading days",
        )
    return None


def _check_losing_add(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    position = ctx.account.position(intent.symbol)
    quote = ctx.quotes.get(intent.symbol)
    if intent.side is not Side.BUY or position is None or quote is None:
        return None
    if ctx.universe.is_core(intent.symbol):
        return None  # its weight follows the market's trend, not its own cost
    if quote.price_usd < position.avg_cost_usd:
        return Rejection(
            RejectCode.ADD_TO_LOSING_POSITION,
            f"{intent.symbol} trades at {quote.price_usd}, below the average cost "
            f"{position.avg_cost_usd}",
        )
    return None


def _check_cooldown(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    days = ctx.trading_days_since_stop_out
    if intent.side is not Side.BUY or days is None:
        return None
    if days < ctx.risk.stop_out_cooldown_trading_days:
        return Rejection(
            RejectCode.COOLDOWN,
            f"{intent.symbol} was stopped out {days} trading days ago",
        )
    return None


# --- account-level checks --------------------------------


def _check_max_positions(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.side is not Side.BUY or ctx.universe.is_core(intent.symbol):
        return None
    symbols = {p.symbol for p in ctx.account.positions if p.qty > 0} | {
        p.symbol for p in ctx.pending_orders if p.side is Side.BUY
    }
    symbols = {s for s in symbols if not ctx.universe.is_core(s)}
    if intent.symbol in symbols:
        return None
    if len(symbols) >= ctx.risk.max_positions:
        return Rejection(
            RejectCode.MAX_POSITIONS,
            f"already holding or buying {len(symbols)} symbols "
            f"(limit {ctx.risk.max_positions})",
        )
    return None


def _exposures_after_usd(
    intent: OrderIntent, ctx: RiskContext
) -> tuple[Decimal, Decimal]:
    """(long, inverse) exposure after a buy, erring toward the stricter answer.

    Held positions are valued at quote, open and new buys at their limit.
    Resting sells of longs are taken off the long side; resting sells of inverse
    ETFs are not taken off, since they may never fill. Symbols unknown to the
    universe count as long stock exposure.
    """
    long_usd = Decimal(0)
    inverse_usd = Decimal(0)

    def add(symbol: str, value_usd: Decimal) -> None:
        nonlocal long_usd, inverse_usd
        if ctx.universe.asset_class(symbol) is AssetClass.INVERSE_ETF:
            inverse_usd += value_usd
        else:
            long_usd += value_usd

    for held in ctx.account.positions:
        add(held.symbol, held.qty * ctx.quotes[held.symbol].price_usd)
    for order in ctx.pending_orders:
        if order.side is Side.BUY:
            add(order.symbol, order.qty * order.limit_price_usd)
        elif ctx.universe.asset_class(order.symbol) is not AssetClass.INVERSE_ETF:
            long_usd -= order.qty * order.limit_price_usd
    add(intent.symbol, _order_value_usd(intent))
    return long_usd, inverse_usd


def _is_inverse_buy(intent: OrderIntent, ctx: RiskContext) -> bool:
    return (
        intent.side is Side.BUY
        and ctx.universe.asset_class(intent.symbol) is AssetClass.INVERSE_ETF
    )


def _check_inverse_total(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if not _is_inverse_buy(intent, ctx):
        return None
    _, inverse_usd = _exposures_after_usd(intent, ctx)
    cap_usd = ctx.risk.inverse_etf_total_max_pct * ctx.equity_usd
    if inverse_usd > cap_usd:
        return Rejection(
            RejectCode.INVERSE_TOTAL_CAP,
            f"inverse ETFs would total {inverse_usd} USD, above {cap_usd} USD",
        )
    return None


def _check_net_long(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if not _is_inverse_buy(intent, ctx):
        return None
    long_usd, inverse_usd = _exposures_after_usd(intent, ctx)
    if long_usd - inverse_usd < 0:
        return Rejection(
            RejectCode.NET_SHORT,
            f"inverse exposure {inverse_usd} USD would exceed long exposure "
            f"{long_usd} USD",
        )
    return None


def _check_opening_orders(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.side is not Side.BUY:
        return None
    if ctx.state.opening_orders_today >= ctx.risk.max_opening_orders_per_day:
        return Rejection(
            RejectCode.MAX_OPENING_ORDERS,
            f"{ctx.state.opening_orders_today} opening orders already today "
            f"(limit {ctx.risk.max_opening_orders_per_day})",
        )
    return None


def _check_daily_loss_halt(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.side is Side.BUY and ctx.state.is_daily_loss_halted:
        return Rejection(
            RejectCode.DAILY_LOSS_HALT, "daily loss limit reached; no new buys today"
        )
    return None


def _check_drawdown_halt(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.side is Side.BUY and ctx.state.is_drawdown_halted:
        return Rejection(
            RejectCode.DRAWDOWN_HALT,
            "drawdown limit reached; buying halted until manually cleared",
        )
    return None


def _check_stop_file(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.side is Side.BUY and ctx.is_stop_file_present:
        return Rejection(RejectCode.STOP_FILE, "STOP file present; no new buys")
    return None


def _check_guard_source(intent: OrderIntent, ctx: RiskContext) -> Rejection | None:
    if intent.source is OrderSource.GUARD and intent.side is Side.BUY:
        return Rejection(
            RejectCode.GUARD_BUY_FORBIDDEN, "the guard may only reduce positions"
        )
    return None


_CHECKS: tuple[Callable[[OrderIntent, RiskContext], Rejection | None], ...] = (
    _check_universe,
    _check_fractional,
    _check_quote,
    _check_limit_deviation,
    _check_position_cap,
    _check_stocks_total,
    _check_cash_floor,
    _check_earnings,
    _check_losing_add,
    _check_cooldown,
    _check_max_positions,
    _check_inverse_total,
    _check_net_long,
    _check_opening_orders,
    _check_daily_loss_halt,
    _check_drawdown_halt,
    _check_stop_file,
    _check_guard_source,
)
