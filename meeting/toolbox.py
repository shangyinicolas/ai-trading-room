"""Each role's tools: only the MCP servers and tools its config lists.

Tool names shown to the model carry their server (``market_data__get_quote``)
because servers share names (``get_quote`` exists on market-data and on
broker-readonly). Every call gets an id the role must cite in its report.
"""

import asyncio
import itertools
import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from mcp.client import Client

from meeting.config import RoleConfig

logger = logging.getLogger(__name__)
_SEPARATOR = "__"
_CALL_TIMEOUT_S = 30


def tool_name(server: str, tool: str) -> str:
    return f"{server.replace('-', '_')}{_SEPARATOR}{tool}"


@dataclass(frozen=True)
class ToolOutcome:
    call_id: str
    server: str
    tool: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    is_error: bool

    @property
    def is_usable(self) -> bool:
        """True when the result is real data a claim may cite."""
        return not self.is_error and not self.result.get("unavailable", False)


class RoleTools:
    def __init__(
        self,
        role: RoleConfig,
        clients: Mapping[str, Client],
        prefix: str,
        budget_s: float | None = None,
    ) -> None:
        self._role = role
        self._clients = {s: clients[s] for s in role.mcp_servers if s in clients}
        self._prefix = prefix
        self._counter = itertools.count(1)
        self._routes: dict[str, tuple[str, str]] = {}
        self._deadline = None if budget_s is None else time.monotonic() + budget_s
        self.outcomes: list[ToolOutcome] = []
        """Every call made, kept so results survive a timeout of the caller."""

    @property
    def out_of_time(self) -> bool:
        """Past the data-gathering budget: no more calls, answer with what you have."""
        return self._deadline is not None and time.monotonic() >= self._deadline

    def _allowed(self, server: str, tool: str) -> bool:
        allowlist = self._role.tools.get(server)
        return allowlist is None or tool in allowlist

    async def specs(self) -> list[dict[str, Any]]:
        """Tool definitions in the Anthropic Messages API shape."""
        specs: list[dict[str, Any]] = []
        for server, client in self._clients.items():
            try:
                listed = await client.list_tools()
            except Exception as error:
                logger.warning("tools of %s unavailable: %s", server, error)
                continue
            for tool in listed.tools:
                if not self._allowed(server, tool.name):
                    continue
                name = tool_name(server, tool.name)
                self._routes[name] = (server, tool.name)
                specs.append(
                    {
                        "name": name,
                        "description": tool.description or "",
                        "input_schema": tool.input_schema,
                    }
                )
        return specs

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        outcome = await self._call(
            f"{self._prefix}-{next(self._counter)}", name, arguments
        )
        self.outcomes.append(outcome)
        return outcome

    async def _call(
        self, call_id: str, name: str, arguments: dict[str, Any]
    ) -> ToolOutcome:
        route = self._routes.get(name)
        if route is None:
            server, _, tool = name.partition(_SEPARATOR)
            server = server.replace("_", "-")
            route = (server, tool)
        server, tool = route
        if server not in self._clients or not self._allowed(server, tool):
            return ToolOutcome(
                call_id,
                server,
                tool,
                arguments,
                {"error": f"{name} is not allowed"},
                True,
            )
        timeout_s: float = _CALL_TIMEOUT_S
        if self._deadline is not None:
            timeout_s = min(timeout_s, self._deadline - time.monotonic())
        if timeout_s <= 0:
            return ToolOutcome(
                call_id,
                server,
                tool,
                arguments,
                {"error": "out of time for data; answer with what you have"},
                True,
            )
        try:
            async with asyncio.timeout(timeout_s):
                result = await self._clients[server].call_tool(tool, arguments)
        except Exception as error:
            return ToolOutcome(
                call_id, server, tool, arguments, {"error": str(error)}, True
            )
        if result.is_error or result.structured_content is None:
            text = " ".join(getattr(part, "text", "") for part in result.content)
            return ToolOutcome(call_id, server, tool, arguments, {"error": text}, True)
        return ToolOutcome(
            call_id, server, tool, arguments, dict(result.structured_content), False
        )


class Toolbox:
    """MCP clients by server name, shared by all roles of a process."""

    def __init__(self, clients: Mapping[str, Client]) -> None:
        self._clients = dict(clients)

    @property
    def servers(self) -> tuple[str, ...]:
        return tuple(self._clients)

    def client(self, server: str) -> Client:
        return self._clients[server]

    def for_role(
        self,
        role: RoleConfig,
        prefix: str | None = None,
        budget_s: float | None = None,
    ) -> RoleTools:
        return RoleTools(role, self._clients, prefix or role.id, budget_s)
