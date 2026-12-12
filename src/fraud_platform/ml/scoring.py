"""Local, unapproved research candidates and additive TreeSHAP explanations."""

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from fraud_platform.ingestion.validation import checksum
from fraud_platform.ml.features import GROUPS, Matrix, Scores
from fraud_platform.ml.models import CANDIDATES, Calibration, Candidate, Tree


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def version_of(metadata: dict[str, Any]) -> str:
    body = json.dumps(metadata, sort_keys=True, allow_nan=False).encode()
    return f"wp4-{hashlib.sha256(body).hexdigest()[:16]}"


@dataclass(frozen=True)
class Policy:
    tree: Tree
    calibration: Calibration
    threshold: float | None

    def __post_init__(self) -> None:
        if self.threshold is not None and not 0 <= self.threshold <= 1:
            raise ValueError("Invalid decision threshold")
        if not all(math.isfinite(v) for v in asdict(self.calibration).values()):
            raise ValueError("Invalid calibration")

    def predict(self, x: Matrix) -> Scores:
        return self.calibration.apply(self.tree.predict(x))

    def save(self, folder: Path) -> str:
        path = self.tree.save(folder)
        metadata = {
            "candidate": asdict(self.tree.candidate),
            "schema": "v1",
            "columns": GROUPS[self.tree.candidate.group],
            "model": path.name,
            "sha256": checksum(path),
            "calibration": asdict(self.calibration),
            "threshold": self.threshold,
        }
        version = version_of(metadata)
        write_json(folder / "policy.json", {"version": version, **metadata})
        return version

    @classmethod
    def load(cls, folder: Path, threads: int) -> "Policy":
        """Detect accidental corruption. Only open trusted, locally generated models."""
        return cls.load_with_metadata(folder, threads)[0]

    @classmethod
    def load_with_metadata(cls, folder: Path, threads: int) -> tuple["Policy", dict[str, Any]]:
        """Return the exact metadata verified for the loaded booster."""
        metadata = json.loads((folder / "policy.json").read_text(encoding="utf-8"))
        version = metadata.pop("version")
        candidate = Candidate(**metadata["candidate"])
        filename = "model.txt" if candidate.family == "lightgbm" else "model.ubj"
        if (
            version != version_of(metadata)
            or candidate not in CANDIDATES
            or metadata["schema"] != "v1"
            or metadata["columns"] != list(GROUPS[candidate.group])
            or metadata["model"] != filename
            or metadata["sha256"] != checksum(folder / filename)
        ):
            raise ValueError("Model integrity or feature contract mismatch")
        policy = cls(
            Tree.load(candidate, folder / filename, threads),
            Calibration(**metadata["calibration"]),
            metadata["threshold"],
        )
        return policy, {"version": version, **metadata}


def explain(tree: Tree, x: Matrix) -> list[dict[str, Any]]:
    """Contributions are additive on the raw margin, before Platt scaling."""
    margins = tree.predict(x)
    shap = tree.predict(x, explain=True)
    if not np.allclose(shap.sum(axis=1), margins, atol=1e-4, rtol=1e-5):
        raise ValueError("TreeSHAP contributions do not reconstruct the raw margin")
    names = GROUPS[tree.candidate.group]
    records = []
    for values, margin, contributions in zip(x, margins, shap, strict=True):
        terms = [
            {
                "feature": names[i],
                "value": None if np.isnan(values[i]) else float(values[i]),
                "contribution": float(contributions[i]),
            }
            for i in np.argsort(-np.abs(contributions[:-1]), kind="stable")
        ]
        records.append(dict(raw_margin=float(margin), base=float(contributions[-1]), terms=terms))
    return records
