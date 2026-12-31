"""Builds the enabled sources from the settings; shared by the backend and the
probe so both read exactly the same set."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

from core.clock import Clock
from core.secrets import Secrets
from newswatch.fetch import Fetcher, HttpFetcher
from newswatch.rules import WatchSets
from newswatch.settings import NewsWatchSettings
from newswatch.sources.alpaca import AlpacaNewsSource
from newswatch.sources.base import NewsSource, SourceHealth, source_off
from newswatch.sources.bls import BlsCalendarSource
from newswatch.sources.feeds import (
    ALLOWED_HOSTS,
    FederalRegisterSource,
    FedSource,
    SecEdgarSource,
    UstrSource,
    WhiteHouseSource,
)

NEEDS_CONTACT = "needs contact in config/local/newswatch.yaml (SEC and BLS require one)"
NEEDS_KEYS = "ALPACA_KEY_ID and ALPACA_SECRET are not set in .env"
_DECLARED_HOSTS = frozenset({"www.sec.gov", "www.bls.gov"})


@dataclass
class BuiltSources:
    sources: list[NewsSource] = field(default_factory=list[NewsSource])
    off: list[SourceHealth] = field(default_factory=list[SourceHealth])

    def health(self) -> list[SourceHealth]:
        return [*(source.health for source in self.sources), *self.off]


def build_sources(
    settings: NewsWatchSettings,
    secrets: Secrets,
    client: httpx.AsyncClient,
    clock: Clock,
    watch: Callable[[], Awaitable[WatchSets]],
    *,
    fetcher: Fetcher | None = None,
    declared_fetcher: Fetcher | None = None,
) -> BuiltSources:
    """The sources to run. A source that is switched off, or lacks a key or a
    contact, becomes an 'off' health row saying why; it is never started."""
    timeout_s = settings.fetch_timeout_s
    plain = fetcher or HttpFetcher(
        client, ALLOWED_HOSTS - _DECLARED_HOSTS, timeout_s=timeout_s
    )
    contact = settings.contact_text
    declared = declared_fetcher or (
        HttpFetcher(client, _DECLARED_HOSTS, contact=contact, timeout_s=timeout_s)
        if contact
        else None
    )
    cfg = settings.sources
    built = BuiltSources()

    def off(name: str, note: str) -> None:
        built.off.append(source_off(name, note))

    if not cfg.alpaca.enabled:
        off("alpaca", "switched off in newswatch.yaml")
    elif secrets.alpaca_key_id is None or secrets.alpaca_secret is None:
        off("alpaca", NEEDS_KEYS)
    else:
        built.sources.append(
            AlpacaNewsSource(
                secrets.alpaca_key_id,
                secrets.alpaca_secret,
                clock,
                fetcher=plain,
                backfill_items=cfg.alpaca.backfill_items,
            )
        )
    if cfg.fed.enabled:
        built.sources.append(FedSource(cfg.fed.feeds, cfg.fed.interval_s, plain, clock))
    else:
        off("fed", "switched off in newswatch.yaml")
    if cfg.white_house.enabled:
        built.sources.append(WhiteHouseSource(cfg.white_house.interval_s, plain, clock))
    else:
        off("white_house", "switched off in newswatch.yaml")
    if cfg.federal_register.enabled:
        built.sources.append(
            FederalRegisterSource(
                cfg.federal_register.interval_s,
                plain,
                clock,
                include_trade_notices=cfg.federal_register.include_trade_notices,
            )
        )
    else:
        off("federal_register", "switched off in newswatch.yaml")
    if cfg.ustr.enabled:
        built.sources.append(UstrSource(cfg.ustr.interval_s, plain, clock))
    else:
        off("ustr", "switched off in newswatch.yaml")
    if not cfg.sec_edgar.enabled:
        off("sec_edgar", "switched off in newswatch.yaml")
    elif declared is None:
        off("sec_edgar", NEEDS_CONTACT)
    else:
        built.sources.append(
            SecEdgarSource(cfg.sec_edgar.interval_s, declared, clock, watch)
        )
    if not cfg.bls.enabled:
        off("bls", "switched off in newswatch.yaml")
    elif declared is None:
        off("bls", NEEDS_CONTACT)
    else:
        built.sources.append(
            BlsCalendarSource(
                declared,
                clock,
                refresh_minutes=cfg.bls.refresh_minutes,
                lead_minutes=cfg.bls.lead_minutes,
                high_impact=cfg.bls.high_impact,
            )
        )
    return built
