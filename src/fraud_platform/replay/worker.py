"""One in-flight request, bounded retries and a checkpoint after each acknowledgement."""

import json
import math
import os
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile
from typing import Any, Protocol

import duckdb
import httpx

from fraud_platform.api.schemas import ReplayKey, Score
from fraud_platform.ingestion.validation import checksum
from fraud_platform.ml.data import RELEASE


class Client(Protocol):
    def post(self, url: str, *, json: dict[str, Any]) -> httpx.Response: ...


@dataclass(frozen=True)
class Window:
    start: int
    end: int
    model_version: str
    source: str = RELEASE

    def __post_init__(self) -> None:
        if not 1 <= self.start <= self.end <= 743:
            raise ValueError("Expected 1 <= start-step <= end-step <= 743")

    @property
    def name(self) -> str:
        return f"{self.model_version}-{self.start}-{self.end}"


type Position = tuple[int, int]


def keys(folder: Path, window: Window) -> Iterator[Position]:
    manifest = json.loads((folder / "manifest.json").read_text())
    path = folder / "keys.parquet"
    if manifest["source"] != window.source or manifest["sha256"] != checksum(path):
        raise ValueError("Replay source mismatch. Run make api to refresh the inputs.")
    with duckdb.connect(config={"threads": 1}) as db:
        cursor = db.execute(
            """
            SELECT step, source_row_id FROM read_parquet(?)
            WHERE step BETWEEN ? AND ? ORDER BY step, source_row_id
        """,
            [str(path), window.start, window.end],
        )
        while rows := cursor.fetchmany(2048):
            yield from rows


def publish(path: Path, data: dict[str, Any], *, shared: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(data, f, allow_nan=False, indent=2)
        f.write("\n")
        f.flush()
        if shared:
            os.fchmod(f.fileno(), 0o644)
        os.fsync(f.fileno())
    os.replace(f.name, path)


def resume(path: Path, window: Window) -> Position | None:
    if not path.exists():
        return None
    state = json.loads(path.read_text())
    if state["window"] != asdict(window):
        raise ValueError("Checkpoint belongs to another data, model or step range")
    key = ReplayKey.model_validate(state["last"])
    if key.model_version != window.model_version or not window.start <= key.step <= window.end:
        raise ValueError("Invalid checkpoint")
    return key.step, key.source_row_id


def submit(client: Client, key: ReplayKey, retries: int) -> tuple[Score, int]:
    for attempt in range(retries + 1):
        try:
            response = client.post("/api/v1/replay", json=key.model_dump())
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if attempt == retries or exc.response.status_code not in {429, 502, 503, 504}:
                raise
        except httpx.TransportError:
            if attempt == retries:
                raise
        else:
            score = Score.model_validate(response.json())
            if (
                score.model_version != key.model_version
                or score.scoring_context != "replay"
                or score.external_transaction_id != f"paysim-{key.source_row_id}"
            ):
                raise ValueError("Replay acknowledgement mismatch")
            return score, attempt
        time.sleep(min(0.25 * 2**attempt, 5.0))
    raise ValueError("Expected a non-negative retry count")


def timings(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    return {"median": median(values), "p95": sorted(values)[math.ceil(0.95 * len(values)) - 1]}


def run(
    client: Client,
    events: Iterable[Position],
    window: Window,
    checkpoint: Path,
    *,
    rate: float = 100,
    retries: int = 3,
    limit: int | None = None,
    restart: bool = False,
    paused: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    if (
        not math.isfinite(rate)
        or rate < 0
        or not 0 <= retries <= 10
        or (limit is not None and limit < 1)
    ):
        raise ValueError("Expected a non-negative rate, 0–10 retries and a positive limit")
    last = None if restart else resume(checkpoint, window)
    previous = None
    attempts = reused = alerts = 0
    requests: list[float] = []
    inference: list[float] = []
    started = next_start = 0.0
    complete = True
    for pos in events:
        step, ordinal = pos
        if not window.start <= step <= window.end or (previous is not None and pos <= previous):
            raise ValueError("Unordered or out-of-window payment")
        previous = pos
        if last is not None:
            if pos > last:
                raise ValueError("Checkpoint not found in replay source")
            if pos == last:
                last = None
            continue
        if paused() or (limit and len(requests) == limit):
            complete = False
            break
        key = ReplayKey(step=step, source_row_id=ordinal, model_version=window.model_version)
        while (wait := next_start - time.perf_counter()) > 0 and not paused():
            time.sleep(min(wait, 0.2))
        if paused():
            complete = False
            break
        before = time.perf_counter()
        if not requests:
            started = before
        next_start = before + 1 / rate if rate else before
        score, count = submit(client, key, retries)
        requests.append((time.perf_counter() - before) * 1000)
        if not score.reused:
            inference.append(score.inference_latency_ms)
        attempts += count
        reused += score.reused
        alerts += score.alert_created
        publish(checkpoint, {"window": asdict(window), "last": key.model_dump()})
    if previous is None or last is not None:
        raise ValueError("Empty range or missing checkpoint payment")
    elapsed = time.perf_counter() - started if requests else 0
    return {
        "window": asdict(window),
        "complete": complete,
        "rate_limit": rate,
        "acknowledged": len(requests),
        "new_predictions": len(inference),
        "reused": reused,
        "alerted_payments": alerts,
        "retries": attempts,
        "elapsed_seconds": elapsed,
        "payments_per_second": len(requests) / elapsed if elapsed else None,
        "request_ms": timings(requests),
        "new_model_ms": timings(inference),
    }
