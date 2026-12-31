from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from core.settings import UniverseSettings
from mcp_servers.data.breadth_source import BreadthScore
from mcp_servers.data.models import Bar, Bars, Unavailable
from universe.seed import build_seed, sector_strength

UNIVERSE = UniverseSettings.model_validate(
    {
        "etfs": {
            "SPY": {"group": "index"},
            "QQQ": {"group": "index"},
            "XLE": {"group": "sector", "name": "Energy"},
            "XLV": {"group": "sector", "name": "Health Care"},
            "XLK": {"group": "sector", "name": "Technology"},
            "XLF": {"group": "sector", "name": "Financials"},
            "TLT": {"group": "haven"},
            "GLD": {"group": "haven"},
        },
        "stocks": {
            "XOM": {"sector": "XLE"},
            "CVX": {"sector": "XLE"},
            "COP": {"sector": "XLE"},
            "EOG": {"sector": "XLE"},
            "LLY": {"sector": "XLV"},
            "UNH": {"sector": "XLV"},
            "AAPL": {"sector": "XLK"},
            "MSFT": {"sector": "XLK"},
            "JPM": {"sector": "XLF"},
        },
        "inverse_etfs": {"SH": "SPY"},
    }
)

RETURNS = {
    "SPY": 0.01,
    "QQQ": 0.02,
    "XLE": 0.08,
    "XLV": 0.05,
    "XLK": 0.04,
    "XLF": -0.02,
    "TLT": 0.0,
    "GLD": 0.01,
    "XOM": 0.10,
    "CVX": 0.06,
    "COP": 0.03,
    "EOG": 0.09,
    "LLY": 0.04,
    "UNH": -0.03,
    "AAPL": 0.02,
    "MSFT": 0.05,
    "JPM": 0.07,
}


def _closes(change: float, n: int = 70) -> list[Decimal]:
    """Flat at 100, then a straight line to 100 * (1 + change) over 20 bars."""
    flat = [Decimal(100)] * (n - 20)
    end = 100 * (1 + change)
    ramp = [Decimal(str(round(100 + (end - 100) * i / 20, 4))) for i in range(1, 21)]
    return flat + ramp


def _bars(symbol: str, closes: Sequence[Decimal]) -> Bars:
    start = date(2026, 7, 1)
    return Bars(
        symbol=symbol,
        bars=tuple(
            Bar(
                day=start + timedelta(days=i),
                open_usd=c,
                high_usd=c,
                low_usd=c,
                close_usd=c,
                volume=1_000_000,
            )
            for i, c in enumerate(closes)
        ),
        as_of=datetime(2026, 11, 19, tzinfo=UTC),
        source="yfinance",
    )


class Data:
    def __init__(
        self,
        breadth: float | None = 55,
        missing: frozenset[str] = frozenset(),
        closes: dict[str, list[Decimal]] | None = None,
        returns: dict[str, float] | None = None,
    ) -> None:
        self._breadth = breadth
        self._missing = missing
        self._closes = closes or {}
        self._returns = returns or RETURNS
        self.asked: list[tuple[str, int]] = []

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        self.asked.append((symbol, days))
        if symbol in self._missing:
            return Unavailable(reason="down", source="yfinance")
        closes = self._closes.get(symbol) or _closes(self._returns.get(symbol, 0.0))
        return _bars(symbol, closes)

    async def breadth(self) -> BreadthScore | Unavailable:
        if self._breadth is None:
            return Unavailable(reason="stale", source="tradermonty")
        return BreadthScore(
            score=self._breadth, zone="x", data_date=date(2026, 11, 18), components={}
        )


def _symbols(entries: Sequence[tuple[str, str]]) -> list[str]:
    return [symbol for symbol, _ in entries]


async def test_seed_picks_index_top_sectors_and_their_strong_stocks() -> None:
    result = await build_seed(UNIVERSE, Data())
    symbols = _symbols(result.entries)
    assert symbols[:5] == ["SPY", "QQQ", "XLE", "XLV", "XLK"]
    assert not {"XLF", "JPM"} & set(symbols)  # weak sector
    assert not {"TLT", "GLD"} & set(symbols)  # breadth is fine
    assert "UNH" not in symbols  # below its 50-day average
    # Stocks ranked by 20-day return within the top sectors, at most 3 a sector.
    assert symbols[5:] == ["XOM", "EOG", "CVX", "MSFT", "LLY", "AAPL"]
    assert result.breadth == 55
    reasons = dict(result.entries)
    assert "SPY" in reasons["XLE"]
    assert "1" in reasons["XLE"]


async def test_weak_or_missing_breadth_adds_havens() -> None:
    for breadth in (35.0, None):
        result = await build_seed(UNIVERSE, Data(breadth=breadth))
        assert {"TLT", "GLD"} <= set(_symbols(result.entries))


async def test_stock_count_is_capped() -> None:
    universe = UNIVERSE.model_copy(
        update={"seed": UNIVERSE.seed.model_copy(update={"max_stocks": 2})}
    )
    result = await build_seed(universe, Data())
    assert _symbols(result.entries)[5:] == ["XOM", "EOG"]


async def test_rising_stock_below_its_long_average_is_skipped() -> None:
    falling_then_rising = [Decimal(200)] * 40 + _closes(0.2, 30)
    result = await build_seed(UNIVERSE, Data(closes={"XOM": falling_then_rising}))
    assert "XOM" not in _symbols(result.entries)


async def test_missing_bars_are_reported_not_picked() -> None:
    result = await build_seed(UNIVERSE, Data(missing=frozenset({"XOM", "XLE"})))
    symbols = _symbols(result.entries)
    assert not {"XOM", "XLE"} & set(symbols)
    assert {"XOM", "XLE"} <= set(result.missing)


async def test_sector_strength_without_spy_uses_plain_returns() -> None:
    strength = await sector_strength(UNIVERSE, Data(missing=frozenset({"SPY"})))
    assert [s.symbol for s in strength] == ["XLE", "XLV", "XLK", "XLF"]
    assert not strength[0].versus_spy
    assert strength[0].excess == Decimal("0.08")


async def test_bars_requested_cover_the_long_average() -> None:
    data = Data()
    await build_seed(UNIVERSE, data)
    assert all(days >= 51 for _, days in data.asked)


async def test_haven_reason_shows_breadth_unrounded() -> None:
    result = await build_seed(UNIVERSE, Data(breadth=39.5))
    assert "39.5" in dict(result.entries)["TLT"]
