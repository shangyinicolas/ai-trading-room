"""Push channels: PushPlus to WeChat first, Telegram as the backup."""

import logging
from typing import Any, Protocol, runtime_checkable

import httpx
from pydantic import SecretStr

_PUSHPLUS_URL = "https://www.pushplus.plus/send"

# httpx logs every request URL at INFO, and a Telegram URL carries the bot
# token. Any process that can send pushes keeps those lines out of its log.
for _name in ("httpx", "httpx2"):
    logging.getLogger(_name).setLevel(logging.WARNING)
_TELEGRAM_URL = "https://api.telegram.org/bot{token}/sendMessage"


class Channel(Protocol):
    name: str

    async def send(self, title: str, body: str) -> int | None:
        """Deliver one message; raise if the service did not accept it. Returns
        the service's id for the message when it gives one."""
        ...


@runtime_checkable
class HtmlChannel(Protocol):
    """A channel that can also send formatted text, falling back to plain."""

    name: str

    async def send_html(self, title: str, body: str, html: str) -> int | None:
        """Deliver ``html``; if the service rejects the formatting, deliver the
        plain ``title`` and ``body`` instead. Raise only if both fail."""
        ...


logger = logging.getLogger(__name__)


def _json(response: httpx.Response) -> dict[str, Any]:
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError("unexpected response")
    return payload  # pyright: ignore[reportUnknownVariableType]


def message_id_of(payload: dict[str, Any]) -> int | None:
    """The id Telegram gave the message it just sent, if the reply has one."""
    result = payload.get("result")
    if isinstance(result, dict):
        found = result.get("message_id")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if isinstance(found, int):
            return found
    return None


class PushPlusChannel:
    name = "pushplus"

    def __init__(self, token: SecretStr, client: httpx.AsyncClient) -> None:
        self._token = token
        self._client = client

    async def send(self, title: str, body: str) -> int | None:
        response = await self._client.post(
            _PUSHPLUS_URL,
            json={
                "token": self._token.get_secret_value(),
                "title": title,
                "content": body,
                "template": "txt",
            },
        )
        payload = _json(response)
        if payload.get("code") != 200:
            raise RuntimeError(f"pushplus refused: {payload.get('msg')}")
        return None


class TelegramChannel:
    name = "telegram"

    def __init__(
        self, token: SecretStr, chat_id: str, client: httpx.AsyncClient
    ) -> None:
        self._token = token
        self._chat_id = chat_id
        self._client = client

    async def send(self, title: str, body: str) -> int | None:
        url = _TELEGRAM_URL.format(token=self._token.get_secret_value())
        response = await self._client.post(
            url, json={"chat_id": self._chat_id, "text": f"{title}\n{body}"}
        )
        payload = _json(response)
        if payload.get("ok") is not True:
            raise RuntimeError(f"telegram refused: {payload.get('description')}")
        return message_id_of(payload)

    async def send_html(self, title: str, body: str, html: str) -> int | None:
        url = _TELEGRAM_URL.format(token=self._token.get_secret_value())
        try:
            response = await self._client.post(
                url,
                json={
                    "chat_id": self._chat_id,
                    "text": html,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
            payload = _json(response)
            if payload.get("ok") is not True:
                raise RuntimeError(f"telegram refused: {payload.get('description')}")
            return message_id_of(payload)
        except Exception as error:
            # A formatted message that Telegram rejects must still arrive.
            logger.warning(
                "telegram rejected the formatted message (%s); sending plain text",
                type(error).__name__,
            )
            return await self.send(title, body)
