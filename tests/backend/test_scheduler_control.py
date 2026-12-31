"""The scheduler loop starts, stops and takes new settings without a restart."""

import asyncio
from decimal import Decimal

from backend.scheduler_control import SchedulerControl
from scheduler.settings import SchedulerSettings

BASE = SchedulerSettings(
    enabled=True, daily_budget_usd=Decimal(2), monthly_budget_usd=Decimal(20)
)


class _Loop:
    def __init__(self, settings: SchedulerSettings) -> None:
        self.settings = settings

    async def run_forever(self) -> None:
        await asyncio.sleep(3600)


def _control() -> tuple[SchedulerControl, list[_Loop]]:
    built: list[_Loop] = []

    def build(settings: SchedulerSettings) -> _Loop:
        built.append(_Loop(settings))
        return built[-1]

    return SchedulerControl(build), built


async def test_enable_starts_and_disable_stops() -> None:
    control, built = _control()
    await control.apply(BASE)
    assert control.running
    task = control.task
    assert task is not None
    await control.apply(BASE.model_copy(update={"enabled": False}))
    assert not control.running
    assert task.cancelled()
    assert len(built) == 1


async def test_none_means_off() -> None:
    control, _ = _control()
    await control.apply(None)
    assert not control.running
    assert control.task is None


async def test_new_settings_reach_the_running_loop_without_a_restart() -> None:
    control, built = _control()
    await control.apply(BASE)
    task = control.task
    await control.apply(BASE.model_copy(update={"tick_s": 5.0}))
    assert control.task is task
    assert built[0].settings.tick_s == 5.0
    await control.close()
    assert not control.running
