# Config reference

Generated from the config models by `uv run python -m scripts.gen_config_reference`. Do not edit it by hand: run the command again after changing a model. A test checks that it is up to date.

`*` in a path stands for a name you choose (a symbol, a model, a meeting kind, a list item). Keys marked [file only] are read-only on the settings page on purpose; each one says why.

## risk

Changes to this file apply: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.daily_loss_halt_pct

Stop opening new positions for the rest of the day at this loss from the day start.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.max_drawdown_halt_pct

Halt all buying at this drawdown from the highest equity, gains and losses of the core ETF left out; needs a manual reset.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.stock_max_weight_pct

Largest weight of one stock, as a fraction of equity.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.etf_max_weight_pct

Largest weight of one ETF.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.stocks_total_max_pct

Largest combined weight of everything but the core ETF and inverse ETFs; 1 means no limit of its own.

- Default: 1
- Allowed: > 0, <= 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.inverse_etf_max_weight_pct

Largest weight of one 1x inverse ETF.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.inverse_etf_total_max_pct

Largest combined weight of all inverse ETFs.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.cash_hard_floor_pct

Cash that is never spent.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.cash_reserve_pct

Extra cash that only Buy-rated openings may spend.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.max_positions

Most positions held at once, inverse ETFs included, the core ETF not.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1, <= 100
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.max_opening_orders_per_day

Most opening (buy) orders per New York trading day.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1, <= 100
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.limit_price_max_deviation_pct

Largest gap between a limit price and the latest quote.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.quote_max_age_s

Quotes older than this many seconds are rejected.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1, <= 3600
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.earnings_blackout_trading_days

No new position in a stock this many trading days before its earnings.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 0, <= 30
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.stop_out_cooldown_trading_days

No new position in a symbol for this many trading days after a stop-out.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 0, <= 60
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.rebalance_min_delta_pct

Skip rebalancing trades smaller than this fraction of equity.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.stop_loss_atr_multiple

Stop loss at entry minus this many ATR(14).

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, <= 20
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.take_profit_atr_multiple

Take profit at entry plus this many ATR(14).

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, <= 50
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### risk.inverse_etf_max_holding_trading_days

Close inverse ETFs after holding them this many trading days.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1, <= 60
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

## scheduler

Changes to this file apply: at the scheduler's next check, within a minute

### scheduler.enabled

Let the backend start meetings by itself on the schedule.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.tick_s

Seconds between scheduler checks.

- Default: 30.0
- Allowed: >= 0.1, <= 3600
- Applies: at the scheduler's next check, within a minute

### scheduler.premarket_at

New York time the pre-market meeting starts.

- Default: 08:30:00
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.open_at

New York time of the market open, when queued orders are sent.

- Default: 09:30:00
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.close_at

New York time of the market close; unsent queued orders are cancelled.

- Default: 16:00:00
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.track_record_at

New York time the track record is rescored after the close.

- Default: 17:00:00
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.strategy_lab_at

New York time the strategy library's shadow ledger is rescored.

- Default: 17:10:00
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.move_check_from

New York time held symbols start being checked for big daily moves.

- Default: 09:30:00
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.move_check_until

New York time big-move checks stop. Regular hours only: before the open a quote's daily change is still yesterday's, and orders outside regular hours need the session rules that do not exist yet.

- Default: 16:00:00
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.move_threshold_pct

A held symbol moving this much in a day gets a lite meeting (0.03 = 3%).

- Default: 0.03
- Allowed: > 0, < 1
- Applies: at the scheduler's next check, within a minute

### scheduler.reprice_max_gap_pct

At the open, queued limits move to the quote read at release; an order whose price gapped more than this is cancelled instead. Must be above 0, which would cancel nearly every order.

- Default: 0.05
- Allowed: > 0, < 0.5
- Applies: at the scheduler's next check, within a minute

### scheduler.daily_budget_usd

LLM spend cap per day in USD; once reached no new meeting starts.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, <= 10000
- Applies: at the scheduler's next check, within a minute

### scheduler.monthly_budget_usd

LLM spend cap per month in USD; once reached no new meeting starts.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, <= 100000
- Applies: at the scheduler's next check, within a minute

### scheduler.reflection_budget_usd

Extra daily LLM headroom for the weekly coach reflection: it still runs while today's spend is below the daily budget plus this, so meetings that used the whole daily budget cannot starve it. Meetings keep the plain daily budget; the monthly budget applies to both.

- Default: 0.50
- Allowed: >= 0, <= 10000
- Applies: at the scheduler's next check, within a minute

### scheduler.stale_claim_minutes

A scheduled job claimed by a run that never finished is released for another try after this long.

- Default: 10
- Allowed: >= 1, <= 240
- Applies: at the scheduler's next check, within a minute

### scheduler.quiet_check

When the pre-market meeting is replaced by one manager check.

- Default: see the keys below it
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.quiet_check.enabled

Check for a quiet morning before the pre-market meeting.

- Default: True
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.quiet_check.full_meeting_every_days

A full pre-market meeting runs at least every this many trading days.

- Default: 3
- Allowed: >= 1, <= 20
- Applies: at the scheduler's next check, within a minute

### scheduler.quiet_check.move_pct

A move this big since the last full meeting is a change (0.03 = 3%).

- Default: 0.03
- Allowed: > 0, < 1
- Applies: at the scheduler's next check, within a minute

