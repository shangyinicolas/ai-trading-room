-- One row per scheduled job (pre-market meeting, order release, a big-move
-- lite meeting). The unique key keeps a restarted backend from running a job
-- twice.
CREATE TABLE scheduler_runs (
    job_key TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    status TEXT NOT NULL,
    meeting_id TEXT,
    reason TEXT,
    at_utc TEXT NOT NULL
);
CREATE INDEX scheduler_runs_by_day ON scheduler_runs (day);
