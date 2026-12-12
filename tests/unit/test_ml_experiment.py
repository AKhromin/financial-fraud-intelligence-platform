import json
from pathlib import Path

import duckdb
import numpy as np
import pytest

from fraud_platform.ml.data import PERIODS, check_predictions
from fraud_platform.ml.experiment import Settings, experiment, model_card
from fraud_platform.ml.features import ALL, Batch
from fraud_platform.ml.models import Calibration, Candidate, Family, fit_tree
from fraud_platform.ml.scoring import Policy, explain


def batch(start: int, hours: int) -> Batch:
    rng = np.random.default_rng(start)
    steps = np.repeat(np.arange(start, start + hours), 12)
    x = rng.random((len(steps), len(ALL)), dtype=np.float32)
    x[:, ALL.index("amount_z_score")] = np.nan
    y = (x[:, ALL.index("amount")] > 0.8).astype(np.int8)
    return Batch(x, y, steps, np.arange(len(steps)) + start * 12)


@pytest.mark.parametrize("family", ["lightgbm", "xgboost"])
def test_native_model_roundtrip_and_shap(family: Family, tmp_path: Path) -> None:
    train = batch(1, 50)
    x = train.x[:5]
    tree, info = fit_tree(train, Candidate(family, strategy="weighted"), threads=1, rounds=6)
    assert info["params"]["scale_pos_weight"] == pytest.approx(
        (len(train.y) - train.y.sum()) / train.y.sum()
    )
    policy = Policy(tree, Calibration(0.8, 0.2), 0.4)
    policy.save(tmp_path)
    loaded = Policy.load(tmp_path, 1)
    p = loaded.predict(x)
    np.testing.assert_allclose(p, policy.predict(x))
    assert np.all((p >= 0) & (p <= 1))
    for row in explain(loaded.tree, x):
        assert len(row["terms"]) == len(ALL)
        assert row["base"] + sum(t["contribution"] for t in row["terms"]) == pytest.approx(
            row["raw_margin"], abs=1e-5
        )
        assert any(t["feature"] == "amount_z_score" and t["value"] is None for t in row["terms"])
    with pytest.raises(ValueError, match="input"):
        loaded.predict(x[:, :-1])
    metadata = json.loads((tmp_path / "policy.json").read_text())
    (tmp_path / metadata["model"]).write_bytes(b"bad")
    with pytest.raises(ValueError, match="integrity"):
        Policy.load(tmp_path, 1)


def test_end_to_end_selection_frozen_before_test(tmp_path: Path) -> None:
    seen: list[str] = []

    def read(name: str) -> Batch:
        seen.append(name)
        if name == "test":
            assert (tmp_path / "policy.json").exists()
        first, last = PERIODS[name]
        return batch(first, last - first + 1)

    settings = Settings(threads=1, rounds=4, repeats=5)
    report = experiment(read, tmp_path, settings)
    assert seen == list(PERIODS)
    comparison = report["selection"]
    assert len(comparison) == 12
    assert all(item["rows"] == 48 * 12 for item in comparison.values())
    assert all(
        item["positives"] == comparison["majority"]["positives"] for item in comparison.values()
    )
    plain = comparison["lightgbm_full_plain"]
    sampled = comparison["lightgbm_full_undersampled"]
    assert sampled["training_positives"] == plain["training_positives"]
    assert sampled["training_rows"] < plain["training_rows"]
    assert max(report["shuffled_development"]["held_out_hours"]) <= 504
    chosen = comparison[report["selected"]]
    assert chosen["average_precision"] == max(
        data["average_precision"] for data in comparison.values() if "params" in data
    )
    assert report["version"] in model_card(report)
    assert (
        report["threshold_period"]["policy"]["cost"]
        <= report["threshold_period"]["no_alerts"]["cost"]
    )
    assert (
        report["test"]["policy"]["threshold"] == report["threshold_period"]["policy"]["threshold"]
    )
    assert report["test"]["policy"]["rows"] == 143 * 12
    assert len(report["test"]["daily"]) == 6
    json.dumps(report, allow_nan=False)
    with duckdb.connect() as db:
        db.read_parquet(str(tmp_path / "predictions.parquet")).create_view("predictions")
        assert db.execute(
            """
            SELECT count(DISTINCT source_row_id), min(step), max(step),
                   sum(alert::INTEGER), count(*) FILTER (
                       WHERE risk_score <> 100 * probability OR model_version <> ?
                   )
            FROM predictions
        """,
            [report["version"]],
        ).fetchone() == (143 * 12, 601, 743, report["test"]["policy"]["alerts"], 0)
    meta = tmp_path / "policy.json"
    policy = json.loads(meta.read_text())
    policy["columns"].reverse()
    meta.write_text(json.dumps(policy))
    with pytest.raises(ValueError, match="integrity"):
        Policy.load(tmp_path, 1)


def test_independent_prediction_audit_with_tied_scores(tmp_path: Path) -> None:
    with duckdb.connect() as db:
        db.execute("""
            CREATE TABLE targets AS SELECT * FROM (VALUES (1,601,1),(2,601,0),(3,602,1))
            AS t(ordinal,hour_id,target)
        """)
        db.sql("""
            SELECT *, probability * 100 AS risk_score, 'demo' AS model_version
            FROM (VALUES (1,601,0.8::DOUBLE,true), (2,601,0.8::DOUBLE,true),
                          (3,602,0.2::DOUBLE,false)) AS t(source_row_id,step,probability,alert)
        """).write_parquet(str(tmp_path / "predictions.parquet"))
        metrics = dict(
            rows=3, tp=1, fp=1, fn=1, tn=0, threshold=0.8, average_precision=(0.5 + 2 / 3) / 2
        )
        check_predictions(db, tmp_path, "demo", metrics)
        with pytest.raises(ValueError, match="disagree"):
            check_predictions(db, tmp_path, "other", metrics)
        db.execute("UPDATE targets SET target=0 WHERE ordinal=3")
        with pytest.raises(ValueError, match="disagree"):
            check_predictions(db, tmp_path, "demo", metrics)
