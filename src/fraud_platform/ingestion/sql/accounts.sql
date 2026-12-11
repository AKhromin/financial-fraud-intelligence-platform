-- A customer may first appear on either side. Reduce to one row per ID before
-- the upsert so that one statement cannot target the same account twice.
WITH batch AS MATERIALIZED (
    SELECT origin, destination, step FROM staging.paysim_transactions
    WHERE source_row_id BETWEEN %s AND %s
), appearances AS (
    SELECT origin AS external_id, step FROM batch
    UNION ALL
    SELECT destination, step FROM batch
)
INSERT INTO core.accounts AS a (external_account_id, account_type, first_seen_step)
SELECT external_id,
       CASE left(external_id, 1)
           WHEN 'C' THEN 'CUSTOMER' WHEN 'M' THEN 'MERCHANT' ELSE 'UNKNOWN'
       END,
       min(step)
FROM appearances
GROUP BY external_id
ON CONFLICT (external_account_id) DO UPDATE
SET first_seen_step = excluded.first_seen_step
WHERE excluded.first_seen_step < a.first_seen_step;
