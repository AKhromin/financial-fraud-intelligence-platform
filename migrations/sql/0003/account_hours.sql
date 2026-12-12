-- One record per active account and simulated hour, including receive-only hours.
-- A self-payment participates once in each role. Do not add the two role counts.
CREATE VIEW analytics.account_hours AS
WITH activity AS (
    SELECT origin_account_id AS account_id, step, amount, true AS sent
    FROM core.transactions
    UNION ALL
    SELECT destination_account_id, step, amount, false
    FROM core.transactions
)
SELECT account_id, step,
       count(*) FILTER (WHERE sent) AS outgoing_count,
       count(*) FILTER (WHERE NOT sent) AS incoming_count,
       coalesce(sum(amount) FILTER (WHERE sent), 0) AS outgoing_amount,
       coalesce(sum(amount) FILTER (WHERE NOT sent), 0) AS incoming_amount
FROM activity
GROUP BY account_id, step
