from pathlib import Path

import pytest

from core.settings import (
    BrokerSettings,
    RiskSettings,
    UniverseSettings,
    load_example_settings,
)

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"


@pytest.fixture
def risk() -> RiskSettings:
    return load_example_settings(RiskSettings, "risk", CONFIG_DIR)


@pytest.fixture
def universe() -> UniverseSettings:
    return load_example_settings(UniverseSettings, "universe", CONFIG_DIR)


@pytest.fixture
def broker_settings() -> BrokerSettings:
    return load_example_settings(BrokerSettings, "broker", CONFIG_DIR)
