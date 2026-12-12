"""Independent step-601 acceptance check, outside the API and replay containers."""

import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np

from fraud_platform.api.scoring import Model, encode
from fraud_platform.database import connect
from fraud_platform.ml.data import DEFAULT_FOLDER, RELEASE
from fraud_platform.replay.prepare import OUTPUT, pinned_version, selected_run
from fraud_platform.replay.worker import Window


def verify(
    run: Path, snapshot: Path, report: dict[str, Any], actual: list[tuple[Any, ...]]
) -> None:
    with duckdb.connect(config={"threads": 1}) as db:
        rows = db.execute(
            """
            SELECT p.source_row_id, p.model_version, p.probability, p.risk_score, p.alert,
                   f.* EXCLUDE (source_row_id, step)
            FROM read_parquet(?) p JOIN read_parquet(?) f USING (source_row_id, step)
            WHERE p.step = 601 ORDER BY p.source_row_id
        """,
            [str(run / "predictions.parquet"), str(snapshot / "features.parquet")],
        )
        columns = [col[0] for col in rows.description[5:]]
        expected = rows.fetchall()
    if (
        len(expected) != 865
        or len(actual) != len(expected)
        or not report["complete"]
        or report["acknowledged"] != len(expected)
        or report["window"]["model_version"] != expected[0][1]
    ):
        raise ValueError("Incomplete replay of step 601")
    alerts = 0
    for reference, stored in zip(expected, actual, strict=True):
        row, version, probability, risk, alert, *values = reference
        key, model, p, score, raised, features, explanation, rules = stored
        matrix = encode(dict(zip(columns, values, strict=True)), "full")
        if (
            (row, version, alert) != (key, model, raised)
            or not np.isclose(probability, p, atol=1e-10, rtol=1e-7)
            or not np.isclose(risk, score, atol=1e-8, rtol=1e-7)
            or not np.array_equal(matrix, encode(features, "full"), equal_nan=True)
            or (raised and (not explanation["terms"] or not rules))
        ):
            raise ValueError(f"Offline and online evidence differ at source row {row}")
        alerts += raised
    if not alerts or alerts != report["alerted_payments"]:
        raise ValueError("Expected matching, evidence-backed alerts in the demonstration")
    print(
        f"Verified {len(actual)} encoded feature vectors, probabilities and scores, "
        f"including {alerts} alerts with explanations."
    )


def main() -> None:
    run = selected_run()
    version = Model.load(run, pinned_version()).version
    window = Window(601, 601, version)
    report_path = OUTPUT / "replay" / "acceptance" / f"{window.name}.report.json"
    report = json.loads(report_path.read_text())
    with connect() as db:
        if not db.execute(
            """
            SELECT 1 FROM audit.pipeline_runs WHERE pipeline = 'paysim' AND status = 'SUCCEEDED'
              AND source_sha256 = %s AND accepted_rows = 6362620 AND rejected_rows = 0
        """,
            (RELEASE,),
        ).fetchone():
            raise ValueError("A complete PaySim import is required")
        actual = db.execute(
            """
            SELECT t.source_row_id, p.model_version, p.fraud_probability, p.risk_score,
                   a.alert_id IS NOT NULL, p.features, a.explanation, p.rule_versions
            FROM core.scoring_transactions t
            JOIN ml.predictions p USING (transaction_id)
            LEFT JOIN fraud.alerts a USING (prediction_id)
            WHERE p.scoring_context = 'replay' AND t.step = 601 AND p.model_version = %s
            ORDER BY t.source_row_id
        """,
            (version,),
        ).fetchall()
    verify(run, DEFAULT_FOLDER, report, actual)


if __name__ == "__main__":
    main()
