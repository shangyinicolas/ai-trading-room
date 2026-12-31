"""Accepting a coach proposal goes through the normal save flows."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from backend.services import AppServices
from meeting.config import RolesConfig
from meeting.prompts import LOCAL_PROMPTS
from meeting.store import NewProposal
from reflection.apply import ProposalNotPending, StaleProposal, accept, reject
from reflection.rules import current_prompt, target_fingerprint
from tests.backend.harness import Backend, running_backend
from tests.reflection.test_material import NOW


def _roles(backend: Backend) -> RolesConfig:
    data = yaml.safe_load(
        (backend.config_dir / "local" / "roles.yaml").read_text(encoding="utf-8")
    )
    return RolesConfig.model_validate(data)


async def _file(
    backend: Backend, kind: str, role_id: str, payload: dict[str, Any]
) -> int:
    store = backend.services.store
    roles = _roles(backend)
    prompt = current_prompt(backend.project_root, roles, role_id)
    reflection_id = await store.start_reflection("manual", NOW)
    assert reflection_id is not None
    await store.finish_reflection(
        reflection_id,
        status="done",
        at=NOW,
        proposals=[
            NewProposal(
                kind=kind,
                role_id=role_id,
                payload=payload,
                reason="r",
                base_fingerprint=target_fingerprint(
                    kind,  # type: ignore[arg-type]
                    role_id,
                    roles,
                    prompt,
                ),
            )
        ],
    )
    return (await store.reflections())[0].proposals[0].proposal_id


def _services(backend: Backend) -> AppServices:
    return backend.services


async def test_accept_prompt_writes_and_versions(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "prompt", "news_analyst", {"prompt_text": "NEW NEWS PROMPT"}
        )
        result = await accept(_services(backend), proposal_id)
        assert result.status == "accepted"
        local = backend.project_root / LOCAL_PROMPTS / "news_analyst.md"
        assert local.read_text(encoding="utf-8") == "NEW NEWS PROMPT"
        versions = await backend.services.store.config_versions("prompt:news_analyst")
        assert versions


async def test_accept_model_changes_roles_yaml(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "model", "trader", {"model": "claude-sonnet-5-5"}
        )
        result = await accept(_services(backend), proposal_id)
        assert result.status == "accepted", result.result
        assert _roles(backend).get("trader").model == "claude-sonnet-5-5"
        assert backend.services.roles.get("trader").model == "claude-sonnet-5-5"
        assert await backend.services.store.config_versions("roles")


async def test_stale_prompt_is_refused(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "prompt", "news_analyst", {"prompt_text": "COACH VERSION"}
        )
        local = backend.project_root / LOCAL_PROMPTS / "news_analyst.md"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text("USER EDIT", encoding="utf-8")
        with pytest.raises(StaleProposal):
            await accept(_services(backend), proposal_id)
        assert local.read_text(encoding="utf-8") == "USER EDIT"
        record = await backend.services.store.proposal(proposal_id)
        assert record is not None
        assert record.status == "stale"


async def test_accept_add_and_remove_role(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        add_id = await _file(
            backend,
            "add_role",
            "macro_analyst",
            {
                "display_name": "Macro Analyst",
                "description": "Rates.",
                "model": "claude-haiku-5-5",
                "prompt_text": "You are the macro analyst.",
            },
        )
        assert (await accept(_services(backend), add_id)).status == "accepted"
        assert "macro_analyst" in _roles(backend).ids()
        remove_id = await _file(backend, "remove_role", "sentiment_analyst", {})
        assert (await accept(_services(backend), remove_id)).status == "accepted"
        assert "sentiment_analyst" not in _roles(backend).ids()


async def test_failed_apply_marks_failed(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "model", "trader", {"model": "no-such-model"}
        )
        result = await accept(_services(backend), proposal_id)
        assert result.status == "failed"
        assert result.result
        assert _roles(backend).get("trader").model != "no-such-model"


async def test_reject_and_not_pending(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "model", "trader", {"model": "claude-sonnet-5-5"}
        )
        assert (await reject(_services(backend), proposal_id)).status == "rejected"
        with pytest.raises(ProposalNotPending):
            await accept(_services(backend), proposal_id)
        with pytest.raises(LookupError):
            await accept(_services(backend), 999)


async def test_accept_a_lesson_proposal_adds_the_lesson(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        reflection_id = await store.start_reflection("manual", NOW)
        assert reflection_id is not None
        await store.finish_reflection(
            reflection_id,
            status="done",
            at=NOW,
            proposals=[
                NewProposal(
                    kind="lesson",
                    role_id="portfolio_manager",
                    payload={"text": "Hold through noise.", "replaces": None},
                    reason="r",
                    base_fingerprint="x",
                )
            ],
        )
        proposal_id = (await store.reflections())[0].proposals[0].proposal_id
        result = await accept(_services(backend), proposal_id)
        assert result.status == "accepted", result.result
        lessons = await store.active_lessons()
        assert [(lesson.role_id, lesson.text) for lesson in lessons] == [
            ("portfolio_manager", "Hold through noise.")
        ]
