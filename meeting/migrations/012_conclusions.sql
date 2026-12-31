-- What a meeting concluded, kept so the finished-meeting push can be built
-- from stored facts (after a restart too), and which meetings were already
-- pushed so a resume can never send the same push twice.
CREATE TABLE meeting_conclusions (
    meeting_id TEXT PRIMARY KEY,
    conclusion_json TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
CREATE TABLE meeting_pushes (
    meeting_id TEXT PRIMARY KEY,
    outcome TEXT NOT NULL,
    pushed_at_utc TEXT NOT NULL
);
