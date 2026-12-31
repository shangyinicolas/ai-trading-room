CREATE TABLE strategy_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    at_utc TEXT NOT NULL,
    content_json TEXT NOT NULL
);
