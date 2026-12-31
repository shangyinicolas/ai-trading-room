from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from core.clock import FixedClock
from core.domain import Fill, OrderSource, OrderStatus, Rating, Side
from mcp_servers.broker.moomoo import MoomooAdapter, MoomooError, map_status
from mcp_servers.broker.risk import OrderIntent
from mcp_servers.broker.store import OrderRecord, TradingStore

NOW = datetime(2026, 11, 18, 15, 0, tzinfo=UTC)
CAPITAL = Decimal(1000)


class FakeTrade:
    def __init__(self) -> None:
        self.placed: list[dict[str, Any]] = []
        self.cancelled: list[str] = []
        self.orders: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []
        self.positions: list[dict[str, Any]] = []
        self.fail_place = False
        self.next_id = 1000

    def place_order(self, **kwargs: Any) -> tuple[int, Any]:
        self.placed.append(kwargs)
        if self.fail_place:
            return -1, "insufficient buying power"
        self.next_id += 1
        broker_id = str(self.next_id)
        self.orders[broker_id] = {
            "order_id": broker_id,
            "order_status": "SUBMITTED",
            "dealt_qty": 0.0,
            "dealt_avg_price": 0.0,
            "code": kwargs.get("code", ""),
            "remark": kwargs.get("remark", ""),
            "create_time": f"2026-11-18 10:00:{self.next_id % 60:02d}",
        }
        return 0, pd.DataFrame([self.orders[broker_id]])

    def order_list_query(self, **kwargs: Any) -> tuple[int, Any]:
        wanted = kwargs.get("order_id", "")
        rows = [
            r for r in self.orders.values() if not wanted or r["order_id"] == wanted
        ]
        if kwargs.get("code"):
            rows = [r for r in rows if r["code"] == kwargs["code"]]
        return 0, pd.DataFrame(rows)

    def history_order_list_query(self, **kwargs: Any) -> tuple[int, Any]:
        assert kwargs["trd_env"] == "SIMULATE"
        rows = [r for r in self.history if r["code"] == kwargs["code"]]
        return 0, pd.DataFrame(rows)

    def end_of_day(self) -> None:
        self.history.extend(self.orders.values())
        self.orders = {}

    def modify_order(
        self,
        modify_order_op: str,
        order_id: str,
        qty: float,
        price: float,
        **kwargs: Any,
    ) -> tuple[int, Any]:
        assert modify_order_op == "CANCEL"
        assert kwargs["trd_env"] == "SIMULATE"
        self.cancelled.append(order_id)
        row = self.orders[order_id]
        row["order_status"] = "CANCELLED_PART" if row["dealt_qty"] else "CANCELLED_ALL"
        return 0, pd.DataFrame([row])

    def position_list_query(self, **kwargs: Any) -> tuple[int, Any]:
        assert kwargs["trd_env"] == "SIMULATE"
        return 0, pd.DataFrame(self.positions)

    def close(self) -> None:
        pass


SNAPSHOT_EXTRA: dict[str, Any] = {}
"""Columns tests add to or override in the fake snapshot row."""


class FakeQuote:
    def get_market_snapshot(self, codes: list[str]) -> tuple[int, Any]:
        if codes == ["US.ZZZZ"]:
            return -1, "unknown stock"
        row: dict[str, Any] = {
            "code": codes[0],
            "last_price": 181.25,
            "update_time": "2026-11-18 09:59:30",  # New York time; NOW is 10:00
            "suspension": False,
        }
        row.update(SNAPSHOT_EXTRA)
        return 0, pd.DataFrame([row])

    def close(self) -> None:
        pass


def _intent(side: Side = Side.BUY) -> OrderIntent:
    return OrderIntent(
        decision_id="m-1:NVDA",
        symbol="NVDA",
        side=side,
        qty=Decimal(4),
        limit_price_usd=Decimal("180.50"),
        rating=Rating.BUY,
        source=OrderSource.EXECUTION,
    )


async def _store_with_order(tmp_path: Path, order_id: str = "o-1") -> TradingStore:
    store = await TradingStore.open(tmp_path / "t.db")
    await store.insert_order(
        OrderRecord(
            order_id=order_id,
            decision_id="m-1:NVDA",
            symbol="NVDA",
            side=Side.BUY,
            qty=Decimal(4),
            limit_price_usd=Decimal("180.50"),
            rating=Rating.BUY,
            source=OrderSource.EXECUTION,
            status=OrderStatus.SUBMITTING,
            rejections=(),
            created_at=NOW,
            updated_at=NOW,
        )
    )
    return store


def _adapter(store: TradingStore, trade: FakeTrade) -> MoomooAdapter:
    return MoomooAdapter(
        quote_ctx_factory=FakeQuote,
        trade_ctx_factory=lambda: trade,
        store=store,
        capital_usd=CAPITAL,
        clock=FixedClock(NOW),
    )


