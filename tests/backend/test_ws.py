import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import websockets
from websockets.asyncio.client import ClientConnection

from backend.auth import SESSION_COOKIE
from meeting.events import EventType
from tests.backend.harness import Backend, running_backend
from tests.meeting.harness import fake_llm


async def _session_cookie(backend: Backend) -> str:
    client = await backend.logged_in()
    cookie = client.cookies[SESSION_COOKIE]
    await client.aclose()
    return f"{SESSION_COOKIE}={cookie}"


async def _connect(backend: Backend) -> ClientConnection:
    return await websockets.connect(
        backend.ws_url, additional_headers={"Cookie": await _session_cookie(backend)}
    )


async def _receive(ws: ClientConnection) -> dict[str, Any]:
    return json.loads(await asyncio.wait_for(ws.recv(), timeout=5))


async def _start(backend: Backend, symbols: list[str]) -> str:
    client = await backend.logged_in()
    response = await client.post(
        "/api/meetings", json={"kind": "premarket", "symbols": symbols}
    )
    await client.aclose()
    return response.json()["meeting_id"]


async def test_ws_rejects_without_session(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        with pytest.raises(websockets.InvalidStatus):
            await websockets.connect(backend.ws_url)


async def test_ws_sends_snapshot_first(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        ws = await _connect(backend)
        first = await _receive(ws)
        await ws.close()
    assert first == {"type": "snapshot", "running": []}


async def test_ws_streams_live_events(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        ws = await _connect(backend)
        await _receive(ws)
        meeting_id = await _start(backend, ["NVDA"])
        await backend.runner.wait(meeting_id)
        stored = await backend.meeting.store.events(meeting_id)
        live: list[dict[str, Any]] = []
        while len(live) < len(stored):
            message = await _receive(ws)
            if message["type"] == "event":
                live.append(message["event"])
        await ws.close()
    assert live == [e.model_dump(mode="json") for e in stored]


async def test_ws_catch_up_returns_missed_events(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        meeting_id = await _start(backend, ["NVDA"])
        await backend.runner.wait(meeting_id)
        ws = await _connect(backend)
        await _receive(ws)
        await ws.send(
            json.dumps({"type": "catch_up", "meeting_id": meeting_id, "after_seq": 5})
        )
        reply = await _receive(ws)
        stored = await backend.meeting.store.events(meeting_id, after_seq=5)
        await ws.close()
    assert reply["type"] == "catch_up"
    assert reply["meeting_id"] == meeting_id
    assert [e["seq"] for e in reply["events"]] == [e.seq for e in stored]


async def test_ws_bad_message_gets_error_and_stays_open(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        ws = await _connect(backend)
        await _receive(ws)
        await ws.send("not json")
        first = await _receive(ws)
        await ws.send(
            json.dumps({"type": "message", "meeting_id": "nope", "text": "x"})
        )
        second = await _receive(ws)
        await ws.send(
            json.dumps({"type": "catch_up", "meeting_id": "nope", "after_seq": 0})
        )
        third = await _receive(ws)
        await ws.close()
    assert first["type"] == "error"
    assert second == {"type": "error", "message": "no such meeting"}
    assert third["type"] == "error"


async def test_ws_message_reaches_running_meeting(tmp_path: Path) -> None:
    async with running_backend(tmp_path, llm=fake_llm(delay_s=0.05)) as backend:
        ws = await _connect(backend)
        await _receive(ws)
        meeting_id = await _start(backend, ["NVDA"])
        await ws.send(
            json.dumps({"type": "message", "meeting_id": meeting_id, "text": "hi all"})
        )
        await backend.runner.wait(meeting_id)
        events = await backend.meeting.store.events(meeting_id)
        await ws.close()
    texts = [e.content["text"] for e in events if e.type is EventType.USER_MESSAGE]
    assert texts == ["hi all"]


async def test_ws_question_without_meeting_gets_manager_answer(tmp_path: Path) -> None:
    async with running_backend(tmp_path, llm=fake_llm(manager=["Flat."])) as backend:
        ws = await _connect(backend)
        await _receive(ws)
        await ws.send(
            json.dumps({"type": "message", "meeting_id": None, "text": "pos?"})
        )
        reply = await _receive(ws)
        await ws.close()
    assert reply == {"type": "manager_answer", "answer": "Flat."}


# --- Confirm and Dismiss reach the meeting ---------------------------------


async def test_ws_confirmation_for_ended_meeting_is_refused(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        ws = await _connect(backend)
        await _receive(ws)
        await ws.send(
            json.dumps(
                {
                    "type": "confirm_change",
                    "meeting_id": "gone",
                    "source_seq": 3,
                    "accept": True,
                }
            )
        )
        reply = await _receive(ws)
        await ws.close()
    assert reply == {
        "type": "error",
        "message": "the meeting has ended; nothing was changed",
    }


async def test_ws_confirmation_reaches_running_meeting(tmp_path: Path) -> None:
    async with running_backend(tmp_path, llm=fake_llm(delay_s=0.05)) as backend:
        ws = await _connect(backend)
        await _receive(ws)
        meeting_id = await _start(backend, ["NVDA"])
        await ws.send(
            json.dumps(
                {
                    "type": "confirm_change",
                    "meeting_id": meeting_id,
                    "source_seq": 1,
                    "accept": False,
                }
            )
        )
        await backend.runner.wait(meeting_id)
        events = await backend.meeting.store.events(meeting_id)
        await ws.close()
    (message,) = [e for e in events if e.type is EventType.USER_MESSAGE]
    assert message.content["confirm"] == {"source_seq": 1, "accept": False}
    errors = [e for e in events if e.type is EventType.ERROR]
    assert any("no longer waiting" in e.content["message"] for e in errors)
