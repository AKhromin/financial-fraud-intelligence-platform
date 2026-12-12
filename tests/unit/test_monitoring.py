from time import perf_counter

import numpy as np
import pytest

from fraud_platform.api.operations import Operations
from fraud_platform.ml.features import ALL
from fraud_platform.monitoring.drift import compare, distribution
from fraud_platform.monitoring.report import Limits, warnings


def test_fixed_bins_missing_values_and_alert_boundary() -> None:
    x = np.zeros((3, len(ALL)), dtype=np.float32)
    x[:, ALL.index("type_DEBIT")] = 1
    x[:, ALL.index("amount")] = [99, 100, np.nan]
    base = distribution(x, np.array([0.1, 0.5, 0.9]), 0.5)
    assert base["histograms"]["amount"] == [1, 1, 0, 0, 0, 0, 0, 1]
    assert base["alert_rate"] == 2 / 3
    assert not any(compare(base, base).values())
    changed = x.copy()
    changed[:, ALL.index("amount")] = 250_000
    changed[:, ALL.index("type_DEBIT")] = 0
    changed[:, ALL.index("type_PAYMENT")] = 1
    latest = distribution(changed, np.zeros(3), 0.5)
    distances = compare(base, latest)
    assert distances["amount"] == distances["transaction_type"] == 1.0
    assert distances["probability"] == 1.0
    assert distances["outgoing_count_24h"] == 0
    with pytest.raises(ValueError, match="histogram"):
        compare(base, {**latest, "rows": 4})
    with pytest.raises(ValueError, match="bins"):
        compare(base, {**latest, "edges": {}})


def test_configurable_alerts_and_absent_labels() -> None:
    ops = dict(
        requests=10,
        error_rate=0.1,
        requests_per_second=50,
        request_ms={"p95": 300},
        database_ms={"p95": 60},
    )
    flags = warnings(
        {"amount": 0.1, "probability": 0.2},
        -0.05,
        {"recall": 0.1, "brier": 0.4},
        ops,
        Limits(min_throughput=100),
    )
    assert set(flags) == {
        "drift.probability",
        "alert_rate",
        "recall",
        "brier",
        "error_rate",
        "request_latency",
        "database_latency",
        "throughput",
    }
    assert warnings({}, 0, None, None, Limits()) == ["operations_unavailable"]
    assert warnings({}, 0, {"recall": None, "brier": 0.0}, {"requests": 0}, Limits()) == []
    with pytest.raises(ValueError):
        Limits(max_drift=float("nan"))
    with pytest.raises(ValueError):
        Limits(min_recall=1.1)


def test_bounded_window_counts_client_and_server_errors() -> None:
    window = Operations(capacity=3)
    assert window.snapshot()["request_ms"] is None
    for status in (500, 200, 422, 503):
        window.record(perf_counter() - 0.1, status, 2.5 if status == 200 else None)
    recent = window.snapshot()
    assert recent["requests"] == 3
    assert recent["errors"] == 2 and recent["server_errors"] == 1
    assert recent["database_ms"] == {"median": 2.5, "p95": 2.5}
    assert recent["request_ms"]["p95"] >= 100
    assert 0 < recent["requests_per_second"] <= 30
