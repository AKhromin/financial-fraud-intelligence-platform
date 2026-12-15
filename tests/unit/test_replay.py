"""Checkpoint, pacing, idempotent retry and output accounting tests."""

import json
import stat
import time
from pathlib import Path
from typing import Any

import duckdb
import httpx
import pytest

from fraud_platform.api.scoring import DEFAULT_VERSION
from fraud_platform.ingestion.validation import checksum
from fraud_platform.replay import worker
from fraud_platform.replay.worker import Window, keys, resume, run

WINDOW = Window(601, 602, DEFAULT_VERSION)
EVENTS = [(601, 5), (601, 6), (602, 7)]


def response(ordinal: int, reused: bool = False) -> dict[str, Any]:
    return {
        "model_version": DEFAULT_VERSION,
        "external_transaction_id": f"paysim-{ordinal}",
        "scoring_context": "replay",
        "transaction_id": ordinal,
        "prediction_id": ordinal,
        "fraud_probability": 0.5,
        "risk_score": 50,
        "risk_level": "HIGH",
        "alert_created": True,
        "alert_id": ordinal,
        "rule_hits": [],
        "inference_latency_ms": 1,
        "reused": reused,
    }


def test_only_explicitly_shared_reports_are_readable_by_other_users(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    worker.publish(path, {"pending": 4})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    worker.publish(path, {"pending": 2}, shared=True)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    assert json.loads(path.read_text()) == {"pending": 2}


def test_order_and_integrity(tmp_path: Path) -> None:
    path = tmp_path / "keys.parquet"
    with duckdb.connect() as db:
        db.sql("""
            SELECT * FROM (VALUES (602,7),(601,6),(601,5),(603,8)) AS t(step,source_row_id)
        """).write_parquet(str(path))
    worker.publish(tmp_path / "manifest.json", {"source": WINDOW.source, "sha256": checksum(path)})
    assert list(keys(tmp_path, WINDOW)) == EVENTS
    path.write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="source mismatch"):
        list(keys(tmp_path, WINDOW))


def test_pause_resume_restart_and_rate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [10.0]
    calls: list[tuple[int, float]] = []

    def advance(seconds: float) -> None:
        now[0] += seconds

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert set(body) == {"step", "source_row_id", "model_version"}
        row = body["source_row_id"]
        calls.append((row, now[0]))
        advance(0.01)
        return httpx.Response(200, json=response(row, len(calls) > 3))

    monkeypatch.setattr(time, "perf_counter", lambda: now[0])
    monkeypatch.setattr(time, "sleep", advance)
    path = tmp_path / "position.json"
    with httpx.Client(transport=httpx.MockTransport(handle), base_url="http://api") as client:
        first = run(client, EVENTS, WINDOW, path, rate=5, limit=2)
        assert first["new_predictions"] == 2 and not first["complete"]
        assert calls[1][1] - calls[0][1] == pytest.approx(0.2)
        assert resume(path, WINDOW) == (601, 6)
        with pytest.raises(ValueError, match="another"):
            resume(path, Window(601, 603, DEFAULT_VERSION))
        result = run(client, EVENTS, WINDOW, path)
        assert result["complete"] and result["acknowledged"] == 1
        assert [i for i, _ in calls] == [5, 6, 7]
        assert run(client, EVENTS, WINDOW, path)["acknowledged"] == 0
        repeat = run(
            client, EVENTS, WINDOW, path, restart=True, rate=0, paused=lambda: len(calls) > 3
        )
        assert repeat["reused"] == 1 and repeat["new_model_ms"] is None
        assert not repeat["complete"]
        with pytest.raises(ValueError, match="Checkpoint"):
            run(client, EVENTS[1:], WINDOW, path)


def test_failure_does_not_advance_and_lost_response_retries_same_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        row = json.loads(request.content)["source_row_id"]
        seen.append(row)
        if len(seen) == 1:
            raise httpx.ReadTimeout("lost response")
        if len(seen) == 2:
            return httpx.Response(503)
        if row == 6:
            return httpx.Response(409)
        return httpx.Response(200, json=response(row, reused=True))

    monkeypatch.setattr(time, "sleep", lambda _: None)
    path = tmp_path / "checkpoint.json"
    with (
        httpx.Client(transport=httpx.MockTransport(handle), base_url="http://api") as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        run(client, EVENTS, WINDOW, path, rate=0)
    assert seen == [5, 5, 5, 6] and resume(path, WINDOW) == (601, 5)


def test_corrupt_acknowledgement_is_not_checkpointed(tmp_path: Path) -> None:
    path = tmp_path / "checkpoint.json"
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=response(12)))
    with httpx.Client(transport=transport, base_url="http://api") as client:
        with pytest.raises(ValueError, match="acknowledgement"):
            run(client, EVENTS, WINDOW, path)
        for rate in (-1, float("inf"), float("nan")):
            with pytest.raises(ValueError, match="rate"):
                run(client, EVENTS, WINDOW, path, rate=rate)
    assert not path.exists()
    with pytest.raises(ValueError, match="start-step"):
        Window(602, 601, DEFAULT_VERSION)
