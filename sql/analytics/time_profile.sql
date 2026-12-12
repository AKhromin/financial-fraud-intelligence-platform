-- Consecutive 24-hour simulation blocks start at step 1 in the full release.
-- Keep the short final block visible rather than assuming 31 complete days.
WITH daily AS (
    SELECT (t.step - 1) / 24 + 1 AS simulation_day,
           min(t.step) AS first_step, max(t.step) AS last_step,
           count(DISTINCT t.step) AS active_hours, count(*) AS payments,
           count(l.transaction_id) AS labelled, count(*) FILTER (WHERE l.is_fraud) AS fraud
    FROM core.transactions t
    LEFT JOIN ml.transaction_labels l USING (transaction_id)
    GROUP BY 1
)
SELECT *, round(100.0 * fraud / nullif(labelled, 0), 5) AS fraud_pct,
       rank() OVER (ORDER BY payments DESC) AS volume_rank
FROM daily
ORDER BY simulation_day;
