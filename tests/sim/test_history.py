from datetime import date
from decimal import Decimal

from mcp_servers.data.models import Bar, Bars, QuoteSnapshot
from sim.history import History, synthetic_history


def _bar(day: date, o: str, h: str, low: str, c: str) -> Bar:
    return Bar(
        day=day,
        open_usd=Decimal(o),
        high_usd=Decimal(h),
        low_usd=Decimal(low),
        close_usd=Decimal(c),
        volume=1000,
    )


D1, D2, D3 = date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18)
HISTORY = History(
    {
        "AAA": [
            _bar(D1, "10", "11", "9", "10"),
            _bar(D2, "10", "12", "9.5", "11.5"),  # up day
            _bar(D3, "11.5", "12", "10", "10.5"),  # down day
        ]
    }
)


async def test_bars_never_include_today() -> None:
    HISTORY.set_moment(D3, "premarket")
    bars = await HISTORY.bars("AAA", 30)
    assert isinstance(bars, Bars)
    assert [b.day for b in bars.bars] == [D1, D2]
    HISTORY.set_moment(D3, "close")
    bars = await HISTORY.bars("AAA", 30)
    assert isinstance(bars, Bars)
    assert bars.bars[-1].day == D2


async def test_premarket_quote_is_previous_close() -> None:
    HISTORY.set_moment(D3, "premarket")
    quote = await HISTORY.quote("AAA")
    assert isinstance(quote, QuoteSnapshot)
    assert quote.price_usd == Decimal("11.5")
    assert quote.change_pct == Decimal(0)


def test_intraday_path_up_and_down_days() -> None:
    path = []
    for phase in ("open", "mid1", "mid2", "close"):
        HISTORY.set_moment(D2, phase)  # type: ignore[arg-type]
        path.append(HISTORY.price("AAA"))
    assert path == [Decimal("10"), Decimal("9.5"), Decimal("12"), Decimal("11.5")]
    path = []
    for phase in ("open", "mid1", "mid2", "close"):
        HISTORY.set_moment(D3, phase)  # type: ignore[arg-type]
        path.append(HISTORY.price("AAA"))
    assert path == [Decimal("11.5"), Decimal("12"), Decimal("10"), Decimal("10.5")]


async def test_change_pct_against_previous_close() -> None:
    HISTORY.set_moment(D3, "close")
    quote = await HISTORY.quote("AAA")
    assert isinstance(quote, QuoteSnapshot)
    assert quote.change_pct == (Decimal("10.5") / Decimal("11.5") - 1)


def test_clock_follows_the_moment() -> None:
    HISTORY.set_moment(D3, "mid1")
    assert HISTORY.now().isoformat() == "2026-11-18T11:00:00-05:00"


def test_synthetic_is_deterministic_and_trading_days_only() -> None:
    first = synthetic_history(["AAA", "BBB"], date(2026, 11, 2), 80, seed=7)
    again = synthetic_history(["AAA", "BBB"], date(2026, 11, 2), 80, seed=7)
    days = first.trading_days()
    assert len(days) == 80
    assert date(2026, 11, 26) not in days  # Thanksgiving
    assert first.close("AAA", days[-1]) == again.close("AAA", days[-1])
    assert first.close("AAA", days[-1]) != first.close("BBB", days[-1])
