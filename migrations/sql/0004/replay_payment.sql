-- The worker knows only an ordinal and step. Resolve that payment without exposing
-- arbitrary base-table queries, historical labels or post-payment fields to the API.
CREATE FUNCTION core.replay_payment(ordinal bigint, requested_step integer)
RETURNS TABLE (
    external_transaction_id text, step integer, transaction_type varchar,
    origin_account_id varchar, destination_account_id varchar, amount numeric,
    origin_balance_before numeric, destination_balance_before numeric
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
    SELECT 'paysim-' || t.source_row_id, t.step, t.transaction_type,
           src.external_account_id, dst.external_account_id, t.amount,
           t.origin_balance_before, t.destination_balance_before
    FROM core.transactions t
    JOIN core.accounts src ON src.account_id = t.origin_account_id
    JOIN core.accounts dst ON dst.account_id = t.destination_account_id
    WHERE t.source_row_id = ordinal AND t.step = requested_step
$$;
