"""Run migrations with a short-lived connection or render reviewable PostgreSQL SQL."""

from alembic import context
from sqlalchemy import create_engine, pool

from fraud_platform.config import database_url


def run() -> None:
    if context.is_offline_mode():
        context.configure(
            dialect_name="postgresql", literal_binds=True, version_table_schema="public"
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(database_url(), poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, version_table_schema="public")
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run()
