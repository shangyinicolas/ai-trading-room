"""The live WebSocket: events out, the user's messages in.

The subscription opens before the snapshot is sent, so no event can fall in the
gap between them; anything missed during a disconnect is fetched by sequence
number with ``catch_up``.
"""

import asyncio
import contextlib
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ValidationError

from backend.auth import SESSION_COOKIE, Auth
from backend.coach_chat import coach_request
from backend.origins import request_allowed
from backend.protocol import (
    CLIENT_MESSAGE,
    CatchUp,
    CatchUpReply,
    ConfirmChange,
    ErrorMessage,
    EventMessage,
    ManagerAnswer,
    RunningMeeting,
    SendMessage,
    Snapshot,
)
from backend.services import AppServices, budget_refusal
from meeting.store import MeetingStatus
from notify.render import tg_text

logger = logging.getLogger(__name__)

# Refusing before accept turns into an HTTP 403 handshake failure in the
# browser (it sees close code 1006); the code below only reaches non-browser
# clients.
_REFUSED = 4403


async def _send(websocket: WebSocket, message: BaseModel) -> None:
    await websocket.send_text(message.model_dump_json())


async def _snapshot(services: AppServices) -> Snapshot:
    running: list[RunningMeeting] = []
    for record in await services.store.list_meetings(
        limit=50, status=MeetingStatus.RUNNING
    ):
        events = await services.store.events(record.meeting_id)
        running.append(
            RunningMeeting(
                meeting_id=record.meeting_id,
                last_seq=events[-1].seq if events else 0,
            )
        )
    return Snapshot(running=running)


async def _handle(services: AppServices, websocket: WebSocket, raw: str) -> None:
    try:
        message = CLIENT_MESSAGE.validate_json(raw)
    except ValidationError as error:
        await _send(websocket, ErrorMessage(message=f"bad message: {error.errors()}"))
        return
    if isinstance(message, CatchUp):
        if await services.store.get_meeting(message.meeting_id) is None:
            await _send(websocket, ErrorMessage(message="no such meeting"))
            return
        events = await services.store.events(message.meeting_id, message.after_seq)
        await _send(
            websocket, CatchUpReply(meeting_id=message.meeting_id, events=events)
        )
        return
    if isinstance(message, ConfirmChange):
        if not await services.runner.post_confirmation(
            message.meeting_id, message.source_seq, accept=message.accept
        ):
            await _send(
                websocket,
                ErrorMessage(message="the meeting has ended; nothing was changed"),
            )
        return
    await _handle_text(services, websocket, message)


async def _handle_text(
    services: AppServices, websocket: WebSocket, message: SendMessage
) -> None:
    outcome = await coach_request(services, message.text)
    if outcome is not None:
        # The coach is in no meeting: the message starts a reflection instead.
        answer = tg_text(outcome.key, why=outcome.reason)
        await _send(websocket, ManagerAnswer(answer=answer))
        return
    if message.meeting_id is None:
        over = await budget_refusal(services)
        if over is not None:
            await _send(websocket, ErrorMessage(message=over))
            return
        answer = await services.runner.ask_manager(message.text)
        await _send(websocket, ManagerAnswer(answer=answer))
        return
    try:
        await services.runner.post_message(message.meeting_id, message.text)
    except KeyError:
        await _send(websocket, ErrorMessage(message="no such meeting"))


def ws_router() -> APIRouter:
    router = APIRouter()

    @router.websocket("/ws")
    async def live(websocket: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        auth: Auth = websocket.app.state.auth
        if not auth.is_valid_session(
            websocket.cookies.get(SESSION_COOKIE)
        ) or not request_allowed(websocket.scope):
            await websocket.close(code=_REFUSED)
            return
        services: AppServices = websocket.app.state.services
        await websocket.accept()
        subscription = services.events.subscribe()

        async def forward_events() -> None:
            async for event in subscription:
                await _send(websocket, EventMessage(event=event))
            # The subscription ended (closed or fell behind): the page must
            # reconnect and catch up.
            await websocket.close()

        await _send(websocket, await _snapshot(services))
        forwarding = asyncio.create_task(forward_events())
        try:
            while True:
                frame = await websocket.receive()
                if frame["type"] == "websocket.disconnect":
                    break
                raw = frame.get("text")
                if raw is None:
                    await _send(websocket, ErrorMessage(message="send JSON text"))
                    continue
                try:
                    await _handle(services, websocket, raw)
                except Exception:
                    # A failed answer must not drop the connection (review I2).
                    logger.exception("could not handle a page message")
                    await _send(
                        websocket,
                        ErrorMessage(message="the Manager could not answer; try again"),
                    )
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            subscription.close()
            forwarding.cancel()
            with contextlib.suppress(asyncio.CancelledError, RuntimeError):
                await forwarding

    return router
