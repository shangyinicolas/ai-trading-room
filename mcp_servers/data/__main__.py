"""Run one data MCP server over stdio.

    uv run python -m mcp_servers.data market-data|fundamentals|news|risk-status

The backend starts these as child processes; settings come from
config/local/data.yaml.
"""

import argparse
import asyncio
from pathlib import Path
from typing import Any

import httpx
from mcp.client import Client
from mcp.server import MCPServer

from core.calendar import TradingCalendar
from core.clock import Clock, SystemClock
from core.paths import project_root
from core.secrets import Secrets, load_secrets
from core.settings import load_settings
from mcp_servers.data.alpaca_news import ALPACA_NEWS_HOSTS, AlpacaNewsReader
from mcp_servers.data.breadth_source import BreadthSource
from mcp_servers.data.fallback import (
    FallbackNews,
    FallbackQuotes,
    NewsReader,
    QuoteSource,
)
from mcp_servers.data.moomoo_source import MoomooQuoteSource, default_context_factory
from mcp_servers.data.servers import (
    build_fundamentals_server,
    build_market_data_server,
    build_news_server,
    build_risk_status_server,
    build_social_server,
)
from mcp_servers.data.settings import DataSettings
from mcp_servers.data.social_source import SocialSource
from mcp_servers.data.yfinance_source import YFinanceSource
from newswatch.fetch import HttpFetcher

PROJECT_ROOT = project_root()
# A meeting waits 30 s for one data call, so both news sources must fit in that.
_YAHOO_NEWS_TIMEOUT_S = 15.0
_ALPACA_NEWS_TIMEOUT_S = 10.0
SERVERS = ("market-data", "fundamentals", "news", "social", "risk-status")


class McpBrokerRisk:
    """Reads get_risk_status from the broker gateway's read-only endpoint."""

    def __init__(self, url: str) -> None:
        self._url = url

    async def risk_status(self) -> dict[str, Any]:
        try:
            async with Client(self._url) as client:
                result = await client.call_tool("get_risk_status", {})
        except Exception as error:
            return {"unavailable": True, "reason": str(error), "source": "broker"}
        if result.is_error or result.structured_content is None:
            return {"unavailable": True, "reason": "broker error", "source": "broker"}
        return {**result.structured_content, "source": "broker"}


def news_reader(settings: DataSettings, secrets: Secrets, clock: Clock) -> NewsReader:
    """Yahoo, with Alpaca behind it when its keys are in .env."""
    wait_s = settings.request_timeout_s
    yahoo = YFinanceSource(
        clock=clock, call_timeout_s=min(wait_s, _YAHOO_NEWS_TIMEOUT_S)
    )
    if secrets.alpaca_key_id is None or secrets.alpaca_secret is None:
        return yahoo
    timeout_s = min(wait_s, _ALPACA_NEWS_TIMEOUT_S)
    fetcher = HttpFetcher(
        httpx.AsyncClient(timeout=timeout_s), ALPACA_NEWS_HOSTS, timeout_s=timeout_s
    )
    return FallbackNews(
        yahoo,
        AlpacaNewsReader(secrets.alpaca_key_id, secrets.alpaca_secret, fetcher, clock),
    )


def build_server(name: str, config_dir: Path) -> MCPServer:
    settings = load_settings(DataSettings, "data", config_dir)
    clock = SystemClock()
    yf = YFinanceSource(clock=clock, call_timeout_s=settings.request_timeout_s)
    if name == "market-data":
        sources: list[QuoteSource] = []
        if settings.moomoo_enabled:
            sources.append(
                MoomooQuoteSource(
                    default_context_factory(settings.moomoo_host, settings.moomoo_port),
                    clock=clock,
                    call_timeout_s=settings.request_timeout_s,
                    cool_down_s=settings.moomoo_cool_down_s,
                )
            )
        if settings.yfinance_enabled:
            sources.append(yf)
        breadth = BreadthSource(
            httpx.AsyncClient(timeout=settings.request_timeout_s),
            detail_url=settings.breadth_detail_url,
            summary_url=settings.breadth_summary_url,
            calendar=TradingCalendar(),
            clock=clock,
            max_stale_trading_days=settings.breadth_max_stale_trading_days,
        )
        return build_market_data_server(
            FallbackQuotes(*sources),
            breadth,
            max_bars=settings.max_bars,
            indicator_history_days=settings.indicator_history_days,
        )
    if name == "fundamentals":
        return build_fundamentals_server(yf)
    if name == "news":
        reader = news_reader(settings, load_secrets(PROJECT_ROOT / ".env"), clock)
        return build_news_server(reader, max_items=settings.max_news_items)
    if name == "social":
        return build_social_server(
            SocialSource(
                httpx.AsyncClient(timeout=settings.request_timeout_s), clock=clock
            )
        )
    if name == "risk-status":
        return build_risk_status_server(McpBrokerRisk(settings.broker_readonly_url))
    raise SystemExit(f"unknown server {name}; choose from {', '.join(SERVERS)}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m mcp_servers.data")
    parser.add_argument("server", choices=SERVERS)
    args = parser.parse_args()
    server = build_server(args.server, PROJECT_ROOT / "config")
    asyncio.run(server.run_stdio_async())


if __name__ == "__main__":
    main()
