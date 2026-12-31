"""The data status cards in a meeting: who sees them, probed once, recorded once."""

import asyncio
from datetime import date
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from mcp.client import Client

from meeting import status_card
from meeting.data_status import DataStatus, SourceState
from meeting.events import Event, EventType
from meeting.list_review import _messages  # pyright: ignore[reportPrivateUsage]
from meeting.status_card import (
    meeting_card,
    meeting_data_status,
    symbol_card,
    symbol_data_status,
)
from meeting.toolbox import Toolbox
from tests.meeting.harness import fake_llm, meeting_harness, of_type
from tests.meeting.test_data_status import FakeMarket


class CountingClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.calls = 0

    async def call_tool(self, tool: str, arguments: dict[str, Any]) -> Any:
        self.calls += 1
        return SimpleNamespace(is_error=False, structured_content=self.payload)


def toolbox(news: CountingClient, fundamentals: CountingClient) -> Toolbox:
    return Toolbox(
        {
            "news": cast(Client, news),
            "fundamentals": cast(Client, fundamentals),
        }
    )


def clients() -> tuple[CountingClient, CountingClient]:
    news = CountingClient(
        {"symbol": "NVDA", "items": [], "as_of": "2026-11-18T14:00:00+00:00"}
        | {"source": "moomoo"}
    )
    return news, CountingClient({"symbol": "NVDA", "next_earnings": None})


def stale_market() -> Any:
    return FakeMarket(last_bar=date(2020, 1, 2), breadth_date=date(2020, 1, 2))


def cards(llm: Any, role: str) -> list[str]:
    return [
        message
        for call in llm.calls
        if call.role_id == role
        for message in call.messages
        if "Data status" in message
    ]


def statuses(events: list[Event]) -> list[DataStatus]:
    return [
        DataStatus.model_validate(e.content)
        for e in of_type(events, EventType.DATA_STATUS)
    ]


async def test_manager_open_and_every_symbol_role_get_their_card(
    tmp_path: Path,
) -> None:
    news, fundamentals = clients()
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        ctx = h.context("m-1", "premarket", llm, toolbox=toolbox(news, fundamentals))
        ctx.market = stale_market()
        events = await h.run(ctx, ["NVDA"])
    (opening,) = [
        c
        for c in llm.calls
        if c.role_id == "manager" and c.messages[0].startswith("Open the")
    ]
    meeting_card_text = next(m for m in opening.messages if "Data status" in m)
    assert "data servers [missing]" in meeting_card_text
    assert "breadth [stale]" in meeting_card_text

    per_role = {
        role: cards(llm, role)
        for role in ("technical_analyst", "trader", "portfolio_manager")
    }
    for role, found in per_role.items():
        assert found, role
        assert "NVDA bars [stale]" in found[0], role
        assert "breadth [stale]" in found[0], role
    assert len({found[0] for found in per_role.values()}) == 1
    assert news.calls == 1
    assert fundamentals.calls == 1

    recorded = statuses(events)
    assert [(s.scope, s.symbol) for s in recorded] == [
        ("meeting", None),
        ("symbol", "NVDA"),
    ]
    (event,) = [e for e in of_type(events, EventType.DATA_STATUS) if e.symbol]
    assert event.sender == "system"
    assert {i.source for i in recorded[1].items} == {
        "bars",
        "quote",
        "news",
        "earnings",
    }


async def test_a_resumed_meeting_reuses_the_stored_status(tmp_path: Path) -> None:
    news, fundamentals = clients()
    async with meeting_harness(tmp_path) as h:
        ctx = h.context(
            "m-1", "premarket", fake_llm(), toolbox=toolbox(news, fundamentals)
        )
        ctx.market = stale_market()
        await h.run(ctx, ["NVDA"])
        first_meeting = await meeting_card(ctx)
        first_symbol = await symbol_card(ctx, "NVDA")
        probes = news.calls

        # A new context for the same meeting, as after a crash: nothing cached.
        again = h.context(
            "m-1", "premarket", fake_llm(), toolbox=toolbox(news, fundamentals)
        )
        again.market = FakeMarket()
        assert await meeting_card(again) == first_meeting
        assert await symbol_card(again, "NVDA") == first_symbol
        events = await h.store.events("m-1")
    assert news.calls == probes
    assert len(of_type(events, EventType.DATA_STATUS)) == 2


async def test_a_card_that_cannot_be_made_never_stops_the_meeting(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-1", "premarket", fake_llm())

        async def broken(*args: object, **kwargs: object) -> None:
            raise RuntimeError("boom")

        ctx.events.append = broken  # type: ignore[method-assign]
        assert await meeting_card(ctx) == []
        assert await symbol_card(ctx, "NVDA") == ""


async def test_no_market_data_means_bars_and_breadth_missing(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-1", "premarket", fake_llm())
        events = await h.run(ctx, ["NVDA"])
    meeting, symbol = statuses(events)
    states = {i.source: i.state for i in [*meeting.items, *symbol.items]}
    assert states["breadth"] is SourceState.MISSING
    assert states["bars"] is SourceState.MISSING


async def test_the_list_review_material_carries_the_meeting_card(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-1", "premarket", fake_llm())
        messages = await _messages(ctx, [("SPY", "index")], [])
    card = [m for m in messages if "Data status" in m]
    assert len(card) == 1
    assert "data servers [missing]" in card[0]


class HangingNews:
    def __init__(self) -> None:
        self.calls = 0

    async def call_tool(self, tool: str, arguments: dict[str, Any]) -> Any:
        self.calls += 1
        await asyncio.sleep(60)


async def test_a_source_that_timed_out_is_skipped_for_later_symbols(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        status_card,
        "symbol_status",
        partial(status_card.symbol_status, timeout_s=0.05),
    )
    news = HangingNews()
    _, fundamentals = clients()
    async with meeting_harness(tmp_path) as h:
        ctx = h.context(
            "m-1",
            "premarket",
            fake_llm(),
            toolbox=Toolbox(
                {
                    "news": cast(Client, news),
                    "fundamentals": cast(Client, fundamentals),
                }
            ),
        )
        first = await symbol_data_status(ctx, "AAA")
        second = await symbol_data_status(ctx, "BBB")
    assert news.calls == 1
    news_of = {
        s.symbol: next(i for i in s.items if i.source == "news")
        for s in (first, second)
    }
    assert news_of["AAA"].detail.startswith("no answer within")
    assert news_of["BBB"].state is SourceState.MISSING
    assert news_of["BBB"].detail == "skipped: timed out earlier in this meeting"
    assert ctx.timed_out_sources == {"news"}


async def test_the_meeting_card_expects_the_servers_the_context_names(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-1", "premarket", fake_llm())
        ctx.expected_servers = ()
        status = await meeting_data_status(ctx)
    servers = next(i for i in status.items if i.source == "data servers")
    assert servers.state is SourceState.OK
