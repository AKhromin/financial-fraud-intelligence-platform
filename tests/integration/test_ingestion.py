"""Real COPY and SQL transforms. Always roll back the enclosing fixture transaction."""

import os
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from fraud_platform.database import Connection, connect
from fraud_platform.ingestion.loader import ingest

pytestmark = pytest.mark.integration


@pytest.fixture
def clean_db() -> Iterator[Connection]:
    if os.getenv("FFIP_INTEGRATION") != "1":
        pytest.skip("Use make verify to run on the disposable PostgreSQL service")
    with connect() as db, db.transaction(force_rollback=True):
        assert db.execute("SELECT count(*) FROM audit.pipeline_runs").fetchone() == (0,)
        yield db


def test_import_extend_and_retry(clean_db: Connection, sample_csv: Path) -> None:
    db = clean_db
    first = ingest(db, sample_csv, limit=2, batch_size=1)
    extended = ingest(db, sample_csv, batch_size=2)
    again = ingest(db, sample_csv, expect_repeat=True)
    assert [first["inserted_rows"], extended["inserted_rows"], again["inserted_rows"]] == [2, 2, 0]
    assert len({first["run_id"], extended["run_id"], again["run_id"]}) == 3
    assert again["already_present"] == again["accepted_rows"] == 4
    assert again["source_rows"] == 5 and again["rejected_rows"] == 1
    assert db.execute("SELECT count(*) FROM staging.rejected_rows").fetchone() == (2,)
    assert db.execute(
        "SELECT source_row_id, raw_record, reason FROM staging.rejected_rows WHERE run_id = %s",
        (again["run_id"],),
    ).fetchone() == (3, sample_csv.read_bytes().splitlines(keepends=True)[3], "invalid amount")
    assert db.execute(
        "SELECT external_account_id, account_type, first_seen_step FROM core.accounts ORDER BY 1"
    ).fetchall() == [("C1", "CUSTOMER", 1), ("C2", "CUSTOMER", 1), ("M9", "MERCHANT", 1)]
    assert db.execute(
        """
        SELECT t.source_row_id, src.external_account_id, dst.external_account_id,
               t.amount, t.destination_balance_before, l.is_fraud
        FROM core.transactions t JOIN ml.transaction_labels l USING (transaction_id)
        JOIN core.accounts src ON src.account_id = t.origin_account_id
        JOIN core.accounts dst ON dst.account_id = t.destination_account_id
        ORDER BY 1
        """
    ).fetchall() == [
        (1, "C1", "M9", Decimal("2.50"), None, False),
        (2, "C1", "C2", Decimal("40.00"), Decimal("0"), True),
        (4, "C2", "C1", Decimal("1.25"), Decimal("17.50"), False),
        (5, "C1", "M9", Decimal("2.50"), None, False),
    ]
    assert db.execute(
        "SELECT count(*) FROM audit.pipeline_runs WHERE status='SUCCEEDED'"
    ).fetchone() == (3,)


def test_repeat_guard_rolls_back_unexpected_rows(clean_db: Connection, sample_csv: Path) -> None:
    ingest(clean_db, sample_csv, limit=2)
    with pytest.raises(ValueError, match="would insert 2"):
        ingest(clean_db, sample_csv, expect_repeat=True)
    assert clean_db.execute("SELECT count(*) FROM core.transactions").fetchone() == (2,)
    assert ingest(clean_db, sample_csv, limit=2, expect_repeat=True)["inserted_rows"] == 0


def test_atomic_failure_and_retry(clean_db: Connection, sample_csv: Path) -> None:
    # A strict full-release check fails only after all batches have been processed.
    with pytest.raises(ValueError, match="full PaySim"):
        ingest(clean_db, sample_csv, batch_size=1, expect_full=True)
    assert clean_db.execute(
        """SELECT status, source_rows, inserted_rows, error_message IS NOT NULL
           FROM audit.pipeline_runs"""
    ).fetchone() == ("FAILED", 5, 0, True)
    assert clean_db.execute(
        """SELECT (SELECT count(*) FROM staging.paysim_transactions),
                  (SELECT count(*) FROM core.accounts), (SELECT count(*) FROM core.transactions),
                  (SELECT count(*) FROM ml.transaction_labels),
                  (SELECT count(*) FROM staging.rejected_rows)"""
    ).fetchone() == (0, 0, 0, 0, 0)
    assert ingest(clean_db, sample_csv)["inserted_rows"] == 4


def test_reject_changed_source_and_detect_missing_labels(
    clean_db: Connection, sample_csv: Path
) -> None:
    ingest(clean_db, sample_csv)
    original = sample_csv.read_bytes()
    sample_csv.write_bytes(original.replace(b"2.50", b"9.50"))
    with pytest.raises(ValueError, match="different PaySim file"):
        ingest(clean_db, sample_csv)
    sample_csv.write_bytes(original)
    clean_db.execute("DELETE FROM ml.transaction_labels WHERE is_fraud")
    with pytest.raises(RuntimeError, match="disagree"):
        ingest(clean_db, sample_csv)


def test_constraints_and_outcome_isolation(clean_db: Connection, sample_csv: Path) -> None:
    ingest(clean_db, sample_csv)
    with pytest.raises(psycopg.errors.ForeignKeyViolation), clean_db.transaction():
        clean_db.execute("UPDATE core.transactions SET destination_account_id = -1")
    with pytest.raises(psycopg.errors.UniqueViolation), clean_db.transaction():
        clean_db.execute("UPDATE core.transactions SET source_row_id = 1 WHERE source_row_id = 2")
    with pytest.raises(psycopg.errors.CheckViolation), clean_db.transaction():
        clean_db.execute("UPDATE core.transactions SET amount = -0.01")
    columns = clean_db.execute(
        """SELECT column_name FROM information_schema.columns
           WHERE table_schema = 'core' AND table_name = 'transactions'"""
    )
    assert {row[0] for row in columns}.isdisjoint(
        {"is_fraud", "is_flagged_fraud", "origin_after", "destination_after"}
    )
