-- The consideration list: every add or remove, newest last. The
-- current list is the latest seed batch replayed with the changes after it.
CREATE TABLE watchlist_changes (
    change_id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('add', 'remove')),
    reason TEXT NOT NULL,
    source TEXT NOT NULL,
    batch_id TEXT,
    created_at_utc TEXT NOT NULL
);
