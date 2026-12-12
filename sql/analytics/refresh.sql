-- Rebuild the small reporting cache after ingestion. Feature history always
-- reads the core tables directly, so the cache cannot become stale model input.
REFRESH MATERIALIZED VIEW analytics.step_totals;
SELECT step, sum(payments) AS payments, sum(amount) AS amount
FROM analytics.step_totals
GROUP BY step
ORDER BY payments DESC, step LIMIT 10;
