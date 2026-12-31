import httpx2

from mcp_servers.broker.__main__ import server_config


async def _app(scope: object, receive: object, send: object) -> None: ...


def test_idle_connections_outlast_the_clients() -> None:
    config = server_config(_app, "127.0.0.1", 8765)
    client_s = httpx2.Limits().keepalive_expiry
    assert client_s is not None
    assert config.timeout_keep_alive > 2 * client_s
