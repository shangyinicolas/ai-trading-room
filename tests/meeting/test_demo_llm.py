"""The scripted demo: grounded claims from fetched data, a buy or a hold."""

from pathlib import Path

import pytest
from mcp.client import Client

from mcp_servers.data.servers import build_market_data_server
from meeting.demo_llm import DemoLlm
from meeting.events import EventType
from meeting.toolbox import Toolbox
from tests.data.test_servers import FakeBreadth, FakeQuotes
from tests.meeting.harness import meeting_harness, of_type


@pytest.mark.parametrize(("data_up", "rating"), [(True, "buy"), (False, "hold")])
async def test_demo_meeting(tmp_path: Path, data_up: bool, rating: str) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(data_up), FakeBreadth())) as market,
    ):
        grounded = h.meetings.meetings["premarket"].model_copy(
            update={"require_grounded_reports": True}
        )
        ctx = h.context(
            "m-1",
            "premarket",
            DemoLlm(),
            kind_config=grounded,
            toolbox=Toolbox({"market-data": market}),
        )
        events = await h.run(ctx, ["NVDA"])
    speeches = of_type(events, EventType.SPEECH)
    said = {e.sender: str(e.content.get("text")) for e in speeches}
    assert ("above the 50-day average" in said.get("technical_analyst", "")) is data_up
    bull = [e.content["text"] for e in speeches if e.sender == "bull_researcher"]
    assert len(bull) == len(set(bull)) == 2
    decisions = of_type(events, EventType.DECISION)
    assert decisions
    assert f"'rating': '{rating}'" in str(decisions[-1].content)
    assert not of_type(events, EventType.ERROR)
