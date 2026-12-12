"""Provide historical account queries and preserve analyst evidence and decisions."""

from pathlib import Path

from alembic import op

revision = "0006_investigations"
down_revision = "0005_lifecycle"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[1] / "sql" / "0006"


def upgrade() -> None:
    for name in ("accounts", "cases"):
        op.execute((SQL / f"{name}.sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM fraud.investigation_cases) THEN
                RAISE EXCEPTION 'Refusing to drop recorded WP7 investigations';
            END IF;
        END $$;
        DROP TABLE fraud.case_evidence;
        DROP TABLE fraud.case_alerts;
        DROP TABLE fraud.case_status_history;
        DROP TABLE fraud.investigation_cases;
        DROP FUNCTION analytics.investigation_network(text, integer, text, integer, integer);
        DROP FUNCTION analytics.investigation_activity(text, integer, text);
    """)