### scheduler.quiet_check.earnings_within_days

Earnings this many days away or closer are a change.

- Default: 2
- Allowed: >= 0, <= 10
- Applies: at the scheduler's next check, within a minute

### scheduler.quiet_check.headlines_per_symbol

News headlines per held symbol the manager reads.

- Default: 3
- Allowed: >= 0, <= 10
- Applies: at the scheduler's next check, within a minute

### scheduler.quiet_check.briefing_change_score

A news item waiting for the next meeting with this score or more, or any urgent one a gate held back, is a change. Lower-scored waiting items go to the manager as material instead.

- Default: 7
- Allowed: >= 1, <= 10
- Applies: at the scheduler's next check, within a minute

### scheduler.strategy_lab

Costs and thresholds of the strategy library's shadow ledger.

- Default: see the keys below it
- Allowed: see the type
- Applies: at the scheduler's next check, within a minute

### scheduler.strategy_lab.cost_bps

Cost per buy and per sell in basis points, fees and slippage together.

- Default: 10
- Allowed: >= 0, <= 100
- Applies: at the scheduler's next check, within a minute

### scheduler.strategy_lab.backtest_days

Sessions before a strategy's start date that make up its backtest.

- Default: 250
- Allowed: >= 20, <= 1000
- Applies: at the scheduler's next check, within a minute

### scheduler.strategy_lab.min_live_days

A strategy stays on trial until its live record has this many sessions.

- Default: 40
- Allowed: >= 1, <= 500
- Applies: at the scheduler's next check, within a minute

### scheduler.strategy_lab.min_entries

It also stays on trial until this many live entries are 5 sessions old.

- Default: 20
- Allowed: >= 1, <= 500
- Applies: at the scheduler's next check, within a minute

### scheduler.strategy_lab.demote_hit_rate

Past trial, a share of entries beating SPY over 5 sessions below this demotes it (0.45 = 45%).

- Default: 0.45
- Allowed: >= 0, <= 1
- Applies: at the scheduler's next check, within a minute

## meeting

Changes to this file apply: from the next meeting (a running one keeps its config)

### meeting.meetings

The meeting kinds (premarket, lite, news and so on) and their stages.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.stages

The stages of this meeting kind, in order.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.stages.*.kind

Which coded stage runs.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.stages.*.roles

The roles that take part in this stage.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.debate_rounds

Rounds of the bull and bear debate.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.countdown_s

Seconds of countdown before orders are sent; empty for no countdown.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.llm_timeout_s

Longest wait for one LLM reply, in seconds.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.meeting_timeout_s

Longest a whole meeting may run, in seconds; the rest holds.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.inbox_checkpoints

Check for user messages between stages; cannot be turned off.

- Default: True
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.require_grounded_reports

Analysts must cite real tool results; uncited claims are dropped.

- Default: True
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.track_record_in_briefing

Each analyst sees its own last 3 calls on the symbol, with how they turned out, before it writes its report.

- Default: True
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.list_pass_goal

How many symbols must get a buy or overweight before more rounds of choosing symbols stop; only matters with max_list_rounds above 1.

- Default: 1
- Allowed: >= 1, <= 10
- Applies: from the next meeting (a running one keeps its config)

### meeting.meetings.*.max_list_rounds

Most rounds of choosing symbols in one meeting. After a round with no buy, the list review picks the next symbols from the list, until one passes, the list is used up or this many rounds ran.

- Default: 1
- Allowed: >= 1, <= 5
- Applies: from the next meeting (a running one keeps its config)

### meeting.attendance

Who attends every meeting and how the manager calls others in.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.attendance.core

Roles at every meeting; every other role in a stage is on the bench.

- Default: manager, research_manager, trader, portfolio_manager, technical_analyst
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.attendance.max_analyst_invites

Most bench analysts the manager may call in per symbol; debates and pinned roles do not count.

- Default: 3
- Allowed: >= 0
- Applies: from the next meeting (a running one keeps its config)

### meeting.attendance.dispatch_model

The model the manager uses to call roles in; empty for its own model.

- Default: empty
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.attendance.checkpoint_timeout_s

Longest wait for one attendance checkpoint, whatever the meeting kind's llm_timeout_s says.

- Default: 15
- Allowed: >= 1, <= 120
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection

The coach's weekly reflection and the limits on what it may change.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.enabled

Reflect every week while the scheduler runs; by hand it always works.

- Default: True
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.weekday

Day of the weekly reflection: 0 is Monday, 4 is Friday.

- Default: 4
- Allowed: >= 0, <= 6
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.at

New York time after which the weekly reflection starts.

- Default: 16:30:00
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.coach

The LLM role that reflects; it sits in no meeting stage.

- Default: coach
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.lookback_days

How many days of finished meetings the coach reviews.

- Default: 7
- Allowed: >= 1, <= 60
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.max_interviews

Most roles the coach interviews in one reflection.

- Default: 3
- Allowed: >= 0, <= 5
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.max_lessons_per_role

Most active lessons a role reads; a full list can only be replaced.

- Default: 5
- Allowed: >= 1, <= 10
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.lesson_max_chars

Longest lesson, in characters (lessons are English).

- Default: 200
- Allowed: >= 50, <= 1000
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.lesson_ttl_days

A lesson the coach has not confirmed for this long expires.

