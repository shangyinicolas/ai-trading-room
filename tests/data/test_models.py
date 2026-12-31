from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.settings import load_example_settings
from mcp_servers.data.models import QuoteSnapshot, Unavailable
from mcp_servers.data.settings import DataSettings

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
NOW = datetime(2026, 11, 18, 20, 0, tzinfo=UTC)


def test_example_data_config_loads() -> None:
    settings = load_example_settings(DataSettings, "data", CONFIG_DIR)
    assert settings.yfinance_enabled
    assert settings.moomoo_port == 11111


def test_quote_rejects_float_price() -> None:
    with pytest.raises(ValidationError):
        QuoteSnapshot(
            symbol="NVDA",
            price_usd=180.5,  # type: ignore[arg-type]
            change_pct=None,
            volume=None,
            as_of=NOW,
            source="yfinance",
        )


def test_quote_requires_aware_time() -> None:
    with pytest.raises(ValidationError):
        QuoteSnapshot(
            symbol="NVDA",
            price_usd=Decimal("180.5"),
            change_pct=None,
            volume=None,
            as_of=datetime(2026, 11, 18, 20, 0),  # noqa: DTZ001
            source="yfinance",
        )


def test_unavailable_carries_reason_and_source() -> None:
    gone = Unavailable(reason="timeout", source="moomoo")
    assert gone.model_dump() == {
        "unavailable": True,
        "reason": "timeout",
        "source": "moomoo",
    }
