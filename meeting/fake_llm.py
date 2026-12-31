"""A scripted stand-in for the LLM, used by every test and the fake demo."""

import asyncio
import re
from collections import defaultdict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from meeting.attendance_rules import AttendanceReview, Invitation, invite_everyone
from meeting.llm import MAX_TOOL_ROUNDS, LlmRequest, Usage
from meeting.news_check import NewsCheckVerdict
from meeting.quiet import QuietVerdict
from reflection.schemas import Findings, FollowUp, Verdict

if TYPE_CHECKING:
    from meeting.toolbox import RoleTools, ToolOutcome


@dataclass(frozen=True)
class ToolStep:
    """A scripted tool call inside ``gather``."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict[str, Any])


type ScriptStep = str | BaseModel | BaseException | ToolStep
type DefaultFactory = Callable[[LlmRequest], BaseModel]


class FakeLlm:
    """Answers from a per-role script, then from defaults.

    Script steps are used in order per role: a string is speech, a model
    instance is a structured answer and an exception is raised. Without a
    script step, speech names the role and symbol, and a structured answer
    comes from ``defaults[schema]``.
    """

    def __init__(
        self,
        script: Mapping[str, Sequence[ScriptStep]] | None = None,
        *,
        defaults: Mapping[type[BaseModel], DefaultFactory] | None = None,
        delay_s: float = 0,
        default_tool_call: bool = False,
        free: bool = False,
    ) -> None:
        self._script: dict[str, deque[ScriptStep]] = defaultdict(deque)
        for role_id, steps in (script or {}).items():
            self._script[role_id].extend(steps)
        self._defaults: dict[type[BaseModel], DefaultFactory] = dict(defaults or {})
        # Meetings call bench roles in and review attendance; by default the
        # fake calls everyone in, so scripted meetings run every stage.
        self._defaults.setdefault(Invitation, invite_everyone)
        self._defaults.setdefault(
            AttendanceReview, lambda _: AttendanceReview(summary="Meeting closed.")
        )
        # The coach's reflection: a quiet week, nothing to change.
        self._defaults.setdefault(
            Findings,
            lambda _: Findings(headline="Quiet week.", summary="No clear mistakes."),
        )
        self._defaults.setdefault(FollowUp, lambda _: FollowUp())
        self._defaults.setdefault(
            Verdict, lambda _: Verdict(headline="Quiet week.", summary="No changes.")
        )
        # The quiet pre-market check: nothing changed, hold.
        self._defaults.setdefault(
            QuietVerdict,
            lambda _: QuietVerdict(escalate=False, reason="Nothing changed."),
        )
        self._defaults.setdefault(
            NewsCheckVerdict,
            lambda _: NewsCheckVerdict(escalate=False, reason="Nothing to act on."),
        )
        self._delay_s = delay_s
        # Without scripted tool steps, call the role's first per-symbol tool once.
        self._default_tool_call = default_tool_call
        # The page's fake mode reports zero tokens, so it shows nothing spent.
        self._free = free
        self.calls: list[LlmRequest] = []

    def add_steps(self, role_id: str, *steps: ScriptStep) -> None:
        self._script[role_id].extend(steps)

    def set_default(self, schema: type[BaseModel], factory: DefaultFactory) -> None:
        self._defaults[schema] = factory

    async def _next(
        self, request: LlmRequest, wanted: type[str] | type[BaseModel]
    ) -> ScriptStep | None:
        """Take the role's first step usable for this call kind.

        Speech takes text steps and structured calls take model steps, so one
        role can be scripted for both; an exception goes to whichever call
        comes next.
        """
        self.calls.append(request)
        if self._delay_s:
            await asyncio.sleep(self._delay_s)
        steps = self._script.get(request.role_id)
        if not steps:
            return None
        for step in list(steps):
            if isinstance(step, BaseException | wanted):
                steps.remove(step)
                if isinstance(step, BaseException):
                    raise step
                return step
        return None

    async def gather(
        self,
        request: LlmRequest,
        tools: "RoleTools",
        max_rounds: int = MAX_TOOL_ROUNDS,
    ) -> tuple[str, Usage, list["ToolOutcome"]]:
        """Run scripted tool steps in order, then the next text step."""
        specs = await tools.specs()
        outcomes: list[ToolOutcome] = []
        steps = self._script.get(request.role_id, deque())
        scripted = bool(steps) and isinstance(steps[0], ToolStep)
        if self._default_tool_call and not scripted and request.symbol:
            for spec in specs:
                if "symbol" in spec["input_schema"].get("properties", {}):
                    outcomes.append(
                        await tools.call(spec["name"], {"symbol": request.symbol})
                    )
                    break
        while steps and isinstance(steps[0], ToolStep):
            step = steps.popleft()
            assert isinstance(step, ToolStep)
            if len(outcomes) < max_rounds and not tools.out_of_time:
                outcomes.append(await tools.call(step.name, dict(step.arguments)))
        text, usage = await self.speak(request)
        return text, usage, outcomes

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        step = await self._next(request, str)
        text = (
            step
            if isinstance(step, str)
            else f"{request.role_id} on {request.symbol or 'the meeting'}: noted."
        )
        return text, _usage(request, text, free=self._free)

    async def structured[T: BaseModel](
        self, request: LlmRequest, schema: type[T]
    ) -> tuple[T, Usage]:
        step = await self._next(request, schema)
        if step is None:
            factory = self._defaults.get(schema)
            if factory is None:
                raise LookupError(f"no scripted or default {schema.__name__}")
            step = factory(request)
        if not isinstance(step, schema):
            raise TypeError(
                f"script step for {request.role_id} is not a {schema.__name__}"
            )
        return step, _usage(request, step.model_dump_json(), free=self._free)


def _usage(request: LlmRequest, answer: Any, *, free: bool = False) -> Usage:
    if free:
        return Usage(
            model=request.model, input_tokens=0, output_tokens=0, cache_read_tokens=0
        )
    prompt_chars = len(request.system) + sum(len(m) for m in request.messages)
    return Usage(
        model=request.model,
        input_tokens=max(1, prompt_chars // 4),
        output_tokens=max(1, len(str(answer)) // 4),
        cache_read_tokens=0,
    )


_CALL_ID = re.compile(r"^\[([^\]]+)\] ", re.MULTILINE)
_CURRENT_LIST = "Current list: "


def _sample_report(request: LlmRequest) -> BaseModel:
    """A neutral report citing the first tool call the analyst made."""
    from meeting.grounding import AnalystReport, Claim

    for message in request.messages:
        found = _CALL_ID.search(message)
        if found:
            claim = Claim(
                text="Fake LLM sample: data was fetched", sources=[found.group(1)]
            )
            return AnalystReport(view="neutral", claims=[claim], data_gaps=[])
    return AnalystReport(view="neutral", claims=[], data_gaps=["no tool results"])


def _keep_list(request: LlmRequest) -> BaseModel:
    """No changes; picks the first three symbols of the current list."""
    from meeting.list_review import ListItem, ListReview

    symbols: list[str] = []
    for message in request.messages:
        if message.startswith(_CURRENT_LIST):
            symbols = [s.strip() for s in message[len(_CURRENT_LIST) :].split(",")]
            break
    picks = [
        ListItem(symbol=s, reason="fake LLM keeps the list order") for s in symbols if s
    ][:3]
    return ListReview(adds=[], removes=[], picks=picks)


def _more_picks(request: LlmRequest) -> BaseModel:
    """The first remaining candidates, in the order the review lists them."""
    from meeting.list_review import ROUND_SIZE, ListItem, MorePicks

    symbols: list[str] = []
    for message in request.messages:
        if message.startswith("Remaining candidates:"):
            for line in message.splitlines()[1:]:
                symbols.append(line.removeprefix("- ").split(":")[0].strip())
    picks = [ListItem(symbol=s, reason="fake LLM takes the next one") for s in symbols]
    return MorePicks(picks=picks[:ROUND_SIZE])


def holding_fake_llm() -> FakeLlm:
    """A FakeLlm that holds every symbol and files every message as a note.

    For demos and the web page's fake mode; costs nothing.
    """
    from meeting.decisions import ManagerRouting, TradeDecision, hold_decision
    from meeting.grounding import AnalystReport
    from meeting.list_review import ListReview, MorePicks

    llm = FakeLlm(default_tool_call=True, free=True)
    llm.set_default(AnalystReport, _sample_report)
    llm.set_default(ListReview, _keep_list)
    llm.set_default(MorePicks, _more_picks)
    llm.set_default(
        TradeDecision,
        lambda request: hold_decision(request.symbol or "?", "fake LLM holds"),
    )
    llm.set_default(ManagerRouting, lambda request: ManagerRouting(action="note"))
    return llm
