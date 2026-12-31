from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from core.calendar import TradingCalendar
from core.clock import NEW_YORK
from core.settings import load_example_settings
from meeting.config import ReflectionConfig
from scheduler.schedule import Job, JobKind, due_jobs
from scheduler.settings import SchedulerSettings
from tests.meeting.harness import CONFIG_DIR

CALENDAR = TradingCalendar()
SETTINGS = load_example_settings(SchedulerSettings, "scheduler", CONFIG_DIR)
WEDNESDAY = date(2026, 11, 18)
THANKSGIVING = date(2026, 11, 26)


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=NEW_YORK)


def _kinds(jobs: list[Job]) -> dict[JobKind, Job]:
    return {job.kind: job for job in jobs}


def test_example_config_is_off_with_budgets() -> None:
    assert SETTINGS.enabled is False
    assert SETTINGS.daily_budget_usd > 0
    assert SETTINGS.move_threshold_pct == Decimal("0.03")


def test_premarket_due_in_window() -> None:
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 8, 31), CALENDAR, SETTINGS, set()))
    premarket = jobs[JobKind.PREMARKET]
    assert premarket.key == "premarket:2026-11-18"
    assert premarket.missed is False
    assert JobKind.RELEASE not in jobs


def test_nothing_before_premarket() -> None:
    assert due_jobs(_at(WEDNESDAY, 8, 29), CALENDAR, SETTINGS, set()) == []


def test_premarket_missed_after_open() -> None:
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 9, 40), CALENDAR, SETTINGS, set()))
    assert jobs[JobKind.PREMARKET].missed is True
    assert jobs[JobKind.RELEASE].missed is False


def test_nothing_on_holidays_or_weekends() -> None:
    assert due_jobs(_at(THANKSGIVING, 9, 0), CALENDAR, SETTINGS, set()) == []
    assert due_jobs(_at(date(2026, 11, 21), 9, 0), CALENDAR, SETTINGS, set()) == []


def test_finished_jobs_not_returned() -> None:
    finished = {"premarket:2026-11-18", "release:2026-11-18"}
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 10, 0), CALENDAR, SETTINGS, finished))
    assert set(jobs) == {JobKind.MOVE_CHECK}


def test_release_due_between_open_and_close_then_missed() -> None:
    finished = {"premarket:2026-11-18"}
    at_open = _kinds(due_jobs(_at(WEDNESDAY, 9, 30), CALENDAR, SETTINGS, finished))
    assert at_open[JobKind.RELEASE].missed is False
    late = _kinds(due_jobs(_at(WEDNESDAY, 16, 5), CALENDAR, SETTINGS, finished))
    assert late[JobKind.RELEASE].missed is True


def test_move_check_only_in_hours() -> None:
    finished = {"premarket:2026-11-18", "release:2026-11-18"}
    # Regular hours only: before the open the day's change is yesterday's, and
    # there are no session rules yet for orders outside regular hours.
    assert due_jobs(_at(WEDNESDAY, 9, 29), CALENDAR, SETTINGS, finished) == []
    assert due_jobs(_at(WEDNESDAY, 16, 0), CALENDAR, SETTINGS, finished) == []
    jobs = due_jobs(_at(WEDNESDAY, 15, 59), CALENDAR, SETTINGS, finished)
    assert [j.key for j in jobs] == ["move-check:2026-11-18"]


def test_move_window_outside_regular_hours_is_refused() -> None:
    with pytest.raises(ValidationError):
        SchedulerSettings.model_validate(
            {**SETTINGS.model_dump(), "move_check_from": "04:00"}
        )


def test_reprice_gap_must_be_above_zero() -> None:
    # 0 would cancel nearly every queued order at the open.
    with pytest.raises(ValidationError):
        SchedulerSettings.model_validate(
            {**SETTINGS.model_dump(), "reprice_max_gap_pct": "0"}
        )
    small = SchedulerSettings.model_validate(
        {**SETTINGS.model_dump(), "reprice_max_gap_pct": "0.001"}
    )
    assert small.reprice_max_gap_pct == Decimal("0.001")


def test_early_close_day_uses_the_real_close() -> None:
    day_after_thanksgiving = date(2026, 11, 27)
    finished = {"premarket:2026-11-27"}
    jobs = _kinds(
        due_jobs(_at(day_after_thanksgiving, 13, 5), CALENDAR, SETTINGS, finished)
    )
    assert jobs[JobKind.RELEASE].missed is True
    assert JobKind.MOVE_CHECK not in jobs


WEDNESDAY_REFLECTION = ReflectionConfig(weekday=2)


def test_reflection_due_on_its_day_after_its_time() -> None:
    jobs = _kinds(
        due_jobs(
            _at(WEDNESDAY, 16, 31),
            CALENDAR,
            SETTINGS,
            set(),
            reflection=WEDNESDAY_REFLECTION,
        )
    )
    job = jobs[JobKind.REFLECTION]
    assert job.key == "reflection:2026-11-18"
    assert not job.missed


