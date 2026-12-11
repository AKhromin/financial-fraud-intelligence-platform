-- Independent full-release checks against the CSV profile in docs/wp2-validation.md.
-- Run with ON_ERROR_STOP so a discrepancy fails the command, even after a retry.
DO $check$
DECLARE
    totals record;
    accounts record;
BEGIN
    IF NOT EXISTS (
        SELECT FROM audit.pipeline_runs
        WHERE pipeline = 'paysim' AND status = 'SUCCEEDED' AND row_limit IS NULL
          AND source_rows = 6362620 AND rejected_rows = 0 AND fraud_rows = 8213
    ) THEN
        RAISE EXCEPTION 'No complete PaySim import recorded. Check audit.pipeline_runs';
    END IF;

    -- The staged ID is unique and positive. Count plus maximum checks for gaps.
    -- Left joins keep a missing transaction or label visible as a mismatch.
    SELECT count(*) AS staged, max(s.source_row_id) AS last_id,
           min(t.step) AS first_step, max(t.step) AS last_step,
           sum(t.amount) AS amount, count(*) FILTER (WHERE l.is_fraud) AS fraud,
           count(*) FILTER (WHERE s.is_flagged_fraud) AS flagged,
           count(*) FILTER (WHERE
               (t.step, t.transaction_type, t.amount, t.origin_balance_before,
                t.destination_balance_before, l.is_fraud)
               IS DISTINCT FROM
               (s.step, s.transaction_type, s.amount, s.origin_before,
                CASE WHEN left(s.destination, 1) <> 'M' THEN s.destination_before END, s.is_fraud)
           ) AS mismatches
    INTO totals
    FROM staging.paysim_transactions s
    LEFT JOIN core.transactions t USING (source_row_id)
    LEFT JOIN ml.transaction_labels l USING (transaction_id);

    IF (totals.staged, totals.last_id, totals.first_step, totals.last_step,
        totals.amount, totals.fraud, totals.flagged, totals.mismatches)
        IS DISTINCT FROM (6362620, 6362620, 1, 743, 1144392944759.77, 8213, 16, 0)
    THEN
        RAISE EXCEPTION 'PaySim transaction mismatch: %', row_to_json(totals);
    END IF;

    SELECT count(*) AS total,
           count(*) FILTER (WHERE account_type = 'CUSTOMER') AS customers,
           count(*) FILTER (WHERE account_type = 'MERCHANT') AS merchants
    INTO accounts FROM core.accounts;
    IF (accounts.total, accounts.customers, accounts.merchants)
        IS DISTINCT FROM (9073900, 6923499, 2150401)
    THEN
        RAISE EXCEPTION 'PaySim account mismatch: %', row_to_json(accounts);
    END IF;
    RAISE NOTICE 'PaySim verified. % transactions, % accounts, % fraud labels.',
        totals.staged, accounts.total, totals.fraud;
END
$check$;
