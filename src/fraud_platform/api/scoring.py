"""One-row WP4 inference and independent, versioned rule evidence."""

import math
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Any

import numpy as np

from fraud_platform.analytics.snapshot import FEATURES
from fraud_platform.api.schemas import Level
from fraud_platform.ingestion.validation import TYPES
from fraud_platform.ml.features import GROUPS, Matrix
from fraud_platform.ml.scoring import Policy, explain

DEFAULT_VERSION = "wp4-911786e1f4bda9dd"


class ModelError(Exception):
    """No trustworthy prediction can be returned."""


@dataclass(frozen=True)
class Decision:
    probability: float
    level: Level
    latency_ms: float
    explanation: dict[str, Any] | None


def encode(features: dict[str, Any], group: str) -> Matrix:
    """Mirror the v1 DuckDB projection, including missing numeric fields."""
    if features.keys() != FEATURES.keys() or features["transaction_type"] not in TYPES:
        raise ValueError("Unexpected online feature schema")
    if features["destination_account_type"] not in {"CUSTOMER", "MERCHANT", "UNKNOWN"}:
        raise ValueError("Unexpected account category")
    encoded = {
        **features,
        **{f"type_{kind}": features["transaction_type"] == kind for kind in TYPES},
        "merchant": features["destination_account_type"] == "MERCHANT",
    }
    return np.array([[encoded[name] for name in GROUPS[group]]], dtype=np.float32)


@dataclass(frozen=True)
class Model:
    policy: Policy
    metadata: dict[str, Any]
    # Do not allow concurrent FastAPI worker threads inside the same native booster.
    lock: Lock = field(default_factory=Lock)

    @property
    def version(self) -> str:
        return str(self.metadata["version"])

    @classmethod
    def load(cls, folder: Path, expected: str) -> "Model":
        policy, metadata = Policy.load_with_metadata(folder, threads=1)
        if metadata["version"] != expected:
            raise ValueError("The model does not match the pinned version")
        model = cls(policy, metadata)
        # Check native input dimensionality before advertising readiness.
        model.policy.predict(np.zeros((1, len(metadata["columns"])), dtype=np.float32))
        return model

    def decide(self, features: dict[str, Any]) -> Decision:
        try:
            x = encode(features, self.policy.tree.candidate.group)
            with self.lock:
                start = perf_counter()
                probability = float(self.policy.predict(x)[0])
                latency_ms = (perf_counter() - start) * 1000
                if not 0 <= probability <= 1:
                    raise ValueError("Invalid probability")
                threshold = self.policy.threshold
                if threshold is not None and probability >= threshold:
                    return Decision(
                        probability,
                        "CRITICAL" if probability >= 0.8 else "HIGH",
                        latency_ms,
                        explain(self.policy.tree, x)[0],
                    )
                return Decision(
                    probability, "MODERATE" if probability >= 0.2 else "LOW", latency_ms, None
                )
        except Exception as exc:
            raise ModelError("Feature encoding, prediction or explanation failed") from exc


@dataclass(frozen=True)
class Rule:
    rule_id: str
    version: int
    feature: str
    minimum: float
    enabled: bool

    def evidence(self, features: dict[str, Any]) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        value = features[self.feature]
        if value is None or float(value) < self.minimum:
            return None
        return {"feature": self.feature, "observed": value, "minimum": self.minimum}

    def __post_init__(self) -> None:
        if FEATURES.get(self.feature) in (None, "VARCHAR") or not math.isfinite(self.minimum):
            raise ValueError("Invalid rule configuration")
