from io import StringIO

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

SCHEMAS = {"staging", "core", "analytics", "ml", "fraud", "audit"}


def test_history_has_one_head() -> None:
    history = ScriptDirectory.from_config(Config("alembic.ini"))
    assert len(history.get_heads()) == 1
    assert history.get_bases() == ["0001_namespaces"]


def test_offline_sql_needs_no_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FFIP_DB_PASSWORD", raising=False)
    sql = StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=sql), "head", sql=True)
    ddl = sql.getvalue()
    assert ddl.strip().startswith("BEGIN;")
    assert ddl.strip().endswith("COMMIT;")
    for schema in SCHEMAS:
        assert f"CREATE SCHEMA {schema};" in ddl
    assert "CREATE TABLE staging.paysim_transactions" in ddl
    assert "CREATE TABLE audit.pipeline_runs" in ddl
    assert "CREATE TABLE ml.transaction_labels" in ddl
    assert ddl.count("REFERENCES core.accounts") == 2


def test_downgrade_does_not_cascade() -> None:
    sql = StringIO()
    command.downgrade(Config("alembic.ini", output_buffer=sql), "head:base", sql=True)
    ddl = sql.getvalue()
    assert "CASCADE" not in ddl.upper()
    assert ddl.index("Refusing to drop populated WP2 tables") < ddl.index("DROP TABLE")
    assert ddl.index("DROP TABLE core.transactions") < ddl.index("DROP TABLE core.accounts")
    for schema in SCHEMAS:
        assert f"DROP SCHEMA {schema};" in ddl
