"""Lesson records shared by the store and the rules (no other imports)."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Lesson:
    lesson_id: int
    role_id: str
    text: str
    created_at: datetime
    confirmed_at: datetime
    symbol: str | None = None
    """Set for a lesson on one stock; role lessons have none."""


@dataclass(frozen=True)
class LessonPlan:
    add: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    """(role id, text) of new lessons."""
    symbol_add: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    """(symbol, text) of new lessons on one stock."""
    replace: list[tuple[int, str]] = field(default_factory=list[tuple[int, str]])
    """(old lesson id, new text)."""
    remove: list[int] = field(default_factory=list[int])
    confirm: list[int] = field(default_factory=list[int])
    notes: list[str] = field(default_factory=list[str])
    """Why an operation was changed or dropped."""
