-- Which Telegram message carried which finished-meeting push, so a reply to a
-- push finds its meeting; and the last Telegram update handled, so a restart
-- never handles one twice.
CREATE TABLE push_messages (
    message_id INTEGER PRIMARY KEY,
    meeting_id TEXT NOT NULL,
    sent_at_utc TEXT NOT NULL
);
CREATE TABLE telegram_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
