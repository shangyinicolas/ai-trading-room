from pathlib import Path
from typing import cast

import pytest

from backend.app import create_app
from backend.services import AppServices
from backend.settings import BackendSettings
from core.secrets import Secrets
from core.settings import load_example_settings
from tests.backend.harness import running_backend

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
NO_SERVICES = cast(AppServices, None)


def test_app_refuses_to_start_without_password() -> None:
    secrets = Secrets.model_validate({"AI_TRADER_SESSION_SECRET": "x" * 40})
    with pytest.raises(ValueError, match="AI_TRADER_WEB_PASSWORD"):
        create_app(NO_SERVICES, secrets)


def test_app_refuses_to_start_without_session_secret() -> None:
    secrets = Secrets.model_validate({"AI_TRADER_WEB_PASSWORD": "pw"})
    with pytest.raises(ValueError, match="AI_TRADER_SESSION_SECRET"):
        create_app(NO_SERVICES, secrets)


def test_app_refuses_short_session_secret() -> None:
    secrets = Secrets.model_validate(
        {"AI_TRADER_WEB_PASSWORD": "pw", "AI_TRADER_SESSION_SECRET": "short"}
    )
    with pytest.raises(ValueError, match="32"):
        create_app(NO_SERVICES, secrets)


def test_backend_example_config_loads() -> None:
    settings = load_example_settings(BackendSettings, "backend", CONFIG_DIR)
    assert settings.host == "127.0.0.1"
    assert settings.llm == "fake"


def test_backend_settings_refuse_public_host() -> None:
    with pytest.raises(ValueError, match=r"127\.0\.0\.1"):
        BackendSettings.model_validate(
            {
                **load_example_settings(
                    BackendSettings, "backend", CONFIG_DIR
                ).model_dump(mode="json"),
                "host": "0.0.0.0",
            }
        )


async def test_health_is_public(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# --- login hardening ------------------------------------------------------


def test_app_refuses_short_password() -> None:
    secrets = Secrets.model_validate(
        {"AI_TRADER_WEB_PASSWORD": "short-pw", "AI_TRADER_SESSION_SECRET": "x" * 40}
    )
    with pytest.raises(ValueError, match="12"):
        create_app(NO_SERVICES, secrets)


def test_wildcard_host_refused() -> None:
    example = load_example_settings(BackendSettings, "backend", CONFIG_DIR)
    with pytest.raises(ValueError, match="allowed_hosts"):
        BackendSettings.model_validate(
            example.model_dump() | {"allowed_hosts": ("127.0.0.1", "*")}
        )
