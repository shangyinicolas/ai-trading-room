"""Today's pre-market outcome for the meeting room."""

from pathlib import Path

from core.clock import NEW_YORK
from tests.backend.harness import running_backend


async def test_requires_login(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        assert (await client.get("/api/schedule/today")).status_code == 401


async def test_no_job_today_is_null(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        body = (await client.get("/api/schedule/today")).json()
        await client.aclose()
    assert body == {"premarket": None}


async def test_quiet_job_is_shown(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        now = backend.services.lists.clock.now()
        day = now.astimezone(NEW_YORK).date()
        key = f"premarket:{day.isoformat()}"
        assert await store.claim_job(key, day, now)
        await store.finish_job(key, "quiet", reason="Calm morning.")
        client = await backend.logged_in()
        body = (await client.get("/api/schedule/today")).json()
        await client.aclose()
    assert body == {
        "premarket": {"status": "quiet", "reason": "Calm morning.", "meeting_id": None}
    }
