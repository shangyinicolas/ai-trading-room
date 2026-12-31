"""Secrets from the git-ignored .env file or the process environment."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Secrets(BaseSettings):
    """Keys the system needs; every one is optional until a feature uses it."""

    model_config = SettingsConfigDict(
        extra="ignore", frozen=True, env_ignore_empty=True
    )

    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias="ANTHROPIC_API_KEY"
    )
    openai_api_key: SecretStr | None = Field(
        default=None, validation_alias="OPENAI_API_KEY"
    )
    gemini_api_key: SecretStr | None = Field(
        default=None, validation_alias="GEMINI_API_KEY"
    )
    deepseek_api_key: SecretStr | None = Field(
        default=None, validation_alias="DEEPSEEK_API_KEY"
    )
    alpaca_key_id: SecretStr | None = Field(
        default=None, validation_alias="ALPACA_KEY_ID"
    )
    alpaca_secret: SecretStr | None = Field(
        default=None, validation_alias="ALPACA_SECRET"
    )
    """The news monitor's keys (a free paper account is enough)."""
    web_password: SecretStr | None = Field(
        default=None, validation_alias="AI_TRADER_WEB_PASSWORD"
    )
    session_secret: SecretStr | None = Field(
        default=None, validation_alias="AI_TRADER_SESSION_SECRET"
    )
    broker_trading_token: SecretStr | None = Field(
        default=None, validation_alias="BROKER_TRADING_TOKEN"
    )
    """Shared by the broker, backend and guard; the trading endpoint answers only
    callers that send it."""
    pushplus_token: SecretStr | None = Field(
        default=None, validation_alias="PUSHPLUS_TOKEN"
    )
    telegram_bot_token: SecretStr | None = Field(
        default=None, validation_alias="TELEGRAM_BOT_TOKEN"
    )
    telegram_chat_id: str | None = Field(
        default=None, validation_alias="TELEGRAM_CHAT_ID"
    )


def load_secrets(env_file: Path) -> Secrets:
    """Read ``env_file`` if it exists; environment variables override it."""
    return Secrets(_env_file=env_file if env_file.is_file() else None)  # type: ignore[call-arg]


MIN_TRADING_TOKEN_CHARS = 32


def trading_token(secrets: Secrets) -> str:
    """The broker trading endpoint's token; refuses to go on without a long one."""
    token = secrets.broker_trading_token
    value = "" if token is None else token.get_secret_value()
    if len(value) < MIN_TRADING_TOKEN_CHARS:
        raise ValueError(
            f"set BROKER_TRADING_TOKEN in .env ({MIN_TRADING_TOKEN_CHARS}+ random "
            "characters); the broker, backend and guard share it"
        )
    return value
