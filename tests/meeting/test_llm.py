from decimal import Decimal

import pytest
from pydantic import BaseModel

from meeting.costs import ModelPrice, PricingConfig, cost_usd, usd_to_aud
from meeting.fake_llm import FakeLlm
from meeting.llm import LlmRequest, Usage


class Verdict(BaseModel):
    view: str


def _request(role_id: str = "trader", symbol: str | None = "NVDA") -> LlmRequest:
    return LlmRequest(
        role_id=role_id,
        model="claude-haiku-5-5",
        system="be brief",
        messages=["context one", "context two"],
        symbol=symbol,
    )


async def test_fake_llm_follows_script_per_role() -> None:
    llm = FakeLlm({"trader": ["first", "second"], "manager": ["hello"]})
    assert (await llm.speak(_request()))[0] == "first"
    assert (await llm.speak(_request("manager")))[0] == "hello"
    assert (await llm.speak(_request()))[0] == "second"
    assert [call.role_id for call in llm.calls] == ["trader", "manager", "trader"]


async def test_fake_llm_default_speech_names_role_and_symbol() -> None:
    text, usage = await FakeLlm().speak(_request("news_analyst", "SPY"))
    assert "news_analyst" in text
    assert "SPY" in text
    assert usage.model == "claude-haiku-5-5"
    assert usage.input_tokens > 0
    assert usage.output_tokens > 0


async def test_fake_llm_structured_from_script() -> None:
    llm = FakeLlm({"trader": [Verdict(view="bullish")]})
    value, _ = await llm.structured(_request(), Verdict)
    assert value == Verdict(view="bullish")


async def test_fake_llm_structured_default_from_registry() -> None:
    llm = FakeLlm(defaults={Verdict: lambda request: Verdict(view=f"{request.symbol}")})
    value, _ = await llm.structured(_request(), Verdict)
    assert value == Verdict(view="NVDA")


async def test_fake_llm_structured_without_default_raises() -> None:
    with pytest.raises(LookupError):
        await FakeLlm().structured(_request(), Verdict)


async def test_fake_llm_raises_scripted_exception() -> None:
    llm = FakeLlm({"trader": [TimeoutError("slow model"), "recovered"]})
    with pytest.raises(TimeoutError):
        await llm.speak(_request())
    assert (await llm.speak(_request()))[0] == "recovered"


async def test_fake_llm_keeps_speech_and_structured_steps_apart() -> None:
    llm = FakeLlm({"trader": [Verdict(view="bearish"), "said first"]})
    assert (await llm.speak(_request()))[0] == "said first"
    value, _ = await llm.structured(_request(), Verdict)
    assert value == Verdict(view="bearish")
    with pytest.raises(LookupError):
        await llm.structured(_request(), Verdict)


PRICING = PricingConfig(
    models={
        "claude-sonnet-5-5": ModelPrice(
            input_per_mtok_usd=Decimal("2"),
            output_per_mtok_usd=Decimal("10"),
            cache_read_per_mtok_usd=Decimal("0.2"),
        )
    },
    usd_to_aud=Decimal("1.5"),
)


def test_cost_usd_uses_model_prices() -> None:
    usage = Usage(
        model="claude-sonnet-5-5",
        input_tokens=300_000,
        output_tokens=40_000,
        cache_read_tokens=100_000,
    )
    # 0.3 x 2 + 0.04 x 10 + 0.1 x 0.2
    assert cost_usd(usage, PRICING) == Decimal("1.02")


def test_unknown_model_cost_raises() -> None:
    usage = Usage(model="mystery", input_tokens=1, output_tokens=1, cache_read_tokens=0)
    with pytest.raises(KeyError):
        cost_usd(usage, PRICING)


def test_usd_to_aud_single_conversion() -> None:
    assert usd_to_aud(Decimal("2"), PRICING) == Decimal("3.0")


def test_pricing_example_config_loads() -> None:
    from pathlib import Path

    from core.settings import load_example_settings

    config_dir = Path(__file__).resolve().parents[2] / "config"
    pricing = load_example_settings(PricingConfig, "pricing", config_dir)
    assert "claude-sonnet-5-5" in pricing.models
    assert "claude-haiku-5-5" in pricing.models
