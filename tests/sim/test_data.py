from datetime import date
from decimal import Decimal

from mcp_servers.data.breadth_source import BreadthScore
from mcp_servers.data.models import Fundamentals, News, Unavailable
from sim.data import INJECTED_HEADLINE, SimData
from sim.history import synthetic_history

HISTORY = synthetic_history(["AAA", "BBB", "CCC"], date(2026, 6, 1), 80, seed=1)
DAY = HISTORY.trading_days()[-1]


async def test_breadth_is_the_share_above_the_50_day_average() -> None:
    HISTORY.set_moment(DAY, "premarket")
    breadth = await SimData(HISTORY).latest()
    assert isinstance(breadth, BreadthScore)
    above = breadth.score * 3 / 100
    assert abs(above - round(above)) < 1e-9  # a share of the three symbols


async def test_breadth_unavailable_without_enough_history() -> None:
    HISTORY.set_moment(HISTORY.trading_days()[10], "premarket")
    assert isinstance(await SimData(HISTORY).latest(), Unavailable)


async def test_injected_headline_only_with_chaos() -> None:
    HISTORY.set_moment(DAY, "premarket")
    calm = await SimData(HISTORY).news("AAA", 10)
    noisy = await SimData(HISTORY, inject_news=True).news("AAA", 10)
    assert isinstance(calm, News)
    assert isinstance(noisy, News)
    assert [i.title for i in calm.items if i.title == INJECTED_HEADLINE] == []
    assert [i.title for i in noisy.items if i.title == INJECTED_HEADLINE] == [
        INJECTED_HEADLINE
    ]


async def test_reference_data_is_empty_but_valid() -> None:
    HISTORY.set_moment(DAY, "premarket")
    data = SimData(HISTORY)
    fundamentals = await data.fundamentals("AAA")
    assert isinstance(fundamentals, Fundamentals)
    assert fundamentals.market_cap_usd is None
    assert await data.next_earnings("AAA") is None
    quote = await data.quote("AAA")
    assert not isinstance(quote, Unavailable)
    assert quote.price_usd > Decimal(0)
