"""The latest strategy library snapshot, read-only for the web page."""

import logging

from fastapi import APIRouter, Request
from pydantic import BaseModel, ValidationError

from backend.auth import Session
from backend.services import AppServices
from strategylab.models import StrategyLabSnapshot

logger = logging.getLogger(__name__)


class StrategiesOut(BaseModel):
    snapshot: StrategyLabSnapshot | None


def strategies_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/strategies")
    async def strategies(request: Request, _: Session) -> StrategiesOut:  # pyright: ignore[reportUnusedFunction]
        services: AppServices = request.app.state.services
        latest = await services.store.latest_strategy_snapshot()
        if latest is None:
            return StrategiesOut(snapshot=None)
        try:
            return StrategiesOut(snapshot=StrategyLabSnapshot.model_validate(latest[1]))
        except ValidationError:
            logger.warning(
                "stored strategy snapshot no longer validates", exc_info=True
            )
            return StrategiesOut(snapshot=None)

    return router
