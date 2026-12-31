from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from core.calendar import TradingCalendar
from core.clock import FixedClock
from core.domain import (
    AccountSnapshot,
    OrderSource,
    Position,
    Quote,
    Rating,
    Side,
)
from core.settings import BrokerSettings, RiskSettings, UniverseSettings
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.risk import OrderIntent, PendingOrder, RiskContext
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.state import RiskState, initial_state
from mcp_servers.broker.store import TradingStore

NOW = datetime(2026, 11, 18, 20, 0, tzinfo=UTC)  # 15:00 in New York

DEFAULT_PRICES = {
    "AAPL": "230",
    "MSFT": "480",
    "NVDA": "180",
    "SPY": "680",
    "QQQ": "610",
    "SH": "38",
    "PSQ": "33",
}

ContextFactory = Callable[..., RiskContext]


def make_intent(
    *,
    symbol: str = "NVDA",
    side: Side = Side.BUY,
    qty: str = "1",
    limit: str = "180",
    rating: Rating = Rating.BUY,
    source: OrderSource = OrderSource.EXECUTION,
    decision_id: str = "decision-1",
) -> OrderIntent:
    return OrderIntent(
        decision_id=decision_id,
        symbol=symbol,
        side=side,
        qty=Decimal(qty),
        limit_price_usd=Decimal(limit),
        rating=rating,
        source=source,
    )


def pending(symbol: str, side: Side, qty: str, limit: str) -> PendingOrder:
    return PendingOrder(
        symbol=symbol, side=side, qty=Decimal(qty), limit_price_usd=Decimal(limit)
    )


def position(symbol: str, qty: str, avg_cost: str) -> Position:
    return Position(symbol=symbol, qty=Decimal(qty), avg_cost_usd=Decimal(avg_cost))


@pytest.fixture
def make_context(risk: RiskSettings, universe: UniverseSettings) -> ContextFactory:
    def factory(
        *,
        cash: str = "10000",
        positions: tuple[Position, ...] = (),
        prices: Mapping[str, str] | None = None,
        quote_age_s: float = 0,
        missing_quotes: tuple[str, ...] = (),
        state: RiskState | None = None,
        trading_days_to_earnings: int | None = None,
        trading_days_since_stop_out: int | None = None,
        is_stop_file_present: bool = False,
        allow_fractional_shares: bool = False,
        risk_settings: RiskSettings | None = None,
        pending_orders: tuple[PendingOrder, ...] = (),
    ) -> RiskContext:
        price_table = dict(DEFAULT_PRICES) | dict(prices or {})
        as_of = NOW - timedelta(seconds=quote_age_s)
        quotes = {
            symbol: Quote(symbol=symbol, price_usd=Decimal(price), as_of=as_of)
            for symbol, price in price_table.items()
            if symbol not in missing_quotes
        }
        account = AccountSnapshot(cash_usd=Decimal(cash), positions=positions)
        equity = account.cash_usd + sum(
            (p.qty * Decimal(price_table[p.symbol]) for p in positions), Decimal(0)
        )
        return RiskContext(
            now=NOW,
            account=account,
            quotes=quotes,
            equity_usd=equity,
            state=state or initial_state(NOW.date(), equity),
            universe=universe,
            risk=risk_settings or risk,
            trading_days_to_earnings=trading_days_to_earnings,
            trading_days_since_stop_out=trading_days_since_stop_out,
            is_stop_file_present=is_stop_file_present,
            allow_fractional_shares=allow_fractional_shares,
            pending_orders=pending_orders,
        )

    return factory


# --- a BrokerService on the fake adapter (shared by the service tests) ----------


@pytest.fixture(scope="module")
def calendar() -> TradingCalendar:
    return TradingCalendar()


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(NOW)


@pytest.fixture
def adapter(broker_settings: BrokerSettings, clock: FixedClock) -> FakeAdapter:
    assert broker_settings.fake is not None
    fake = broker_settings.fake.model_copy(
        update={"earnings_dates": {"MSFT": date(2026, 11, 20)}}
    )
    return FakeAdapter(fake, clock)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "trading.db"


@pytest.fixture
def stop_file(tmp_path: Path) -> Path:
    return tmp_path / "STOP"


ServiceFactory = Callable[..., Awaitable[BrokerService]]


@pytest.fixture
async def make_service(
    adapter: FakeAdapter,
    db_path: Path,
    calendar: TradingCalendar,
    clock: FixedClock,
    universe: UniverseSettings,
    risk: RiskSettings,
    broker_settings: BrokerSettings,
    stop_file: Path,
) -> AsyncIterator[ServiceFactory]:
    stores: list[TradingStore] = []

    async def factory(settings: BrokerSettings | None = None) -> BrokerService:
        store = await TradingStore.open(db_path)
        stores.append(store)
        return BrokerService(
            adapter=adapter,
            store=store,
            calendar=calendar,
            clock=clock,
            universe=universe,
            risk=risk,
            broker=settings or broker_settings,
            stop_file=stop_file,
        )

    yield factory
    for store in stores:
        await store.close()
