-- First directed relationships in step 2. NOT EXISTS retains all first-hour
-- peers together, even if the same recipient appears twice in that hour.
SELECT t.source_row_id, t.amount, t.transaction_type
FROM core.transactions t
WHERE t.step = 2 AND NOT EXISTS (
    SELECT FROM core.transactions h
    WHERE h.origin_account_id = t.origin_account_id
      AND h.destination_account_id = t.destination_account_id
      AND h.step < t.step
)
ORDER BY t.source_row_id LIMIT 20;
