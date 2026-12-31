from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from core.clock import SystemClock
from core.domain import OrderStatus
from core.settings import BrokerSettings, load_example_settings
from mcp_servers.broker.__main__ import build_adapter
from mcp_servers.broker.moomoo import MoomooAdapter
from mcp_servers.broker.risk import OrderIntent, Rejection, parse_order_intent
from mcp_servers.broker.store import TradingStore
from tests.broker.test_service import order
from tests.meeting.harness import CONFIG_DIR

EXAMPLE = load_example_settings(BrokerSettings, "broker", CONFIG_DIR)


class _Trade:
    """A real account whose trading is still locked in OpenD."""

    def __init__(self) -> None:
        self.placed: dict[str, Any] = {}

    def place_order(self, **kwargs: Any) -> tuple[int, Any]:
        self.placed = kwargs
        return -1, "unlock needed"

    def close(self) -> None:
        pass


def _buy() -> OrderIntent:
    intent = parse_order_intent(order(decision_id="d-1", qty="1"))
    assert not isinstance(intent, Rejection)
    return intent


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


REAL = {"host": "127.0.0.1", "port": 11111, "trd_env": "REAL", "acc_id": 7}


@pytest.mark.parametrize("acc_id", [None, 0])
def test_real_money_needs_a_named_account(acc_id: int | None) -> None:
    with pytest.raises(ValidationError, match="acc_id"):
        BrokerSettings.model_validate(_moomoo(moomoo={**REAL, "acc_id": acc_id}))


def test_real_money_loads_with_an_account() -> None:
    settings = BrokerSettings.model_validate(_moomoo(moomoo=REAL))
    assert settings.moomoo is not None
    assert settings.moomoo.trd_env == "REAL"


def test_the_example_config_never_starts_on_real_money() -> None:
    text = (CONFIG_DIR / "broker.example.yaml").read_text("utf-8")
    assert "trd_env: SIMULATE" in text
    assert "trd_env: REAL" not in text


async def test_real_orders_go_to_the_named_account(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    trade = _Trade()
    adapter = MoomooAdapter(
        quote_ctx_factory=lambda: None,
        trade_ctx_factory=lambda: trade,
        store=store,
        capital_usd=None,
        clock=SystemClock(),
        trd_env="REAL",
        acc_id=7,
    )
    try:
        assert adapter.kind == "moomoo-real"
        update = await adapter.submit_order("o-1", _buy())
    finally:
        await adapter.close()
        await store.close()
    assert (trade.placed["trd_env"], trade.placed["acc_id"]) == ("REAL", 7)
    # moomoo refuses while trading is locked in OpenD; nothing is left open.
    assert update.status is OrderStatus.REJECTED
    assert "unlock" in update.raw["message"]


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
