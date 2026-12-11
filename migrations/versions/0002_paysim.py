"""Create the PaySim landing area, financial facts, isolated labels and import log."""

from alembic import op

revision = "0002_paysim"
down_revision = "0001_namespaces"
branch_labels = None
depends_on = None

TYPES = "('CASH_IN', 'CASH_OUT', 'DEBIT', 'PAYMENT', 'TRANSFER')"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE audit.pipeline_runs (
            run_id uuid PRIMARY KEY,
            pipeline text NOT NULL DEFAULT 'paysim',
            source text NOT NULL,
            source_sha256 text CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
            row_limit bigint CHECK (row_limit > 0),
            status text NOT NULL CHECK (status IN ('RUNNING', 'SUCCEEDED', 'FAILED')),
            started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            finished_at timestamptz,
            source_rows bigint NOT NULL DEFAULT 0 CHECK (source_rows >= 0),
            accepted_rows bigint NOT NULL DEFAULT 0 CHECK (accepted_rows >= 0),
            rejected_rows bigint NOT NULL DEFAULT 0 CHECK (rejected_rows >= 0),
            inserted_rows bigint NOT NULL DEFAULT 0 CHECK (inserted_rows >= 0),
            fraud_rows bigint NOT NULL DEFAULT 0 CHECK (fraud_rows >= 0),
            error_message text,
            CHECK ((status = 'RUNNING') = (finished_at IS NULL)),
            CHECK ((status = 'FAILED') = (error_message IS NOT NULL)),
            CHECK (status <> 'SUCCEEDED' OR (
                source_sha256 IS NOT NULL AND source_rows = accepted_rows + rejected_rows
                AND accepted_rows >= inserted_rows AND accepted_rows >= fraud_rows
            ))
        )
    """)
    op.execute("""
        CREATE TABLE staging.rejected_rows (
            run_id uuid NOT NULL REFERENCES audit.pipeline_runs,
            source_row_id bigint NOT NULL CHECK (source_row_id > 0),
            raw_record bytea NOT NULL,
            reason text NOT NULL,
            PRIMARY KEY (run_id, source_row_id)
        )
    """)
    op.execute(f"""
        CREATE TABLE staging.paysim_transactions (
            source_row_id bigint PRIMARY KEY CHECK (source_row_id > 0),
            run_id uuid NOT NULL REFERENCES audit.pipeline_runs,
            step integer NOT NULL CHECK (step >= 0),
            transaction_type varchar(20) NOT NULL CHECK (transaction_type IN {TYPES}),
            amount numeric(20,2) NOT NULL CHECK (amount >= 0 AND amount <> 'NaN'),
            origin varchar(64) NOT NULL,
            origin_before numeric(20,2) NOT NULL,
            origin_after numeric(20,2) NOT NULL,
            destination varchar(64) NOT NULL,
            destination_before numeric(20,2) NOT NULL,
            destination_after numeric(20,2) NOT NULL,
            is_fraud boolean NOT NULL,
            is_flagged_fraud boolean NOT NULL,
            CHECK (origin_before >= 0 AND origin_after >= 0
                AND destination_before >= 0 AND destination_after >= 0
                AND 'NaN'::numeric NOT IN
                    (origin_before, origin_after, destination_before, destination_after))
        )
    """)
    op.execute("""
        CREATE TABLE core.accounts (
            account_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            external_account_id varchar(64) NOT NULL UNIQUE CHECK (external_account_id <> ''),
            account_type varchar(20) NOT NULL
                CHECK (account_type IN ('CUSTOMER', 'MERCHANT', 'UNKNOWN')),
            first_seen_step integer NOT NULL CHECK (first_seen_step >= 0),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute(f"""
        CREATE TABLE core.transactions (
            transaction_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            source_row_id bigint NOT NULL UNIQUE
                REFERENCES staging.paysim_transactions(source_row_id),
            step integer NOT NULL CHECK (step >= 0),
            transaction_type varchar(20) NOT NULL CHECK (transaction_type IN {TYPES}),
            origin_account_id bigint NOT NULL REFERENCES core.accounts,
            destination_account_id bigint NOT NULL REFERENCES core.accounts,
            amount numeric(20,2) NOT NULL CHECK (amount >= 0 AND amount <> 'NaN'),
            origin_balance_before numeric(20,2)
                CHECK (origin_balance_before >= 0 AND origin_balance_before <> 'NaN'),
            destination_balance_before numeric(20,2)
                CHECK (destination_balance_before >= 0 AND destination_balance_before <> 'NaN'),
            ingested_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE ml.transaction_labels (
            transaction_id bigint PRIMARY KEY REFERENCES core.transactions,
            is_fraud boolean NOT NULL
        )
    """)
    for name, columns in (
        ("origin_step", "origin_account_id, step"),
        ("destination_step", "destination_account_id, step"),
        ("step", "step"),
        ("type_step", "transaction_type, step"),
    ):
        op.execute(f"CREATE INDEX idx_transactions_{name} ON core.transactions ({columns})")


def downgrade() -> None:
    # Downgrades in CI run after rolling back the test fixtures.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM audit.pipeline_runs)
               OR EXISTS (SELECT FROM core.accounts) THEN
                RAISE EXCEPTION 'Refusing to drop populated WP2 tables';
            END IF;
        END $$
    """)
    for table in (
        "ml.transaction_labels",
        "core.transactions",
        "core.accounts",
        "staging.paysim_transactions",
        "staging.rejected_rows",
        "audit.pipeline_runs",
    ):
        op.execute(f"DROP TABLE {table}")
