-- The manager's attendance review at each meeting close, and the roles the user
-- pinned on the roles page, per meeting kind.
CREATE TABLE attendance_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_at TEXT NOT NULL,
    review_json TEXT NOT NULL
);
CREATE INDEX attendance_reviews_kind ON attendance_reviews (kind, review_id);
CREATE TABLE attendance_pins (
    kind TEXT PRIMARY KEY,
    roles_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
