-- Retrospective evaluation only. Read the label once per transaction and show
-- the denominator for each rate. A missing label is not a negative example.
SELECT coalesce(t.transaction_type, 'ALL') AS transaction_type,
       count(*) AS payments, count(l.transaction_id) AS labelled,
       count(*) FILTER (WHERE l.is_fraud) AS fraud,
       round(100.0 * count(*) FILTER (WHERE l.is_fraud)
             / nullif(count(l.transaction_id), 0), 5) AS fraud_pct,
       sum(t.amount) AS total_amount
FROM core.transactions t
LEFT JOIN ml.transaction_labels l USING (transaction_id)
GROUP BY ROLLUP (t.transaction_type)
ORDER BY grouping(t.transaction_type), payments DESC;
