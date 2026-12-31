"""Attendance for the roles page: core roles, each kind's bench, the user's
pins and the manager's latest reviews."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from backend.auth import Session
from backend.services import AppServices
from meeting.attendance_rules import bench
from meeting.config import (
    BENCH_STAGES,
    GROUP_STAGES,
    MeetingKindConfig,
    deletable_roles,
)
from meeting.store import AttendanceReviewRecord

_HISTORY = 10


class BenchRoleOut(BaseModel):
    id: str
    display_name: str
    description: str
    stage: str
    group: bool
    """True for debate roles, which are invited as a whole group."""


class ReviewOut(BaseModel):
    meeting_id: str
    created_at: datetime
    summary: str
    useful: list[str]
    not_needed: list[str]
    next_invites: list[str]
    reason: str


class KindAttendanceOut(BaseModel):
    kind: str
    bench: list[BenchRoleOut]
    pins: list[str]
    review: ReviewOut | None
    history: list[ReviewOut]


class AttendanceOut(BaseModel):
    core: list[str]
    max_analyst_invites: int
    deletable: list[str]
    """Analyst-type roles outside the core, which the roles page may delete."""
    kinds: list[KindAttendanceOut]


class PinsIn(BaseModel):
    roles: list[str]


def _services(request: Request) -> AppServices:
    return request.app.state.services


def _bench(services: AppServices, kind: MeetingKindConfig) -> list[BenchRoleOut]:
    core = services.meetings.attendance.core
    seen: dict[str, BenchRoleOut] = {}
    for stage in kind.stages:
        if stage.kind not in BENCH_STAGES:
            continue
        for role_id in bench(stage, core):
            role = services.roles.get(role_id)
            seen.setdefault(
                role_id,
                BenchRoleOut(
                    id=role_id,
                    display_name=role.display_name,
                    description=role.description,
                    stage=stage.kind.value,
                    group=stage.kind in GROUP_STAGES,
                ),
            )
    return list(seen.values())


def _review(record: AttendanceReviewRecord) -> ReviewOut:
    review: dict[str, Any] = record.review
    return ReviewOut(
        meeting_id=record.meeting_id,
        created_at=record.created_at,
        summary=str(review.get("summary", "")),
        useful=list(review.get("useful", [])),
        not_needed=list(review.get("not_needed", [])),
        next_invites=list(review.get("next_invites", [])),
        reason=str(review.get("reason", "")),
    )


async def _kind_out(services: AppServices, name: str) -> KindAttendanceOut:
    history = await services.store.attendance_reviews(name, limit=_HISTORY)
    return KindAttendanceOut(
        kind=name,
        bench=_bench(services, services.meetings.meetings[name]),
        pins=list(await services.store.attendance_pins(name)),
        review=_review(history[0]) if history else None,
        history=[_review(r) for r in history],
    )


def attendance_router() -> APIRouter:
    router = APIRouter(prefix="/api/attendance")

    @router.get("")
    async def overview(request: Request, _: Session) -> AttendanceOut:  # pyright: ignore[reportUnusedFunction]
        services = _services(request)
        attendance = services.meetings.attendance
        return AttendanceOut(
            core=list(attendance.core),
            max_analyst_invites=attendance.max_analyst_invites,
            deletable=sorted(deletable_roles(services.meetings, services.roles)),
            kinds=[
                await _kind_out(services, name) for name in services.meetings.meetings
            ],
        )

    @router.put("/{kind}/pins")
    async def set_pins(  # pyright: ignore[reportUnusedFunction]
        kind: str, body: PinsIn, request: Request, _: Session
    ) -> KindAttendanceOut:
        services = _services(request)
        if kind not in services.meetings.meetings:
            raise HTTPException(404, f"no meeting kind {kind}")
        on_bench = _bench(services, services.meetings.meetings[kind])
        by_id = {role.id: role for role in on_bench}
        unknown = [r for r in body.roles if r not in by_id]
        if unknown:
            raise HTTPException(422, f"not on the {kind} bench: {', '.join(unknown)}")
        groups = {by_id[r].stage for r in body.roles if by_id[r].group}
        chosen = set(body.roles) | {
            r.id for r in on_bench if r.group and r.stage in groups
        }
        pins = [r.id for r in on_bench if r.id in chosen]
        await services.store.set_attendance_pins(kind, pins, services.lists.clock.now())
        return await _kind_out(services, kind)

    return router
