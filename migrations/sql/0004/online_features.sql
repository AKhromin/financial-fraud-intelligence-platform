-- Same contract as analytics.features_v1, for a single proposed payment. Probe
-- the account/step indexes instead of running six million rows through a window.
CREATE FUNCTION analytics.online_features(request_id bigint)
RETURNS TABLE (
    transaction_type text, amount numeric, log_amount double precision,
    origin_balance_before numeric, destination_balance_before numeric,
    amount_to_balance_ratio double precision, destination_account_type text,
    outgoing_count_1h bigint, outgoing_count_24h bigint, outgoing_count_7d bigint,
    outgoing_amount_24h numeric, incoming_amount_24h numeric,
    mean_transaction_amount_7d double precision, std_transaction_amount_7d double precision,
    amount_z_score double precision, cash_out_ratio double precision, transfer_ratio double precision,
    account_age_hours integer, hours_since_last_transaction integer,
    unique_recipients_7d bigint, prior_counterparty_count bigint, is_new_recipient boolean,
    in_degree bigint, out_degree bigint, weighted_in_degree numeric, weighted_out_degree numeric,
    reciprocal_connections bigint, recipient_incoming_count_1h bigint,
    recipient_incoming_count_24h bigint, recipient_incoming_amount_24h numeric
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
WITH target AS MATERIALIZED (
    SELECT r.*, src.account_id AS sender, dst.account_id AS recipient
    FROM core.scoring_transactions r
    LEFT JOIN core.accounts src ON src.external_account_id = r.origin_account_id
    LEFT JOIN core.accounts dst ON dst.external_account_id = r.destination_account_id
    WHERE r.transaction_id = request_id
), outgoing AS (
    SELECT h.step, h.amount, h.transaction_type, peer.external_account_id AS peer
    FROM target t
    JOIN core.transactions h ON h.origin_account_id = t.sender AND h.step < t.step
    JOIN core.accounts peer ON peer.account_id = h.destination_account_id
    UNION ALL
    -- Additional API submissions form their own stream, never replay history.
    SELECT h.step, h.amount, h.transaction_type, h.destination_account_id
    FROM target t JOIN core.scoring_transactions h
      ON h.origin_account_id = t.origin_account_id AND h.step < t.step
    WHERE t.scoring_context = 'api' AND h.scoring_context = 'api'
), incoming AS MATERIALIZED (
    SELECT h.step, h.amount, peer.external_account_id AS peer
    FROM target t
    JOIN core.transactions h ON h.destination_account_id = t.sender AND h.step < t.step
    JOIN core.accounts peer ON peer.account_id = h.origin_account_id
    UNION ALL
    SELECT h.step, h.amount, h.origin_account_id
    FROM target t JOIN core.scoring_transactions h
      ON h.destination_account_id = t.origin_account_id AND h.step < t.step
    WHERE t.scoring_context = 'api' AND h.scoring_context = 'api'
), receipts AS (
    SELECT h.step, h.amount
    FROM target t JOIN core.transactions h ON h.destination_account_id = t.recipient
      AND h.step >= t.step - 24 AND h.step < t.step
    UNION ALL
    SELECT h.step, h.amount
    FROM target t JOIN core.scoring_transactions h
      ON h.destination_account_id = t.destination_account_id
      AND h.step >= t.step - 24 AND h.step < t.step
    WHERE t.scoring_context = 'api' AND h.scoring_context = 'api'
)
SELECT t.transaction_type, t.amount, ln(1 + t.amount)::double precision,
       t.origin_balance_before, t.destination_balance_before,
       (t.amount / nullif(t.origin_balance_before, 0))::double precision,
       CASE left(t.destination_account_id, 1)
           WHEN 'C' THEN 'CUSTOMER' WHEN 'M' THEN 'MERCHANT' ELSE 'UNKNOWN' END,
       o.hour_count, o.day_count, o.week_count, coalesce(o.day_amount, 0), coalesce(i.day_amount, 0),
       o.mean_amount::double precision, o.std_amount::double precision,
       ((t.amount - o.mean_amount) / nullif(o.std_amount, 0))::double precision,
       o.cash_outs::double precision / nullif(o.week_count, 0),
       o.transfers::double precision / nullif(o.week_count, 0),
       t.step - least(o.first_step, i.first_step), t.step - greatest(o.last_step, i.last_step),
       o.unique_recipients, o.prior, o.prior = 0, i.degree, o.degree,
       coalesce(i.weight, 0), coalesce(o.weight, 0), o.reciprocal,
       d.hour_count, d.day_count, coalesce(d.day_amount, 0)
FROM target t
-- Aggregate directions separately. Joining the raw sets multiplies amounts.
CROSS JOIN LATERAL (
    SELECT min(step) AS first_step, max(step) AS last_step,
           count(*) FILTER (WHERE step = t.step - 1) AS hour_count,
           count(*) FILTER (WHERE step >= t.step - 24) AS day_count,
           count(*) FILTER (WHERE step >= t.step - 168) AS week_count,
           sum(amount) FILTER (WHERE step >= t.step - 24) AS day_amount,
           avg(amount) FILTER (WHERE step >= t.step - 168) AS mean_amount,
           stddev_samp(amount) FILTER (WHERE step >= t.step - 168) AS std_amount,
           count(*) FILTER (WHERE step >= t.step - 168 AND transaction_type = 'CASH_OUT') AS cash_outs,
           count(*) FILTER (WHERE step >= t.step - 168 AND transaction_type = 'TRANSFER') AS transfers,
           count(DISTINCT peer) FILTER (WHERE step >= t.step - 168) AS unique_recipients,
           count(*) FILTER (WHERE peer = t.destination_account_id) AS prior,
           count(DISTINCT peer) AS degree, sum(amount) AS weight,
           count(DISTINCT peer) FILTER (WHERE peer <> t.origin_account_id
               AND peer IN (SELECT peer FROM incoming)) AS reciprocal
    FROM outgoing
) o
CROSS JOIN LATERAL (
    SELECT min(step) AS first_step, max(step) AS last_step,
           sum(amount) FILTER (WHERE step >= t.step - 24) AS day_amount,
           count(DISTINCT peer) AS degree, sum(amount) AS weight
    FROM incoming
) i
CROSS JOIN LATERAL (
    SELECT count(*) FILTER (WHERE step = t.step - 1) AS hour_count,
           count(*) AS day_count, sum(amount) AS day_amount
    FROM receipts
) d
$$;
