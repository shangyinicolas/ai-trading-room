from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, SecretStr

from meeting.anthropic_llm import AnthropicLlm, LlmRefusalError
from meeting.demo import run_demo
from meeting.llm import LlmRequest


class Verdict(BaseModel):
    view: str


def _usage(**overrides: int) -> SimpleNamespace:
    values = {
        "input_tokens": 100,
        "output_tokens": 20,
        "cache_read_input_tokens": 300,
        "cache_creation_input_tokens": 50,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@dataclass
class _FakeMessages:
    stop_reason: str = "end_turn"
    calls: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text="Momentum is strong."),
            ],
            usage=_usage(),
        )

    async def parse(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            parsed_output=Verdict(view="bullish"),
            usage=_usage(),
        )


def _client(stop_reason: str = "end_turn") -> tuple[Any, _FakeMessages]:
    messages = _FakeMessages(stop_reason=stop_reason)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def _request(model: str) -> LlmRequest:
    return LlmRequest(
        role_id="trader",
        model=model,
        system="You are the trader.",
        messages=["Account facts.", "Decide."],
        symbol="NVDA",
    )


def test_anthropic_llm_requires_key() -> None:
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        AnthropicLlm(api_key=None)


async def test_speak_caches_system_prompt_and_maps_usage() -> None:
    client, messages = _client()
    llm = AnthropicLlm(api_key=SecretStr("test"), client=client)
    text, usage = await llm.speak(_request("claude-haiku-5-5"))
    (call,) = messages.calls
    assert text == "Momentum is strong."
    assert call["model"] == "claude-haiku-5-5"
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert call["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Account facts."},
                {"type": "text", "text": "Decide."},
            ],
        }
    ]
    assert "fallbacks" not in call
    # Cache writes are reported apart from input; they cost 1.25x input.
    assert (
        usage.input_tokens,
        usage.output_tokens,
        usage.cache_read_tokens,
        usage.cache_write_tokens,
    ) == (100, 20, 300, 50)


async def test_sonnet_requests_enable_refusal_fallback() -> None:
    client, messages = _client()
    llm = AnthropicLlm(api_key=SecretStr("test"), client=client)
    await llm.speak(_request("claude-sonnet-5-5"))
    (call,) = messages.calls
    assert call["fallbacks"] == "default"
    assert call["betas"] == ["server-side-fallback-2026-07-01"]


async def test_structured_uses_parse_with_schema() -> None:
    client, messages = _client()
    llm = AnthropicLlm(api_key=SecretStr("test"), client=client)
    value, _ = await llm.structured(_request("claude-sonnet-5-5"), Verdict)
    assert value == Verdict(view="bullish")
    assert messages.calls[0]["output_format"] is Verdict


async def test_refusal_raises() -> None:
    client, _ = _client(stop_reason="refusal")
    llm = AnthropicLlm(api_key=SecretStr("test"), client=client)
    with pytest.raises(LlmRefusalError):
        await llm.speak(_request("claude-haiku-5-5"))


