-- meetings.db: written only by the backend.
-- Decimals are stored as TEXT, times as UTC ISO 8601 TEXT.

CREATE TABLE meetings (
    meeting_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    trigger TEXT NOT NULL,
    symbols_json TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at_utc TEXT NOT NULL,
    ended_at_utc TEXT
);

CREATE TABLE events (
    meeting_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    at_utc TEXT NOT NULL,
    sender TEXT NOT NULL,
    type TEXT NOT NULL,
    symbol TEXT,
    decision_id TEXT,
    parent_seq INTEGER,
    content_json TEXT NOT NULL,
    PRIMARY KEY (meeting_id, seq)
);

CREATE TABLE decisions (
    decision_id TEXT PRIMARY KEY,
    meeting_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    content_json TEXT NOT NULL,
    at_utc TEXT NOT NULL
);

CREATE TABLE modifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    source_seq INTEGER NOT NULL,
    content_json TEXT NOT NULL,
    at_utc TEXT NOT NULL
);

CREATE TABLE llm_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id TEXT NOT NULL,
    role_id TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cache_read_tokens INTEGER NOT NULL,
    cost_usd TEXT NOT NULL,
    cost_aud TEXT NOT NULL,
    at_utc TEXT NOT NULL
);

CREATE TABLE queued_orders (
    queue_id TEXT PRIMARY KEY,
    meeting_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty TEXT NOT NULL,
    limit_price_usd TEXT NOT NULL,
    rating TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
