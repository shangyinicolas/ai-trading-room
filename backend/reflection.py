"""The growth page: the coach's reflections, its proposals and each role's
lessons."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel

from backend.auth import Session
from backend.services import AppServices
from core.clock import NEW_YORK
from meeting.config import RoleKind
from meeting.store import ProposalRecord, ReflectionRecord
from reflection.apply import ProposalNotPending, StaleProposal, accept, reject
from reflection.coach import ReflectionBusy, ReflectionUnavailable
from reflection.rules import current_prompt
from scheduler.budget import over_budget


class TurnOut(BaseModel):
    speaker: str
    text: str


class InterviewOut(BaseModel):
    role_id: str
    meeting_id: str
    what: str = ""
    turns: list[TurnOut]
    error: str | None = None


class LessonChangeOut(BaseModel):
    action: str
    """add, replace, remove or expire."""
    role_id: str
    """Empty for a lesson on a stock."""
    lesson_id: int
    text: str
    symbol: str | None = None


class ProposalOut(BaseModel):
    proposal_id: int
    kind: str
    role_id: str
    reason: str
    status: str
    """pending, accepted, rejected, stale or failed."""
    result: str | None
    prompt_text: str | None = None
    current_prompt: str | None = None
    """The prompt a pending rewrite would replace, for the diff."""
    model: str | None = None
    current_model: str | None = None
    display_name: str | None = None
    description: str | None = None
    lesson_text: str | None = None
    """The lesson a ``lesson`` proposal adds, in English."""
    replaced_text: str | None = None
    """The lesson it replaces, when it replaces one."""


class ReflectionOut(BaseModel):
    reflection_id: int
    trigger: str
    status: str
    """running, done, no_material or failed."""
    started_at: datetime
    finished_at: datetime | None
    headline: str | None
    summary: str | None
    interviews: list[InterviewOut]
    lesson_changes: list[LessonChangeOut]
    notes: list[str]
    proposals: list[ProposalOut]
    error: str | None


class LessonOut(BaseModel):
    lesson_id: int
    text: str
    created_at: datetime


class SymbolLessonOut(BaseModel):
    lesson_id: int
    symbol: str
    text: str
    created_at: datetime


class RoleLessonsOut(BaseModel):
    role_id: str
    display_name: str
    lessons: list[LessonOut]
    limit: int
    prompt_chars: int


class ReflectionsOut(BaseModel):
    available: bool
    reason: str | None
    running: bool
    pending: int
    reflections: list[ReflectionOut]
    roles: list[RoleLessonsOut]
    symbol_lessons: list[SymbolLessonOut]


class StartedReflectionOut(BaseModel):
    reflection_id: int


def _services(request: Request) -> AppServices:
    return request.app.state.services


def _proposal_out(services: AppServices, record: ProposalRecord) -> ProposalOut:
    payload: dict[str, Any] = record.payload
    roles = services.roles
    known = record.role_id in roles.ids()
    pending = record.status == "pending"
    prompt = None
    if pending and record.kind == "prompt" and services.project_root is not None:
        prompt = current_prompt(services.project_root, roles, record.role_id)
    return ProposalOut(
        proposal_id=record.proposal_id,
        kind=record.kind,
        role_id=record.role_id,
        reason=record.reason,
        status=record.status,
        result=record.result,
        prompt_text=payload.get("prompt_text"),
        current_prompt=prompt,
        model=payload.get("model"),
        current_model=roles.get(record.role_id).model if known else None,
        display_name=payload.get("display_name"),
        description=payload.get("description"),
        lesson_text=payload.get("text") if record.kind == "lesson" else None,
        replaced_text=payload.get("replaced_text"),
    )


def _reflection_out(services: AppServices, record: ReflectionRecord) -> ReflectionOut:
    return ReflectionOut(
        reflection_id=record.reflection_id,
        trigger=record.trigger,
        status=record.status,
        started_at=record.started_at,
        finished_at=record.finished_at,
        headline=record.headline,
        summary=record.summary,
        interviews=[InterviewOut.model_validate(i) for i in record.interviews],
        lesson_changes=[
            LessonChangeOut.model_validate(c) for c in record.lesson_changes
        ],
        notes=record.notes,
        proposals=[_proposal_out(services, p) for p in record.proposals],
        error=record.error,
    )


async def _roles_out(services: AppServices) -> list[RoleLessonsOut]:
    lessons = await services.store.active_lessons()
    coach = services.meetings.reflection.coach
    out: list[RoleLessonsOut] = []
    for role in services.roles.roles:
        if role.kind is not RoleKind.LLM or role.id == coach:
            continue
        prompt = (
            current_prompt(services.project_root, services.roles, role.id)
            if services.project_root is not None
            else None
        )
        out.append(
            RoleLessonsOut(
                role_id=role.id,
                display_name=role.display_name,
                lessons=[
                    LessonOut(
                        lesson_id=lesson.lesson_id,
                        text=lesson.text,
                        created_at=lesson.created_at,
                    )
                    for lesson in lessons
                    if lesson.role_id == role.id
                ],
                limit=services.meetings.reflection.max_lessons_per_role,
                prompt_chars=len(prompt or ""),
            )
        )
    return out


def reflection_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/reflections")
    async def overview(request: Request, _: Session) -> ReflectionsOut:  # pyright: ignore[reportUnusedFunction]
        services = _services(request)
        reflector = services.reflector
        reason = (
            "reflection is not set up" if reflector is None else reflector.problem()
        )
        records = await services.store.reflections()
        return ReflectionsOut(
            available=reason is None,
            reason=reason,
            running=await services.store.reflection_running(),
            pending=await services.store.pending_proposal_count(),
            reflections=[_reflection_out(services, r) for r in records],
            roles=await _roles_out(services),
            symbol_lessons=[
                SymbolLessonOut(
                    lesson_id=lesson.lesson_id,
                    symbol=str(lesson.symbol),
                    text=lesson.text,
                    created_at=lesson.created_at,
                )
                for lesson in await services.store.active_symbol_lesson_rows()
            ],
        )

    @router.post("/reflections")
    async def start(request: Request, _: Session) -> StartedReflectionOut:  # pyright: ignore[reportUnusedFunction]
        services = _services(request)
        if services.reflector is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "reflection is not set up")
        clock = services.lists.clock
        over = await over_budget(
            services.store,
            services.budget,
            clock.now().astimezone(NEW_YORK).date(),
            reflection=True,
        )
        if over is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, over)
        try:
            reflection_id = await services.reflector.start("manual")
        except (ReflectionBusy, ReflectionUnavailable) as error:
            raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
        return StartedReflectionOut(reflection_id=reflection_id)

    async def _decide(
        request: Request, proposal_id: int, *, accepting: bool
    ) -> ProposalOut:
        services = _services(request)
        try:
            record = (
                await accept(services, proposal_id)
                if accepting
                else await reject(services, proposal_id)
            )
        except LookupError as error:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
        except (StaleProposal, ProposalNotPending) as error:
            raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
        out = _proposal_out(services, record)
        if record.status == "failed":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, out.result or "not applied"
            )
        return out

    @router.post("/reflections/proposals/{proposal_id}/accept")
    async def accept_proposal(  # pyright: ignore[reportUnusedFunction]
        proposal_id: int, request: Request, _: Session
    ) -> ProposalOut:
        return await _decide(request, proposal_id, accepting=True)

    @router.post("/reflections/proposals/{proposal_id}/reject")
    async def reject_proposal(  # pyright: ignore[reportUnusedFunction]
        proposal_id: int, request: Request, _: Session
    ) -> ProposalOut:
        return await _decide(request, proposal_id, accepting=False)

    @router.delete("/lessons/{lesson_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_lesson(  # pyright: ignore[reportUnusedFunction]
        lesson_id: int, request: Request, _: Session
    ) -> Response:
        services = _services(request)
        if not await services.store.remove_lesson(
            lesson_id, services.lists.clock.now()
        ):
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, f"no active lesson {lesson_id}"
            )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
