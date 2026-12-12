"""CPU-only baselines and fixed-budget boosting experiments."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import lightgbm as lgb
import numpy as np
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from fraud_platform.ml.features import (
    GROUPS,
    Batch,
    Labels,
    Matrix,
    Scores,
    logistic_inputs,
    rules,
)
from fraud_platform.ml.metrics import Costs, evaluate

SEED = 42
ROUNDS = 120
Family = Literal["lightgbm", "xgboost"]


@dataclass(frozen=True)
class Candidate:
    family: Family
    group: str = "full"
    strategy: str = "plain"

    @property
    def name(self) -> str:
        return f"{self.family}_{self.group}_{self.strategy}"


CANDIDATES = (
    Candidate("lightgbm"),
    Candidate("lightgbm", strategy="weighted"),
    Candidate("xgboost"),
    Candidate("xgboost", strategy="weighted"),
    Candidate("lightgbm", strategy="undersampled"),
    Candidate("lightgbm", "transaction"),
    Candidate("lightgbm", "behaviour"),
    Candidate("lightgbm", "no_balances"),
)


def sigmoid(margin: Scores) -> Scores:
    return np.asarray(np.exp(-np.logaddexp(0.0, -margin)), dtype=np.float64)


@dataclass(frozen=True)
class Calibration:
    slope: float
    intercept: float

    def apply(self, margin: Scores) -> Scores:
        return sigmoid(self.slope * margin + self.intercept)

    @classmethod
    def fit(cls, margin: Scores, labels: Labels) -> "Calibration":
        fit = LogisticRegression(C=1.0, max_iter=500, tol=1e-9).fit(margin[:, None], labels)
        return cls(float(fit.coef_[0, 0]), float(fit.intercept_[0]))


@dataclass
class Tree:
    candidate: Candidate
    model: lgb.Booster | xgb.Booster
    threads: int

    def predict(self, x: Matrix, *, explain: bool = False) -> Scores:
        """Input must already match the candidate's ordered, encoded columns."""
        if x.ndim != 2 or x.shape[1] != len(GROUPS[self.candidate.group]) or np.isinf(x).any():
            raise ValueError("Invalid model input")
        if isinstance(self.model, lgb.Booster):
            values = self.model.predict(
                x, raw_score=not explain, pred_contrib=explain, num_threads=self.threads
            )
        else:
            values = self.model.predict(
                xgb.DMatrix(x, nthread=self.threads),
                output_margin=not explain,
                pred_contribs=explain,
            )
        scores = np.asarray(values, dtype=np.float64)
        if not np.isfinite(scores).all():
            raise ValueError("Non-finite model output")
        return scores

    def save(self, folder: Path) -> Path:
        path = folder / ("model.txt" if self.candidate.family == "lightgbm" else "model.ubj")
        self.model.save_model(str(path))
        return path

    @classmethod
    def load(cls, candidate: Candidate, path: Path, threads: int) -> "Tree":
        model: lgb.Booster | xgb.Booster
        if candidate.family == "lightgbm":
            model = lgb.Booster(model_file=str(path))
        else:
            model = xgb.Booster(model_file=str(path), params={"nthread": threads})
        return cls(candidate, model, threads)


