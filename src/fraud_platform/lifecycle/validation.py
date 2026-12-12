"""Reconcile a frozen WP4 run against the original release before registration."""

import hashlib
import json
import math
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
from sklearn.metrics import precision_recall_curve

from fraud_platform.api.scoring import Model
from fraud_platform.ingestion.validation import checksum
from fraud_platform.ml.data import PERIODS, check_predictions, inspect_release
from fraud_platform.ml.features import read_period
from fraud_platform.ml.metrics import Costs, evaluate, optimise
from fraud_platform.ml.models import Calibration
from fraud_platform.ml.scoring import write_json
from fraud_platform.monitoring.drift import distribution


def quality(model: Model, report: dict[str, Any]) -> None:
    """Gate on the threshold period only. The final holdout never selects a policy."""
    policy = model.policy
    metrics = report["threshold_period"]["policy"]
    threshold = policy.threshold
    prevalence = metrics["positives"] / metrics["rows"]
    if (
        model.version != report["version"]
        or policy.tree.candidate.name != report["selected"]
        or asdict(policy.calibration) != report["calibration"]
        or policy.calibration.slope <= 0
        or threshold is None
        or not 0 < threshold < 1
        or threshold != metrics["threshold"]
        or threshold != report["test"]["policy"]["threshold"]
        or not 0 < prevalence < 1
        or not prevalence < metrics["average_precision"] <= 1 + 1e-12
        or not 0 <= metrics["brier"] < prevalence * (1 - prevalence)
        or not 0 <= metrics["cost"] < metrics["positives"] * report["settings"]["costs"]["fn"]
    ):
        raise ValueError("Policy, calibration, threshold or validation quality check failed")


def validate(
    run: Path, source: Path, snapshot: Path, output: Path, expected: str
) -> tuple[Model, dict[str, Any], dict[str, Any]]:
    model = Model.load(run, expected)
    report = json.loads((run / "report.json").read_text())
    quality(model, report)
    policy = model.policy
    costs = Costs(**report["settings"]["costs"])
    group = policy.tree.candidate.group
    with duckdb.connect(config={"threads": 1}) as db:
        info = inspect_release(db, source, snapshot)
        if info["snapshot"] != report["snapshot"] or info["splits"] != report["splits"]:
            raise ValueError("Training data or temporal splits differ from the verified release")
        check_predictions(db, run, expected, report["test"]["policy"])
        calibration = read_period(db, "calibration")
        fitted = Calibration.fit(policy.tree.predict(calibration.select(group)), calibration.y)
        if not np.allclose(
            [fitted.slope, fitted.intercept],
            [policy.calibration.slope, policy.calibration.intercept],
            rtol=1e-5,
            atol=1e-7,
        ):
            raise ValueError("Calibration cannot be reproduced")
        for period, section in (("threshold", "threshold_period"), ("test", "test")):
            batch = read_period(db, period)
            p = policy.predict(batch.select(group))
            results = evaluate(batch.y, p, policy.threshold, costs, report["settings"]["k"])
            saved = report[section]["policy"]
            if any(
                not math.isclose(value, saved[key], rel_tol=1e-7, abs_tol=1e-10)
                for key, value in results.items()
                if value is not None
            ):
                raise ValueError(f"Recomputed {period} metrics disagree with report")
            if period == "threshold":
                best = optimise(batch.y, p, costs)
                if (
                    best is None
                    or policy.threshold is None
                    or not math.isclose(best, policy.threshold, rel_tol=1e-7)
                ):
                    raise ValueError("Validation cutoff is not reproducible")
                baseline = distribution(batch.x, p, policy.threshold)
            else:
                scores = db.execute(
                    "SELECT probability FROM scored ORDER BY source_row_id"
                ).fetchnumpy()
                if not np.allclose(p, scores["probability"], rtol=1e-7, atol=1e-10):
                    raise ValueError("Recomputed probabilities disagree with saved predictions")
            precision, recall, _ = precision_recall_curve(batch.y, p, drop_intermediate=True)
            np.savetxt(
                output / f"{period}-pr.csv",
                np.column_stack((recall, precision)),
                delimiter=",",
                header="recall,precision",
                comments="",
            )
    write_json(output / "baseline.json", baseline)
    write_json(
        output / "confusion.json",
        {
            period: {key: report[period]["policy"][key] for key in ("tn", "fp", "fn", "tp")}
            for period in ("threshold_period", "test")
        },
    )
    return model, report, baseline


def provenance(report: dict[str, Any], commit: str, dirty: bool, trained: bool) -> dict[str, Any]:
    if not re.fullmatch("[a-f0-9]{40}", commit):
        raise ValueError("Expected the full Git revision for this job")
    # The working tree may contain local edits. Fingerprint the installed code as well.
    package = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for path in sorted(package.rglob("*.py")):
        digest.update(f"{path.relative_to(package)} {checksum(path)}\n".encode())
    return {
        "git_commit": commit,
        "package_sha256": digest.hexdigest(),
        "working_tree_dirty": dirty,
        "job": "train" if trained else "revalidate",
        "source_sha256": report["snapshot"]["source_sha256"],
        "feature_sha256": report["snapshot"]["parquet_sha256"],
        "schema": report["snapshot"]["version"],
        "costs": report["settings"]["costs"],
        "seed": report["seed"],
        "splits": PERIODS,
    }


def artifacts(run: Path, extra: Path, model: Model) -> dict[str, Path]:
    files = {f"model/{name}": run / name for name in ("policy.json", model.metadata["model"])}
    files.update({name: run / name for name in ("report.json", "model-card.md", "profile.json")})
    files.update({item.name: item for item in extra.iterdir() if item.is_file()})
    files["features_v1.sql"] = Path("migrations/sql/0003/features_v1.sql")
    files["online_features.sql"] = Path("migrations/sql/0004/online_features.sql")
    files["uv.lock"] = Path("uv.lock")
    return files


def load_release(folder: Path, version: str, hashes: dict[str, str]) -> Model:
    """Compare to the database pin before opening the native estimator."""
    if not re.fullmatch("wp4-[0-9a-f]{16}", version):
        raise ValueError("Invalid model version")
    if checksum(folder / "policy.json") != hashes["model/policy.json"]:
        raise ValueError("Registry policy digest mismatch")
    meta = json.loads((folder / "policy.json").read_text())
    name = meta["model"]
    if name not in {"model.txt", "model.ubj"} or checksum(folder / name) != hashes[f"model/{name}"]:
        raise ValueError("Registry model digest mismatch")
    return Model.load(folder, version)
