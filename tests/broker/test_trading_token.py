"""The trading endpoint answers only callers holding the token."""

import httpx
import pytest
from starlette.types import Receive, Scope, Send

from core.secrets import Secrets, trading_token
from mcp_servers.broker.server import require_bearer

TOKEN = "t" * 40


async def _ok(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def _get(headers: dict[str, str]) -> int:
    transport = httpx.ASGITransport(app=require_bearer(_ok, TOKEN))
    async with httpx.AsyncClient(transport=transport, base_url="http://x") as client:
        return (await client.post("/mcp", headers=headers)).status_code


async def test_trading_endpoint_refuses_missing_token() -> None:
    assert await _get({}) == 401
    assert await _get({"Authorization": "Bearer wrong"}) == 401


async def test_trading_endpoint_accepts_token() -> None:
    assert await _get({"Authorization": f"Bearer {TOKEN}"}) == 200


@pytest.mark.parametrize("value", [None, "short"])
def test_missing_or_short_token_refused(value: str | None) -> None:
    secrets = Secrets.model_validate(
        {} if value is None else {"BROKER_TRADING_TOKEN": value}
    )
    with pytest.raises(ValueError, match="BROKER_TRADING_TOKEN"):
        trading_token(secrets)


def test_token_returned_when_long_enough() -> None:
    secrets = Secrets.model_validate({"BROKER_TRADING_TOKEN": TOKEN})
    assert trading_token(secrets) == TOKEN
