from datetime import date
from decimal import Decimal
from pathlib import Path

from guard.store import GuardStore, Lot

LOT = Lot(
    symbol="NVDA",
    avg_cost_usd=Decimal("180"),
    first_seen=date(2026, 11, 18),
    atr_usd=Decimal("5"),
    stop_usd=Decimal("170"),
    take_usd=Decimal("195"),
)


async def test_lots_round_trip_and_survive_reopen(tmp_path: Path) -> None:
    store = await GuardStore.open(tmp_path / "guard.db")
    await store.save_lot(LOT)
    await store.save_lot(Lot("SH", Decimal("40"), date(2026, 11, 17), None, None, None))
    await store.close()
    store = await GuardStore.open(tmp_path / "guard.db")
    try:
        lots = await store.lots()
        assert lots["NVDA"] == LOT
        assert lots["SH"].stop_usd is None
        await store.drop_lot("SH")
        assert set(await store.lots()) == {"NVDA"}
    finally:
        await store.close()


async def test_mark_notified_once(tmp_path: Path) -> None:
    store = await GuardStore.open(tmp_path / "guard.db")
    try:
        assert await store.mark_notified("fill:o-1")
        assert not await store.mark_notified("fill:o-1")
    finally:
        await store.close()
