"""A failed role call is retried by reason; what stays missing is recorded with its
code and attempts, and a key or balance problem reaches the alerts."""

from pathlib import Path

import anthropic
import httpx2
from pydantic import BaseModel

from meeting import stages
from meeting.breaker import ProviderPaused
from meeting.config import RecoveryConfig, RecoveryRule, RecoveryRules
from meeting.decisions import Rating, TradeDecision
from meeting.events import EventType
from meeting.llm import LlmRequest, Usage
from meeting.recovery import Reason
from tests.meeting.harness import fake_llm, meeting_harness, of_type

_REQUEST = httpx2.Request("POST", "https://example.invalid/v1/messages")


def _status(code: int) -> anthropic.APIStatusError:
    response = httpx2.Response(code, request=_REQUEST)
    return anthropic.APIStatusError("denied", response=response, body=None)


class Alerts:
    def __init__(self) -> None:
        self.seen: list[tuple[str | None, Reason]] = []

    async def provider_failed(self, provider: str | None, reason: Reason) -> None:
        self.seen.append((provider, reason))


class BrokenAlerts:
    async def provider_failed(self, provider: str | None, reason: Reason) -> None:
        raise RuntimeError("push channel down")


async def test_an_auth_failure_is_not_retried_and_alerts(tmp_path: Path) -> None:
    alerts = Alerts()
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(news_analyst=[_status(401), _status(401)])
        ctx = h.context("m-1", "premarket", llm)
        ctx.alerts = alerts
        events = await h.run(ctx, ["NVDA"])
    (absence,) = of_type(events, EventType.ABSENCE)
    assert absence.content["code"] == "auth"
    assert absence.content["reason"] == "APIStatusError"
    assert "denied" not in str(absence.content)
    assert absence.content["attempts"] == 1
    assert sum(1 for c in llm.calls if c.role_id == "news_analyst") == 1
    assert (None, Reason.AUTH) in alerts.seen


