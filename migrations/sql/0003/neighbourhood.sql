-- Explore both directions of a historical relationship. Return each non-root node
-- once, at the shortest depth found. Limit branching as well as path length.
CREATE FUNCTION analytics.neighbourhood(
    root_id bigint, cutoff integer, hops integer DEFAULT 2, fanout integer DEFAULT 12
) RETURNS TABLE (account_id bigint, distance integer)
LANGUAGE plpgsql STABLE STRICT AS $body$
BEGIN
    IF hops NOT BETWEEN 1 AND 3 OR fanout NOT BETWEEN 1 AND 25 OR cutoff < 0 THEN
        RAISE EXCEPTION 'Expected 1..3 hops, 1..25 neighbours and non-negative cutoff'
            USING ERRCODE = '22023';
    END IF;
    RETURN QUERY
    WITH RECURSIVE walk(node, depth, path) AS (
        SELECT root_id, 0, ARRAY[root_id]
        UNION ALL
        SELECT n.other, w.depth + 1, w.path || n.other
        FROM walk w
        CROSS JOIN LATERAL (
            SELECT e.other
            FROM (
                SELECT t.destination_account_id AS other FROM core.transactions t
                WHERE t.origin_account_id = w.node AND t.step < cutoff
                UNION
                SELECT t.origin_account_id FROM core.transactions t
                WHERE t.destination_account_id = w.node AND t.step < cutoff
            ) e
            JOIN core.accounts a ON a.account_id = e.other
            WHERE NOT e.other = ANY(w.path)
            ORDER BY a.external_account_id COLLATE "C"
            LIMIT fanout
        ) n
        WHERE w.depth < hops
    )
    SELECT w.node, min(w.depth) FROM walk w WHERE w.depth > 0
    GROUP BY w.node ORDER BY min(w.depth), w.node;
END
$body$
