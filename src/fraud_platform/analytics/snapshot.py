"""Stream an immutable PostgreSQL snapshot to a typed, label-free Parquet file."""

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import LiteralString

import duckdb

from fraud_platform.database import Connection
from fraud_platform.ingestion.validation import checksum

# Explicit types prevent a sparse or all-NULL prefix from determining the schema.
# The two keys are for alignment and chronological splitting only.
KEYS = {"source_row_id": "BIGINT", "step": "INTEGER"}
FEATURES = {
    "transaction_type": "VARCHAR",
    "amount": "DECIMAL(20,2)",
    "log_amount": "DOUBLE",
    "origin_balance_before": "DECIMAL(20,2)",
    "destination_balance_before": "DECIMAL(20,2)",
    "amount_to_balance_ratio": "DOUBLE",
    "destination_account_type": "VARCHAR",
    "outgoing_count_1h": "BIGINT",
    "outgoing_count_24h": "BIGINT",
    "outgoing_count_7d": "BIGINT",
    "outgoing_amount_24h": "DECIMAL(38,2)",
    "incoming_amount_24h": "DECIMAL(38,2)",
    "mean_transaction_amount_7d": "DOUBLE",
    "std_transaction_amount_7d": "DOUBLE",
    "amount_z_score": "DOUBLE",
    "cash_out_ratio": "DOUBLE",
    "transfer_ratio": "DOUBLE",
    "account_age_hours": "INTEGER",
    "hours_since_last_transaction": "INTEGER",
    "unique_recipients_7d": "BIGINT",
    "prior_counterparty_count": "BIGINT",
    "is_new_recipient": "BOOLEAN",
    "in_degree": "BIGINT",
    "out_degree": "BIGINT",
    "weighted_in_degree": "DECIMAL(38,2)",
    "weighted_out_degree": "DECIMAL(38,2)",
    "reciprocal_connections": "BIGINT",
    "recipient_incoming_count_1h": "BIGINT",
    "recipient_incoming_count_24h": "BIGINT",
    "recipient_incoming_amount_24h": "DECIMAL(38,2)",
}
SCHEMA = KEYS | FEATURES


def copy_csv(db: Connection, query: LiteralString, path: Path) -> None:
    with (
        db.cursor() as cursor,
        path.open("wb") as stream,
        cursor.copy(f"COPY ({query}) TO STDOUT WITH (FORMAT CSV, HEADER TRUE)") as data,
    ):
        for block in data:
            stream.write(block)


def write_parquet(source: Path, target: Path, expected: int) -> tuple[int, int]:
    with source.open(encoding="utf-8", newline="") as stream:
        if next(csv.reader(stream), []) != list(SCHEMA):
            raise ValueError("Unexpected columns in analytics.features_v1")
    with duckdb.connect(config={"threads": 1, "memory_limit": "512MB"}) as engine:
        data = engine.read_csv(str(source), header=True, columns=SCHEMA, auto_detect=False)
        data.write_parquet(str(target), compression="zstd", row_group_size=122880)
        # The export is ordered by its unique, positive source key. Reject
        # duplicates, ordering changes, missing keys and missing hours on readback.
        row = engine.execute(
            """
            SELECT count(*), min(step), max(step),
                   count(*) FILTER (WHERE source_row_id IS NULL OR step IS NULL
                                    OR source_row_id <= coalesce(previous, 0))
            FROM (
                SELECT source_row_id, step, lag(source_row_id) OVER () AS previous
                FROM read_parquet(?)
            )
            """,
            [str(target)],
        ).fetchone()
    if not row or not expected or row[0] != expected or row[3]:
        raise ValueError(f"Parquet reconciliation failed for {expected} transactions: {row}")
    return int(row[1]), int(row[2])


def export_snapshot(db: Connection, output: Path) -> Path:
    """Read import provenance, count and features in the same database snapshot."""
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        stage = Path(temp)
        csv_path = stage / "rows.csv"
        parquet = stage / "features.parquet"
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            record = db.execute("""
                SELECT source_sha256, source_rows, accepted_rows,
                       (SELECT count(*) FROM core.transactions)
                FROM audit.pipeline_runs
                WHERE pipeline = 'paysim' AND status = 'SUCCEEDED' AND accepted_rows > 0
                ORDER BY source_rows DESC LIMIT 1
            """).fetchone()
            if not record or record[2] != record[3]:
                raise ValueError("Expected a reconciled PaySim import before export")
            digest, prefix, count, _ = record
            if not isinstance(count, int):
                raise ValueError("Invalid transaction count")
            copy_csv(db, "SELECT * FROM analytics.features_v1 ORDER BY source_row_id", csv_path)
        first, last = write_parquet(csv_path, parquet, count)
        csv_path.unlink()
        manifest = {
            "version": "v1",
            "source_sha256": digest,
            "source_rows": prefix,
            "rows": count,
            "step_range": [first, last],
            "keys": KEYS,
            "features": FEATURES,
            "duckdb_version": duckdb.__version__,
            "parquet_sha256": checksum(parquet),
        }
        name = f"v1-{digest}-{prefix}"
        final = output / name
        metadata = json.dumps(manifest, indent=2) + "\n"
        if final.exists():
            if (final / "manifest.json").read_text() != metadata or checksum(
                final / "features.parquet"
            ) != manifest["parquet_sha256"]:
                raise ValueError(f"Snapshot conflict at {final}. Retaining original files.")
            return final
        (stage / "manifest.json").write_text(metadata, encoding="utf-8")
        stage.rename(final)
        return final
