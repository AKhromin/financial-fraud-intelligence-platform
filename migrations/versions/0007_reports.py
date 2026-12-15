"""Expose only the linked-alert reporting function to the read-only login."""

from pathlib import Path

from alembic import op

revision = "0007_reports"
down_revision = "0006_investigations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    query = Path(__file__).resolve().parents[1] / "sql" / "0007" / "reports.sql"
    op.execute(query.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION fraud.report_input(bigint, bigint);
        DROP FUNCTION fraud.report_party(text, integer, text);
        REVOKE USAGE ON SCHEMA fraud FROM ffip_report;
    """)
