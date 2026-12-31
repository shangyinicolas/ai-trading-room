import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from core.dynamic_pool import DynamicEntry, load_dynamic, save_dynamic, updated_on
from core.settings import DynamicPoolSettings, UniverseSettings
from mcp_servers.data.models import Bar, Bars
from tests.meeting.harness import meeting_harness
from universe.consideration import ListAction, current_list
from universe.dynamic import (
    BENCHMARK,
    Candidate,
    parse_constituents,
    refresh,
    screen,
    sync_list,
)

TODAY = date(2026, 12, 11)


def _series(
    symbol: str,
    closes: Sequence[float],
    volume: int = 2_000_000,
    spikes: dict[int, int] | None = None,
) -> Bars:
    start = date(2026, 6, 1)
    return Bars(
        symbol=symbol,
        bars=tuple(
            Bar(
                day=start + timedelta(days=i),
                open_usd=Decimal(str(c)),
                high_usd=Decimal(str(c)) + 1,
                low_usd=Decimal(str(c)) - 1,
                close_usd=Decimal(str(c)),
                volume=(spikes or {}).get(i - len(closes), volume),
            )
            for i, c in enumerate(closes)
        ),
        as_of=datetime(2026, 12, 10, tzinfo=UTC),
        source="yfinance",
    )


def _flat(n: int = 100, price: float = 100.0) -> list[float]:
    return [price] * n


RULES = DynamicPoolSettings(enabled=True, strength_top_pct=20)


def test_constituents_map_sectors_and_skip_share_classes() -> None:
    text = (
        "Symbol,Security,GICS Sector\n"
        "AAA,A Co,Information Technology\n"
        "BRK.B,B,Financials\n"
        "CCC,C Co,Unknown Sector\n"
    )
    assert parse_constituents(text) == {"AAA": "XLK"}


def test_an_earnings_jump_on_volume_is_found_as_an_event() -> None:
    closes = [*_flat(95), 110.0, 110.0, 111.0, 111.0, 112.0]
    bars = {
        BENCHMARK: _series(BENCHMARK, _flat()),
        "EVT": _series("EVT", closes, spikes={-5: 6_000_000}),
        "DUL": _series("DUL", _flat()),
    }
    found = screen(bars, {"EVT": "XLK", "DUL": "XLK"}, RULES, set())
    assert [c.symbol for c in found] == ["EVT"]
    assert found[0].kind == "event"


def test_a_steady_leader_is_found_and_a_laggard_is_not() -> None:
    rising = [100 + i * 0.3 for i in range(100)]
    falling = [100 - i * 0.1 for i in range(100)]
    bars = {
        BENCHMARK: _series(BENCHMARK, _flat()),
        "LEAD": _series("LEAD", rising),
        "LAG": _series("LAG", falling),
        "FLAT": _series("FLAT", _flat()),
    }
    sectors = {"LEAD": "XLK", "LAG": "XLK", "FLAT": "XLK"}
    found = screen(
        bars, sectors, DynamicPoolSettings(enabled=True, strength_top_pct=34), set()
    )
    assert [c.symbol for c in found] == ["LEAD"]
    assert found[0].kind == "strength"


def test_hard_filters_drop_penny_thin_and_known_symbols() -> None:
    rising = [100 + i * 0.3 for i in range(100)]
    bars = {
        BENCHMARK: _series(BENCHMARK, _flat()),
        "CHEAP": _series("CHEAP", [3 + i * 0.01 for i in range(100)]),
        "THIN": _series("THIN", rising, volume=1000),
        "KNOWN": _series("KNOWN", rising),
        "NOSECTOR": _series("NOSECTOR", rising),
    }
    sectors = {"CHEAP": "XLK", "THIN": "XLK", "KNOWN": "XLK"}
    assert screen(bars, sectors, RULES, {"KNOWN"}) == []


class _Source:
    def __init__(self, bars: dict[str, Bars], caps: dict[str, float]) -> None:
        self._bars, self._caps = bars, caps

    async def constituents(self) -> dict[str, str]:
        return {s: "XLK" for s in self._bars if s != BENCHMARK}

    async def bars(self, symbols: Sequence[str]) -> dict[str, Bars]:
        return self._bars

    async def market_cap_billion(self, symbol: str) -> float | None:
        return self._caps.get(symbol)


