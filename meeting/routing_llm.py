"""Send each request to the provider of its model (pricing.yaml ``provider``).

A provider's client is made the first time a role needs it, with the user's own
key from .env. A missing key fails only the calls to that provider,
so the role is absent and every other role still speaks.
"""

import contextlib
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING

from openai import AsyncOpenAI
from pydantic import BaseModel, SecretStr

from core.secrets import Secrets
from meeting.anthropic_llm import SDK_MAX_RETRIES, SDK_TIMEOUT_S, AnthropicLlm
from meeting.breaker import ProviderBreakers
from meeting.costs import PricingConfig, Provider
from meeting.llm import MAX_TOOL_ROUNDS, LlmClient, LlmRequest, Usage
from meeting.openai_llm import OpenAiCompatibleLlm

if TYPE_CHECKING:
    from meeting.toolbox import RoleTools, ToolOutcome

PROVIDER_KEYS: dict[Provider, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}

BASE_URLS: dict[Provider, str | None] = {
    "anthropic": None,
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "deepseek": "https://api.deepseek.com",
}
"""From each provider's official OpenAI-compatibility docs (read 2026-11-29)."""

MAX_TOKENS_FIELDS: dict[Provider, str] = {
    "anthropic": "max_tokens",
    "openai": "max_completion_tokens",
    "gemini": "max_tokens",
    "deepseek": "max_tokens",
}
"""The output-limit parameter each provider's API reference documents (DeepSeek
lists only ``max_tokens``; OpenAI deprecates it for ``max_completion_tokens``)."""

type ClientFactory = Callable[[SecretStr], LlmClient]


class MissingKeyError(Exception):
    """A role needs a provider whose key is not in .env."""


def _tag_provider(error: Exception, provider: str) -> None:
    """Note which provider a failing call went to, for the recovery report.

    Only the name is attached (never a key); an error that refuses new
    attributes is left as it is."""
    with contextlib.suppress(AttributeError):
        error.provider = provider  # pyright: ignore[reportAttributeAccessIssue]


def _openai_factory(provider: Provider) -> ClientFactory:
    def make(key: SecretStr) -> LlmClient:
        client = AsyncOpenAI(
            api_key=key.get_secret_value(),
            base_url=BASE_URLS[provider],
            timeout=SDK_TIMEOUT_S,
            max_retries=SDK_MAX_RETRIES,
        )
        # The SDK reads OPENAI_ORG_ID / OPENAI_PROJECT_ID from the machine; a
        # work setup could send a company org or project, so neither is sent.
        client.organization = None
        client.project = None
        return OpenAiCompatibleLlm(client, MAX_TOKENS_FIELDS[provider])

    return make


DEFAULT_FACTORIES: dict[Provider, ClientFactory] = {
    "anthropic": AnthropicLlm,
    "openai": _openai_factory("openai"),
    "gemini": _openai_factory("gemini"),
    "deepseek": _openai_factory("deepseek"),
}


def provider_key(secrets: Secrets, provider: Provider) -> SecretStr | None:
    """The user's key for ``provider`` from .env, if set."""
    return {
        "anthropic": secrets.anthropic_api_key,
        "openai": secrets.openai_api_key,
        "gemini": secrets.gemini_api_key,
        "deepseek": secrets.deepseek_api_key,
    }[provider]


class RoutingLlm:
    def __init__(
        self,
        pricing: PricingConfig,
        secrets: Secrets,
        factories: Mapping[Provider, ClientFactory] | None = None,
        breakers: ProviderBreakers | None = None,
    ) -> None:
        self._pricing = pricing
        self._breakers = breakers
        self._secrets = secrets
        self._factories = {**DEFAULT_FACTORIES, **(factories or {})}
        self._clients: dict[Provider, LlmClient] = {}

    def update_pricing(self, pricing: PricingConfig) -> None:
        """New prices (and providers) for the calls that follow."""
        self._pricing = pricing

    def _client(self, model: str) -> LlmClient:
        provider = self._pricing.models[model].provider  # KeyError: no price
        client = self._clients.get(provider)
        if client is None:
            key = provider_key(self._secrets, provider)
            if key is None:
                missing = MissingKeyError(
                    f"{model} is a {provider} model: set {PROVIDER_KEYS[provider]} "
                    "in .env"
                )
                _tag_provider(missing, provider)
                raise missing
            client = self._factories[provider](key)
            self._clients[provider] = client
        return client

    async def _guarded[T](
        self, model: str, work: Callable[[LlmClient], Awaitable[T]]
    ) -> T:
        client = self._client(model)
        provider = self._pricing.models[model].provider
        try:
            if self._breakers is None:
                return await work(client)
            return await self._breakers.call(provider, lambda: work(client))
        except Exception as error:
            _tag_provider(error, provider)
            raise

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        return await self._guarded(request.model, lambda c: c.speak(request))

    async def structured[T: BaseModel](
        self, request: LlmRequest, schema: type[T]
    ) -> tuple[T, Usage]:
        return await self._guarded(
            request.model, lambda c: c.structured(request, schema)
        )

    async def gather(
        self,
        request: LlmRequest,
        tools: "RoleTools",
        max_rounds: int = MAX_TOOL_ROUNDS,
    ) -> tuple[str, Usage, list["ToolOutcome"]]:
        return await self._guarded(
            request.model, lambda c: c.gather(request, tools, max_rounds)
        )
