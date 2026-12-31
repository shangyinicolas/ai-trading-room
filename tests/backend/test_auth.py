from pathlib import Path

from backend.auth import SESSION_COOKIE
from tests.backend.harness import PASSWORD, running_backend


async def test_login_with_wrong_password_is_401(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        response = await client.post("/api/login", json={"password": "nope"})
    assert response.status_code == 401
    assert SESSION_COOKIE not in response.cookies


async def test_login_sets_session_cookie(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        login = await client.post("/api/login", json={"password": PASSWORD})
        me = await client.get("/api/me")
    assert login.status_code == 200
    set_cookie = login.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=strict" in set_cookie
    assert me.status_code == 200
    assert me.json() == {"logged_in": True}


async def test_api_requires_session(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        response = await client.get("/api/me")
    assert response.status_code == 401


async def test_tampered_cookie_is_rejected(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        value = client.cookies[SESSION_COOKIE]
        client.cookies.set(SESSION_COOKIE, value[:-3] + "abc")
        response = await client.get("/api/me")
        await client.aclose()
    assert response.status_code == 401


async def test_logout_ends_session(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        await client.post("/api/logout")
        response = await client.get("/api/me")
        await client.aclose()
    assert response.status_code == 401


async def test_repeated_failures_are_rate_limited(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        for _ in range(5):
            await client.post("/api/login", json={"password": "wrong"})
        blocked = await client.post("/api/login", json={"password": PASSWORD})
    assert blocked.status_code == 429