- Default: 30
- Allowed: >= 1, <= 365
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.prompt_growth_limit

A rewritten prompt may be at most this much longer (0.2 = 20%).

- Default: 0.2
- Allowed: >= 0, <= 1
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.use_user_feedback

The coach reads the messages you sent to a role with @ (and the role's answer), and interviews the roles you pushed back on first.

- Default: True
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.feedback_max_items

Most user messages shown to the coach in one reflection; the newest.

- Default: 30
- Allowed: >= 1, <= 100
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.lesson_min_sample

A lesson drawn from how calls turned out needs at least this many scored 1-day calls by the role; a lesson about a process mistake needs none. 0 turns the check off.

- Default: 20
- Allowed: >= 0, <= 200
- Applies: from the next meeting (a running one keeps its config)

### meeting.reflection.lessons_need_approval

Roles whose new or replaced lessons wait for your approval on the growth page instead of taking effect at once (they set ratings and sizes).

- Default: portfolio_manager, trader
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.provider_breaker

When a failing LLM provider is paused.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.provider_breaker.failures

Provider errors in a row before calls to it are paused.

- Default: 3
- Allowed: >= 1, <= 20
- Applies: from the next meeting (a running one keeps its config)

### meeting.provider_breaker.pause_minutes

How long a paused provider is skipped before one trial call.

- Default: 15
- Allowed: >= 1, <= 240
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery

Retries by failure reason, and the absence report.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.enabled

Off means a failed call marks the role absent at once, as before.

- Default: True
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.retry_budget_s

Most seconds one meeting may spend waiting and retrying in total.

- Default: 90
- Allowed: >= 0, <= 600
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.alert_cooldown_minutes

A key or balance problem on the same provider is pushed once per this.

- Default: 60
- Allowed: >= 5, <= 1440
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules

Retries and waits for each failure reason.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.timeout

The model did not answer in time.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.timeout.retries

Extra attempts after the first one fails for this reason.

- Default: 1
- Allowed: >= 0, <= 3
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.timeout.wait_s

Seconds to wait before each extra attempt.

- Default: 0
- Allowed: >= 0, <= 120
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.rate_limit

The provider said too many requests.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.rate_limit.retries

Extra attempts after the first one fails for this reason.

- Default: 1
- Allowed: >= 0, <= 3
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.rate_limit.wait_s

Seconds to wait before each extra attempt.

- Default: 0
- Allowed: >= 0, <= 120
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.overloaded

The provider had a server error or was overloaded.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.overloaded.retries

Extra attempts after the first one fails for this reason.

- Default: 1
- Allowed: >= 0, <= 3
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.overloaded.wait_s

Seconds to wait before each extra attempt.

- Default: 0
- Allowed: >= 0, <= 120
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.connection

The connection to the provider failed.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.connection.retries

Extra attempts after the first one fails for this reason.

- Default: 1
- Allowed: >= 0, <= 3
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.connection.wait_s

Seconds to wait before each extra attempt.

- Default: 0
- Allowed: >= 0, <= 120
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.bad_answer

The answer was empty, cut off or unusable.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.bad_answer.retries

Extra attempts after the first one fails for this reason.

- Default: 1
- Allowed: >= 0, <= 3
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.rules.bad_answer.wait_s

Seconds to wait before each extra attempt.

- Default: 0
- Allowed: >= 0, <= 120
- Applies: from the next meeting (a running one keeps its config)

### meeting.recovery.fallback_models

Backup models, in order, tried when a role's own provider keeps failing (timeout, rate limit, overload, connection, paused, rejected key or empty balance). Each needs a price in pricing.yaml; one whose provider has no key in .env, or is the provider that just failed, is skipped. Empty means no backup.

- Default: []
- Allowed: at most 4 items or characters
- Applies: from the next meeting (a running one keeps its config)

## roles

Changes to this file apply: from the next meeting (a running one keeps its config)

### roles.roles

Every role: its model, prompt, tools and skills.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.id

Fixed role id used in meetings and @mentions.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.display_name

Name shown on the page.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.kind

llm roles call a model; code roles run fixed code.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.model

The model an llm role calls.

- Default: empty
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.prompt

Prompt file path relative to the project root.

- Default: empty
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.mcp_servers

Data tool servers this role may call; only the execution role may use broker-trading.

- Default: 
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.tools

Optional per-server allow list; a server not named here gives all its tools.

- Default: {}
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.skills

Extra instruction files from skills/ added to the prompt.

- Default: 
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### roles.roles.*.description

What this role does and when it helps; the manager reads it when choosing whom to call in.

- Default: 
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

## guard

Changes to this file apply: after a restart (docker compose restart guard)

### guard.tick_s

Seconds between guard checks.

- Default: 5.0
- Allowed: >= 0.5, <= 3600
- Applies: after a restart (docker compose restart guard)

### guard.sell_offset_pct

Guard sell limit is the quote times (1 - this); must stay within the risk limit price deviation.

- Default: 0.005
- Allowed: >= 0, < 0.05
- Applies: after a restart (docker compose restart guard)

### guard.stop_atr

Stop loss at entry minus this many ATR(14).

- Default: 2
- Allowed: > 0, <= 20
- Applies: after a restart (docker compose restart guard)

### guard.take_atr

Take profit at entry plus this many ATR(14).

- Default: 3
- Allowed: > 0, <= 50
- Applies: after a restart (docker compose restart guard)

### guard.inverse_max_days

Inverse ETFs are closed after this many trading days.

- Default: 5
- Allowed: >= 1, <= 60
- Applies: after a restart (docker compose restart guard)

### guard.account_alert_drawdown_pct

Push a notice once a day while the whole account, core ETF included, is this far below its highest value. It only tells you; it sells nothing.

- Default: 0.20
- Allowed: > 0, < 1
- Applies: after a restart (docker compose restart guard)

### guard.alert_after_s

Push an alert once the broker gateway has been unreachable this many seconds.

- Default: 60.0
- Allowed: > 0, <= 86400
- Applies: after a restart (docker compose restart guard)

### guard.retry_after_s

Wait before re-sending a guard sell that was rejected or cancelled.

- Default: 60.0
- Allowed: > 0, <= 86400
- Applies: after a restart (docker compose restart guard)

### guard.max_attempts

Guard sells per reason, symbol and day.

- Default: 3
- Allowed: >= 1, <= 20
- Applies: after a restart (docker compose restart guard)

### guard.broker_readonly_url [file only]

Address of the read-only broker gateway.

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart guard)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

