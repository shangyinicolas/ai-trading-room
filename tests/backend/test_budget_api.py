"""Manual meetings and questions respect the LLM budget."""

from decimal import Decimal
from pathlib import Path

from core.settings import load_example_settings
from scheduler.settings import SchedulerSettings
from tests.backend.harness import running_backend
from tests.meeting.harness import CONFIG_DIR


async def _spend_past_budget(backend: object) -> None:
    services = backend.services  # type: ignore[attr-defined]
    settings = load_example_settings(SchedulerSettings, "scheduler", CONFIG_DIR)
    services.budget = settings
    await services.store.record_llm_usage(
        meeting_id="m",
        role_id="r",
        model="x",
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cost_usd=settings.daily_budget_usd + Decimal(1),
        cost_aud=Decimal(1),
        at=backend.meeting.clock.now(),  # type: ignore[attr-defined]
    )


async def test_manual_meeting_refused_over_budget(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        await _spend_past_budget(backend)
        client = await backend.logged_in()
        response = await client.post(
            "/api/meetings", json={"kind": "premarket", "symbols": ["NVDA"]}
        )
        await client.aclose()
    assert response.status_code == 409
    assert "budget" in response.json()["detail"]


async def test_ask_refused_over_budget(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        await _spend_past_budget(backend)
        client = await backend.logged_in()
        response = await client.post("/api/ask", json={"question": "how are we?"})
        await client.aclose()
    assert response.status_code == 409
    assert "budget" in response.json()["detail"]
