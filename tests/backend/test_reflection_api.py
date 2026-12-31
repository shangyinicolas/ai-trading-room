"""The growth page's API: reflections, proposals and lessons."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from core.settings import load_example_settings
from meeting.store import NewProposal
from reflection.rules import LessonPlan
from scheduler.settings import SchedulerSettings
from tests.backend.harness import running_backend
from tests.meeting.harness import CONFIG_DIR
from tests.reflection.test_material import _meeting  # pyright: ignore[reportPrivateUsage]


async def test_requires_login(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        assert (await client.get("/api/reflections")).status_code == 401
        assert (await client.post("/api/reflections")).status_code == 401


async def test_get_shows_unavailable_without_coach(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        roles = backend.services.roles
        without = roles.model_copy(
            update={"roles": tuple(r for r in roles.roles if r.id != "coach")}
        )
        reflector = backend.services.reflector
        assert reflector is not None
        reflector.update_config(roles=without, meetings=backend.services.meetings)
        client = await backend.logged_in()
        body = (await client.get("/api/reflections")).json()
        assert body["available"] is False
        assert "coach" in body["reason"]
        response = await client.post("/api/reflections")
        assert response.status_code == 409
        await client.aclose()


async def test_post_starts_and_get_lists(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        backend.meeting.clock.set(backend.meeting.clock.now() + timedelta(days=3))
        await _meeting(store, "m-1")
        client = await backend.logged_in()
        response = await client.post("/api/reflections")
        assert response.status_code == 200
        reflection_id = response.json()["reflection_id"]
        reflector = backend.services.reflector
        assert reflector is not None
        await reflector.wait()
        body = (await client.get("/api/reflections")).json()
        assert body["available"] is True
        assert body["running"] is False
        first = body["reflections"][0]
        assert first["reflection_id"] == reflection_id
        assert first["status"] in ("done", "no_material")
        role_ids = [r["role_id"] for r in body["roles"]]
        assert "trader" in role_ids
        assert "coach" not in role_ids
        trader = next(r for r in body["roles"] if r["role_id"] == "trader")
        assert trader["limit"] == 5
        assert trader["prompt_chars"] > 0
        await client.aclose()


async def test_post_twice_conflict(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        await backend.services.store.start_reflection(
            "manual", backend.meeting.clock.now()
        )
        client = await backend.logged_in()
        response = await client.post("/api/reflections")
        assert response.status_code == 409
        body = (await client.get("/api/reflections")).json()
        assert body["running"] is True
        await client.aclose()


async def test_post_over_budget_conflict(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        settings = load_example_settings(SchedulerSettings, "scheduler", CONFIG_DIR)
        backend.services.budget = settings
        await backend.services.store.record_llm_usage(
            meeting_id="m",
            role_id="r",
            model="x",
            input_tokens=1,
            output_tokens=1,
            cache_read_tokens=0,
            cost_usd=settings.daily_budget_usd + Decimal(1),
            cost_aud=Decimal(1),
            at=backend.meeting.clock.now(),
        )
        client = await backend.logged_in()
        response = await client.post("/api/reflections")
        assert response.status_code == 409
        assert "budget" in response.json()["detail"]
        await client.aclose()


async def test_post_runs_in_headroom_above_daily_budget(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        settings = load_example_settings(SchedulerSettings, "scheduler", CONFIG_DIR)
        backend.services.budget = settings
        await backend.services.store.record_llm_usage(
            meeting_id="m",
            role_id="r",
            model="x",
            input_tokens=1,
            output_tokens=1,
            cache_read_tokens=0,
            cost_usd=settings.daily_budget_usd + settings.reflection_budget_usd / 2,
            cost_aud=Decimal(1),
            at=backend.meeting.clock.now(),
        )
        client = await backend.logged_in()
        response = await client.post("/api/reflections")
        assert response.status_code != 409 or "budget" not in response.json()["detail"]
        await client.aclose()


async def test_accept_endpoint_and_stale_409(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        now = backend.meeting.clock.now()
        reflection_id = await store.start_reflection("manual", now)
        assert reflection_id is not None
        await store.finish_reflection(
            reflection_id,
            status="done",
            at=now,
            proposals=[
                NewProposal(
                    kind="model",
                    role_id="trader",
                    payload={"model": "claude-sonnet-5-5"},
                    reason="r",
                    base_fingerprint="not the current one",
                )
            ],
        )
        proposal_id = (await store.reflections())[0].proposals[0].proposal_id
        client = await backend.logged_in()
        body = (await client.get("/api/reflections")).json()
        assert body["pending"] == 1
        proposal = body["reflections"][0]["proposals"][0]
        assert proposal["current_model"] is not None
        response = await client.post(f"/api/reflections/proposals/{proposal_id}/accept")
        assert response.status_code == 409
        assert (
            await client.post(f"/api/reflections/proposals/{proposal_id}/reject")
        ).status_code == 409
        assert (
            await client.post("/api/reflections/proposals/999/accept")
        ).status_code == 404
        await client.aclose()


async def test_delete_lesson(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        now = backend.meeting.clock.now()
        reflection_id = await store.start_reflection("manual", now)
        assert reflection_id is not None
        await store.finish_reflection(
            reflection_id,
            status="done",
            at=now,
            plan=LessonPlan(add=[("trader", "Wait for the open.")]),
        )
        lesson_id = (await store.active_lessons())[0].lesson_id
        client = await backend.logged_in()
        body = (await client.get("/api/reflections")).json()
        trader = next(r for r in body["roles"] if r["role_id"] == "trader")
        assert [lesson["text"] for lesson in trader["lessons"]] == [
            "Wait for the open."
        ]
        assert (await client.delete(f"/api/lessons/{lesson_id}")).status_code == 204
        assert (await client.delete(f"/api/lessons/{lesson_id}")).status_code == 404
        assert await store.active_lessons() == []
        await client.aclose()


async def test_saved_configs_reach_the_reflector(tmp_path: Path) -> None:
    import yaml

    async with running_backend(tmp_path) as backend:
        path = backend.config_dir / "local" / "meeting.yaml"
        values = yaml.safe_load(path.read_text(encoding="utf-8"))
        values.setdefault("reflection", {})["coach"] = "nobody"
        client = await backend.logged_in()
        response = await client.put("/api/config/meeting", json={"values": values})
        assert response.status_code == 200, response.text
        body = (await client.get("/api/reflections")).json()
        assert body["available"] is False
        assert "nobody" in body["reason"]
        await client.aclose()


async def test_lists_and_deletes_symbol_lessons(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        now = backend.meeting.clock.now()
        reflection_id = await store.start_reflection("manual", now)
        assert reflection_id is not None
        await store.finish_reflection(
            reflection_id,
            status="done",
            at=now,
            plan=LessonPlan(
                add=[("trader", "Wait for the open.")],
                symbol_add=[("NVDA", "Guidance moves it next session.")],
            ),
        )
        (lesson,) = await store.active_symbol_lesson_rows()
        client = await backend.logged_in()
        body = (await client.get("/api/reflections")).json()
        assert [(x["symbol"], x["text"]) for x in body["symbol_lessons"]] == [
            ("NVDA", "Guidance moves it next session.")
        ]
        trader = next(r for r in body["roles"] if r["role_id"] == "trader")
        assert [x["text"] for x in trader["lessons"]] == ["Wait for the open."]
        change = body["reflections"][0]["lesson_changes"]
        assert {(c["role_id"], c["symbol"]) for c in change} == {
            ("trader", None),
            ("", "NVDA"),
        }
        assert (
            await client.delete(f"/api/lessons/{lesson.lesson_id}")
        ).status_code == 204
        body = (await client.get("/api/reflections")).json()
        assert body["symbol_lessons"] == []
        await client.aclose()