### guard.broker_trading_url [file only]

Address of the trading broker gateway.

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart guard)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

### guard.data_dir [file only]

Where guard.db lives, relative to the project root.

- Default: data
- Allowed: see the type
- Applies: after a restart (docker compose restart guard)
- Why it is locked: A data location: moving it would hide existing data or switch a guard off.

## universe

Changes to this file apply: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.stocks

Stocks the broker may buy, each with its sector ETF.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.stocks.*.sector

The sector ETF this stock belongs to.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.etfs

ETFs the broker may buy, each with its group.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.etfs.*.group

index, sector or haven; sector ETFs are what stocks belong to.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.etfs.*.name

A display name for the page.

- Default: empty
- Allowed: at most 80 items or characters
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.inverse_etfs

Maps each 1x inverse ETF to the index ETF it shorts, e.g. SH -> SPY.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.seed

How the consideration list is generated from the pool.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.seed.always

Symbols that are always on the list.

- Default: SPY, QQQ
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.seed.top_sectors

How many of the strongest sector ETFs go on the list.

- Default: 3
- Allowed: >= 1, <= 11
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.seed.havens_below_breadth

Haven ETFs are added when market breadth is below this score.

- Default: 40
- Allowed: >= 0, <= 100
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.seed.stocks_per_sector

Most stocks taken from each chosen sector.

- Default: 3
- Allowed: >= 0, <= 10
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.seed.max_stocks

Most stocks on the list in total.

- Default: 8
- Allowed: >= 0, <= 30
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.seed.trend_sma_days

Moving-average length of the trend test.

- Default: 50
- Allowed: >= 2, <= 400
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.seed.return_days

Look-back days of the return that ranks sectors and stocks.

- Default: 20
- Allowed: >= 1, <= 250
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic

Symbols found each day by rule and added for a few days.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic.enabled

Turn the daily search on. Off, the pool is only the hand-made list.

- Default: False
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic.file

Where the day's finds are kept; the backend and the broker both read it.

- Default: data/dynamic_pool.json
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic.max_entries

Most dynamic symbols in the pool at once.

- Default: 10
- Allowed: >= 1, <= 30
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic.valid_days

Days a find stays in the pool before it must be found again.

- Default: 5
- Allowed: >= 1, <= 20
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic.min_market_cap_billion

Smallest market value, in billions of US dollars.

- Default: 50
- Allowed: >= 1, <= 5000
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic.min_price_usd

Lowest share price.

- Default: 5
- Allowed: >= 1, <= 1000
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic.min_dollar_volume_million

Smallest average daily trading value over 20 days, in millions of US dollars.

- Default: 25
- Allowed: >= 1, <= 10000
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.dynamic.strength_top_pct

A stock counts as a strength leader when its 20-day and 60-day return against SPY are both in this top share (percent) of the index.

- Default: 10
- Allowed: >= 1, <= 50
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core

The broad-market ETF held beside the stocks.

- Default: see the keys below it
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core.enabled

Hold a core ETF. Off, no meeting reviews one and none is bought.

- Default: False
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core.symbol

The ETF to hold; it must not be listed elsewhere in this file.

- Default: SPYM
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core.weak_weight_pct

Target weight when SPY is clearly below its 200-day average.

- Default: 0.20
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core.middle_weight_pct

The weight the meeting may choose instead of the rule's, with a reason.

- Default: 0.30
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core.strong_weight_pct

Target weight when SPY is clearly above its 200-day average; also the most the broker lets the core ETF grow to by buying.

- Default: 0.40
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core.band_pct

How far SPY must be from its 200-day average to count as clearly above or below; in between the target stays as it is.

- Default: 0.02
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core.drop_pct

A fall of SPY this large over 5 sessions calls an extra review that may only cut or keep the weight.

- Default: 0.07
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

### universe.core.drift_pct

With the target unchanged, trade only once the weight is this far off.

- Default: 0.05
- Allowed: > 0, < 1
- Applies: from the next meeting (a running one keeps its config); after a restart (docker compose restart broker)

## pricing

Changes to this file apply: from the next meeting (a running one keeps its config)

### pricing.models

