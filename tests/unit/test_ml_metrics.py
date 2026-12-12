import numpy as np
import pytest

from fraud_platform.ml.metrics import Costs, bootstrap, decisions, evaluate, optimise, reliability
from fraud_platform.ml.models import Calibration, sigmoid


def test_complete_ties_never_split_and_fewer_alerts_win() -> None:
    y = np.array([1, 0, 1, 0], dtype=np.int8)
    p = np.array([0.9, 0.9, 0.4, 0.1])
    assert optimise(y, p, Costs(1, 1)) == 0.4
    assert optimise(y[:2], p[:2], Costs(1, 1)) is None
    assert optimise(y, p, Costs(10, 1)) is None
    assert optimise(y, p, Costs(1, 10)) == 0.4
    report = evaluate(y, p, 0.4, Costs(1, 10), 1)
    assert report["precision_at_k"] == 0.5
    assert report["recall_at_k"] == 0.25
    assert report["average_precision"] == pytest.approx(0.5 * (0.5 + 2 / 3))
    assert report["f1"] == pytest.approx(0.8)
    assert report["cost"] == 1
    assert report["false_positive_rate"] == 0.5


def test_threshold_sweep_agrees_with_exhaustive_search() -> None:
    rng = np.random.default_rng(1)
    for _ in range(30):
        p = np.round(rng.random(50), 1)
        y = rng.integers(0, 2, 50, dtype=np.int8)
        costs = Costs(float(rng.integers(1, 10)), float(rng.integers(1, 10)))
        best = optimise(y, p, costs)
        candidates = [decisions(y, p, t, costs) for t in [None, *np.unique(p)]]
        assert best == min(candidates, key=lambda d: (d["cost"], d["alerts"]))["threshold"]


def test_single_class_tail_and_budget() -> None:
    y = np.ones(5, dtype=np.int8)
    report = evaluate(y, np.ones(5), None, Costs(), 100)
    assert report["k"] == 5 and report["precision_at_k"] == 1
    assert report["alerts"] == 0 and report["fn"] == 5
    assert report["roc_auc"] is report["average_precision"] is report["false_positive_rate"] is None


@pytest.mark.parametrize("bad", [np.nan, np.inf, 1.1, -0.1])
def test_invalid_scores_fail_closed(bad: float) -> None:
    with pytest.raises(ValueError, match="probability"):
        optimise(np.array([0, 1], dtype=np.int8), np.array([0, bad]), Costs())


def test_calibration_is_fitted_on_margins_and_bins_reconcile() -> None:
    margins = np.array([-10.0, -2.0, -1.0, 0.0, 2.0, 12.0])
    y = np.array([0, 0, 0, 1, 1, 1], dtype=np.int8)
    p = Calibration.fit(margins, y).apply(margins)
    assert np.all(np.diff(p) > 0)
    assert sigmoid(np.array([-1e6, 0.0, 1e6])).tolist() == [0.0, 0.5, 1.0]
    bins = reliability(y, p)
    assert sum(b["rows"] for b in bins) == len(y)
    assert sum(b["rows"] * b["observed"] for b in bins) == 3


def test_block_bootstrap_keeps_payments_together() -> None:
    y = np.array([0, 1, 0, 1, 0, 1], dtype=np.int8)
    p = np.tile([0.1, 0.9], 3)
    steps = np.array([1, 6, 7, 8, 13, 16])
    # Each six-hour block has one missed fraud. Independent row resampling
    # would vary the loss, whereas every block has the same loss per payment.
    first = bootstrap(y, p, steps, None, Costs(), repeats=30, seed=10)
    assert first == bootstrap(y, p, steps, None, Costs(), repeats=30, seed=10)
    assert first["blocks"] == 3 and first["valid"] == 30
    assert first["intervals_95"]["cost_per_payment"] == [250.0, 250.0]
