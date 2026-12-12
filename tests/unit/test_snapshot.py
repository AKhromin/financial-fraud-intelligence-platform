"""Exercise the actual Parquet codec without needing a running database."""

import csv
import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import duckdb
import pytest

from fraud_platform.analytics.benchmark import measure
from fraud_platform.analytics.snapshot import FEATURES, SCHEMA, export_snapshot, write_parquet
from fraud_platform.analytics.verify import verify_snapshot
from fraud_platform.ingestion.validation import checksum


def make_csv(path: Path, ids: list[int]) -> None:
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(SCHEMA))
        writer.writeheader()
        for key in ids:
            writer.writerow(
                {
                    "source_row_id": key,
                    "step": 1,
                    "transaction_type": "TRANSFER",
                    "amount": "999999999999999999.99",
                    "is_new_recipient": "t",
                }
            )


def test_types_and_isolation(tmp_path: Path) -> None:
    source = tmp_path / "source.csv"
    target = tmp_path / "features.parquet"
    make_csv(source, [1, 3])  # A quarantined source row can leave a gap.
    assert write_parquet(source, target, 2) == (1, 1)
    with duckdb.connect() as engine:
        data = engine.read_parquet(str(target))
        assert data.columns == list(SCHEMA)
        assert [str(t) for t in data.types] == list(SCHEMA.values())
        assert data.project("amount,is_new_recipient,amount_z_score").fetchone() == (
            Decimal("999999999999999999.99"),
            True,
            None,
        )
    forbidden = {
        "step",
        "transaction_id",
        "source_row_id",
        "origin_account_id",
        "destination_account_id",
        "origin_after",
        "destination_after",
        "is_fraud",
        "is_flagged_fraud",
    }
    assert forbidden.isdisjoint(FEATURES)


@pytest.mark.parametrize("ids", [[1, 1], [2, 1], [0, 1], [1]])
def test_bad_snapshot_rows(tmp_path: Path, ids: list[int]) -> None:
    path = tmp_path / "copy.csv"
    make_csv(path, ids)
    with pytest.raises(ValueError, match="reconciliation"):
        write_parquet(path, tmp_path / "bad.parquet", 2)


def test_schema_drift_fails_before_export(tmp_path: Path) -> None:
    source = tmp_path / "unexpected.csv"
    source.write_text("source_row_id,step,is_fraud\n1,1,t\n")
    with pytest.raises(ValueError, match="Unexpected columns"):
        write_parquet(source, tmp_path / "bad.parquet", 1)


def test_snapshot_repeat_and_conflict(tmp_path: Path) -> None:
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = ("a" * 64, 3, 2, 2)
    path = tmp_path / "input.csv"
    make_csv(path, [1, 3])
    cursor = db.cursor.return_value.__enter__.return_value
    cursor.copy.return_value.__enter__.return_value = [path.read_bytes()]
    folder = tmp_path / "out"
    result = export_snapshot(db, folder)
    manifest = json.loads((result / "manifest.json").read_text())
    parquet = result / "features.parquet"
    assert manifest["parquet_sha256"] == checksum(parquet)
    assert manifest["source_rows"] == 3 and manifest["rows"] == 2
    assert manifest["features"] == FEATURES
    assert export_snapshot(db, folder) == result
    parquet.write_bytes(b"corruption")
    with pytest.raises(ValueError, match="Snapshot conflict"):
        export_snapshot(db, folder)
    assert parquet.read_bytes() == b"corruption"
    assert list(folder.iterdir()) == [result]


@pytest.mark.parametrize("record", [None, ("a" * 64, 3, 3, 2)])
def test_export_requires_matching_audit(tmp_path: Path, record: object) -> None:
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = record
    with pytest.raises(ValueError, match="reconciled"):
        export_snapshot(db, tmp_path)
    assert not list(tmp_path.iterdir())


def test_benchmark_detects_unstable_results() -> None:
    with pytest.raises(ValueError, match="changed"):
        measure(MagicMock(side_effect=[[(1,)], [(2,)]]), 1)


def test_independent_audit_catches_same_hour_leakage(tmp_path: Path) -> None:
    source = tmp_path / "payments.csv"
    source.write_text(
        "step,type,amount,nameOrig,nameDest\n"
        "1,TRANSFER,3.50,C1,C2\n"
        "1,TRANSFER,4.50,C1,C2\n"
        "2,TRANSFER,7.00,C1,C2\n"
    )
    copy, parquet = tmp_path / "rows.csv", tmp_path / "features.parquet"
    for peer_count in (0, 1):
        with copy.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(SCHEMA))
            writer.writeheader()
            for key, amount in enumerate(("3.50", "4.50", "7.00"), start=1):
                prior = 2 if key == 3 else 0
                writer.writerow(
                    {
                        "source_row_id": key,
                        "step": 2 if prior else 1,
                        "transaction_type": "TRANSFER",
                        "amount": amount,
                        "outgoing_count_1h": prior,
                        "outgoing_count_24h": prior,
                        "outgoing_count_7d": prior,
                        "outgoing_amount_24h": 8 if prior else 0,
                        "incoming_amount_24h": 0,
                        "prior_counterparty_count": prior,
                        "is_new_recipient": not prior,
                        "recipient_incoming_count_1h": peer_count if key == 2 else prior,
                        "recipient_incoming_count_24h": prior,
                        "recipient_incoming_amount_24h": 8 if prior else 0,
                    }
                )
        write_parquet(copy, parquet, 3)
        (tmp_path / "manifest.json").write_text(
            json.dumps(
                {
                    "source_sha256": checksum(source),
                    "parquet_sha256": checksum(parquet),
                    "rows": 3,
                    "source_rows": 3,
                }
            )
        )
        if peer_count:
            with pytest.raises(ValueError, match="recipient"):
                verify_snapshot(source, tmp_path)
        else:
            verify_snapshot(source, tmp_path)
