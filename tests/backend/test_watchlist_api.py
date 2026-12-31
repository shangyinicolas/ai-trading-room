"""The consideration list over the web API."""

from pathlib import Path

from backend.watchlist import ListService
from tests.backend.harness import running_backend
from tests.universe.test_seed import Data
from universe.consideration import ListAction


async def test_seed_then_view(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        seeded = await client.post("/api/watchlist/seed")
        viewed = await client.get("/api/watchlist")
        await client.aclose()
    assert seeded.status_code == 200
    body = viewed.json()
    entries = {e["symbol"]: e for e in body["entries"]}
    assert list(entries)[:2] == ["SPY", "QQQ"]
    assert entries["SPY"]["kind"] == "etf"
    assert entries["XOM"]["kind"] == "stock"
    assert entries["XOM"]["sector"] == "XLE"
    assert entries["SPY"]["held"] is False
    assert body["breadth"] == 55
    assert body["seeded_at"] is not None
    assert body["scheduler_on"] is False
    assert all(not c["undoable"] for c in body["changes"])


async def test_undo_and_refused_undo(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        await client.post("/api/watchlist/seed")
        store = backend.meeting.store
        change = await store.add_list_change(
            "SPY", ListAction.REMOVE, "weak", "meeting:m-1", backend.meeting.clock.now()
        )
        before = (await client.get("/api/watchlist")).json()
        undone = await client.post(f"/api/watchlist/changes/{change.change_id}/undo")
        again = await client.post(f"/api/watchlist/changes/{change.change_id}/undo")
        await client.aclose()
    assert "SPY" not in [e["symbol"] for e in before["entries"]]
    assert before["changes"][0]["undoable"] is True
    assert undone.status_code == 200
    assert "SPY" in [e["symbol"] for e in undone.json()["entries"]]
    assert again.status_code == 409
    assert "changed again" in again.json()["detail"]


async def test_seed_without_data_is_503(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        services = backend.app.state.services
        everything = frozenset(services.lists.universe.list_pool()) | {"SPY"}
        services.lists.market = Data(missing=everything)
        client = await backend.logged_in()
        response = await client.post("/api/watchlist/seed")
        await client.aclose()
    assert response.status_code == 503


async def test_premarket_starts_without_symbols_and_lite_is_refused(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        premarket = await client.post("/api/meetings", json={"kind": "premarket"})
        lite = await client.post("/api/meetings", json={"kind": "lite"})
        await client.aclose()
        await backend.runner.wait(premarket.json()["meeting_id"])
    assert premarket.status_code == 200
    assert lite.status_code == 400


async def test_seed_if_missing_runs_once(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        lists: ListService = backend.app.state.services.lists
        await lists.seed_if_missing()
        await lists.seed_if_missing()
        changes = await backend.meeting.store.list_changes()
    assert len({c.batch_id for c in changes}) == 1
