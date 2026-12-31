"""Constants that moved into config keep the value they had in the code, and the
code reads the setting."""

import inspect
import random
from datetime import timedelta
from decimal import Decimal

import pytest

from mcp_servers.data.servers import build_market_data_server, build_news_server
from mcp_servers.data.settings import DataSettings
from meeting.config import AttendanceConfig
from newswatch.rules import RuleFilter
from newswatch.service import CachedWatch
from newswatch.settings import FilterSettings, NewsWatchSettings, TriageSettings
from newswatch.sources.base import BACKOFF_MAX_S, BACKOFF_START_S, backoff_s
from scheduler.settings import SchedulerSettings


def test_the_old_values_are_the_defaults() -> None:
    news = NewsWatchSettings()
    assert news.exact_duplicate_hours == 24
    assert news.queue_size == 500
    assert news.purge_every_minutes * 60 == 3600
    assert news.holdings_cache_s == 60
    assert news.fetch_timeout_s == 20.0
    assert news.backoff_start_s == BACKOFF_START_S == 5.0
    assert news.backoff_max_s == BACKOFF_MAX_S == 300.0
    assert FilterSettings().hard_cap_factor == 2
    assert TriageSettings().max_listed_symbols == 30
    scheduler = SchedulerSettings(
        enabled=False, daily_budget_usd=Decimal(1), monthly_budget_usd=Decimal(1)
    )
    assert scheduler.stale_claim_minutes == 10
    assert AttendanceConfig().checkpoint_timeout_s == 15


def test_data_defaults_match_the_server_builders() -> None:
    fields = DataSettings.model_fields
    assert fields["max_news_items"].default == 20
    assert fields["max_bars"].default == 250
    assert fields["indicator_history_days"].default == 250
    assert fields["moomoo_cool_down_s"].default == 60.0
    assert fields["breadth_max_stale_trading_days"].default == 5
    market = inspect.signature(build_market_data_server).parameters
    assert market["max_bars"].default == fields["max_bars"].default
    assert (
        market["indicator_history_days"].default
        == fields["indicator_history_days"].default
    )
    assert (
        inspect.signature(build_news_server).parameters["max_items"].default
        == fields["max_news_items"].default
    )


def test_backoff_uses_the_given_bounds_and_the_old_ones_by_default() -> None:
    rng = random.Random(1)
    assert 5 <= backoff_s(1, rng) <= 5 * 1.25
    assert backoff_s(20, random.Random(1)) >= BACKOFF_MAX_S
    assert 2 <= backoff_s(1, random.Random(1), 2, 10) <= 2.5
    assert 10 <= backoff_s(9, random.Random(1), 2, 10) <= 12.5


def test_the_hourly_hard_cap_follows_the_setting() -> None:
    from datetime import UTC, datetime

    from newswatch.models import Category
    from newswatch.rules import WatchSets
    from tests.newswatch.helpers import make_item

    now = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
    watch = WatchSets(holdings=frozenset({"ACME"}))

    def passed(factor: int) -> int:
        rules = RuleFilter(FilterSettings(max_per_hour=2, hard_cap_factor=factor))
        held = make_item(category=Category.STOCK, symbols=("ACME",))
        return sum(rules.decide(held, watch, now).passed for _ in range(12))

    assert passed(2) == 4  # the old behavior: twice the hourly limit
    assert passed(3) == 6


def test_the_watch_cache_follows_the_setting() -> None:
    from datetime import UTC, datetime

    from core.clock import FixedClock

    clock = FixedClock(datetime(2026, 12, 8, 15, 0, tzinfo=UTC))
    reads: list[int] = []

    async def inner():
        from newswatch.rules import WatchSets

        reads.append(1)
        return WatchSets()

    cached = CachedWatch(inner, clock, ttl_s=5)
    assert cached._ttl == timedelta(seconds=5)  # pyright: ignore[reportPrivateUsage]
    assert CachedWatch(inner, clock)._ttl == timedelta(seconds=60)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"waker": {"threshold": 4, "briefing_threshold": 6}}, "briefing_threshold"),
        ({"triage": {"fail_safe_score": 2, "default_rule_score": 3}}, "default_rule"),
        ({"backoff_start_s": 100, "backoff_max_s": 50}, "backoff_start_s"),
        ({"waker": {"window_start": "16:00", "window_end": "04:00"}}, "window_start"),
        ({"earnings": {"result_patterns": ["(open"]}}, "regular expression"),
        ({"filter": {"keywords": [""]}}, "at least 1"),
    ],
)
def test_cross_field_rules_refuse_bad_combinations(
    changes: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        NewsWatchSettings.model_validate(changes)
