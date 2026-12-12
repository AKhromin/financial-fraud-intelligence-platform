"""Monitor a single replay policy as of a simulated hour, including partial label coverage."""

import math
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from sqlalchemy import Connection, text

from fraud_platform.ml.features import ALL
from fraud_platform.ml.metrics import Costs, evaluate, reliability
from fraud_platform.monitoring.drift import compare, distribution


@dataclass(frozen=True)
class Limits:
    max_drift: float = 0.1
    max_alert_change: float = 0.02
    min_recall: float = 0.9
    max_brier: float = 0.01
    max_error_rate: float = 0.01
    max_request_ms: float = 250.0
    max_database_ms: float = 50.0
    min_throughput: float = 0.0

    def __post_init__(self) -> None:
        if (
            any(not math.isfinite(v) or v < 0 for v in asdict(self).values())
            or max(
                self.max_drift,
                self.max_alert_change,
                self.min_recall,
                self.max_brier,
                self.max_error_rate,
            )
            > 1
        ):
            raise ValueError("Expected finite non-negative limits and rates in [0, 1]")


def warnings(
    drift: dict[str, float],
    change: float,
    performance: dict[str, Any] | None,
    operations: dict[str, Any] | None,
    limits: Limits,
) -> list[str]:
    flags = [f"drift.{key}" for key, value in drift.items() if value > limits.max_drift]
    if abs(change) > limits.max_alert_change:
        flags.append("alert_rate")
    if performance:
        if performance["recall"] is not None and performance["recall"] < limits.min_recall:
            flags.append("recall")
        if performance["brier"] > limits.max_brier:
            flags.append("brier")
    if operations is None:
        flags.append("operations_unavailable")
    elif operations["requests"]:
        if operations["error_rate"] > limits.max_error_rate:
            flags.append("error_rate")
        if operations["request_ms"]["p95"] > limits.max_request_ms:
            flags.append("request_latency")
        if operations["database_ms"] and operations["database_ms"]["p95"] > limits.max_database_ms:
            flags.append("database_latency")
        rate = operations["requests_per_second"]
        if rate is not None and rate < limits.min_throughput:
            flags.append("throughput")
    return flags


DEFAULT_LIMITS = Limits()


def report(
    db: Connection,
    version: str,
    start: int,
    end: int,
    as_of: int,
    delay: int,
    operations: dict[str, Any] | None,
    limits: Limits = DEFAULT_LIMITS,
) -> dict[str, Any]:
    if not 1 <= start <= end <= 743 or as_of < end or delay < 1:
        raise ValueError("Expected valid replay steps, as-of >= end and a positive label delay")
    candidate = (
        db.execute(
            text("""
        SELECT c.run_id, c.registry_version, c.provenance, c.baseline, m.policy
        FROM ml.candidates c JOIN ml.model_versions m USING (model_version)
        WHERE c.model_version = :version
    """),
            {"version": version},
        )
        .mappings()
        .one_or_none()
    )
    if not candidate:
        raise ValueError("Register this model before monitoring it")
    cutoff = as_of - delay
    # Only join a label through the original WP2 key once its simulation hour has matured.
    # The scoring transaction ID is a different identity from the imported transaction ID.
    rows = db.execute(
        text("""
        SELECT s.step, s.transaction_type, s.amount,
               (p.features ->> 'outgoing_count_24h')::bigint AS sent,
               (p.features ->> 'recipient_incoming_count_24h')::bigint AS received,
               p.fraud_probability, a.alert_id IS NOT NULL AS alerted,
               p.inference_latency_ms, l.is_fraud
        FROM ml.predictions p JOIN core.scoring_transactions s USING (transaction_id)
        LEFT JOIN fraud.alerts a USING (prediction_id)
        LEFT JOIN core.transactions t ON s.step <= :cutoff
            AND t.source_row_id = s.source_row_id AND t.step = s.step
        LEFT JOIN ml.transaction_labels l ON l.transaction_id = t.transaction_id
        WHERE p.scoring_context = 'replay' AND p.model_version = :version
            AND s.step BETWEEN :start AND :end
        ORDER BY s.step, s.source_row_id
    """),
        {"version": version, "start": start, "end": end, "cutoff": cutoff},
    ).all()
    if not rows:
        raise ValueError("No replay predictions for this version and window")
    x = np.zeros((len(rows), len(ALL)), dtype=np.float32)
    p = np.empty(len(rows))
    threshold = candidate["policy"]["threshold"]
    for i, (step, kind, amount, sent, received, probability, alerted, _, label) in enumerate(rows):
        if (step <= cutoff) != (label is not None) or alerted != (probability >= threshold):
            raise ValueError("Inconsistent label availability or alert evidence")
        x[i, ALL.index(f"type_{kind}")] = 1
        x[i, ALL.index("amount")] = amount
        x[i, ALL.index("outgoing_count_24h")] = sent
        x[i, ALL.index("recipient_incoming_count_24h")] = received
        p[i] = probability
    observed = distribution(x, p, threshold)
    reference = candidate["baseline"]
    drift = compare(reference, observed)
    change = observed["alert_rate"] - reference["alert_rate"]
    labels = np.array([row[-1] for row in rows if row[-1] is not None], dtype=np.int8)
    performance = None
    if len(labels):
        # Ordered by step and checked above, so the mature cohort is an exact prefix.
        scores = p[: len(labels)]
        costs = Costs(**candidate["provenance"]["costs"])
        performance = evaluate(labels, scores, threshold, costs, 100)
        performance["reliability"] = reliability(labels, scores)
    return {
        "model_version": version,
        "run_id": candidate["run_id"],
        "registry_version": candidate["registry_version"],
        "window": {"start": start, "end": end, "as_of": as_of, "delay": delay},
        "label_cutoff": cutoff,
        "labelled": len(labels),
        "pending": len(rows) - len(labels),
        "reference": reference,
        "observed": observed,
        "total_variation": drift,
        "alert_rate_change": change,
        "performance": performance,
        "model_ms": dict(
            zip(
                ("median", "p95"),
                np.percentile([row[7] for row in rows], [50, 95]).tolist(),
                strict=True,
            )
        ),
        "operations": operations,
        "limits": asdict(limits),
        "warnings": warnings(drift, change, performance, operations, limits),
    }
