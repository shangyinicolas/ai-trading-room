"""Time zones and an injectable clock."""

from datetime import UTC, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

__all__ = ["NEW_YORK", "UTC", "Clock", "FixedClock", "SystemClock"]

NEW_YORK = ZoneInfo("America/New_York")


def require_aware(moment: datetime) -> datetime:
    """Return ``moment`` unchanged, raising ValueError if it has no timezone."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("datetime must carry a timezone")
    return moment


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    """A clock that only moves when told to; for tests and replays."""

    def __init__(self, start: datetime) -> None:
        self._now = require_aware(start)

    def now(self) -> datetime:
        return self._now

    def set(self, moment: datetime) -> None:
        self._now = require_aware(moment)

    def advance(self, seconds: float) -> None:
        self._now = self._now + timedelta(seconds=seconds)
