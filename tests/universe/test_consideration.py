from datetime import UTC, datetime, timedelta

import pytest

from universe.consideration import (
    ListAction,
    ListChange,
    UndoRefusedError,
    check_undo,
    current_list,
)

ADD, REMOVE = ListAction.ADD, ListAction.REMOVE
T0 = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


def _seed(change_id: int, symbol: str, batch: str) -> ListChange:
    return ListChange(
        change_id, symbol, ADD, "seed", "seed", batch, T0 + timedelta(minutes=change_id)
    )


def _chg(change_id: int, symbol: str, action: ListAction, source: str) -> ListChange:
    return ListChange(
        change_id, symbol, action, "r", source, None, T0 + timedelta(minutes=change_id)
    )


def test_current_list_replays_from_latest_seed() -> None:
    changes = [
        _seed(1, "SPY", "b1"),
        _seed(2, "XLE", "b1"),
        _chg(3, "XOM", ADD, "meeting:m1"),
        _seed(4, "QQQ", "b2"),
        _chg(5, "XLV", ADD, "meeting:m2"),
        _chg(6, "QQQ", REMOVE, "user"),
    ]
    assert [e.symbol for e in current_list(changes)] == ["XLV"]


def test_current_list_keeps_seed_order_then_additions() -> None:
    changes = [
        _seed(1, "SPY", "b1"),
        _seed(2, "XLE", "b1"),
        _chg(3, "XOM", ADD, "meeting:m1"),
        _chg(4, "SPY", REMOVE, "meeting:m1"),
    ]
    entries = current_list(changes)
    assert [e.symbol for e in entries] == ["XLE", "XOM"]
    assert entries[1].reason == "r"


def test_current_list_empty_without_a_seed() -> None:
    assert current_list([]) == []


def test_undo_add_removes_and_undo_remove_adds() -> None:
    changes = [
        _seed(1, "SPY", "b1"),
        _chg(2, "XOM", ADD, "meeting:m1"),
        _chg(3, "SPY", REMOVE, "meeting:m1"),
    ]
    assert check_undo(changes, 2, {"SPY", "XOM"}) == ("XOM", ListAction.REMOVE)
    assert check_undo(changes, 3, {"SPY", "XOM"}) == ("SPY", ListAction.ADD)


def test_undo_refusals() -> None:
    changes = [
        _seed(1, "SPY", "b1"),
        _chg(2, "XOM", ADD, "m"),
        _chg(3, "XOM", REMOVE, "m"),
        _chg(4, "GE", REMOVE, "m"),
    ]
    with pytest.raises(UndoRefusedError, match="seed"):
        check_undo(changes, 1, {"SPY"})
    with pytest.raises(UndoRefusedError, match="changed again"):
        check_undo(changes, 2, {"XOM"})
    with pytest.raises(UndoRefusedError, match="pool"):
        check_undo(changes, 4, {"SPY"})
    with pytest.raises(UndoRefusedError, match="no change"):
        check_undo(changes, 99, {"SPY"})
    later = [*changes, _seed(5, "QQQ", "b2")]
    with pytest.raises(UndoRefusedError, match="regenerat"):
        check_undo(later, 3, {"XOM"})
