import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import aiosqlite
import pytest

from core.clock import NEW_YORK
from core.domain import (
    AccountSnapshot,
    Fill,
    OrderSource,
    OrderStatus,
    Rating,
    Side,
)
from mcp_servers.broker.risk import RejectCode, Rejection, RiskDecision
from mcp_servers.broker.state import RiskState
from mcp_servers.broker.store import OrderRecord, TradingStore
from tests.broker.conftest import make_intent, position

T0 = datetime(2026, 11, 18, 20, 0, tzinfo=UTC)
FIRST_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "mcp_servers"
    / "broker"
    / "migrations"
    / "001_init.sql"
)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "nested" / "trading.db"


@pytest.fixture
async def store(db_path: Path) -> AsyncIterator[TradingStore]:
    opened = await TradingStore.open(db_path)
    yield opened
    await opened.close()


def _order(
    order_id: str = "order-1",
    *,
    decision_id: str = "decision-1",
    status: OrderStatus = OrderStatus.SUBMITTING,
    rejections: tuple[Rejection, ...] = (),
) -> OrderRecord:
    return OrderRecord(
        order_id=order_id,
        decision_id=decision_id,
        symbol="NVDA",
        side=Side.BUY,
        qty=Decimal("2"),
        limit_price_usd=Decimal("180.25"),
        rating=Rating.BUY,
        source=OrderSource.EXECUTION,
        status=status,
        rejections=rejections,
        created_at=T0,
        updated_at=T0,
    )


async def _scalar(path: Path, sql: str) -> object:
    async with aiosqlite.connect(path) as db, db.execute(sql) as cursor:
        row = await cursor.fetchone()
        assert row is not None
        return row[0]


async def test_open_applies_migrations_once(db_path: Path) -> None:
    first = await TradingStore.open(db_path)
    await first.close()
    second = await TradingStore.open(db_path)
    await second.close()
    assert await _scalar(db_path, "SELECT COUNT(*) FROM schema_migrations") == 6


async def test_open_enables_wal(store: TradingStore, db_path: Path) -> None:
    assert await _scalar(db_path, "PRAGMA journal_mode") == "wal"


async def test_risk_state_absent_initially(store: TradingStore) -> None:
    assert await store.load_risk_state() is None


async def test_risk_state_round_trip_preserves_decimal_precision(
    store: TradingStore,
) -> None:
    state = RiskState(
        trading_date=date(2026, 11, 18),
        day_baseline_equity_usd=Decimal("10000.0001"),
        peak_equity_usd=Decimal("10500.12"),
        last_equity_usd=Decimal("10321.5"),
        opening_orders_today=3,
        is_daily_loss_halted=True,
        is_drawdown_halted=False,
    )
    await store.save_risk_state(state)
    await store.save_risk_state(state)
    assert await store.load_risk_state() == state


async def test_order_round_trip_and_status_history(store: TradingStore) -> None:
    await store.insert_order(_order())
    later = T0 + timedelta(seconds=2)
    await store.update_order_status(
        "order-1", OrderStatus.FILLED, later, {"broker_id": "x"}
    )
    loaded = await store.get_order("order-1")
    assert loaded == replace(_order(), status=OrderStatus.FILLED, updated_at=later)
    history = await store.status_history("order-1")
    assert [status for status, _ in history] == [
        OrderStatus.SUBMITTING,
        OrderStatus.FILLED,
    ]


async def test_rejections_round_trip(store: TradingStore) -> None:
    rejection = Rejection(RejectCode.CASH_FLOOR, "too little cash")
    await store.insert_order(
        _order(status=OrderStatus.REJECTED, rejections=(rejection,))
    )
    loaded = await store.get_order("order-1")
    assert loaded is not None
    assert loaded.rejections == (rejection,)


async def test_get_order_missing_returns_none(store: TradingStore) -> None:
    assert await store.get_order("nope") is None


