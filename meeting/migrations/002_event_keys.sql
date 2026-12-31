-- Idempotency keys let a stage re-run after a crash find what it already said
-- instead of saying it again (or paying for the LLM call twice).
ALTER TABLE events ADD COLUMN event_key TEXT;
CREATE UNIQUE INDEX events_by_key ON events (meeting_id, event_key)
WHERE event_key IS NOT NULL;
