"""The settings page API: overview, save, loosening, history, rollback, prompts."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.backend.harness import PASSWORD, running_backend


def _local(backend_config: Path, name: str) -> str:
    return (backend_config / "local" / f"{name}.yaml").read_text(encoding="utf-8")


def _values(backend_config: Path, name: str) -> dict[str, Any]:
    return yaml.safe_load(_local(backend_config, name))


async def test_overview_lists_every_group_and_no_secret(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        body = (await client.get("/api/config")).json()
        await client.aclose()
    groups = {g["name"]: g for g in body["groups"]}
    assert len(groups) == 12
    assert groups["risk"]["editable"] is True
    assert groups["risk"]["applies"] == ["next_meeting", "restart_broker"]
    assert groups["scheduler"]["configured"] is False
    assert all(g["editable"] for g in groups.values())
    assert groups["pricing"]["applies"] == ["next_meeting"]
    assert groups["backend"]["applies"] == ["restart_backend"]
    assert groups["newswatch"]["key_applies"] == {"enabled": "restart_backend"}
    locked = {f["path"] for f in groups["broker"]["locked"]}
    assert "moomoo.trd_env" in locked
    assert "moomoo.acc_id" not in locked  # hidden ones are not even listed
    assert "properties" in groups["risk"]["json_schema"]
    assert "acc_id" not in str(groups["broker"]["values"])
    assert PASSWORD not in str(body)
    secrets = {s["name"]: s["is_set"] for s in body["secrets"]}
    assert secrets["AI_TRADER_WEB_PASSWORD"] is True
    assert secrets["ANTHROPIC_API_KEY"] is False
    assert "trader" in body["options"]["role_ids"]
    assert "broker-readonly" in body["options"]["mcp_servers"]
    assert "technical-indicators" in body["options"]["skills"]
    assert "claude-haiku-5-5" in body["options"]["models"]
    assert "execution" in body["options"]["stage_kinds"]


async def test_tightening_saves_and_keeps_comments(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _values(backend.config_dir, "risk") | {"max_positions": 4}
        response = await client.put("/api/config/risk", json={"values": values})
        await client.aclose()
        text = _local(backend.config_dir, "risk")
    assert response.status_code == 200
    assert "max_positions: 4" in text
    assert "# Most positions held at once" in text


async def test_loosening_needs_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _values(backend.config_dir, "risk") | {"stock_max_weight_pct": "0.30"}
        refused = await client.put("/api/config/risk", json={"values": values})
        unchanged = _local(backend.config_dir, "risk")
        confirmed = await client.put(
            "/api/config/risk", json={"values": values, "confirm_loosening": True}
        )
        await client.aclose()
        saved = _values(backend.config_dir, "risk")
    assert refused.status_code == 409
    assert refused.json()["loosenings"][0]["field"] == "stock_max_weight_pct"
    assert '"0.30"' not in unchanged
    assert confirmed.status_code == 200
    assert saved["stock_max_weight_pct"] == "0.30"


async def test_invalid_values_name_the_field(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _values(backend.config_dir, "risk") | {"max_positions": 0}
        response = await client.put("/api/config/risk", json={"values": values})
        await client.aclose()
    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "max_positions"


async def test_unknown_and_traversal_group_names_are_refused(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        unknown = await client.put("/api/config/nope", json={"values": {}})
        dotted = await client.put("/api/config/..%2Frisk", json={"values": {}})
        rollback_target = await backend.services.store.record_config_version(
            "../risk", "a: 1\n", "a: 2\n", ["a"], backend.meeting.clock.now()
        )
        rolled = await client.post(f"/api/config/rollback/{rollback_target}", json={})
        await client.aclose()
    assert unknown.status_code == 404
    assert dotted.status_code in (404, 405)
    assert rolled.status_code == 404


async def test_first_scheduler_save_creates_the_file_from_the_example(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        example = (backend.config_dir / "scheduler.example.yaml").read_text("utf-8")
        values = yaml.safe_load(example) | {"tick_s": 20}
        response = await client.put("/api/config/scheduler", json={"values": values})
        await client.aclose()
        text = _local(backend.config_dir, "scheduler")
    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert "tick_s: 20" in text
    assert "# Meeting schedule" in text


async def test_roles_save_reaches_the_roles_panel(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _values(backend.config_dir, "roles")
        for role in values["roles"]:
            if role["id"] == "trader":
                role["display_name"] = "Head Trader"
        saved = await client.put("/api/config/roles", json={"values": values})
        roles = (await client.get("/api/roles")).json()
        await client.aclose()
    assert saved.status_code == 200
    names = {r["id"]: r["display_name"] for r in roles["roles"]}
    assert names["trader"] == "Head Trader"


async def test_history_and_rollback_after_an_overwrite(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        original = _local(backend.config_dir, "risk")
        values = _values(backend.config_dir, "risk")
        await client.put(
            "/api/config/risk", json={"values": values | {"max_positions": 4}}
        )
        await client.put(
            "/api/config/risk", json={"values": values | {"max_positions": 3}}
        )
        history = (await client.get("/api/config/history/risk")).json()
        oldest = history[-1]["version_id"]
        restored = await client.post(
            f"/api/config/rollback/{oldest}", json={"confirm_loosening": True}
        )
        after = _local(backend.config_dir, "risk")
        history_after = (await client.get("/api/config/history/risk")).json()
        await client.aclose()
    assert [h["changes"] for h in history] == [["max_positions"], ["max_positions"]]
    assert restored.status_code == 200
    assert after == original
    assert len(history_after) == 3


async def test_rollback_that_loosens_needs_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _values(backend.config_dir, "risk")
        await client.put(
            "/api/config/risk", json={"values": values | {"max_positions": 4}}
        )
        version = (await client.get("/api/config/history/risk")).json()[0]
        refused = await client.post(
            f"/api/config/rollback/{version['version_id']}", json={}
        )
        confirmed = await client.post(
            f"/api/config/rollback/{version['version_id']}",
            json={"confirm_loosening": True},
        )
        missing = await client.post("/api/config/rollback/999", json={})
        await client.aclose()
    assert refused.status_code == 409
    assert confirmed.status_code == 200
    assert missing.status_code == 404


async def test_prompt_save_and_restore(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        default = (await client.get("/api/config/prompts/trader")).json()
        saved = await client.put(
            "/api/config/prompts/trader", json={"text": "my trader"}
        )
        history = (await client.get("/api/config/history/prompt:trader")).json()
        restored = await client.delete("/api/config/prompts/trader")
        code_role = await client.get("/api/config/prompts/execution")
        await client.aclose()
    assert default["is_custom"] is False
    assert saved.json() == {"key": "trader", "text": "my trader", "is_custom": True}
    assert len(history) == 1
    assert restored.json()["text"] == default["text"]
    assert code_role.status_code == 404


async def test_prompt_rollback_restores_the_earlier_text(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        await client.put("/api/config/prompts/trader", json={"text": "one"})
        await client.put("/api/config/prompts/trader", json={"text": "two"})
        latest = (await client.get("/api/config/history/prompt:trader")).json()[0]
        await client.post(f"/api/config/rollback/{latest['version_id']}", json={})
        now = (await client.get("/api/config/prompts/trader")).json()
        await client.aclose()
    assert now["text"] == "one"


async def test_config_api_needs_login(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = backend.client()
        responses = [
            await client.get("/api/config"),
            await client.put("/api/config/risk", json={"values": {}}),
            await client.get("/api/config/history/risk"),
            await client.post("/api/config/rollback/1", json={}),
            await client.get("/api/config/prompts/trader"),
        ]
        await client.aclose()
    assert [r.status_code for r in responses] == [401] * 5


async def test_a_rendered_file_that_fails_validation_is_not_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from backend.config_admin import api as config_api

    monkeypatch.setattr(config_api, "render_update", lambda *_: "max_positions: 0\n")
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        before = _local(backend.config_dir, "risk")
        values = _values(backend.config_dir, "risk") | {"max_positions": 4}
        response = await client.put("/api/config/risk", json={"values": values})
        await client.aclose()
        after = _local(backend.config_dir, "risk")
    assert response.status_code == 422
    assert after == before


async def test_rollback_of_a_prompt_no_role_has_is_not_found(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        version = await backend.services.store.record_config_version(
            "prompt:ghost", "old", "new", ["text"], backend.meeting.clock.now()
        )
        client = await backend.logged_in()
        response = await client.post(f"/api/config/rollback/{version}", json={})
        await client.aclose()
    assert response.status_code == 404


async def test_a_save_that_does_not_reload_is_undone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file the running backend cannot load would also break the next start,
    so the save is undone and reported as an error (PR 16 review)."""
    async with running_backend(tmp_path) as backend:
        assert backend.services.live is not None

        async def broken(_: str) -> None:
            raise RuntimeError("reload broke")

        monkeypatch.setattr(backend.services.live, "reload", broken)
        before = _local(backend.config_dir, "risk")
        client = await backend.logged_in()
        values = _values(backend.config_dir, "risk") | {"max_positions": 4}
        response = await client.put("/api/config/risk", json={"values": values})
        await client.aclose()
        after = _local(backend.config_dir, "risk")
        history = await backend.services.store.config_versions("risk")
    assert response.status_code == 500
    assert "reload broke" in response.json()["detail"]
    assert after == before
    assert history == []


