"""Profile PaySim or train, freeze and evaluate a WP4 research candidate."""

import argparse
import json
from pathlib import Path

import duckdb

from fraud_platform.ingestion.acquire import DEFAULT_CSV
from fraud_platform.ml.data import DEFAULT_FOLDER, inspect_release
from fraud_platform.ml.experiment import Settings, run
from fraud_platform.ml.metrics import Costs
from fraud_platform.ml.scoring import write_json


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=("profile", "train"))
    parser.add_argument("--source", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--folder", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument("--output", type=Path, default=Path("artifacts/wp4"))
    defaults = Settings()
    parser.add_argument("--threads", type=int, default=defaults.threads)
    parser.add_argument("--k", type=int, default=defaults.k)
    parser.add_argument("--repeats", type=int, default=defaults.repeats)
    parser.add_argument("--fp-cost", type=float, default=defaults.costs.fp)
    parser.add_argument("--fn-cost", type=float, default=defaults.costs.fn)
    args = parser.parse_args()
    if not args.source.is_file() or not (args.folder / "manifest.json").is_file():
        parser.error("Expected the original PaySim CSV and full WP3 snapshot. See make wp3.")
    if args.job == "profile":
        with duckdb.connect() as db:
            info = inspect_release(db, args.source, args.folder)
        args.output.mkdir(parents=True, exist_ok=True)
        write_json(args.output / "profile.json", info)
        print(json.dumps(info["splits"], indent=2))
        return
    settings = Settings(Costs(args.fp_cost, args.fn_cost), args.k, args.threads, args.repeats)
    path = run(args.source, args.folder, args.output, settings)
    result = json.loads((path / "report.json").read_text(encoding="utf-8"))
    print(json.dumps(result["test"]["policy"], indent=2))
    print(f"Saved research candidate, report, explanations and model card in {path}")


if __name__ == "__main__":
    main()
