"""Meeting-level stages after the opening may choose the day's symbols."""

from pathlib import Path
from typing import Any

import pytest

from meeting.config import (
    MeetingKindConfig,
    StageConfig,
    StageKind,
    UnsafeMeetingConfigError,
    validate_meeting_safety,
)
from meeting.events import EventType
from meeting.stages import STAGE_RUNNERS
from tests.meeting.harness import Harness, fake_llm, meeting_harness, of_type

OPEN = StageConfig(kind=StageKind.MANAGER_OPEN, roles=("manager",))
REVIEW = StageConfig(kind=StageKind.LIST_REVIEW, roles=("research_manager",))
ANALYSTS = StageConfig(kind=StageKind.ANALYSTS, roles=("technical_analyst",))
CLOSE = StageConfig(kind=StageKind.MANAGER_CLOSE, roles=("manager",))


def _kind(h: Harness, *stages: StageConfig) -> MeetingKindConfig:
    return h.meetings.meetings["premarket"].model_copy(update={"stages": stages})


def _stages(events: list[Any]) -> list[str]:
    return [e.content["stage"] for e in of_type(events, EventType.STATUS)]


@pytest.fixture
def review_returns(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    picked: list[list[str]] = [["NVDA"]]

    async def fake_review(ctx: Any, stage: Any, state: Any) -> dict[str, Any]:
        return {"symbols": picked[0]}

    monkeypatch.setitem(STAGE_RUNNERS, StageKind.LIST_REVIEW, fake_review)
    return picked


async def test_stage_after_open_sets_the_symbols(
    tmp_path: Path, review_returns: list[list[str]]
) -> None:
    async with meeting_harness(tmp_path) as h:
        kind = _kind(h, OPEN, REVIEW, ANALYSTS, CLOSE)
        events = await h.run(
            h.context("m-1", "premarket", fake_llm(), kind_config=kind), []
        )
    assert _stages(events) == [
        "manager_open",
        "list_review",
        "analysts",
        "manager_close",
    ]
    assert {e.symbol for e in of_type(events, EventType.STATUS)} >= {"NVDA"}


async def test_no_symbols_goes_straight_to_close(
    tmp_path: Path, review_returns: list[list[str]]
) -> None:
    review_returns[0] = []
    async with meeting_harness(tmp_path) as h:
        kind = _kind(h, OPEN, REVIEW, ANALYSTS, CLOSE)
        events = await h.run(
            h.context("m-1", "premarket", fake_llm(), kind_config=kind), []
        )
    assert _stages(events) == ["manager_open", "list_review", "manager_close"]


async def test_open_without_symbols_does_not_crash(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        kind = _kind(h, OPEN, ANALYSTS, CLOSE)
        events = await h.run(
            h.context("m-1", "premarket", fake_llm(), kind_config=kind), []
        )
    assert _stages(events) == ["manager_open", "manager_close"]


async def test_list_review_must_follow_the_opening(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        kind = _kind(h, OPEN, ANALYSTS, REVIEW, CLOSE)
        meetings = h.meetings.model_copy(update={"meetings": {"premarket": kind}})
        with pytest.raises(UnsafeMeetingConfigError, match="list_review"):
            validate_meeting_safety(meetings, h.roles)


async def test_store_updates_meeting_symbols(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.run(
            h.context(
                "m-1", "premarket", fake_llm(), kind_config=_kind(h, OPEN, CLOSE)
            ),
            [],
        )
        await h.store.set_meeting_symbols("m-1", ["XLE", "XOM"])
        record = await h.store.get_meeting("m-1")
    assert record is not None
    assert record.symbols == ("XLE", "XOM")
