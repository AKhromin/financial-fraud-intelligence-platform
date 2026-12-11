-- Run via make report. These queries only read the database.
-- 1. Show the latest attempts, including failed imports and reused rows.
SELECT run_id, status, source_rows, accepted_rows, rejected_rows, inserted_rows,
       accepted_rows - inserted_rows AS already_present, fraud_rows,
       finished_at - started_at AS duration,
       round(inserted_rows / nullif(extract(epoch FROM finished_at - started_at), 0), 1)
           AS inserts_per_second,
       source_sha256, error_message
FROM audit.pipeline_runs
WHERE pipeline = 'paysim'
ORDER BY started_at DESC LIMIT 10;

-- 2. One staged payment should become one transaction with one matching label.
-- The unique constraints and immediate foreign keys prevent duplicate keys and orphans.
SELECT count(*) AS staged, count(t.transaction_id) AS transactions,
       count(l.transaction_id) AS labels,
       count(*) FILTER (WHERE l.is_fraud) AS fraud_rows,
       count(*) FILTER (WHERE l.is_fraud IS DISTINCT FROM s.is_fraud) AS label_errors,
       count(*) FILTER (WHERE s.is_flagged_fraud) AS simulator_flags,
       min(t.step) AS first_step, max(t.step) AS last_step, sum(t.amount) AS total_amount
FROM staging.paysim_transactions s
LEFT JOIN core.transactions t USING (source_row_id)
LEFT JOIN ml.transaction_labels l USING (transaction_id);

-- 3. Show account coverage and storage. The database size includes all schemas and indexes.
SELECT count(*) AS accounts, pg_size_pretty(pg_database_size(current_database())) AS database_size
FROM core.accounts;

-- 4. Quarantine is per run. Repeating a file deliberately creates a fresh rejection audit.
SELECT run_id, reason, count(*) AS rejected
FROM staging.rejected_rows
GROUP BY run_id, reason
ORDER BY run_id, reason;

-- 5. Separate table and index space. Neither figure includes temporary files or WAL.
SELECT n.nspname AS schema_name, c.relname AS table_name,
       pg_size_pretty(pg_table_size(c.oid)) AS table_size,
       pg_size_pretty(pg_indexes_size(c.oid)) AS index_size
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r' AND n.nspname IN ('audit', 'staging', 'core', 'ml')
ORDER BY pg_total_relation_size(c.oid) DESC;
