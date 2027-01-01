"""Polling sources, BLS heads-ups, the supervisor and the probe."""

import random
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from core.clock import FixedClock
from newswatch.fetch import Fetched, FetchError
from newswatch.models import Category, NewsItem
from newswatch.probe import format_report, run_probe
from newswatch.rules import WatchSets
from newswatch.sources.base import (
    BACKOFF_MAX_S,
    SourceHealth,
    backoff_s,
    source_off,
    supervise,
)
from newswatch.sources.bls import BLS_CALENDAR_URL, BlsCalendarSource
from newswatch.sources.fake import FakeReplaySource
from newswatch.sources.feeds import (
    FED_RETRY_S,
    FED_URLS,
    FEDERAL_REGISTER_URL,
    SEC_CURRENT_URL,
    SEC_TICKERS_URL,
    WHITE_HOUSE_URL,
    FederalRegisterSource,
    FedSource,
    SecEdgarSource,
    WhiteHouseSource,
    sec_headline,
)
from tests.newswatch.helpers import NOW, FakeFetcher, Sleeps, clock, make_item
from tests.newswatch.test_parsers import ATOM, FR, ICS, RSS


class Collect:
    def __init__(self) -> None:
        self.items: list[NewsItem] = []

    async def __call__(self, items: Sequence[NewsItem]) -> None:
        self.items.extend(items)


async def test_fed_source_makes_official_macro_items() -> None:
    fetcher = FakeFetcher({FED_URLS["monetary"]: RSS})
    source = FedSource(["monetary"], 60, fetcher, clock())
    sink = Collect()
    assert await source.poll_once(sink) == 2
    first = sink.items[0]
    assert first.category is Category.MACRO
    assert first.official is True
    assert first.source == "fed"
    assert first.item_id == "fed:https://fed.example.test/pr/1"
    assert first.published_at == datetime(2026, 11, 24, 19, 0, tzinfo=UTC)


async def test_polling_delivers_each_item_once_and_uses_the_etag() -> None:
    url = FED_URLS["monetary"]
    fetcher = FakeFetcher({url: RSS})
    fetcher.etags[url] = '"v1"'
    source = FedSource(["monetary"], 60, fetcher, clock())
    sink = Collect()
    assert await source.poll_once(sink) == 2
    assert await source.poll_once(sink) == 0
    assert fetcher.calls[0]["etag"] is None
    assert fetcher.calls[1]["etag"] == '"v1"'
    assert len(sink.items) == 2


async def test_unchanged_feed_without_etag_still_delivers_nothing_new() -> None:
    fetcher = FakeFetcher({FED_URLS["monetary"]: RSS})
    source = FedSource(["monetary"], 60, fetcher, clock())
    sink = Collect()
    await source.poll_once(sink)
    assert await source.poll_once(sink) == 0


async def test_first_poll_is_backlog_and_not_counted_for_latency() -> None:
    fetcher = FakeFetcher({FED_URLS["monetary"]: RSS})
    source = FedSource(["monetary"], 60, fetcher, clock())
    await source.poll_once(Collect())
    assert source.health.items_seen == 2
    assert source.health.median_latency_s is None


class Flaky(FakeFetcher):
    """Fails the first ``failures`` reads of one address, then answers."""

    def __init__(self, url: str, failures: int) -> None:
        super().__init__({address: RSS for address in FED_URLS.values()})
        self.etags = {address: '"v1"' for address in FED_URLS.values()}
        self._url = url
        self._failures = failures

    async def get(self, url: str, **kwargs: Any) -> Fetched:
        if url == self._url and self._failures > 0:
            self._failures -= 1
            raise FetchError("host answered 404")
        return await super().get(url, **kwargs)


async def test_fed_reads_again_after_a_passing_404() -> None:
    sleeps = Sleeps()
    source = FedSource(
        ["monetary"], 60, Flaky(FED_URLS["monetary"], 1), clock(), sleeps
    )
    assert await source.poll_once(Collect()) == 2
    assert sleeps.durations == [FED_RETRY_S]
    assert source.health.state == "ok"


async def test_one_failing_fed_feed_does_not_lose_the_other_ones_news() -> None:
    fetcher = Flaky(FED_URLS["all"], 2)
    source = FedSource(["monetary", "all"], 60, fetcher, clock(), Sleeps())
    sink = Collect()
    assert await source.poll_once(sink) == 2
    assert source.health.note == "all: host answered 404"
    await source.poll_once(sink)
    assert source.health.note == ""
    assert len(sink.items) == 2


async def test_fed_is_down_only_when_every_feed_fails() -> None:
    fetcher = Flaky(FED_URLS["monetary"], 2)
    source = FedSource(["monetary"], 60, fetcher, clock(), Sleeps())
    with pytest.raises(FetchError, match="monetary: host answered 404"):
        await source.poll_once(Collect())


async def test_unreadable_fed_feed_is_read_in_full_next_time() -> None:
    url = FED_URLS["monetary"]
    fetcher = FakeFetcher({url: b"<broken"})
    fetcher.etags[url] = '"v1"'
    source = FedSource(["monetary"], 60, fetcher, clock(), Sleeps())
    with pytest.raises(FetchError):
        await source.poll_once(Collect())
    fetcher.answers[url] = RSS
    assert await source.poll_once(Collect()) == 2


