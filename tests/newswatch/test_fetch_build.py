"""Bounded fetching, the source list, secrets handling and the settings file."""

from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from core.secrets import Secrets
from core.settings import load_example_settings
from newswatch.build import NEEDS_CONTACT, NEEDS_KEYS, build_sources
from newswatch.fetch import FetchError, HttpFetcher, user_agent
from newswatch.rules import WatchSets
from newswatch.settings import NewsWatchSettings
from tests.newswatch.helpers import clock

CONFIG = Path(__file__).resolve().parents[2] / "config"
HOSTS = frozenset({"feed.example.test"})
URL = "https://feed.example.test/rss"


def fetcher_for(
    handler: httpx.MockTransport, **kwargs: object
) -> tuple[HttpFetcher, httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=handler)
    return HttpFetcher(client, HOSTS, **kwargs), client  # pyright: ignore[reportArgumentType]


async def test_fetch_returns_body_and_validators() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"<rss/>", headers={"ETag": '"a"'})

    fetcher, client = fetcher_for(httpx.MockTransport(handle))
    async with client:
        result = await fetcher.get(URL, etag='"old"', last_modified="Tue, 01 Dec 2026")
    assert result.body == b"<rss/>"
    assert result.etag == '"a"'
    request = seen[0]
    assert request.headers["If-None-Match"] == '"old"'
    assert request.headers["If-Modified-Since"] == "Tue, 01 Dec 2026"
    assert request.headers["User-Agent"] == "ai-trader-newswatch/0.1"


async def test_not_modified_is_a_result_not_an_error() -> None:
    fetcher, client = fetcher_for(httpx.MockTransport(lambda r: httpx.Response(304)))
    async with client:
        result = await fetcher.get(URL, etag='"a"')
    assert result.not_modified


@pytest.mark.parametrize("status", [403, 404, 429, 500, 301])
async def test_other_statuses_raise_without_leaking_headers(status: int) -> None:
    fetcher, client = fetcher_for(
        httpx.MockTransport(lambda r: httpx.Response(status)),
        contact="private contact string",
    )
    async with client:
        with pytest.raises(FetchError) as caught:
            await fetcher.get(URL, headers={"APCA-API-SECRET-KEY": "shh-secret"})
    assert str(status) in str(caught.value)
    assert "shh-secret" not in str(caught.value)
    assert "private contact string" not in str(caught.value)


async def test_oversized_answer_is_refused() -> None:
    fetcher, client = fetcher_for(
        httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 5000)),
        max_bytes=1000,
    )
    async with client:
        with pytest.raises(FetchError, match="size cap"):
            await fetcher.get(URL)


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.test/rss",
        "http://feed.example.test/rss",
        "file:///etc/passwd",
        "https://feed.example.test.evil.test/rss",
        "https://169.254.169.254/latest",
    ],
)
async def test_only_listed_https_hosts_are_fetched(url: str) -> None:
    calls: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    fetcher, client = fetcher_for(httpx.MockTransport(handle))
    async with client:
        with pytest.raises(FetchError, match="not an allowed host"):
            await fetcher.get(url)
    assert calls == []


async def test_network_errors_become_fetch_errors() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    fetcher, client = fetcher_for(httpx.MockTransport(handle))
    async with client:
        with pytest.raises(FetchError, match="ConnectTimeout"):
            await fetcher.get(URL)


async def test_contact_goes_only_into_the_user_agent() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"x")

    fetcher, client = fetcher_for(
        httpx.MockTransport(handle), contact="Jane Doe jane@example.test"
    )
    async with client:
        await fetcher.get(URL)
    assert seen[0].headers["User-Agent"] == (
        "ai-trader-newswatch/0.1 (Jane Doe jane@example.test)"
    )
    assert user_agent(None) == "ai-trader-newswatch/0.1"


# --- build_sources ---


def settings(**changes: object) -> NewsWatchSettings:
    base = load_example_settings(NewsWatchSettings, "newswatch", CONFIG)
    return base.model_copy(update=changes)


async def _watch() -> WatchSets:
    return WatchSets()


def names(built) -> tuple[set[str], dict[str, str]]:
    return {s.name for s in built.sources}, {h.name: h.note for h in built.off}


def keys() -> Secrets:
    return Secrets.model_validate(
        {"ALPACA_KEY_ID": "fake-id", "ALPACA_SECRET": "fake-secret"}
    )


