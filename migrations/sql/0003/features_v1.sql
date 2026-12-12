-- One row per payment. source_row_id and step are alignment metadata.
-- On integer hours, RANGE ends before *all* peers at the current step.
-- Keep the history inside the view. Callers can then select a target step range.
CREATE VIEW analytics.features_v1 AS
WITH rolling AS (
    SELECT source_row_id, step, origin_account_id, destination_account_id,
           transaction_type, amount, origin_balance_before, destination_balance_before,
           count(*) OVER hour AS outgoing_count_1h,
           count(*) OVER day AS outgoing_count_24h,
           count(*) OVER week AS outgoing_count_7d,
           coalesce(sum(amount) OVER day, 0) AS outgoing_amount_24h,
           avg(amount) OVER week AS mean_transaction_amount_7d,
           stddev_samp(amount) OVER week AS std_transaction_amount_7d,
           count(*) FILTER (WHERE transaction_type = 'CASH_OUT') OVER week AS cash_outs,
           count(*) FILTER (WHERE transaction_type = 'TRANSFER') OVER week AS transfers,
           max(step) OVER past AS last_out
    FROM core.transactions
    WINDOW by_origin AS (PARTITION BY origin_account_id ORDER BY step),
           hour AS (by_origin RANGE BETWEEN 1 PRECEDING AND 1 PRECEDING),
           day AS (by_origin RANGE BETWEEN 24 PRECEDING AND 1 PRECEDING),
           week AS (by_origin RANGE BETWEEN 168 PRECEDING AND 1 PRECEDING),
           past AS (by_origin RANGE BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
), receipts AS (
    -- Most PaySim origins only send once. Pool completed transactions at the
    -- destination as a separate signal, without mixing the two account roles.
    SELECT source_row_id,
           count(*) OVER hour AS recipient_incoming_count_1h,
           count(*) OVER day AS recipient_incoming_count_24h,
           coalesce(sum(amount) OVER day, 0) AS recipient_incoming_amount_24h
    FROM core.transactions
    WINDOW by_destination AS (PARTITION BY destination_account_id ORDER BY step),
           hour AS (by_destination RANGE BETWEEN 1 PRECEDING AND 1 PRECEDING),
           day AS (by_destination RANGE BETWEEN 24 PRECEDING AND 1 PRECEDING)
)
SELECT t.source_row_id, t.step, t.transaction_type, t.amount,
       ln(1 + t.amount)::double precision AS log_amount,
       t.origin_balance_before, t.destination_balance_before,
       (t.amount / nullif(t.origin_balance_before, 0))::double precision AS amount_to_balance_ratio,
       dst.account_type AS destination_account_type,
       t.outgoing_count_1h, t.outgoing_count_24h, t.outgoing_count_7d, t.outgoing_amount_24h,
       coalesce(i.incoming_amount_24h, 0) AS incoming_amount_24h,
       t.mean_transaction_amount_7d::double precision, t.std_transaction_amount_7d::double precision,
       ((t.amount - t.mean_transaction_amount_7d) /
           nullif(t.std_transaction_amount_7d, 0))::double precision AS amount_z_score,
       t.cash_outs::double precision / nullif(t.outgoing_count_7d, 0) AS cash_out_ratio,
       t.transfers::double precision / nullif(t.outgoing_count_7d, 0) AS transfer_ratio,
       CASE WHEN src.first_seen_step < t.step THEN t.step - src.first_seen_step END
           AS account_age_hours,
       t.step - greatest(t.last_out, i.last_in) AS hours_since_last_transaction,
       o.unique_recipients_7d, o.prior_counterparty_count,
       o.prior_counterparty_count = 0 AS is_new_recipient,
       i.in_degree, o.out_degree, coalesce(i.weighted_in_degree, 0) AS weighted_in_degree,
       coalesce(o.weighted_out_degree, 0) AS weighted_out_degree,
       o.reciprocal_connections, d.recipient_incoming_count_1h,
       d.recipient_incoming_count_24h, d.recipient_incoming_amount_24h
FROM rolling t
JOIN receipts d ON d.source_row_id = t.source_row_id
JOIN core.accounts src ON src.account_id = t.origin_account_id
JOIN core.accounts dst ON dst.account_id = t.destination_account_id
-- Aggregate each side independently to avoid multiplying incoming and outgoing rows.
-- A first observation cannot have earlier receipts. PostgreSQL can skip its index probe.
CROSS JOIN LATERAL (
    SELECT max(h.step) AS last_in,
           sum(h.amount) FILTER (WHERE h.step >= t.step - 24) AS incoming_amount_24h,
           count(DISTINCT h.origin_account_id) AS in_degree, sum(h.amount) AS weighted_in_degree
    FROM core.transactions h
    WHERE src.first_seen_step < t.step
      AND h.destination_account_id = t.origin_account_id AND h.step < t.step
) i
CROSS JOIN LATERAL (
    SELECT count(DISTINCT h.destination_account_id) FILTER (WHERE h.step >= t.step - 168)
               AS unique_recipients_7d,
           count(*) FILTER (WHERE h.destination_account_id = t.destination_account_id)
               AS prior_counterparty_count,
           count(DISTINCT h.destination_account_id) AS out_degree,
           sum(h.amount) AS weighted_out_degree,
           count(DISTINCT h.destination_account_id) FILTER (
               WHERE h.destination_account_id <> t.origin_account_id AND EXISTS (
                   SELECT FROM core.transactions r
                   WHERE r.origin_account_id = h.destination_account_id
                     AND r.destination_account_id = t.origin_account_id AND r.step < t.step
               )
           ) AS reciprocal_connections
    FROM core.transactions h
    WHERE t.last_out IS NOT NULL
      AND h.origin_account_id = t.origin_account_id AND h.step < t.step
) o
