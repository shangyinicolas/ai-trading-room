-- The broker account this database belongs to. A real-money account never shares
-- a database: another account's fills, equity peak and halts would be read as its own.
CREATE TABLE broker_account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    account TEXT NOT NULL
);
