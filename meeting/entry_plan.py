"""One entry plan, computed from daily bars, used by every stage that judges it.

The list review screens with it and the trader is given the same numbers, so a
symbol is not picked on one yardstick and refused on another.

Three kinds, in this order of precedence:
- event: a gap or jump of 4% or more on 1.5x volume in the last 5 sessions (an
  earnings reaction or news), with the price still above that day's low. Stop
  below that day's low; target 3 ATR above the price, since a stock that just
  broke out has no resistance to measure against.
- breakout: the close is above the previous 20-day high on 1.5x volume. Stop
  below the broken level; target 3 ATR above.
- pullback (the default): stop below the lowest low of the last 10 days; target
  the 20-day high, or 2 ATR when that is less than one ATR away.
Every stop is half an ATR below its level and never closer than 1.5 ATR.
"""

from dataclasses import dataclass

from mcp_servers.data.indicators import atr
from mcp_servers.data.models import Bar, Bars, Unavailable

SWING_DAYS = 10
HIGH_DAYS = 20
MIN_STOP_ATR = 1.5
STOP_BUFFER_ATR = 0.5
BREAKOUT_MOVE_ATR = 2.0
EXTENSION_TARGET_ATR = 3.0
EVENT_DAYS = 5
EVENT_MOVE = 0.04
EVENT_VOLUME = 1.5


@dataclass(frozen=True)
class EntryPlan:
    price: float
    stop: float
    target: float
    atr: float
    kind: str = "pullback"
    note: str = ""

    @property
    def risk(self) -> float:
        return self.price - self.stop

    @property
    def reward(self) -> float:
        return self.target - self.price

    @property
    def reward_risk(self) -> float:
        return self.reward / self.risk

    def line(self) -> str:
        note = f" ({self.note})" if self.note else ""
        return (
            f"{self.kind}{note}: stop {self.stop:.2f} "
            f"({self.risk / self.price * 100:.1f}% below), target {self.target:.2f} "
            f"({self.reward / self.price * 100:+.1f}%), reward to risk "
            f"{self.reward_risk:.1f}:1"
        )


def _volume_ratio(bars: tuple[Bar, ...], index: int) -> float | None:
    before = [b.volume for b in bars[max(0, index - HIGH_DAYS) : index]]
    if len(before) < 10 or sum(before) == 0:
        return None
    return bars[index].volume / (sum(before) / len(before))


def _event(bars: tuple[Bar, ...]) -> tuple[float, str] | None:
    """The latest qualifying jump: (that day's low, a short description)."""
    for index in range(len(bars) - 1, len(bars) - 1 - EVENT_DAYS, -1):
        if index < 1:
            break
        previous = float(bars[index - 1].close_usd)
        move = max(
            float(bars[index].open_usd) / previous - 1,
            float(bars[index].close_usd) / previous - 1,
        )
        ratio = _volume_ratio(bars, index)
        if move >= EVENT_MOVE and ratio is not None and ratio >= EVENT_VOLUME:
            return float(bars[index].low_usd), (
                f"jump {move * 100:+.1f}% on {bars[index].day} at {ratio:.1f}x volume"
            )
    return None


def entry_plan(bars: Bars | Unavailable) -> EntryPlan | None:
    if isinstance(bars, Unavailable) or len(bars.bars) < max(HIGH_DAYS + 1, 15):
        return None
    atr_value = atr(bars.bars, 14)
    if atr_value is None or atr_value <= 0:
        return None
    atr_14 = float(atr_value)
    series = bars.bars
    price = float(series[-1].close_usd)
    far = price + EXTENSION_TARGET_ATR * atr_14

    def stop_below(level: float) -> float:
        return min(level - STOP_BUFFER_ATR * atr_14, price - MIN_STOP_ATR * atr_14)

    event = _event(series)
    if event is not None and price > event[0]:
        return EntryPlan(price, stop_below(event[0]), far, atr_14, "event", event[1])
    prior_high = max(float(b.high_usd) for b in series[-HIGH_DAYS - 1 : -1])
    ratio = _volume_ratio(series, len(series) - 1)
    if price > prior_high and ratio is not None and ratio >= EVENT_VOLUME:
        note = f"closed above the 20-day high {prior_high:.2f} at {ratio:.1f}x volume"
        return EntryPlan(price, stop_below(prior_high), far, atr_14, "breakout", note)
    swing_low = min(float(b.low_usd) for b in series[-SWING_DAYS:])
    high = max(float(b.high_usd) for b in series[-HIGH_DAYS:])
    target = high if high - price >= atr_14 else price + BREAKOUT_MOVE_ATR * atr_14
    return EntryPlan(price, stop_below(swing_low), target, atr_14)
