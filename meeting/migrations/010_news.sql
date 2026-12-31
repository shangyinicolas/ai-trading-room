-- Items the news monitor read, their triage verdicts and the alerts they
-- caused. Kept 14 days; the monitor deletes older rows.
CREATE TABLE news_items (
    item_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    category TEXT NOT NULL,
    headline TEXT NOT NULL,
    summary TEXT NOT NULL,
    symbols_json TEXT NOT NULL,
    url TEXT,
    published_at_utc TEXT NOT NULL,
    fetched_at_utc TEXT NOT NULL,
    official INTEGER NOT NULL,
    headline_hash TEXT NOT NULL,
    passed_filter INTEGER NOT NULL,
    filter_reason TEXT NOT NULL,
    verdict_json TEXT,
    score INTEGER
);
CREATE INDEX news_items_published ON news_items (published_at_utc);
CREATE INDEX news_items_hash ON news_items (headline_hash);
CREATE TABLE news_alerts (
    alert_id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    score INTEGER NOT NULL,
    action TEXT NOT NULL,
    note TEXT NOT NULL,
    meeting_id TEXT,
    at_utc TEXT NOT NULL
);
CREATE INDEX news_alerts_at ON news_alerts (at_utc);
