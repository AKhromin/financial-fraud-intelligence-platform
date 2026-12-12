"""Freeze the learner, probability map and decision in three separate windows."""

import platform
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Any

import duckdb
import lightgbm
import numpy as np
import sklearn
import xgboost

from fraud_platform.ml.data import check_predictions, inspect_release
from fraud_platform.ml.features import Batch, Matrix, Scores, read_period
from fraud_platform.ml.metrics import Costs, bootstrap, decisions, evaluate, optimise, reliability
from fraud_platform.ml.models import (
    ROUNDS,
    SEED,
    Calibration,
    compare,
    shuffled_diagnostic,
    sigmoid,
)
from fraud_platform.ml.scoring import Policy, explain, write_json


@dataclass(frozen=True)
class Settings:
    costs: Costs = Costs()
    k: int = 100
    threads: int = 6
    repeats: int = 300
    rounds: int = ROUNDS

    def __post_init__(self) -> None:
        if min(self.k, self.threads, self.rounds) < 1 or self.repeats < 2:
            raise ValueError("K, threads and rounds must be positive. Use at least two replicates.")


def assess(
    batch: Batch, raw: Scores, calibrated: Scores, threshold: float | None, settings: Settings
) -> dict[str, Any]:
    costs = settings.costs
    # The same theoretical cutoff isolates the effect of recalibration. A monotone
    # transform alone cannot improve the best attainable ranking-based cutoff.
    theoretical = costs.fp / (costs.fp + costs.fn)
    return {
        "raw_at_cost_ratio": evaluate(batch.y, raw, theoretical, costs, settings.k),
        "calibrated_at_cost_ratio": evaluate(batch.y, calibrated, theoretical, costs, settings.k),
        "policy": evaluate(batch.y, calibrated, threshold, costs, settings.k),
        "no_alerts": decisions(batch.y, calibrated, None, costs),
        "raw_bins": reliability(batch.y, raw),
        "calibrated_bins": reliability(batch.y, calibrated),
    }


def latency(policy: Policy, x: Matrix) -> dict[str, float]:
    """Model and calibration on one encoded row at a time, after warmup."""
    policy.predict(x[:1])
    times = []
    for row in x[:100]:
        start = perf_counter_ns()
        policy.predict(row[None, :])
        times.append((perf_counter_ns() - start) / 1e6)
    return {
        "rows": len(times),
        "median_ms": float(np.median(times)),
        "p95_ms": float(np.percentile(times, 95)),
    }


def holdout(
    policy: Policy, version: str, batch: Batch, settings: Settings, folder: Path
) -> dict[str, Any]:
    x = batch.select(policy.tree.candidate.group)
    margin = policy.tree.predict(x)
    p = policy.calibration.apply(margin)
    threshold = policy.threshold
    alerts = p >= threshold if threshold is not None else np.zeros(len(p), dtype=bool)
    with duckdb.connect() as db:
        db.register(
            "scored",
            {"source_row_id": batch.ids, "step": batch.steps, "probability": p, "alert": alerts},
        )
        db.sql(
            "SELECT *, probability * 100 AS risk_score, ? AS model_version FROM scored",
            params=[version],
        ).write_parquet(str(folder / "predictions.parquet"), compression="zstd")
    result = assess(batch, sigmoid(margin), p, threshold, settings)
    result["single_row_latency"] = latency(policy, x)
    result["uncertainty"] = bootstrap(
        batch.y, p, batch.steps, threshold, settings.costs, repeats=settings.repeats, seed=SEED
    )
    result["daily"] = []
    for first in range(int(batch.steps.min()), int(batch.steps.max()) + 1, 24):
        mask = (batch.steps >= first) & (batch.steps < first + 24)
        current = evaluate(batch.y[mask], p[mask], threshold, settings.costs, settings.k)
        result["daily"].append({"first": first, "last": int(batch.steps[mask].max()), **current})

    # Examples chosen without consulting outcomes. Preserve every signed contribution.
    nearest = np.argsort(np.abs(p - threshold))[:3] if threshold is not None else np.empty(0, int)
    picks = np.unique(np.r_[np.argsort(-p, kind="stable")[:3], nearest]).astype(int)
    examples = explain(policy.tree, x[picks])
    for i, record in zip(picks, examples, strict=True):
        record.update(
            version=version,
            source_row_id=int(batch.ids[i]),
            step=int(batch.steps[i]),
            probability=float(p[i]),
            risk_score=100 * float(p[i]),
            alert=bool(alerts[i]),
        )
    write_json(folder / "explanations.json", examples)
    return result


