import csv
import json
from pathlib import Path

import duckdb
import numpy as np
import pytest

from fraud_platform.analytics.snapshot import FEATURES, KEYS, SCHEMA, write_parquet
from fraud_platform.ingestion.validation import HEADER, checksum
from fraud_platform.ml.data import PERIODS, Hour, prepare, profile
from fraud_platform.ml.features import ALL, BALANCES, GROUPS, NETWORK, logistic_inputs, read_period


def test_frozen_splits_cover_every_hour_once() -> None:
    assert PERIODS == {
        "train": (1, 456),
        "selection": (457, 504),
        "calibration": (505, 552),
        "threshold": (553, 600),
        "test": (601, 743),
    }
    hours = [Hour(i, 2 if i <= 720 else 1, 1) for i in range(1, 744)]
    report = profile(hours)
    assert sum(v["positives"] for v in report["splits"].values()) == 743
    assert report["splits"]["test"]["negatives"] == 120
    with pytest.raises(ValueError, match="743"):
        profile(hours[1:])
    with pytest.raises(ValueError, match="Both classes"):
        profile([Hour(i, 2, int(i <= 600)) for i in range(1, 744)])


def test_ablation_columns_and_exclusions() -> None:
    assert len(set(ALL)) == len(ALL) == 34
    assert set(ALL) - set(GROUPS["no_balances"]) == set(BALANCES)
    assert set(ALL) - set(GROUPS["behaviour"]) == set(NETWORK)
    assert not set(ALL).intersection(
        {
            "step",
            "source_row_id",
            "origin_account_id",
            "destination_account_id",
            "isFraud",
            "isFlaggedFraud",
            "newbalanceOrig",
            "newbalanceDest",
            "target",
        }
    )


def tiny(folder: Path, *, changed: bool = False, mismatch: bool = False) -> Path:
    source = folder / "payments.csv"
    copy = folder / "features.csv"
    parquet = folder / "features.parquet"
    with source.open("w", newline="") as raw, copy.open("w", newline="") as rows:
        csv.writer(raw).writerow(HEADER)
        writer = csv.DictWriter(rows, fieldnames=list(SCHEMA))
        writer.writeheader()
        for i, step in enumerate((1, 456, 457, 504, 505, 552, 553, 600, 601, 743), 1):
            label = i % 2
            csv.writer(raw).writerow(
                [
                    step,
                    "TRANSFER",
                    i,
                    "C1",
                    20,
                    99 if changed else 10,
                    "C2",
                    0,
                    100 if changed else 0,
                    1 - label if changed else label,
                    int(changed),
                ]
            )
            writer.writerow(
                {
                    "source_row_id": i + int(mismatch),
                    "step": step,
                    "amount": i,
                    "transaction_type": "TRANSFER",
                    "destination_account_type": "CUSTOMER",
                    "origin_balance_before": 20,
                    "destination_balance_before": 0,
                    "amount_to_balance_ratio": i / 20,
                    "amount_z_score": 0 if label else None,
                }
            )
    write_parquet(copy, parquet, 10)
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "source_sha256": checksum(source),
                "parquet_sha256": checksum(parquet),
                "version": "v1",
                "features": FEATURES,
                "keys": KEYS,
                "source_rows": 10,
                "rows": 10,
                "step_range": [1, 743],
            }
        )
    )
    return source


def test_labels_and_outcomes_never_enter_matrix(tmp_path: Path) -> None:
    source = tiny(tmp_path)
    with duckdb.connect() as db:
        prepare(db, source, tmp_path)
        original = read_period(db, "train")
        for index, period in enumerate(PERIODS):
            data = read_period(db, period)
            assert tuple(data.steps) == PERIODS[period]
            assert data.ids.tolist() == [2 * index + 1, 2 * index + 2]
            assert data.y.tolist() == [1, 0]
            assert data.x[:, ALL.index("type_TRANSFER")].tolist() == [1, 1]
            assert data.x[:, ALL.index("type_PAYMENT")].tolist() == [0, 0]
    with duckdb.connect() as db:
        prepare(db, tiny(tmp_path, changed=True), tmp_path)
        changed = read_period(db, "train")
        np.testing.assert_equal(original.x, changed.x)
        np.testing.assert_equal(original.y, 1 - changed.y)
    assert np.isnan(original.x[1, ALL.index("amount_z_score")])
    design = logistic_inputs(original.x)
    assert np.isfinite(design).all()
    assert not np.array_equal(design[0, len(ALL) :], design[1, len(ALL) :])


def test_reject_misaligned_or_corrupt_snapshot(tmp_path: Path) -> None:
    source = tiny(tmp_path, mismatch=True)
    with duckdb.connect() as db, pytest.raises(ValueError, match="align"):
        prepare(db, source, tmp_path)
    with source.open("a") as stream:
        stream.write("\n")
    with duckdb.connect() as db, pytest.raises(ValueError, match="checksum"):
        prepare(db, source, tmp_path)


def test_forbidden_parquet_column_rejected_even_with_matching_digest(tmp_path: Path) -> None:
    source = tiny(tmp_path)
    path = tmp_path / "features.parquet"
    old = tmp_path / "old.parquet"
    path.rename(old)
    with duckdb.connect() as db:
        db.read_parquet(str(old)).project("*, 1 as isFraud").write_parquet(str(path))
        manifest = tmp_path / "manifest.json"
        meta = json.loads(manifest.read_text())
        meta["parquet_sha256"] = checksum(path)
        manifest.write_text(json.dumps(meta))
        with pytest.raises(ValueError, match="Parquet columns"):
            prepare(db, source, tmp_path)


def test_balance_features_checked_against_source(tmp_path: Path) -> None:
    source = tiny(tmp_path)
    source.write_text(source.read_text().replace("C1,20,", "C1,21,"))
    path = tmp_path / "manifest.json"
    meta = json.loads(path.read_text())
    meta["source_sha256"] = checksum(source)
    path.write_text(json.dumps(meta))
    with duckdb.connect() as db, pytest.raises(ValueError, match="align"):
        prepare(db, source, tmp_path)
