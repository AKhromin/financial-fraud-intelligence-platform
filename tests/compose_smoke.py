"""Populate only the empty, disposable CI project for a real HTTP smoke test."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
from conftest import build_model, write_sample

from fraud_platform.database import connect
from fraud_platform.ingestion.loader import ingest
from fraud_platform.ingestion.validation import checksum
from fraud_platform.ml.scoring import write_json
from fraud_platform.replay.prepare import OUTPUT


def main() -> None:
    if os.getenv("FFIP_CI_FIXTURE") != "1":
        raise RuntimeError("Only run on the disposable CI database")
    model, inputs = OUTPUT / "model", OUTPUT / "input"
    model.mkdir()
    inputs.mkdir()
    build_model(model)
    with TemporaryDirectory() as tmp, connect() as db:
        if db.execute("SELECT 1 FROM audit.pipeline_runs LIMIT 1").fetchone():
            raise RuntimeError("Expected a fresh database")
        sample = write_sample(Path(tmp))
        ingest(db, sample)
        events = db.execute("SELECT step, source_row_id FROM core.transactions").fetchall()
        assert len(events) == 4
        keys = inputs / "keys.parquet"
        with duckdb.connect() as local:
            local.execute("CREATE TABLE events(step INTEGER, source_row_id BIGINT)")
            local.executemany("INSERT INTO events VALUES (?, ?)", events)
            local.table("events").write_parquet(str(keys))
        write_json(inputs / "manifest.json", {"source": checksum(sample), "sha256": checksum(keys)})


if __name__ == "__main__":
    main()
