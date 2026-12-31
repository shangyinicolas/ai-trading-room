"""Scripted roles for the free demo, used only with the embedded fake broker.

Analysts turn the numbers their tools really returned into claims, so the demo
shows grounded reports. Everyone else follows a script that states no market
facts of its own. The trader buys when the fetched price is above its 50-day
average and holds otherwise: a rule that makes the demo move, not a strategy.
"""

import ast
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from core.domain import Rating
from meeting.decisions import TradeDecision, hold_decision
from meeting.fake_llm import FakeLlm, holding_fake_llm
from meeting.grounding import AnalystReport, Claim
from meeting.llm import MAX_TOOL_ROUNDS, LlmRequest, Usage
from meeting.toolbox import tool_name

if TYPE_CHECKING:
    from meeting.toolbox import RoleTools, ToolOutcome

type _Fact = tuple[str, str]
"""A claim's text and its stance."""

_RESULT = re.compile(r"^\[([^\]]+)\] [\w-]+\.\w+\(.*?\): (\{.*\})$", re.MULTILINE)
_TOOLS = {"technical_analyst": tool_name("market-data", "get_indicators")}
TRADER_WEIGHT = "0.12"
MANAGER_WEIGHT = "0.10"

_LINES: dict[str, tuple[str, ...]] = {
    "bull_researcher": (
        "I argue for {symbol}. A small first position with a stop costs little "
        "if I am wrong, and watching from the outside earns nothing.",
        "The bear's point is about size, not direction. A small position with a "
        "stop answers it.",
    ),
    "bear_researcher": (
        "I argue against {symbol}. The burden of proof is on the buyer, and "
        "waiting for better evidence costs us nothing.",
        "A stop limits the loss, it does not make the trade good. Below the "
        "50-day average there is no case at all.",
    ),
    "aggressive_risk": (
        "The account has cash and the hard limits sit well above our usual size. "
        "When the evidence is there, act on it.",
    ),
    "conservative_risk": (
        "I would go smaller. Cash is a position too, and one symbol should not "
        "decide the week.",
    ),
    "neutral_risk": (
        "Both are right about part of it: take the trade if the evidence "
        "supports it, at a size nobody has to defend tomorrow.",
    ),
}


def _results(request: LlmRequest) -> list[tuple[str, dict[str, Any]]]:
    """The usable tool results in the prompt, with their call ids."""
    found: list[tuple[str, dict[str, Any]]] = []
    for message in request.messages:
        for call_id, text in _RESULT.findall(message):
            try:
                result = ast.literal_eval(text)
            except (ValueError, SyntaxError):
                continue
            if not result.get("unavailable"):
                found.append((call_id, result))
    return found


def _number(result: dict[str, Any], key: str) -> float | None:
    value = result.get(key)
    return None if value is None else float(value)


def _technical(result: dict[str, Any]) -> list[_Fact]:
    facts: list[_Fact] = []
    price = _number(result, "price_usd")
    for days in (50, 200):
        average = _number(result, f"sma_{days}")
        if price is None or average is None:
            continue
        above = price > average
        facts.append(
            (
                f"The close of {price:.2f} is {'above' if above else 'not above'} "
                f"the {days}-day average of {average:.2f}.",
                "bullish" if above else "bearish",
            )
        )
    strength = _number(result, "rsi_14")
    if strength is not None:
        facts.append((f"RSI(14) reads {strength:.0f}.", "neutral"))
    return facts


def _fundamentals(result: dict[str, Any]) -> list[_Fact]:
    facts: list[_Fact] = []
    growth = _number(result, "revenue_growth")
    if growth is not None:
        stance = "bullish" if growth > 0 else "bearish"
        facts.append((f"Revenue growth is {growth:.0%} on the year.", stance))
    margin = _number(result, "profit_margin")
    if margin is not None:
        facts.append((f"The net profit margin is {margin:.0%}.", "neutral"))
    multiple = _number(result, "trailing_pe")
    if multiple is not None:
        facts.append((f"It trades at {multiple:.0f} times past earnings.", "neutral"))
    return facts


def _news(result: dict[str, Any]) -> list[_Fact]:
    items = result.get("items") or []
    if not items:
        return []
    return [
        (
            f"{len(items)} recent headlines name it; the demo does not judge them.",
            "neutral",
        )
    ]


def _sentiment(result: dict[str, Any]) -> list[_Fact]:
    if not result.get("listed"):
        return [("Reddit is not discussing it: no crowd.", "neutral")]
    return [
        (
            f"{result.get('mentions_24h')} Reddit mentions in 24 hours, against "
            f"{result.get('mentions_prev_24h')} the day before.",
            "neutral",
        )
    ]


_READERS: dict[str, Callable[[dict[str, Any]], list[_Fact]]] = {
    "technical_analyst": _technical,
    "fundamentals_analyst": _fundamentals,
    "news_analyst": _news,
    "sentiment_analyst": _sentiment,
}


