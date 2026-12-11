"""Establish FFIP ownership boundaries before the financial tables are introduced."""

from alembic import op
from sqlalchemy.schema import CreateSchema, DropSchema

revision = "0001_namespaces"
down_revision = None
branch_labels = None
depends_on = None

SCHEMAS = ("staging", "core", "analytics", "ml", "fraud", "audit")


def upgrade() -> None:
    # Fail on a name collision to avoid taking ownership of existing schemas.
    for name in SCHEMAS:
        op.execute(CreateSchema(name))


def downgrade() -> None:
    # PostgreSQL refuses to drop a non-empty schema. Never cascade into research data.
    for name in reversed(SCHEMAS):
        op.execute(DropSchema(name))