Price per model name; a model without a price cannot be used.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### pricing.models.*.input_per_mtok_usd

USD per million input tokens.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 0, <= 100000
- Applies: from the next meeting (a running one keeps its config)

### pricing.models.*.output_per_mtok_usd

USD per million output tokens.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 0, <= 100000
- Applies: from the next meeting (a running one keeps its config)

### pricing.models.*.cache_read_per_mtok_usd

USD per million prompt tokens read from the cache.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 0, <= 100000
- Applies: from the next meeting (a running one keeps its config)

### pricing.models.*.cache_write_per_mtok_usd

Price of writing the prompt cache; unset means 1.25x the input price.

- Default: empty
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### pricing.models.*.provider

Who serves this model; the key comes from that provider's .env entry.

- Default: anthropic
- Allowed: see the type
- Applies: from the next meeting (a running one keeps its config)

### pricing.usd_to_aud

The one USD to AUD rate used to show costs in AUD.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, <= 100
- Applies: from the next meeting (a running one keeps its config)

## backend

Changes to this file apply: after a restart (docker compose restart backend)

### backend.host [file only]

The address the backend listens on; always loopback (file-only). A container overrides it with AI_TRADER_BIND_HOST, never the file.

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart backend)
- Why it is locked: Who can reach the backend; a wrong value could lock you out or expose it.

### backend.port

The port of the web page. Changing it moves the page: a container must publish the same port and a Tailscale forward must follow.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1024, <= 65535
- Applies: after a restart (docker compose restart backend)

### backend.data_dir [file only]

meetings.db and checkpoints.db live here; relative to the project root.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart backend)
- Why it is locked: A data location: moving it would hide existing data or switch a guard off.

### backend.broker_readonly_url [file only]

Address of the read-only broker gateway (file-only).

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart backend)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

### backend.broker_trading_url [file only]

Address of the trading broker gateway (file-only).

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart backend)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

### backend.llm

fake for free runs; real (or the older name anthropic) calls each role's model at its provider, as pricing.yaml says.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart backend)

### backend.allow_manual_meetings

Lets the web page start meetings by hand (demos, before the scheduler).

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart backend)

### backend.allowed_hosts

Host names the page may be opened under, e.g. the Tailscale name. It must keep 127.0.0.1 or localhost so the page stays reachable from this machine.

- Default: 127.0.0.1, localhost
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart backend)

## broker

Changes to this file apply: after a restart (docker compose restart broker)

### broker.adapter [file only]

fake keeps a memory account; moomoo talks to OpenD. File-only.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)
- Why it is locked: Real-money and broker-routing choices are decided in the file and need a restart (risk and real-money decisions are config-file only).

### broker.readonly_port [file only]

Port of the read-only broker gateway.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1024, <= 65535
- Applies: after a restart (docker compose restart broker)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

### broker.trading_port [file only]

Port of the trading broker gateway.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1024, <= 65535
- Applies: after a restart (docker compose restart broker)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

### broker.db_path [file only]

Relative paths resolve against the project root.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)
- Why it is locked: A data location: moving it would hide existing data or switch a guard off.

### broker.stop_file [file only]

Relative paths resolve against the project root.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)
- Why it is locked: A safety switch such as the stop file; changing it would hide the kill switch.

### broker.virtual_capital_usd [file only]

A number keeps a virtual ledger of that much USD (moomoo only); null sizes from the whole broker account. File-only: it sizes every position.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)
- Why it is locked: Real-money and broker-routing choices are decided in the file and need a restart (risk and real-money decisions are config-file only).

### broker.allow_fractional_shares

Let orders carry fractional share counts.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)

### broker.broker_call_timeout_s

A broker call slower than this is abandoned; an order send becomes uncertain.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, <= 600
- Applies: after a restart (docker compose restart broker)

### broker.order_poll_interval_s

Seconds between background order reconciliation rounds.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, <= 3600
- Applies: after a restart (docker compose restart broker)

### broker.unconfirmed_order_grace_s

Seconds the broker may not know an unconfirmed order before it is lost.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 0, <= 86400
- Applies: after a restart (docker compose restart broker)

### broker.fake

Needed by the fake adapter.

- Default: empty
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)

### broker.fake.initial_cash_usd

Starting cash of the in-memory fake account.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0
- Applies: after a restart (docker compose restart broker)

### broker.fake.quotes_usd

Fixed quote per symbol the fake broker answers with.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)

### broker.fake.earnings_dates

Fake earnings dates, for tests of the earnings blackout.

- Default: set by the code
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)

### broker.moomoo

Needed by the moomoo adapter.

- Default: empty
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)

### broker.moomoo.host [file only]

OpenD host; file-only.

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart broker)
- Why it is locked: Real-money and broker-routing choices are decided in the file and need a restart (risk and real-money decisions are config-file only).

### broker.moomoo.port [file only]

OpenD port; file-only.

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1, <= 65535
- Applies: after a restart (docker compose restart broker)
- Why it is locked: Real-money and broker-routing choices are decided in the file and need a restart (risk and real-money decisions are config-file only).

### broker.moomoo.trd_env [file only]

SIMULATE trades a paper account. REAL trades real money: it needs a named account, its own db_path, and trading unlocked by hand in OpenD. File-only.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)
- Why it is locked: Real-money and broker-routing choices are decided in the file and need a restart (risk and real-money decisions are config-file only).

