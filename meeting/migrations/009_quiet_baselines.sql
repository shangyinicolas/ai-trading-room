-- What the account, the consideration list and prices looked like after the
-- last full pre-market meeting and its release; the next morning's quiet check
-- compares against the newest row.
CREATE TABLE quiet_baselines (
    baseline_id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    meeting_id TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL,
    holdings_json TEXT NOT NULL,
    list_symbols_json TEXT NOT NULL,
    prices_json TEXT NOT NULL
);
CREATE INDEX quiet_baselines_recorded ON quiet_baselines (recorded_at_utc);