def fit_tree(
    train: Batch, candidate: Candidate, threads: int, rounds: int
) -> tuple[Tree, dict[str, Any]]:
    x, y = train.select(candidate.group), train.y
    positives = int(y.sum())
    weight = (len(y) - positives) / positives if candidate.strategy == "weighted" else 1.0
    if candidate.strategy == "undersampled":
        # Retain every fraud and a seeded 10% of negatives. Never resample validation.
        keep = (y == 1) | (np.random.default_rng(SEED).random(len(y)) < 0.1)
        x, y = x[keep], y[keep]
    params: dict[str, Any] = dict(
        learning_rate=0.1,
        max_depth=6,
        scale_pos_weight=weight,
        seed=SEED,
    )
    model: lgb.Booster | xgb.Booster
    if candidate.family == "lightgbm":
        params.update(
            objective="binary",
            num_leaves=31,
            min_data_in_leaf=40,
            num_threads=threads,
            verbosity=-1,
            deterministic=True,
            force_col_wise=True,
            boost_from_average=False,
        )
        model = lgb.train(
            params,
            lgb.Dataset(x, label=y, feature_name=list(GROUPS[candidate.group])),
            num_boost_round=rounds,
        )
    else:
        params.update(
            objective="binary:logistic",
            tree_method="hist",
            nthread=threads,
            base_score=0.5,
            device="cpu",
        )
        model = xgb.train(
            params, xgb.QuantileDMatrix(x, label=y, nthread=threads), num_boost_round=rounds
        )
    return Tree(candidate, model, threads), {
        "params": params,
        "rounds": rounds,
        "training_rows": len(y),
        "training_positives": positives,
    }


def compare(
    train: Batch, selection: Batch, costs: Costs, k: int, threads: int, rounds: int
) -> tuple[Tree, dict[str, Any]]:
    """The holdout, calibration and decision periods are outside this interface."""
    results = {
        "majority": evaluate(selection.y, np.zeros(len(selection.y)), 0.5, costs, k),
        "rules": evaluate(selection.y, rules(selection.x), 0.75, costs, k),
    }
    best: Tree | None = None
    for candidate in CANDIDATES:
        tree, training = fit_tree(train, candidate, threads, rounds)
        raw = tree.predict(selection.select(candidate.group))
        result = evaluate(selection.y, sigmoid(raw), 0.5, costs, k)
        results[candidate.name] = {**result, **training}
        print(f"{candidate.name}: selection AP {result['average_precision']:.6f}", flush=True)
        if (
            best is None
            or result["average_precision"] > results[best.candidate.name]["average_precision"]
        ):
            best = tree
    if best is None:
        raise ValueError("No boosting candidates")
    with threadpool_limits(limits=threads, user_api="blas"):
        # Share one float64 copy between both fits. Newton's method needs only
        # a small Hessian for the 43 transformed inputs.
        design = np.asarray(logistic_inputs(train.x), dtype=np.float64, order="C")
        validation = logistic_inputs(selection.x)
        for weight in (None, "balanced"):
            name = "logistic_plain" if weight is None else "logistic_weighted"
            fit = LogisticRegression(
                solver="newton-cholesky", class_weight=weight, tol=1e-7, max_iter=100
            ).fit(design, train.y)
            scores = fit.predict_proba(validation)[:, 1]
            results[name] = evaluate(selection.y, scores, 0.5, costs, k)
            print(f"{name}: selection AP {results[name]['average_precision']:.6f}", flush=True)
    return best, results


def shuffled_diagnostic(
    train: Batch, selection: Batch, costs: Costs, k: int, threads: int, rounds: int
) -> dict[str, Any]:
    """A deliberately non-prospective control on development hours only.

    Shuffle hour membership, never individual payments. This fit cannot enter
    selection or scoring and is discarded after measuring its own validation AP.
    """
    steps = np.concatenate((train.steps, selection.steps))
    hours = np.random.default_rng(SEED).choice(
        np.unique(steps), size=len(np.unique(selection.steps)), replace=False
    )
    mask = np.isin(steps, hours)
    x = np.concatenate((train.x, selection.x))
    y = np.concatenate((train.y, selection.y))
    ids = np.concatenate((train.ids, selection.ids))
    shuffled = Batch(x[~mask], y[~mask], steps[~mask], ids[~mask])
    tree, _ = fit_tree(shuffled, Candidate("lightgbm"), threads, rounds)
    scores = sigmoid(tree.predict(x[mask]))
    return {"held_out_hours": sorted(hours.tolist()), **evaluate(y[mask], scores, 0.5, costs, k)}
