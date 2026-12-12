REVOKE EXECUTE ON FUNCTION core.replay_payment(bigint, integer),
    analytics.online_features(bigint) FROM PUBLIC;
GRANT USAGE ON SCHEMA core, analytics, ml, fraud, audit TO ffip_api;
GRANT EXECUTE ON FUNCTION core.replay_payment(bigint, integer),
    analytics.online_features(bigint) TO ffip_api;
GRANT SELECT ON fraud.rules TO ffip_api;
GRANT SELECT, INSERT ON core.scoring_transactions, ml.model_versions, ml.predictions,
    fraud.rule_hits, fraud.alerts, audit.alert_reviews TO ffip_api;
GRANT UPDATE (status, updated_at) ON fraud.alerts TO ffip_api;
