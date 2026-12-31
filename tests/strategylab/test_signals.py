from decimal import Decimal

from strategylab.models import Change, Position
from strategylab.signals import signal_for, signals
from strategylab.strategies import STRATEGIES, turtle_system1
from tests.strategylab.bars import frame, random_walk


def test_a_fresh_breakout_is_an_entry_with_its_exit_line() -> None:
    closes = [100.0] * 30 + [105.0]
    signal = signal_for(turtle_system1.STRATEGY, frame(closes))
    assert signal.position is Position.HOLD
    assert signal.change is Change.ENTERED
    assert signal.days_in_position == 1
    assert signal.level_usd == Decimal("99.00")
    assert "10-day low 99.00" in signal.reason
    assert signal.source == "Turtle System 1 by KobeChan1"


def test_days_in_position_and_exit() -> None:
    closes = [100.0] * 30 + [105.0] * 4 + [90.0]
    signal = signal_for(turtle_system1.STRATEGY, frame(closes))
    assert signal.position is Position.FLAT
    assert signal.change is Change.EXITED
    assert signal.days_in_position == 1


def test_short_history_is_not_ready() -> None:
    signal = signal_for(turtle_system1.STRATEGY, frame([100.0] * 5))
    assert signal.position is Position.NOT_READY
    assert signal.level_usd is None
    assert "5 bars" in signal.reason


def test_every_strategy_answers_in_order() -> None:
    found = signals(STRATEGIES, random_walk(400, seed=2))
    assert [s.id for s in found] == [s.id for s in STRATEGIES]
    assert all(s.position is not Position.NOT_READY for s in found)
    assert all(s.reason for s in found)


def test_no_bars_is_not_ready() -> None:
    signal = signal_for(turtle_system1.STRATEGY, frame([]))
    assert signal.position is Position.NOT_READY
