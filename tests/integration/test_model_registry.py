"""Test the owner ledger and database-level delayed-label join inside a rolled-back fixture."""

import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import psycopg
import pytest
from conftest import trial
from sqlalchemy import Connection, create_engine, text

from fraud_platform.api import repository, service
from fraud_platform.api.schemas import ReplayKey
from fraud_platform.config import database_url
from fraud_platform.ingestion.loader import ingest
from fraud_platform.ingestion.validation import checksum
from fraud_platform.lifecycle.registry import register, release
from fraud_platform.lifecycle.tracking import Tracker
from fraud_platform.lifecycle.validation import provenance
from fraud_platform.monitoring.report import report

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("FFIP_INTEGRATION") != "1", reason="Requires make verify"),
]


@pytest.fixture
def db() -> Iterator[Connection]:
    owner = create_engine(database_url())
    try:
        with owner.connect() as connection:
            connection.begin()
            yield connection
    finally:
        owner.dispose()


def test_delayed_labels_are_filtered_in_sql(
    db: Connection, sample_csv: Path, tmp_path: Path
) -> None:
    driver = db.connection.driver_connection
    assert isinstance(driver, psycopg.Connection)
    assert db.execute(text("SELECT count(*) FROM core.transactions")).scalar_one() == 0
    ingest(driver, sample_csv)
    model, results, baseline = trial(tmp_path)
    version = model.version
    for step, source in [(3, 5), (1, 1), (1, 2), (3, 4)]:
        service.score(db, model, ReplayKey(source_row_id=source, step=step, model_version=version))
    assert not repository.lineage(db, version)
    tracker = Mock(spec=Tracker)
    tracker.register.return_value = 1
    origin = provenance(results, "c" * 40, False, True)
    register(db, tracker, {"run_id": "1" * 32}, model, origin, {}, baseline)
    before = report(db, version, 1, 3, 3, 3, None)
    partial = report(db, version, 1, 3, 4, 3, None)
    after = report(db, version, 1, 3, 6, 3, None)
    assert before["pending"] == 4 and before["performance"] is None
    assert partial["labelled"] == partial["pending"] == 2
    assert partial["performance"]["positives"] == 1
    assert after["labelled"] == 4 and after["pending"] == 0
    assert after["performance"]["positives"] == 1
    assert before["observed"] == after["observed"]
    db.execute(
        text("""
        UPDATE ml.transaction_labels SET is_fraud = NOT is_fraud WHERE transaction_id IN
         (SELECT transaction_id FROM core.transactions WHERE step = 3)
    """)
    )
    assert report(db, version, 1, 3, 4, 3, None) == partial
    assert report(db, version, 1, 3, 6, 3, None)["performance"]["positives"] == 3
    with pytest.raises(ValueError, match="delay"):
        report(db, version, 1, 3, 3, 0, None)
    with pytest.raises(ValueError, match="No replay"):
        report(db, version, 4, 5, 6, 3, None)
    detail = repository.detail(
        db,
        db.execute(text("SELECT min(transaction_id) FROM ml.predictions")).scalar_one(),
        alert=False,
    )
    assert detail["lineage"]["run_id"] == "1" * 32


def test_release_approval_integrity_and_rollback(db: Connection, tmp_path: Path) -> None:
    tracker = Mock(spec=Tracker)
    store: dict[str, tuple[Path, dict[str, Any]]] = {}

    def fetch(run_id: str, number: int, hashes: dict[str, str], folder: Path) -> dict[str, Any]:
        src, results = store[run_id]
        for file in ("model.txt", "policy.json"):
            shutil.copyfile(src / file, folder / file)
        return results

    tracker.fetch.side_effect = fetch
    root = tmp_path / "releases"
    with pytest.raises(ValueError, match="previous"):
        release(db, tracker, "rollback", None, "reviewer", root)
    versions = []
    for i in (1, 2):
        tracker.register.return_value = i
        run_id = str(i) * 32
        src = tmp_path / run_id
        src.mkdir()
        model, results, baseline = trial(src, float(i + 1))
        store[run_id] = (src, results)
        pin = {f"model/{k}": checksum(src / k) for k in ("model.txt", "policy.json")}
        origin = provenance(results, "c" * 40, False, True)
        assert register(db, tracker, {"run_id": run_id}, model, origin, pin, baseline) == i
        versions.append(model.version)
        with pytest.raises(ValueError, match="approval required"):
            release(db, tracker, "promote", model.version, "operator", root)
        with pytest.raises(ValueError, match="reviewer"):
            release(db, tracker, "approve", model.version, " ", root)
        release(db, tracker, "approve", model.version, "reviewer", root)
        release(db, tracker, "promote", model.version, "operator", root)
        with pytest.raises(ValueError, match="deployed"):
            release(db, tracker, "promote", model.version, "operator", root)
    assert release(db, tracker, "rollback", None, "operator", root) == versions[0]
    (root / versions[1] / "model.txt").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="digest"):
        release(db, tracker, "rollback", None, "operator", root)
    active = repository.deployment(db)
    assert active and active["model_version"] == versions[0]
    assert db.execute(text("SELECT count(*) FROM audit.model_actions")).scalar_one() == 5