async def test_a_failing_alert_never_stops_the_meeting(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(news_analyst=[_status(401)])
        ctx = h.context("m-1", "premarket", llm)
        ctx.alerts = BrokenAlerts()
        events = await h.run(ctx, ["NVDA"])
    assert of_type(events, EventType.ABSENCE)
    assert of_type(events, EventType.SPEECH)


async def test_an_empty_answer_counts_as_a_bad_answer_and_is_retried(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(news_analyst=["", "a real note"])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    assert of_type(events, EventType.ABSENCE) == []
    notes = [e for e in of_type(events, EventType.SPEECH) if e.sender == "news_analyst"]
    assert notes[0].content["text"] == "a real note"


async def test_disabled_recovery_keeps_todays_behaviour(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(news_analyst=[TimeoutError("slow")])
        ctx = h.context("m-1", "premarket", llm)
        ctx.recovery = RecoveryConfig(enabled=False)
        events = await h.run(ctx, ["NVDA"])
    (absence,) = of_type(events, EventType.ABSENCE)
    assert absence.content["attempts"] == 1
    assert sum(1 for c in llm.calls if c.role_id == "news_analyst") == 1


async def test_the_stored_conclusion_lists_the_absence_written_by_code(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            news_analyst=[TimeoutError("slow"), TimeoutError("slower")],
        )
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        stored = await h.store.conclusion("m-1")
    assert stored is not None
    assert stored["absences"] == [
        {"role": "news_analyst", "symbol": "NVDA", "code": "timeout", "attempts": 2}
    ]


class DownModels:
    """A fake LLM whose speech fails for chosen models, as a provider outage."""

    def __init__(self, inner: object, down: set[str], error: Exception) -> None:
        self._inner = inner
        self.down = down
        self.error = error
        self.models: list[str] = []

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        self.models.append(request.model)
        if request.model in self.down:
            raise self.error
        return await self._inner.speak(request)  # type: ignore[attr-defined, no-any-return]

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


def _backup_ctx(h: object, llm: object, **recovery: object) -> object:
    ctx = h.context("m-1", "premarket", llm)  # type: ignore[attr-defined]
    quick = RecoveryRule(retries=1, wait_s=0)
    rules = RecoveryRules(
        timeout=quick,
        rate_limit=quick,
        overloaded=quick,
        connection=quick,
        bad_answer=quick,
    )
    ctx.recovery = RecoveryConfig(rules=rules, **recovery)  # type: ignore[arg-type]
    return ctx


async def test_a_backup_model_from_another_provider_saves_the_call(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5"}, _status(529))
        ctx = _backup_ctx(h, llm, fallback_models=["gpt-6-luna"])
        events = await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
    assert of_type(events, EventType.ABSENCE) == []
    notes = [e for e in of_type(events, EventType.SPEECH) if e.sender == "news_analyst"]
    assert notes[0].content["fallback_model"] == "gpt-6-luna"
    assert "gpt-6-luna" in llm.models


async def test_no_backup_is_set_by_default(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5"}, _status(529))
        ctx = _backup_ctx(h, llm)
        events = await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
    assert any(e.sender == "news_analyst" for e in of_type(events, EventType.ABSENCE))
    assert "gpt-6-luna" not in llm.models


async def test_a_backup_on_the_same_provider_is_not_tried(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5"}, _status(529))
        ctx = _backup_ctx(h, llm, fallback_models=["claude-sonnet-5-5"])
        events = await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
    assert any(e.sender == "news_analyst" for e in of_type(events, EventType.ABSENCE))


async def test_a_bad_answer_does_not_switch_models(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5"}, ValueError("garbled"))
        ctx = _backup_ctx(h, llm, fallback_models=["gpt-6-luna"])
        await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
    assert "gpt-6-luna" not in llm.models


async def test_a_rejected_key_still_alerts_when_the_backup_saves_the_call(
    tmp_path: Path,
) -> None:
    alerts = Alerts()
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5"}, _status(401))
        ctx = _backup_ctx(h, llm, fallback_models=["gpt-6-luna"])
        ctx.alerts = alerts  # type: ignore[attr-defined]
        events = await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
    assert of_type(events, EventType.ABSENCE) == []
    assert (None, Reason.AUTH) in alerts.seen


async def test_a_missing_backup_key_ends_as_the_first_failure(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5", "gpt-6-luna"}, _status(529))
        ctx = _backup_ctx(h, llm, fallback_models=["gpt-6-luna"])
        events = await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
    absence = next(
        e for e in of_type(events, EventType.ABSENCE) if e.sender == "news_analyst"
    )
    assert absence.content["code"] == "overloaded"


async def test_the_chain_moves_on_to_the_next_available_model(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5", "gpt-6-luna"}, _status(529))
        ctx = _backup_ctx(h, llm, fallback_models=["gpt-6-luna", "deepseek-flash"])
        events = await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
    assert of_type(events, EventType.ABSENCE) == []
    notes = [e for e in of_type(events, EventType.SPEECH) if e.sender == "news_analyst"]
    assert notes[0].content["fallback_model"] == "deepseek-flash"
    assert llm.models.index("gpt-6-luna") < llm.models.index("deepseek-flash")


async def test_a_model_whose_provider_has_no_key_is_skipped(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5"}, _status(529))
        ctx = _backup_ctx(h, llm, fallback_models=["gpt-6-luna", "deepseek-flash"])
        ctx.available_providers = lambda: frozenset({"anthropic", "deepseek"})  # type: ignore[attr-defined]
        events = await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
    notes = [e for e in of_type(events, EventType.SPEECH) if e.sender == "news_analyst"]
    assert notes[0].content["fallback_model"] == "deepseek-flash"
    assert "gpt-6-luna" not in llm.models


async def test_the_stored_conclusion_lists_which_backup_answered(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = DownModels(fake_llm(), {"claude-haiku-5-5"}, _status(529))
        ctx = _backup_ctx(h, llm, fallback_models=["gpt-6-luna"])
        await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
        stored = await h.store.conclusion("m-1")
    assert stored is not None
    assert {"role": "news_analyst", "model": "gpt-6-luna"} in stored["switches"]


class DownStructured:
    """A fake LLM whose structured answers fail for chosen models."""

    def __init__(self, inner: object, down: set[str], error: Exception) -> None:
        self._inner = inner
        self.down = down
        self.error = error
        self.asked: list[tuple[str, str]] = []

    async def structured(
        self, request: LlmRequest, schema: type[BaseModel]
    ) -> tuple[BaseModel, Usage]:
        self.asked.append((request.role_id, request.model))
        if request.model in self.down:
            raise self.error
        return await self._inner.structured(request, schema)  # type: ignore[attr-defined, no-any-return]

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


async def test_the_trader_decides_on_a_backup_when_its_provider_is_paused(
    tmp_path: Path,
) -> None:
    paused = ProviderPaused("deepseek is paused after repeated failures")
    async with meeting_harness(tmp_path) as h:
        inner = fake_llm()
        ctx = _backup_ctx(h, inner, fallback_models=["gpt-6-luna"])
        down = {ctx.roles.get(r).model for r in ("trader", "portfolio_manager")}  # type: ignore[attr-defined]
        llm = DownStructured(inner, down, paused)
        ctx.llm = llm  # type: ignore[attr-defined]
        events = await h.run(ctx, ["NVDA"])  # type: ignore[arg-type]
        stored = await h.store.conclusion("m-1")
    assert not [e for e in of_type(events, EventType.ERROR) if "role" in e.content]
    decisions = of_type(events, EventType.DECISION)
    assert decisions
    assert all("no usable decision" not in e.content["rationale"] for e in decisions)
    assert ("trader", "gpt-6-luna") in llm.asked
    assert stored is not None
    assert {"role": "trader", "model": "gpt-6-luna"} in stored["switches"]


async def test_a_wrong_weight_is_sent_back_with_the_reason(tmp_path: Path) -> None:
    def answer(weight: str) -> TradeDecision:
        return TradeDecision(
            symbol="NVDA",
            rating=Rating.OVERWEIGHT,
            target_weight_pct=weight,
            rationale="r",
            confidence="0.6",
        )

    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(trader=[answer("6.3"), answer("0.063")])
        ctx = h.context("m-1", "premarket", llm)
        # A used-up retry pool must not cost the decision its correction.
        ctx.recovery = RecoveryConfig(retry_budget_s=0)
        events = await h.run(ctx, ["NVDA"])
    first = next(e for e in of_type(events, EventType.DECISION) if e.sender == "trader")
    assert first.content["target_weight_pct"] == "0.063"
    asked = [c for c in llm.calls if c.role_id == "trader"]
    assert "6.3" in asked[-1].messages[-1]
    assert "0.063" in asked[-1].messages[-1]


async def test_failing_to_fetch_data_does_not_lose_the_decision(
    tmp_path: Path,
) -> None:
    paused = ProviderPaused("deepseek is paused after repeated failures")
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        ctx = h.context("m-1", "premarket", llm)
        request = LlmRequest(
            role_id="trader", model="claude-haiku-5-5", system="", messages=["x"]
        )
        ctx.llm = DownGather(llm, paused)  # type: ignore[assignment]
        outcomes = await stages._optional_data(  # pyright: ignore[reportPrivateUsage]
            ctx, "trader", request, "decision", "NVDA", "k"
        )
    assert outcomes == []


class DownGather:
    def __init__(self, inner: object, error: Exception) -> None:
        self._inner = inner
        self.error = error

    async def gather(self, *_: object, **__: object) -> object:
        raise self.error

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)
