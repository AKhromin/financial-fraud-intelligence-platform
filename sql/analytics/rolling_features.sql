-- Filter targets after the history windows. Filtering input to step 2 would
-- erase all history. This view reads core only.
SELECT source_row_id, step, amount, outgoing_count_1h, outgoing_count_24h,
       incoming_amount_24h, prior_counterparty_count, is_new_recipient
FROM analytics.features_v1
WHERE step = 2
ORDER BY source_row_id LIMIT 10;
