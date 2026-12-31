"""The holding fake LLM demos a whole meeting at no cost."""

from decimal import Decimal
from pathlib import Path

from mcp.client import Client

from mcp_servers.data.servers import build_market_data_server
from meeting.events import EventType
from meeting.fake_llm import holding_fake_llm
from meeting.list_review import ListReview
from meeting.llm import LlmRequest
from meeting.toolbox import Toolbox
from tests.data.test_servers import FakeBreadth, FakeQuotes
from tests.meeting.harness import meeting_harness, of_type


async def test_holding_fake_analyst_report_survives_grounding(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        grounded = h.meetings.meetings["premarket"].model_copy(
            update={"require_grounded_reports": True}
        )
        ctx = h.context(
            "m-1",
            "premarket",
            holding_fake_llm(),
            kind_config=grounded,
            toolbox=Toolbox({"market-data": market}),
        )
        events = await h.run(ctx, ["NVDA"])
        usd, aud = await h.store.llm_cost_totals("m-1")
    reports = [
        e
        for e in of_type(events, EventType.SPEECH)
        if e.sender == "technical_analyst" and e.content.get("grounded")
    ]
    assert len(reports) == 1
    assert not [
        e for e in of_type(events, EventType.ABSENCE) if e.sender == "technical_analyst"
    ]
    assert (usd, aud) == (Decimal(0), Decimal(0))


async def test_fake_list_review_picks_first_three() -> None:
    request = LlmRequest(
        role_id="research_manager",
        model="m",
        system="s",
        messages=["intro", "Current list: SPY, QQQ, XLE, XOM", "more"],
    )
    review, usage = await holding_fake_llm().structured(request, ListReview)
    assert [p.symbol for p in review.picks] == ["SPY", "QQQ", "XLE"]
    assert (review.adds, review.removes) == ([], [])
    assert (usage.input_tokens, usage.output_tokens) == (0, 0)
