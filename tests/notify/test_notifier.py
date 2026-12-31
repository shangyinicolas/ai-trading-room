import json
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from core.secrets import Secrets
from notify.channels import PushPlusChannel, TelegramChannel
from notify.models import Notice, NoticeKind
from notify.notifier import Notifier, notifier_from_secrets

NOTICE = Notice(
    kind=NoticeKind.FILL,
    title="Filled",
    symbol="NVDA",
    side="sell",
    qty=Decimal(2),
    price_usd=Decimal("180.5"),
)


class Recording:
    def __init__(self, name: str, *, fail: bool = False) -> None:
        self.name = name
        self.fail = fail
        self.sent: list[tuple[str, str]] = []

    async def send(self, title: str, body: str) -> None:
        if self.fail:
            raise ConnectionError(f"{self.name} down")
        self.sent.append((title, body))


async def test_first_channel_success_stops() -> None:
    first, second = Recording("a"), Recording("b")
    assert await Notifier([first, second]).send(NOTICE)
    assert len(first.sent) == 1
    assert second.sent == []


async def test_falls_back_to_telegram() -> None:
    first, second = Recording("pushplus", fail=True), Recording("telegram")
    assert await Notifier([first, second]).send(NOTICE)
    assert second.sent[0][0] == "Filled"


async def test_all_failing_returns_false_without_raising() -> None:
    notifier = Notifier([Recording("a", fail=True), Recording("b", fail=True)])
    assert await notifier.send(NOTICE) is False


async def test_no_channels_logs_only(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    assert await Notifier([]).send(NOTICE) is False
    assert "Filled" in caplog.text


def test_notice_text_has_no_account_fields() -> None:
    text = NOTICE.text()
    assert "NVDA" in text
    assert "sell 2" in text
    assert "180.5" in text
    with pytest.raises(ValidationError):
        Notice.model_validate({"kind": "fill", "title": "x", "equity_usd": "1"})


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler)


async def test_pushplus_request_shape() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"code": 200, "msg": "ok"})

    async with _client(httpx.MockTransport(handle)) as client:
        await PushPlusChannel(SecretStr("tok"), client).send("T", "B")
    body = json.loads(seen[0].content)
    assert seen[0].url.host == "www.pushplus.plus"
    assert body == {"token": "tok", "title": "T", "content": "B", "template": "txt"}


async def test_pushplus_error_code_raises() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 903, "msg": "bad token"})

    async with _client(httpx.MockTransport(handle)) as client:
        with pytest.raises(RuntimeError, match="bad token"):
            await PushPlusChannel(SecretStr("tok"), client).send("T", "B")


async def test_telegram_request_shape() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    async with _client(httpx.MockTransport(handle)) as client:
        await TelegramChannel(SecretStr("123:abc"), "42", client).send("T", "B")
    assert seen[0].url.path == "/bot123:abc/sendMessage"
    assert json.loads(seen[0].content) == {"chat_id": "42", "text": "T\nB"}


async def test_notifier_from_secrets_orders_channels() -> None:
    secrets = Secrets.model_validate(
        {"PUSHPLUS_TOKEN": "p", "TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "c"}
    )
    async with httpx.AsyncClient() as client:
        notifier = notifier_from_secrets(secrets, client)
        empty = notifier_from_secrets(Secrets(), client)
    assert notifier.channel_names == ("pushplus", "telegram")
    assert empty.channel_names == ()
