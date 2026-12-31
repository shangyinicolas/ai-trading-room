"""The LLM budget check shared by the scheduler and manual reflection."""

from datetime import date, datetime, time
from pathlib import Path

from core.clock import NEW_YORK
from core.settings import load_example_settings
from meeting.store import MeetingStore
from scheduler.budget import over_budget
from scheduler.settings import SchedulerSettings
from tests.meeting.harness import CONFIG_DIR
from tests.scheduler.test_service import _spend  # pyright: ignore[reportPrivateUsage]

SETTINGS = load_example_settings(SchedulerSettings, "scheduler", CONFIG_DIR)
DAY = date(2026, 11, 27)


async def test_no_settings_no_budget(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    try:
        await _spend(store, "9999", datetime.combine(DAY, time(9), tzinfo=NEW_YORK))
        assert await over_budget(store, None, DAY) is None
    finally:
        await store.close()


async def test_daily_budget_reached(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    try:
        assert await over_budget(store, SETTINGS, DAY) is None
        await _spend(
            store,
            str(SETTINGS.daily_budget_usd),
            datetime.combine(DAY, time(9), tzinfo=NEW_YORK),
        )
        reason = await over_budget(store, SETTINGS, DAY)
        assert reason is not None
        assert "daily" in reason
    finally:
        await store.close()


async def test_reflection_has_headroom_but_meetings_do_not(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    try:
        spent = SETTINGS.daily_budget_usd + SETTINGS.reflection_budget_usd / 2
        await _spend(store, str(spent), datetime.combine(DAY, time(9), tzinfo=NEW_YORK))
        assert await over_budget(store, SETTINGS, DAY, reflection=True) is None
        assert await over_budget(store, SETTINGS, DAY) is not None
        await _spend(
            store,
            str(SETTINGS.reflection_budget_usd),
            datetime.combine(DAY, time(10), tzinfo=NEW_YORK),
        )
        assert await over_budget(store, SETTINGS, DAY, reflection=True) is not None
    finally:
        await store.close()
