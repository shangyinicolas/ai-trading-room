import asyncio
from pathlib import Path

from mcp.client import Client

from mcp_servers.data.servers import build_market_data_server
from meeting.events import EventType
from meeting.fake_llm import FakeLlm, ToolStep
from meeting.grounding import AnalystReport, Claim, verify_report
from meeting.toolbox import Toolbox, ToolOutcome
from tests.data.test_servers import FakeBreadth, FakeQuotes
from tests.meeting.harness import Harness, fake_llm, meeting_harness, of_type

# Call ids name the role, the stage scope and the utterance key.
CALL = "technical_analyst@02_analysts#0/report-1"


def _outcome(
    call_id: str, result: dict[str, object], is_error: bool = False
) -> ToolOutcome:
    return ToolOutcome(call_id, "market-data", "get_quote", {}, dict(result), is_error)


def _report(*claims: Claim) -> AnalystReport:
    return AnalystReport(view="bullish", claims=list(claims), data_gaps=[])


def test_verify_keeps_claims_citing_usable_results() -> None:
    verified = verify_report(
        _report(Claim(text="Price is 180", sources=["a-1"])),
        [_outcome("a-1", {"price_usd": "180"})],
    )
    assert [c.text for c in verified.claims] == ["Price is 180"]
    assert verified.dropped == ()


def test_verify_accepts_call_ids_copied_with_brackets() -> None:
    verified = verify_report(
        _report(
            Claim(text="Wrapped", sources=["[a-1]"]),
            Claim(text="Padded", sources=[" [a-1] ", "a-1"]),
            Claim(text="Wrong id", sources=["[zz-9]"]),
        ),
        [_outcome("a-1", {"price_usd": "180"})],
    )
    assert [c.text for c in verified.claims] == ["Wrapped", "Padded"]
    assert [c.sources for c in verified.claims] == [["a-1"], ["a-1", "a-1"]]
    assert [c.text for c in verified.dropped] == ["Wrong id"]


def test_verify_drops_unknown_ids_unavailable_data_and_uncited_claims() -> None:
    verified = verify_report(
        _report(
            Claim(text="Invented", sources=["zz-9"]),
            Claim(text="From an outage", sources=["a-2"]),
            Claim(text="No source", sources=[]),
            Claim(text="From an error", sources=["a-3"]),
        ),
        [
            _outcome("a-2", {"unavailable": True, "reason": "down"}),
            _outcome("a-3", {"error": "boom"}, is_error=True),
        ],
    )
    assert verified.claims == ()
    assert [c.text for c in verified.dropped] == [
        "Invented",
        "From an outage",
        "No source",
        "From an error",
    ]


def _grounded(h: Harness) -> object:
    return h.meetings.meetings["premarket"].model_copy(
        update={"require_grounded_reports": True}
    )


async def test_meeting_keeps_only_cited_claims(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        llm = fake_llm(
            technical_analyst=[
                ToolStep("market_data__get_quote", {"symbol": "NVDA"}),
                _report(
                    Claim(text="Price is 180", sources=[CALL]),
                    Claim(text="CEO resigned", sources=["made-up-1"]),
                ),
            ]
        )
        ctx = h.context(
            "m-1",
            "premarket",
            llm,
            kind_config=_grounded(h),  # type: ignore[arg-type]
            toolbox=Toolbox({"market-data": market}),
        )
        events = await h.run(ctx, ["NVDA"])
    report = next(
        e for e in of_type(events, EventType.SPEECH) if e.sender == "technical_analyst"
    )
    assert [c["text"] for c in report.content["claims"]] == ["Price is 180"]
    dropped = next(
        e for e in of_type(events, EventType.STATUS) if "dropped_claims" in e.content
    )
    assert dropped.content["dropped_claims"][0]["text"] == "CEO resigned"
    bull = next(c for c in llm.calls if c.role_id == "bull_researcher")
    joined = "\n".join(bull.messages)
    assert "Price is 180" in joined
    assert "CEO resigned" not in joined


async def test_all_claims_dropped_counts_as_absent(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        llm = fake_llm(
            technical_analyst=[
                ToolStep("market_data__get_quote", {"symbol": "NVDA"}),
                _report(Claim(text="Vibes", sources=[])),
            ]
        )
        ctx = h.context(
            "m-1",
            "premarket",
            llm,
            kind_config=_grounded(h),  # type: ignore[arg-type]
            toolbox=Toolbox({"market-data": market}),
        )
        events = await h.run(ctx, ["NVDA"])
    absences = [
        e for e in of_type(events, EventType.ABSENCE) if e.sender == "technical_analyst"
    ]
    assert absences
    assert "grounded" in absences[0].content["reason"]


async def test_analyst_without_data_tools_is_absent(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-1", "premarket", fake_llm(), kind_config=_grounded(h))  # type: ignore[arg-type]
        events = await h.run(ctx, ["NVDA"])
    absent = {e.sender for e in of_type(events, EventType.ABSENCE)}
    assert {"technical_analyst", "fundamentals_analyst", "news_analyst"} <= absent
    assert not [
        e for e in of_type(events, EventType.SPEECH) if e.sender == "technical_analyst"
    ]


class _HangsAfterOneTool(FakeLlm):
    async def gather(self, request, tools, max_rounds=6):  # type: ignore[no-untyped-def, override]
        if request.role_id != "technical_analyst":
            return await super().gather(request, tools, max_rounds)
        await tools.specs()
        await tools.call("market_data__get_quote", {"symbol": "NVDA"})
        await asyncio.sleep(60)
        raise AssertionError("not reached")


async def test_gather_timeout_keeps_partial_results(tmp_path: Path) -> None:
    async with (
        meeting_harness(tmp_path) as h,
        Client(build_market_data_server(FakeQuotes(), FakeBreadth())) as market,
    ):
        llm = _HangsAfterOneTool(
            {"technical_analyst": [_report(Claim(text="Price is 180", sources=[CALL]))]}
        )
        defaults = fake_llm()
        llm._defaults = defaults._defaults  # pyright: ignore[reportPrivateUsage]
        kind = _grounded(h).model_copy(update={"llm_timeout_s": 1})  # type: ignore[attr-defined]
        ctx = h.context(
            "m-1",
            "premarket",
            llm,
            kind_config=kind,
            toolbox=Toolbox({"market-data": market}),
        )
        events = await h.run(ctx, ["NVDA"])
    mine = [e for e in events if e.sender == "technical_analyst"]
    assert EventType.TOOL_RESULT in [e.type for e in mine]
    report = next(e for e in mine if e.type is EventType.SPEECH)
    assert [c["text"] for c in report.content["claims"]] == ["Price is 180"]


def test_a_kept_claim_keeps_its_stance() -> None:
    verified = verify_report(
        _report(
            Claim(text="Beat", sources=["a-1"], stance="bullish"),
            Claim(text="Heavy debt", sources=["a-1"], stance="bearish"),
            Claim(text="Due Friday", sources=["a-1"]),
        ),
        [_outcome("a-1", {"price_usd": "180"})],
    )
    assert [c.stance for c in verified.claims] == ["bullish", "bearish", "neutral"]