### broker.moomoo.security_firm [file only]

e.g. FUTUAU for moomoo Australia; None lets OpenD choose.

- Default: empty
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)
- Why it is locked: Real-money and broker-routing choices are decided in the file and need a restart (risk and real-money decisions are config-file only).

### broker.moomoo.acc_id [secret, never shown on the page, file only]

Account id from OpenD, required for REAL; keep it in config/local only, never in git.

- Default: empty
- Allowed: see the type
- Applies: after a restart (docker compose restart broker)

## data

Changes to this file apply: after a restart (docker compose restart backend)

### data.moomoo_enabled

Use moomoo OpenD for quotes first; yfinance answers when it cannot.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart backend)

### data.moomoo_host [file only]

OpenD host (file-only).

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart backend)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

### data.moomoo_port [file only]

OpenD port (file-only).

- Default: required, no default in the code; see the example file in config
- Allowed: >= 1, <= 65535
- Applies: after a restart (docker compose restart backend)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

### data.yfinance_enabled

Use yfinance (Yahoo) as the fallback quote and fundamentals source.

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart backend)

### data.breadth_detail_url [file only]

Market breadth detail file (a fixed fetch target, file-only).

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart backend)
- Why it is locked: A fixed fetch target; the code never fetches an address the page typed.

### data.breadth_summary_url [file only]

Market breadth summary file (a fixed fetch target, file-only).

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart backend)
- Why it is locked: A fixed fetch target; the code never fetches an address the page typed.

### data.cache_dir [file only]

Relative to the project root; git-ignored (third-party data).

- Default: required, no default in the code; see the example file in config
- Allowed: see the type
- Applies: after a restart (docker compose restart backend)
- Why it is locked: A data location: moving it would hide existing data or switch a guard off.

### data.request_timeout_s

Longest wait for one data request.

- Default: required, no default in the code; see the example file in config
- Allowed: > 0, <= 300
- Applies: after a restart (docker compose restart backend)

### data.max_news_items

Most headlines one news request may return, whatever the caller asks.

- Default: 20
- Allowed: >= 1, <= 100
- Applies: after a restart (docker compose restart backend)

### data.max_bars

Most daily bars one bars request may return.

- Default: 250
- Allowed: >= 1, <= 1000
- Applies: after a restart (docker compose restart backend)

### data.indicator_history_days

Daily bars read to compute the indicators; the 200-day average needs 200.

- Default: 250
- Allowed: >= 200, <= 1000
- Applies: after a restart (docker compose restart backend)

### data.moomoo_cool_down_s

After a moomoo timeout its calls are skipped for this long.

- Default: 60.0
- Allowed: >= 1, <= 3600
- Applies: after a restart (docker compose restart backend)

### data.breadth_max_stale_trading_days

Breadth data older than this many trading days is reported as stale.

- Default: 5
- Allowed: >= 1, <= 30
- Applies: after a restart (docker compose restart backend)

### data.broker_readonly_url [file only]

The broker gateway's read-only MCP endpoint, for the risk-status server.

- Default: required, no default in the code; see the example file in config
- Allowed: at least 1 items or characters
- Applies: after a restart (docker compose restart backend)
- Why it is locked: Where processes find each other; a wrong value would cut the link.

## newswatch

Changes to this file apply: as soon as it is saved

### newswatch.enabled

Run the monitor inside the backend.

- Default: False
- Allowed: see the type
- Applies: after a restart (docker compose restart backend)

### newswatch.contact [secret, never shown on the page, file only]

A contact string for SEC and BLS (they ask automated clients to declare one in the User-Agent). Personal: set it only in config/local.

- Default: empty
- Allowed: see the type
- Applies: as soon as it is saved
- Why it is locked: Secrets stay in .env or the file; the page never shows or sets them.

### newswatch.max_item_age_minutes

Older items are stored but never triaged (feeds repeat old entries).

- Default: 120
- Allowed: >= 1, <= 1440
- Applies: as soon as it is saved

### newswatch.retention_days

Stored items older than this are deleted.

- Default: 14
- Allowed: >= 1, <= 90
- Applies: as soon as it is saved

### newswatch.near_duplicate_minutes

Window in which similar headlines count as the same story.

- Default: 180
- Allowed: >= 1, <= 1440
- Applies: as soon as it is saved

### newswatch.near_duplicate_similarity

Headlines this similar within the window are the same story.

- Default: 0.8
- Allowed: > 0, <= 1
- Applies: as soon as it is saved

### newswatch.exact_duplicate_hours

The same normalized headline within this many hours is a duplicate.

- Default: 24
- Allowed: >= 1, <= 168
- Applies: as soon as it is saved

### newswatch.queue_size

Items waiting for triage; past it new ones are dropped and counted.

- Default: 500
- Allowed: >= 10, <= 5000
- Applies: as soon as it is saved

### newswatch.purge_every_minutes

How often retention and the briefing expiry run.

- Default: 60
- Allowed: >= 1, <= 1440
- Applies: as soon as it is saved

### newswatch.holdings_cache_s

Holdings and the consideration list are read from the broker and the store at most this often while news arrives.

- Default: 60
- Allowed: >= 5, <= 600
- Applies: as soon as it is saved

### newswatch.fetch_timeout_s

Longest wait for one source fetch.

