"""REST endpoints for the meeting room.

Money goes out as decimal strings; the page only displays it.
"""

import contextlib
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from backend.auth import Session
from backend.portfolio import read_portfolio
from backend.services import AppServices, budget_refusal
from backend.watchlist import SeedFailedError, WatchlistOut
from meeting.broker_gateway import BrokerGatewayError
from meeting.events import Event
from meeting.store import MeetingRecord
from universe.consideration import UndoRefusedError

Symbol = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9.]{0,9}$")]


class MeetingOut(BaseModel):
    meeting_id: str
    kind: str
    trigger: str
    symbols: list[str]
    status: str
    started_at: datetime
    ended_at: datetime | None


class MeetingDetailOut(MeetingOut):
    llm_cost_usd: str
    llm_cost_aud: str


class RoleOut(BaseModel):
    id: str
    display_name: str
    kind: str
    model: str | None
    mcp_servers: list[str]
    skills: list[str]


class RolesOut(BaseModel):
    roles: list[RoleOut]
    meetings: dict[str, list[str]]
    """Meeting kind to the role ids that take part in it."""


class SummaryOut(BaseModel):
    cash_usd: str | None
    equity_usd: str | None
    effective_equity_usd: str | None
    broker: str | None
    """The gateway's broker kind; None while the gateway does not answer."""
    llm_cost_usd: str
    llm_cost_aud: str
    net_pnl_usd: str | None = None
    """Everything trading gained or lost, less the LLM cost."""
    net_pnl_pct: str | None = None


class StartMeetingIn(BaseModel):
    kind: str
    symbols: Annotated[list[Symbol], Field(max_length=10)] = []
    """Empty: the list review picks the symbols."""


class StartMeetingOut(BaseModel):
    meeting_id: str


class AskIn(BaseModel):
    question: Annotated[str, Field(min_length=1, max_length=2000)]


class AskOut(BaseModel):
    answer: str


def _services(request: Request) -> AppServices:
    return request.app.state.services


def _meeting_out(record: MeetingRecord) -> dict[str, object]:
    return {
        "meeting_id": record.meeting_id,
        "kind": record.kind,
        "trigger": record.trigger,
        "symbols": list(record.symbols),
        "status": record.status.value,
        "started_at": record.started_at,
        "ended_at": record.ended_at,
    }


async def _existing(services: AppServices, meeting_id: str) -> MeetingRecord:
    record = await services.store.get_meeting(meeting_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such meeting")
    return record


def api_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/meetings")
    async def list_meetings(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        _: Session,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        before: datetime | None = None,
    ) -> list[MeetingOut]:
        records = await _services(request).store.list_meetings(limit, before)
        return [MeetingOut.model_validate(_meeting_out(r)) for r in records]

    @router.get("/meetings/{meeting_id}")
    async def get_meeting(  # pyright: ignore[reportUnusedFunction]
        meeting_id: str, request: Request, _: Session
    ) -> MeetingDetailOut:
        services = _services(request)
        record = await _existing(services, meeting_id)
        usd, aud = await services.store.llm_cost_totals(meeting_id)
        return MeetingDetailOut.model_validate(
            {**_meeting_out(record), "llm_cost_usd": str(usd), "llm_cost_aud": str(aud)}
        )

    @router.get("/meetings/{meeting_id}/events")
    async def meeting_events(  # pyright: ignore[reportUnusedFunction]
        meeting_id: str,
        request: Request,
        _: Session,
        after_seq: Annotated[int, Query(ge=0)] = 0,
    ) -> list[Event]:
        services = _services(request)
        await _existing(services, meeting_id)
        return await services.store.events(meeting_id, after_seq)

    @router.get("/roles")
    async def roles(request: Request, _: Session) -> RolesOut:  # pyright: ignore[reportUnusedFunction]
        services = _services(request)
        return RolesOut(
            roles=[
                RoleOut(
                    id=role.id,
                    display_name=role.display_name,
                    kind=role.kind.value,
                    model=role.model,
                    mcp_servers=list(role.mcp_servers),
                    skills=list(role.skills),
                )
                for role in services.roles.roles
            ],
            meetings={
                name: sorted({r for stage in kind.stages for r in stage.roles})
                for name, kind in services.meetings.meetings.items()
            },
        )

    @router.get("/summary")
    async def summary(request: Request, _: Session) -> SummaryOut:  # pyright: ignore[reportUnusedFunction]
        services = _services(request)
        usd, aud = await services.store.llm_cost_totals()
        account = None
        try:
            account = await services.readonly.get_account()
            cash, equity, effective, broker = (
                str(account.cash_usd),
                str(account.equity_usd),
                str(account.effective_equity_usd),
                account.broker,
            )
        except BrokerGatewayError:
            cash = equity = effective = broker = None
        net_usd = net_pct = None
        if account is not None:
            # The account alone is still worth showing when the fills fail.
            with contextlib.suppress(BrokerGatewayError):
                result = await read_portfolio(services, account, usd)
                net_usd, net_pct = result.net_usd, result.net_pct
        return SummaryOut(
            cash_usd=cash,
            equity_usd=equity,
            effective_equity_usd=effective,
            broker=broker,
            llm_cost_usd=str(usd),
            llm_cost_aud=str(aud),
            net_pnl_usd=net_usd,
            net_pnl_pct=net_pct,
        )

    @router.post("/meetings")
    async def start_meeting(  # pyright: ignore[reportUnusedFunction]
        body: StartMeetingIn, request: Request, _: Session
    ) -> StartMeetingOut:
        services = _services(request)
        if not services.allow_manual_meetings:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "manual meetings are off")
        if body.kind not in services.meetings.meetings:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "unknown meeting kind")
        if body.kind != "premarket":
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "only pre-market meetings start by hand"
            )
        over = await budget_refusal(services)
        if over is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, over)
        meeting_id = await services.runner.start(
            body.kind, [s.upper() for s in body.symbols], trigger="manual"
        )
        return StartMeetingOut(meeting_id=meeting_id)

    @router.get("/watchlist")
    async def watchlist(request: Request, _: Session) -> WatchlistOut:  # pyright: ignore[reportUnusedFunction]
        return await _services(request).lists.view()

    @router.post("/watchlist/seed")
    async def seed_watchlist(request: Request, _: Session) -> WatchlistOut:  # pyright: ignore[reportUnusedFunction]
        try:
            return await _services(request).lists.seed()
        except SeedFailedError as error:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, str(error)
            ) from error

    @router.post("/watchlist/changes/{change_id}/undo")
    async def undo_change(  # pyright: ignore[reportUnusedFunction]
        change_id: int, request: Request, _: Session
    ) -> WatchlistOut:
        try:
            return await _services(request).lists.undo(change_id)
        except UndoRefusedError as error:
            raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error

    @router.post("/ask")
    async def ask(body: AskIn, request: Request, _: Session) -> AskOut:  # pyright: ignore[reportUnusedFunction]
        over = await budget_refusal(_services(request))
        if over is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, over)
        try:
            answer = await _services(request).runner.ask_manager(body.question)
        except Exception as error:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "the Manager could not answer"
            ) from error
        return AskOut(answer=answer)

    return router
