"""Run the guard: ``uv run python -m guard``.

Needs the broker gateway running (``python -m mcp_servers.broker``) and
``config/local/guard.yaml`` plus ``universe.yaml``. Market data for ATR comes
from a ``market-data`` child process when ``config/local/data.yaml`` exists;
without it stops and take-profits are not set, but drawdown and inverse ETF
rules still work.
"""

import asyncio
import logging
from contextlib import AsyncExitStack
from decimal import Decimal
from pathlib import Path

import httpx
from mcp.client import Client

from core.calendar import TradingCalendar
from core.clock import SystemClock
from core.secrets import load_secrets, trading_token
from core.settings import ConfigMissingError, UniverseSettings, load_settings
from guard.broker import BrokerOrder, McpGuardBroker, PlaceResult, RiskFlags
from guard.health import beat
from guard.rules import Holding, SellAction
from guard.service import GatewaySessionLostError, Guard
from guard.settings import GuardSettings
from guard.store import GuardStore
from mcp_servers.data.launch import server_params
from meeting.broker_gateway import trading_client
from notify.notifier import notifier_from_secrets

PROJECT_ROOT = Path(__file__).resolve().parents[1]
logger = logging.getLogger("guard")


class _NoGateway:
    """Stands in until the first connection; every call fails like a dead gateway."""

    async def holdings(self) -> list[Holding]:
        raise ConnectionError("not connected")

    async def equity(self) -> Decimal:
        raise ConnectionError("not connected")

    async def risk_flags(self) -> RiskFlags:
        raise ConnectionError("not connected")

    async def orders(self) -> list[BrokerOrder]:
        raise ConnectionError("not connected")

    async def atr(self, symbol: str) -> Decimal | None:
        return None

    async def plan_levels(self, symbol: str) -> tuple[Decimal, Decimal] | None:
        return None

    async def sell(self, action: SellAction) -> PlaceResult:
        raise ConnectionError("not connected")

    async def cancel(self, order_id: str) -> None:
        raise ConnectionError("not connected")


async def _market_client(
    stack: AsyncExitStack, config_dir: Path, project_root: Path
) -> Client | None:
    if not (config_dir / "local" / "data.yaml").is_file():
        logger.warning("no data.yaml: stops and take-profits stay unset")
        return None
    params = server_params("market-data", project_root)
    try:
        return await stack.enter_async_context(Client(params))
    except Exception as error:
        logger.warning("market-data did not start: %s", error)
        return None


async def run(project_root: Path = PROJECT_ROOT) -> None:
    config_dir = project_root / "config"
    try:
        settings = load_settings(GuardSettings, "guard", config_dir)
        universe = load_settings(UniverseSettings, "universe", config_dir)
    except ConfigMissingError as error:
        raise SystemExit(str(error)) from error
    secrets = load_secrets(project_root / ".env")
    token = trading_token(secrets)
    data_dir = settings.data_dir
    if not data_dir.is_absolute():
        data_dir = project_root / data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    async with AsyncExitStack() as stack:
        # A short total timeout: pushes must not hold up the next round of sells.
        http = await stack.enter_async_context(httpx.AsyncClient(timeout=5))
        notifier = notifier_from_secrets(secrets, http)
        store = await GuardStore.open(data_dir / "guard.db")
        stack.push_async_callback(store.close)
        market = await _market_client(stack, config_dir, project_root)
        guard = Guard(
            settings=settings,
            broker=_NoGateway(),
            store=store,
            notifier=notifier,
            calendar=TradingCalendar(),
            clock=SystemClock(),
            inverse=set(universe.inverse_etfs),
            core=universe.core.symbol if universe.core.enabled else None,
            on_tick=beat,
        )
        while True:
            try:
                async with (
                    Client(settings.broker_readonly_url) as readonly,
                    trading_client(settings.broker_trading_url, token) as trading,
                ):
                    logger.info("guard connected to the broker gateway")
                    guard.connect(McpGuardBroker(readonly, trading, market))
                    await guard.run_forever()
            except GatewaySessionLostError:
                logger.error("broker gateway stopped answering; reconnecting")
            except Exception as error:
                logger.error("broker gateway not reachable: %s", error)
                await guard.connection_failed()
            beat()
            await asyncio.sleep(settings.tick_s)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    # One request line per poll every few seconds drowns the guard's own log.
    for noisy in ("httpx", "httpx2", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    asyncio.run(run())


if __name__ == "__main__":
    main()