- Default: 20.0
- Allowed: >= 2, <= 120
- Applies: as soon as it is saved

### newswatch.backoff_start_s

First wait after a source fails; it doubles each failure.

- Default: 5.0
- Allowed: >= 1, <= 600
- Applies: as soon as it is saved

### newswatch.backoff_max_s

Longest wait between restarts of a failing source.

- Default: 300.0
- Allowed: >= 5, <= 3600
- Applies: as soon as it is saved

### newswatch.sources

Which news sources run and how often they poll.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.alpaca

Alpaca news stream (needs keys in .env).

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.alpaca.enabled

Alpaca news WebSocket (free on a paper account; keys in .env).

- Default: True
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.alpaca.backfill_items

Items fetched over REST after each (re)connect to cover a gap.

- Default: 20
- Allowed: >= 0, <= 50
- Applies: as soon as it is saved

### newswatch.sources.fed

Federal Reserve press releases.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.fed.enabled

Fetch this source.

- Default: True
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.fed.interval_s

Seconds between polls of the Fed feeds.

- Default: 60.0
- Allowed: >= 10, <= 86400
- Applies: as soon as it is saved

### newswatch.sources.fed.feeds

monetary is FOMC and rate items; all adds speeches and other releases.

- Default: monetary, all
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.white_house

White House presidential actions.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.white_house.enabled

Fetch this source.

- Default: True
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.white_house.interval_s

The feed is about 500 KB; polled with ETag so an unchanged feed is cheap.

- Default: 300.0
- Allowed: >= 60, <= 86400
- Applies: as soon as it is saved

### newswatch.sources.federal_register

Federal Register notices.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.federal_register.enabled

Fetch this source.

- Default: True
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.federal_register.interval_s

Seconds between polls of the Federal Register.

- Default: 300.0
- Allowed: >= 60, <= 86400
- Applies: as soon as it is saved

### newswatch.sources.federal_register.include_trade_notices

Also read International Trade Administration notices. Many are routine duty orders, so they pass the filter only on a tariff keyword.

- Default: False
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.ustr

US Trade Representative press releases.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.ustr.enabled

Off: the feed answered 200 on 2026-12-05 but its newest items were years old.

- Default: False
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.ustr.interval_s

Seconds between polls of the USTR feed.

- Default: 600.0
- Allowed: >= 60, <= 86400
- Applies: as soon as it is saved

### newswatch.sources.sec_edgar

SEC EDGAR current filings (needs contact).

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.sec_edgar.enabled

Needs ``contact``; SEC returns 403 to a request that declares none.

- Default: False
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.sec_edgar.interval_s

SEC allows 10 requests a second; one request a minute is far below.

- Default: 60.0
- Allowed: >= 30, <= 86400
- Applies: as soon as it is saved

### newswatch.sources.bls

BLS release calendar (needs contact).

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.bls.enabled

Needs ``contact``; BLS returns 403 to a request that declares none.

- Default: False
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.sources.bls.refresh_minutes

How often the release calendar is fetched again.

- Default: 360
- Allowed: >= 30, <= 1440
- Applies: as soon as it is saved

### newswatch.sources.bls.lead_minutes

Heads-up this long before a high-impact release.

- Default: 30
- Allowed: >= 1, <= 240
- Applies: as soon as it is saved

### newswatch.sources.bls.high_impact

A release whose title contains one of these gets a heads-up.

- Default: Employment Situation, Consumer Price Index, Producer Price Index, Job Openings and Labor Turnover, Employment Cost Index
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.earnings

Earnings-day items and results headlines.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.earnings.enabled

Emit 'earnings today or tomorrow' items and tag results headlines.

- Default: True
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.earnings.check_every_minutes

How often held and listed symbols are checked for a near earnings date.

- Default: 60
- Allowed: >= 5, <= 1440
- Applies: as soon as it is saved

### newswatch.earnings.days_ahead

0 alerts on the day only; 1 also the day before.

- Default: 1
- Allowed: >= 0, <= 3
- Applies: as soon as it is saved

### newswatch.earnings.result_patterns

Regular expressions (case-insensitive) that mark a headline as results.

- Default: 8 items, see the example file
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.filter

The rule filter that decides what a model judges.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.filter.benchmarks

Index ETFs; news naming one always passes.

- Default: SPY, QQQ, IWM, DIA
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.filter.mega_caps

Names that move the whole market; news naming one passes.

- Default: 7 items, see the example file
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.filter.keywords

A headline containing one (case-insensitive) passes even with no symbol.

- Default: 20 items, see the example file
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.filter.high_impact_keywords

Official items with one of these get the fail-safe score when the model cannot be used; all other official items get a low one.

- Default: 13 items, see the example file
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.filter.max_per_hour

Most items sent to triage per hour; past it only held names, earnings and official macro items go on, up to a hard cap of this number times ``hard_cap_factor``.

- Default: 40
- Allowed: >= 1, <= 1000
- Applies: as soon as it is saved

### newswatch.filter.hard_cap_factor

The hard hourly cap for held names, earnings and official macro items is ``max_per_hour`` times this.

- Default: 2
- Allowed: >= 1, <= 10
- Applies: as soon as it is saved

### newswatch.triage

The model that scores each item.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.triage.model

A model priced in pricing.yaml. Empty uses the cheapest one priced there.

- Default: empty
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.triage.batch_size

Most items judged in one call.

