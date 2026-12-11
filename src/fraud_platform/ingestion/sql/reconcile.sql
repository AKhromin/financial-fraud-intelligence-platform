-- A unique source key and one-to-one label key make missing rows visible.
-- Account references are checked by immediate, NOT NULL foreign keys.
SELECT count(*), count(t.transaction_id), count(l.transaction_id),
       count(*) FILTER (WHERE l.is_fraud),
       count(*) FILTER (WHERE l.is_fraud IS DISTINCT FROM s.is_fraud),
       (SELECT count(*) FROM staging.rejected_rows WHERE run_id = %s)
FROM staging.paysim_transactions s
LEFT JOIN core.transactions t USING (source_row_id)
LEFT JOIN ml.transaction_labels l USING (transaction_id)
WHERE s.source_row_id <= %s;
