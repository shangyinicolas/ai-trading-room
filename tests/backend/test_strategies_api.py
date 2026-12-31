"""Read-only strategy library endpoint."""

from datetime import UTC, datetime
from pathlib import Path

from strategylab.models import StrategyLabSnapshot
from strategylab.ranking import rank
from tests.backend.harness import running_backend
from tests.strategylab.test_ranking import LIMITS, info, stats

NOW = datetime(2026, 12, 22, 22, 10, tzinfo=UTC)


def _sample() -> StrategyLabSnapshot:
    return StrategyLabSnapshot(
        computed_at=NOW,
        price_source="test",
        cost_bps=10,
        hit_horizon_days=5,
        min_live_days=40,
        min_entries=20,
        demote_hit_rate=0.45,
        symbols=["AAA"],
        skipped_symbols=["ZZZ"],
        strategies=rank([(info("supertrend"), stats(), stats())], LIMITS),
    )


async def test_requires_login(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        assert (await client.get("/api/strategies")).status_code == 401


async def test_no_snapshot_is_null(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        body = (await client.get("/api/strategies")).json()
        await client.aclose()
    assert body == {"snapshot": None}


async def test_latest_snapshot_is_returned(tmp_path: Path) -> None:
    sample = _sample()
    async with running_backend(tmp_path) as backend:
        await backend.services.store.save_strategy_snapshot(
            NOW, sample.model_dump(mode="json")
        )
        client = await backend.logged_in()
        body = (await client.get("/api/strategies")).json()
        await client.aclose()
    assert StrategyLabSnapshot.model_validate(body["snapshot"]) == sample


async def test_unreadable_snapshot_is_null(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        await backend.services.store.save_strategy_snapshot(NOW, {"old": "shape"})
        client = await backend.logged_in()
        response = await client.get("/api/strategies")
        await client.aclose()
    assert response.status_code == 200
    assert response.json() == {"snapshot": None}
