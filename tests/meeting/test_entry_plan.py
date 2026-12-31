from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from mcp_servers.data.models import Bar, Bars, Unavailable
from meeting.entry_plan import entry_plan


def _bars(
    rows: list[tuple[float, float, float]], volumes: dict[int, int] | None = None
) -> Bars:
    """(high, low, close) per day, oldest first; volume 1000 unless given."""
    start = date(2026, 1, 1)
    return Bars(
        symbol="X",
        bars=tuple(
            Bar(
                day=start + timedelta(days=i),
                open_usd=Decimal(str(c)),
                high_usd=Decimal(str(h)),
                low_usd=Decimal(str(lo)),
                close_usd=Decimal(str(c)),
                volume=(volumes or {}).get(i - len(rows), 1000),
            )
            for i, (h, lo, c) in enumerate(rows)
        ),
        as_of=datetime(2026, 12, 8, tzinfo=UTC),
        source="yfinance",
    )


def _flat(n: int, close: float = 100.0, spread: float = 2.0):
    return [(close + spread / 2, close - spread / 2, close)] * n


def test_pullback_uses_the_swing_low_and_the_20_day_high() -> None:
    rows = _flat(30)
    rows[-15] = (110.0, 99.0, 108.0)  # the 20-day high, 10 above the price
    rows[-3] = (101.0, 97.0, 98.0)  # the pullback low
    rows[-1] = (100.0, 98.0, 99.0)
    plan = entry_plan(_bars(rows))
    assert plan is not None
    assert plan.target == 110.0
    assert plan.stop < 97.0  # below the pullback low, with a buffer
    assert plan.reward_risk > 1.5


def test_stop_is_never_closer_than_one_and_a_half_atr() -> None:
    plan = entry_plan(_bars(_flat(30)))
    assert plan is not None
    assert plan.risk >= 1.5 * plan.atr - 1e-9


def test_a_breakout_has_no_resistance_so_the_move_is_two_atr() -> None:
    rows = [*_flat(29), (103.0, 100.0, 103.0)]  # closes at the 20-day high
    plan = entry_plan(_bars(rows))
    assert plan is not None
    assert plan.target == plan.price + 2 * plan.atr


def test_no_plan_without_enough_bars_or_data() -> None:
    assert entry_plan(_bars(_flat(5))) is None
    assert entry_plan(Unavailable(reason="none", source="yfinance")) is None


def test_an_earnings_jump_on_volume_gets_an_event_plan() -> None:
    rows = _flat(30)
    rows[-3] = (112.0, 104.0, 110.0)  # +10% on the day, low 104
    rows[-2] = (111.0, 108.0, 109.0)
    rows[-1] = (110.0, 107.0, 109.0)
    plan = entry_plan(_bars(rows, {-3: 3000}))
    assert plan is not None
    assert plan.kind == "event"
    assert plan.stop < 104.0  # below the jump day's low
    assert plan.target == plan.price + 3 * plan.atr
    assert "jump" in plan.line()


def test_a_jump_on_thin_volume_is_not_an_event() -> None:
    rows = _flat(30)
    rows[-3] = (112.0, 104.0, 110.0)
    plan = entry_plan(_bars(rows))
    assert plan is not None
    assert plan.kind == "pullback"


def test_a_jump_that_gave_everything_back_is_not_an_event() -> None:
    rows = _flat(30)
    rows[-3] = (112.0, 104.0, 110.0)
    rows[-1] = (100.0, 96.0, 97.0)  # now under the jump day's low
    plan = entry_plan(_bars(rows, {-3: 3000}))
    assert plan is not None
    assert plan.kind == "pullback"


def test_closing_above_the_20_day_high_on_volume_is_a_breakout() -> None:
    rows = [*_flat(29), (104.0, 101.0, 103.0)]
    plan = entry_plan(_bars(rows, {-1: 2000}))
    assert plan is not None
    assert plan.kind == "breakout"
    assert plan.stop < 101.0
