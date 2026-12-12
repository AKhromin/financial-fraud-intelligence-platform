"""Verify the release and align the isolated target by its original CSV row."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import duckdb

from fraud_platform.analytics.snapshot import FEATURES, KEYS, SCHEMA
from fraud_platform.ingestion.validation import check_header, checksum

RELEASE = "16910f90577b0d981bf8ff289714510bb89bc71bff7d3f220f024e287e4eea6b"
DEFAULT_FOLDER = Path("data/processed") / f"v1-{RELEASE}-6362620"
# Inclusive, whole steps. Each middle window has a single decision to make.
PERIODS = {
    "train": (1, 456),
    "selection": (457, 504),
    "calibration": (505, 552),
    "threshold": (553, 600),
    "test": (601, 743),
}


@dataclass(frozen=True)
class Hour:
    step: int
    rows: int
    positives: int


def profile(hours: list[Hour]) -> dict[str, Any]:
    if [hour.step for hour in hours] != list(range(1, 744)):
        raise ValueError("Expected all 743 simulation hours in order")
    splits = {}
    for name, (start, end) in PERIODS.items():
        block = hours[start - 1 : end]
        size = sum(h.rows for h in block)
        fraud = sum(h.positives for h in block)
        if not 0 < fraud < size:
            raise ValueError(f"Both classes required for {name}")
        splits[name] = dict(
            first=start,
            last=end,
            rows=size,
            positives=fraud,
            negatives=size - fraud,
            rate=fraud / size,
        )
    return {"splits": splits, "hours": [asdict(hour) for hour in hours]}


def prepare(db: duckdb.DuckDBPyConnection, source: Path, folder: Path) -> dict[str, Any]:
    """Build a target table separately. A positional comparison checks every key.

    The single-threaded, order-preserving scans match WP2's CSV ordinals and WP3's
    ordered Parquet export. A missing, duplicated or reordered row fails closed.
    """
    meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    parquet = folder / "features.parquet"
    if (meta["version"], meta["keys"], meta["features"]) != ("v1", KEYS, FEATURES):
        raise ValueError("Unexpected WP3 feature contract")
    if checksum(source) != meta["source_sha256"] or checksum(parquet) != meta["parquet_sha256"]:
        raise ValueError("Snapshot checksum mismatch")
    with source.open("rb") as stream:
        check_header(stream.readline())
    db.execute("SET threads = 1")
    db.execute("SET preserve_insertion_order = true")
    relation = db.read_parquet(str(parquet))
    if relation.columns != list(SCHEMA) or list(map(str, relation.types)) != list(SCHEMA.values()):
        raise ValueError("Unexpected Parquet columns or types")
    relation.create_view("features")
    db.execute(
        """
        CREATE TEMP TABLE targets AS
        SELECT row_number() OVER () AS ordinal, step::INTEGER AS hour_id,
               type AS kind, amount::DECIMAL(20,2) AS value_at_source,
               oldbalanceOrg::DECIMAL(20,2) AS origin_before,
               CASE WHEN nameDest[1] <> 'M' THEN oldbalanceDest::DECIMAL(20,2) END
                   AS destination_before,
               CASE nameDest[1] WHEN 'M' THEN 'MERCHANT' WHEN 'C' THEN 'CUSTOMER' END
                   AS destination_type,
               CASE isFraud WHEN '0' THEN 0 WHEN '1' THEN 1 END::TINYINT AS target
        FROM read_csv(?, header=true, all_varchar=true)
    """,
        [str(source)],
    )
    counts = db.execute("""
        SELECT count(*), min(step), max(step), count(*) FILTER (
            WHERE ordinal IS NULL OR target IS NULL OR step IS NULL
               OR step < previous OR transaction_type IS NULL
               OR transaction_type NOT IN ('TRANSFER','CASH_OUT','CASH_IN','DEBIT','PAYMENT')
               OR destination_account_type IS NULL
               OR (ordinal, hour_id, kind, value_at_source, destination_type,
                   origin_before, destination_before)
                  IS DISTINCT FROM (source_row_id, step, transaction_type, amount,
                                    destination_account_type, origin_balance_before,
                                    destination_balance_before)
               OR (origin_before = 0) <> (amount_to_balance_ratio IS NULL)
               OR abs(amount_to_balance_ratio - value_at_source / nullif(origin_before, 0))
                    > 1e-9 * greatest(1, abs(amount_to_balance_ratio))
        )
        FROM (
            SELECT source_row_id, step, transaction_type, amount, destination_account_type,
                   origin_balance_before, destination_balance_before, amount_to_balance_ratio,
                   lag(step) OVER () AS previous FROM features
        ) POSITIONAL JOIN targets
    """).fetchone()
    if (
        not counts
        or counts[3]
        or counts[0] != meta["rows"]
        or counts[0] != meta["source_rows"]
        or list(counts[1:3]) != meta["step_range"]
    ):
        raise ValueError(f"CSV and WP3 rows do not align: {counts}")
    return dict(meta)


def inspect_release(db: duckdb.DuckDBPyConnection, source: Path, folder: Path) -> dict[str, Any]:
    meta = prepare(db, source, folder)
    rows = db.execute("""
        SELECT hour_id, count(*), sum(target) FROM targets GROUP BY hour_id ORDER BY hour_id
    """).fetchall()
    if (
        meta["source_sha256"] != RELEASE
        or meta["rows"] != 6_362_620
        or sum(row[2] for row in rows) != 8213
    ):
        raise ValueError("WP4 requires the complete reference PaySim release")
    return {"snapshot": meta, **profile([Hour(*row) for row in rows])}


def check_predictions(
    db: duckdb.DuckDBPyConnection, folder: Path, version: str, metrics: dict[str, Any]
) -> None:
    """Reconcile saved predictions with CSV labels and independently calculate AP.

    RANGE includes every row tied at the current score. Averaging that cumulative
    precision over positive payments gives non-interpolated average precision.
    """
    db.read_parquet(str(folder / "predictions.parquet")).create_view("scored")
    row = db.execute(
        """
        WITH aligned AS (
            SELECT * FROM (SELECT ordinal, hour_id, target FROM targets
                           WHERE hour_id BETWEEN ? AND ?) t
            FULL JOIN scored s ON s.source_row_id = t.ordinal
        ), ranked AS (
            SELECT *, sum(target) OVER w / count(*) OVER w AS cumulative_precision
            FROM aligned
            WINDOW w AS (ORDER BY probability DESC RANGE BETWEEN UNBOUNDED PRECEDING
                                                         AND CURRENT ROW)
        )
        SELECT count(*), count(DISTINCT source_row_id), count(*) FILTER (
                   WHERE ordinal IS NULL OR source_row_id IS NULL OR hour_id IS DISTINCT FROM step
                      OR model_version IS DISTINCT FROM ? OR probability IS NULL
                      OR probability NOT BETWEEN 0 AND 1
                      OR risk_score IS DISTINCT FROM 100 * probability
                      OR alert IS DISTINCT FROM coalesce(probability >= ?::DOUBLE, false)
               ),
               count(*) FILTER (WHERE alert AND target = 1),
               count(*) FILTER (WHERE alert AND target = 0),
               count(*) FILTER (WHERE NOT alert AND target = 1),
               count(*) FILTER (WHERE NOT alert AND target = 0),
               avg(cumulative_precision) FILTER (WHERE target = 1)
        FROM ranked
    """,
        [*PERIODS["test"], version, metrics["threshold"]],
    ).fetchone()
    expected = (
        metrics["rows"],
        metrics["rows"],
        0,
        metrics["tp"],
        metrics["fp"],
        metrics["fn"],
        metrics["tn"],
    )
    if not row or row[:7] != expected or abs(row[7] - metrics["average_precision"]) > 1e-10:
        raise ValueError("Saved predictions disagree with the original labels or held-out report")
