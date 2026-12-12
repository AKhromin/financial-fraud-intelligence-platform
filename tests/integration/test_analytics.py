"""Reference arithmetic on small timelines. Never commit fixture payments."""

import json
import os
from collections.abc import Iterator
from decimal import Decimal
from math import sqrt
from pathlib import Path

import duckdb
import psycopg
import pytest

from fraud_platform.analytics.benchmark import run_scale
from fraud_platform.analytics.snapshot import SCHEMA, copy_csv, write_parquet
from fraud_platform.analytics.verify import verify_snapshot
from fraud_platform.database import Connection, connect
from fraud_platform.ingestion.loader import ingest
from fraud_platform.ingestion.validation import checksum

pytestmark = pytest.mark.integration

# At step 170, inclusive lower bounds are 169, 146 and 2 respectively.
HISTORY = [
    (1, "TRANSFER", 1000, "C1", "C2"),
    (2, "TRANSFER", 10, "C1", "C2"),
    (2, "TRANSFER", 12, "C2", "C1"),
    (145, "CASH_OUT", 20, "C1", "C3"),
    (146, "CASH_OUT", 30, "C1", "C3"),
    (146, "TRANSFER", 70, "C2", "C1"),
    (169, "TRANSFER", 40, "C1", "C4"),
    (169, "PAYMENT", 50, "C1", "C4"),
    (169, "TRANSFER", 9, "C3", "C1"),
    (169, "TRANSFER", 8, "C4", "C6"),
    (170, "TRANSFER", 60, "C1", "C2"),
    (170, "TRANSFER", 90, "C1", "C5"),
    (170, "TRANSFER", 5, "C5", "C1"),
    (171, "TRANSFER", 5000, "C1", "C7"),
    (172, "PAYMENT", 100, "C6", "M8"),
]


@pytest.fixture
def timeline(tmp_path: Path, sample_csv: Path) -> Iterator[Connection]:
    if os.getenv("FFIP_INTEGRATION") != "1":
        pytest.skip("Requires the disposable PostgreSQL test service")
    path = tmp_path / "timeline.csv"
    path.write_text(
        sample_csv.read_text().splitlines()[0]
        + "\n"
        + "".join(
            f"{step},{kind},{value},{src},0,0,{dst},0,0,0,0\n"
            for step, kind, value, src, dst in HISTORY
        )
    )
    with connect() as db, db.transaction(force_rollback=True):
        assert db.execute("SELECT count(*) FROM audit.pipeline_runs").fetchone() == (0,)
        ingest(db, path, batch_size=3)
        yield db


def test_windows_and_direction(timeline: Connection) -> None:
    row = timeline.execute("""
        SELECT outgoing_count_1h, outgoing_count_24h, outgoing_count_7d,
               outgoing_amount_24h, incoming_amount_24h, mean_transaction_amount_7d,
               std_transaction_amount_7d, amount_z_score, cash_out_ratio, transfer_ratio,
               account_age_hours, hours_since_last_transaction, unique_recipients_7d,
               prior_counterparty_count, is_new_recipient, in_degree, out_degree,
               weighted_in_degree, weighted_out_degree, reciprocal_connections
        FROM analytics.features_v1 WHERE source_row_id = 11
    """).fetchone()
    assert row
    assert row[:6] == (2, 3, 5, 120, 79, 30)
    assert row[6:10] == pytest.approx((sqrt(250), 30 / sqrt(250), 0.4, 0.4))
    assert row[10:] == (169, 1, 3, 2, False, 2, 3, 91, 1150, 2)
    assert timeline.execute("""
        SELECT prior_counterparty_count, is_new_recipient
        FROM analytics.features_v1 WHERE source_row_id=12
    """).fetchone() == (0, True)
    assert timeline.execute("""
        SELECT step, outgoing_count, incoming_count, outgoing_amount, incoming_amount
        FROM analytics.account_hours JOIN core.accounts USING (account_id)
        WHERE external_account_id = 'C1' AND step = 169
    """).fetchone() == (169, 2, 1, 90, 9)


def test_recipient_velocity_uses_only_completed_hours(timeline: Connection) -> None:
    # C1 receives 70 at 146, 9 at 169. Its step-170 receipt must not include itself.
    rows = timeline.execute("""
        SELECT source_row_id, recipient_incoming_count_1h,
               recipient_incoming_count_24h, recipient_incoming_amount_24h
        FROM analytics.features_v1 WHERE source_row_id IN (7, 8, 13) ORDER BY 1
    """).fetchall()
    assert rows == [(7, 0, 0, 0), (8, 0, 0, 0), (13, 1, 2, 79)]


def test_no_history_and_receive_only(timeline: Connection) -> None:
    rows = timeline.execute("""
        SELECT source_row_id, outgoing_count_7d, incoming_amount_24h, account_age_hours,
               hours_since_last_transaction, amount_z_score, cash_out_ratio,
               amount_to_balance_ratio, destination_balance_before, destination_account_type
        FROM analytics.features_v1 WHERE source_row_id IN (1, 15) ORDER BY source_row_id
    """).fetchall()
    assert rows == [
        (1, 0, 0, None, None, None, None, None, Decimal(0), "CUSTOMER"),
        (15, 0, 8, 3, 3, None, None, None, None, "MERCHANT"),
    ]


