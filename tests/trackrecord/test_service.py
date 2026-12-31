import subprocess
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from core.calendar import TradingCalendar
from core.clock import UTC, FixedClock
from mcp_servers.data.models import Bar, Bars, Unavailable
from meeting.events import EventType
from meeting.store import MeetingRecord, MeetingStatus, MeetingStore
from trackrecord.models import TrackRecord
from trackrecord.service import TrackRecordService

T0 = datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)


def make_bars(symbol: str, start_price: float) -> Bars:
    bars = []
    day = date(2026, 12, 9)
    price = start_price
    while day <= date(2026, 12, 18):
        if day.weekday() < 5:
            d = Decimal(str(round(price, 2)))
            bars.append(
                Bar(
                    day=day,
                    open_usd=d,
                    high_usd=d,
                    low_usd=d,
                    close_usd=d,
                    volume=1000,
                )
            )
            price += 1
        day += timedelta(days=1)
    return Bars(symbol=symbol, bars=tuple(bars), as_of=NOW, source="yfinance")


class FakeBars:
    def __init__(self, available: dict[str, Bars]) -> None:
        self._available = available
        self.requested: list[str] = []
        self.days: list[int] = []

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        self.requested.append(symbol)
        self.days.append(days)
        found = self._available.get(symbol)
        return found or Unavailable(reason="no data", source="yfinance")


async def seed(store: MeetingStore, *symbols: str) -> None:
    await store.create_meeting(
        MeetingRecord(
            "m1", "regular", "scheduled", symbols, MeetingStatus.FINISHED, T0, None
        )
    )
    for symbol in symbols:
        await store.append_event(
            meeting_id="m1",
            at=T0,
            sender="technical_analyst",
            type=EventType.SPEECH,
            symbol=symbol,
            decision_id=None,
            parent_seq=None,
            content={"text": "t", "view": "bullish"},
        )
    await store.record_llm_usage(
        meeting_id="m1",
        role_id="manager",
        model="m",
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cost_usd=Decimal("0.3"),
        cost_aud=Decimal("0.3"),
        at=T0,
    )


def make_service(store: MeetingStore, prices: FakeBars) -> TrackRecordService:
    return TrackRecordService(
        store, prices, calendar=TradingCalendar(), clock=FixedClock(NOW)
    )


async def test_refresh_saves_snapshot(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    await seed(store, "UP")
    prices = FakeBars({"UP": make_bars("UP", 100), "SPY": make_bars("SPY", 500)})
    record = await make_service(store, prices).refresh()
    assert record is not None
    assert record.roles[0].role_id == "technical_analyst"
    snapshot = await store.latest_track_record()
    assert snapshot is not None
    at, content = snapshot
    assert at == NOW
    one_day = record.roles[0].horizons[0]
    assert (one_day.horizon_days, one_day.matured, one_day.hits) == (1, 1, 1)
    outcome = record.roles[0].symbols[0].outcomes[0]
    assert outcome.returns[0] == pytest.approx(105 / 104 - 1)
    assert outcome.relative[0] == pytest.approx((105 / 104 - 1) - (505 / 504 - 1))
    assert prices.days == [43, 43]
    assert TrackRecord.model_validate(content) == record
    await store.close()


async def test_missing_symbol_is_skipped(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    await seed(store, "UP", "GONE")
    prices = FakeBars({"UP": make_bars("UP", 100), "SPY": make_bars("SPY", 500)})
    record = await make_service(store, prices).refresh()
    assert record is not None
    assert record.skipped_symbols == ["GONE"]
    assert [s.symbol for s in record.roles[0].symbols] == ["UP"]
    await store.close()


async def test_no_spy_keeps_previous_snapshot(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    await seed(store, "UP")
    await store.save_track_record(T0, {"old": True})
    prices = FakeBars({"UP": make_bars("UP", 100)})
    assert await make_service(store, prices).refresh() is None
    latest = await store.latest_track_record()
    assert latest is not None
    assert latest[1] == {"old": True}
    await store.close()


async def test_no_calls_writes_empty_snapshot(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    prices = FakeBars({})
    record = await make_service(store, prices).refresh()
    assert record is not None
    assert record.roles == []
    assert prices.requested == []
    latest = await store.latest_track_record()
    assert latest is not None
    assert latest[1]["roles"] == []
    await store.close()


async def test_window_is_capped_at_300_days(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    await seed(store, "UP")
    service = TrackRecordService(
        store,
        prices := FakeBars({"SPY": make_bars("SPY", 500)}),
        calendar=TradingCalendar(),
        clock=FixedClock(datetime(2027, 12, 18, 20, 0, tzinfo=UTC)),
    )
    await service.refresh()
    assert prices.days == [300, 300]
    await store.close()


async def test_all_symbols_unavailable_writes_empty_roles(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    await seed(store, "GONE")
    prices = FakeBars({"SPY": make_bars("SPY", 500)})
    record = await make_service(store, prices).refresh()
    assert record is not None
    assert record.roles == []
    assert record.skipped_symbols == ["GONE"]
    await store.close()


async def test_skipped_symbols_are_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    await seed(store, "UP", "GONE")
    prices = FakeBars({"UP": make_bars("UP", 100), "SPY": make_bars("SPY", 500)})
    with caplog.at_level("INFO", logger="trackrecord.service"):
        await make_service(store, prices).refresh()
    assert any("GONE" in r.getMessage() for r in caplog.records)
    await store.close()


def test_service_import_does_not_load_alphalens() -> None:
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "import trackrecord.service, sys; print('alphalens' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == "False"


def test_absolute_symbols_come_from_the_index_and_inverse_etfs() -> None:
    from core.settings import UniverseSettings, load_example_settings
    from tests.conftest import CONFIG_DIR
    from trackrecord.service import absolute_symbols_for

    universe = load_example_settings(UniverseSettings, "universe", CONFIG_DIR)
    found = absolute_symbols_for(universe)
    assert {"SPY", "QQQ", "IWM", "DIA"} <= found
    assert set(universe.inverse_etfs) <= found
    assert "XLK" not in found
    assert "AAPL" not in found
    assert absolute_symbols_for(None) == {"SPY"}
