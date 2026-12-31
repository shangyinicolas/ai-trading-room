from datetime import date, timedelta
from decimal import Decimal

import pytest

from core.domain import Rating
from core.settings import UniverseSettings
from mcp_servers.data.models import Bar
from meeting.decisions import TradeDecision
from meeting.grounding import AnalystReport
from meeting.list_review import ListReview
from meeting.llm import LlmRequest
from sim.history import History
from sim.rule_llm import RuleLlm

UNIVERSE = UniverseSettings.model_validate(
    {
        "etfs": {"SPY": {"group": "index"}, "XLK": {"group": "sector"}},
        "stocks": {s: {"sector": "XLK"} for s in ("UP", "DOWN", "FLAT", "NEW")},
        "inverse_etfs": {},
    }
)


def _series(start: float, step: float, days: int = 30) -> list[Bar]:
    out: list[Bar] = []
    for i in range(days):
        price = Decimal(str(round(start + step * i, 2)))
        out.append(
            Bar(
                day=date(2026, 10, 1) + timedelta(days=i),
                open_usd=price,
                high_usd=price,
                low_usd=price,
                close_usd=price,
                volume=1,
            )
        )
    return out


HISTORY = History(
    {
        "UP": _series(100, 1),
        "DOWN": _series(130, -1),
        "FLAT": _series(100, 0),
        "NEW": _series(50, 2),
        "SPY": _series(400, 0.5),
        "XLK": _series(200, 0.1),
    }
)
TODAY = HISTORY.trading_days()[-1]


def _request(role: str, symbol: str | None = None, *messages: str) -> LlmRequest:
    return LlmRequest(
        role_id=role, model="m", system="s", messages=list(messages), symbol=symbol
    )


async def _decide(symbol: str) -> TradeDecision:
    HISTORY.set_moment(TODAY, "premarket")
    decision, usage = await RuleLlm(HISTORY, UNIVERSE).structured(
        _request("portfolio_manager", symbol), TradeDecision
    )
    assert (usage.input_tokens, usage.output_tokens) == (0, 0)
    return decision


async def test_decision_buy_above_average() -> None:
    decision = await _decide("UP")
    assert decision.rating is Rating.BUY
    assert decision.target_weight() == Decimal("0.10")


async def test_decision_sell_below_average() -> None:
    decision = await _decide("DOWN")
    assert decision.rating is Rating.SELL
    assert decision.target_weight() == 0


async def test_decision_hold_when_flat() -> None:
    assert (await _decide("FLAT")).rating is Rating.HOLD


async def test_list_review_rules() -> None:
    HISTORY.set_moment(TODAY, "premarket")
    review, _ = await RuleLlm(HISTORY, UNIVERSE).structured(
        _request("research_manager", None, "Current list: UP, DOWN, FLAT"), ListReview
    )
    assert [r.symbol for r in review.removes] == ["DOWN"]
    assert next(a.symbol for a in review.adds) == "NEW"  # strongest outside the list
    picks = [p.symbol for p in review.picks]
    assert picks[0] == "NEW"
    assert "DOWN" not in picks
    assert len(picks) <= 4


async def test_chaos_raises_sometimes_deterministically() -> None:
    HISTORY.set_moment(TODAY, "premarket")

    async def outcomes(seed: int) -> list[bool]:
        llm = RuleLlm(HISTORY, UNIVERSE, chaos=0.5, seed=seed)
        results: list[bool] = []
        for _ in range(20):
            try:
                await llm.structured(_request("trader", "UP"), TradeDecision)
                results.append(True)
            except ValueError:
                results.append(False)
        return results

    first, again = await outcomes(3), await outcomes(3)
    assert first == again
    assert True in first
    assert False in first


async def test_fabricated_claim_only_with_chaos() -> None:
    HISTORY.set_moment(TODAY, "premarket")
    request = _request(
        "technical_analyst", "UP", "Tool results:\n[ta-1] market-data.get_quote({}): {}"
    )
    calm, _ = await RuleLlm(HISTORY, UNIVERSE).structured(request, AnalystReport)
    noisy, _ = await RuleLlm(HISTORY, UNIVERSE, chaos=0.01, seed=99).structured(
        request, AnalystReport
    )
    assert [c.sources for c in calm.claims] == [["ta-1"]]
    assert ["made-up-1"] in [c.sources for c in noisy.claims]


async def test_unknown_schema_is_an_error() -> None:
    class Other(TradeDecision):
        pass

    with pytest.raises(LookupError):
        await RuleLlm(HISTORY, UNIVERSE).structured(_request("x"), Other)
