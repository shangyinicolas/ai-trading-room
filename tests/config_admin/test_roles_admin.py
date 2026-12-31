"""Adding and deleting analyst roles from the roles page."""

from pathlib import Path
from typing import Any

import yaml

from tests.backend.harness import running_backend

NEW = {
    "id": "macro_analyst",
    "display_name": "Macro Analyst",
    "description": "Reads rates and the dollar. Useful on Fed days.",
    "model": "claude-haiku-5-5",
    "prompt_text": "You are the macro analyst.",
    "mcp_servers": ["news"],
    "skills": [],
}


def _load(config_dir: Path, name: str) -> dict[str, Any]:
    return yaml.safe_load((config_dir / "local" / f"{name}.yaml").read_text("utf-8"))


def _analysts(meeting: dict[str, Any], kind: str) -> list[str]:
    stages = meeting["meetings"][kind]["stages"]
    return next(s["roles"] for s in stages if s["kind"] == "analysts")


async def test_add_an_analyst_role(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        response = await client.post("/api/config/roles", json=NEW)
        versions = {
            target: await backend.meeting.store.config_versions(target)
            for target in ("roles", "meeting", "prompt:macro_analyst")
        }
        live_roles = backend.services.roles.ids()
        await client.aclose()
    assert response.status_code == 200, response.text
    roles = {r["id"]: r for r in _load(backend.config_dir, "roles")["roles"]}
    assert roles["macro_analyst"]["prompt"] == "prompts/analyst_template.md"
    assert roles["macro_analyst"]["description"] == NEW["description"]
    meeting = _load(backend.config_dir, "meeting")
    assert "macro_analyst" in _analysts(meeting, "premarket")
    assert "macro_analyst" in _analysts(meeting, "lite")
    prompt = backend.project_root / "config" / "local" / "prompts" / "macro_analyst.md"
    assert prompt.read_text("utf-8") == "You are the macro analyst."
    assert all(len(v) == 1 for v in versions.values())
    assert "macro_analyst" in live_roles


async def test_add_refuses_bad_roles(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        codes = {
            "duplicate": (
                await client.post(
                    "/api/config/roles", json=NEW | {"id": "news_analyst"}
                )
            ).status_code,
            "pattern": (
                await client.post("/api/config/roles", json=NEW | {"id": "Bad Id"})
            ).status_code,
            "trading": (
                await client.post(
                    "/api/config/roles", json=NEW | {"mcp_servers": ["broker-trading"]}
                )
            ).status_code,
            "prompt_key": (
                await client.post("/api/config/roles", json=NEW | {"id": "list_review"})
            ).status_code,
            "price": (
                await client.post(
                    "/api/config/roles", json=NEW | {"model": "unpriced-model"}
                )
            ).status_code,
        }
        await client.aclose()
    assert codes == {
        "duplicate": 422,
        "pattern": 422,
        "trading": 422,
        "prompt_key": 422,
        "price": 422,
    }
    roles = [r["id"] for r in _load(backend.config_dir, "roles")["roles"]]
    assert "macro_analyst" not in roles
    assert len(roles) == 15  # nothing added: 14 meeting roles and the coach


async def test_delete_an_analyst_role(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.meeting.store
        now = backend.meeting.clock.now()
        await store.set_attendance_pins("premarket", ["news_analyst"], now)
        client = await backend.logged_in()
        response = await client.delete("/api/config/roles/news_analyst")
        pins = await store.attendance_pins("premarket")
        live_roles = backend.services.roles.ids()
        await client.aclose()
    assert response.status_code == 200, response.text
    roles = [r["id"] for r in _load(backend.config_dir, "roles")["roles"]]
    assert "news_analyst" not in roles
    meeting = _load(backend.config_dir, "meeting")
    assert "news_analyst" not in _analysts(meeting, "premarket")
    assert "news_analyst" not in _analysts(meeting, "lite")
    assert pins == ()
    assert "news_analyst" not in live_roles


async def test_delete_refuses_core_debate_and_code_roles(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        codes = [
            (await client.delete(f"/api/config/roles/{role}")).status_code
            for role in ("trader", "bull_researcher", "execution", "ghost")
        ]
        await client.aclose()
    assert codes == [422, 422, 422, 404]


async def test_generic_save_still_refuses_adding_roles(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _load(backend.config_dir, "roles")
        values["roles"].append(
            {
                "id": "extra",
                "display_name": "Extra",
                "kind": "llm",
                "model": "claude-haiku-5-5",
                "prompt": "prompts/analyst_template.md",
            }
        )
        response = await client.put("/api/config/roles", json={"values": values})
        await client.aclose()
    assert response.status_code == 422


async def test_dispatch_model_needs_a_price(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _load(backend.config_dir, "meeting")
        values["attendance"]["dispatch_model"] = "ghost-model"
        response = await client.put("/api/config/meeting", json={"values": values})
        await client.aclose()
    assert response.status_code == 422
    assert "ghost-model" in response.text


async def test_the_backup_model_needs_a_price(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _load(backend.config_dir, "meeting")
        values["recovery"]["fallback_models"] = ["ghost-model"]
        response = await client.put("/api/config/meeting", json={"values": values})
        await client.aclose()
    assert response.status_code == 422
    assert "ghost-model" in response.text
