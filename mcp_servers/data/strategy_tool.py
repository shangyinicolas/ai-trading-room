"""The strategy library's signals for one symbol, as the market-data tool
returns them."""

from mcp_servers.data.models import Bars
from strategylab.base import frame_from_bars
from strategylab.models import SignalsOut
from strategylab.signals import NOTE, signals
from strategylab.strategies import STRATEGIES


def strategy_signals(bars: Bars) -> SignalsOut:
    frame = frame_from_bars(bars.bars)
    return SignalsOut(
        symbol=bars.symbol,
        day=bars.bars[-1].day if bars.bars else None,
        strategies=signals(STRATEGIES, frame),
        note=NOTE,
        as_of=bars.as_of,
        source=bars.source,
    )
