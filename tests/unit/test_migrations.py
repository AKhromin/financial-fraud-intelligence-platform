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
    assert "CREATE MATERIALIZED VIEW analytics.step_totals" in ddl
    assert "CREATE VIEW analytics.account_hours" in ddl
    assert "CREATE FUNCTION analytics.neighbourhood" in ddl
    assert "CREATE FUNCTION analytics.online_features" in ddl
    assert "CREATE TABLE ml.predictions" in ddl
    assert "CREATE TABLE fraud.rule_hits" in ddl
    assert "CREATE TABLE audit.alert_reviews" in ddl
    assert "CREATE TABLE ml.candidates" in ddl
    assert "CREATE VIEW ml.current_deployment" in ddl
    assert "CREATE TABLE audit.model_actions" in ddl
    for name in ("investigation_cases", "case_status_history", "case_alerts", "case_evidence"):
        assert f"CREATE TABLE fraud.{name}" in ddl
    history, reporting = ddl.split("CREATE FUNCTION analytics.investigation_activity", 1)[1].split(
        "CREATE FUNCTION fraud.report_party", 1
    )
    assert "CREATE FUNCTION fraud.report_input" in reporting
    assert "SECURITY DEFINER SET search_path = pg_catalog, pg_temp" in reporting
    assert (
        "GRANT EXECUTE ON FUNCTION fraud.report_input(bigint, bigint) TO ffip_report" in reporting
    )
    assert "ml.transaction_labels" not in reporting and "staging." not in reporting
    assert history.count("SECURITY DEFINER SET search_path = pg_catalog, pg_temp") == 2
    assert "CREATE FUNCTION analytics.investigation_network" in history
    assert "ml.transaction_labels" not in history and "staging." not in history
    features = ddl.split("CREATE VIEW analytics.features_v1 AS", 1)[1].split(";", 1)[0]
    assert "RANGE BETWEEN 168 PRECEDING AND 1 PRECEDING" in features
    for forbidden in ("ml.", "staging.", "is_fraud", "is_flagged_fraud"):
        assert forbidden not in features


def test_downgrade_does_not_cascade() -> None:
    sql = StringIO()
    command.downgrade(Config("alembic.ini", output_buffer=sql), "head:base", sql=True)
    ddl = sql.getvalue()
    assert "CASCADE" not in ddl.upper()
    assert ddl.index("Refusing to drop recorded WP7 investigations") < ddl.index("DROP TABLE")
    assert ddl.index("Refusing to drop registered WP6 models") < ddl.index("DROP TABLE ml.")
    assert ddl.index("DROP TABLE fraud.case_alerts") < ddl.index("DROP TABLE fraud.alerts")
    assert ddl.index("Refusing to drop populated WP5 tables") < ddl.index("DROP TABLE fraud.alerts")
    assert ddl.index("Refusing to drop populated WP2 tables") < ddl.index(
        "DROP TABLE ml.transaction_labels"
    )
    assert ddl.index("DROP VIEW analytics.features_v1") < ddl.index("DROP TABLE core.transactions")
    assert ddl.index("DROP TABLE core.transactions") < ddl.index("DROP TABLE core.accounts")
    for schema in SCHEMAS:
        assert f"DROP SCHEMA {schema};" in ddl
