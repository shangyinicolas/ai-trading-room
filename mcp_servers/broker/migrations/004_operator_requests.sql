-- Operator commands written while the broker is stopped and applied at its next
-- start, under its lock and with live equity.
CREATE TABLE operator_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('clear_drawdown', 'cash_flow')),
    amount_usd TEXT,
    requested_at_utc TEXT NOT NULL,
    applied_at_utc TEXT
);

-- The virtual capital seen at the last start; a change is a deposit or
-- withdrawal, never a gain or loss.
CREATE TABLE virtual_capital (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    amount_usd TEXT NOT NULL
);
