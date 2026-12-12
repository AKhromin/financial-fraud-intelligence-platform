"""Small, per-process scoring window. No payment contents or identifiers."""

from collections import deque
from threading import Lock
from time import perf_counter
from typing import Any

from fraud_platform.replay.worker import timings


class Operations:
    def __init__(self, capacity: int = 1_000) -> None:
        self.lock = Lock()
        self.samples: deque[tuple[float, float, int, float | None]] = deque(maxlen=capacity)

    def record(self, start: float, status: int, database_ms: float | None) -> None:
        with self.lock:
            self.samples.append((start, perf_counter(), status, database_ms))

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            samples = list(self.samples)
        elapsed = samples[-1][1] - min(row[0] for row in samples) if samples else 0
        errors = sum(status >= 400 for _, _, status, _ in samples)
        return {
            "requests": len(samples),
            "errors": errors,
            "server_errors": sum(status >= 500 for _, _, status, _ in samples),
            "error_rate": errors / len(samples) if samples else None,
            "elapsed_seconds": elapsed,
            "requests_per_second": len(samples) / elapsed if elapsed else None,
            "request_ms": timings([(end - start) * 1000 for start, end, _, _ in samples]),
            "database_ms": timings([ms for _, _, _, ms in samples if ms is not None]),
        }
