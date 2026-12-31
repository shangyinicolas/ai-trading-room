"""The two Telegram calls the reply listener needs, beyond sending a push.

The bot token is in every URL, so nothing here logs a URL or an httpx error's
text; callers log only the exception type.
"""

from typing import Any, Protocol

import httpx
from pydantic import SecretStr

from notify.channels import message_id_of

_BASE = "https://api.telegram.org/bot{token}/{method}"


class TelegramClient(Protocol):
    """What the listener uses; tests stand in for it."""

    async def get_updates(
        self, offset: int | None, timeout_s: int
    ) -> list[dict[str, Any]]: ...

    async def send_text(
        self,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: list[tuple[str, str]] | None = None,
    ) -> int | None: ...

    async def answer_callback(self, callback_id: str, text: str) -> None: ...


class TelegramApi:
    """Long polling and replies for one bot and one chat."""

    def __init__(
        self, token: SecretStr, chat_id: str, client: httpx.AsyncClient
    ) -> None:
        self._token = token
        self._chat_id = chat_id
        self._client = client

    async def _call(
        self, method: str, payload: dict[str, Any], timeout_s: float | None = None
    ) -> dict[str, Any]:
        url = _BASE.format(token=self._token.get_secret_value(), method=method)
        response = await self._client.post(url, json=payload, timeout=timeout_s)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or body.get("ok") is not True:
            raise RuntimeError("telegram refused")
        return body  # pyright: ignore[reportUnknownVariableType]

    async def get_updates(
        self, offset: int | None, timeout_s: int
    ) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "timeout": timeout_s,
            "allowed_updates": ["message", "callback_query"],
        }
        if offset is not None:
            payload["offset"] = offset
        # The request has to outlast the long poll.
        body = await self._call("getUpdates", payload, timeout_s + 10)
        result = body.get("result")
        if not isinstance(result, list):
            return []
        return [u for u in result if isinstance(u, dict)]  # pyright: ignore[reportUnknownVariableType]

    async def send_text(
        self,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: list[tuple[str, str]] | None = None,
    ) -> int | None:
        payload: dict[str, Any] = {
            "chat_id": self._chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if reply_to is not None:
            payload["reply_parameters"] = {
                "message_id": reply_to,
                "allow_sending_without_reply": True,
            }
        if buttons:
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": label, "callback_data": data} for label, data in buttons]
                ]
            }
        return message_id_of(await self._call("sendMessage", payload))

    async def answer_callback(self, callback_id: str, text: str) -> None:
        await self._call(
            "answerCallbackQuery", {"callback_query_id": callback_id, "text": text}
        )
