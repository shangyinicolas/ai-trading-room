"""Read-only track record endpoint."""

from datetime import UTC, date, datetime
from pathlib import Path

from tests.backend.harness import running_backend
from trackrecord.models import (
    CallOutcome,
    HorizonStats,
    RoleRecord,
    SymbolRecord,
    TrackRecord,
)

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def _sample() -> TrackRecord:
    stats = HorizonStats(
        horizon_days=5,
        matured=3,
        directional=3,
        hits=2,
        hit_rate=2 / 3,
        mean_bull_rel=0.01,
        mean_bear_rel=-0.02,
        spread=0.03,
        ic=0.1,
        enough=False,
    )
    outcome = CallOutcome(
        meeting_id="m1",
        made_at=NOW,
        entry_day=date(2026, 12, 15),
        label="bullish",
        signal=1.0,
        returns=[0.02, None],
        relative=[0.01, None],
    )
    symbol = SymbolRecord(symbol="AAA", calls=1, horizons=[stats], outcomes=[outcome])
    role = RoleRecord(
        role_id="analyst",
        kind="analyst",
        calls=1,
        horizons=[stats],
        symbols=[symbol],
    )
    return TrackRecord(
        computed_at=NOW,
        price_source="test",
        horizons=[5],
        min_sample=20,
        roles=[role],
        skipped_symbols=["ZZZ"],
    )


async def test_requires_login(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        assert (await client.get("/api/track-record")).status_code == 401


async def test_no_snapshot_is_null(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        body = (await client.get("/api/track-record")).json()
        await client.aclose()
    assert body == {"record": None}


async def test_latest_snapshot_is_returned(tmp_path: Path) -> None:
    sample = _sample()
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        await store.save_track_record(NOW, sample.model_dump(mode="json"))
        client = await backend.logged_in()
        body = (await client.get("/api/track-record")).json()
        await client.aclose()
    assert TrackRecord.model_validate(body["record"]) == sample


async def test_unreadable_snapshot_is_null(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        await backend.services.store.save_track_record(NOW, {"old": "shape"})
        client = await backend.logged_in()
        response = await client.get("/api/track-record")
        await client.aclose()
    assert response.status_code == 200
    assert response.json() == {"record": None}
