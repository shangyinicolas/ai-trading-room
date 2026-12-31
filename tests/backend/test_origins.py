"""Only the app's own pages may change state or open the socket."""

from pathlib import Path

import pytest
import websockets

from backend.origins import same_origin
from tests.backend.harness import running_backend
from tests.backend.test_review_fixes import _cookie  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    ("origin", "host", "allowed"),
    [
        ("https://my-pc.tail1234.ts.net", "my-pc.tail1234.ts.net", True),  # serve
        ("http://localhost:5173", "localhost:5173", True),  # Vite dev proxy
        ("http://127.0.0.1:8000", "127.0.0.1:8000", True),
        ("http://localhost:8888", "127.0.0.1:8000", False),  # another local page
        ("http://127.0.0.1:8888", "127.0.0.1:8000", False),
        ("https://evil.example", "127.0.0.1:8000", False),
        ("null", "127.0.0.1:8000", False),
    ],
)
def test_same_origin(origin: str, host: str, allowed: bool) -> None:
    assert same_origin(origin, host) is allowed


async def test_other_local_port_refused_on_socket(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        cookie = await _cookie(backend)
        with pytest.raises(websockets.InvalidStatus):
            await websockets.connect(
                backend.ws_url,
                additional_headers={"Cookie": cookie},
                origin=websockets.Origin("http://127.0.0.1:8888"),
            )


async def test_post_from_other_local_port_refused(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        refused = await client.post(
            "/api/reflections", headers={"Origin": "http://localhost:8888"}
        )
        cross_site = await client.post(
            "/api/reflections", headers={"Sec-Fetch-Site": "cross-site"}
        )
        read = await client.get(
            "/api/watchlist", headers={"Origin": "http://localhost:8888"}
        )
        same = await client.post("/api/logout", headers={"Origin": backend.url})
        await client.aclose()
    assert refused.status_code == 403
    assert cross_site.status_code == 403
    assert same.status_code == 200
    assert read.status_code == 200


async def test_login_from_other_origin_refused(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        response = await client.post(
            "/api/login",
            json={"password": "x"},
            headers={"Origin": "https://evil.example"},
        )
    assert response.status_code == 403
