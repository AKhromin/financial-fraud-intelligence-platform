-- Resolve the external ID once. Probe each side independently using its (account, step)
-- index. A self-payment appears once, and a replay never duplicates an imported fact.
CREATE FUNCTION analytics.investigation_activity(subject text, cutoff integer, stream text)
RETURNS TABLE (
    step integer, external_transaction_id text, transaction_type text,
    origin_account_id text, destination_account_id text, amount numeric, source text
)
LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
WITH target AS (
    SELECT account_id FROM core.accounts WHERE external_account_id = subject
), imported AS (
    SELECT t.step, t.source_row_id, t.transaction_type, t.amount,
           t.origin_account_id, t.destination_account_id
    FROM target a JOIN core.transactions t ON t.origin_account_id = a.account_id
    WHERE t.step < cutoff
    UNION ALL
    SELECT t.step, t.source_row_id, t.transaction_type, t.amount,
           t.origin_account_id, t.destination_account_id
    FROM target a JOIN core.transactions t ON t.destination_account_id = a.account_id
    WHERE t.step < cutoff AND t.origin_account_id <> a.account_id
)
SELECT t.step, 'paysim-' || t.source_row_id, t.transaction_type::text,
       src.external_account_id::text, dst.external_account_id::text, t.amount, 'replay'
FROM imported t
JOIN core.accounts src ON src.account_id = t.origin_account_id
JOIN core.accounts dst ON dst.account_id = t.destination_account_id
WHERE stream IN ('api', 'replay')
UNION ALL
SELECT t.step, t.external_transaction_id::text, t.transaction_type,
       t.origin_account_id::text, t.destination_account_id::text, t.amount, 'api'
FROM core.scoring_transactions t
WHERE stream = 'api' AND t.scoring_context = 'api' AND t.step < cutoff
  AND (t.origin_account_id = subject OR t.destination_account_id = subject)
$$;

-- Bound expansion before recursion. Include cross-links and reverse payments between
-- selected nodes even when those edges were not used to discover a new node.
CREATE FUNCTION analytics.investigation_network(
    subject text, cutoff integer, stream text, hops integer, fanout integer
) RETURNS TABLE (
    origin_account_id text, destination_account_id text, payments bigint,
    total_amount text, first_step integer, last_step integer
)
LANGUAGE plpgsql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF hops NOT BETWEEN 1 AND 2 OR fanout NOT BETWEEN 1 AND 6 OR cutoff < 0
       OR stream NOT IN ('api','replay') THEN
        RAISE EXCEPTION 'Invalid network bounds' USING ERRCODE = '22023';
    END IF;
    RETURN QUERY
    WITH RECURSIVE walk(node, depth, path) AS (
        SELECT subject, 0, ARRAY[subject]
        UNION ALL
        SELECT n.peer, w.depth + 1, w.path || n.peer
        FROM walk w
        CROSS JOIN LATERAL (
            SELECT e.peer
            FROM (
                SELECT CASE WHEN a.origin_account_id = w.node THEN a.destination_account_id
                            ELSE a.origin_account_id END AS peer, a.step
                FROM analytics.investigation_activity(w.node, cutoff, stream) a
            ) e
            WHERE NOT e.peer = ANY(w.path)
            GROUP BY e.peer
            ORDER BY count(*) DESC, max(e.step) DESC, e.peer COLLATE "C"
            LIMIT fanout
        ) n
        WHERE w.depth < hops
    ), nodes AS MATERIALIZED (
        SELECT DISTINCT w.node FROM walk w
    )
    SELECT a.origin_account_id, a.destination_account_id, count(*), sum(a.amount)::text,
           min(a.step), max(a.step)
    FROM nodes src
    CROSS JOIN LATERAL analytics.investigation_activity(src.node, cutoff, stream) a
    JOIN nodes dst ON dst.node = a.destination_account_id
    WHERE a.origin_account_id = src.node AND src.node <> dst.node
    GROUP BY a.origin_account_id, a.destination_account_id
    ORDER BY a.origin_account_id, a.destination_account_id;
END
$$;

REVOKE EXECUTE ON FUNCTION analytics.investigation_activity(text, integer, text),
    analytics.investigation_network(text, integer, text, integer, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION analytics.investigation_activity(text, integer, text),
    analytics.investigation_network(text, integer, text, integer, integer) TO ffip_api;
