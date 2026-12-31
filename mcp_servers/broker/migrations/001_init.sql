-- trading.db: written only by the broker gateway.
-- Decimals are stored as TEXT, times as UTC ISO 8601 TEXT.

CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    decision_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty TEXT NOT NULL,
    limit_price_usd TEXT NOT NULL,
    rating TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    rejections_json TEXT NOT NULL,
    broker_raw_json TEXT NOT NULL DEFAULT '{}',
    created_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL
);

CREATE INDEX orders_by_decision ON orders (decision_id);
CREATE INDEX orders_by_status ON orders (status);

CREATE TABLE order_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL REFERENCES orders (order_id),
    status TEXT NOT NULL,
    at_utc TEXT NOT NULL,
    broker_raw_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE fills (
    fill_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders (order_id),
    qty TEXT NOT NULL,
    price_usd TEXT NOT NULL,
    filled_at_utc TEXT NOT NULL
);

CREATE TABLE risk_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at_utc TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty TEXT NOT NULL,
    limit_price_usd TEXT NOT NULL,
    source TEXT NOT NULL,
    is_approved INTEGER NOT NULL,
    rejections_json TEXT NOT NULL
);

CREATE TABLE risk_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    trading_date TEXT NOT NULL,
    day_baseline_equity_usd TEXT NOT NULL,
    peak_equity_usd TEXT NOT NULL,
    opening_orders_today INTEGER NOT NULL,
    is_daily_loss_halted INTEGER NOT NULL,
    is_drawdown_halted INTEGER NOT NULL
);

CREATE TABLE cooldowns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    stopped_out_on TEXT NOT NULL
);

CREATE TABLE account_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at_utc TEXT NOT NULL,
    cash_usd TEXT NOT NULL,
    equity_usd TEXT NOT NULL,
    positions_json TEXT NOT NULL,
    cash_flow_usd TEXT NOT NULL
);
