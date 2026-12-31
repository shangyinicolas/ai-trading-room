-- Final review I5: remember the last observed equity so the next day's loss
-- baseline is not whatever equity the first call of that day sees.
ALTER TABLE risk_state ADD COLUMN last_equity_usd TEXT;
UPDATE risk_state SET last_equity_usd = day_baseline_equity_usd
WHERE last_equity_usd IS NULL;
