"""Command-line interface for dataset acquisition, inspection and loading."""

import argparse
import json
import logging
from pathlib import Path
from time import perf_counter

import psycopg

from fraud_platform.database import connect
from fraud_platform.ingestion.acquire import DEFAULT_CSV, prepare, provenance
from fraud_platform.ingestion.loader import ingest
from fraud_platform.ingestion.validation import Quality, checksum, records


def inspect_csv(path: Path, limit: int | None, full: bool) -> dict[str, object]:
    start = perf_counter()
    source, expected = provenance(path)
    digest = checksum(path)
    if expected and expected != digest:
        raise ValueError("PaySim CSV no longer matches its manifest")
    quality = Quality()
    for _, entry in records(path, limit):
        quality.observe(entry)
    quality.verify(full=full)
    if checksum(path) != digest:
        raise ValueError("Source changed during inspection")
    return {
        "source": source,
        "sha256": digest,
        **quality.report(),
        "elapsed_seconds": round(perf_counter() - start, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="FFIP PaySim importer")
    commands = parser.add_subparsers(dest="action", required=True)
    download = commands.add_parser("download", help="download or import a local Kaggle archive")
    download.add_argument("--input", type=Path, help="existing PaySim ZIP or CSV")
    for action in ("inspect", "load"):
        sub = commands.add_parser(action)
        sub.add_argument("csv", nargs="?", type=Path, default=DEFAULT_CSV)
        bounds = sub.add_mutually_exclusive_group()
        bounds.add_argument("--limit", type=int, help="read the first N physical data rows")
        bounds.add_argument("--expect-full", action="store_true", help="require PaySim v2 totals")
        if action == "load":
            sub.add_argument(
                "--expect-repeat", action="store_true", help="fail if any transaction is new"
            )

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        result: object
        if args.action == "download":
            result = prepare(DEFAULT_CSV, args.input)
        elif args.action == "inspect":
            result = inspect_csv(args.csv, args.limit, args.expect_full)
        else:
            source, expected = provenance(args.csv)
            with connect() as db:
                result = ingest(
                    db,
                    args.csv,
                    limit=args.limit,
                    source=source,
                    expected_sha256=expected,
                    expect_full=args.expect_full,
                    expect_repeat=args.expect_repeat,
                )
        print(json.dumps(result, indent=2, sort_keys=True))
    except (ValueError, KeyError, OSError, RuntimeError, psycopg.Error) as exc:
        parser.exit(1, f"PaySim {args.action} failed: {exc}\n")


if __name__ == "__main__":
    main()
