from datetime import UTC, date, datetime

import pytest

from core.calendar import TradingCalendar


@pytest.fixture(scope="module")
def calendar() -> TradingCalendar:
    return TradingCalendar()


def test_ny_date_before_midnight_et_is_previous_utc_day(
    calendar: TradingCalendar,
) -> None:
    # 2026-11-01 is after the end of daylight saving time, so New York is UTC-5.
    assert calendar.ny_date(datetime(2026, 11, 2, 4, 30, tzinfo=UTC)) == date(
        2026, 11, 1
    )


def test_ny_date_during_edt(calendar: TradingCalendar) -> None:
    assert calendar.ny_date(datetime(2026, 10, 31, 3, 30, tzinfo=UTC)) == date(
        2026, 10, 30
    )


def test_ny_date_rejects_naive_datetime(calendar: TradingCalendar) -> None:
    with pytest.raises(ValueError, match="timezone"):
        calendar.ny_date(datetime(2026, 11, 18, 12, 0))  # noqa: DTZ001


def test_thanksgiving_is_not_trading_day(calendar: TradingCalendar) -> None:
    assert not calendar.is_trading_day(date(2026, 11, 26))
    assert calendar.is_trading_day(date(2026, 11, 27))


def test_weekend_is_not_trading_day(calendar: TradingCalendar) -> None:
    assert not calendar.is_trading_day(date(2026, 11, 21))


def test_trading_days_after_skips_weekend_and_holiday(
    calendar: TradingCalendar,
) -> None:
    # Sessions in (Wed 11-25, Mon 11-30]: Fri 11-27 and Mon 11-30.
    assert calendar.trading_days_after(date(2026, 11, 25), date(2026, 11, 30)) == 2


def test_trading_days_after_spans_year_boundary(calendar: TradingCalendar) -> None:
    # Sessions in (Wed 2026-12-30, Mon 2027-01-04]: 12-31 and 01-04 (01-01 holiday).
    assert calendar.trading_days_after(date(2026, 12, 30), date(2027, 1, 4)) == 2


def test_trading_days_after_returns_zero_when_end_not_after_start(
    calendar: TradingCalendar,
) -> None:
    assert calendar.trading_days_after(date(2026, 11, 18), date(2026, 11, 18)) == 0
    assert calendar.trading_days_after(date(2026, 11, 18), date(2026, 11, 10)) == 0


def test_regular_session_bounds(calendar: TradingCalendar) -> None:
    from datetime import UTC, datetime

    def at(day: str, hh: int, mm: int) -> datetime:
        # November 2026 is EST: New York = UTC - 5.
        y, m, d = map(int, day.split("-"))
        return datetime(y, m, d, hh + 5, mm, tzinfo=UTC)

    assert not calendar.is_regular_session(at("2026-11-18", 9, 29))
    assert calendar.is_regular_session(at("2026-11-18", 9, 30))
    assert calendar.is_regular_session(at("2026-11-18", 15, 59))
    assert not calendar.is_regular_session(at("2026-11-18", 16, 0))
    assert not calendar.is_regular_session(at("2026-11-27", 13, 0))  # early close
    assert calendar.is_regular_session(at("2026-11-27", 12, 59))
    assert not calendar.is_regular_session(at("2026-11-21", 11, 0))  # Saturday
