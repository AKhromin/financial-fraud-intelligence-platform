"""Import one immutable PaySim release per database in bounded memory."""

import logging
from importlib.resources import files
from itertools import batched
from pathlib import Path
from time import perf_counter
from typing import LiteralString, cast
from uuid import UUID, uuid4

from fraud_platform.database import Connection
from fraud_platform.ingestion.validation import Payment, Quality, Rejection, checksum, records

LOG = logging.getLogger(__name__)
BATCH_SIZE = 25_000


def _sql(name: str) -> LiteralString:
    # Only packaged SQL files are loaded. Parameters are passed separately to psycopg.
    return files(__package__).joinpath("sql", name).read_text(encoding="utf-8")


ACCOUNTS = _sql("accounts.sql")
TRANSACTIONS = _sql("transactions.sql")
RECONCILE = _sql("reconcile.sql")


def _watermark(db: Connection, digest: str) -> int:
    # Concurrent imports must see the last committed prefix before choosing new rows.
    db.execute("SELECT pg_advisory_xact_lock(752006, 2)")
    previous = db.execute(
        """
        SELECT source_sha256, source_rows
        FROM audit.pipeline_runs
        WHERE pipeline = 'paysim' AND status = 'SUCCEEDED' AND accepted_rows > 0
        ORDER BY source_rows DESC LIMIT 1
        """
    ).fetchone()
    if previous is None:
        return 0
    if previous[0] != digest:
        raise ValueError("This database already contains a different PaySim file (SHA-256)")
    return cast(int, previous[1])


def _load_batch(
    db: Connection,
    run_id: UUID,
    batch: tuple[tuple[int, Payment | Rejection], ...],
    watermark: int,
    quality: Quality,
) -> int:
    accepted: list[tuple[int, Payment]] = []
    rejected: list[tuple[int, Rejection]] = []
    for number, entry in batch:
        quality.observe(entry)
        if isinstance(entry, Rejection):
            rejected.append((number, entry))
        elif number > watermark:
            accepted.append((number, entry))

    with db.cursor() as cursor:
        if rejected:
            with cursor.copy(
                "COPY staging.rejected_rows (run_id, source_row_id, raw_record, reason) FROM STDIN"
            ) as stream:
                for number, bad in rejected:
                    stream.write_row((run_id, number, bad.raw, bad.reason))

        if not accepted:
            return 0

        with cursor.copy("""
            COPY staging.paysim_transactions (
                source_row_id, run_id, step, transaction_type, amount, origin, origin_before,
                origin_after, destination, destination_before, destination_after,
                is_fraud, is_flagged_fraud
            ) FROM STDIN
        """) as stream:
            for number, payment in accepted:
                stream.write_row((number, run_id, *payment))

        bounds = (accepted[0][0], accepted[-1][0])
        cursor.execute(ACCOUNTS, bounds)
        cursor.execute(TRANSACTIONS, bounds)
        if cursor.rowcount != len(accepted):
            raise RuntimeError("Account join or label insert lost a payment")
    return len(accepted)


def _reconcile(db: Connection, run_id: UUID, quality: Quality) -> None:
    expected = quality.accepted_rows
    counts = db.execute(RECONCILE, (run_id, quality.source_rows)).fetchone()
    if counts != (expected, expected, expected, quality.fraud_rows, 0, quality.rejected_rows):
        raise RuntimeError(f"Staging, transaction, label or quarantine counts disagree: {counts}")


def ingest(
    db: Connection,
    path: Path,
    *,
    limit: int | None = None,
    source: str | None = None,
    batch_size: int = BATCH_SIZE,
    expected_sha256: str | None = None,
    expect_full: bool = False,
    expect_repeat: bool = False,
) -> dict[str, object]:
    """Commit one complete import, or roll back its data and retain a failure record."""
    if batch_size < 1 or (limit is not None and limit < 1):
        raise ValueError("batch size and row limit must be positive")
    start = perf_counter()
    run_id = uuid4()
    quality = Quality()
    inserted = 0
    digest: str | None = None
    with db.transaction():
        db.execute(
            """INSERT INTO audit.pipeline_runs (run_id, source, row_limit, status)
               VALUES (%s, %s, %s, 'RUNNING')""",
            (run_id, source or path.name, limit),
        )
    LOG.info("Started PaySim import %s", run_id)
    try:
        digest = checksum(path)
        if expected_sha256 and digest != expected_sha256:
            raise ValueError("CSV does not match the expected SHA-256")
        with db.transaction():
            watermark = _watermark(db, digest)
            for batch in batched(records(path, limit), batch_size):
                inserted += _load_batch(db, run_id, batch, watermark, quality)
                LOG.info("Run %s processed %d rows", run_id, quality.source_rows)
            quality.verify(full=expect_full)
            if expect_repeat and inserted:
                raise ValueError(f"Repeat import would insert {inserted} new transactions")
            if checksum(path) != digest:
                raise ValueError("Source changed during import")
            _reconcile(db, run_id, quality)
            db.execute(
                """
                UPDATE audit.pipeline_runs
                SET status = 'SUCCEEDED', finished_at = clock_timestamp(), source_sha256 = %s,
                    source_rows = %s, accepted_rows = %s, rejected_rows = %s,
                    inserted_rows = %s, fraud_rows = %s
                WHERE run_id = %s
                """,
                (
                    digest,
                    quality.source_rows,
                    quality.accepted_rows,
                    quality.rejected_rows,
                    inserted,
                    quality.fraud_rows,
                    run_id,
                ),
            )
    except (Exception, KeyboardInterrupt) as exc:
        LOG.error("PaySim import %s failed after %d rows", run_id, quality.source_rows)
        with db.transaction():
            db.execute(
                """UPDATE audit.pipeline_runs
                   SET status = 'FAILED', finished_at = clock_timestamp(),
                       source_sha256 = %s, source_rows = %s, error_message = %s
                   WHERE run_id = %s""",
                (digest, quality.source_rows, f"{type(exc).__name__}: {str(exc)[:500]}", run_id),
            )
        raise

    return {
        "run_id": str(run_id),
        "source": source or path.name,
        "sha256": digest,
        **quality.report(),
        "inserted_rows": inserted,
        "already_present": quality.accepted_rows - inserted,
        "elapsed_seconds": round(perf_counter() - start, 3),
    }
