"""The FastAPI application: login, REST, WebSocket and the built web page."""

from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.api import api_router
from backend.attendance import attendance_router
from backend.auth import Auth, auth_router
from backend.config_admin.api import config_router
from backend.costs import costs_router
from backend.news import news_router
from backend.origins import same_origin_middleware
from backend.portfolio import portfolio_router
from backend.reflection import reflection_router
from backend.schedule import schedule_router
from backend.services import AppServices
from backend.strategies import strategies_router
from backend.track_record import track_record_router
from backend.ws import ws_router
from core.secrets import Secrets

_MIN_SECRET_CHARS = 32
_MIN_PASSWORD_CHARS = 12
LOOPBACK_HOSTS = ("127.0.0.1", "localhost")


def _require_secrets(secrets: Secrets) -> tuple[str, str]:
    """The login password and cookie signing key; refuse to start without them.

    The page can steer meetings, so it must never run unprotected.
    """
    if secrets.web_password is None or not secrets.web_password.get_secret_value():
        raise ValueError("set AI_TRADER_WEB_PASSWORD in .env before starting")
    if secrets.session_secret is None:
        raise ValueError("set AI_TRADER_SESSION_SECRET in .env before starting")
    key = secrets.session_secret.get_secret_value()
    if len(key) < _MIN_SECRET_CHARS:
        raise ValueError(
            f"AI_TRADER_SESSION_SECRET must be at least {_MIN_SECRET_CHARS} characters"
        )
    password = secrets.web_password.get_secret_value()
    if len(password) < _MIN_PASSWORD_CHARS:
        # The password is the only lock on steering meetings and
        # changing limits; a short one falls to guessing.
        raise ValueError(
            f"AI_TRADER_WEB_PASSWORD must be at least {_MIN_PASSWORD_CHARS} characters"
        )
    return password, key


class _SameOrigin:
    """Refuses state-changing requests from other pages."""

    def __init__(self, app: ASGIApp) -> None:
        self._checked = same_origin_middleware(app)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._checked(scope, receive, send)


def create_app(
    services: AppServices,
    secrets: Secrets,
    web_dist: Path | None = None,
    allowed_hosts: tuple[str, ...] = LOOPBACK_HOSTS,
) -> FastAPI:
    """The app; with ``web_dist`` (the built page) it also serves the page.

    Requests for any other Host are refused, which stops DNS-rebinding pages
    from reaching the API through the browser (final review I1).
    """
    password, signing_key = _require_secrets(secrets)
    app = FastAPI(title="ai-trader", docs_url=None, redoc_url=None, openapi_url=None)
    # Added first so it runs after the host check: Host is vetted by then.
    app.add_middleware(_SameOrigin)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
    app.state.services = services
    app.state.allowed_hosts = allowed_hosts
    app.state.auth = Auth(password, signing_key)
    app.include_router(auth_router())
    app.include_router(api_router())
    app.include_router(config_router(secrets))
    app.include_router(attendance_router())
    app.include_router(reflection_router())
    app.include_router(schedule_router())
    app.include_router(track_record_router())
    app.include_router(strategies_router())
    app.include_router(costs_router())
    app.include_router(portfolio_router())
    app.include_router(news_router())
    app.include_router(ws_router())

    @app.get("/api/health")
    async def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    if web_dist is not None:
        _serve_page(app, web_dist.resolve())
    return app


def server_config(app: FastAPI, host: str, port: int) -> uvicorn.Config:
    """uvicorn settings for this app.

    Proxy headers are ignored: every client reaches this loopback-only server
    from 127.0.0.1, so trusting X-Forwarded-For would let any client pick its
    own address and dodge the login rate limit.
    """
    return uvicorn.Config(
        app, host=host, port=port, proxy_headers=False, log_level="warning"
    )


def _serve_page(app: FastAPI, dist: Path) -> None:
    """Serve built files, and index.html for any other page path (SPA routing)."""
    index = dist / "index.html"

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"])
    async def unknown_api(rest: str) -> None:  # pyright: ignore[reportUnusedFunction]
        # Keeps the page fallback below from answering unknown API paths.
        raise HTTPException(status.HTTP_404_NOT_FOUND)

    @app.get("/{path:path}")
    async def page(path: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        candidate = (dist / path).resolve()
        if candidate.is_relative_to(dist) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)
