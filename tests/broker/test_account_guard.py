"""A real-money account never shares its trading database."""

from pathlib import Path

import pytest

from core.settings import BrokerSettings
from mcp_servers.broker.account_guard import (
    WrongDatabaseError,
    account_key,
    claim_database,
)
from mcp_servers.broker.store import TradingStore
from tests.broker.conftest import ServiceFactory
from tests.broker.test_moomoo_settings import EXAMPLE, REAL, _moomoo

REAL_KEY = "moomoo-real:7"


def test_account_keys() -> None:
    assert account_key(EXAMPLE) == "fake"
    paper = BrokerSettings.model_validate(_moomoo())
    assert account_key(paper) == "moomoo-simulate"
    real = BrokerSettings.model_validate(_moomoo(moomoo=REAL))
    assert account_key(real) == REAL_KEY


async def test_a_fresh_database_serves_a_real_account_again_and_again(
    tmp_path: Path,
) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        await claim_database(store, REAL_KEY)
        await claim_database(store, REAL_KEY)
        assert await store.broker_account() == REAL_KEY
    finally:
        await store.close()


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("moomoo-simulate", REAL_KEY),
        ("fake", REAL_KEY),
        (REAL_KEY, "moomoo-simulate"),
        (REAL_KEY, "fake"),
        (REAL_KEY, "moomoo-real:8"),
    ],
)
async def test_a_real_account_shares_with_nobody(
    tmp_path: Path, first: str, second: str
) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        await claim_database(store, first)
        with pytest.raises(WrongDatabaseError, match="db_path") as refused:
            await claim_database(store, second)
        assert "7" not in str(refused.value)
        assert await store.broker_account() == first
    finally:
        await store.close()


async def test_fake_and_paper_may_still_follow_each_other(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        await claim_database(store, "fake")
        await claim_database(store, "moomoo-simulate")
        assert await store.broker_account() == "moomoo-simulate"
    finally:
        await store.close()


async def test_a_used_database_from_before_the_record_is_refused(
    make_service: ServiceFactory, db_path: Path
) -> None:
    service = await make_service()
    await service.get_risk_status()
    store = await TradingStore.open(db_path)
    try:
        with pytest.raises(WrongDatabaseError):
            await claim_database(store, REAL_KEY)
        await claim_database(store, "moomoo-simulate")
    finally:
        await store.close()
