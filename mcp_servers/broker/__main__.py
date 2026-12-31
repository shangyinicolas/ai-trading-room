"""Run the broker gateway: ``uv run python -m mcp_servers.broker``."""

import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Protocol

import uvicorn
from mcp.server import MCPServer
from starlette.types import ASGIApp

from core.bind import bind_host
from core.calendar import TradingCalendar
from core.clock import NEW_YORK, Clock, SystemClock
from core.paths import project_root
from core.secrets import load_secrets, trading_token
from core.settings import (
    BrokerSettings,
    RiskSettings,
    UniverseSettings,
    load_settings,
)
from mcp_servers.broker import operator
from mcp_servers.broker.account_guard import account_key, claim_database
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.moomoo import MoomooAdapter
from mcp_servers.broker.server import (
    build_readonly_server,
    build_trading_server,
    require_bearer,
)
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.store import TradingStore
from mcp_servers.data.models import Unavailable
from mcp_servers.data.yfinance_source import YFinanceSource

PROJECT_ROOT = project_root()
logger = logging.getLogger("mcp_servers.broker")

_QUOTE_CACHE_S = 5.0
"""How long a moomoo quote is reused; with batching this keeps the poller,
the account views and the guard under moomoo's 60 snapshots per 30 s."""

_KEEP_ALIVE_S = 65
"""How long an idle connection stays open. It must outlast the clients' own 5 s:
with uvicorn's default of 5 s too, a caller on a 5 s beat (the guard) sometimes
wrote to a connection being closed, which ended its session, and in the
backend's case the whole process (2026-12-23)."""


def _from_root(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


class _EarningsSource(Protocol):
    async def next_earnings(self, symbol: str) -> date | Unavailable | None: ...


def cached_earnings(
    source: _EarningsSource, clock: Clock
) -> Callable[[str], Awaitable[date | None]]:
    """Next earnings date per symbol, looked up once per New York day.

    A failed lookup raises, so the buy is refused (fail closed) instead of
    skipping the earnings blackout; sells never ask.
    """
    cache: dict[tuple[str, date], date | None] = {}

    async def lookup(symbol: str) -> date | None:
        key = (symbol, clock.now().astimezone(NEW_YORK).date())
        if key not in cache:
            answer = await source.next_earnings(symbol)
            if isinstance(answer, Unavailable):
                raise ConnectionError(f"earnings date unavailable: {answer.reason}")
            cache[key] = answer
        return cache[key]

    return lookup


def build_adapter(
    broker: BrokerSettings, store: TradingStore, clock: Clock
) -> FakeAdapter | MoomooAdapter:
    """The configured adapter; moomoo connects lazily on its first call."""
    if broker.adapter == "fake":
        if broker.fake is None:
            raise ValueError("the fake adapter needs a fake section")
        return FakeAdapter(broker.fake, clock)
    settings = broker.moomoo
    if settings is None:
        raise ValueError("moomoo needs a moomoo section")
    firm = settings.security_firm or "N/A"

    # The SDK otherwise waits forever for a lost connection, and a send that
    # resumes after the broker timeout would reach moomoo unrecorded.
    connect_timeout_s = max(1.0, broker.broker_call_timeout_s / 2)

    def quote_ctx() -> object:
        from moomoo import OpenQuoteContext  # pyright: ignore[reportMissingTypeStubs]

        ctx = OpenQuoteContext(host=settings.host, port=settings.port)
        ctx.set_sync_query_connect_timeout(connect_timeout_s)  # pyright: ignore[reportUnknownMemberType]
        return ctx

    def trade_ctx() -> object:
        from moomoo import (  # pyright: ignore[reportMissingTypeStubs]
            OpenSecTradeContext,
        )

        ctx = OpenSecTradeContext(
            filter_trdmarket="US",
            host=settings.host,
            port=settings.port,
            security_firm=firm,
        )
        ctx.set_sync_query_connect_timeout(connect_timeout_s)  # pyright: ignore[reportUnknownMemberType]
        return ctx

    # Below the broker call timeout, so a slow Yahoo refuses the buy cleanly.
    yahoo = YFinanceSource(clock=clock, call_timeout_s=connect_timeout_s)
    earnings = cached_earnings(yahoo, clock)

    return MoomooAdapter(
        quote_ctx_factory=quote_ctx,
        trade_ctx_factory=trade_ctx,
        store=store,
        capital_usd=broker.virtual_capital_usd,
        clock=clock,
        trd_env=settings.trd_env,
        acc_id=settings.acc_id or 0,
        earnings=earnings,
        call_timeout_s=broker.broker_call_timeout_s,
        quote_cache_s=_QUOTE_CACHE_S,
    )


async def _serve(server: MCPServer, port: int, token: str | None = None) -> None:
    """One endpoint; with ``token``, only callers that send it are answered."""
    host = bind_host()
    app: ASGIApp = server.streamable_http_app(host=host)
    if token is not None:
        app = require_bearer(app, token)
    await uvicorn.Server(server_config(app, host, port)).serve()


def server_config(app: ASGIApp, host: str, port: int) -> uvicorn.Config:
    return uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="info",
        timeout_keep_alive=_KEEP_ALIVE_S,
    )


async def main(config_dir: Path) -> None:
    risk = load_settings(RiskSettings, "risk", config_dir)
    universe = load_settings(UniverseSettings, "universe", config_dir)
    broker = load_settings(BrokerSettings, "broker", config_dir)
    token = trading_token(load_secrets(PROJECT_ROOT / ".env"))

    clock = SystemClock()
    store = await TradingStore.open(_from_root(broker.db_path))
    adapter = build_adapter(broker, store, clock)
    try:
        await claim_database(store, account_key(broker))
        service = BrokerService(
            adapter=adapter,
            store=store,
            calendar=TradingCalendar(),
            clock=clock,
            universe=universe,
            risk=risk,
            broker=broker,
            stop_file=_from_root(broker.stop_file),
        )
        if service.broker_kind == "moomoo-real":
            logger.warning("REAL MONEY: orders go to a real moomoo account")
        else:
            logger.info("broker adapter: %s (no real money)", service.broker_kind)
        # Reconcile before accepting any new order.
        await service.sync_orders()
        for line in await service.apply_startup_requests():
            logger.warning("operator request applied: %s", line)
        logger.info(
            "read-only MCP on %s:%d, trading MCP on %s:%d",
            bind_host(),
            broker.readonly_port,
            bind_host(),
            broker.trading_port,
        )
        await asyncio.gather(
            _serve(build_readonly_server(service), broker.readonly_port),
            _serve(build_trading_server(service), broker.trading_port, token),
            service.run_poller(broker.order_poll_interval_s),
        )
    finally:
        if isinstance(adapter, MoomooAdapter):
            await adapter.close()
        await store.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    if len(sys.argv) > 1:
        sys.exit(
            asyncio.run(
                operator.run(PROJECT_ROOT / "config", PROJECT_ROOT, sys.argv[1:])
            )
        )
    asyncio.run(main(PROJECT_ROOT / "config"))
