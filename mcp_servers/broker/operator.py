"""Operator commands for the broker, run at the machine.

``uv run python -m mcp_servers.broker clear-drawdown`` lifts the drawdown halt;
``uv run python -m mcp_servers.broker cash-flow <amount_usd>`` records a deposit
(positive) or withdrawal (negative) on the whole account, for a broker that
cannot report them itself (moomoo paper). Both refuse while the broker runs and
only write a request; the broker applies it at its next start, under its lock
and with live equity, so nothing races the running gateway.
"""

import socket
from collections.abc import Callable, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path

from core.clock import Clock, SystemClock
from core.settings import BrokerSettings, load_settings
from mcp_servers.broker.store import TradingStore

_LOCALHOST = "127.0.0.1"
USAGE = "usage: python -m mcp_servers.broker [clear-drawdown | cash-flow <amount_usd>]"


class OperatorError(Exception):
    """A command that must not run; the message says why."""


def broker_running(port: int) -> bool:
    """Whether something answers on the broker's trading port."""
    try:
        with socket.create_connection((_LOCALHOST, port), timeout=0.5):
            return True
    except OSError:
        return False


async def request(
    broker: BrokerSettings,
    db_path: Path,
    args: Sequence[str],
    *,
    clock: Clock | None = None,
    is_running: Callable[[int], bool] = broker_running,
) -> str:
    """Record the operator's request; returns what will happen at the next start."""
    match list(args):
        case ["clear-drawdown"]:
            kind, amount = "clear_drawdown", None
        case ["cash-flow", raw]:
            moomoo = broker.moomoo
            if moomoo is not None and moomoo.trd_env != "SIMULATE":
                raise OperatorError(
                    "this broker reports deposits and withdrawals itself; "
                    "recording one by hand would count it twice"
                )
            if broker.virtual_capital_usd is not None:
                raise OperatorError(
                    "with a virtual ledger, change virtual_capital_usd in "
                    "broker.yaml instead; the broker records the difference as a "
                    "cash flow at its start"
                )
            try:
                amount = Decimal(raw)
            except InvalidOperation as error:
                raise OperatorError(f"not an amount: {raw!r}") from error
            if not amount.is_finite() or amount == 0:
                raise OperatorError(f"not an amount: {raw!r}")
            kind = "cash_flow"
        case _:
            raise OperatorError(USAGE)
    if is_running(broker.trading_port):
        raise OperatorError("stop the broker first; it applies the request at start")
    store = await TradingStore.open(db_path)
    try:
        await store.add_operator_request(kind, amount, (clock or SystemClock()).now())
    finally:
        await store.close()
    return f"{kind} recorded; it is applied when the broker next starts"


async def run(config_dir: Path, root: Path, args: Sequence[str]) -> int:
    broker = load_settings(BrokerSettings, "broker", config_dir)
    db_path = broker.db_path if broker.db_path.is_absolute() else root / broker.db_path
    try:
        print(await request(broker, db_path, args))
    except OperatorError as error:
        print(error)
        return 1
    return 0
