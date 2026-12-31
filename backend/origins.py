"""Same-origin checks for requests that change state.

Cookies ignore ports, so a page served from another local port would carry the
session cookie. A browser always sends ``Origin`` on such requests; the request
is allowed only when that origin is the address the browser used to reach this
app, which is the request's own Host (already vetted by the trusted-host check).
That one rule covers localhost, ``tailscale serve`` (https on the tailnet name)
and the Vite dev server (which proxies with the browser's Host).
"""

from urllib.parse import urlsplit

from starlette.types import ASGIApp, Receive, Scope, Send

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_SAME_SITE_FETCH = frozenset({"same-origin", "none"})


def same_origin(origin: str, host: str) -> bool:
    """Whether ``origin`` names the same address as the ``host`` header."""
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    return parts.netloc.lower() == host.lower()


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1")
    return None


def request_allowed(scope: Scope) -> bool:
    """Origin rules for one request or socket handshake."""
    host = _header(scope, b"host") or ""
    origin = _header(scope, b"origin")
    if origin is not None:
        return same_origin(origin, host)
    fetch_site = _header(scope, b"sec-fetch-site")
    # No Origin: a browser marks cross-site requests; tools such as curl send
    # neither header and are not a browser riding on the cookie.
    return fetch_site is None or fetch_site in _SAME_SITE_FETCH


def same_origin_middleware(app: ASGIApp) -> ASGIApp:
    async def checked(scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("method", "GET") not in _SAFE_METHODS
            and not request_allowed(scope)
        ):
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send(
                {"type": "http.response.body", "body": b'{"detail":"cross-origin"}'}
            )
            return
        await app(scope, receive, send)

    return checked
