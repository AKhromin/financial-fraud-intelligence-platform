-- Internal helper, callable only by the owner. The outer function derives all
-- three arguments from a linked alert. Keep exact decimal amounts as strings.
CREATE FUNCTION fraud.report_party(subject text, cutoff integer, stream text)
RETURNS jsonb LANGUAGE sql STABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
WITH history AS MATERIALIZED (
    SELECT step, external_transaction_id, source, amount::text AS amount,
           origin_account_id, destination_account_id
    FROM analytics.investigation_activity(subject, cutoff, stream)
)
SELECT jsonb_build_object(
    'account_id', subject, 'before_step', cutoff,
    'payments', count(*),
    'sent', count(*) FILTER (WHERE origin_account_id = subject),
    'received', count(*) FILTER (WHERE destination_account_id = subject),
    'amount_sent', coalesce(sum(amount::numeric)
        FILTER (WHERE origin_account_id = subject), 0)::text,
    'amount_received', coalesce(sum(amount::numeric)
        FILTER (WHERE destination_account_id = subject), 0)::text,
    'latest', (SELECT to_jsonb(h) FROM history h
        ORDER BY step DESC, source, external_transaction_id COLLATE "C" LIMIT 1),
    'edges', ARRAY(SELECT to_jsonb(n)
        FROM analytics.investigation_network(subject, cutoff, stream, 2, 4) n
        ORDER BY n.origin_account_id COLLATE "C", n.destination_account_id COLLATE "C")
)
FROM history
$$;

-- No general account search, outcome, analyst text, labels or writable tables.
-- A single statement gives transaction, historical and graph tools one snapshot.
CREATE FUNCTION fraud.report_input(target_case bigint, focus bigint)
RETURNS TABLE (revision integer, evidence_id bigint, payment jsonb,
               sender jsonb, recipient jsonb, related jsonb[])
LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
WITH linked AS (
    SELECT c.revision, e.evidence_id, e.snapshot AS s,
        e.snapshot->>'origin_account_id' AS src, e.snapshot->>'destination_account_id' AS dst,
        (e.snapshot->>'step')::integer AS cutoff, e.snapshot->>'scoring_context' AS stream
    FROM fraud.case_evidence e JOIN fraud.investigation_cases c USING (case_id)
    WHERE e.case_id = target_case AND e.alert_id = focus AND e.kind = 'ALERT'
)
SELECT l.revision, l.evidence_id, jsonb_build_object(
        'external_transaction_id', s->'external_transaction_id',
        'prediction_id', s->'prediction_id', 'alert_id', focus, 'step', cutoff,
        'transaction_type', s->'transaction_type', 'amount', s->'amount',
        'origin_account_id', src, 'destination_account_id', dst, 'scoring_context', stream,
        'model_version', s->'model_version', 'risk_level', s->'risk_level',
        'fraud_probability', s->'fraud_probability', 'threshold', s->'policy'->'threshold',
        'terms', s->'explanation'->'terms',
        'rule_hits', ARRAY(SELECT jsonb_build_object('rule_id', h->'rule_id',
            'version', h->'version', 'evidence', h->'evidence')
            FROM jsonb_array_elements(s->'rule_hits') h ORDER BY h->>'rule_id')
    ),
    fraud.report_party(src, cutoff, stream), fraud.report_party(dst, cutoff, stream),
    ARRAY(SELECT jsonb_build_object('alert_id', a.alert_id, 'step', t.step,
            'external_transaction_id', t.external_transaction_id)
        FROM fraud.alerts a
        JOIN ml.predictions p USING (prediction_id)
        JOIN core.scoring_transactions t USING (transaction_id)
        WHERE t.scoring_context = stream AND t.step < cutoff
          AND (t.origin_account_id IN (src, dst) OR t.destination_account_id IN (src, dst))
        ORDER BY t.step DESC, a.alert_id DESC LIMIT 5)
FROM linked l
$$;
REVOKE EXECUTE ON FUNCTION fraud.report_party(text, integer, text),
    fraud.report_input(bigint, bigint) FROM PUBLIC;
GRANT USAGE ON SCHEMA fraud TO ffip_report;
GRANT EXECUTE ON FUNCTION fraud.report_input(bigint, bigint) TO ffip_report;
