"""Persist research predictions and review evidence independently of the PaySim import."""

from pathlib import Path

from alembic import op

revision = "0004_scoring"
down_revision = "0003_analytics"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[1] / "sql" / "0004"


def upgrade() -> None:
    for name in ("storage", "replay_payment", "online_features", "permissions"):
        op.execute((SQL / f"{name}.sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM core.scoring_transactions)
               OR EXISTS (SELECT FROM ml.model_versions)
               OR EXISTS (SELECT FROM fraud.rules WHERE version > 1) THEN
                RAISE EXCEPTION 'Refusing to drop populated WP5 tables';
            END IF;
        END $$
    """)
    op.execute("DROP FUNCTION analytics.online_features(bigint)")
    op.execute("DROP FUNCTION core.replay_payment(bigint, integer)")
    for table in (
        "audit.alert_reviews",
        "fraud.alerts",
        "fraud.rule_hits",
        "fraud.rules",
        "ml.predictions",
        "ml.model_versions",
        "core.scoring_transactions",
    ):
        op.execute(f"DROP TABLE {table}")
    op.execute("REVOKE USAGE ON SCHEMA core, analytics, ml, fraud, audit FROM ffip_api")
