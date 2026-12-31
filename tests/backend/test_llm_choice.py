"""Which LLM the backend uses, and the startup note about missing keys."""

from pathlib import Path

import pytest
import yaml

from backend.__main__ import choose_llm, fallback_notes, missing_keys
from core.secrets import Secrets
from core.settings import load_example_settings
from meeting.config import RolesConfig
from meeting.costs import PricingConfig
from meeting.demo_llm import DemoLlm
from meeting.fake_llm import FakeLlm
from meeting.routing_llm import RoutingLlm

CONFIG = Path(__file__).resolve().parents[2] / "config"
PRICING = load_example_settings(PricingConfig, "pricing", CONFIG)
ROLES = load_example_settings(RolesConfig, "roles", CONFIG)


def test_real_and_anthropic_route_by_provider_without_any_key() -> None:
    assert isinstance(choose_llm("real", PRICING, Secrets()), RoutingLlm)
    assert isinstance(choose_llm("anthropic", PRICING, Secrets()), RoutingLlm)
    assert isinstance(choose_llm("fake", PRICING, Secrets()), FakeLlm)


def test_only_the_embedded_fake_broker_gets_the_buying_demo() -> None:
    demo = choose_llm("fake", PRICING, Secrets(), embedded_fake_broker=True)
    assert isinstance(demo, DemoLlm)
    assert not isinstance(choose_llm("fake", PRICING, Secrets()), DemoLlm)
    real = choose_llm("real", PRICING, Secrets(), embedded_fake_broker=True)
    assert isinstance(real, RoutingLlm)


def test_missing_keys_names_roles_and_env_vars() -> None:
    roles = ROLES.model_copy(
        update={
            "roles": tuple(
                r.model_copy(update={"model": "gpt-6-luna"}) if r.id == "trader" else r
                for r in ROLES.roles
            )
        }
    )
    secrets = Secrets.model_validate({"ANTHROPIC_API_KEY": "a"})
    assert missing_keys(roles, PRICING, secrets) == [
        "trader uses gpt-6-luna: set OPENAI_API_KEY in .env"
    ]
    assert missing_keys(ROLES, PRICING, secrets) == []


def test_example_pricing_lists_the_new_providers() -> None:
    raw = yaml.safe_load((CONFIG / "pricing.example.yaml").read_text("utf-8"))
    providers = {
        name: m.get("provider", "anthropic") for name, m in raw["models"].items()
    }
    assert providers["gpt-6.1-terra"] == "openai"
    assert providers["gpt-6-luna"] == "openai"
    assert providers["gemini-3.8-flash"] == "gemini"
    assert providers["gemini-3.5-flash-lite"] == "gemini"
    assert providers["deepseek-flash"] == "deepseek"
    assert providers["deepseek-v4-pro"] == "deepseek"
    assert providers["claude-haiku-5-5"] == "anthropic"


def test_keys_from_the_system_environment_are_flagged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from backend.__main__ import keys_from_environment

    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=mine\n", encoding="utf-8")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "machine-wide")
    assert keys_from_environment(env) == ["OPENAI_API_KEY"]


def test_fallback_notes_say_which_backups_have_a_key() -> None:
    secrets = Secrets.model_validate(
        {"ANTHROPIC_API_KEY": "a", "DEEPSEEK_API_KEY": "d", "OPENAI_API_KEY": ""}
    )
    notes = fallback_notes(["gpt-6-luna", "ghost", "deepseek-flash"], PRICING, secrets)
    assert notes == [
        "backup gpt-6-luna: set OPENAI_API_KEY in .env; skipped",
        "backup ghost has no price in pricing.yaml; skipped",
        "backup models in use, in order: deepseek-flash",
    ]
    assert fallback_notes([], PRICING, secrets) == []