def _view(claims: list[Claim]) -> str:
    score = sum({"bullish": 1, "bearish": -1}.get(c.stance, 0) for c in claims)
    return "bullish" if score > 0 else "bearish" if score < 0 else "neutral"


class DemoLlm(FakeLlm):
    """Speaks and decides from the script; costs nothing and calls no model."""

    def __init__(self, *, delay_s: float = 0) -> None:
        super().__init__(delay_s=delay_s, default_tool_call=True, free=True)
        base = holding_fake_llm()
        self._defaults = {**base._defaults, **self._defaults}  # pyright: ignore[reportPrivateUsage]
        self.set_default(AnalystReport, self._report)
        self.set_default(TradeDecision, self._decision)
        self._uptrend: dict[str, bool] = {}

    async def gather(
        self,
        request: LlmRequest,
        tools: "RoleTools",
        max_rounds: int = MAX_TOOL_ROUNDS,
    ) -> tuple[str, Usage, list["ToolOutcome"]]:
        wanted = _TOOLS.get(request.role_id)
        if wanted is None or request.symbol is None:
            return await super().gather(request, tools, max_rounds)
        outcomes: list[ToolOutcome] = []
        if any(spec["name"] == wanted for spec in await tools.specs()):
            outcomes.append(await tools.call(wanted, {"symbol": request.symbol}))
        text, usage = await self.speak(request)
        return text, usage, outcomes

    async def speak(self, request: LlmRequest) -> tuple[str, Usage]:
        _, usage = await super().speak(request)
        return self._line(request), usage

    def _report(self, request: LlmRequest) -> AnalystReport:
        read = _READERS.get(request.role_id)
        claims: list[Claim] = []
        for call_id, result in _results(request) if read else []:
            assert read is not None
            claims += [
                Claim.model_validate(
                    {"text": text, "sources": [call_id], "stance": stance}
                )
                for text, stance in read(result)
            ]
        if request.role_id == "technical_analyst" and request.symbol:
            self._uptrend[request.symbol] = bool(
                claims and "50-day" in claims[0].text and claims[0].stance == "bullish"
            )
        gaps = [] if claims else ["no usable figures for this symbol"]
        return AnalystReport.model_validate(
            {"view": _view(claims), "claims": claims, "data_gaps": gaps}
        )

    def _decision(self, request: LlmRequest) -> TradeDecision:
        symbol = request.symbol or "?"
        if not self._uptrend.get(symbol):
            return hold_decision(
                symbol, "Demo rule: not shown above its 50-day average, so hold."
            )
        final = request.role_id == "portfolio_manager"
        return TradeDecision(
            symbol=symbol,
            rating=Rating.BUY,
            target_weight_pct=MANAGER_WEIGHT if final else TRADER_WEIGHT,
            rationale=(
                "Approved, trimmed after the risk debate."
                if final
                else "Demo rule: the close is above its 50-day average, so buy."
            ),
            confidence="0.6",
        )

    def _line(self, request: LlmRequest) -> str:
        symbol = request.symbol or "the market"
        last = request.messages[-1] if request.messages else ""
        first = request.messages[0] if request.messages else ""
        if "user asks" in last or last.startswith("User question"):
            return (
                "This is the scripted demo, so I cannot answer questions. "
                "Connect a real model to talk to me."
            )
        if request.role_id == "manager":
            if first.startswith("Open the "):
                return (
                    "Good morning. Analysts first, then the debate, then a "
                    "decision. Every claim needs a source. This is a scripted demo."
                )
            if first.startswith("Final decision: "):
                return _decision_line(symbol, first)
            if first.startswith("Order result: "):
                return _order_line(symbol, first)
        if request.role_id == "research_manager":
            return (
                f"Both sides agree on what would prove the {symbol} case wrong: a "
                "close below the 50-day average. The trader decides with that level "
                "in mind."
            )
        lines = _LINES.get(request.role_id)
        if lines is None:
            return f"Nothing to add on {symbol}."
        second_round = any(
            lines[0].format(symbol=symbol) in m for m in request.messages
        )
        return lines[-1 if second_round else 0].format(symbol=symbol)


def _payload(text: str) -> dict[str, Any]:
    try:
        value = ast.literal_eval(text.split(": ", 1)[1])
    except (ValueError, SyntaxError):
        return {}
    return value if isinstance(value, dict) else {}  # pyright: ignore[reportUnknownVariableType]


def _decision_line(symbol: str, text: str) -> str:
    decision = _payload(text)
    rating = decision.get("rating")
    if rating in (None, "hold", "review"):
        return f"We do not trade {symbol} today."
    weight = float(decision.get("target_weight_pct", 0))
    return (
        f"Decision on {symbol}: {rating}, target {weight:.0%} of the account. The "
        "order goes to the gateway, which checks the hard limits."
    )


def _order_line(symbol: str, text: str) -> str:
    status = _payload(text).get("status")
    if status in (None, "none"):
        return f"No order was needed for {symbol}."
    return f"The {symbol} order came back: {status}."
