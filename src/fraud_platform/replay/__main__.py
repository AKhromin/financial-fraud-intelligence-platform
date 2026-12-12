"""Replay via HTTP. Ctrl-C pauses after the current in-flight request."""

import argparse
import json
import os
import signal
from pathlib import Path
from threading import Event
from types import FrameType

import httpx

from fraud_platform.replay.worker import Window, keys, publish, run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-step", type=int, default=601)
    parser.add_argument("--end-step", type=int, default=601)
    parser.add_argument("--transactions-per-second", type=float, default=100, help="0 for uncapped")
    parser.add_argument("--limit", type=int, help="Pause after this many acknowledgements")
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--restart", action="store_true", help="Ignore the saved position")
    parser.add_argument("--url", default=os.getenv("FFIP_API_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--input", type=Path, default=Path("artifacts/wp5/input"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/wp5/replay"))
    args = parser.parse_args()
    stop = Event()

    def pause(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGINT, pause)
    signal.signal(signal.SIGTERM, pause)
    with httpx.Client(base_url=args.url, timeout=20, trust_env=False) as client:
        ready = client.get("/ready").raise_for_status().json()
        source = json.loads((args.input / "manifest.json").read_text())["source"]
        window = Window(args.start_step, args.end_step, ready["model_version"], source)
        checkpoint = args.output / f"{window.name}.checkpoint.json"
        result = run(
            client,
            keys(args.input, window),
            window,
            checkpoint,
            rate=args.transactions_per_second,
            retries=args.retries,
            limit=args.limit,
            restart=args.restart,
            paused=stop.is_set,
        )
    publish(args.output / f"{window.name}.report.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