async def test_demo_fake_meeting_prints_events_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = await run_demo(
        ["--llm", "fake", "--kind", "premarket", "NVDA", "SPY"], data_dir=tmp_path
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "manager" in out
    assert "portfolio_manager" in out
    assert "meeting finished" in out


async def test_demo_rejects_unknown_kind(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        await run_demo(["--kind", "weekly", "NVDA"], data_dir=tmp_path)


async def test_demo_with_data_flag_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = await run_demo(["--with-data", "--kind", "lite", "NVDA"], data_dir=tmp_path)
    assert code == 0
    assert "meeting finished" in capsys.readouterr().out


def test_demo_estimate_uses_each_roles_model_price() -> None:
    from decimal import Decimal

    from core.settings import load_example_settings
    from meeting.config import RolesConfig
    from meeting.costs import ModelPrice, PricingConfig
    from meeting.demo import CONFIG_DIR, _estimate_usd  # pyright: ignore[reportPrivateUsage]

    roles = load_example_settings(RolesConfig, "roles", CONFIG_DIR)
    cheap = ModelPrice(
        provider="deepseek",
        input_per_mtok_usd=Decimal("0.1"),
        output_per_mtok_usd=Decimal("0.1"),
        cache_read_per_mtok_usd=Decimal(0),
    )
    dear = cheap.model_copy(
        update={"input_per_mtok_usd": Decimal(10), "output_per_mtok_usd": Decimal(10)}
    )
    all_cheap = roles.model_copy(
        update={
            "roles": tuple(
                r.model_copy(update={"model": "cheap"}) if r.model else r
                for r in roles.roles
            )
        }
    )
    pricing = PricingConfig(
        models={"cheap": cheap, "dear": dear}, usd_to_aud=Decimal("1.5")
    )
    # 340k tokens per symbol at 0.1 USD per million, for two symbols.
    assert _estimate_usd(2, pricing, all_cheap) == Decimal("0.068")


async def test_demo_real_mode_asks_before_spending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda _: "no")
    code = await run_demo(["--llm", "real", "NVDA"], data_dir=tmp_path)
    assert code == 1
    assert "Cancelled" in capsys.readouterr().out


def test_demo_estimate_names_a_model_without_a_price() -> None:
    from decimal import Decimal

    import pytest

    from core.settings import load_example_settings
    from meeting.config import RolesConfig
    from meeting.costs import PricingConfig
    from meeting.demo import CONFIG_DIR, _estimate_usd  # pyright: ignore[reportPrivateUsage]

    roles = load_example_settings(RolesConfig, "roles", CONFIG_DIR)
    pricing = PricingConfig(models={}, usd_to_aud=Decimal("1.5"))
    with pytest.raises(ValueError, match=r"no price for model claude-.*pricing\.yaml"):
        _estimate_usd(1, pricing, roles)


def test_demo_estimate_adds_the_managers_checkpoints() -> None:
    from decimal import Decimal

    from core.settings import load_example_settings
    from meeting.config import RolesConfig
    from meeting.costs import ModelPrice, PricingConfig
    from meeting.demo import CONFIG_DIR, _estimate_usd  # pyright: ignore[reportPrivateUsage]

    roles = load_example_settings(RolesConfig, "roles", CONFIG_DIR)
    free = ModelPrice(
        provider="deepseek",
        input_per_mtok_usd=Decimal(0),
        output_per_mtok_usd=Decimal(0),
        cache_read_per_mtok_usd=Decimal(0),
    )
    one = free.model_copy(
        update={"input_per_mtok_usd": Decimal(1), "output_per_mtok_usd": Decimal(1)}
    )
    all_free = roles.model_copy(
        update={
            "roles": tuple(
                r.model_copy(update={"model": "free"}) if r.model else r
                for r in roles.roles
            )
        }
    )
    pricing = PricingConfig(
        models={"free": free, "one": one}, usd_to_aud=Decimal("1.5")
    )
    # 3 checkpoints of 4,300 tokens at 1 USD per million, for two symbols.
    assert _estimate_usd(2, pricing, all_free, checkpoint_model="one") == Decimal(
        "0.0258"
    )


def test_demo_checkpoint_model_is_dispatch_model_else_the_chair() -> None:
    from core.settings import load_example_settings
    from meeting.config import AttendanceConfig, MeetingConfig, RolesConfig
    from meeting.demo import CONFIG_DIR, _checkpoint_model  # pyright: ignore[reportPrivateUsage]

    roles = load_example_settings(RolesConfig, "roles", CONFIG_DIR)
    meetings = load_example_settings(MeetingConfig, "meeting", CONFIG_DIR)
    chair = roles.get("manager").model
    assert _checkpoint_model(meetings, roles, "premarket") == chair
    cheap = meetings.model_copy(
        update={"attendance": AttendanceConfig(dispatch_model="claude-haiku-5-5")}
    )
    assert _checkpoint_model(cheap, roles, "premarket") == "claude-haiku-5-5"
