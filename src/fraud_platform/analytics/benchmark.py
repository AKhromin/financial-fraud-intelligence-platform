"""Compare identical workloads on disposable PostgreSQL and DuckDB tables."""

import json
import os
import platform
import resource
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import LiteralString

import duckdb

from fraud_platform.analytics.snapshot import copy_csv
from fraud_platform.database import Connection

SCALES = (10_000, 100_000, 1_000_000)
COLUMNS = {
    "source_row_id": "BIGINT",
    "step": "INTEGER",
    "origin_account_id": "BIGINT",
    "transaction_type": "VARCHAR",
    "amount": "DECIMAL(20,2)",
}
HISTORY = """
    SELECT count(*), coalesce(sum(amount), 0)
    FROM wp3_payments
    WHERE origin_account_id = %s AND step >= %s AND step < %s
"""
BY_TYPE = """
    SELECT transaction_type, count(*), sum(amount)
    FROM wp3_payments GROUP BY transaction_type ORDER BY transaction_type
"""
type Rows = list[tuple[object, ...]]


def measure(run: Callable[[], Rows], repeats: int) -> tuple[Rows, dict[str, object]]:
    samples = []
    result: Rows = []
    for iteration in range(repeats + 1):
        start = perf_counter()
        rows = run()
        samples.append(round(1000 * (perf_counter() - start), 4))
        if iteration and rows != result:
            raise ValueError("Query changed across repetitions")
        result = rows
    return result, {
        "first_ms": samples[0],
        "warm_ms": samples[1:],
        "median_warm_ms": median(samples[1:]),
    }


def compare_query(
    db: Connection,
    engine: duckdb.DuckDBPyConnection,
    query: LiteralString,
    params: tuple[int, ...],
    repeats: int,
    *,
    indexed: bool,
) -> tuple[Rows, dict[str, object]]:
    rows, timings = measure(lambda: db.execute(query, params).fetchall(), repeats)
    explain = db.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, params).fetchone()
    if not explain:
        raise ValueError("Missing PostgreSQL execution plan")
    timings["plan"] = explain[0]
    if indexed:
        return rows, {"indexed": timings}
    sql = query.replace("%s", "?")
    other, duck = measure(lambda: engine.execute(sql, params).fetchall(), repeats)
    if rows != other:
        raise ValueError("PostgreSQL and DuckDB results disagree")
    duck["plan"] = engine.execute("EXPLAIN ANALYZE " + sql, params).fetchall()
    return rows, {"unindexed": timings, "duckdb": duck}


def run_scale(db: Connection, size: int, repeats: int, work: Path) -> dict[str, object]:
    """Roll back the temporary heap and index even if result parity fails."""
    with (
        db.transaction(force_rollback=True),
        duckdb.connect(
            config={"threads": 1, "memory_limit": "512MB", "temp_directory": str(work / "spill")}
        ) as engine,
    ):
        start = perf_counter()
        db.execute(
            """
            CREATE TEMP TABLE wp3_payments ON COMMIT DROP AS
            SELECT source_row_id, step, origin_account_id, transaction_type, amount
            FROM core.transactions ORDER BY source_row_id LIMIT %s
        """,
            (size,),
        )
        pg_load = perf_counter() - start
        db.execute("ANALYZE wp3_payments")
        sample = db.execute("""
            SELECT origin_account_id, step FROM wp3_payments ORDER BY source_row_id DESC LIMIT 1
        """).fetchone()
        if not sample or not isinstance(sample[0], int) or not isinstance(sample[1], int):
            raise ValueError("Missing sample transaction")
        origin, cutoff = sample[0], sample[1] + 1
        source = work / "payments.csv"
        copy_csv(db, "SELECT * FROM wp3_payments", source)
        start = perf_counter()
        engine.read_csv(str(source), header=True, columns=COLUMNS, auto_detect=False).create(
            "wp3_payments"
        )
        duck_load = perf_counter() - start
        count = engine.execute("SELECT count(*) FROM wp3_payments").fetchone()
        if not count or count[0] != size:
            raise ValueError("Unexpected benchmark prefix size")

        workloads: dict[str, tuple[LiteralString, tuple[int, ...]]] = {
            "history": (HISTORY, (origin, cutoff - 24, cutoff)),
            "by_type": (BY_TYPE, ()),
        }
        results = {}
        for name, (query, params) in workloads.items():
            results[name] = compare_query(db, engine, query, params, repeats, indexed=False)
        start = perf_counter()
        db.execute("CREATE INDEX wp3_origin_step ON wp3_payments (origin_account_id, step)")
        build_ms = (perf_counter() - start) * 1000
        sizes = db.execute("""
            SELECT pg_table_size('pg_temp.wp3_payments'), pg_indexes_size('pg_temp.wp3_payments')
        """).fetchone()
        if not sizes:
            raise ValueError("Missing table size")
        workloads_report = {}
        for name, (query, params) in workloads.items():
            expected, report = results[name]
            actual, indexed = compare_query(db, engine, query, params, repeats, indexed=True)
            if expected != actual:
                raise ValueError("Adding the index changed the results")
            workloads_report[name] = report | indexed | {"result": actual}
        return {
            "rows": size,
            "pg_table_bytes": sizes[0],
            "index_bytes": sizes[1],
            "index_build_ms": build_ms,
            "cutoff": cutoff,
            "pg_create_as_seconds": pg_load,
            "pg_create_as_rows_per_second": size / pg_load,
            "duckdb_csv_seconds": duck_load,
            "duckdb_csv_rows_per_second": size / duck_load,
            "workloads": workloads_report,
        }


def benchmark(
    db: Connection, output: Path, repeats: int = 3, scales: Sequence[int] = SCALES
) -> Path:
    if repeats < 1 or any(size < 1 for size in scales):
        raise ValueError("Expected positive repetitions and prefix sizes")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        info = db.execute("""
            SELECT version(), current_setting('work_mem'), current_setting('shared_buffers'),
                   (SELECT count(*) FROM core.transactions), source_sha256, accepted_rows
            FROM audit.pipeline_runs
            WHERE pipeline = 'paysim' AND status = 'SUCCEEDED'
            ORDER BY source_rows DESC LIMIT 1
        """).fetchone()
        if not info or not info[3] or info[3] != info[5] or not isinstance(info[3], int):
            raise ValueError("Expected a reconciled PaySim import before benchmarking")
        sizes = sorted({size for size in scales if size < info[3]} | {info[3]})
        start = perf_counter()
        db.execute("REFRESH MATERIALIZED VIEW analytics.step_totals")
        refresh_ms = (perf_counter() - start) * 1000
        results = [run_scale(db, size, repeats, Path(temp)) for size in sizes]
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        report = {
            "postgres": info[0],
            "work_mem": info[1],
            "shared_buffers": info[2],
            "duckdb": duckdb.__version__,
            "duckdb_threads": 1,
            "duckdb_memory_limit": "512MB",
            "source_sha256": info[4],
            "step_totals_refresh_ms": refresh_ms,
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "client_peak_rss_bytes": peak if sys.platform == "darwin" else peak * 1024,
            "repeats": repeats,
            "results": results,
        }
        result = output / f"benchmark-{info[4]}-{info[3]}.json"
        stage = Path(temp) / "report.json"
        stage.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
        stage.replace(result)
        return result
