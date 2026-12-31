"""The message id Telegram gives back is kept for a reply to find its meeting, and
the poll and reply calls carry what Telegram expects without logging the token."""

import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from notify.channels import PushPlusChannel, TelegramChannel
from notify.models import Notice, NoticeKind
from notify.notifier import Delivery, Notifier
from notify.telegram_api import TelegramApi


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler)


async def test_telegram_send_returns_the_message_id() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})

    async with _client(httpx.MockTransport(handle)) as client:
        channel = TelegramChannel(SecretStr("fake"), "1", client)
        assert await channel.send("T", "B") == 77
        assert await channel.send_html("T", "B", "<b>B</b>") == 77


async def test_a_reply_without_a_result_has_no_id() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    async with _client(httpx.MockTransport(handle)) as client:
        assert (
            await TelegramChannel(SecretStr("fake"), "1", client).send("T", "B") is None
        )


async def test_the_notifier_says_which_telegram_message_carried_it() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if "pushplus" in str(request.url):
            return httpx.Response(500)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})

    async with _client(httpx.MockTransport(handle)) as client:
        notifier = Notifier(
            [
                PushPlusChannel(SecretStr("p"), client),
                TelegramChannel(SecretStr("fake"), "1", client),
            ]
        )
        notice = Notice(kind=NoticeKind.NEWS, title="t", detail="d")
        assert await notifier.deliver(notice) == Delivery(True, 5)
        assert await notifier.send(notice) is True


async def test_a_pushplus_delivery_has_no_telegram_id() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 200})

    async with _client(httpx.MockTransport(handle)) as client:
        notifier = Notifier([PushPlusChannel(SecretStr("p"), client)])
        notice = Notice(kind=NoticeKind.NEWS, title="t", detail="d")
        assert await notifier.deliver(notice) == Delivery(True, None)


async def test_get_updates_sends_the_offset_and_only_our_update_kinds() -> None:
    seen: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200, json={"ok": True, "result": [{"update_id": 3}, "junk"]}
        )

    async with _client(httpx.MockTransport(handle)) as client:
        api = TelegramApi(SecretStr("fake"), "9", client)
        assert await api.get_updates(12, 30) == [{"update_id": 3}]
        await api.get_updates(None, 30)
    assert seen[0]["offset"] == 12
    assert "offset" not in seen[1]
    assert seen[0]["allowed_updates"] == ["message", "callback_query"]


async def test_send_text_replies_with_buttons() -> None:
    seen: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 8}})

    async with _client(httpx.MockTransport(handle)) as client:
        api = TelegramApi(SecretStr("fake"), "9", client)
        sent = await api.send_text("hi", reply_to=4, buttons=[("Yes", "c|m|1|y")])
    assert sent == 8
    assert seen[0]["chat_id"] == "9"
    assert seen[0]["reply_parameters"] == {
        "message_id": 4,
        "allow_sending_without_reply": True,
    }
    assert seen[0]["reply_markup"] == {
        "inline_keyboard": [[{"text": "Yes", "callback_data": "c|m|1|y"}]]
    }


async def test_a_refusal_raises_without_the_token_in_the_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "description": "nope"})

    caplog.set_level(logging.DEBUG)
    async with _client(httpx.MockTransport(handle)) as client:
        api = TelegramApi(SecretStr("secret-token-value"), "9", client)
        with pytest.raises(RuntimeError) as raised:
            await api.send_text("hi")
    assert "secret-token-value" not in str(raised.value)
    assert "secret-token-value" not in caplog.text
