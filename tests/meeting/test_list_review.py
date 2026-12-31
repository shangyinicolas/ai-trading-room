"""The pre-market list review: validated edits, today's symbols, resume safety."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from mcp_servers.data.models import Bar, Bars, Unavailable
from meeting.config import StageConfig, StageKind
from meeting.decisions import TradeDecision, hold_decision
from meeting.events import EventType
from meeting.list_review import (
    ListItem,
    ListReview,
    MorePicks,
    _messages,  # pyright: ignore[reportPrivateUsage]
    accept_more,
    apply_review,
    entry_line,
    refusal_lines,
    remaining_candidates,
)
from tests.meeting.harness import Harness, buy, fake_llm, meeting_harness, of_type
from universe.consideration import ListAction, current_list

POOL = {"SPY", "QQQ", "XLK", "XOM", "CVX", "GE", "CAT"}


def item(symbol: str) -> ListItem:
    return ListItem(symbol=symbol, reason=f"why {symbol}")


def test_apply_review_validates_everything() -> None:
    out = apply_review(
        ListReview(
            adds=[item(s) for s in ("XOM", "TINY", "SPY", "CVX", "GE", "CAT")],
            removes=[item("XLK"), item("NOPE")],
            picks=[item("XOM"), item("XLK"), item("SPY")],
        ),
        current=["SPY", "QQQ", "XLK"],
        pool=POOL,
        held=["AAPL"],
    )
    assert [a.symbol for a in out.adds] == ["XOM", "CVX", "GE"]
    assert [r.symbol for r in out.removes] == ["XLK"]
    assert [p.symbol for p in out.picks] == ["XOM", "SPY", "QQQ"]
    assert out.symbols == ("AAPL", "XOM", "SPY", "QQQ")
    reasons = {(i.symbol, why) for i, why in out.dropped}
    assert ("TINY", "not in pool") in reasons
    assert ("SPY", "already listed") in reasons
    assert ("CAT", "over the limit of 3") in reasons
    assert ("NOPE", "not on the list") in reasons
    assert ("XLK", "not on the list") in reasons  # removed, so it cannot be picked


def test_picks_capped_at_five_and_holdings_first_without_duplicates() -> None:
    current = ["SPY", "QQQ", "XLK", "XOM", "CVX", "GE", "CAT"]
    out = apply_review(
        ListReview(adds=[], removes=[], picks=[item(s) for s in current]),
        current=current,
        pool=POOL,
        held=["XOM", "ZZZ"],
    )
    assert [p.symbol for p in out.picks] == current[:5]
    assert out.symbols == ("XOM", "ZZZ", "SPY", "QQQ", "XLK", "CVX")
    assert ("GE", "over the limit of 5") in {(i.symbol, w) for i, w in out.dropped}


def test_empty_list_and_no_holdings_gives_no_symbols() -> None:
    out = apply_review(ListReview(adds=[], removes=[], picks=[]), [], POOL, [])
    assert out.symbols == ()


def test_held_symbol_outside_the_pool_is_still_analysed() -> None:
    out = apply_review(
        ListReview(adds=[], removes=[], picks=[]), ["SPY"], POOL, ["OLD"]
    )
    assert out.symbols == ("OLD", "SPY")


REVIEW_KIND = (
    StageConfig(kind=StageKind.MANAGER_OPEN, roles=("manager",)),
    StageConfig(kind=StageKind.LIST_REVIEW, roles=("research_manager",)),
    StageConfig(kind=StageKind.MANAGER_CLOSE, roles=("manager",)),
)


async def _seed(h: Harness) -> None:
    await h.store.seed_list(
        [("SPY", "index"), ("QQQ", "index"), ("XLK", "tech"), ("NVDA", "chips")],
        h.clock.now(),
    )


def _kind(h: Harness):
    return h.meetings.meetings["premarket"].model_copy(update={"stages": REVIEW_KIND})


async def test_review_applies_changes_and_sets_symbols(tmp_path: Path) -> None:
    review = ListReview(
        adds=[item("XOM"), item("ZZZZ")],
        removes=[item("XLK")],
        picks=[item("XOM"), item("NVDA")],
    )
    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        llm = fake_llm(research_manager=[review])
        events = await h.run(
            h.context("m-1", "premarket", llm, kind_config=_kind(h)), []
        )
        changes = await h.store.list_changes()
        record = await h.store.get_meeting("m-1")
    assert [e.symbol for e in current_list(changes)] == ["SPY", "QQQ", "NVDA", "XOM"]
    assert {c.source for c in changes[-2:]} == {"meeting:m-1"}
    assert {(c.symbol, c.action) for c in changes[-2:]} == {
        ("XOM", ListAction.ADD),
        ("XLK", ListAction.REMOVE),
    }
    assert record is not None
    assert record.symbols == ("XOM", "NVDA", "SPY")
    (event,) = of_type(events, EventType.LIST_REVIEW)
    assert [a["symbol"] for a in event.content["adds"]] == ["XOM"]
    assert event.content["symbols"] == ["XOM", "NVDA", "SPY"]
    assert {
        "symbol": "ZZZZ",
        "reason": "why ZZZZ",
        "why": "not in pool",
    } in event.content["dropped"]


async def test_review_failure_keeps_list_and_uses_first_three(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        llm = fake_llm(research_manager=[ValueError("bad"), ValueError("bad")])
        events = await h.run(
            h.context("m-1", "premarket", llm, kind_config=_kind(h)), []
        )
        changes = await h.store.list_changes()
        record = await h.store.get_meeting("m-1")
    assert len(changes) == 4
    assert record is not None
    assert record.symbols == ("SPY", "QQQ", "XLK")
    assert of_type(events, EventType.ERROR)


async def test_review_is_not_applied_twice_on_resume(tmp_path: Path) -> None:
    from meeting.list_review import run_list_review
    from meeting.stages import MeetingState

    review = ListReview(adds=[item("XOM")], removes=[], picks=[item("XOM")])
    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        llm = fake_llm(research_manager=[review, review])
        ctx = h.context("m-1", "premarket", llm, kind_config=_kind(h))
        ctx.scope = "01_list_review#0"
        state = MeetingState(
            meeting_id="m-1", symbols=[], symbol_index=0, work={}, notes=[]
        )
        first = await run_list_review(ctx, REVIEW_KIND[1], state)
        again = await run_list_review(ctx, REVIEW_KIND[1], state)
        changes = await h.store.list_changes()
    assert first == again
    assert sum(1 for c in changes if c.source == "meeting:m-1") == 1


async def test_meeting_started_with_symbols_skips_the_review(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        llm = fake_llm()
        events = await h.run(
            h.context("m-1", "premarket", llm, kind_config=_kind(h)), ["NVDA"]
        )
        changes = await h.store.list_changes()
    assert not of_type(events, EventType.LIST_REVIEW)
    assert not of_type(events, EventType.ERROR)
    assert len(changes) == 4


def test_out_of_pool_symbol_on_the_list_is_not_picked_or_filled() -> None:
    out = apply_review(
        ListReview(adds=[], removes=[], picks=[item("OLD")]),
        current=["OLD", "SPY", "QQQ", "XLK"],
        pool=POOL,
        held=[],
    )
    assert out.symbols == ("SPY", "QQQ", "XLK")
    assert ("OLD", "not in pool") in {(i.symbol, w) for i, w in out.dropped}


async def test_account_failure_is_retried_then_reported(tmp_path: Path) -> None:
    from meeting.broker_gateway import BrokerGatewayError

    class Flaky:
        def __init__(self, inner: object, failures: int) -> None:
            self.inner = inner
            self.failures = failures

        async def get_account(self) -> object:
            if self.failures:
                self.failures -= 1
                raise BrokerGatewayError("gateway down")
            return await self.inner.get_account()  # type: ignore[attr-defined]

        def __getattr__(self, name: str) -> object:
            return getattr(self.inner, name)

    review = ListReview(adds=[], removes=[], picks=[item("SPY")])
    # The data status probe and the opening each read the account before the
    # review does.
    for failures, expect_error in ((3, False), (4, True)):
        async with meeting_harness(tmp_path / str(failures)) as h:
            await _seed(h)
            ctx = h.context(
                "m-1",
                "premarket",
                fake_llm(research_manager=[review]),
                kind_config=_kind(h),
            )
            ctx.readonly = Flaky(h.readonly, failures)  # type: ignore[assignment]
            events = await h.run(ctx, [])
        errors = [
            e for e in of_type(events, EventType.ERROR) if "holdings" in str(e.content)
        ]
        assert bool(errors) is expect_error


# --- entry position and news in the review's material ----------------------------


def _bars(closes: list[int], *, symbol: str = "AAA") -> Bars:
    start = date(2026, 1, 1)
    return Bars(
        symbol=symbol,
        bars=tuple(
            Bar(
                day=start + timedelta(days=i),
                open_usd=Decimal(c),
                high_usd=Decimal(c) + 1,
                low_usd=Decimal(c) - 1,
                close_usd=Decimal(c),
                volume=1000,
            )
            for i, c in enumerate(closes)
        ),
        as_of=datetime(2026, 12, 8, tzinfo=UTC),
        source="yfinance",
    )


def test_entry_line_flags_a_stretched_symbol() -> None:
    line = entry_line("AAA", _bars([100] * 40 + [*range(100, 140)]))
    assert line.startswith("- AAA: price 139.00;")
    assert "vs SMA20 +" in line
    assert "20d return +" in line
    assert "room to 20d high +0.7%" in line


def test_entry_line_shows_a_pullback() -> None:
    closes = [*range(100, 160), 150, 148, 147, 146, 147]
    line = entry_line("BBB", _bars(closes, symbol="BBB"))
    assert "vs SMA20 -" in line
    assert "room to 20d high +" in line


def test_entry_line_without_data() -> None:
    assert entry_line("CCC", Unavailable(reason="x", source="t")) == (
        "- CCC: no price data"
    )
    assert entry_line("CCC", _bars([])) == "- CCC: no price data"


class _Market:
    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        if symbol == "NODATA":
            return Unavailable(reason="none", source="yfinance")
        return _bars([100] * 40 + [*range(100, 140)], symbol=symbol)

    async def breadth(self) -> Unavailable:
        return Unavailable(reason="none", source="yfinance")


async def test_review_material_has_entry_position_and_the_news(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-2", "premarket", fake_llm(), kind_config=_kind(h))
        ctx.market = _Market()
        ctx.briefing_lines = ["News since the last meeting: NVDA probe (score 8)"]
        messages = await _messages(ctx, [("SPY", "index"), ("NODATA", "x")], [])
    text = "\n".join(messages)
    assert "Entry position of each listed symbol" in text
    assert "- SPY: price 139.00;" in text
    assert "- NODATA: no price data" in text
    assert messages[-1] == "News since the last meeting: NVDA probe (score 8)"


# --- later rounds: choose again while nothing has passed ---------------------------


def test_accept_more_allows_only_remaining_symbols_once_each() -> None:
    accepted, dropped = accept_more(
        MorePicks(picks=[item(s) for s in ("XOM", "XOM", "ZZZ", "CVX", "GE", "CAT")]),
        ["XOM", "CVX", "GE", "CAT", "SPY"],
    )
    assert [a.symbol for a in accepted] == ["XOM", "CVX", "GE", "CAT"]
    assert {(i.symbol, why) for i, why in dropped} == {
        ("ZZZ", "not among the remaining candidates")
    }


def test_remaining_candidates_keep_list_order_and_skip_analysed() -> None:
    assert remaining_candidates(
        ["SPY", "QQQ", "XLK", "OLD"], {"SPY", "QQQ", "XLK"}, ["QQQ"]
    ) == ["SPY", "XLK"]


def _rounds_llm(*, buy_spy: bool = False):
    llm = fake_llm()
    llm.set_default(
        ListReview,
        lambda request: ListReview(
            adds=[], removes=[], picks=[item("SPY"), item("QQQ"), item("XLK")]
        ),
    )
    llm.set_default(MorePicks, lambda request: MorePicks(picks=[item("NVDA")]))
    if buy_spy:
        llm.set_default(
            TradeDecision,
            lambda request: (
                buy("SPY", "0.05")
                if request.symbol == "SPY"
                else hold_decision(request.symbol or "?", "hold")
            ),
        )
    return llm


async def _run_rounds(tmp_path: Path, rounds: int, *, buy_spy: bool = False):
    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        kind = h.meetings.meetings["premarket"].model_copy(
            update={"max_list_rounds": rounds}
        )
        events = await h.run(
            h.context(
                "m-r", "premarket", _rounds_llm(buy_spy=buy_spy), kind_config=kind
            ),
            [],
        )
        record = await h.store.get_meeting("m-r")
    assert record is not None
    return record.symbols, events


async def test_rounds_continue_when_nothing_is_opened(tmp_path: Path) -> None:
    symbols, events = await _run_rounds(tmp_path, 2)
    assert symbols == ("SPY", "QQQ", "XLK", "NVDA")
    reviews = of_type(events, EventType.LIST_REVIEW)
    assert [e.content.get("round") for e in reviews] == [None, 2]
    assert reviews[1].content["added"] == ["NVDA"]


async def test_one_round_is_the_old_behaviour(tmp_path: Path) -> None:
    symbols, events = await _run_rounds(tmp_path, 1)
    assert symbols == ("SPY", "QQQ", "XLK")
    assert len(of_type(events, EventType.LIST_REVIEW)) == 1


async def test_no_next_round_once_a_symbol_is_opened(tmp_path: Path) -> None:
    symbols, events = await _run_rounds(tmp_path, 3, buy_spy=True)
    assert symbols == ("SPY", "QQQ", "XLK")
    assert len(of_type(events, EventType.LIST_REVIEW)) == 1


def test_refusal_lines_name_symbols_refused_repeatedly_and_still_listed() -> None:
    history = [
        [("XLU", "hold", "ratio 0.8"), ("XLV", "buy", "ok"), ("OLD", "hold", "x")],
        [("XLU", "hold", "older reason"), ("XLV", "hold", "no")],
        [("XLU", "sell", "again")],
    ]
    lines = refusal_lines(history, {"XLU", "XLV"})
    text = "\n".join(lines)
    assert "- XLU: refused in 3 of the last 3 meetings; latest: ratio 0.8" in text
    assert "XLV" not in text  # refused once, opened once
    assert "OLD" not in text  # no longer on the list


def test_no_repeated_refusals_gives_no_lines() -> None:
    assert refusal_lines([[("XLU", "hold", "x")], [("XLU", "buy", "y")]], {"XLU"}) == []
    assert refusal_lines([], {"XLU"}) == []


async def test_rounds_stop_only_at_the_goal(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        kind = h.meetings.meetings["premarket"].model_copy(
            update={"max_list_rounds": 3, "list_pass_goal": 2}
        )
        events = await h.run(
            h.context("m-g", "premarket", _rounds_llm(buy_spy=True), kind_config=kind),
            [],
        )
        record = await h.store.get_meeting("m-g")
    assert record is not None
    assert record.symbols == ("SPY", "QQQ", "XLK", "NVDA")  # one buy is not enough
    assert [e.content.get("round") for e in of_type(events, EventType.LIST_REVIEW)] == [
        None,
        2,
    ]


async def test_review_naming_none_does_not_end_the_rounds(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        llm = _rounds_llm()
        llm.set_default(MorePicks, lambda request: MorePicks(picks=[]))
        kind = h.meetings.meetings["premarket"].model_copy(
            update={"max_list_rounds": 2}
        )
        events = await h.run(h.context("m-n", "premarket", llm, kind_config=kind), [])
        record = await h.store.get_meeting("m-n")
    assert record is not None
    assert len(record.symbols) > 3  # the next list symbols were taken
    reviews = of_type(events, EventType.LIST_REVIEW)
    assert reviews[1].content["added"] == list(record.symbols[3:])


async def test_pick_reason_reaches_the_briefing_and_benchmarks_are_not_fillers(
    tmp_path: Path,
) -> None:
    from meeting.stages import pick_reason

    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        llm = _rounds_llm()
        llm.set_default(MorePicks, lambda request: MorePicks(picks=[]))
        llm.set_default(
            ListReview,
            lambda request: ListReview(
                adds=[],
                removes=[],
                picks=[ListItem(symbol="XLK", reason="earnings beat")],
            ),
        )
        kind = h.meetings.meetings["premarket"].model_copy(
            update={"max_list_rounds": 2}
        )
        ctx = h.context("m-b", "premarket", llm, kind_config=kind)
        await h.run(ctx, [])
        reason = await pick_reason(ctx, "XLK")
        other = await pick_reason(ctx, "ZZZ")
        record = await h.store.get_meeting("m-b")
    assert "earnings beat" in reason
    assert other == ""
    assert record is not None
    assert record.symbols[-1] == "NVDA"  # the filler is a stock, not SPY or QQQ


class _LeaderMarket:
    """AAA rallies 20% over 20 days; SPY is flat."""

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        if symbol == "SPY":
            return _bars([100] * 80, symbol="SPY")
        return _bars([100] * 60 + [*range(101, 121)], symbol=symbol)

    async def breadth(self) -> Unavailable:
        return Unavailable(reason="none", source="yfinance")


async def test_briefing_gives_the_plan_and_relative_strength(tmp_path: Path) -> None:
    from meeting.stages import briefing

    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-rs", "premarket", fake_llm(), kind_config=_kind(h))
        ctx.market = _LeaderMarket()
        text = await briefing(ctx, "AAA")
    assert "Entry plan, computed from daily bars:" in text
    assert "relative strength +20.0 points" in text


async def test_briefing_recalls_earlier_decisions_with_the_move_since(
    tmp_path: Path,
) -> None:
    from datetime import UTC, datetime

    from meeting.stages import briefing

    async with meeting_harness(tmp_path) as h:
        await h.store.save_decision(
            decision_id="old:AAA",
            meeting_id="old",
            symbol="AAA",
            content={
                "final": {
                    "rating": "hold",
                    "target_weight_pct": "0",
                    "rationale": "wait for a pullback to 273",
                }
            },
            at=datetime(2026, 2, 1, tzinfo=UTC),
        )
        ctx = h.context("m-hist", "premarket", fake_llm(), kind_config=_kind(h))
        ctx.market = _LeaderMarket()
        text = await briefing(ctx, "AAA")
        quiet = await briefing(ctx, "ZZZ")
    assert "Earlier meetings on this symbol" in text
    assert "hold at weight 0, price +20.0% since" in text
    assert "wait for a pullback to 273" in text
    assert "Earlier meetings" not in quiet


class _SlowModel:
    """Times out every list review sent to ``down``, as a slow provider."""

    def __init__(self, inner: object, down: str) -> None:
        self._inner = inner
        self.down = down
        self.models: list[str] = []

    async def structured(self, request: object, schema: type) -> object:
        model = request.model  # type: ignore[attr-defined]
        if schema is ListReview:
            self.models.append(model)
            if model == self.down:
                raise TimeoutError
        return await self._inner.structured(request, schema)  # type: ignore[attr-defined]

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


async def test_review_falls_back_to_a_backup_model(tmp_path: Path) -> None:
    from meeting.config import RecoveryConfig, RecoveryRule, RecoveryRules

    review = ListReview(adds=[], removes=[], picks=[item("NVDA")])
    async with meeting_harness(tmp_path) as h:
        await _seed(h)
        own = h.roles.get("research_manager").model
        assert own is not None
        llm = _SlowModel(fake_llm(research_manager=[review]), own)
        ctx = h.context(
            "m-1",
            "premarket",
            llm,  # type: ignore[arg-type]
            kind_config=_kind(h),
        )
        quick = RecoveryRule(retries=1, wait_s=0)
        ctx.recovery = RecoveryConfig(
            rules=RecoveryRules(
                timeout=quick,
                rate_limit=quick,
                overloaded=quick,
                connection=quick,
                bad_answer=quick,
            ),
            fallback_models=["gpt-6-luna"],
        )
        events = await h.run(ctx, [])
        record = await h.store.get_meeting("m-1")
    assert llm.models == [own, own, "gpt-6-luna"]
    assert record is not None
    assert record.symbols[0] == "NVDA"
    assert not [
        e for e in of_type(events, EventType.ERROR) if "list review" in str(e.content)
    ]