async def test_defaults_run_the_four_keyless_free_sources() -> None:
    async with httpx.AsyncClient() as client:
        built = build_sources(settings(), keys(), client, clock(), _watch)
    running, off = names(built)
    assert running == {"alpaca", "fed", "white_house", "federal_register"}
    assert off["sec_edgar"] == "switched off in newswatch.yaml"
    assert off["bls"] == "switched off in newswatch.yaml"
    assert off["ustr"] == "switched off in newswatch.yaml"


async def test_alpaca_without_keys_is_off_with_the_reason() -> None:
    async with httpx.AsyncClient() as client:
        built = build_sources(settings(), Secrets(), client, clock(), _watch)
    running, off = names(built)
    assert "alpaca" not in running
    assert off["alpaca"] == NEEDS_KEYS


async def test_sec_and_bls_stay_off_without_a_contact_even_when_enabled() -> None:
    cfg = settings()
    sources = cfg.sources.model_copy(
        update={
            "sec_edgar": cfg.sources.sec_edgar.model_copy(update={"enabled": True}),
            "bls": cfg.sources.bls.model_copy(update={"enabled": True}),
        }
    )
    async with httpx.AsyncClient() as client:
        built = build_sources(
            cfg.model_copy(update={"sources": sources}), keys(), client, clock(), _watch
        )
    running, off = names(built)
    assert not running & {"sec_edgar", "bls"}
    assert off["sec_edgar"] == NEEDS_CONTACT
    assert off["bls"] == NEEDS_CONTACT


async def test_a_blank_contact_counts_as_none() -> None:
    cfg = settings(contact=SecretStr("   "))
    assert cfg.contact_text is None


async def test_sec_and_bls_start_with_a_contact_and_use_it_in_their_requests() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"BEGIN:VCALENDAR\nEND:VCALENDAR\n")

    cfg = settings(contact=SecretStr("Jane Doe jane@example.test"))
    sources = cfg.sources.model_copy(
        update={
            "sec_edgar": cfg.sources.sec_edgar.model_copy(update={"enabled": True}),
            "bls": cfg.sources.bls.model_copy(update={"enabled": True}),
        }
    )
    cfg = cfg.model_copy(update={"sources": sources})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        built = build_sources(cfg, keys(), client, clock(), _watch)
        running, _ = names(built)
        assert {"sec_edgar", "bls"} <= running
        bls = next(s for s in built.sources if s.name == "bls")
        await bls._refresh_if_due()  # pyright: ignore[reportAttributeAccessIssue, reportPrivateUsage]
    assert seen[0].url.host == "www.bls.gov"
    assert "jane@example.test" in seen[0].headers["User-Agent"]


async def test_the_plain_fetcher_cannot_reach_sec_or_bls_or_declare_a_contact() -> None:
    cfg = settings(contact=SecretStr("Jane Doe jane@example.test"))
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"<rss/>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        built = build_sources(cfg, keys(), client, clock(), _watch)
        fed = next(s for s in built.sources if s.name == "fed")
        plain = fed._fetcher  # pyright: ignore[reportAttributeAccessIssue, reportPrivateUsage]
        with pytest.raises(FetchError):
            await plain.get("https://www.sec.gov/cgi-bin/browse-edgar")
        await plain.get("https://www.federalreserve.gov/feeds/press_monetary.xml")
    assert "jane" not in seen[0].headers["User-Agent"]


# --- settings ---


def test_example_config_is_valid_and_off_by_default() -> None:
    example = load_example_settings(NewsWatchSettings, "newswatch", CONFIG)
    assert example.enabled is False
    assert example.contact is None
    assert example.sources.sec_edgar.enabled is False
    assert example.sources.bls.enabled is False
    assert example.sources.ustr.enabled is False
    assert example.waker.threshold == 8
    assert example.triage.model == "claude-haiku-5-5"
    assert example.waker.max_per_day == 6
    assert example.triage.daily_budget_usd == Decimal("1.00")
    assert NewsWatchSettings().triage.daily_budget_usd == Decimal("1.00")
    assert example.waker.briefing_threshold == 5
    assert example.briefing.max_items == 8
    assert example.briefing.expire_hours == 18


def test_contact_is_not_in_the_repr_or_dump() -> None:
    cfg = NewsWatchSettings(contact=SecretStr("Jane Doe jane@example.test"))
    assert "jane@example.test" not in repr(cfg)
    assert "jane@example.test" not in cfg.model_dump_json()
    assert cfg.contact_text == "Jane Doe jane@example.test"


def test_unknown_settings_are_refused() -> None:
    with pytest.raises(ValueError, match="extra"):
        NewsWatchSettings.model_validate({"enabled": True, "url": "http://x"})
