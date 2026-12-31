"""Where a server process listens: loopback unless a container says otherwise."""

import os

BIND_HOST_ENV = "AI_TRADER_BIND_HOST"
LOOPBACK = "127.0.0.1"


def bind_host(default: str = LOOPBACK) -> str:
    """``AI_TRADER_BIND_HOST`` if set, else ``default``.

    Inside a container the process must listen on 0.0.0.0 so the published
    port reaches it; compose publishes only to 127.0.0.1 on the host, and the
    broker's ports are not published at all (docs/docker.md).
    """
    return os.environ.get(BIND_HOST_ENV) or default