async def test_submit_places_simulated_limit_with_remark_and_saves_ref(
    tmp_path: Path,
) -> None:
    trade = FakeTrade()
    store = await _store_with_order(tmp_path)
    try:
        adapter = _adapter(store, trade)
        update = await adapter.submit_order("o-1", _intent())
        ref = await store.broker_ref("o-1")
        await adapter.close()
    finally:
        await store.close()
    (placed,) = trade.placed
    assert placed["trd_env"] == "SIMULATE"
    assert placed["order_type"] == "NORMAL"
    assert placed["trd_side"] == "BUY"
    assert placed["code"] == "US.NVDA"
    assert placed["price"] == pytest.approx(180.5)
    assert placed["qty"] == pytest.approx(4)
    assert placed["remark"] == "m-1:NVDA"
    assert placed["fill_outside_rth"] is False
    assert update.status is OrderStatus.SUBMITTED
    assert ref == "1001"


async def test_refused_placement_is_rejected(tmp_path: Path) -> None:
    trade = FakeTrade()
    trade.fail_place = True
    store = await _store_with_order(tmp_path)
    try:
        update = await _adapter(store, trade).submit_order("o-1", _intent())
    finally:
        await store.close()
    assert update.status is OrderStatus.REJECTED
    assert "buying power" in update.raw["message"]


def test_status_mapping() -> None:
    assert map_status("WAITING_SUBMIT") is OrderStatus.SUBMITTING
    assert map_status("FILLED_PART") is OrderStatus.SUBMITTED
    assert map_status("FILLED_ALL") is OrderStatus.FILLED
    assert map_status("CANCELLED_PART") is OrderStatus.CANCELLED
    assert map_status("SUBMIT_FAILED") is OrderStatus.REJECTED
    assert map_status("TIMEOUT") is OrderStatus.UNCERTAIN


async def test_partial_fill_then_cancel_records_fills_once(tmp_path: Path) -> None:
    trade = FakeTrade()
    store = await _store_with_order(tmp_path)
    try:
        adapter = _adapter(store, trade)
        await adapter.submit_order("o-1", _intent())
        trade.orders["1001"].update(
            order_status="FILLED_PART", dealt_qty=1.0, dealt_avg_price=180.0
        )
        first = await adapter.get_order("o-1")
        assert first is not None
        await store.insert_fills(first.fills)
        again = await adapter.get_order("o-1")
        assert again is not None
        await store.insert_fills(again.fills)
        trade.orders["1001"].update(dealt_qty=3.0, dealt_avg_price=180.2)
        second = await adapter.get_order("o-1")
        assert second is not None
        await store.insert_fills(second.fills)
        cancelled = await adapter.cancel_order("o-1")
        fills = await store.list_fills("o-1")
    finally:
        await store.close()
    assert first.status is OrderStatus.SUBMITTED
    assert [(f.qty, f.price_usd) for f in fills] == [
        (Decimal(1), Decimal("180.0")),
        (Decimal(2), Decimal("180.3")),
    ]
    assert cancelled.status is OrderStatus.CANCELLED
    assert trade.cancelled == ["1001"]


async def test_get_order_after_restart_uses_saved_ref(tmp_path: Path) -> None:
    trade = FakeTrade()
    store = await _store_with_order(tmp_path)
    try:
        await _adapter(store, trade).submit_order("o-1", _intent())
        trade.orders["1001"].update(
            order_status="FILLED_ALL", dealt_qty=4.0, dealt_avg_price=180.5
        )
        restarted = _adapter(store, trade)
        update = await restarted.get_order("o-1")
    finally:
        await store.close()
    assert update is not None
    assert update.status is OrderStatus.FILLED
    assert sum(f.qty for f in update.fills) == Decimal(4)


async def test_unknown_order_returns_none(tmp_path: Path) -> None:
    store = await _store_with_order(tmp_path)
    try:
        assert await _adapter(store, FakeTrade()).get_order("o-1") is None
    finally:
        await store.close()


