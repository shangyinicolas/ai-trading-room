from decimal import Decimal
from types import SimpleNamespace

from meeting.anthropic_llm import AnthropicLlm
from meeting.costs import ModelPrice, PricingConfig, cost_usd
from meeting.llm import Usage


def _pricing(write: str | None = None) -> PricingConfig:
    price = ModelPrice(
        input_per_mtok_usd=Decimal("3"),
        output_per_mtok_usd=Decimal("15"),
        cache_read_per_mtok_usd=Decimal("0.3"),
        cache_write_per_mtok_usd=None if write is None else Decimal(write),
    )
    return PricingConfig(models={"m": price}, usd_to_aud=Decimal("1.5"))


def _writes(tokens: int) -> Usage:
    return Usage(
        model="m",
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=tokens,
    )


def test_cache_writes_cost_one_and_a_quarter_input_by_default() -> None:
    assert cost_usd(_writes(1_000_000), _pricing()) == Decimal("3.75")


def test_explicit_cache_write_price_wins() -> None:
    assert cost_usd(_writes(1_000_000), _pricing("4")) == Decimal("4")


def test_usage_without_writes_defaults_to_zero() -> None:
    usage = Usage(model="m", input_tokens=1, output_tokens=0, cache_read_tokens=0)
    assert usage.cache_write_tokens == 0


def test_anthropic_usage_reports_cache_creation_as_writes_not_input() -> None:
    response = SimpleNamespace(
        usage=SimpleNamespace(
            input_tokens=100,
            cache_creation_input_tokens=900,
            cache_read_input_tokens=50,
            output_tokens=10,
        )
    )
    usage = AnthropicLlm._usage(response, "m")  # pyright: ignore[reportPrivateUsage]
    assert usage.input_tokens == 100
    assert usage.cache_write_tokens == 900
    assert usage.cache_read_tokens == 50
