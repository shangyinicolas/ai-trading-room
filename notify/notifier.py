"""Sends a notice through the first channel that accepts it; never raises."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

import httpx

from core.secrets import Secrets
from notify.channels import Channel, HtmlChannel, PushPlusChannel, TelegramChannel
from notify.models import Notice, RichMessage

logger = logging.getLogger(__name__)


def _compose(message: Notice | RichMessage) -> tuple[str, str, str | None]:
    """The title, the plain body and the Telegram HTML (None for a Notice)."""
    if not isinstance(message, RichMessage):
        return message.title, message.text(), None
    try:
        return message.title, message.body(), message.html()
    except Exception:
        logger.exception("formatting a %s message failed", message.kind)
        return f"[{message.kind}]", "Formatting failed; open the web page.", None


@dataclass(frozen=True)
class Delivery:
    accepted: bool
    message_id: int | None = None
    """The Telegram message id, when Telegram carried it."""


class Notifier:
    def __init__(self, channels: Sequence[Channel]) -> None:
        self._channels = tuple(channels)

    @property
    def channel_names(self) -> tuple[str, ...]:
        return tuple(channel.name for channel in self._channels)

    async def send(self, notice: Notice | RichMessage) -> bool:
        """True once a channel accepted it; False (logged) if none did. A message
        that cannot be formatted goes out as a bare line instead."""
        return (await self.deliver(notice)).accepted

    async def deliver(self, notice: Notice | RichMessage) -> Delivery:
        """Like ``send``, and says which Telegram message carried it."""
        title, body, html = _compose(notice)
        logger.info("notice: %s %s", title, body.replace(chr(10), " | "))
        for channel in self._channels:
            try:
                if html is not None and isinstance(channel, HtmlChannel):
                    sent = await channel.send_html(title, body, html)
                else:
                    sent = await channel.send(title, body)
            except Exception as error:
                # The error text never contains the token: channels put it in
                # the request body or path, and httpx errors name only the host.
                logger.warning("%s failed: %s", channel.name, type(error).__name__)
                continue
            return Delivery(True, sent if channel.name == "telegram" else None)
        if self._channels:
            logger.error("no channel delivered: %s", title)
        return Delivery(False)


def notifier_from_secrets(secrets: Secrets, client: httpx.AsyncClient) -> Notifier:
    """PushPlus first and Telegram second, each only if its secrets are set."""
    channels: list[Channel] = []
    if secrets.pushplus_token is not None:
        channels.append(PushPlusChannel(secrets.pushplus_token, client))
    if secrets.telegram_bot_token is not None and secrets.telegram_chat_id:
        channels.append(
            TelegramChannel(
                secrets.telegram_bot_token, secrets.telegram_chat_id, client
            )
        )
    return Notifier(channels)
