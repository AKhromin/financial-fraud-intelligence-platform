"""Keep the approval ledger independent of mutable MLflow tags and aliases."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sqlalchemy import Connection, text

from fraud_platform.api.scoring import Model
from fraud_platform.lifecycle.tracking import Tracker
from fraud_platform.lifecycle.validation import load_release, quality

RELEASES = Path("artifacts/wp6/releases")


def register(
    db: Connection,
    tracker: Tracker,
    info: dict[str, Any],
    model: Model,
    provenance: dict[str, Any],
    hashes: dict[str, str],
    baseline: dict[str, Any],
) -> int:
    """One canonical registry entry per WP4 content ID, even after identical retraining."""
    db.execute(text("SELECT pg_advisory_xact_lock(66001)"))
    params = {"version": model.version, "policy": json.dumps(model.metadata)}
    db.execute(
        text("""
        INSERT INTO ml.model_versions (model_version, policy)
        VALUES (:version, CAST(:policy AS jsonb)) ON CONFLICT DO NOTHING
    """),
        params,
    )
    if (
        db.execute(
            text("""
        SELECT policy FROM ml.model_versions WHERE model_version = :version
    """),
            params,
        ).scalar_one()
        != model.metadata
    ):
        raise ValueError("Policy conflicts with an existing prediction")
    existing = (
        db.execute(
            text("""
        SELECT registry_version, provenance FROM ml.candidates WHERE model_version = :version
    """),
            params,
        )
        .mappings()
        .one_or_none()
    )
    if existing:
        for field in ("source_sha256", "feature_sha256", "schema", "costs"):
            if existing["provenance"][field] != provenance[field]:
                raise ValueError("Policy already registered with different data or costs")
        return int(existing["registry_version"])
    number = tracker.register(info, model.version)
    db.execute(
        text("""
        INSERT INTO ml.candidates
            (model_version, run_id, registry_version, provenance, hashes, baseline)
        VALUES (:version, :run, :number, CAST(:provenance AS jsonb),
                CAST(:hashes AS jsonb), CAST(:baseline AS jsonb))
    """),
        {
            **params,
            "run": info["run_id"],
            "number": number,
            "provenance": json.dumps(provenance),
            "hashes": json.dumps(hashes),
            "baseline": json.dumps(baseline),
        },
    )
    return number


def release(
    db: Connection,
    tracker: Tracker,
    action: str,
    version: str | None,
    actor: str,
    root: Path = RELEASES,
) -> str:
    if not actor.strip() or len(actor) > 80 or action not in {"approve", "promote", "rollback"}:
        raise ValueError("A valid release action and a named reviewer are required")
    db.execute(text("SELECT pg_advisory_xact_lock(66001)"))
    history = list(
        db.execute(
            text("""
        SELECT model_version FROM audit.model_actions
        WHERE action IN ('promote', 'rollback') ORDER BY action_id DESC LIMIT 2
    """)
        ).scalars()
    )
    if action == "rollback":
        if version or len(history) != 2:
            raise ValueError("Rollback requires a previous deployment and no target override")
        version = history[1]
    if action != "approve" and history and history[0] == version:
        raise ValueError("Already deployed")
    row = (
        db.execute(
            text("""
        SELECT c.*, EXISTS (
            SELECT FROM audit.model_actions a
            WHERE a.model_version = c.model_version AND a.action = 'approve'
        ) AS approved
        FROM ml.candidates c WHERE c.model_version = :version
    """),
            {"version": version},
        )
        .mappings()
        .one_or_none()
    )
    if not row or not version:
        raise ValueError("Expected a registered version")
    if action == "approve" and row["approved"]:
        raise ValueError("Already approved")
    if action != "approve" and not row["approved"]:
        raise ValueError("Explicit approval required before deployment")

    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "model"
        stage.mkdir()
        report = tracker.fetch(row["run_id"], row["registry_version"], row["hashes"], stage)
        model = load_release(stage, version, row["hashes"])
        quality(model, report)
        if action != "approve":
            target = root / version
            if target.exists():
                load_release(target, version, row["hashes"])
            else:
                # The non-root API has a different UID and a read-only mount.
                stage.chmod(0o755)
                for file in stage.iterdir():
                    file.chmod(0o644)
                stage.rename(target)
    db.execute(
        text("""
        INSERT INTO audit.model_actions (action, model_version, actor)
        VALUES (:action, :version, :actor)
    """),
        {"action": action, "version": version, "actor": actor.strip()},
    )
    return version
