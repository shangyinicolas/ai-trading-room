from pathlib import Path
from typing import cast

import httpx

from backend.app import create_app
from backend.services import AppServices
from tests.backend.harness import make_secrets


def _dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True, exist_ok=True)
    (dist / "index.html").write_text("<html>room</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("do not serve", encoding="utf-8")
    return dist


async def _get(tmp_path: Path, path: str) -> httpx.Response:
    app = create_app(cast(AppServices, None), make_secrets(), web_dist=_dist(tmp_path))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1"
    ) as client:
        return await client.get(path)


async def test_root_serves_index(tmp_path: Path) -> None:
    response = await _get(tmp_path, "/")
    assert response.text == "<html>room</html>"


async def test_unknown_page_falls_back_to_index(tmp_path: Path) -> None:
    response = await _get(tmp_path, "/meetings/abc")
    assert response.status_code == 200
    assert response.text == "<html>room</html>"


async def test_assets_are_served(tmp_path: Path) -> None:
    response = await _get(tmp_path, "/assets/app.js")
    assert response.text == "console.log(1)"


async def test_api_is_not_swallowed_by_fallback(tmp_path: Path) -> None:
    health = await _get(tmp_path, "/api/health")
    missing = await _get(tmp_path, "/api/nothing")
    assert health.json() == {"status": "ok"}
    assert missing.status_code == 404


async def test_files_outside_dist_are_not_served(tmp_path: Path) -> None:
    response = await _get(tmp_path, "/..%2Fsecret.txt")
    assert "do not serve" not in response.text


async def test_without_dist_only_api_exists(tmp_path: Path) -> None:
    app = create_app(cast(AppServices, None), make_secrets(), web_dist=None)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1"
    ) as client:
        response = await client.get("/")
    assert response.status_code == 404
