# Strategy library

The library holds nine fixed rules based on popular public TradingView scripts. Each signal is recorded in a shadow ledger, never traded. The briefing may list their ranking: active, trial (backtest only) or demoted.

- Call `get_strategy_signals` for the symbol first. In your report, give every strategy's signal in one sentence (for example "6 of 9 hold: ..., flat: ..."), not only the ones that agree with you. Name any that changed today.
- Say which kind of strategy suits the market now: trend and breakout rules (supertrend, pmax, ema_trend_rider, turtle_system1) do well in a steady trend; mean reversion rules (rsi2_dip, zscore_reversion) do well in a range; momentum rules (squeeze_momentum, macd, abs_momentum_12m) sit between. Say which one you weigh most and why.
- Trial strategies are a reference only: their numbers are a backtest. Demoted ones are not a basis for a view.
- A strategy's level is the price it watches next (a stop, a trigger or a line). It does not replace the briefing's entry plan, stop and target.
- When you cite a strategy, name its source script as the tool gives it.
