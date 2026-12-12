"""Ranking, decision cost and uncertainty for temporally grouped payments."""

from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score

from fraud_platform.ml.features import Integers, Labels, Scores


@dataclass(frozen=True)
class Costs:
    fp: float = 10.0
    fn: float = 500.0

    def __post_init__(self) -> None:
        if not (0 < self.fp < np.inf and 0 < self.fn < np.inf):
            raise ValueError("Costs must be positive and finite")


def validate(y: Labels, p: Scores) -> None:
    if p.ndim != 1 or p.shape != y.shape or not len(y) or not np.isin(y, [0, 1]).all():
        raise ValueError("Expected aligned binary labels and scores")
    if not ((p >= 0) & (p <= 1)).all():
        raise ValueError("Invalid probability")


def optimise(y: Labels, p: Scores, costs: Costs) -> float | None:
    """Minimise validation cost over distinct >= cutoffs, including no alerts."""
    validate(y, p)
    order = np.argsort(-p, kind="stable")
    ranked = p[order]
    # Only evaluate complete tie groups. The first minimum sends fewer alerts.
    ends = np.flatnonzero(np.r_[ranked[:-1] != ranked[1:], True])
    tp = np.cumsum(y[order])[ends]
    losses = costs.fp * (ends + 1 - tp) + costs.fn * (tp[-1] - tp)
    best = int(losses.argmin())
    if costs.fn * tp[-1] <= losses[best]:
        return None
    return float(ranked[ends[best]])


def decisions(y: Labels, p: Scores, threshold: float | None, costs: Costs) -> dict[str, Any]:
    validate(y, p)
    flagged = p >= threshold if threshold is not None else np.zeros(len(y), dtype=bool)
    alerts = int(flagged.sum())
    tp = int(y[flagged].sum())
    fp = alerts - tp
    fn = int(y.sum()) - tp
    tn = len(y) - tp - fp - fn
    cost = fp * costs.fp + fn * costs.fn
    return {
        "threshold": threshold,
        "alerts": alerts,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": tp / alerts if alerts else 0.0,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (alerts + tp + fn) if alerts + tp + fn else 0.0,
        "false_positive_rate": fp / (fp + tn) if fp + tn else None,
        "cost": cost,
        "cost_per_payment": cost / len(y),
    }


def evaluate(y: Labels, p: Scores, threshold: float | None, costs: Costs, k: int) -> dict[str, Any]:
    result = decisions(y, p, threshold, costs)
    if k < 1:
        raise ValueError("K must be positive")
    k = min(k, len(y))
    positives = int(y.sum())
    # A tied score at the budget boundary has no intrinsic order. Use expected
    # hits under uniform tie-breaking, avoiding an advantage from CSV ordering.
    cutoff = np.partition(p, -k)[-k]
    higher = p > cutoff
    hits = float(y[higher].sum() + (k - higher.sum()) * y[p == cutoff].mean())
    both = 0 < positives < len(y)
    return {
        **result,
        "rows": len(y),
        "positives": positives,
        "rate": positives / len(y),
        "average_precision": float(average_precision_score(y, p)) if both else None,
        "roc_auc": float(roc_auc_score(y, p)) if both else None,
        "k": k,
        "precision_at_k": hits / k,
        "recall_at_k": hits / positives if positives else None,
        "brier": float(np.mean((p - y) ** 2)),
        "log_loss": float(log_loss(y, p, labels=[0, 1])),
    }


def reliability(y: Labels, p: Scores) -> list[dict[str, Any]]:
    validate(y, p)
    bins = np.searchsorted([0.001, 0.005, 0.01, 0.02, 0.05, 0.1, 0.25, 0.5, 0.9], p, side="right")
    return [
        dict(
            bin=int(i),
            rows=int((bins == i).sum()),
            predicted=float(p[bins == i].mean()),
            observed=float(y[bins == i].mean()),
        )
        for i in np.unique(bins)
    ]


def bootstrap(
    y: Labels,
    p: Scores,
    steps: Integers,
    threshold: float | None,
    costs: Costs,
    *,
    repeats: int,
    seed: int,
    hours: int = 6,
) -> dict[str, Any]:
    """Resample entire non-overlapping blocks. The fitted policy stays fixed."""
    validate(y, p)
    if steps.shape != y.shape or repeats < 2 or hours < 1:
        raise ValueError("Invalid block bootstrap inputs")
    block = (steps - steps.min()) // hours
    groups = [np.flatnonzero(block == i) for i in np.unique(block)]
    if len(groups) < 2:
        raise ValueError("Need multiple time blocks")
    rng = np.random.default_rng(seed)
    samples: list[list[float]] = []
    for _ in range(repeats):
        rows = np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))])
        labels, scores = y[rows], p[rows]
        if 0 < labels.sum() < len(rows):
            report = decisions(labels, scores, threshold, costs)
            samples.append(
                [
                    average_precision_score(labels, scores),
                    report["precision"],
                    report["recall"],
                    report["cost_per_payment"],
                ]
            )
    if not samples:
        raise ValueError("No bootstrap replicate had both classes")
    limits = np.quantile(samples, [0.025, 0.975], axis=0).T
    names = ("average_precision", "precision", "recall", "cost_per_payment")
    return {
        "hours": hours,
        "blocks": len(groups),
        "requested": repeats,
        "valid": len(samples),
        "intervals_95": dict(zip(names, limits.tolist(), strict=True)),
    }
