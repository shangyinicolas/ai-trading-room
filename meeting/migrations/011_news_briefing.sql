-- Items the news monitor rated as worth knowing but did not wake the room for,
-- waiting for the next meeting. One row per item; the
-- verdict is copied here so the queue reads without the triage row.
CREATE TABLE news_briefing (
    briefing_id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL UNIQUE,
    score INTEGER NOT NULL,
    scope TEXT NOT NULL,
    direction TEXT NOT NULL,
    urgency TEXT NOT NULL,
    affected_symbols_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    reason_queued TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    consumed_by_meeting_id TEXT,
    consumed_at_utc TEXT
);
CREATE INDEX news_briefing_created ON news_briefing (created_at_utc);
CREATE INDEX news_briefing_consumer ON news_briefing (consumed_by_meeting_id);
