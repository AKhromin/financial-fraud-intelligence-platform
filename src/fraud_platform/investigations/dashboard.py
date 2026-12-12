"""Aggregate predictions and surface only WP6 monitoring for the active experiment."""

import json
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text


def overview(db: Connection) -> dict[str, Any]:
    # Keep payloads bounded even if several policies and replay windows are present.
    row = (
        db.execute(
            text("""
        WITH scores AS (
            SELECT s.step, s.transaction_type, p.risk_level, a.alert_id, a.status
            FROM ml.predictions p
            JOIN core.scoring_transactions s USING (transaction_id)
            LEFT JOIN fraud.alerts a USING (prediction_id)
        )
        SELECT count(*) FILTER (WHERE status = 'IN_REVIEW') AS reviewing,
            count(*) FILTER (WHERE status = 'OPEN' AND risk_level = 'CRITICAL') AS critical_open,
            (SELECT count(*) FROM fraud.investigation_cases
             WHERE status <> 'CLOSED') AS active_cases,
            (SELECT jsonb_object_agg(risk_level, n) FROM (
                SELECT risk_level, count(*) AS n FROM scores GROUP BY risk_level
            ) levels) AS risk,
            ARRAY(SELECT to_jsonb(t) FROM (
                SELECT transaction_type AS label, count(*) AS predictions, count(alert_id) AS alerts
                FROM scores GROUP BY transaction_type ORDER BY predictions DESC, label
            ) t) AS types,
            ARRAY(SELECT to_jsonb(t) FROM (
                SELECT step AS label, count(*) AS predictions, count(alert_id) AS alerts
                FROM scores GROUP BY step ORDER BY step DESC LIMIT 24
            ) t ORDER BY t.label) AS steps
        FROM scores
    """)
        )
        .mappings()
        .one()
    )
    return {**row, "risk": row["risk"] or {}}


def monitoring(
    version: str,
    lineage: dict[str, Any] | None,
    folder: Path = Path("artifacts/wp6/monitoring"),
) -> dict[str, Any] | None:
    """Read the latest simulated clock from the read-only aggregate report mount."""
    if lineage is None:
        return None
    reports = []
    for path in folder.glob(f"{version}-*-asof-*-delay-*.json"):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            if (
                report["model_version"] != version
                or report["run_id"] != lineage["run_id"]
                or report["registry_version"] != lineage["registry_version"]
            ):
                continue
            summary = {
                key: report[key]
                for key in (
                    "window",
                    "labelled",
                    "pending",
                    "total_variation",
                    "performance",
                    "warnings",
                )
            }
            reports.append((int(report["window"]["as_of"]), path.stat().st_mtime_ns, summary))
        except (OSError, KeyError, TypeError, ValueError):
            continue
    return max(reports, key=lambda r: r[:2])[2] if reports else None
