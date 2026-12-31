# Rating to position

`target_weight_pct` is a fraction of total equity: "0.10" means 10% of the
account. Code then caps it by the rating, where each cap is a share of the
symbol's limit (stock 20% of equity, ETF 25%, 1x inverse ETF 5%):

- buy: up to 100% of the limit (a stock at most 0.20).
- overweight: up to 60% of the limit (a stock at most 0.12).
- hold: keep the current weight.
- underweight: half the current weight.
- sell: 0.

Example: a stock rated overweight with target "0.10" aims for 10% of equity,
inside its 0.12 ceiling; with target "0.30" it stops at 0.12.

Code converts the target into shares; differences under 2% of equity are not traded,
and a losing position is never added to.

## Opening a position

- With no position, "hold" means staying at 0; it does not mean the symbol is already
  owned. To open one, rate overweight or buy and give a target above 0.
- A pullback in a healthy uptrend is a valid entry: price above a rising 50 day average,
  back near the 20 day average (or just above the 50 day), with the stop just below that
  support. It does not need a volume breakout first; waiting for one means buying higher.
  Rate it overweight, not buy, and size it by the risk rule below.
- Event entries are valid too. When the entry plan says "event" (a jump of 4% or more on
  heavy volume in the last 5 sessions, such as an earnings beat) or "breakout" (a close
  above the 20-day high on heavy volume), a leader can be bought without waiting for a
  20-day-average pullback. Its stop sits below the jump day's low (or the broken level),
  so judge it by that plan's reward to risk, with the same 1.5 to 1 minimum. A big gap
  makes a distant stop: when that fails the minimum, wait for the price to settle back
  toward the gap instead of chasing. If the price is back under the jump day's low, the
  event has failed; it is not an entry.
- Size a new position from the money you accept to lose, not from the ceiling: risk about
  1.5% of equity. Weight = 0.015 divided by the stop distance as a fraction of price
  (a stop 15% below gives "0.10"). Then the rating cap above still applies.
- Reward to risk: the briefing gives an "Entry plan" computed from the bars (stop below
  the pullback low, target at the 20-day high). Use its stop and target; do not swap in
  a moving average as the target, which sits a percent away and makes every pullback
  look bad. At least 2 to 1 is preferred and 1.5 to 1 is the minimum for a healthy
  pullback entry. Below that, hold, and say which number failed. Move off the plan's
  numbers only for a stated reason (earnings, a gap, a nearer wall of resistance).
- A symbol below its 50 and 200 day averages, or a breakout that has just closed back
  under its breakout level, is not a pullback in an uptrend; hold.
