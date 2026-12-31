from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from core.domain import Fill, OrderSource, OrderStatus, Rating, Side
from mcp_servers.broker.store import OrderRecord, Trade, TradingStore

NOW = datetime(2026, 11, 18, 15, 0, tzinfo=UTC)


def _order(order_id: str, symbol: str, side: Side) -> OrderRecord:
    return OrderRecord(
        order_id=order_id,
        decision_id=f"d-{order_id}",
        symbol=symbol,
        side=side,
        qty=Decimal(2),
        limit_price_usd=Decimal(100),
        rating=Rating.BUY,
        source=OrderSource.EXECUTION,
        status=OrderStatus.FILLED,
        rejections=(),
        created_at=NOW,
        updated_at=NOW,
    )


async def test_broker_ref_round_trip_survives_reopen(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    await store.insert_order(_order("o-1", "NVDA", Side.BUY))
    await store.save_broker_ref("o-1", "123456")
    await store.close()
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        assert await store.broker_ref("o-1") == "123456"
        assert await store.broker_ref("o-2") is None
    finally:
        await store.close()


async def test_list_trades_joins_side_and_symbol(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        await store.insert_order(_order("o-1", "NVDA", Side.BUY))
        await store.insert_order(_order("o-2", "NVDA", Side.SELL))
        await store.insert_fills(
            [
                Fill("f-2", "o-2", Decimal(1), Decimal(110), NOW + timedelta(hours=1)),
                Fill("f-1", "o-1", Decimal(2), Decimal(100), NOW),
            ]
        )
        trades = await store.list_trades()
    finally:
        await store.close()
    assert trades == [
        Trade("NVDA", Side.BUY, Decimal(2), Decimal(100), NOW, "o-1"),
        Trade(
            "NVDA", Side.SELL, Decimal(1), Decimal(110), NOW + timedelta(hours=1), "o-2"
        ),
    ]