def experiment(read: Callable[[str], Batch], folder: Path, settings: Settings) -> dict[str, Any]:
    train, selection = read("train"), read("selection")
    cfg = (settings.costs, settings.k, settings.threads, settings.rounds)
    tree, comparison = compare(train, selection, *cfg)
    print(f"Selected {tree.candidate.name} by average precision", flush=True)
    diagnostic = shuffled_diagnostic(train, selection, *cfg)
    del train, selection

    group = tree.candidate.group
    calibration = read("calibration")
    mapping = Calibration.fit(tree.predict(calibration.select(group)), calibration.y)
    validation = read("threshold")
    margins = tree.predict(validation.select(group))
    probabilities = mapping.apply(margins)
    cutoff = optimise(validation.y, probabilities, settings.costs)
    validation_report = assess(validation, sigmoid(margins), probabilities, cutoff, settings)

    version = Policy(tree, mapping, cutoff).save(folder)
    policy = Policy.load(folder, settings.threads)
    if not np.allclose(
        policy.predict(validation.select(group)), probabilities, atol=1e-10, rtol=1e-9
    ):
        raise ValueError("Reloaded scores differ from validation")
    print(f"Frozen {version} at threshold {cutoff}. Evaluating the holdout.", flush=True)
    return {
        "version": version,
        "selected": tree.candidate.name,
        "settings": asdict(settings),
        "seed": SEED,
        "selection": comparison,
        "shuffled_development": diagnostic,
        "calibration": asdict(mapping),
        "threshold_period": validation_report,
        "test": holdout(policy, version, read("test"), settings, folder),
    }


def model_card(report: dict[str, Any]) -> str:
    test = report["test"]["policy"]
    costs = report["settings"]["costs"]
    row = (
        f"| {test['average_precision']:.6f} | {test['precision']:.4%} | {test['recall']:.4%} "
        f"| {test['brier']:.7f} | {test['fp']} | {test['fn']} |"
    )
    return f"""# {report["version"]} · PaySim research candidate

For retrospective experiments on synthetic transactions only. This candidate has no
deployment approval. Never use it to block payments or make decisions about people.

## Training and evaluation

The WP3 v1 features use completed-hour history. Steps 1–456 train the estimators.
Steps 457–504 select the highest average precision among eight boosted candidates.
Steps 505–552 fit a sigmoid on raw margins. Steps 553–600 choose the minimum-cost
cutoff with hypothetical costs of £{costs["fp"]:g} per false alert and £{costs["fn"]:g}
per missed positive. A null threshold sends no alerts.

The selected estimator is `{report["selected"]}`. The cutoff is `{test["threshold"]}`.
Steps 601–743 contain {test["rows"]:,} payments and {test["positives"]:,} positives.

| Average precision | Precision | Recall | Brier score | False alerts | Misses |
| ---: | ---: | ---: | ---: | ---: | ---: |
{row}

See `report.json` for the input digests, baselines, ablations, calibration, costs,
block intervals and daily results. The model and `policy.json` must stay together.

## Limitations

PaySim has artificial balance patterns, few repeat senders, hourly resolution and
limited fraud mechanisms. It lacks reliable identity, device, location and IP data.
The final 23 hours contain only positives. Prevalence shifts can invalidate both
calibration and cost assumptions. TreeSHAP values describe the uncalibrated margin.
They cannot establish causes, identity or guilt.
"""


def run(source: Path, snapshot: Path, output: Path, settings: Settings) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp, duckdb.connect() as db:
        folder = Path(temp)
        info = inspect_release(db, source, snapshot)
        write_json(folder / "profile.json", info)
        report = experiment(lambda name: read_period(db, name), folder, settings)
        check_predictions(db, folder, report["version"], report["test"]["policy"])
        report.update(
            snapshot=info["snapshot"],
            splits=info["splits"],
            environment=dict(
                python=platform.python_version(),
                platform=platform.platform(),
                duckdb=duckdb.__version__,
                numpy=np.__version__,
                sklearn=sklearn.__version__,
                lightgbm=lightgbm.__version__,
                xgboost=xgboost.__version__,
            ),
        )
        write_json(folder / "report.json", report)
        (folder / "model-card.md").write_text(model_card(report), encoding="utf-8")
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        target = output / f"{timestamp}-{report['version']}"
        folder.rename(target)
    return target
