import shutil
from contextlib import AsyncExitStack
from pathlib import Path

from backend.__main__ import build_services, load_backend_config
from tests.backend.harness import make_secrets

REPO_ROOT = Path(__file__).resolve().parents[2]
NAMES = ("risk", "universe", "broker", "roles", "meeting", "pricing", "backend")


def _config_dir(tmp_path: Path, *, with_data: bool) -> Path:
    config_dir = tmp_path / "config"
    (config_dir / "local").mkdir(parents=True)
    for name in (*NAMES, "data") if with_data else NAMES:
        shutil.copy(
            REPO_ROOT / "config" / f"{name}.example.yaml",
            config_dir / "local" / f"{name}.yaml",
        )
    return config_dir


async def test_backend_starts_without_data_config(tmp_path: Path) -> None:
    config = load_backend_config(_config_dir(tmp_path, with_data=False))
    config = config.with_data_dir(tmp_path / "data")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        assert services.runner.data_servers == ()


async def test_embedded_backend_gets_in_process_data_servers(tmp_path: Path) -> None:
    config = load_backend_config(_config_dir(tmp_path, with_data=True))
    config = config.with_data_dir(tmp_path / "data")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, make_secrets(), stack, embedded_fake_broker=True
        )
        assert set(services.runner.data_servers) == {
            "market-data",
            "fundamentals",
            "news",
            "risk-status",
            "social",
        }
        status = await services.runner.toolbox_client("risk-status").call_tool(
            "get_risk_status", {}
        )
    assert status.structured_content is not None
    assert status.structured_content["remaining_opening_orders"] == 5
