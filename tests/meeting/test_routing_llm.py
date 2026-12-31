"""Each request goes to the provider of its model; a missing key only matters
for the provider that needs it."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import cast

import pytest
from pydantic import SecretStr

from core.secrets import Secrets
from meeting.costs import ModelPrice, PricingConfig, Provider
from meeting.events import EventType
from meeting.fake_llm import FakeLlm
from meeting.llm import LlmClient, LlmRequest
from meeting.routing_llm import ClientFactory, MissingKeyError, RoutingLlm
from tests.meeting.harness import fake_llm, meeting_harness


def _price(provider: str | None = None) -> ModelPrice:
    values = {
        "input_per_mtok_usd": Decimal(1),
        "output_per_mtok_usd": Decimal(1),
        "cache_read_per_mtok_usd": Decimal(0),
    }
    if provider is not None:
        values["provider"] = provider  # type: ignore[assignment]
    return ModelPrice.model_validate(values)


PRICING = PricingConfig(
    models={
        "claude-haiku-5-5": _price(),
        "gpt-x": _price("openai"),
        "gemini-x": _price("gemini"),
        "deepseek-x": _price("deepseek"),
    },
    usd_to_aud=Decimal("1.5"),
)


def _secrets(**keys: str) -> Secrets:
    return Secrets.model_validate(keys)


def _request(model: str) -> LlmRequest:
    return LlmRequest(role_id="trader", model=model, system="s", messages=["m"])


class _Factories:
    def __init__(self) -> None:
        self.made: list[tuple[str, str]] = []

    def factory(self, provider: Provider) -> ClientFactory:
        def make(key: SecretStr) -> LlmClient:
            self.made.append((provider, key.get_secret_value()))
            return FakeLlm({"trader": [f"from {provider}"] * 3})

        return make

    def all(self) -> dict[Provider, ClientFactory]:
        providers: tuple[Provider, ...] = ("anthropic", "openai", "gemini", "deepseek")
        return {p: self.factory(p) for p in providers}


async def test_each_model_goes_to_its_provider() -> None:
    factories = _Factories()
    llm = RoutingLlm(
        PRICING,
        _secrets(
            ANTHROPIC_API_KEY="a",
            OPENAI_API_KEY="o",
            GEMINI_API_KEY="g",
            DEEPSEEK_API_KEY="d",
        ),
        factories.all(),
    )
    assert (await llm.speak(_request("gpt-x")))[0] == "from openai"
    assert (await llm.speak(_request("gemini-x")))[0] == "from gemini"
    assert (await llm.speak(_request("deepseek-x")))[0] == "from deepseek"
    assert (await llm.speak(_request("claude-haiku-5-5")))[0] == "from anthropic"
    assert (await llm.speak(_request("gpt-x")))[0] == "from openai"
    assert factories.made == [
        ("openai", "o"),
        ("gemini", "g"),
        ("deepseek", "d"),
        ("anthropic", "a"),
    ]


async def test_a_missing_key_only_fails_its_provider() -> None:
    llm = RoutingLlm(PRICING, _secrets(ANTHROPIC_API_KEY="a"), _Factories().all())
    assert (await llm.speak(_request("claude-haiku-5-5")))[0] == "from anthropic"
    with pytest.raises(MissingKeyError, match="OPENAI_API_KEY"):
        await llm.speak(_request("gpt-x"))


async def test_a_model_without_a_price_is_refused() -> None:
    llm = RoutingLlm(PRICING, _secrets(), _Factories().all())
    with pytest.raises(KeyError):
        await llm.speak(_request("unknown-model"))


def test_default_clients_need_no_key_to_build() -> None:
    RoutingLlm(PRICING, _secrets())


async def test_meeting_role_without_its_key_is_absent(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        roles = h.roles.model_copy(
            update={
                "roles": tuple(
                    r.model_copy(update={"model": "gpt-x"})
                    if r.id == "news_analyst"
                    else r
                    for r in h.roles.roles
                )
            }
        )
        script = fake_llm()

        def anthropic(_: SecretStr) -> LlmClient:
            return script

        llm = RoutingLlm(
            PRICING.model_copy(
                update={"models": {**h.pricing.models, **PRICING.models}}
            ),
            _secrets(ANTHROPIC_API_KEY="a"),
            {"anthropic": anthropic},
        )
        ctx = replace(h.context("m-1", "premarket", script), llm=llm, roles=roles)
        events = await h.run(ctx, ["NVDA"])
    absences = [e for e in events if e.type is EventType.ABSENCE]
    assert [e.sender for e in absences] == ["news_analyst"]
    assert "OPENAI_API_KEY" in str(absences[0].content)
    speakers = {e.sender for e in events if e.type is EventType.SPEECH}
    assert "technical_analyst" in speakers
    assert cast(FakeLlm, script).calls


def test_default_openai_client_ignores_machine_wide_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from meeting.openai_llm import OpenAiCompatibleLlm
    from meeting.routing_llm import DEFAULT_FACTORIES

    monkeypatch.setenv("OPENAI_ORG_ID", "company-org")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "company-project")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://proxy.example")
    cases: tuple[tuple[Provider, str], ...] = (
        ("openai", "api.openai.com"),
        ("gemini", "generativelanguage.googleapis.com"),
        ("deepseek", "api.deepseek.com"),
    )
    for provider, host in cases:
        llm = DEFAULT_FACTORIES[provider](SecretStr("k"))
        assert isinstance(llm, OpenAiCompatibleLlm)
        client = llm._client  # pyright: ignore[reportPrivateUsage]
        assert client.organization is None
        assert client.project is None
        assert host in str(client.base_url)


def test_a_partial_factory_map_keeps_the_default_clients() -> None:
    from meeting.openai_llm import OpenAiCompatibleLlm

    made: list[str] = []

    def fake_openai(_: SecretStr) -> LlmClient:
        made.append("openai")
        return FakeLlm({})

    llm = RoutingLlm(
        PRICING,
        _secrets(OPENAI_API_KEY="o", GEMINI_API_KEY="g"),
        {"openai": fake_openai},
    )
    llm._client("gpt-x")  # pyright: ignore[reportPrivateUsage]
    gemini = llm._client("gemini-x")  # pyright: ignore[reportPrivateUsage]
    assert made == ["openai"]
    assert isinstance(gemini, OpenAiCompatibleLlm)


async def test_each_provider_gets_the_max_output_field_it_documents() -> None:
    from types import SimpleNamespace

    from meeting.llm import MAX_OUTPUT_TOKENS
    from meeting.openai_llm import OpenAiCompatibleLlm
    from meeting.routing_llm import DEFAULT_FACTORIES

    expected: tuple[tuple[Provider, str], ...] = (
        ("openai", "max_completion_tokens"),
        ("gemini", "max_tokens"),
        ("deepseek", "max_tokens"),
    )
    sent: dict[str, object] = {}
    for provider, field_name in expected:
        llm = DEFAULT_FACTORIES[provider](SecretStr("k"))
        assert isinstance(llm, OpenAiCompatibleLlm)
        sent.clear()

        async def create(**kwargs: object) -> SimpleNamespace:
            sent.update(kwargs)
            message = SimpleNamespace(content="hi", tool_calls=None, refusal=None)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=message, finish_reason="stop")],
                usage=None,
            )

        fake = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        llm._client = fake  # pyright: ignore[reportPrivateUsage]
        await llm.speak(_request("x"))
        assert sent[field_name] == MAX_OUTPUT_TOKENS, provider
        other = {"max_tokens", "max_completion_tokens"} - {field_name}
        assert not other & set(sent), provider


async def test_routing_llm_refuses_a_paused_provider_without_calling_it() -> None:
    from datetime import UTC, datetime

    import anthropic
    import httpx2

    from core.clock import FixedClock
    from meeting.breaker import ProviderBreakers, ProviderPaused
    from meeting.config import ProviderBreakerConfig

    request = httpx2.Request("POST", "https://api.example.test")
    attempts: list[str] = []

    class Down:
        async def speak(self, request_: LlmRequest) -> tuple[str, object]:
            attempts.append(request_.model)
            raise anthropic.APIConnectionError(request=request)

    breakers = ProviderBreakers(
        ProviderBreakerConfig(), FixedClock(datetime(2026, 11, 30, tzinfo=UTC))
    )
    llm = RoutingLlm(
        PRICING,
        _secrets(ANTHROPIC_API_KEY="a", OPENAI_API_KEY="o"),
        {**_Factories().all(), "anthropic": lambda _key: cast(LlmClient, Down())},
        breakers=breakers,
    )
    for _ in range(3):
        with pytest.raises(anthropic.APIConnectionError):
            await llm.speak(_request("claude-haiku-5-5"))
    with pytest.raises(ProviderPaused):
        await llm.speak(_request("claude-haiku-5-5"))
    assert len(attempts) == 3
    assert (await llm.speak(_request("gpt-x")))[0] == "from openai"
