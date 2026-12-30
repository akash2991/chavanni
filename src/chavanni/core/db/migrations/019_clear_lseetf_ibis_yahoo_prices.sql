-- Clear yahoo_us closes and mismatch flags previously saved from bare (non-.L) tickers
-- for LSEETF, IBIS, and IBIS2 instruments (issue #575). Hand-entered prices are kept.
DELETE FROM prices
WHERE source = 'yahoo_us'
  AND instrument_id IN (
      SELECT id FROM instruments
      WHERE upper(trim(coalesce(exchange, ''))) IN ('LSEETF', 'IBIS', 'IBIS2')
  );

UPDATE instruments
SET metadata = json_remove(metadata, '$.yahoo_us_exchange_mismatch')
WHERE upper(trim(coalesce(exchange, ''))) IN ('LSEETF', 'IBIS', 'IBIS2')
  AND json_valid(coalesce(metadata, ''))
  AND json_type(metadata, '$.yahoo_us_exchange_mismatch') IS NOT NULL;
