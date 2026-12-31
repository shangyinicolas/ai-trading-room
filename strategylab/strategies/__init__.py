"""The library: one module per strategy, listed here.

Adding one is a new module with a ``STRATEGY`` and a line below,
with tests. Ids are never reused.
"""

from strategylab.base import Strategy
from strategylab.strategies import (
    abs_momentum_12m,
    ema_trend_rider,
    macd,
    pmax,
    rsi2_dip,
    squeeze_momentum,
    supertrend,
    turtle_system1,
    zscore_reversion,
)

STRATEGIES: tuple[Strategy, ...] = (
    squeeze_momentum.STRATEGY,
    supertrend.STRATEGY,
    pmax.STRATEGY,
    macd.STRATEGY,
    abs_momentum_12m.STRATEGY,
    ema_trend_rider.STRATEGY,
    zscore_reversion.STRATEGY,
    turtle_system1.STRATEGY,
    rsi2_dip.STRATEGY,
)
