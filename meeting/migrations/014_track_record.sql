CREATE TABLE calls (
    call_id TEXT PRIMARY KEY,
    meeting_id TEXT NOT NULL,
    role_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('analyst', 'trader', 'final')),
    made_at_utc TEXT NOT NULL,
    entry_day TEXT NOT NULL,
    label TEXT NOT NULL,
    signal TEXT NOT NULL,
    detail_json TEXT NOT NULL
);
CREATE INDEX calls_by_role ON calls (role_id, symbol, entry_day);
CREATE TABLE track_record_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    at_utc TEXT NOT NULL,
    content_json TEXT NOT NULL
);
