"""Open MCP clients for the data servers, as child processes or in-process.

Production runs each server as a stdio child process,
so a misbehaving data source cannot take the backend down. Demos and the
embedded fake broker build them in-process. A server that cannot start is
skipped: its roles then report missing data instead of the meeting failing.
"""

import logging
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from mcp import StdioServerParameters
from mcp.client import Client
from mcp.server import MCPServer

from core.paths import CODE_ROOT, HOME_ENV, project_root
from core.settings import ConfigMissingError, load_settings
from mcp_servers.data.__main__ import SERVERS, build_server
from mcp_servers.data.servers import build_risk_status_server
from mcp_servers.data.settings import DataSettings

logger = logging.getLogger(__name__)
_NEWS_KEYS = ("ALPACA_KEY_ID", "ALPACA_SECRET")


class ClientRisk:
    """get_risk_status through an already open broker read-only client."""

    def __init__(self, client: Client) -> None:
        self._client = client

    async def risk_status(self) -> dict[str, Any]:
        try:
            result = await self._client.call_tool("get_risk_status", {})
        except Exception as error:
            return {"unavailable": True, "reason": str(error), "source": "broker"}
        if result.is_error or result.structured_content is None:
            return {"unavailable": True, "reason": "broker error", "source": "broker"}
        return {**result.structured_content, "source": "broker"}


def server_params(name: str) -> StdioServerParameters:
    """How to start one data server as a child process.

    MCP passes a child only a few safe variables, so numpy's thread count is set
    here again: by default it reserves about 380 MB per process on 12 threads. The
    child also has to be told where this installation keeps its settings.

    Only the news server gets the Alpaca keys, for an installation that sets them
    in the environment instead of .env.
    """
    env = {"OPENBLAS_NUM_THREADS": "1", HOME_ENV: str(project_root())}
    if name == "news":
        env |= {key: os.environ[key] for key in _NEWS_KEYS if os.environ.get(key)}
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_servers.data", name],
        cwd=CODE_ROOT,
        env=env,
    )


async def open_data_clients(
    stack: AsyncExitStack,
    config_dir: Path,
    *,
    in_process: bool,
    broker_readonly: Client | None = None,
) -> dict[str, Client]:
    """Clients by server name; empty when config/local/data.yaml is missing."""
    try:
        load_settings(DataSettings, "data", config_dir)
    except ConfigMissingError as error:
        logger.warning("no data servers: %s", error)
        return {}
    clients: dict[str, Client] = {}
    for name in SERVERS:
        try:
            target: MCPServer | StdioServerParameters
            if in_process and name == "risk-status" and broker_readonly is not None:
                target = build_risk_status_server(ClientRisk(broker_readonly))
            elif in_process:
                target = build_server(name, config_dir)
            else:
                target = server_params(name)
            clients[name] = await stack.enter_async_context(Client(target))
        except Exception as error:
            logger.warning("data server %s did not start: %s", name, error)
    return clients
