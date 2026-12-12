CREATE TABLE fraud.investigation_cases (
    case_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title varchar(160) NOT NULL CHECK (btrim(title) <> ''),
    status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'IN_REVIEW', 'CLOSED')),
    outcome text CHECK (outcome IN ('SUSPICIOUS', 'FALSE_POSITIVE', 'INCONCLUSIVE')),
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((status = 'CLOSED') = (outcome IS NOT NULL))
);
CREATE TABLE fraud.case_status_history (
    case_id bigint NOT NULL REFERENCES fraud.investigation_cases,
    revision integer NOT NULL CHECK (revision > 0),
    previous_status text CHECK (previous_status IN ('OPEN', 'IN_REVIEW', 'CLOSED')),
    status text NOT NULL CHECK (status IN ('OPEN', 'IN_REVIEW', 'CLOSED')),
    outcome text CHECK (outcome IN ('SUSPICIOUS', 'FALSE_POSITIVE', 'INCONCLUSIVE')),
    reviewer varchar(80) NOT NULL CHECK (btrim(reviewer) <> ''),
    note varchar(1000) NOT NULL CHECK (btrim(note) <> ''),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (case_id, revision),
    CHECK ((status = 'CLOSED') = (outcome IS NOT NULL)),
    CHECK ((revision = 1) = (previous_status IS NULL))
);
CREATE TABLE fraud.case_alerts (
    case_id bigint NOT NULL REFERENCES fraud.investigation_cases,
    alert_id bigint NOT NULL REFERENCES fraud.alerts,
    PRIMARY KEY (case_id, alert_id)
);
CREATE INDEX cases_by_alert ON fraud.case_alerts (alert_id, case_id);
CREATE TABLE fraud.case_evidence (
    evidence_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id bigint NOT NULL,
    revision integer NOT NULL,
    alert_id bigint NOT NULL,
    kind text NOT NULL CHECK (kind IN ('ALERT', 'ACCOUNT')),
    snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (case_id, alert_id) REFERENCES fraud.case_alerts,
    FOREIGN KEY (case_id, revision) REFERENCES fraud.case_status_history
);
CREATE UNIQUE INDEX case_alert_snapshot ON fraud.case_evidence (case_id, alert_id)
    WHERE kind = 'ALERT';
CREATE INDEX case_evidence_order ON fraud.case_evidence (case_id, evidence_id);
GRANT SELECT, INSERT ON fraud.investigation_cases, fraud.case_alerts, fraud.case_evidence,
    fraud.case_status_history TO ffip_api;
GRANT UPDATE (status, outcome, revision, updated_at) ON fraud.investigation_cases TO ffip_api;
