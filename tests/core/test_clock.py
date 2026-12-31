from datetime import UTC, datetime, timedelta

import pytest

from core.clock import FixedClock


def test_fixed_clock_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError, match="timezone"):
        FixedClock(datetime(2026, 11, 18, 12, 0))  # noqa: DTZ001


def test_fixed_clock_set_rejects_naive_datetime() -> None:
    clock = FixedClock(datetime(2026, 11, 18, 12, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="timezone"):
        clock.set(datetime(2026, 11, 18, 13, 0))  # noqa: DTZ001


def test_fixed_clock_advance_moves_time() -> None:
    start = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
    clock = FixedClock(start)
    clock.advance(30)
    assert clock.now() == start + timedelta(seconds=30)
