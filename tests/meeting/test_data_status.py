import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Literal, cast

import pytest
from mcp.client import Client

from core.calendar import TradingCalendar
from core.clock import NEW_YORK
from mcp_servers.data.breadth_source import BreadthScore
from mcp_servers.data.models import Bar, Bars, Unavailable
from meeting.broker_gateway import AccountInfo, BrokerGatewayError, OrderOutcome
from meeting.data_status import (
    DataStatus,
    SourceState,
    StatusItem,
    latest_closed_day,
    meeting_status,
    render,
    symbol_status,
)

CALENDAR = TradingCalendar()
SERVERS = ("market-data", "fundamentals", "news", "social", "risk-status")


def ny(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NEW_YORK)


# Tuesday 2026-12-15, after the close.
NOW = ny(2026, 12, 15, 17)


class FakeBroker:
    def __init__(self, *, quote: Decimal | None = Decimal("101.5"), fail=False):
        self.quote = quote
        self.fail = fail

    async def get_account(self) -> AccountInfo:
        if self.fail:
            raise BrokerGatewayError("account down")
        return AccountInfo(
            cash_usd=Decimal(1),
            equity_usd=Decimal(1),
            effective_equity_usd=Decimal(1),
            positions=(),
        )

    async def get_quote(self, symbol: str) -> Decimal | None:
        if self.fail:
            raise BrokerGatewayError("quote down")
        return self.quote

    async def get_orders(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def place_order(self, **kwargs: Any) -> OrderOutcome:
        raise NotImplementedError


class FakeMarket:
    def __init__(
        self,
        *,
        last_bar: date | None = date(2026, 12, 15),
        breadth_date: date = date(2026, 12, 15),
        unavailable: bool = False,
        delay: float = 0,
        breadth_reason: str | None = None,
    ) -> None:
        self.last_bar = last_bar
        self.breadth_date = breadth_date
        self.unavailable = unavailable
        self.delay = delay
        self.breadth_reason = breadth_reason

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        await asyncio.sleep(self.delay)
        if self.unavailable:
            return Unavailable(reason="feed down", source="market-data")
        bars = ()
        if self.last_bar is not None:
            one = Decimal(1)
            bars = (
                Bar(
                    day=self.last_bar,
                    open_usd=one,
                    high_usd=one,
                    low_usd=one,
                    close_usd=one,
                    volume=1,
                ),
            )
        return Bars(symbol=symbol, bars=bars, as_of=NOW, source="moomoo")

    async def breadth(self) -> BreadthScore | Unavailable:
        if self.breadth_reason is not None:
            return Unavailable(reason=self.breadth_reason, source="tradermonty")
        if self.unavailable:
            return Unavailable(reason="feed down", source="market-data")
        return BreadthScore(
            score=50.0, zone="neutral", data_date=self.breadth_date, components={}
        )


class FakeClient:
    def __init__(self, payload: dict[str, Any] | None, *, boom: bool = False):
        self.payload = payload
        self.boom = boom

    async def call_tool(self, tool: str, arguments: dict[str, Any]) -> Any:
        if self.boom:
            raise RuntimeError("server crashed")
        return SimpleNamespace(is_error=False, structured_content=self.payload)


class CountingNews:
    def __init__(self) -> None:
        self.calls = 0

    async def call_tool(self, tool: str, arguments: dict[str, Any]) -> Any:
        self.calls += 1
        raise AssertionError("must not be called")


def fake_client(payload: dict[str, Any] | None, *, boom: bool = False) -> Client:
    return cast(Client, FakeClient(payload, boom=boom))


def news_client(*published: datetime) -> Client:
    items = [
        {
            "id": str(i),
            "title": "t",
            "summary": "s",
            "publisher": None,
            "published_at": moment.isoformat(),
            "url": None,
        }
        for i, moment in enumerate(published)
    ]
    return fake_client(
        {"symbol": "AAA", "items": items, "as_of": NOW.isoformat(), "source": "moomoo"}
    )


def earnings_client(day: str | None) -> Client:
    return fake_client({"symbol": "AAA", "next_earnings": day})


class _Default:
    pass


_DEFAULT = _Default()


async def symbol(
    *,
    broker: FakeBroker | None = None,
    market: FakeMarket | _Default | None = _DEFAULT,
    news: Client | None = None,
    fundamentals: Client | None = None,
    timeout_s: float = 5,
) -> DataStatus:
    return await symbol_status(
        "AAA",
        readonly=broker or FakeBroker(),
        market=FakeMarket() if isinstance(market, _Default) else market,
        news=news if news is not None else news_client(ny(2026, 12, 14, 9)),
        fundamentals=(
            fundamentals if fundamentals is not None else earnings_client("2026-12-30")
        ),
        calendar=CALENDAR,
        now=NOW,
        timeout_s=timeout_s,
    )


def item(status: DataStatus, source: str) -> StatusItem:
    return next(i for i in status.items if i.source == source)


def test_latest_closed_day_weekday_after_close_is_today() -> None:
    assert latest_closed_day(CALENDAR, ny(2026, 12, 15, 16, 30)) == date(2026, 12, 15)


def test_latest_closed_day_weekday_before_close_is_previous_day() -> None:
    assert latest_closed_day(CALENDAR, ny(2026, 12, 15, 10)) == date(2026, 12, 14)


def test_latest_closed_day_monday_premarket_is_friday() -> None:
    assert latest_closed_day(CALENDAR, ny(2026, 12, 14, 8)) == date(2026, 12, 11)


def test_latest_closed_day_saturday_is_friday() -> None:
    assert latest_closed_day(CALENDAR, ny(2026, 12, 12, 12)) == date(2026, 12, 11)


def test_latest_closed_day_holiday_is_previous_trading_day() -> None:
    assert latest_closed_day(CALENDAR, ny(2026, 12, 25, 18)) == date(2026, 12, 24)


def test_latest_closed_day_accepts_utc_moment() -> None:
    moment = datetime(2026, 12, 15, 22, 30, tzinfo=UTC)
    assert latest_closed_day(CALENDAR, moment) == date(2026, 12, 15)


def test_latest_closed_day_early_close_uses_thirteen_hundred() -> None:
    assert latest_closed_day(CALENDAR, ny(2026, 11, 27, 13, 30)) == date(2026, 11, 27)


async def test_symbol_all_ok_with_dates_in_details() -> None:
    status = await symbol()
    assert [i.state for i in status.items] == [SourceState.OK] * 4
    assert item(status, "bars").detail == "last daily bar 2026-12-15"
    assert item(status, "news").detail == "newest headline 2026-12-14 (1 day old)"
    assert item(status, "earnings").detail == "next earnings 2026-12-30"
    assert status.problems == []


async def test_bars_stale_when_before_latest_closed_day() -> None:
    status = await symbol(market=FakeMarket(last_bar=date(2026, 12, 12)))
    bars = item(status, "bars")
    assert bars.state is SourceState.STALE
    assert bars.detail == "last daily bar 2026-12-12, expected 2026-12-15"
    assert status.problems == [bars]


async def test_bars_on_weekend_meeting_are_ok_with_friday_bar() -> None:
    saturday = ny(2026, 12, 12, 9)
    status = await symbol_status(
        "AAA",
        readonly=FakeBroker(),
        market=FakeMarket(last_bar=date(2026, 12, 11)),
        news=None,
        fundamentals=None,
        calendar=CALENDAR,
        now=saturday,
    )
    assert item(status, "bars").state is SourceState.OK


async def test_bars_missing_when_unavailable_empty_or_no_market() -> None:
    down = await symbol(market=FakeMarket(unavailable=True))
    assert item(down, "bars").state is SourceState.MISSING
    assert "feed down" in item(down, "bars").detail
    empty = await symbol(market=FakeMarket(last_bar=None))
    assert item(empty, "bars").state is SourceState.MISSING
    none = await symbol(market=None)
    assert item(none, "bars").state is SourceState.MISSING


async def test_quote_missing_when_none_or_raises() -> None:
    empty = await symbol(broker=FakeBroker(quote=None))
    assert item(empty, "quote").state is SourceState.MISSING
    broken = await symbol(broker=FakeBroker(fail=True))
    assert item(broken, "quote").state is SourceState.MISSING
    assert "quote down" in item(broken, "quote").detail


async def test_news_note_when_nothing_within_seven_days() -> None:
    status = await symbol(news=news_client(ny(2026, 12, 1, 9)))
    assert item(status, "news").state is SourceState.NOTE
    assert status.problems == []
    empty = await symbol(news=news_client())
    assert item(empty, "news").state is SourceState.NOTE


async def test_news_missing_when_server_absent_or_failing() -> None:
    absent = await symbol_status(
        "AAA",
        readonly=FakeBroker(),
        market=FakeMarket(),
        news=None,
        fundamentals=earnings_client(None),
        calendar=CALENDAR,
        now=NOW,
    )
    assert item(absent, "news").state is SourceState.MISSING
    broken = await symbol(news=fake_client(None, boom=True))
    assert item(broken, "news").state is SourceState.MISSING


async def test_earnings_within_five_trading_days_is_note_with_date() -> None:
    status = await symbol(fundamentals=earnings_client("2026-12-18"))
    earnings = item(status, "earnings")
    assert earnings.state is SourceState.NOTE
    assert earnings.detail == "next earnings 2026-12-18"


async def test_earnings_without_date_is_note_and_failure_is_missing() -> None:
    none = await symbol(fundamentals=earnings_client(None))
    assert item(none, "earnings").state is SourceState.NOTE
    broken = await symbol(fundamentals=fake_client(None, boom=True))
    assert item(broken, "earnings").state is SourceState.MISSING


async def test_slow_probe_times_out_as_missing_and_others_still_answer() -> None:
    status = await symbol(market=FakeMarket(delay=1), timeout_s=0.05)
    assert item(status, "bars").state is SourceState.MISSING
    assert "0.05s" in item(status, "bars").detail
    assert item(status, "quote").state is SourceState.OK


async def test_meeting_all_ok() -> None:
    status = await meeting_status(
        servers=SERVERS,
        readonly=FakeBroker(),
        market=FakeMarket(),
        calendar=CALENDAR,
        now=NOW,
    )
    assert status.scope == "meeting"
    assert [i.source for i in status.items] == ["data servers", "account", "breadth"]
    assert status.problems == []


async def test_meeting_lists_each_absent_server() -> None:
    status = await meeting_status(
        servers=("market-data", "news"),
        readonly=FakeBroker(),
        market=FakeMarket(),
        calendar=CALENDAR,
        now=NOW,
    )
    servers = item(status, "data servers")
    assert servers.state is SourceState.MISSING
    assert servers.detail == "not running: fundamentals, social, risk-status"


async def test_meeting_account_and_breadth_missing_without_market_or_account() -> None:
    status = await meeting_status(
        servers=SERVERS,
        readonly=FakeBroker(fail=True),
        market=None,
        calendar=CALENDAR,
        now=NOW,
    )
    assert item(status, "account").state is SourceState.MISSING
    assert item(status, "breadth").state is SourceState.MISSING


async def test_meeting_breadth_stale_and_unavailable() -> None:
    stale = await meeting_status(
        servers=SERVERS,
        readonly=FakeBroker(),
        market=FakeMarket(breadth_date=date(2026, 12, 8)),
        calendar=CALENDAR,
        now=NOW,
    )
    assert item(stale, "breadth").state is SourceState.STALE
    down = await meeting_status(
        servers=SERVERS,
        readonly=FakeBroker(),
        market=FakeMarket(unavailable=True),
        calendar=CALENDAR,
        now=NOW,
    )
    assert item(down, "breadth").state is SourceState.MISSING


async def test_meeting_breadth_server_stale_reason_is_stale() -> None:
    reason = "stale: latest breadth data is from 2026-12-01"
    status = await meeting_status(
        servers=SERVERS,
        readonly=FakeBroker(),
        market=FakeMarket(breadth_reason=reason),
        calendar=CALENDAR,
        now=NOW,
    )
    breadth = item(status, "breadth")
    assert breadth.state is SourceState.STALE
    assert breadth.detail == reason


async def test_meeting_breadth_other_unavailable_reason_is_missing() -> None:
    status = await meeting_status(
        servers=SERVERS,
        readonly=FakeBroker(),
        market=FakeMarket(breadth_reason="breadth unavailable: timeout"),
        calendar=CALENDAR,
        now=NOW,
    )
    assert item(status, "breadth").state is SourceState.MISSING


async def test_meeting_breadth_lag_boundary() -> None:
    async def breadth_state(day: date) -> SourceState:
        status = await meeting_status(
            servers=SERVERS,
            readonly=FakeBroker(),
            market=FakeMarket(breadth_date=day),
            calendar=CALENDAR,
            now=NOW,
        )
        return item(status, "breadth").state

    assert await breadth_state(date(2026, 12, 14)) is SourceState.OK
    assert await breadth_state(date(2026, 12, 11)) is SourceState.STALE


async def test_render_all_ok_is_one_line() -> None:
    meeting = await meeting_status(
        servers=SERVERS,
        readonly=FakeBroker(),
        market=FakeMarket(),
        calendar=CALENDAR,
        now=NOW,
    )
    text = render([meeting, await symbol()])
    assert text == "Data status: all sources answered."


async def test_render_notes_only_keeps_ok_line_and_no_instruction() -> None:
    text = render([await symbol(fundamentals=earnings_client("2026-12-18"))])
    assert text.splitlines()[0] == "Data status: all sources answered."
    assert "- AAA earnings [note]: next earnings 2026-12-18" in text
    assert "lower confidence" not in text


async def test_render_problems_merge_meeting_and_add_instruction() -> None:
    meeting = await meeting_status(
        servers=("market-data",),
        readonly=FakeBroker(),
        market=FakeMarket(),
        calendar=CALENDAR,
        now=NOW,
    )
    sym = await symbol(market=FakeMarket(last_bar=date(2026, 12, 12)))
    text = render([meeting, sym])
    lines = text.splitlines()
    assert lines[0] == "Data status:"
    assert any("data servers [missing]" in line for line in lines)
    assert any("AAA bars [stale]" in line for line in lines)
    assert not any("account" in line for line in lines)
    assert lines[-1].endswith("do not fill the gap from memory.")
    assert text.count("lower confidence") == 1


@pytest.mark.parametrize("scope", ["meeting", "symbol"])
def test_render_empty_items_is_all_ok(scope: Literal["meeting", "symbol"]) -> None:
    assert render([DataStatus(scope=scope, symbol=None, items=[])]) == (
        "Data status: all sources answered."
    )


async def test_account_failure_never_carries_the_exception_text() -> None:
    class Leaky(FakeBroker):
        async def get_account(self) -> AccountInfo:
            raise BrokerGatewayError("account 0123456789 rejected")

    status = await meeting_status(
        servers=SERVERS,
        readonly=Leaky(),
        market=FakeMarket(),
        calendar=CALENDAR,
        now=NOW,
    )
    account = item(status, "account")
    assert account.state is SourceState.MISSING
    assert account.detail == "failed: BrokerGatewayError"
    assert "0123456789" not in account.detail


async def test_expected_servers_default_to_all_and_can_be_narrowed() -> None:
    sim = ("market-data", "fundamentals", "news", "risk-status")
    narrowed = await meeting_status(
        servers=sim,
        readonly=FakeBroker(),
        market=FakeMarket(),
        calendar=CALENDAR,
        now=NOW,
        expected_servers=sim,
    )
    assert item(narrowed, "data servers").state is SourceState.OK
    assert item(narrowed, "data servers").detail == "all 4 running"
    default = await meeting_status(
        servers=sim,
        readonly=FakeBroker(),
        market=FakeMarket(),
        calendar=CALENDAR,
        now=NOW,
    )
    assert item(default, "data servers").detail == "not running: social"


async def test_skipped_sources_are_missing_without_being_called() -> None:
    news = CountingNews()
    status = await symbol_status(
        "AAA",
        readonly=FakeBroker(),
        market=FakeMarket(),
        news=cast(Client, news),
        fundamentals=earnings_client("2026-12-30"),
        calendar=CALENDAR,
        now=NOW,
        skip={"news"},
    )
    assert news.calls == 0
    assert item(status, "news").state is SourceState.MISSING
    assert item(status, "news").detail == "skipped: timed out earlier in this meeting"
    assert item(status, "bars").state is SourceState.OK