async def test_find_active_order_ignores_rejected_and_cancelled(
    store: TradingStore,
) -> None:
    await store.insert_order(_order("o-rejected", status=OrderStatus.REJECTED))
    await store.insert_order(_order("o-cancelled", status=OrderStatus.CANCELLED))
    assert await store.find_active_order_by_decision("decision-1") is None
    await store.insert_order(_order("o-uncertain", status=OrderStatus.UNCERTAIN))
    active = await store.find_active_order_by_decision("decision-1")
    assert active is not None
    assert active.order_id == "o-uncertain"


async def test_list_orders_filters_by_status(store: TradingStore) -> None:
    await store.insert_order(_order("o-1", status=OrderStatus.FILLED))
    await store.insert_order(
        _order("o-2", decision_id="d-2", status=OrderStatus.SUBMITTED)
    )
    assert [o.order_id for o in await store.list_orders()] == ["o-1", "o-2"]
    submitted = await store.list_orders(OrderStatus.SUBMITTED)
    assert [o.order_id for o in submitted] == ["o-2"]


async def test_insert_fills_is_idempotent(store: TradingStore) -> None:
    await store.insert_order(_order())
    fill = Fill(
        fill_id="f-1",
        order_id="order-1",
        qty=Decimal("2"),
        price_usd=Decimal("180.10"),
        filled_at=T0,
    )
    await store.insert_fills([fill])
    await store.insert_fills([fill])
    assert await store.list_fills("order-1") == [fill]


async def test_last_stop_out_returns_latest_day(store: TradingStore) -> None:
    assert await store.last_stop_out("NVDA") is None
    await store.record_stop_out("NVDA", date(2026, 11, 10))
    await store.record_stop_out("NVDA", date(2026, 11, 17))
    await store.record_stop_out("AAPL", date(2026, 11, 18))
    assert await store.last_stop_out("NVDA") == date(2026, 11, 17)


async def test_risk_event_and_snapshot_are_written(
    store: TradingStore, db_path: Path
) -> None:
    decision = RiskDecision((Rejection(RejectCode.STOP_FILE, "stop"),))
    await store.insert_risk_event(T0, make_intent(), decision)
    account = AccountSnapshot(
        cash_usd=Decimal("9100"), positions=(position("NVDA", "5", "170"),)
    )
    await store.insert_account_snapshot(T0, account, Decimal("10000"), Decimal("0"))
    assert await _scalar(db_path, "SELECT COUNT(*) FROM risk_events") == 1
    assert await _scalar(db_path, "SELECT is_approved FROM risk_events") == 0
    assert await _scalar(db_path, "SELECT equity_usd FROM account_snapshots") == (
        "10000"
    )


async def test_stored_times_are_utc(store: TradingStore, db_path: Path) -> None:
    local_time = T0.astimezone(NEW_YORK)
    await store.insert_order(
        replace(_order(), created_at=local_time, updated_at=local_time)
    )
    loaded = await store.get_order("order-1")
    assert loaded is not None
    assert loaded.created_at == T0
    assert loaded.created_at.tzinfo == UTC
    raw = await _scalar(db_path, "SELECT created_at_utc FROM orders")
    assert raw == "2026-11-18T20:00:00+00:00"


async def test_migration_002_backfills_last_equity_from_baseline(
    db_path: Path,
) -> None:
    first_script = await asyncio.to_thread(FIRST_MIGRATION.read_text, "utf-8")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(db_path) as db:
        await db.executescript(first_script)
        await db.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
        await db.execute("INSERT INTO schema_migrations VALUES ('001_init')")
        await db.execute(
            "INSERT INTO risk_state VALUES "
            "(1, '2026-11-17', '9876.5', '10000', 2, 0, 0)"
        )
        await db.commit()
    store = await TradingStore.open(db_path)
    state = await store.load_risk_state()
    await store.close()
    assert state is not None
    assert state.last_equity_usd == Decimal("9876.5")
