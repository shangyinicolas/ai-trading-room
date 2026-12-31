"""REST endpoints for the news monitor.

Read-only: the page can list items, alerts and source health; nothing here can
start a meeting or change a setting.
"""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from backend.auth import Session
from backend.services import AppServices
from newswatch.models import Alert, BriefingEntry, Category, StoredItem


class NewsListOut(BaseModel):
    enabled: bool
    items: list[StoredItem]


class AlertListOut(BaseModel):
    enabled: bool
    alerts: list[Alert]
    items: dict[str, StoredItem]
    """The item behind each alert, by item id."""


class BriefingOut(BaseModel):
    enabled: bool
    waiting: list[BriefingEntry]
    """Queued items no meeting has shown yet, best score first."""
    consumed: list[BriefingEntry]
    """Items a meeting has shown, newest first."""


class SourceOut(BaseModel):
    name: str
    state: str
    note: str
    items_seen: int
    newest_item_at: datetime | None
    median_latency_s: float | None
    last_error: str | None


class SourcesOut(BaseModel):
    enabled: bool
    sources: list[SourceOut]


def _services(request: Request) -> AppServices:
    return request.app.state.services


def news_router() -> APIRouter:
    router = APIRouter(prefix="/api/news")

    @router.get("")
    async def list_news(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        _: Session,
        category: Category | None = None,
        min_score: Annotated[int | None, Query(ge=0, le=10)] = None,
        since: datetime | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        include_filtered: bool = False,
    ) -> NewsListOut:
        store = _services(request).news_store
        if store is None:
            return NewsListOut(enabled=False, items=[])
        items = await store.items(
            limit=limit,
            category=category,
            min_score=min_score,
            since=since,
            passed_only=not include_filtered,
        )
        return NewsListOut(enabled=True, items=items)

    @router.get("/alerts")
    async def list_alerts(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        _: Session,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> AlertListOut:
        store = _services(request).news_store
        if store is None:
            return AlertListOut(enabled=False, alerts=[], items={})
        alerts = await store.alerts(limit)
        found = await store.items_by_ids([a.item_id for a in alerts])
        return AlertListOut(
            enabled=True,
            alerts=alerts,
            items={stored.item.item_id: stored for stored in found},
        )

    @router.get("/briefing")
    async def briefing(  # pyright: ignore[reportUnusedFunction]
        request: Request, _: Session
    ) -> BriefingOut:
        services = _services(request)
        store = services.news_store
        if store is None:
            return BriefingOut(enabled=False, waiting=[], consumed=[])
        hours = (
            services.newswatch.settings.briefing.expire_hours
            if services.newswatch is not None
            else 18
        )
        since = services.lists.clock.now() - timedelta(hours=hours)
        return BriefingOut(
            enabled=True,
            waiting=await store.waiting_briefing(since),
            consumed=await store.consumed_briefing(),
        )

    @router.get("/sources")
    async def sources(request: Request, _: Session) -> SourcesOut:  # pyright: ignore[reportUnusedFunction]
        watch = _services(request).newswatch
        if watch is None:
            return SourcesOut(enabled=False, sources=[])
        return SourcesOut(
            enabled=True,
            sources=[
                SourceOut(
                    name=h.name,
                    state=h.state,
                    note=h.note,
                    items_seen=h.items_seen,
                    newest_item_at=h.newest_item_at,
                    median_latency_s=h.median_latency_s,
                    last_error=h.last_error,
                )
                for h in watch.health()
            ],
        )

    return router
