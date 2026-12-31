"""Settings for push notifications (config/local/notify.yaml, optional)."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class TelegramInbound(BaseModel):
    """Messages you send the bot from your phone (Telegram reply design 6-8)."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    enabled: bool = False
    """Read your replies on Telegram and pass them to the meeting. Off by
    default; only your own chat is ever listened to."""
    window_hours: Annotated[int, Field(ge=1, le=72)] = 12
    """A message that is not a reply to a push goes to the newest meeting that
    is running or ended within this many hours."""
    reply_timeout_s: Annotated[int, Field(ge=10, le=600)] = 120
    """How long to wait for a role's answer before saying it is still working."""
    max_per_hour: Annotated[int, Field(ge=1, le=200)] = 20
    """Most messages taken from you per hour; the rest get a fixed refusal."""
    poll_timeout_s: Annotated[int, Field(ge=5, le=50)] = 30
    """Seconds one Telegram long poll waits for news."""


class TelegramSettings(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    role_line_chars: Annotated[int, Field(ge=20, le=200)] = 140
    """Longest summary of a role's last words in the finished-meeting push."""
    inbound: TelegramInbound = TelegramInbound()
    """Your replies from the phone."""


class NotifySettings(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    telegram: TelegramSettings = TelegramSettings()
    """How the Telegram push is written, and replying to it from your phone."""


class NotifyPrefs:
    """The live push settings; a save on the settings page changes it in place,
    so messages built afterwards use them with no restart."""

    def __init__(self, telegram: TelegramSettings | None = None) -> None:
        self.telegram: TelegramSettings = telegram or TelegramSettings()

    def update(self, settings: NotifySettings) -> None:
        self.telegram = settings.telegram
