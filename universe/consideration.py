"""The consideration list: which symbols are worth a look.

The list is stored as changes. The current list is the latest seed batch with
every later add and remove replayed on top, so its history is never lost.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

SEED_SOURCE = "seed"


class ListAction(StrEnum):
    ADD = "add"
    REMOVE = "remove"


@dataclass(frozen=True)
class ListChange:
    change_id: int
    symbol: str
    action: ListAction
    reason: str
    source: str
    """``seed``, ``meeting:<id>``, ``user`` or ``undo:<change id>``."""
    batch_id: str | None
    created_at: datetime


@dataclass(frozen=True)
class ListEntry:
    symbol: str
    reason: str
    added_at: datetime


class UndoRefusedError(Exception):
    """The change cannot be undone; the message says why."""


def _latest_seed_start(changes: Sequence[ListChange]) -> int | None:
    """Index of the first row of the latest seed batch."""
    batch = next(
        (c.batch_id for c in reversed(changes) if c.source == SEED_SOURCE), None
    )
    if batch is None:
        return None
    return next(i for i, c in enumerate(changes) if c.batch_id == batch)


def current_list(changes: Sequence[ListChange]) -> list[ListEntry]:
    """The list now: seed order first, later additions after."""
    start = _latest_seed_start(changes)
    if start is None:
        return []
    entries: dict[str, ListEntry] = {}
    for change in changes[start:]:
        if change.action is ListAction.ADD:
            entries.setdefault(
                change.symbol,
                ListEntry(change.symbol, change.reason, change.created_at),
            )
        else:
            entries.pop(change.symbol, None)
    return list(entries.values())


def undoable(changes: Sequence[ListChange], change_id: int) -> bool:
    start = _latest_seed_start(changes) or 0
    return any(
        c.change_id == change_id and c.source != SEED_SOURCE for c in changes[start:]
    ) and not _changed_after(changes, change_id)


def _changed_after(changes: Sequence[ListChange], change_id: int) -> bool:
    target = next((c for c in changes if c.change_id == change_id), None)
    if target is None:
        return False
    return any(
        c.symbol == target.symbol and c.change_id > change_id
        for c in changes
        if c.source != SEED_SOURCE
    )


def check_undo(
    changes: Sequence[ListChange], change_id: int, pool: Collection[str]
) -> tuple[str, ListAction]:
    """The (symbol, action) that undoes ``change_id``, or UndoRefusedError."""
    index = next((i for i, c in enumerate(changes) if c.change_id == change_id), None)
    if index is None:
        raise UndoRefusedError(f"no change {change_id}")
    change = changes[index]
    if change.source == SEED_SOURCE:
        raise UndoRefusedError("a seed row cannot be undone; regenerate instead")
    start = _latest_seed_start(changes) or 0
    if index < start:
        raise UndoRefusedError("the list was regenerated after this change")
    if _changed_after(changes, change_id):
        raise UndoRefusedError(f"{change.symbol} was changed again afterwards")
    if change.action is ListAction.ADD:
        return change.symbol, ListAction.REMOVE
    if change.symbol not in pool:
        raise UndoRefusedError(f"{change.symbol} is no longer in the eligible pool")
    return change.symbol, ListAction.ADD
