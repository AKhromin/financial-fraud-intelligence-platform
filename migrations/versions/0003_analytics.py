"""Add hour-level reporting, as-of features and bounded account exploration."""

from pathlib import Path

from alembic import op

revision = "0003_analytics"
down_revision = "0002_paysim"
branch_labels = None
depends_on = None

# Freeze these definitions with this revision. Later changes belong in new revisions.
SQL = Path(__file__).resolve().parents[1] / "sql" / "0003"


def upgrade() -> None:
    op.execute("""
        CREATE MATERIALIZED VIEW analytics.step_totals AS
        SELECT step, transaction_type, count(*) AS payments, sum(amount) AS amount
        FROM core.transactions
        GROUP BY step, transaction_type
        WITH NO DATA
    """)
    op.execute("CREATE UNIQUE INDEX step_type ON analytics.step_totals (step, transaction_type)")
    for name in ("account_hours", "features_v1", "neighbourhood"):
        op.execute((SQL / f"{name}.sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("DROP FUNCTION analytics.neighbourhood(bigint, integer, integer, integer)")
    op.execute("DROP VIEW analytics.features_v1")
    op.execute("DROP VIEW analytics.account_hours")
    op.execute("DROP MATERIALIZED VIEW analytics.step_totals")
