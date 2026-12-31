-- Our order id to the broker's order id (moomoo assigns its own), so the
-- gateway can keep polling an order after a restart.
CREATE TABLE broker_refs (
    order_id TEXT PRIMARY KEY REFERENCES orders (order_id),
    broker_order_id TEXT NOT NULL
);
