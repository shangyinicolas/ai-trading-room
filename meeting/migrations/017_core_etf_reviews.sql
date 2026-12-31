CREATE TABLE core_etf_reviews (
    meeting_id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    reduce_only INTEGER NOT NULL,
    suggested_pct TEXT NOT NULL,
    target_pct TEXT NOT NULL,
    reason TEXT NOT NULL,
    benchmark_usd TEXT NOT NULL,
    average_usd TEXT NOT NULL,
    at_utc TEXT NOT NULL
);
