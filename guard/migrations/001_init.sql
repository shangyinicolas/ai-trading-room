-- The guard's own memory: when it first saw each position and the stop and
-- take-profit levels fixed at that time, plus which events it already pushed.
CREATE TABLE lots (
    symbol TEXT PRIMARY KEY,
    avg_cost_usd TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    atr_usd TEXT,
    stop_usd TEXT,
    take_usd TEXT
);
CREATE TABLE notified (
    notice_key TEXT PRIMARY KEY
);
