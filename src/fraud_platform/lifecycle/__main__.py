"""Offline model registration, controlled deployment and delayed-label monitoring."""

import argparse
import json
import os
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx
from sqlalchemy import Engine, create_engine, text

from fraud_platform.config import database_url
from fraud_platform.ingestion.acquire import DEFAULT_CSV
from fraud_platform.lifecycle.registry import register, release
from fraud_platform.lifecycle.tracking import Tracker
from fraud_platform.lifecycle.validation import artifacts, provenance, validate
from fraud_platform.ml.data import DEFAULT_FOLDER, RELEASE
from fraud_platform.ml.experiment import Settings, run
from fraud_platform.ml.metrics import Costs
from fraud_platform.ml.scoring import write_json
from fraud_platform.monitoring.report import Limits, report
from fraud_platform.replay.prepare import pinned_version, selected_run
from fraud_platform.replay.worker import publish


def candidate(engine: Engine, tracker: Tracker, args: argparse.Namespace) -> None:
    commit = os.environ["FFIP_GIT_COMMIT"]
    with (
        TemporaryDirectory() as tmp,
        tracker.run(commit, "train" if args.train else "revalidate") as info,
    ):
        extra = Path(tmp)
        if args.train:
            settings = Settings(
                Costs(args.fp_cost, args.fn_cost), threads=args.threads, rounds=args.rounds
            )
            folder = run(DEFAULT_CSV, DEFAULT_FOLDER, Path("artifacts/wp4"), settings)
            expected = json.loads((folder / "policy.json").read_text())["version"]
            tracker.stage(info, "training")
        else:
            folder, expected = selected_run(), pinned_version()
        model, results, baseline = validate(folder, DEFAULT_CSV, DEFAULT_FOLDER, extra, expected)
        tracker.stage(info, "validation")
        origin = provenance(results, commit, os.environ["FFIP_GIT_DIRTY"] == "1", args.train)
        write_json(extra / "provenance.json", origin)
        hashes = tracker.log(info, results, origin, artifacts(folder, extra, model))
        tracker.stage(info, "artifacts")
    with engine.begin() as db:
        number = register(db, tracker, info, model, origin, hashes, baseline)
        with TemporaryDirectory() as tmp:
            # Exercise registry download even when this policy was already registered.
            row = (
                db.execute(
                    text("""
                SELECT run_id, hashes FROM ml.candidates WHERE model_version = :version
            """),
                    {"version": model.version},
                )
                .mappings()
                .one()
            )
            tracker.fetch(row["run_id"], number, row["hashes"], Path(tmp))
    print(
        f"Tracked run {info['run_id']}. Policy {model.version}, registry version {number}, "
        f"canonical run {row['run_id']}. No approval or deployment changes."
    )


def monitor(engine: Engine, args: argparse.Namespace) -> None:
    version = args.version or pinned_version()
    limits = Limits(**{key: getattr(args, key) for key in asdict(Limits())})
    operations: dict[str, Any] | None = None
    try:
        response = httpx.get(
            os.environ["FFIP_API_URL"] + "/api/v1/metrics", timeout=10, trust_env=False
        )
        metrics = response.raise_for_status().json()
        if metrics["model_version"] == version:
            operations = metrics["operations"]
    except httpx.HTTPError:
        pass  # The report will flag missing live telemetry.
    with engine.connect() as db:
        result = report(
            db, version, args.start, args.end, args.as_of, args.delay, operations, limits
        )
    if args.verify_step_601:
        policy = (
            httpx.get(
                os.environ["FFIP_API_URL"] + "/api/v1/models/current", timeout=10, trust_env=False
            )
            .raise_for_status()
            .json()
        )
        verify_step_601(result, policy)
    path = Path("artifacts/wp6/monitoring") / (
        f"{version}-{args.start}-{args.end}-asof-{args.as_of}-delay-{args.delay}.json"
    )
    # The API reads aggregate reports from a read-only mount under a different UID.
    publish(path, result, shared=True)
    print(
        json.dumps(
            {k: v for k, v in result.items() if k not in ("reference", "observed")}, indent=2
        )
    )
    print(f"Wrote {path}")


def verify_step_601(result: dict[str, Any], policy: dict[str, Any]) -> None:
    """Acceptance requires live service telemetry and traceability before and after maturity."""
    lineage = policy.get("lineage")
    expected_labels = 865 if result["label_cutoff"] >= 601 else 0
    if (
        not lineage
        or policy["version"] != result["model_version"]
        or lineage["run_id"] != result["run_id"]
        or lineage["registry_version"] != result["registry_version"]
        or lineage["provenance"]["source_sha256"] != RELEASE
        or not result["operations"]
        or result["operations"]["requests"] < 865
        or result["observed"]["rows"] != 865
        or result["labelled"] != expected_labels
        or (result["performance"] is None) != (expected_labels == 0)
    ):
        raise ValueError("Step 601 failed the lineage, telemetry or delayed-label check")
    print(f"Verified 865 linked predictions, {expected_labels} mature labels.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    jobs = parser.add_subparsers(dest="job", required=True)
    train = jobs.add_parser("register")
    train.add_argument("--train", action="store_true")
    train.add_argument("--threads", type=int, default=Settings().threads)
    train.add_argument("--rounds", type=int, default=Settings().rounds)
    train.add_argument("--fp-cost", type=float, default=Costs().fp)
    train.add_argument("--fn-cost", type=float, default=Costs().fn)
    for action in ("approve", "promote", "rollback"):
        sub = jobs.add_parser(action)
        sub.add_argument("--actor", required=True)
        if action != "rollback":
            sub.add_argument("--version", required=True)
    watch = jobs.add_parser("monitor")
    watch.add_argument("--version")
    watch.add_argument("--verify-step-601", action="store_true")
    watch.add_argument("--start", type=int, default=601)
    watch.add_argument("--end", type=int, default=601)
    watch.add_argument("--as-of", type=int, default=601)
    watch.add_argument("--delay", type=int, default=24)
    for key, default in asdict(Limits()).items():
        watch.add_argument("--" + key.replace("_", "-"), type=float, default=default)
    args = parser.parse_args()
    engine = create_engine(database_url(), hide_parameters=True)
    try:
        if args.job == "monitor":
            monitor(engine, args)
            return
        with httpx.Client(
            base_url=os.environ["MLFLOW_TRACKING_URI"], timeout=60, trust_env=False
        ) as client:
            tracker = Tracker(client)
            if args.job == "register":
                candidate(engine, tracker, args)
            else:
                with engine.begin() as db:
                    target = release(
                        db, tracker, args.job, getattr(args, "version", None), args.actor
                    )
                print(f"Recorded {args.job} for {target}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
