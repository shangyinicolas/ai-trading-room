"""Accept or reject a coach proposal.

Accepting goes through the same save flows as the roles page, so it is checked,
versioned and can be rolled back. A proposal written against a prompt or role
the user changed since is refused as out of date, never applied over the edit.
"""

from typing import Any

from fastapi.responses import JSONResponse

from backend.config_admin import roles_admin
from backend.config_admin.api import save_group
from backend.config_admin.checks import ConfigInvalid
from backend.config_admin.prompts import save_prompt
from backend.config_admin.yaml_io import read_values
from backend.services import AppServices
from meeting.store import ProposalRecord
from reflection.rules import current_prompt, target_fingerprint
from reflection.schemas import ProposalKind


class StaleProposal(Exception):
    """The prompt or role changed after the coach wrote the proposal."""


class ProposalNotPending(Exception):
    """The proposal was already accepted, rejected or found out of date."""


def _dirs(services: AppServices):
    assert services.config_dir is not None
    assert services.project_root is not None
    return services.config_dir, services.project_root


async def _pending(services: AppServices, proposal_id: int) -> ProposalRecord:
    record = await services.store.proposal(proposal_id)
    if record is None:
        raise LookupError(f"no proposal {proposal_id}")
    if record.status != "pending":
        raise ProposalNotPending(f"proposal {proposal_id} is {record.status}")
    return record


def _errors(error: ConfigInvalid) -> str:
    return "; ".join(
        f"{e.field}: {e.message}" if e.field else e.message for e in error.errors
    )


async def _finish(
    services: AppServices, record: ProposalRecord, status: str, result: str | None
) -> ProposalRecord:
    await services.store.set_proposal_status(
        record.proposal_id, status, result, services.lists.clock.now()
    )
    updated = await services.store.proposal(record.proposal_id)
    assert updated is not None
    return updated


async def accept(services: AppServices, proposal_id: int) -> ProposalRecord:
    _, root = _dirs(services)
    async with services.config_lock:
        record = await _pending(services, proposal_id)
        if record.kind == "lesson":
            return await _accept_lesson(services, record)
        roles = services.roles
        kind: ProposalKind = record.kind  # type: ignore[assignment]
        prompt = current_prompt(root, roles, record.role_id)
        if target_fingerprint(kind, record.role_id, roles, prompt) != (
            record.base_fingerprint
        ):
            await _finish(
                services, record, "stale", "changed since the coach proposed this"
            )
            raise StaleProposal(f"proposal {proposal_id} is out of date")
        try:
            failure = await _apply(services, record, kind)
        except ConfigInvalid as error:
            failure = _errors(error)
        except (KeyError, ValueError) as error:
            failure = str(error)
        if failure is not None:
            return await _finish(services, record, "failed", failure)
        return await _finish(services, record, "accepted", None)


async def _accept_lesson(
    services: AppServices, record: ProposalRecord
) -> ProposalRecord:
    """A lesson for a role that sets ratings and sizes, approved by the user."""
    status, _ = await services.store.accept_lesson_proposal(
        record.proposal_id,
        max_per_role=services.meetings.reflection.max_lessons_per_role,
        at=services.lists.clock.now(),
    )
    updated = await services.store.proposal(record.proposal_id)
    assert updated is not None
    if status == "stale":
        raise StaleProposal(f"proposal {record.proposal_id} is out of date")
    return updated


async def _apply(
    services: AppServices, record: ProposalRecord, kind: ProposalKind
) -> str | None:
    """Apply through the save flows; a refusal comes back as text."""
    config_dir, root = _dirs(services)
    payload: dict[str, Any] = record.payload
    now = services.lists.clock.now()
    if kind == "prompt":
        await save_prompt(
            root,
            services.store,
            services.roles,
            record.role_id,
            str(payload["prompt_text"]),
            now,
        )
        return None
    if kind == "model":
        values, _ = read_values(config_dir, "roles")
        for role in values.get("roles", []):
            if role.get("id") == record.role_id:
                role["model"] = payload.get("model")
        result = await save_group(
            services, "roles", values, None, confirm_loosening=True
        )
        if isinstance(result, JSONResponse):
            return bytes(result.body).decode("utf-8")
        return None
    if kind == "add_role":
        await roles_admin.add_role(
            services,
            root,
            config_dir,
            roles_admin.NewRoleIn(
                id=record.role_id,
                display_name=str(payload.get("display_name", record.role_id)),
                description=str(payload.get("description", "")),
                model=str(payload.get("model", "")),
                prompt_text=str(payload.get("prompt_text", "")),
            ),
        )
        return None
    await roles_admin.delete_role(services, root, config_dir, record.role_id)
    return None


async def reject(services: AppServices, proposal_id: int) -> ProposalRecord:
    async with services.config_lock:
        record = await _pending(services, proposal_id)
        return await _finish(services, record, "rejected", None)
