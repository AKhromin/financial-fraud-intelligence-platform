-- One copy of the facts presented for scoring. Never insert a duplicate into WP2 history.
CREATE TABLE core.scoring_transactions (
    transaction_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scoring_context text NOT NULL CHECK (scoring_context IN ('api', 'replay')),
    external_transaction_id varchar(128) NOT NULL CHECK (external_transaction_id <> ''),
    source_row_id bigint UNIQUE REFERENCES core.transactions(source_row_id),
    step integer NOT NULL CHECK (step >= 0),
    transaction_type text NOT NULL CHECK (transaction_type IN
        ('CASH_IN', 'CASH_OUT', 'DEBIT', 'PAYMENT', 'TRANSFER')),
    origin_account_id varchar(64) NOT NULL,
    destination_account_id varchar(64) NOT NULL,
    amount numeric(20,2) NOT NULL CHECK (amount >= 0 AND amount <> 'NaN'),
    origin_balance_before numeric(20,2) NOT NULL
        CHECK (origin_balance_before >= 0 AND origin_balance_before <> 'NaN'),
    destination_balance_before numeric(20,2)
        CHECK (destination_balance_before >= 0 AND destination_balance_before <> 'NaN'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((scoring_context = 'replay') = (source_row_id IS NOT NULL)),
    UNIQUE (scoring_context, external_transaction_id),
    UNIQUE (transaction_id, scoring_context)
);
CREATE INDEX scoring_out ON core.scoring_transactions (origin_account_id, step)
    WHERE scoring_context = 'api';
CREATE INDEX scoring_in ON core.scoring_transactions (destination_account_id, step)
    WHERE scoring_context = 'api';

CREATE TABLE ml.model_versions (
    model_version text PRIMARY KEY,
    policy jsonb NOT NULL CHECK (policy ->> 'version' = model_version),
    first_used_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE ml.predictions (
    prediction_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transaction_id bigint NOT NULL,
    scoring_context text NOT NULL,
    model_version text NOT NULL REFERENCES ml.model_versions,
    features jsonb NOT NULL CHECK (jsonb_typeof(features) = 'object'),
    rule_versions jsonb NOT NULL CHECK (jsonb_typeof(rule_versions) = 'object'),
    fraud_probability double precision NOT NULL CHECK (fraud_probability BETWEEN 0 AND 1),
    risk_score double precision GENERATED ALWAYS AS (100 * fraud_probability) STORED,
    risk_level text NOT NULL CHECK (risk_level IN ('LOW','MODERATE','HIGH','CRITICAL')),
    inference_latency_ms double precision NOT NULL CHECK (inference_latency_ms >= 0),
    scored_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (transaction_id, scoring_context)
        REFERENCES core.scoring_transactions(transaction_id, scoring_context),
    UNIQUE (transaction_id, model_version, scoring_context)
);

-- Append a version to change a rule. The latest version wins, including a disabled one.
CREATE TABLE fraud.rules (
    rule_id text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    description text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('LOW','MEDIUM','HIGH')),
    feature text NOT NULL,
    minimum double precision NOT NULL CHECK (minimum BETWEEN 0 AND 1e30),
    enabled boolean NOT NULL DEFAULT true,
    PRIMARY KEY (rule_id, version)
);
INSERT INTO fraud.rules (rule_id, version, description, severity, feature, minimum) VALUES
    ('UNUSUAL_AMOUNT', 1, 'Amount above the sender’s weekly norm', 'HIGH', 'amount_z_score', 3),
    ('HIGH_FREQUENCY', 1, 'Frequent outgoing payments last hour', 'MEDIUM', 'outgoing_count_1h', 3),
    ('NEW_COUNTERPARTY', 1, 'No earlier payment to this recipient', 'LOW', 'is_new_recipient', 1),
    ('BUSY_RECIPIENT', 1, 'Many receipts last hour', 'MEDIUM', 'recipient_incoming_count_1h', 5),
    ('RECIPROCAL_NETWORK', 1, 'Multiple two-way connections', 'MEDIUM', 'reciprocal_connections', 3);

CREATE TABLE fraud.rule_hits (
    prediction_id bigint NOT NULL REFERENCES ml.predictions,
    rule_id text NOT NULL,
    version integer NOT NULL,
    evidence jsonb NOT NULL,
    detected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (rule_id, version) REFERENCES fraud.rules,
    PRIMARY KEY (prediction_id, rule_id)
);
CREATE TABLE fraud.alerts (
    alert_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    prediction_id bigint NOT NULL UNIQUE REFERENCES ml.predictions,
    explanation jsonb NOT NULL,
    status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','IN_REVIEW','CLOSED')),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX alerts_by_status ON fraud.alerts (status, alert_id);
CREATE TABLE audit.alert_reviews (
    review_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alert_id bigint NOT NULL REFERENCES fraud.alerts,
    previous_status text NOT NULL,
    status text NOT NULL,
    reviewer varchar(80) NOT NULL,
    note varchar(1000) NOT NULL,
    reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
