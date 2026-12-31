"""Rich messages through the channels: Telegram HTML with a plain fallback,
PushPlus plain text, and a formatting bug never costing the push."""

import json

import httpx
from pydantic import SecretStr

from notify.channels import PushPlusChannel, TelegramChannel
from notify.models import Notice, NoticeKind, RichMessage, Section
from notify.notifier import Notifier

MESSAGE = RichMessage(
    kind=NoticeKind.NEWS,
    emoji="📰",
    headline="AT&T <b>x</b>",
    subline="fed · now",
    sections=(Section(heading="Why", lines=("a < b",)),),
)


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler)


async def test_telegram_sends_html_with_parse_mode() -> None:
    seen: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    async with _client(httpx.MockTransport(handle)) as client:
        channel = TelegramChannel(SecretStr("fake-token"), "123456", client)
        await channel.send_html("T", "B", MESSAGE.html())
    assert len(seen) == 1
    assert seen[0]["parse_mode"] == "HTML"
    assert seen[0]["chat_id"] == "123456"
    assert seen[0]["text"] == MESSAGE.html()
    assert "&lt;b&gt;" in str(seen[0]["text"])


async def test_telegram_html_rejected_falls_back_to_plain_text() -> None:
    seen: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        if "parse_mode" in body:
            return httpx.Response(
                400, json={"ok": False, "description": "can't parse entities"}
            )
        return httpx.Response(200, json={"ok": True})

    async with _client(httpx.MockTransport(handle)) as client:
        channel = TelegramChannel(SecretStr("fake-token"), "123456", client)
        await channel.send_html(MESSAGE.title, MESSAGE.body(), MESSAGE.html())
    assert len(seen) == 2
    assert "parse_mode" not in seen[1]
    assert seen[1]["text"] == MESSAGE.plain()
    assert "AT&T <b>x</b>" in str(seen[1]["text"])


async def test_telegram_ok_false_with_status_200_also_falls_back() -> None:
    calls: list[bool] = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append("parse_mode" in body)
        return httpx.Response(
            200, json={"ok": "parse_mode" not in body, "description": "no"}
        )

    async with _client(httpx.MockTransport(handle)) as client:
        channel = TelegramChannel(SecretStr("fake-token"), "123456", client)
        await channel.send_html("T", "B", "<b>x</b>")
    assert calls == [True, False]


async def test_telegram_raises_when_both_attempts_fail() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"ok": False})

    async with _client(httpx.MockTransport(handle)) as client:
        channel = TelegramChannel(SecretStr("fake-token"), "123456", client)
        try:
            await channel.send_html("T", "B", "<b>x</b>")
        except httpx.HTTPStatusError:
            return
    raise AssertionError("expected the plain attempt's failure to surface")


async def test_pushplus_gets_plain_text_never_html() -> None:
    seen: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"code": 200, "msg": "ok"})

    async with _client(httpx.MockTransport(handle)) as client:
        channel = PushPlusChannel(SecretStr("fake-token"), client)
        assert await Notifier([channel]).send(MESSAGE)
    assert seen[0]["template"] == "txt"
    assert seen[0]["title"] == "📰 AT&T <b>x</b>"
    content = str(seen[0]["content"])
    assert content == MESSAGE.body()
    assert "<i>" not in content
    assert "fed · now" in content


class Plain:
    name = "plain"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[str, str]] = []

    async def send(self, title: str, body: str) -> None:
        if self.fail:
            raise ConnectionError("down")
        self.sent.append((title, body))


class WithHtml(Plain):
    name = "html"

    def __init__(self) -> None:
        super().__init__()
        self.html: list[str] = []

    async def send_html(self, title: str, body: str, html: str) -> None:
        self.html.append(html)


async def test_notifier_uses_html_only_on_a_channel_that_has_it() -> None:
    plain, rich = Plain(), WithHtml()
    assert await Notifier([plain]).send(MESSAGE)
    assert await Notifier([rich]).send(MESSAGE)
    assert plain.sent == [(MESSAGE.title, MESSAGE.body())]
    assert rich.html == [MESSAGE.html()]
    assert rich.sent == []


async def test_a_plain_notice_never_goes_as_html() -> None:
    rich = WithHtml()
    notice = Notice(kind=NoticeKind.HALT, title="Halt", detail="stop")
    assert await Notifier([rich]).send(notice)
    assert rich.html == []
    assert rich.sent == [("Halt", notice.text())]


async def test_failover_to_the_next_channel_still_works_for_rich_messages() -> None:
    first, second = Plain(fail=True), WithHtml()
    assert await Notifier([first, second]).send(MESSAGE)
    assert second.html == [MESSAGE.html()]


class Broken(RichMessage):
    def html(self) -> str:
        raise RuntimeError("formatting bug")


async def test_a_formatting_bug_still_sends_a_plain_fallback() -> None:
    plain = Plain()
    broken = Broken(kind=NoticeKind.NEWS, emoji="📰", headline="h")
    assert await Notifier([plain]).send(broken)
    assert plain.sent
    assert plain.sent[0][0] == "[news]"
