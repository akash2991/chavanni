-- Prices and notes saved for LSEETF, IBIS and IBIS2 holdings may belong to an unrelated US share
-- with the same ticker. A blocked venue is never synced again, so nothing else would clear them.
-- Hand-entered prices are kept.
DELETE FROM prices
WHERE source = 'yahoo_us'
  AND instrument_id IN (
      SELECT id FROM instruments
      WHERE upper(trim(coalesce(exchange, ''))) IN ('LSEETF', 'IBIS', 'IBIS2')
  );

UPDATE instruments
SET metadata = json_remove(
    metadata,
    '$.yahoo_us_exchange_mismatch',
    '$.yahoo_us_unrecorded_split_dates',
    '$.yahoo_us_unrecorded_split_factors',
    '$.yahoo_us_split_ratio_checks'
)
WHERE upper(trim(coalesce(exchange, ''))) IN ('LSEETF', 'IBIS', 'IBIS2')
  AND json_valid(metadata);
