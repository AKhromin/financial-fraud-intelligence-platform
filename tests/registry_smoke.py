"""Exercise the real MLflow API and restore the first of two disposable CI policies."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pytest
from conftest import trial
from sqlalchemy import create_engine, text

from fraud_platform.config import database_url
from fraud_platform.lifecycle.registry import RELEASES, register, release
from fraud_platform.lifecycle.tracking import Tracker
from fraud_platform.lifecycle.validation import provenance, quality


def main() -> None:
    if os.getenv("FFIP_CI_FIXTURE") != "1":
        raise RuntimeError("Use only with a disposable CI database and registry")
    engine = create_engine(database_url())
    with engine.begin() as db, httpx.Client(base_url="http://mlflow:5000", timeout=60) as client:
        assert not db.execute(text("SELECT 1 FROM ml.candidates")).first()
        tracker = Tracker(client)
        commit = os.environ["FFIP_GIT_COMMIT"]
        versions = []
        for slope in (2.0, 3.0):
            with TemporaryDirectory() as tmp, tracker.run(commit, "ci") as info:
                folder = Path(tmp)
                model, results, baseline = trial(folder, slope)
                quality(model, results)
                metadata = provenance(results, commit, False, True)
                files = {
                    "model/policy.json": folder / "policy.json",
                    "model/model.txt": folder / "model.txt",
                    "report.json": folder / "report.json",
                }
                hashes = tracker.log(info, results, metadata, files)
            number = register(db, tracker, info, model, metadata, hashes, baseline)
            assert number == register(db, tracker, info, model, metadata, hashes, baseline)
            versions.append(model.version)
            with pytest.raises(ValueError, match="approval required"):
                release(db, tracker, "promote", model.version, "ci")
            release(db, tracker, "approve", model.version, "ci")
            release(db, tracker, "promote", model.version, "ci")
            assert (
                db.execute(text("SELECT model_version FROM ml.current_deployment")).scalar_one()
                == model.version
            )
        assert versions[0] != versions[1]
        assert release(db, tracker, "rollback", None, "ci") == versions[0]
        assert (RELEASES / versions[0] / "policy.json").is_file()
        (RELEASES.parent / "expected.txt").write_text(versions[0])


if __name__ == "__main__":
    main()