async def test_white_house_source_marks_items_policy() -> None:
    fetcher = FakeFetcher({WHITE_HOUSE_URL: RSS})
    source = WhiteHouseSource(300, fetcher, clock())
    sink = Collect()
    await source.poll_once(sink)
    assert {i.category for i in sink.items} == {Category.POLICY}
    assert all(i.official for i in sink.items)


async def test_federal_register_queries_and_trade_notice_flag() -> None:
    fetcher = FakeFetcher({FEDERAL_REGISTER_URL: FR})
    source = FederalRegisterSource(300, fetcher, clock(), include_trade_notices=True)
    sink = Collect()
    await source.poll_once(sink)
    assert fetcher.calls[0]["params"]["conditions[type][]"] == ["PRESDOCU"]
    assert fetcher.calls[1]["params"]["conditions[agencies][]"] == [
        "international-trade-administration"
    ]
    presidential = [i for i in sink.items if i.official]
    assert presidential
    # The same document number from the trade query keeps its id, so the hub
    # sees it once; it is not marked official there.
    assert all(i.category is Category.POLICY for i in sink.items)


async def test_federal_register_default_asks_only_for_presidential_documents() -> None:
    fetcher = FakeFetcher({FEDERAL_REGISTER_URL: FR})
    source = FederalRegisterSource(300, fetcher, clock(), include_trade_notices=False)
    await source.poll_once(Collect())
    assert len(fetcher.calls) == 1


WATCH = WatchSets(holdings=frozenset({"ACME"}))
TICKERS = b'{"0": {"cik_str": 123456, "ticker": "acme", "title": "Acme Widgets"}}'


async def _watch() -> WatchSets:
    return WATCH


async def test_sec_source_keeps_only_watched_companies() -> None:
    start = ATOM.index(b"<entry>")
    end = ATOM.index(b"</entry>") + len(b"</entry>")
    entry = ATOM[start:end]
    other = entry.replace(
        b"Acme Widgets Corp (0000123456)", b"Other Corp (0000999999)"
    ).replace(b"accession-number=0000123456", b"accession-number=0000999999")
    feed = ATOM[:end] + other + ATOM[end:]
    fetcher = FakeFetcher({SEC_TICKERS_URL: TICKERS, SEC_CURRENT_URL: feed})
    source = SecEdgarSource(60, fetcher, clock(), _watch)
    sink = Collect()
    await source.poll_once(sink)
    (item,) = sink.items
    assert item.symbols == ("ACME",)
    assert "item 2.02" in item.headline
    assert item.official is True


async def test_sec_source_loads_the_ticker_map_once_a_day() -> None:
    fetcher = FakeFetcher({SEC_TICKERS_URL: TICKERS, SEC_CURRENT_URL: ATOM})
    source = SecEdgarSource(60, fetcher, clock(), _watch)
    await source.poll_once(Collect())
    await source.poll_once(Collect())
    urls = [c["url"] for c in fetcher.calls]
    assert urls.count(SEC_TICKERS_URL) == 1


def test_sec_headline_without_item_202() -> None:
    headline = sec_headline("8-K - Acme Widgets Corp (0000123456) (Filer)", "Filed")
    assert headline == "Acme Widgets Corp filed 8-K"


async def test_polling_failure_raises_to_the_supervisor() -> None:
    fetcher = FakeFetcher(
        {WHITE_HOUSE_URL: FetchError("www.whitehouse.gov answered 503")}
    )
    source = WhiteHouseSource(300, fetcher, clock())
    with pytest.raises(FetchError):
        await source.poll_once(Collect())


# --- BLS heads-up ---


def _bls(at: datetime) -> tuple[BlsCalendarSource, FixedClock]:
    fake_clock = clock(at)
    fetcher = FakeFetcher({BLS_CALENDAR_URL: ICS})
    source = BlsCalendarSource(
        fetcher,
        fake_clock,
        refresh_minutes=360,
        lead_minutes=30,
        high_impact=("Employment Situation", "Consumer Price Index"),
    )
    return source, fake_clock


async def test_bls_heads_up_comes_once_inside_the_lead_window() -> None:
    start = datetime(2026, 12, 4, 13, 30, tzinfo=UTC)  # 08:30 New York
    source, fake_clock = _bls(start - timedelta(minutes=45))
    await source._refresh_if_due()  # pyright: ignore[reportPrivateUsage]
    assert source.due_items() == []
    fake_clock.set(start - timedelta(minutes=29))
    (item,) = source.due_items()
    assert item.category is Category.CALENDAR
    assert item.official is True
    assert "Employment Situation" in item.headline
    assert "29 minutes" in item.headline
    assert source.due_items() == []


async def test_bls_ignores_releases_that_are_not_high_impact() -> None:
    source, _ = _bls(datetime(2026, 12, 11, 12, 50, tzinfo=UTC))
    await source._refresh_if_due()  # pyright: ignore[reportPrivateUsage]
    assert source.due_items() == []  # the Producer Price Index zone was unknown


