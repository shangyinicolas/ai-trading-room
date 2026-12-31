-- The coach's weekly reflections, the lessons it gives roles and the proposals
-- it files for the user to approve.
CREATE TABLE reflections (
    reflection_id INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    headline TEXT,
    summary TEXT,
    interviews_json TEXT NOT NULL DEFAULT '[]',
    notes_json TEXT NOT NULL DEFAULT '[]',
    lesson_changes_json TEXT NOT NULL DEFAULT '[]',
    error TEXT
);
CREATE TABLE lessons (
    lesson_id INTEGER PRIMARY KEY AUTOINCREMENT,
    role_id TEXT NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    reflection_id INTEGER,
    created_at TEXT NOT NULL,
    confirmed_at TEXT NOT NULL,
    ended_at TEXT
);
CREATE INDEX lessons_status ON lessons (status, lesson_id);
CREATE TABLE proposals (
    proposal_id INTEGER PRIMARY KEY AUTOINCREMENT,
    reflection_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    role_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    base_fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    result TEXT,
    decided_at TEXT
);
CREATE INDEX proposals_reflection ON proposals (reflection_id, proposal_id);
