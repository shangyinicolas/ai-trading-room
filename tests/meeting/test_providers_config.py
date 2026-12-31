"""Which provider serves a model, the provider keys, and the shared refusal."""

import pytest
from pydantic import ValidationError

from core.secrets import Secrets
from meeting import anthropic_llm, llm
from meeting.costs import ModelPrice

PRICE = {
    "input_per_mtok_usd": "1",
    "output_per_mtok_usd": "5",
    "cache_read_per_mtok_usd": "0.1",
}


def test_a_price_without_provider_is_anthropic() -> None:
    assert ModelPrice.model_validate(PRICE).provider == "anthropic"


def test_provider_is_read_and_checked() -> None:
    assert (
        ModelPrice.model_validate(PRICE | {"provider": "openai"}).provider == "openai"
    )
    with pytest.raises(ValidationError):
        ModelPrice.model_validate(PRICE | {"provider": "acme"})


def test_provider_keys_load_from_their_env_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "o")
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "d")
    secrets = Secrets()
    assert secrets.openai_api_key is not None
    assert secrets.openai_api_key.get_secret_value() == "o"
    assert secrets.gemini_api_key is not None
    assert secrets.deepseek_api_key is not None


def test_one_refusal_error_for_every_provider() -> None:
    assert anthropic_llm.LlmRefusalError is llm.LlmRefusalError
