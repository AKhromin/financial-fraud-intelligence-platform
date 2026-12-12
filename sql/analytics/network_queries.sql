-- Explore one high-volume recipient from the first completed hour.
-- An undirected path records interaction only. All edges must precede step 2.
WITH seed AS (
    SELECT destination_account_id AS root_id
    FROM core.transactions
    WHERE step < 2
    GROUP BY destination_account_id
    ORDER BY count(*) DESC, min(source_row_id) LIMIT 1
)
SELECT s.root_id, n.account_id, n.distance
FROM seed s CROSS JOIN LATERAL analytics.neighbourhood(s.root_id, 2, 2, 8) n
ORDER BY n.distance, n.account_id;
