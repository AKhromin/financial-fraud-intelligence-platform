"""Run a WP3 research job from a fresh database connection."""

import argparse
from pathlib import Path

from fraud_platform.analytics.benchmark import benchmark
from fraud_platform.analytics.snapshot import export_snapshot
from fraud_platform.analytics.verify import verify_snapshot
from fraud_platform.database import connect
from fraud_platform.ingestion.acquire import DEFAULT_CSV
from fraud_platform.ingestion.validation import checksum


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    jobs = parser.add_subparsers(dest="job", required=True)
    export = jobs.add_parser("export", help="write a versioned Parquet snapshot")
    export.add_argument("--output", type=Path, default=Path("data/processed"))
    bench = jobs.add_parser("benchmark", help="compare PostgreSQL and DuckDB on matched rows")
    bench.add_argument("--output", type=Path, default=Path("artifacts/wp3"))
    bench.add_argument("--repeats", type=int, default=3)
    verify = jobs.add_parser("verify", help="compare a full export with the original PaySim CSV")
    verify.add_argument("--source", type=Path, default=DEFAULT_CSV)
    verify.add_argument("--folder", type=Path)
    args = parser.parse_args()
    if args.job == "verify":
        folder = args.folder or Path("data/processed") / f"v1-{checksum(args.source)}-6362620"
        verify_snapshot(args.source, folder)
        print(f"Verified transaction facts and history against the CSV for {folder}")
        return
    with connect() as db:
        if args.job == "export":
            result = export_snapshot(db, args.output)
        else:
            result = benchmark(db, args.output, args.repeats)
    print(f"Verified {args.job} at {result}")


if __name__ == "__main__":
    main()
