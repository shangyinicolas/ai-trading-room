"""Password login and signed session cookies.

Tailscale limits which devices can reach the page; the password stops anyone
holding one of those devices from steering meetings.
"""

import hashlib
import hmac
import logging
import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel

SESSION_COOKIE = "ai_trader_session"
SESSION_MAX_AGE_S = 30 * 24 * 3600
_FAILURE_WINDOW_S = 60
_MAX_FAILURES = 5
_ALL_CLIENTS = "*"
_MAX_GLOBAL_FAILURES = 20
"""Behind ``tailscale serve`` or a proxy every client is 127.0.0.1, so a limit
per address alone is no limit; this one counts every failure."""

logger = logging.getLogger(__name__)


class LoginRequest(BaseModel):
    password: str


class Auth:
    def __init__(self, password: str, signing_key: str) -> None:
        self._password = password.encode()
        self._serializer = URLSafeTimedSerializer(signing_key, salt="session")
        self._failures: defaultdict[str, deque[float]] = defaultdict(deque)
        # Sessions carry a fingerprint of the password, so changing the password
        # logs out every device (final review I5); rotating the signing key
        # does the same without a new password.
        self._fingerprint = hmac.new(
            signing_key.encode(), self._password, hashlib.sha256
        ).hexdigest()[:16]

    @property
    def tracked_clients(self) -> int:
        return len(self._failures)

    def is_valid_session(self, cookie: str | None) -> bool:
        if not cookie:
            return False
        try:
            payload = self._serializer.loads(cookie, max_age=SESSION_MAX_AGE_S)
        except BadSignature:
            return False
        return isinstance(payload, dict) and hmac.compare_digest(
            str(payload.get("pw", "")), self._fingerprint
        )

    def _recent_failures(self, client: str) -> deque[float]:
        failures = self._failures[client]
        cutoff = time.monotonic() - _FAILURE_WINDOW_S
        while failures and failures[0] < cutoff:
            failures.popleft()
        if not failures:
            # Keep the table bounded: only clients with recent failures stay.
            del self._failures[client]
            return deque()
        return failures

    def login(self, client: str, password: str) -> str | None:
        """A new session cookie value, or None for a wrong password.

        Raises HTTPException(429) while the client is over the failure limit,
        whatever password it sends.
        """
        failures = self._recent_failures(client)
        everyone = self._recent_failures(_ALL_CLIENTS)
        if len(failures) >= _MAX_FAILURES or len(everyone) >= _MAX_GLOBAL_FAILURES:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "try again later")
        if not hmac.compare_digest(password.encode(), self._password):
            now = time.monotonic()
            self._failures[client].append(now)
            self._failures[_ALL_CLIENTS].append(now)
            logger.warning("failed login from %s", client)
            return None
        self._failures.pop(client, None)
        return self._serializer.dumps({"v": 2, "pw": self._fingerprint})


def _auth(request: Request) -> Auth:
    return request.app.state.auth


def require_session(request: Request) -> None:
    """FastAPI dependency: 401 unless the request carries a valid session."""
    if not _auth(request).is_valid_session(request.cookies.get(SESSION_COOKIE)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "log in first")


Session = Annotated[None, Depends(require_session)]


def auth_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.post("/login")
    async def login(  # pyright: ignore[reportUnusedFunction]
        body: LoginRequest, request: Request, response: Response
    ) -> dict[str, bool]:
        client = request.client.host if request.client else "unknown"
        cookie = _auth(request).login(client, body.password)
        if cookie is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong password")
        response.set_cookie(
            SESSION_COOKIE,
            cookie,
            max_age=SESSION_MAX_AGE_S,
            httponly=True,
            samesite="strict",
            # Not Secure-only: the page is served over Tailscale, whose tunnel
            # is already encrypted, and over plain http on 127.0.0.1 in dev.
            secure=False,
        )
        return {"logged_in": True}

    @router.post("/logout")
    async def logout(response: Response) -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        response.delete_cookie(SESSION_COOKIE)
        return {"logged_in": False}

    @router.get("/me")
    async def me(_: Session) -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        return {"logged_in": True}

    return router
