"""Publish only the native policy and ordered, label-free replay keys to the two jobs."""

import json
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from fraud_platform.api.scoring import DEFAULT_VERSION, Model
from fraud_platform.ingestion.validation import checksum
from fraud_platform.ml.data import DEFAULT_FOLDER, RELEASE
from fraud_platform.ml.scoring import write_json

OUTPUT = Path("artifacts/wp5")


def pinned_version() -> str:
    version = os.getenv("FFIP_MODEL_VERSION", DEFAULT_VERSION)
    if not re.fullmatch("wp4-[a-f0-9]{16}", version):
        raise ValueError("Expected a pinned WP4 model version")
    return version


def selected_run() -> Path:
    version = pinned_version()
    runs = sorted(Path("artifacts/wp4").glob(f"*-{version}"))
    if not runs:
        raise FileNotFoundError(f"Missing {version}. Run make wp4 or select FFIP_MODEL_VERSION.")
    return runs[-1]


def prepare(run: Path, folder: Path, output: Path) -> None:
    policy = Model.load(run, pinned_version()).metadata
    manifest = json.loads((folder / "manifest.json").read_text())
    source = folder / "features.parquet"
    if (
        manifest["version"] != "v1"
        or manifest["source_sha256"] != RELEASE
        or manifest["rows"] != 6_362_620
        or checksum(source) != manifest["parquet_sha256"]
    ):
        raise ValueError("Expected the complete, verified WP3 snapshot")
    model = output / "model"
    inputs = output / "input"
    for path in (model, inputs):
        path.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        stage = Path(temp)
        keys = stage / "keys.parquet"
        with duckdb.connect(config={"threads": 1}) as db:
            db.read_parquet(str(source)).project("step, source_row_id").order(
                "step, source_row_id"
            ).write_parquet(str(keys), compression="zstd")
        write_json(stage / "manifest.json", {"source": RELEASE, "sha256": checksum(keys)})
        for name in (policy["model"], "policy.json"):
            shutil.copyfile(run / name, stage / name)
        Model.load(stage, policy["version"])
        for name in (policy["model"], "policy.json"):
            (stage / name).replace(model / name)
        for name in ("keys.parquet", "manifest.json"):
            (stage / name).replace(inputs / name)
    print(f"Prepared {policy['version']} and replay keys for {manifest['rows']:,} payments")


if __name__ == "__main__":
    prepare(selected_run(), DEFAULT_FOLDER, OUTPUT)
