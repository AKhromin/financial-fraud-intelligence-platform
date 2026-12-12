-- First example sender, as seen at step 25. Aggregate before computing gaps
-- so two payments in the same hour cannot turn into a zero-hour gap.
WITH sample AS (
    SELECT origin_account_id AS account_id FROM core.transactions
    WHERE step < 25 ORDER BY source_row_id LIMIT 1
)
SELECT account_id, step, outgoing_count, incoming_count, outgoing_amount, incoming_amount,
       step - lag(step) OVER (PARTITION BY account_id ORDER BY step) AS hours_since_activity
FROM analytics.account_hours JOIN sample USING (account_id)
WHERE step < 25
ORDER BY step;
