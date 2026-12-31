"""A rule-following stand-in for the LLM.

It decides from the replayed prices so meetings place real orders: buy above
the 20-day average with a positive 20-day return, sell below it, hold
otherwise. The list review drops symbols below their average and adds the
strongest ones from the eligible pool. With ``chaos`` above zero, structured
answers sometimes fail and analyst reports carry an invented citation, so the
retries, the hold fallback and the grounding check all get exercised.
Every call costs nothing.
"""

import asyncio
import random
import re
from decimal import Decimal
from typing import TYPE_CHECKING, cast

from pydantic import BaseModel

from core.domain import Rating
from core.settings import UniverseSettings
from mcp_servers.data.indicators import sma
from meeting.attendance_rules import AttendanceReview, Invitation, invite_everyone
from meeting.decisions import ManagerRouting, TradeDecision
from meeting.fake_llm import FakeLlm
from meeting.grounding import AnalystReport, Claim
from meeting.list_review import ListItem, ListReview
from meeting.llm import MAX_TOOL_ROUNDS, LlmRequest, Usage
from sim.history import History

if TYPE_CHECKING:
    from meeting.toolbox import RoleTools, ToolOutcome

AVERAGE_DAYS = 20
RETURN_DAYS = 20
BUY_WEIGHT = "0.10"
MAX_LIST_EDITS = 3
PICKS = 4
FABRICATED_SOURCE = "made-up-1"
_CALL_ID = re.compile(r"^\[([^\]]+)\] ", re.MULTILINE)
_CURRENT_LIST = "Current list: "


class RuleLlm:
    def __init__(
        self,
        history: History,
        universe: UniverseSettings,
        *,
        chaos: float = 0,
        seed: int = 0,
    ) -> None:
        self._history = history
        self._universe = universe
        self._chaos = chaos
        self._rng = random.Random(seed)
        self._tools = FakeLlm(default_tool_call=True, free=True)
        self.decision_seen = asyncio.Event()
        """Set when a meeting first asks for a trade decision (restart drill)."""

    # --- market reading ------------------------------------------------------

    def _trend(self, symbol: str) -> tuple[bool, bool, Decimal] | None:
        """(above the average, below it, 20-day return) from closed bars."""
        closes = [b.close_usd for b in self._history.closed_bars(symbol)]
        average = sma(closes, AVERAGE_DAYS)
        if average is None or len(closes) <= RETURN_DAYS:
            return None
        change = closes[-1] / closes[-1 - RETURN_DAYS] - 1
        return closes[-1] > average, closes[-1] < average, change

    # --- the LlmClient protocol ----------------------------------------------

    @staticmethod
    def _usage(request: LlmRequest) -> Usage:
        return Usage(
            model=request.model, input_tokens=0, output_tokens=0, cache_read_tokens=0
        )

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        about = request.symbol or "the meeting"
        return f"{request.role_id} follows the rules on {about}.", self._usage(request)

    async def gather(
        self, request: LlmRequest, tools: "RoleTools", max_rounds: int = MAX_TOOL_ROUNDS
    ) -> tuple[str, Usage, list["ToolOutcome"]]:
        _, _, outcomes = await self._tools.gather(request, tools, max_rounds)
        text, usage = await self.speak(request)
        return text, usage, outcomes

    async def structured[T: BaseModel](
        self, request: LlmRequest, schema: type[T]
    ) -> tuple[T, Usage]:
        answer: BaseModel
        # Attendance calls answer by rule, outside the chaos draws, so the seeded
        # chaos keeps hitting the same decisions it did before checkpoints.
        if schema is Invitation:
            return cast(T, invite_everyone(request)), self._usage(request)
        if schema is AttendanceReview:
            review = AttendanceReview(summary="Rules followed; same roles next time.")
            return cast(T, review), self._usage(request)
        if self._chaos and self._rng.random() < self._chaos:
            raise ValueError("chaos: the model answered in the wrong shape")
        if schema is TradeDecision:
            self.decision_seen.set()
            answer = self._decision(request.symbol or "?")
        elif schema is ListReview:
            answer = self._review(request)
        elif schema is AnalystReport:
            answer = self._report(request)
        elif schema is ManagerRouting:
            answer = ManagerRouting(action="note")
        else:
            raise LookupError(f"no rule for {schema.__name__}")
        if not isinstance(answer, schema):
            raise TypeError(f"rule answered {type(answer).__name__}, not {schema}")
        return cast(T, answer), self._usage(request)

    # --- rules ---------------------------------------------------------------

    def _decision(self, symbol: str) -> TradeDecision:
        trend = self._trend(symbol)
        if trend is None:
            rating, weight, why = Rating.HOLD, "0", "not enough history"
        else:
            above, below, change = trend
            if above and change > 0:
                rating, weight, why = Rating.BUY, BUY_WEIGHT, "above the 20-day average"
            elif below:
                rating, weight, why = Rating.SELL, "0", "below the 20-day average"
            else:
                rating, weight, why = Rating.HOLD, "0", "no clear trend"
        return TradeDecision(
            symbol=symbol,
            rating=rating,
            target_weight_pct=weight,
            rationale=f"rule: {why}",
            confidence="0.5",
        )

    def _review(self, request: LlmRequest) -> ListReview:
        current: list[str] = []
        for message in request.messages:
            if message.startswith(_CURRENT_LIST):
                current = [
                    s.strip()
                    for s in message[len(_CURRENT_LIST) :].split(",")
                    if s.strip()
                ]
        trends = {s: self._trend(s) for s in {*current, *self._universe.list_pool()}}

        def strength(symbol: str) -> Decimal:
            trend = trends.get(symbol)
            return Decimal(-1) if trend is None else trend[2]

        removes = [s for s in current if (t := trends.get(s)) is not None and t[1]][
            :MAX_LIST_EDITS
        ]
        candidates = [
            s
            for s in self._universe.list_pool()
            if s not in current and (t := trends.get(s)) is not None and t[0]
        ]
        adds = sorted(candidates, key=strength, reverse=True)[:MAX_LIST_EDITS]
        listed = [s for s in current if s not in removes] + adds
        picks = sorted(listed, key=strength, reverse=True)[:PICKS]
        return ListReview(
            adds=[
                ListItem(symbol=s, reason="rule: strong and above average")
                for s in adds
            ],
            removes=[ListItem(symbol=s, reason="rule: below average") for s in removes],
            picks=[ListItem(symbol=s, reason="rule: strongest 20 days") for s in picks],
        )

    def _report(self, request: LlmRequest) -> AnalystReport:
        claims: list[Claim] = []
        for message in request.messages:
            found = _CALL_ID.search(message)
            if found:
                claims.append(
                    Claim(
                        text="Rule sample: data was fetched", sources=[found.group(1)]
                    )
                )
                break
        if self._chaos:
            claims.append(
                Claim(text="A rumour nobody checked", sources=[FABRICATED_SOURCE])
            )
        return AnalystReport(view="neutral", claims=claims, data_gaps=[])
