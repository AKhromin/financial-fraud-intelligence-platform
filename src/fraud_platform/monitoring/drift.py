"""Fixed bins shared between pre-test reference data and online feature snapshots."""

from typing import Any

import numpy as np

from fraud_platform.ingestion.validation import TYPES
from fraud_platform.ml.features import ALL, Matrix, Scores

EDGES: dict[str, list[float]] = {
    "amount": [100, 1_000, 10_000, 100_000, 500_000, 1_000_000],
    "outgoing_count_24h": [1, 2, 5, 10],
    "recipient_incoming_count_24h": [1, 2, 5, 10, 50],
    "probability": [0.001, 0.01, 0.05, 0.2, 0.5, 0.8, 0.99],
}


def distribution(x: Matrix, p: Scores, threshold: float) -> dict[str, Any]:
    if not len(p) or x.shape != (len(p), len(ALL)) or not ((p >= 0) & (p <= 1)).all():
        raise ValueError("Missing or invalid observation window")
    histograms = {}
    for name, edges in EDGES.items():
        values = p if name == "probability" else x[:, ALL.index(name)]
        bins = np.searchsorted(edges, values, side="right")
        bins[np.isnan(values)] = len(edges) + 1  # Missing is distinct from zero.
        histograms[name] = np.bincount(bins, minlength=len(edges) + 2).tolist()
    histograms["transaction_type"] = [
        int(x[:, ALL.index(f"type_{kind}")].sum()) for kind in sorted(TYPES)
    ]
    return {
        "rows": len(p),
        "alert_rate": float((p >= threshold).mean()),
        "histograms": histograms,
        "edges": EDGES,
        "types": sorted(TYPES),
    }


def compare(reference: dict[str, Any], observed: dict[str, Any]) -> dict[str, float]:
    """Total variation is half the L1 distance between two probability vectors."""
    if reference["edges"] != observed["edges"] or reference["types"] != observed["types"]:
        raise ValueError("Incompatible drift bins")
    distances = {}
    for name, counts in observed["histograms"].items():
        left = np.asarray(reference["histograms"][name])
        right = np.asarray(counts)
        if (
            left.shape != right.shape
            or left.sum() != reference["rows"]
            or right.sum() != observed["rows"]
        ):
            raise ValueError("Incomplete histogram")
        distances[name] = float(np.abs(left / left.sum() - right / right.sum()).sum() / 2)
    return distances
