import shutil
from contextlib import AsyncExitStack
from pathlib import Path

import httpx
import pytest

from backend.__main__ import build_services, load_backend_config
from backend.app import create_app
from core.settings import ConfigMissingError
from tests.backend.harness import make_secrets

REPO_ROOT = Path(__file__).resolve().parents[2]
NAMES = ("risk", "universe", "broker", "roles", "meeting", "pricing", "backend")


def _config_dir(tmp_path: Path) -> Path:
    config_dir = tmp_path / "config"
    (config_dir / "local").mkdir(parents=True)
    for name in NAMES:
        shutil.copy(
            REPO_ROOT / "config" / f"{name}.example.yaml",
            config_dir / "local" / f"{name}.yaml",
        )
    return config_dir


async def test_embedded_services_start_and_close(tmp_path: Path) -> None:
    config = load_backend_config(_config_dir(tmp_path))
    config = config.with_data_dir(tmp_path / "data")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        app = create_app(services, make_secrets())
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1"
        ) as client:
            health = await client.get("/api/health")
        account = await services.readonly.get_account()
    assert health.status_code == 200
    assert account.cash_usd == 10000
    assert (tmp_path / "data" / "meetings.db").exists()


def test_missing_local_config_is_reported(tmp_path: Path) -> None:
    with pytest.raises(ConfigMissingError, match="backend"):
        load_backend_config(tmp_path)


def test_unpriced_dispatch_model_is_refused(tmp_path: Path) -> None:
    config_dir = _config_dir(tmp_path)
    meeting = config_dir / "local" / "meeting.yaml"
    text = meeting.read_text(encoding="utf-8")
    meeting.write_text(
        text.replace("dispatch_model: null", "dispatch_model: ghost-model"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ghost-model"):
        load_backend_config(config_dir)


async def test_startup_fails_running_reflections(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from meeting.store import MeetingStore

    config = load_backend_config(_config_dir(tmp_path))
    config = config.with_data_dir(tmp_path / "data")
    (tmp_path / "data").mkdir()
    store = await MeetingStore.open(tmp_path / "data" / "meetings.db")
    await store.start_reflection("manual", datetime(2026, 11, 27, tzinfo=UTC))
    await store.close()
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        assert services.reflector is not None
        assert services.reflector.problem() is None
        record = (await services.store.reflections())[0]
    assert record.status == "failed"
    assert record.error == "backend restarted"