async def test_account_is_virtual_and_warns_on_mismatch(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    trade = FakeTrade()
    trade.positions = [
        {"code": "US.NVDA", "qty": 1.0},
        {"code": "US.TSLA", "qty": 50.0},
    ]
    store = await _store_with_order(tmp_path)
    try:
        await store.insert_fills([Fill("f-1", "o-1", Decimal(2), Decimal(100), NOW)])
        account = await _adapter(store, trade).get_account()
    finally:
        await store.close()
    assert account.cash_usd == Decimal(800)
    assert [(p.symbol, p.qty) for p in account.positions] == [("NVDA", Decimal(2))]
    assert "NVDA" in caplog.text


async def test_quote_from_snapshot(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        adapter = _adapter(store, FakeTrade())
        quote = await adapter.get_quote("NVDA")
        missing = await adapter.get_quote("ZZZZ")
    finally:
        await store.close()
    assert quote is not None
    assert quote.price_usd == Decimal("181.25")
    assert missing is None


async def test_trade_error_code_raises(tmp_path: Path) -> None:
    class Broken(FakeTrade):
        def order_list_query(self, **kwargs: Any) -> tuple[int, Any]:
            return -1, "not logged in"

    trade = Broken()
    store = await _store_with_order(tmp_path)
    try:
        adapter = _adapter(store, trade)
        await adapter.submit_order("o-1", _intent())
        with pytest.raises(MoomooError, match="not logged in"):
            await adapter.get_order("o-1")
    finally:
        await store.close()


async def test_order_from_an_earlier_day_comes_from_history(tmp_path: Path) -> None:
    trade = FakeTrade()
    store = await _store_with_order(tmp_path)
    try:
        adapter = _adapter(store, trade)
        await adapter.submit_order("o-1", _intent())
        trade.orders["1001"].update(
            order_status="FILLED_ALL", dealt_qty=4.0, dealt_avg_price=180.5
        )
        trade.end_of_day()
        update = await adapter.get_order("o-1")
    finally:
        await store.close()
    assert update is not None
    assert update.status is OrderStatus.FILLED


async def test_lost_reply_is_found_by_its_remark(tmp_path: Path) -> None:
    trade = FakeTrade()
    store = await _store_with_order(tmp_path)
    try:
        # The SDK sent the order, but the reply never reached the adapter.
        trade.place_order(code="US.NVDA", remark="m-1:NVDA")
        update = await _adapter(store, trade).get_order("o-1")
        ref = await store.broker_ref("o-1")
    finally:
        await store.close()
    assert update is not None
    assert update.status is OrderStatus.SUBMITTED
    assert ref == "1001"


async def test_remark_match_skips_orders_already_ours(tmp_path: Path) -> None:
    trade = FakeTrade()
    store = await _store_with_order(tmp_path, "o-0")
    try:
        await store.insert_order(replace(await _record(store, "o-0"), order_id="o-1"))
        trade.place_order(code="US.NVDA", remark="m-1:NVDA")
        await store.save_broker_ref("o-0", "1001")
        trade.place_order(code="US.NVDA", remark="m-1:NVDA")
        await _adapter(store, trade).get_order("o-1")
        ref = await store.broker_ref("o-1")
    finally:
        await store.close()
    assert ref == "1002"


async def _record(store: TradingStore, order_id: str) -> OrderRecord:
    record = await store.get_order(order_id)
    assert record is not None
    return record


# --- the quote carries the snapshot's own time ---------------------------


async def _quote_with(tmp_path: Path, **extra: Any) -> Any:
    SNAPSHOT_EXTRA.clear()
    SNAPSHOT_EXTRA.update(extra)
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        return await _adapter(store, FakeTrade()).get_quote("NVDA")
    finally:
        SNAPSHOT_EXTRA.clear()
        await store.close()


async def test_quote_uses_snapshot_update_time(tmp_path: Path) -> None:
    quote = await _quote_with(tmp_path, update_time="2026-11-18 09:50:00")
    assert quote is not None
    assert quote.as_of == datetime(2026, 11, 18, 14, 50, tzinfo=UTC)


@pytest.mark.parametrize(
    "extra", [{"suspension": True}, {"update_time": ""}, {"update_time": None}]
)
async def test_suspended_or_timeless_quote_is_kept_but_stale(
    tmp_path: Path, extra: dict[str, Any]
) -> None:
    # Final review I2: the price still values the holding (so other symbols'
    # stops are not blocked); the stale stamp refuses orders in this symbol.
    quote = await _quote_with(tmp_path, **extra)
    assert quote is not None
    assert quote.price_usd == Decimal("181.25")
    assert quote.as_of == datetime(1970, 1, 1, tzinfo=UTC)


# --- never sell more than moomoo holds -----------------------------------


async def _sell(tmp_path: Path, trade: FakeTrade) -> Any:
    store = await _store_with_order(tmp_path)
    try:
        return await _adapter(store, trade).submit_order("o-1", _intent(Side.SELL))
    finally:
        await store.close()


async def test_sell_capped_to_moomoo_holding(tmp_path: Path) -> None:
    trade = FakeTrade()
    trade.positions = [{"code": "US.NVDA", "qty": 3.0}]
    update = await _sell(tmp_path, trade)
    assert update.status is not OrderStatus.REJECTED
    assert trade.placed[0]["qty"] == 3.0
    assert "capped_qty" in update.raw


async def test_sell_with_no_moomoo_holding_rejected(tmp_path: Path) -> None:
    trade = FakeTrade()
    update = await _sell(tmp_path, trade)
    assert update.status is OrderStatus.REJECTED
    assert trade.placed == []


async def test_sell_uses_ledger_when_positions_read_failed(tmp_path: Path) -> None:
    class Unreadable(FakeTrade):
        def position_list_query(self, **kwargs: Any) -> tuple[int, Any]:
            return -1, "busy"

    trade = Unreadable()
    await _sell(tmp_path, trade)
    assert trade.placed[0]["qty"] == 4.0
