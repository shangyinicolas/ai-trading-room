"""``@coach`` from the web page and approving from the phone: one code path."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import websockets
from websockets.asyncio.client import ClientConnection

from backend.auth import SESSION_COOKIE
from backend.coach_chat import coach_request, decide_proposal
from meeting.prompts import LOCAL_PROMPTS
from notify.models import Notice, RichMessage
from notify.settings import NotifyPrefs, TelegramInbound, TelegramSettings
from reflection.apply import accept
from reflection.push import ReflectionPusher
from tests.backend.harness import Backend, running_backend
from tests.backend.test_ws import _connect, _receive  # pyright: ignore[reportPrivateUsage]
from tests.reflection.test_apply import _file  # pyright: ignore[reportPrivateUsage]

_ = (asyncio, json, websockets, ClientConnection, SESSION_COOKIE)


class Sink:
    def __init__(self) -> None:
        self.sent: list[Notice | RichMessage] = []

    async def send(self, notice: Notice | RichMessage) -> bool:
        self.sent.append(notice)
        return True


class Buttons:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail = fail

    async def send_text(
        self,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: list[tuple[str, str]] | None = None,
    ) -> int | None:
        if self.fail:
            raise RuntimeError("down")
        self.sent.append({"text": text, "buttons": buttons})
        return 1


def _pusher(
    backend: Backend, sink: Sink, api: Buttons | None, *, inbound: bool = True
) -> ReflectionPusher:
    prefs = NotifyPrefs(TelegramSettings(inbound=TelegramInbound(enabled=inbound)))
    return ReflectionPusher(
        store=backend.services.store,
        notifier=sink,
        api=api,
        prefs=prefs,
        roles=lambda: backend.services.roles,
        project_root=backend.project_root,
    )


async def test_decide_approves_once_then_says_it_was_handled(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "prompt", "news_analyst", {"prompt_text": "NEW PROMPT"}
        )
        assert await decide_proposal(backend.services, proposal_id, True) == "approved"
        assert await decide_proposal(backend.services, proposal_id, True) == "decided"
        assert await decide_proposal(backend.services, proposal_id, False) == "decided"
        assert await decide_proposal(backend.services, 9999, True) == "decided"


async def test_a_page_decision_wins_over_the_phone(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "prompt", "news_analyst", {"prompt_text": "NEW PROMPT"}
        )
        await accept(backend.services, proposal_id)
        assert await decide_proposal(backend.services, proposal_id, False) == "decided"


async def test_rejecting_from_the_phone_changes_nothing(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "model", "trader", {"model": "claude-sonnet-5-5"}
        )
        before = backend.services.roles.get("trader").model
        assert await decide_proposal(backend.services, proposal_id, False) == "rejected"
        assert backend.services.roles.get("trader").model == before


async def test_an_edited_prompt_makes_the_phone_approval_stale(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "prompt", "news_analyst", {"prompt_text": "COACH VERSION"}
        )
        local = backend.project_root / LOCAL_PROMPTS / "news_analyst.md"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text("USER EDIT", encoding="utf-8")
        assert (
            await decide_proposal(backend.services, proposal_id, True)
            == "stale_proposal"
        )
        assert local.read_text(encoding="utf-8") == "USER EDIT"


async def test_only_a_message_naming_the_coach_is_taken(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        assert await coach_request(backend.services, "@trader why?") is None
        assert await coach_request(backend.services, "hello") is None
        empty = await coach_request(backend.services, "@coach")
        assert empty is not None
        assert empty.key == "coach_empty"


async def test_ws_message_to_the_coach_is_answered_and_starts_no_meeting(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        ws = await _connect(backend)
        await _receive(ws)
        await ws.send(
            json.dumps({"type": "message", "meeting_id": None, "text": "@coach"})
        )
        reply = await _receive(ws)
        await ws.close()
    assert reply["type"] == "manager_answer"
    assert "@coach" in reply["answer"] or "coach" in reply["answer"].lower()


async def test_the_summary_and_a_button_message_per_proposal(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        proposal_id = await _file(
            backend, "model", "trader", {"model": "claude-sonnet-5-5"}
        )
        reflection = (await backend.services.store.reflections())[0]
        sink, api = Sink(), Buttons()
        await _pusher(backend, sink, api).done(reflection.reflection_id)
        assert len(sink.sent) == 1
        message = sink.sent[0]
        assert isinstance(message, RichMessage)
        assert "1 proposal" in json.dumps(message.model_dump(), default=str)
        assert len(api.sent) == 1
        assert api.sent[0]["buttons"] == [
            ("Approve", f"p|{proposal_id}|y"),
            ("Reject", f"p|{proposal_id}|n"),
        ]
        assert "trader" in api.sent[0]["text"]


async def test_without_telegram_replies_there_are_no_buttons(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        await _file(backend, "model", "trader", {"model": "claude-sonnet-5-5"})
        reflection = (await backend.services.store.reflections())[0]
        sink, api = Sink(), Buttons()
        await _pusher(backend, sink, api, inbound=False).done(reflection.reflection_id)
        assert len(sink.sent) == 1
        assert api.sent == []
        text = json.dumps(sink.sent[0].model_dump(), default=str)
        assert "Growth page" in text


async def test_a_failed_reflection_pushes_one_plain_line(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        started = await store.start_reflection("user: x", backend.meeting.clock.now())
        assert started is not None
        await store.finish_reflection(
            started,
            status="failed",
            at=backend.meeting.clock.now(),
            error="RuntimeError: secret detail",
        )
        sink = Sink()
        await _pusher(backend, sink, None).done(started)
        assert len(sink.sent) == 1
        assert "secret detail" not in json.dumps(sink.sent[0].model_dump(), default=str)


async def test_the_pusher_never_raises(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        await _file(backend, "model", "trader", {"model": "claude-sonnet-5-5"})
        reflection = (await backend.services.store.reflections())[0]
        await _pusher(backend, Sink(), Buttons(fail=True)).done(
            reflection.reflection_id
        )
        await _pusher(backend, Sink(), None).done(424242)


@pytest.mark.parametrize("kind", ["prompt", "add_role", "remove_role", "lesson"])
async def test_every_proposal_kind_has_a_message(tmp_path: Path, kind: str) -> None:
    from reflection.push import proposal_text

    async with running_backend(tmp_path) as backend:
        payload: dict[str, Any] = {
            "prompt_text": "line one\nline two",
            "display_name": "Quant",
            "description": "numbers",
            "model": "claude-sonnet-5-5",
            "text": "Hold through noise.",
        }
        role = "news_analyst" if kind != "add_role" else "quant"
        proposal_id = await _file(backend, kind, role, payload)
        record = await backend.services.store.proposal(proposal_id)
        assert record is not None
        text = proposal_text(record, backend.services.roles, backend.project_root)
        assert text is not None
        assert role in text
