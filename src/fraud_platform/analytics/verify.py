"""Independent verification of a complete, rejection-free PaySim export."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from fraud_platform.analytics.snapshot import SCHEMA
from fraud_platform.ingestion.validation import checksum

# Use the original names in the CSV and self joins rather than PostgreSQL's
# surrogate keys or the production window expressions. Compare every payment.
CHECKS = {
    "facts": """
        SELECT count(*) FROM raw r FULL JOIN features f USING (source_row_id)
        WHERE (r.step, r.kind, r.amount) IS DISTINCT FROM (f.step, f.transaction_type, f.amount)
    """,
    "outgoing": """
        WITH history AS (
            SELECT r.source_row_id,
                   count(h.step) FILTER (WHERE h.step >= r.step - 1) AS n1,
                   count(h.step) FILTER (WHERE h.step >= r.step - 24) AS n24,
                   count(h.step) FILTER (WHERE h.step >= r.step - 168) AS n168,
                   coalesce(sum(h.amount) FILTER (WHERE h.step >= r.step - 24), 0) AS value24,
                   count(h.step) FILTER (WHERE h.dst = r.dst) AS prior
            FROM raw r LEFT JOIN raw h ON r.src = h.src AND h.step < r.step
            GROUP BY r.source_row_id
        )
        SELECT count(*) FROM history JOIN features USING (source_row_id)
        WHERE (n1, n24, n168, value24, prior, prior = 0) IS DISTINCT FROM
              (outgoing_count_1h, outgoing_count_24h, outgoing_count_7d,
               outgoing_amount_24h, prior_counterparty_count, is_new_recipient)
    """,
    "incoming": """
        WITH history AS (
            SELECT r.source_row_id, coalesce(sum(h.amount), 0) AS received
            FROM raw r LEFT JOIN raw h ON r.src = h.dst
                AND h.step >= r.step - 24 AND h.step < r.step
            GROUP BY r.source_row_id
        )
        SELECT count(*) FROM history JOIN features USING (source_row_id)
        WHERE received IS DISTINCT FROM incoming_amount_24h
    """,
    "recipient": """
        WITH hourly AS (
            SELECT dst, step, count(*) AS n, sum(amount) AS total FROM raw GROUP BY dst, step
        ), history AS (
            SELECT r.dst, r.step, coalesce(sum(h.n) FILTER (WHERE h.step = r.step - 1), 0) AS n1,
                   coalesce(sum(h.n), 0) AS n24, coalesce(sum(h.total), 0) AS value24
            FROM hourly r LEFT JOIN hourly h ON r.dst = h.dst
                AND h.step >= r.step - 24 AND h.step < r.step
            GROUP BY r.dst, r.step
        )
        SELECT count(*) FROM raw JOIN history USING (dst, step) JOIN features USING (source_row_id)
        WHERE (n1, n24, value24) IS DISTINCT FROM
              (recipient_incoming_count_1h, recipient_incoming_count_24h,
               recipient_incoming_amount_24h)
    """,
}


def verify_snapshot(source: Path, folder: Path) -> None:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    parquet = folder / "features.parquet"
    if manifest["source_sha256"] != checksum(source) or manifest["parquet_sha256"] != checksum(
        parquet
    ):
        raise ValueError("File digest differs from snapshot manifest")
    with (
        TemporaryDirectory() as temp,
        duckdb.connect(
            config={"threads": 1, "memory_limit": "1800MB", "temp_directory": temp}
        ) as db,
    ):
        data = db.read_parquet(str(parquet))
        if data.columns != list(SCHEMA) or [str(t) for t in data.types] != list(SCHEMA.values()):
            raise ValueError("Unexpected Parquet schema")
        data.create_view("features")
        db.execute(
            """
            CREATE TEMP TABLE raw AS
            SELECT row_number() OVER () AS source_row_id, step::INTEGER AS step,
                   type AS kind, nameOrig AS src, nameDest AS dst, amount::DECIMAL(20,2) AS amount
            FROM read_csv(?, header=true, all_varchar=true)
        """,
            [str(source)],
        )
        row = db.execute("""
            SELECT (SELECT count(*) FROM raw), count(*), count(DISTINCT source_row_id)
            FROM features
        """).fetchone()
        if row != (manifest["rows"],) * 3 or manifest["source_rows"] != manifest["rows"]:
            raise ValueError("Expected one feature row for every source record")
        for name, query in CHECKS.items():
            if db.execute(query).fetchone() != (0,):
                raise ValueError(f"Feature verification failed for {name}")
