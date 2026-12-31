"""Reproductions of the phase 1C final review findings (I1, I2, I5)."""

import json
import logging
from pathlib import Path

import httpx
import pytest
import websockets
from fastapi import HTTPException

from backend.auth import SESSION_COOKIE, Auth
from tests.backend.harness import PASSWORD, Backend, running_backend
from tests.meeting.harness import fake_llm

KEY = "k" * 40


async def _cookie(backend: Backend) -> str:
    client = await backend.logged_in()
    value = client.cookies[SESSION_COOKIE]
    await client.aclose()
    return f"{SESSION_COOKIE}={value}"


# --- I1: rate limit, Host and Origin ---------------------------------------------


async def test_spoofed_forwarded_for_does_not_bypass_rate_limit(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        for i in range(5):
            await client.post(
                "/api/login",
                json={"password": "wrong"},
                headers={"X-Forwarded-For": f"10.0.0.{i}"},
            )
        blocked = await client.post(
            "/api/login",
            json={"password": PASSWORD},
            headers={"X-Forwarded-For": "10.0.0.99"},
        )
    assert blocked.status_code == 429


async def test_foreign_host_is_rejected(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        response = await client.get("/api/health", headers={"Host": "attacker.example"})
    assert response.status_code == 400


async def test_ws_rejects_foreign_origin(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        cookie = await _cookie(backend)
        with pytest.raises(websockets.InvalidStatus):
            await websockets.connect(
                backend.ws_url,
                additional_headers={"Cookie": cookie},
                origin=websockets.Origin("http://evil.example"),
            )


async def test_ws_accepts_same_origin(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        cookie = await _cookie(backend)
        ws = await websockets.connect(
            backend.ws_url,
            additional_headers={"Cookie": cookie},
            origin=websockets.Origin(backend.url),
        )
        first = json.loads(await ws.recv())
        await ws.close()
    assert first["type"] == "snapshot"


def test_failure_records_are_pruned() -> None:
    auth = Auth("pw", KEY)
    for i in range(200):
        auth.login(f"client-{i}", "pw")
    assert auth.tracked_clients == 0


# --- I2: Manager failures answer with an error, the socket stays open -------------


async def test_ws_manager_failure_returns_error_and_stays_open(
    tmp_path: Path,
) -> None:
    llm = fake_llm(manager=[RuntimeError("model down")])
    async with running_backend(tmp_path, llm=llm) as backend:
        ws = await websockets.connect(
            backend.ws_url, additional_headers={"Cookie": await _cookie(backend)}
        )
        await ws.recv()
        await ws.send(json.dumps({"type": "message", "meeting_id": None, "text": "?"}))
        reply = json.loads(await ws.recv())
        await ws.send(b"binary frame")
        binary_reply = json.loads(await ws.recv())
        await ws.send(
            json.dumps({"type": "catch_up", "meeting_id": "x", "after_seq": 0})
        )
        still_open = json.loads(await ws.recv())
        await ws.close()
    assert reply["type"] == "error"
    assert "Manager could not answer" in reply["message"]
    assert binary_reply["type"] == "error"
    assert still_open["type"] == "error"


async def test_rest_ask_manager_failure_is_503(tmp_path: Path) -> None:
    llm = fake_llm(manager=[RuntimeError("model down")])
    async with running_backend(tmp_path, llm=llm) as backend:
        client = await backend.logged_in()
        response = await client.post("/api/ask", json={"question": "?"})
        await client.aclose()
    assert response.status_code == 503


# --- I5: changing the password revokes existing sessions ---------------------------


def test_password_change_revokes_sessions() -> None:
    cookie = Auth("old password", KEY).login("me", "old password")
    assert cookie is not None
    assert Auth("old password", KEY).is_valid_session(cookie)
    assert not Auth("new password", KEY).is_valid_session(cookie)


async def test_every_api_route_except_public_ones_requires_session(
    tmp_path: Path,
) -> None:
    from fastapi.routing import APIRoute

    from backend.api import api_router
    from backend.auth import auth_router

    public = {"/api/login", "/api/logout"}
    routes = [
        route
        for router in (api_router(), auth_router())
        for route in router.routes
        if isinstance(route, APIRoute) and route.path not in public
    ]
    async with (
        running_backend(tmp_path) as backend,
        httpx.AsyncClient(base_url=backend.url) as client,
    ):
        statuses = {
            (route.path, method): (
                await client.request(
                    method, route.path.replace("{meeting_id}", "x"), json={}
                )
            ).status_code
            for route in routes
            for method in route.methods or ()
        }
    assert len(routes) >= 8
    assert set(statuses.values()) == {401}, statuses


# --- a global limit behind a proxy, and logged failures -------------------


def test_global_failures_lock_all_clients() -> None:
    auth = Auth("a long enough password", KEY)
    for i in range(20):
        assert auth.login(f"client-{i}", "wrong") is None
    with pytest.raises(HTTPException) as caught:
        auth.login("client-new", "a long enough password")
    assert caught.value.status_code == 429


def test_failed_login_logged_without_password(
    caplog: pytest.LogCaptureFixture,
) -> None:
    auth = Auth("a long enough password", KEY)
    with caplog.at_level(logging.WARNING, logger="backend.auth"):
        auth.login("100.64.0.7", "guess-one-two")
    assert "100.64.0.7" in caplog.text
    assert "guess-one-two" not in caplog.text
