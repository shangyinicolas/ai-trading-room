from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from core.clock import SystemClock
from core.settings import BrokerSettings, load_example_settings
from mcp_servers.broker.__main__ import build_adapter
from mcp_servers.broker.moomoo import MoomooAdapter
from mcp_servers.broker.store import TradingStore
from tests.meeting.harness import CONFIG_DIR

EXAMPLE = load_example_settings(BrokerSettings, "broker", CONFIG_DIR)


def _moomoo(**overrides: Any) -> dict[str, Any]:
    values = EXAMPLE.model_dump()
    values.update(
        {
            "adapter": "moomoo",
            "virtual_capital_usd": "700",
            "moomoo": {"host": "127.0.0.1", "port": 11111, "trd_env": "SIMULATE"},
        }
    )
    values.update(overrides)
    return values


def test_example_config_still_loads() -> None:
    assert EXAMPLE.adapter == "fake"


def test_moomoo_paper_settings_load() -> None:
    settings = BrokerSettings.model_validate(_moomoo())
    assert settings.moomoo is not None
    assert settings.moomoo.trd_env == "SIMULATE"
    assert settings.moomoo.acc_id is None


def test_real_trading_env_is_refused() -> None:
    with pytest.raises(ValidationError):
        BrokerSettings.model_validate(
            _moomoo(moomoo={"host": "127.0.0.1", "port": 11111, "trd_env": "REAL"})
        )


def test_moomoo_may_use_the_whole_account() -> None:
    settings = BrokerSettings.model_validate(_moomoo(virtual_capital_usd=None))
    assert settings.virtual_capital_usd is None


def test_moomoo_needs_its_section() -> None:
    with pytest.raises(ValidationError, match="moomoo"):
        BrokerSettings.model_validate(_moomoo(moomoo=None))


async def test_gateway_builds_the_moomoo_adapter_without_connecting(
    tmp_path: Path,
) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        settings = BrokerSettings.model_validate(_moomoo())
        adapter = build_adapter(settings, store, SystemClock())
        assert adapter.kind == "moomoo-simulate"
        assert isinstance(adapter, MoomooAdapter)
        await adapter.close()
        fake = build_adapter(EXAMPLE, store, SystemClock())
        assert fake.kind == "fake"
    finally:
        await store.close()


class _Yahoo:
    def __init__(self, answer: object) -> None:
        self.answer = answer
        self.calls = 0

    async def next_earnings(self, symbol: str) -> object:
        self.calls += 1
        return self.answer


async def test_earnings_lookup_is_cached_per_day_and_fails_closed() -> None:
    from datetime import UTC, date, datetime

    from core.clock import FixedClock
    from mcp_servers.broker.__main__ import cached_earnings
    from mcp_servers.data.models import Unavailable

    clock = FixedClock(datetime(2026, 11, 18, 15, tzinfo=UTC))
    yahoo = _Yahoo(date(2027, 2, 24))
    lookup = cached_earnings(yahoo, clock)  # type: ignore[arg-type]
    assert await lookup("NVDA") == date(2027, 2, 24)
    assert await lookup("NVDA") == date(2027, 2, 24)
    assert yahoo.calls == 1
    down = cached_earnings(_Yahoo(Unavailable(reason="x", source="yfinance")), clock)  # type: ignore[arg-type]
    with pytest.raises(ConnectionError):
        await down("NVDA")


def test_fake_adapter_refuses_virtual_capital() -> None:
    # The fake keeps no ledger, so a cap would hide losses from the halts.
    values = EXAMPLE.model_dump()
    values["virtual_capital_usd"] = "1000"
    with pytest.raises(ValidationError, match="virtual_capital_usd"):
        BrokerSettings.model_validate(values)
