"""Scheduler settings (config/local/scheduler.yaml)."""

from datetime import time
from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class QuietCheckSettings(BaseModel):
    """Skip the full pre-market meeting on a quiet morning; the manager checks
    instead and may still call the full meeting."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    enabled: bool = True
    """Check for a quiet morning before the pre-market meeting."""
    full_meeting_every_days: Annotated[int, Field(ge=1, le=20)] = 3
    """A full pre-market meeting runs at least every this many trading days."""
    move_pct: Annotated[Decimal, Field(gt=0, lt=1)] = Decimal("0.03")
    """A move this big since the last full meeting is a change (0.03 = 3%)."""
    earnings_within_days: Annotated[int, Field(ge=0, le=10)] = 2
    """Earnings this many days away or closer are a change."""
    headlines_per_symbol: Annotated[int, Field(ge=0, le=10)] = 3
    """News headlines per held symbol the manager reads."""
    briefing_change_score: Annotated[int, Field(ge=1, le=10)] = 7
    """A news item waiting for the next meeting with this score or more, or any
    urgent one a gate held back, is a change. Lower-scored waiting items go to
    the manager as material instead."""


class StrategyLabSettings(BaseModel):
    """The strategy library's shadow ledger and ranking.
    Changing these rescores every strategy on the next run."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    cost_bps: Annotated[Decimal, Field(ge=0, le=100)] = Decimal(10)
    """Cost per buy and per sell in basis points, fees and slippage together."""
    backtest_days: Annotated[int, Field(ge=20, le=1000)] = 250
    """Sessions before a strategy's start date that make up its backtest."""
    min_live_days: Annotated[int, Field(ge=1, le=500)] = 40
    """A strategy stays on trial until its live record has this many sessions."""
    min_entries: Annotated[int, Field(ge=1, le=500)] = 20
    """It also stays on trial until this many live entries are 5 sessions old."""
    demote_hit_rate: Annotated[Decimal, Field(ge=0, le=1)] = Decimal("0.45")
    """Past trial, a share of entries beating SPY over 5 sessions below this
    demotes it (0.45 = 45%)."""


class SchedulerSettings(BaseModel):
    """Small-capital mode; all times are New York times."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )

    enabled: bool
    """Let the backend start meetings by itself on the schedule."""
    tick_s: Annotated[float, Field(ge=0.1, le=3600)] = 30.0
    """Seconds between scheduler checks."""
    premarket_at: time = time(8, 30)
    """New York time the pre-market meeting starts."""
    open_at: time = time(9, 30)
    """New York time of the market open, when queued orders are sent."""
    close_at: time = time(16, 0)
    """New York time of the market close; unsent queued orders are cancelled."""
    track_record_at: time = time(17, 0)
    """New York time the track record is rescored after the close."""
    strategy_lab_at: time = time(17, 10)
    """New York time the strategy library's shadow ledger is rescored."""
    move_check_from: time = time(9, 30)
    """New York time held symbols start being checked for big daily moves."""
    move_check_until: time = time(16, 0)
    """New York time big-move checks stop. Regular hours only: before the open a
    quote's daily change is still yesterday's, and orders outside regular hours
    need the session rules that do not exist yet."""
    move_threshold_pct: Annotated[Decimal, Field(gt=0, lt=1)] = Decimal("0.03")
    """A held symbol moving this much in a day gets a lite meeting (0.03 = 3%)."""
    reprice_max_gap_pct: Annotated[Decimal, Field(gt=0, lt=Decimal("0.5"))] = Decimal(
        "0.05"
    )
    """At the open, queued limits move to the quote read at release; an order
    whose price gapped more than this is cancelled instead.
    Must be above 0, which would cancel nearly every order."""
    daily_budget_usd: Annotated[Decimal, Field(gt=0, le=10000)]
    """LLM spend cap per day in USD; once reached no new meeting starts."""
    monthly_budget_usd: Annotated[Decimal, Field(gt=0, le=100000)]
    """LLM spend cap per month in USD; once reached no new meeting starts."""
    reflection_budget_usd: Annotated[Decimal, Field(ge=0, le=10000)] = Decimal("0.50")
    """Extra daily LLM headroom for the weekly coach reflection: it still runs
    while today's spend is below the daily budget plus this, so meetings that
    used the whole daily budget cannot starve it. Meetings keep the plain daily
    budget; the monthly budget applies to both."""
    stale_claim_minutes: Annotated[int, Field(ge=1, le=240)] = 10
    """A scheduled job claimed by a run that never finished is released for
    another try after this long."""
    quiet_check: QuietCheckSettings = QuietCheckSettings()
    """When the pre-market meeting is replaced by one manager check."""
    strategy_lab: StrategyLabSettings = StrategyLabSettings()
    """Costs and thresholds of the strategy library's shadow ledger."""

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if not self.premarket_at < self.open_at < self.close_at:
            raise ValueError("need premarket_at < open_at < close_at")
        if not self.close_at < self.track_record_at:
            raise ValueError("need close_at < track_record_at")
        if not self.close_at < self.strategy_lab_at:
            raise ValueError("need close_at < strategy_lab_at")
        if not self.move_check_from < self.move_check_until:
            raise ValueError("need move_check_from < move_check_until")
        if self.move_check_from < self.open_at or self.move_check_until > self.close_at:
            raise ValueError("big-move checks must stay within regular hours")
        return self
