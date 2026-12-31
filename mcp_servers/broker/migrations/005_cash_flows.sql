-- Deposits and withdrawals the broker reported, recorded once each so a
-- restart or a repeated query never shifts the circuit breakers twice.
CREATE TABLE cash_flows (
    flow_id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    amount_usd TEXT NOT NULL,
    kind TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
);

-- The last day whose cash flows were fully read; the next start reads on from it.
CREATE TABLE cash_flow_sync (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_day TEXT NOT NULL
);

-- What the equity meant at the last start: the virtual ledger or the whole
-- broker account. A change restarts the breakers' baseline and peak.
CREATE TABLE account_basis (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    basis TEXT NOT NULL CHECK (basis IN ('ledger', 'whole_account'))
);

-- Large equity moves between two observations on the whole account, kept a
-- few days. A deposit the equity showed before the broker reported it is
-- matched to its jump, so the breakers can be put back as they were.
CREATE TABLE equity_jumps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    before_usd TEXT NOT NULL,
    after_usd TEXT NOT NULL,
    peak_before_usd TEXT NOT NULL,
    max_after_usd TEXT NOT NULL
);
