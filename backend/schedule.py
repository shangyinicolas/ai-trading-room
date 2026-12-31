"""Today's scheduled pre-market outcome, so the meeting room can say why no
meeting ran on a quiet morning."""

from fastapi import APIRouter, Request
from pydantic import BaseModel

from backend.auth import Session
from backend.services import AppServices
from core.clock import NEW_YORK


class PremarketJobOut(BaseModel):
    status: str
    """running, started, quiet, skipped or missed."""
    reason: str | None
    meeting_id: str | None


class ScheduleTodayOut(BaseModel):
    premarket: PremarketJobOut | None


def schedule_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/schedule/today")
    async def today(request: Request, _: Session) -> ScheduleTodayOut:  # pyright: ignore[reportUnusedFunction]
        services: AppServices = request.app.state.services
        day = services.lists.clock.now().astimezone(NEW_YORK).date()
        job = await services.store.job(f"premarket:{day.isoformat()}")
        if job is None:
            return ScheduleTodayOut(premarket=None)
        return ScheduleTodayOut(
            premarket=PremarketJobOut(
                status=job.status, reason=job.reason, meeting_id=job.meeting_id
            )
        )

    return router
