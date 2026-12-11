-- Resolve both foreign keys, then map the generated IDs back to labels by
-- source row. RETURNING never assumes a particular insertion order.
WITH batch AS MATERIALIZED (
    SELECT * FROM staging.paysim_transactions
    WHERE source_row_id BETWEEN %s AND %s
), inserted AS (
    INSERT INTO core.transactions (
        source_row_id, step, transaction_type, origin_account_id,
        destination_account_id, amount, origin_balance_before, destination_balance_before
    )
    SELECT b.source_row_id, b.step, b.transaction_type, src.account_id,
           dst.account_id, b.amount, b.origin_before,
           CASE WHEN dst.account_type <> 'MERCHANT' THEN b.destination_before END
    FROM batch b
    JOIN core.accounts src ON src.external_account_id = b.origin
    JOIN core.accounts dst ON dst.external_account_id = b.destination
    RETURNING transaction_id, source_row_id
)
INSERT INTO ml.transaction_labels (transaction_id, is_fraud)
SELECT i.transaction_id, b.is_fraud
FROM inserted i JOIN batch b USING (source_row_id);