- Default: 8
- Allowed: >= 1, <= 20
- Applies: as soon as it is saved

### newswatch.triage.batch_wait_s

How long items wait to fill a batch; an official macro item goes at once.

- Default: 20.0
- Allowed: >= 0, <= 300
- Applies: as soon as it is saved

### newswatch.triage.timeout_s

Longest wait for one triage call.

- Default: 45.0
- Allowed: >= 5, <= 300
- Applies: as soon as it is saved

### newswatch.triage.daily_budget_usd

Triage spend cap per New York day, on top of the shared LLM budgets.

- Default: 1.00
- Allowed: > 0
- Applies: as soon as it is saved

### newswatch.triage.fail_safe_score

Score of a high-impact official item when the model cannot be used.

- Default: 8
- Allowed: >= 0, <= 10
- Applies: as soon as it is saved

### newswatch.triage.default_rule_score

Score the rules give any other item when the model cannot be used.

- Default: 3
- Allowed: >= 0, <= 10
- Applies: as soon as it is saved

### newswatch.triage.max_listed_symbols

Most symbols per group (held, listed, benchmarks) named in the triage prompt; a cap on prompt size.

- Default: 30
- Allowed: >= 1, <= 200
- Applies: as soon as it is saved

### newswatch.waker

When a scored item alerts you or starts a meeting.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.waker.threshold

Minimum score to alert.

- Default: 8
- Allowed: >= 1, <= 10
- Applies: as soon as it is saved

### newswatch.waker.urgencies

Only these urgencies may alert.

- Default: now, today
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.waker.window_start

New York time alerts may start (US pre-market opens at 4:00).

- Default: 04:00:00
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.waker.window_end

New York time alerts stop.

- Default: 16:00:00
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.waker.trading_days_only

Alert only on US trading days.

- Default: True
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.waker.cooldown_minutes

Minimum gap between two alerts.

- Default: 30
- Allowed: >= 0, <= 720
- Applies: as soon as it is saved

### newswatch.waker.max_per_day

Most alerts per New York day. The shared daily and monthly LLM budgets are the real limit; this only keeps a burst of news from turning into a burst of meetings.

- Default: 6
- Allowed: >= 1, <= 50
- Applies: as soon as it is saved

### newswatch.waker.briefing_threshold

Minimum score for an item that woke nothing to wait for the next meeting. Urgent items a gate held back always wait, whatever their score.

- Default: 5
- Allowed: >= 1, <= 10
- Applies: as soon as it is saved

### newswatch.waker.same_story_similarity

A headline this similar to one already alerted today is the same story.

- Default: 0.6
- Allowed: > 0, <= 1
- Applies: as soon as it is saved

### newswatch.waker.notify

Push a message when an alert fires: the headline, why it matters and what the room is doing about it.

- Default: True
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.waker.push_wait_s

The push for an alert waits for the manager's check, so it can say whether a meeting is coming. If the check has not answered after this many seconds the push goes out saying the room is still deciding.

- Default: 15.0
- Allowed: >= 0.1, <= 120
- Applies: as soon as it is saved

### newswatch.waker.meeting_kinds

Meeting kinds to start on an escalation; the first one meeting.yaml has.

- Default: news, lite
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.waker.max_symbols

Most symbols a news meeting is started with.

- Default: 3
- Allowed: >= 1, <= 10
- Applies: as soon as it is saved

### newswatch.briefing

Items that wait for the next meeting.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### newswatch.briefing.max_items

Most queued items a meeting is shown, by score then recency; the rest wait for the next meeting.

- Default: 8
- Allowed: >= 1, <= 30
- Applies: as soon as it is saved

### newswatch.briefing.expire_hours

Queued items nobody has seen are dropped after this long. Items a meeting has shown stay as history for the usual retention.

- Default: 18
- Allowed: >= 1, <= 168
- Applies: as soon as it is saved

## notify

Changes to this file apply: as soon as it is saved

### notify.telegram

How the Telegram push is written, and replying to it from your phone.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### notify.telegram.role_line_chars

Longest summary of a role's last words in the finished-meeting push.

- Default: 140
- Allowed: >= 20, <= 200
- Applies: as soon as it is saved

### notify.telegram.inbound

Your replies from the phone.

- Default: see the keys below it
- Allowed: see the type
- Applies: as soon as it is saved

### notify.telegram.inbound.enabled

Read your replies on Telegram and pass them to the meeting. Off by default; only your own chat is ever listened to.

- Default: False
- Allowed: see the type
- Applies: as soon as it is saved

### notify.telegram.inbound.window_hours

A message that is not a reply to a push goes to the newest meeting that is running or ended within this many hours.

- Default: 12
- Allowed: >= 1, <= 72
- Applies: as soon as it is saved

### notify.telegram.inbound.reply_timeout_s

How long to wait for a role's answer before saying it is still working.

- Default: 120
- Allowed: >= 10, <= 600
- Applies: as soon as it is saved

### notify.telegram.inbound.max_per_hour

Most messages taken from you per hour; the rest get a fixed refusal.

- Default: 20
- Allowed: >= 1, <= 200
- Applies: as soon as it is saved

### notify.telegram.inbound.poll_timeout_s

Seconds one Telegram long poll waits for news.

- Default: 30
- Allowed: >= 5, <= 50
- Applies: as soon as it is saved