async def test_a_first_save_that_does_not_reload_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_backend(tmp_path) as backend:
        assert backend.services.live is not None

        async def broken(_: str) -> None:
            raise RuntimeError("reload broke")

        monkeypatch.setattr(backend.services.live, "reload", broken)
        values = _values(backend.config_dir, "guard")
        local = backend.config_dir / "local" / "guard.yaml"
        local.unlink()
        client = await backend.logged_in()
        response = await client.put("/api/config/guard", json={"values": values})
        await client.aclose()
    assert response.status_code == 500
    assert not local.exists()


async def test_first_save_that_loosens_the_example_needs_confirmation(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        (backend.config_dir / "local" / "risk.yaml").unlink()
        example = (backend.config_dir / "risk.example.yaml").read_text("utf-8")
        values = yaml.safe_load(example) | {"stock_max_weight_pct": "0.30"}
        refused = await client.put("/api/config/risk", json={"values": values})
        await client.aclose()
    assert refused.status_code == 409
    assert refused.json()["loosenings"][0]["field"] == "stock_max_weight_pct"


async def test_options_name_each_models_provider(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        (backend.config_dir / "local" / "pricing.yaml").write_text(
            (backend.config_dir / "pricing.example.yaml").read_text("utf-8"),
            encoding="utf-8",
        )
        client = await backend.logged_in()
        options = (await client.get("/api/config")).json()["options"]
        await client.aclose()
    providers = options["model_providers"]
    assert providers["claude-haiku-5-5"] == "anthropic"
    assert providers["gpt-6-luna"] == "openai"
    assert providers["gemini-3.8-flash"] == "gemini"
    assert providers["deepseek-flash"] == "deepseek"
    assert set(providers) == set(options["models"])


# --- locked fields -----------------------------------------------------------------


async def test_guard_connection_fields_are_read_only(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _values(backend.config_dir, "guard") | {
            "broker_trading_url": "http://127.0.0.1:1/mcp"
        }
        response = await client.put(
            "/api/config/guard", json={"values": values, "confirm_loosening": True}
        )
        await client.aclose()
    assert response.status_code == 403
    assert "broker_trading_url" in response.json()["detail"]


async def test_invalid_current_file_needs_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _values(backend.config_dir, "risk")
        local = backend.config_dir / "local" / "risk.yaml"
        local.write_text("max_positions: not-a-number" + chr(10), encoding="utf-8")
        refused = await client.put("/api/config/risk", json={"values": values})
        await client.aclose()
    assert refused.status_code == 409
    assert refused.json()["loosenings"][0]["field"] == "*"
