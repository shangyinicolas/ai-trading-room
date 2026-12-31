"""Which scheduled jobs are due now (pure; no I/O)."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

from core.calendar import TradingCalendar
from core.clock import NEW_YORK, require_aware
from meeting.config import ReflectionConfig
from scheduler.settings import SchedulerSettings


class JobKind(StrEnum):
    PREMARKET = "premarket"
    RELEASE = "release"
    MOVE_CHECK = "move-check"
    REFLECTION = "reflection"
    TRACK_RECORD = "track-record"
    STRATEGY_LAB = "strategy-lab"


@dataclass(frozen=True)
class Job:
    kind: JobKind
    key: str
    day: date
    missed: bool = False
    """The window has passed; record it, do not run it."""


def due_jobs(
    now: datetime,
    calendar: TradingCalendar,
    settings: SchedulerSettings,
    finished: Collection[str],
    *,
    reflection: ReflectionConfig | None = None,
) -> list[Job]:
    """Jobs to handle at ``now``; ``finished`` holds keys already dealt with."""
    local = require_aware(now).astimezone(NEW_YORK)
    day = local.date()
    if not calendar.is_trading_day(day):
        return []
    clock = local.time()
    # On early-close days (13:00) the real close ends the release and move windows.
    close = min(settings.close_at, calendar.close_time(day) or settings.close_at)
    jobs: list[Job] = []
    premarket = f"{JobKind.PREMARKET}:{day.isoformat()}"
    if premarket not in finished and clock >= settings.premarket_at:
        missed = clock >= settings.open_at
        jobs.append(Job(JobKind.PREMARKET, premarket, day, missed))
    release = f"{JobKind.RELEASE}:{day.isoformat()}"
    if release not in finished and clock >= settings.open_at:
        missed = clock >= close
        jobs.append(Job(JobKind.RELEASE, release, day, missed))
    if settings.move_check_from <= clock < min(settings.move_check_until, close):
        key = f"{JobKind.MOVE_CHECK}:{day.isoformat()}"
        jobs.append(Job(JobKind.MOVE_CHECK, key, day))
    if (
        reflection is not None
        and reflection.enabled
        and day.weekday() == reflection.weekday
        and clock >= reflection.at
    ):
        key = f"{JobKind.REFLECTION}:{day.isoformat()}"
        if key not in finished:
            jobs.append(Job(JobKind.REFLECTION, key, day))
    track_record = f"{JobKind.TRACK_RECORD}:{day.isoformat()}"
    if track_record not in finished and clock >= settings.track_record_at:
        jobs.append(Job(JobKind.TRACK_RECORD, track_record, day))
    strategy_lab = f"{JobKind.STRATEGY_LAB}:{day.isoformat()}"
    if strategy_lab not in finished and clock >= settings.strategy_lab_at:
        jobs.append(Job(JobKind.STRATEGY_LAB, strategy_lab, day))
    return jobs


def next_premarket_at(
    now: datetime,
    calendar: TradingCalendar,
    settings: SchedulerSettings,
    *,
    days_ahead: int = 10,
) -> datetime | None:
    """When the next scheduled pre-market meeting starts: the first trading day's
    ``premarket_at`` after ``now``. It ignores the quiet-morning check, which may
    replace that meeting by one manager check; None if no trading day is found
    within ``days_ahead`` days."""
    local = require_aware(now).astimezone(NEW_YORK)
    for offset in range(days_ahead + 1):
        day = local.date() + timedelta(days=offset)
        if not calendar.is_trading_day(day):
            continue
        start = datetime.combine(day, settings.premarket_at, tzinfo=NEW_YORK)
        if start > local:
            return start
    return None