async def test_bls_refetches_the_calendar_only_when_due() -> None:
    source, fake_clock = _bls(NOW)
    fetcher = source._fetcher  # pyright: ignore[reportPrivateUsage]
    assert isinstance(fetcher, FakeFetcher)
    await source._refresh_if_due()  # pyright: ignore[reportPrivateUsage]
    await source._refresh_if_due()  # pyright: ignore[reportPrivateUsage]
    assert len(fetcher.calls) == 1
    fake_clock.advance(361 * 60)
    await source._refresh_if_due()  # pyright: ignore[reportPrivateUsage]
    assert len(fetcher.calls) == 2


# --- supervisor ---


def test_backoff_grows_and_is_capped_with_jitter() -> None:
    rng = random.Random(1)
    waits = [backoff_s(n, rng) for n in range(1, 12)]
    assert 5 <= waits[0] <= 5 * 1.25
    assert waits[1] > waits[0] * 1.5
    assert all(w <= BACKOFF_MAX_S * 1.25 for w in waits)
    assert waits[-1] >= BACKOFF_MAX_S


async def test_supervisor_restarts_a_failing_source_with_growing_backoff() -> None:
    source = FakeReplaySource([make_item()], clock(), fail_after=0)
    sleeps = Sleeps()
    await supervise(
        source,
        Collect(),
        sleep=sleeps,
        rng=random.Random(2),
        max_restarts=3,
    )
    assert source.runs == 4
    assert sleeps.durations == sorted(sleeps.durations)
    assert source.health.consecutive_failures == 4
    assert source.health.state == "down"
    assert source.health.last_error is not None
    assert "ConnectionError" in source.health.last_error


async def test_one_failing_source_does_not_stop_another() -> None:
    good = FakeReplaySource([make_item("Good story one")], clock(), name="good")
    bad = FakeReplaySource([make_item("Bad story")], clock(), name="bad", fail_after=0)
    sink = Collect()
    sleeps = Sleeps()
    await supervise(bad, sink, sleep=sleeps, max_restarts=1)
    await supervise(good, sink, sleep=sleeps, max_restarts=0)
    assert [i.headline for i in sink.items] == ["Good story one"]
    assert good.health.state in {"degraded", "ok"}
    assert bad.health.state == "degraded"


async def test_a_source_that_returns_is_restarted() -> None:
    source = FakeReplaySource([make_item()], clock())
    sleeps = Sleeps()
    await supervise(source, Collect(), sleep=sleeps, max_restarts=1)
    assert source.runs == 2


def test_health_states() -> None:
    health = SourceHealth(name="x")
    assert health.state == "degraded"
    health.ok(NOW)
    assert health.state == "ok"
    for _ in range(3):
        health.failed(RuntimeError("boom"))
    assert health.state == "down"
    assert source_off("y", "why").state == "off"


# --- probe ---


async def test_probe_reports_counts_latency_and_off_sources() -> None:
    items = [
        make_item("Story one", published_at=NOW - timedelta(seconds=40)),
        make_item("Story two", published_at=NOW - timedelta(seconds=20)),
    ]
    source = FakeReplaySource(items, clock(), name="fake", hold=True)
    off = [source_off("sec_edgar", "needs contact in config/local/newswatch.yaml")]
    rows = await run_probe([source], off, seconds=0.05)
    report = format_report(rows, show_headlines=True)
    (live, dead) = rows
    assert live.items == 2
    assert live.newest == NOW - timedelta(seconds=20)
    assert live.median_latency_s == pytest.approx(30.0)
    assert dead.state == "off"
    assert "fake: ok, items 2" in report
    assert "median latency 30.0s" in report
    assert "sec_edgar: off (needs contact" in report
    assert "Story two" in report


def test_print_text_survives_a_console_that_cannot_encode(monkeypatch) -> None:
    import io

    from newswatch.__main__ import print_text

    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="gbk", errors="strict")
    monkeypatch.setattr("sys.stdout", console)
    print_text("Pound stays £ and “quotes” survive")
    console.flush()
    assert b"Pound stays" in raw.getvalue()


async def test_bls_next_release_is_the_earliest_high_impact_one_after_now() -> None:
    source, _ = _bls(datetime(2026, 12, 1, 12, 0, tzinfo=UTC))
    assert source.next_release() is None  # nothing fetched yet
    await source._refresh_if_due()  # pyright: ignore[reportPrivateUsage]
    nxt = source.next_release()
    assert nxt is not None
    assert nxt.starts_at == datetime(2026, 12, 4, 13, 30, tzinfo=UTC)
    assert "Employment Situation" in nxt.title
    later = source.next_release(datetime(2026, 12, 4, 14, 0, tzinfo=UTC))
    assert later is None or later.starts_at > nxt.starts_at
    assert source.next_release(datetime(2030, 1, 1, tzinfo=UTC)) is None
    # Read-only: asking announces nothing and changes no state.
    assert source.next_release() == nxt
