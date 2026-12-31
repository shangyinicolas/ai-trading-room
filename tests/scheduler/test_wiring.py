import asyncio
import shutil
from contextlib import AsyncExitStack
from dataclasses import replace
from pathlib import Path

import pytest

from backend.__main__ import build_services, load_backend_config
from scheduler.service import Scheduler
from tests.backend.harness import make_secrets
from tests.data.test_wiring import REPO_ROOT, _config_dir


def _with_scheduler(config_dir: Path, *, enabled: bool) -> Path:
    target = config_dir / "local" / "scheduler.yaml"
    shutil.copy(REPO_ROOT / "config" / "scheduler.example.yaml", target)
    if enabled:
        text = target.read_text(encoding="utf-8")
        target.write_text(text.replace("enabled: false", "enabled: true"), "utf-8")
    return config_dir


async def test_backend_without_scheduler_config_does_not_schedule(
    tmp_path: Path,
) -> None:
    config = load_backend_config(_config_dir(tmp_path, with_data=False))
    config = config.with_data_dir(tmp_path / "data")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        assert services.scheduler_task is None


async def test_disabled_scheduler_does_not_run(tmp_path: Path) -> None:
    config_dir = _with_scheduler(_config_dir(tmp_path, with_data=False), enabled=False)
    config = load_backend_config(config_dir).with_data_dir(tmp_path / "data")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        assert services.scheduler_task is None


async def test_enabled_scheduler_runs_and_stops_with_the_backend(
    tmp_path: Path,
) -> None:
    config_dir = _with_scheduler(_config_dir(tmp_path, with_data=False), enabled=True)
    config = load_backend_config(config_dir).with_data_dir(tmp_path / "data")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        task = services.scheduler_task
        assert task is not None
        await asyncio.sleep(0.05)
        assert not task.done()
        control = services.scheduler
        assert control is not None
        loop = control._loop  # pyright: ignore[reportPrivateUsage]
        assert isinstance(loop, Scheduler)
        assert loop.reflector is services.reflector
        assert loop.reflector is not None
    assert task.cancelled()


async def test_enabled_scheduler_needs_premarket_and_lite_meetings(
    tmp_path: Path,
) -> None:
    config_dir = _with_scheduler(_config_dir(tmp_path, with_data=False), enabled=True)
    config = load_backend_config(config_dir).with_data_dir(tmp_path / "data")
    kinds = {k: v for k, v in config.meetings.meetings.items() if k != "lite"}
    config = replace(
        config, meetings=config.meetings.model_copy(update={"meetings": kinds})
    )
    async with AsyncExitStack() as stack:
        with pytest.raises(ValueError, match="lite"):
            await build_services(
                config, make_secrets(), stack, embedded_fake_broker=True
            )


async def test_saving_the_scheduler_on_and_off_takes_effect_live(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config_dir = _config_dir(tmp_path, with_data=False)
    config = load_backend_config(config_dir).with_data_dir(tmp_path / "data")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        assert services.live is not None
        assert services.scheduler_task is None
        _with_scheduler(config_dir, enabled=True)
        with caplog.at_level("WARNING"):
            await services.live.reload("scheduler")
        assert services.scheduler_task is not None
        assert services.lists.scheduler_on is True
        assert "without market data" in caplog.text
        _with_scheduler(config_dir, enabled=False)
        await services.live.reload("scheduler")
        assert services.scheduler_task is None
        assert services.lists.scheduler_on is False


async def test_saving_roles_reaches_the_runner_and_the_page(tmp_path: Path) -> None:
    config_dir = _config_dir(tmp_path, with_data=False)
    config = load_backend_config(config_dir).with_data_dir(tmp_path / "data")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        assert services.live is not None
        roles_file = config_dir / "local" / "roles.yaml"
        text = roles_file.read_text(encoding="utf-8")
        roles_file.write_text(
            text.replace("display_name: Trader", "display_name: Head Trader"),
            encoding="utf-8",
        )
        await services.live.reload("roles")
        assert services.roles.get("trader").display_name == "Head Trader"