def test_reflection_not_due_before_time_or_other_day() -> None:
    before = due_jobs(
        _at(WEDNESDAY, 16, 29),
        CALENDAR,
        SETTINGS,
        set(),
        reflection=WEDNESDAY_REFLECTION,
    )
    assert JobKind.REFLECTION not in _kinds(before)
    friday = due_jobs(
        _at(WEDNESDAY, 17), CALENDAR, SETTINGS, set(), reflection=ReflectionConfig()
    )
    assert JobKind.REFLECTION not in _kinds(friday)
    done = due_jobs(
        _at(WEDNESDAY, 17),
        CALENDAR,
        SETTINGS,
        {"reflection:2026-11-18"},
        reflection=WEDNESDAY_REFLECTION,
    )
    assert JobKind.REFLECTION not in _kinds(done)


def test_reflection_disabled_or_missing() -> None:
    off = ReflectionConfig(weekday=2, enabled=False)
    assert JobKind.REFLECTION not in _kinds(
        due_jobs(_at(WEDNESDAY, 17), CALENDAR, SETTINGS, set(), reflection=off)
    )
    assert JobKind.REFLECTION not in _kinds(
        due_jobs(_at(WEDNESDAY, 17), CALENDAR, SETTINGS, set())
    )


def test_reflection_skips_holidays() -> None:
    thursday = ReflectionConfig(weekday=3)
    assert JobKind.REFLECTION not in _kinds(
        due_jobs(_at(THANKSGIVING, 17), CALENDAR, SETTINGS, set(), reflection=thursday)
    )


def test_next_premarket_is_today_before_the_start_and_the_next_trading_day_after() -> (
    None
):
    from scheduler.schedule import next_premarket_at

    assert next_premarket_at(_at(WEDNESDAY, 7), CALENDAR, SETTINGS) == _at(
        WEDNESDAY, 8, 30
    )
    assert next_premarket_at(_at(WEDNESDAY, 9), CALENDAR, SETTINGS) == _at(
        date(2026, 11, 19), 8, 30
    )


def test_next_premarket_skips_holidays_and_weekends() -> None:
    from scheduler.schedule import next_premarket_at

    # Wednesday after the start: Thursday is Thanksgiving, so Friday.
    after = _at(date(2026, 11, 25), 12)
    assert next_premarket_at(after, CALENDAR, SETTINGS) == _at(
        date(2026, 11, 27), 8, 30
    )
    friday_night = _at(date(2026, 11, 27), 20)
    assert next_premarket_at(friday_night, CALENDAR, SETTINGS) == _at(
        date(2026, 11, 30), 8, 30
    )


def test_next_premarket_gives_up_without_a_trading_day() -> None:
    from scheduler.schedule import next_premarket_at

    assert (
        next_premarket_at(_at(WEDNESDAY, 12), CALENDAR, SETTINGS, days_ahead=0) is None
    )


def test_track_record_due_after_its_time() -> None:
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 17, 5), CALENDAR, SETTINGS, set()))
    job = jobs[JobKind.TRACK_RECORD]
    assert job.key == "track-record:2026-11-18"
    assert not job.missed


def test_track_record_not_due_before_its_time() -> None:
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 16, 30), CALENDAR, SETTINGS, set()))
    assert JobKind.TRACK_RECORD not in jobs


def test_track_record_not_on_weekend_or_when_finished() -> None:
    assert due_jobs(_at(date(2026, 11, 21), 18), CALENDAR, SETTINGS, set()) == []
    finished = {"track-record:2026-11-18"}
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 18), CALENDAR, SETTINGS, finished))
    assert JobKind.TRACK_RECORD not in jobs


def test_track_record_must_follow_close() -> None:
    with pytest.raises(ValidationError):
        SchedulerSettings.model_validate(
            {**SETTINGS.model_dump(), "track_record_at": "15:59"}
        )


def test_strategy_lab_due_after_its_time() -> None:
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 17, 5), CALENDAR, SETTINGS, set()))
    assert JobKind.STRATEGY_LAB not in jobs
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 17, 10), CALENDAR, SETTINGS, set()))
    assert jobs[JobKind.STRATEGY_LAB].key == "strategy-lab:2026-11-18"
    finished = {"strategy-lab:2026-11-18"}
    jobs = _kinds(due_jobs(_at(WEDNESDAY, 18), CALENDAR, SETTINGS, finished))
    assert JobKind.STRATEGY_LAB not in jobs


def test_strategy_lab_must_follow_close() -> None:
    with pytest.raises(ValidationError):
        SchedulerSettings.model_validate(
            {**SETTINGS.model_dump(), "strategy_lab_at": "15:59"}
        )


def test_strategy_lab_thresholds_come_from_the_example() -> None:
    lab = SETTINGS.strategy_lab
    assert lab.cost_bps == Decimal(10)
    assert (lab.backtest_days, lab.min_live_days, lab.min_entries) == (250, 40, 20)
    assert lab.demote_hit_rate == Decimal("0.45")