async def test_refresh_writes_the_file_and_checks_market_value(tmp_path: Path) -> None:
    rules = DynamicPoolSettings(
        enabled=True, file=str(tmp_path / "pool.json"), strength_top_pct=50
    )
    rising = [100 + i * 0.3 for i in range(100)]
    source = _Source(
        {
            BENCHMARK: _series(BENCHMARK, _flat()),
            "BIG": _series("BIG", rising),
            "SMALL": _series("SMALL", [100 + i * 0.35 for i in range(100)]),
            "FLAT1": _series("FLAT1", _flat()),
            "FLAT2": _series("FLAT2", _flat()),
        },
        {"BIG": 90.0, "SMALL": 8.0},
    )
    result = await refresh(source, rules, {"XLK"}, set(), TODAY)
    assert [e.symbol for e in result.entries] == ["BIG"]  # SMALL is under 50 billion
    assert updated_on(rules.file) == TODAY
    loaded = load_dynamic(rules.file, {"XLK"}, TODAY)
    assert set(loaded) == {"BIG"}
    assert loaded["BIG"].expires > TODAY


def test_expired_and_unknown_sector_entries_are_not_loaded(tmp_path: Path) -> None:
    path = str(tmp_path / "pool.json")
    save_dynamic(
        path,
        [
            DynamicEntry("OLD", "XLK", "event", "x", TODAY - timedelta(days=1)),
            DynamicEntry("NEW", "XLK", "event", "x", TODAY),
            DynamicEntry("ODD", "XLZ", "event", "x", TODAY),
        ],
        TODAY,
    )
    assert set(load_dynamic(path, {"XLK"}, TODAY)) == {"NEW"}


def test_a_broken_file_gives_an_empty_pool(tmp_path: Path) -> None:
    path = tmp_path / "pool.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_dynamic(str(path), {"XLK"}, TODAY) == {}
    path.write_text(json.dumps({"entries": [{"symbol": "X"}]}), encoding="utf-8")
    assert load_dynamic(str(path), {"XLK"}, TODAY) == {}


def test_the_universe_includes_dynamic_symbols_only_when_enabled(
    tmp_path: Path,
) -> None:
    universe = UniverseSettings.model_validate(
        {
            "etfs": {"SPY": {"group": "index"}, "XLK": {"group": "sector"}},
            "stocks": {"AAPL": {"sector": "XLK"}},
            "inverse_etfs": {},
        }
    )
    path = str(tmp_path / "pool.json")
    now = datetime.now(UTC).date()
    save_dynamic(path, [DynamicEntry("ZZZ", "XLK", "event", "r", now)], now)
    off = universe
    on = universe.model_copy(
        update={"dynamic": DynamicPoolSettings(enabled=True, file=path)}
    )
    assert off.asset_class("ZZZ") is None
    assert on.asset_class("ZZZ") is not None
    assert on.is_buyable("ZZZ")
    assert on.sector_of("ZZZ") == "XLK"
    assert "ZZZ" in on.list_pool()
    assert "ZZZ" not in off.list_pool()


async def test_sync_adds_finds_removes_gone_ones_and_respects_the_review(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 11, 13, tzinfo=UTC)
    entry = DynamicEntry("AAA", "XLK", "event", "jump", TODAY)
    async with meeting_harness(tmp_path) as h:
        await h.store.seed_list([("SPY", "index")], now)
        added, _ = await sync_list(h.store, {"AAA": entry}, now)
        assert added == ["AAA"]
        assert "AAA" in {i.symbol for i in current_list(await h.store.list_changes())}

        # nothing to do the next day while it is still found
        assert await sync_list(h.store, {"AAA": entry}, now) == ([], [])

        # gone from the pool: taken off the list
        _, removed = await sync_list(h.store, {}, now)
        assert removed == ["AAA"]
        assert "AAA" not in {
            i.symbol for i in current_list(await h.store.list_changes())
        }

        # found again, then the review takes it off: not put back right away
        await sync_list(h.store, {"AAA": entry}, now)
        await h.store.add_list_change(
            "AAA", ListAction.REMOVE, "no thanks", "meeting:m1", now
        )
        assert await sync_list(h.store, {"AAA": entry}, now) == ([], [])
        later = now + timedelta(days=11)
        assert (await sync_list(h.store, {"AAA": entry}, later))[0] == ["AAA"]


def test_candidate_type_is_exported() -> None:
    assert Candidate("A", "XLK", "event", "r", 1.0).kind == "event"