def test_current_peers_future_and_outcomes_cannot_change_features(timeline: Connection) -> None:
    query = "SELECT * FROM analytics.features_v1 WHERE source_row_id = 11"
    before = timeline.execute(query).fetchone()
    assert before is not None
    timeline.execute("UPDATE ml.transaction_labels SET is_fraud = true")
    timeline.execute("""
        UPDATE staging.paysim_transactions SET origin_after = 999, is_flagged_fraud = true
    """)
    timeline.execute("""
        UPDATE core.transactions SET amount = 999999, destination_account_id = (
            SELECT account_id FROM core.accounts WHERE external_account_id = 'C2'
        ) WHERE source_row_id IN (12, 13, 14)
    """)
    assert timeline.execute(query).fetchone() == before
    timeline.execute(
        "DELETE FROM ml.transaction_labels WHERE transaction_id IN (SELECT "
        "transaction_id FROM core.transactions WHERE source_row_id > 11)"
    )
    timeline.execute("DELETE FROM core.transactions WHERE source_row_id > 11")
    assert timeline.execute(query).fetchone() == before


def test_network_bounds_and_cutoff(timeline: Connection) -> None:
    query = """
        SELECT a.external_account_id, n.distance
        FROM core.accounts seed
        CROSS JOIN LATERAL analytics.neighbourhood(seed.account_id, 170, %s, %s) n
        JOIN core.accounts a ON a.account_id = n.account_id
        WHERE seed.external_account_id='C1' ORDER BY 1
    """
    assert timeline.execute(query, (2, 10)).fetchall() == [
        ("C2", 1),
        ("C3", 1),
        ("C4", 1),
        ("C6", 2),
    ]
    assert timeline.execute(query, (1, 1)).fetchall() == [("C2", 1)]
    with pytest.raises(psycopg.errors.InvalidParameterValue), timeline.transaction():
        timeline.execute(query, (4, 10))


def test_sql_examples_and_export(timeline: Connection, tmp_path: Path) -> None:
    for path in sorted(Path("sql/analytics").glob("*.sql")):
        timeline.execute(path.read_text())
    assert timeline.execute("SELECT sum(payments) FROM analytics.step_totals").fetchone() == (
        len(HISTORY),
    )
    source, output = tmp_path / "rows.csv", tmp_path / "features.parquet"
    copy_csv(timeline, "SELECT * FROM analytics.features_v1 ORDER BY source_row_id", source)
    assert write_parquet(source, output, len(HISTORY)) == (1, 172)
    csv = tmp_path / "timeline.csv"
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "source_sha256": checksum(csv),
                "parquet_sha256": checksum(output),
                "rows": len(HISTORY),
                "source_rows": len(HISTORY),
            }
        )
    )
    verify_snapshot(csv, tmp_path)
    with duckdb.connect() as engine:
        data = engine.read_parquet(str(output))
        assert data.columns == list(SCHEMA)
        assert data.filter("source_row_id=11").project("amount,is_new_recipient").fetchall() == [
            (Decimal("60.00"), False)
        ]


def test_benchmark_rolls_back_its_tables(timeline: Connection, tmp_path: Path) -> None:
    result = run_scale(timeline, len(HISTORY), 1, tmp_path)
    assert result["rows"] == len(HISTORY)
    assert timeline.execute("SELECT to_regclass('pg_temp.wp3_payments')").fetchone() == (None,)


def test_online_sql_matches_every_offline_feature_and_ignores_future_rows(
    timeline: Connection,
) -> None:
    timeline.execute("""
        INSERT INTO core.scoring_transactions (
            scoring_context, source_row_id, external_transaction_id, step, transaction_type,
            origin_account_id, destination_account_id, amount, origin_balance_before,
            destination_balance_before
        )
        SELECT 'replay', t.source_row_id, r.* FROM core.transactions t
        CROSS JOIN LATERAL core.replay_payment(t.source_row_id, t.step) r
    """)
    rows = timeline.execute("""
        SELECT s.source_row_id, to_jsonb(f), to_jsonb(b) - 'source_row_id' - 'step'
        FROM core.scoring_transactions s
        CROSS JOIN LATERAL analytics.online_features(s.transaction_id) f
        JOIN analytics.features_v1 b ON b.source_row_id = s.source_row_id
    """).fetchall()
    assert len(rows) == len(HISTORY)
    for key, online, offline in rows:
        assert online == offline, key
    query = """
        SELECT f.* FROM core.scoring_transactions s
        CROSS JOIN LATERAL analytics.online_features(s.transaction_id) f
        WHERE s.source_row_id = 11
    """
    before = timeline.execute(query).fetchone()
    timeline.execute("UPDATE ml.transaction_labels SET is_fraud = true")
    timeline.execute("UPDATE staging.paysim_transactions SET origin_after = 99999")
    timeline.execute("UPDATE core.transactions SET amount = 777777 WHERE step >= 170")
    assert before is not None and timeline.execute(query).fetchone() == before
