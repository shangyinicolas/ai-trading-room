"""Keeps a real-money account's database apart from every other account's."""

from core.settings import BrokerSettings
from mcp_servers.broker.store import TradingStore

_REAL = "moomoo-real:"


class WrongDatabaseError(Exception):
    """The database holds another account's trades."""


def account_key(broker: BrokerSettings) -> str:
    if broker.adapter == "moomoo" and broker.moomoo is not None:
        if broker.moomoo.trd_env == "REAL":
            return f"{_REAL}{broker.moomoo.acc_id}"
        return "moomoo-simulate"
    return "fake"


async def claim_database(store: TradingStore, account: str) -> None:
    """Record whose database this is, before anything else touches it.

    Raises when a real account would share it, in either direction. Paper and
    fake accounts may follow each other, as they always could.
    """
    last = await store.broker_account()
    if last is None and (
        await store.load_risk_state() is not None or await store.list_orders()
    ):
        # Used before this record existed, so by a paper or fake account.
        last = "paper"
    is_real = account.startswith(_REAL) or (last or "").startswith(_REAL)
    if last is not None and last != account and is_real:
        # The message names no account number: it ends up in logs.
        raise WrongDatabaseError(
            "this trading database belongs to another account; a real-money "
            "account needs its own db_path in config/local/broker.yaml"
        )
    await store.save_broker_account(account)
