"""The latest stored track record snapshot, read-only for the web page."""

import logging

from fastapi import APIRouter, Request
from pydantic import BaseModel, ValidationError

from backend.auth import Session
from backend.services import AppServices
from trackrecord.models import TrackRecord

logger = logging.getLogger(__name__)


class TrackRecordOut(BaseModel):
    record: TrackRecord | None


def track_record_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/track-record")
    async def track_record(request: Request, _: Session) -> TrackRecordOut:  # pyright: ignore[reportUnusedFunction]
        services: AppServices = request.app.state.services
        latest = await services.store.latest_track_record()
        if latest is None:
            return TrackRecordOut(record=None)
        content = latest[1]
        try:
            return TrackRecordOut(record=TrackRecord.model_validate(content))
        except ValidationError:
            logger.warning("stored track record no longer validates", exc_info=True)
            return TrackRecordOut(record=None)

    return router
