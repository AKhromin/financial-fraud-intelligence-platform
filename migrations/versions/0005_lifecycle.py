"""Link immutable policies to experiments and record explicit release decisions."""

from alembic import op

revision = "0005_lifecycle"
down_revision = "0004_scoring"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE ml.candidates (
            model_version text PRIMARY KEY REFERENCES ml.model_versions
                CHECK (model_version ~ '^wp4-[0-9a-f]{16}$'),
            run_id text NOT NULL UNIQUE CHECK (run_id ~ '^[0-9a-f]{32}$'),
            registry_version integer NOT NULL UNIQUE CHECK (registry_version > 0),
            provenance jsonb NOT NULL CHECK (jsonb_typeof(provenance) = 'object'),
            hashes jsonb NOT NULL CHECK (jsonb_typeof(hashes) = 'object'),
            baseline jsonb NOT NULL CHECK (jsonb_typeof(baseline) = 'object'),
            registered_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE TABLE audit.model_actions (
            action_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            action text NOT NULL CHECK (action IN ('approve','promote','rollback')),
            model_version text NOT NULL REFERENCES ml.candidates,
            actor varchar(80) NOT NULL CHECK (btrim(actor) <> ''),
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE UNIQUE INDEX single_approval ON audit.model_actions (model_version)
            WHERE action = 'approve';

        CREATE VIEW ml.model_lineage AS
            SELECT model_version, run_id, registry_version, provenance, registered_at
            FROM ml.candidates;
        CREATE VIEW ml.current_deployment AS
            SELECT current_release.action_id, current_release.model_version,
                   approved.actor AS approver, c.hashes
            FROM (SELECT action_id, model_version FROM audit.model_actions
                  WHERE action IN ('promote','rollback')
                  ORDER BY action_id DESC LIMIT 1) current_release
            JOIN ml.candidates c USING (model_version)
            LEFT JOIN audit.model_actions approved ON approved.model_version = c.model_version
                AND approved.action = 'approve' AND approved.action_id < current_release.action_id;
        GRANT SELECT ON ml.model_lineage, ml.current_deployment TO ffip_api;
    """)


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM ml.candidates) THEN
                RAISE EXCEPTION 'Refusing to drop registered WP6 models';
            END IF;
        END $$;
        DROP VIEW ml.current_deployment;
        DROP VIEW ml.model_lineage;
        DROP TABLE audit.model_actions;
        DROP TABLE ml.candidates;
    """)
