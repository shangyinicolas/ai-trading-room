"""LLM cost accounting (meeting-room design 6A)."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from core.settings import PositiveDecimal, StrictDecimal
from meeting.llm import Usage

_MILLION = Decimal(1_000_000)
_CACHE_WRITE_FACTOR = Decimal("1.25")

Price = Annotated[StrictDecimal, Field(ge=0, le=100000)]
"""USD per million tokens; zero would hide a model's spend, so it is a loosening."""

type Provider = Literal["anthropic", "openai", "gemini", "deepseek"]


class ModelPrice(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    input_per_mtok_usd: Price
    """USD per million input tokens."""
    output_per_mtok_usd: Price
    """USD per million output tokens."""
    cache_read_per_mtok_usd: Price
    """USD per million prompt tokens read from the cache."""
    cache_write_per_mtok_usd: Price | None = None
    """Price of writing the prompt cache; unset means 1.25x the input price."""
    provider: Provider = "anthropic"
    """Who serves this model; the key comes from that provider's .env entry."""

    def cache_write_price(self) -> Decimal:
        if self.cache_write_per_mtok_usd is not None:
            return self.cache_write_per_mtok_usd
        return self.input_per_mtok_usd * _CACHE_WRITE_FACTOR


class PricingConfig(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    models: dict[str, ModelPrice]
    """Price per model name; a model without a price cannot be used."""
    usd_to_aud: Annotated[PositiveDecimal, Field(le=100)]
    """The one USD to AUD rate used to show costs in AUD."""


def cost_usd(usage: Usage, pricing: PricingConfig) -> Decimal:
    """USD cost of one call; KeyError for a model with no price."""
    price = pricing.models[usage.model]
    return (
        Decimal(usage.input_tokens) * price.input_per_mtok_usd
        + Decimal(usage.output_tokens) * price.output_per_mtok_usd
        + Decimal(usage.cache_read_tokens) * price.cache_read_per_mtok_usd
        + Decimal(usage.cache_write_tokens) * price.cache_write_price()
    ) / _MILLION


def usd_to_aud(amount_usd: Decimal, pricing: PricingConfig) -> Decimal:
    """The one USD to AUD conversion."""
    return amount_usd * pricing.usd_to_aud
