import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import trial

from fraud_platform.lifecycle.tracking import NAME, Tracker, location
from fraud_platform.lifecycle.validation import load_release, provenance, quality


class TrackingServer:
    """Minimal HTTP contract double. CI repeats registry operations against a real server."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.params: dict[str, str] = {}
        self.metrics: dict[str, float] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.versions: dict[int, dict[str, Any]] = {}

    def respond(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/mlflow-artifacts/" in path:
            if request.method == "PUT":
                self.files[path] = request.content
            return httpx.Response(200, content=self.files[path])
        body = json.loads(request.content) if request.content else {}
        if path.endswith("experiments/get-by-name"):
            if not self.runs:
                return httpx.Response(404, json={"error_code": "RESOURCE_DOES_NOT_EXIST"})
            return httpx.Response(200, json={"experiment": {"experiment_id": "1"}})
        if path.endswith("experiments/create"):
            assert body["name"] == NAME
            return httpx.Response(200, json={"experiment_id": "1"})
        if path.endswith("runs/create"):
            run_id = f"{len(self.runs) + 1:032x}"
            self.runs[run_id] = {
                "run_id": run_id,
                "experiment_id": body["experiment_id"],
                "status": "RUNNING",
                "lifecycle_stage": "active",
                "artifact_uri": f"mlflow-artifacts:/1/{run_id}/artifacts",
            }
            return httpx.Response(200, json={"run": {"info": self.runs[run_id]}})
        if path.endswith("runs/log-batch"):
            self.params = {x["key"]: x["value"] for x in body["params"]}
            self.metrics = {x["key"]: x["value"] for x in body["metrics"]}
        elif path.endswith("runs/update"):
            self.runs[body["run_id"]]["status"] = body["status"]
        elif path.endswith("runs/get"):
            info = self.runs[request.url.params["run_id"]]
            return httpx.Response(200, json={"run": {"info": info}})
        elif path.endswith("registered-models/create"):
            if self.versions:
                return httpx.Response(400, json={"error_code": "RESOURCE_ALREADY_EXISTS"})
        elif path.endswith("model-versions/create"):
            number = len(self.versions) + 1
            self.versions[number] = {**body, "version": str(number), "status": "READY"}
            return httpx.Response(200, json={"model_version": self.versions[number]})
        elif path.endswith("model-versions/get"):
            version = self.versions[int(request.url.params["version"])]
            return httpx.Response(200, json={"model_version": version})
        else:
            assert path.endswith("runs/set-tag"), path
        return httpx.Response(200, json={})


def test_tracking_registration_and_integrity(tmp_path: Path) -> None:
    server = TrackingServer()
    commit = "c" * 40
    with httpx.Client(
        base_url="http://mlflow", transport=httpx.MockTransport(server.respond)
    ) as http:
        tracker = Tracker(http)
        model, results, _ = trial(tmp_path)
        with tracker.run(commit, "train") as info:
            origin = provenance(results, commit, False, True)
            tracker.stage(info, "validation")
            hashes = tracker.log(
                info,
                results,
                origin,
                {
                    "model/policy.json": tmp_path / "policy.json",
                    "model/model.txt": tmp_path / "model.txt",
                    "report.json": tmp_path / "report.json",
                },
            )
        assert server.params["git_commit"] == commit
        assert server.params["model_version"] == model.version
        assert server.params["estimator.scale_pos_weight"] == "1.0"
        assert "threshold_period.brier" in server.metrics and "test.recall" in server.metrics
        number = tracker.register(info, model.version)
        target = tmp_path / "verified"
        target.mkdir()
        saved = tracker.fetch(info["run_id"], number, hashes, target)
        quality(load_release(target, model.version, hashes), saved)
        (target / "model.txt").write_text("broken")
        with pytest.raises(ValueError, match="digest"):
            load_release(target, model.version, hashes)
        server.files[location(info) + "/model/policy.json"] = b"{}"
        with pytest.raises(ValueError, match="digest"):
            tracker.fetch(info["run_id"], number, hashes, target)
        server.versions[number]["run_id"] = "1" * 32
        with pytest.raises(ValueError, match="Registry"):
            tracker.fetch(info["run_id"], number, hashes, target)
        with pytest.raises(ValueError, match="proxied"):
            location({**info, "artifact_uri": "file:///tmp/wrong"})
        with pytest.raises(RuntimeError), tracker.run(commit, "train") as failed:
            raise RuntimeError("aborted")
        assert server.runs[failed["run_id"]]["status"] == "FAILED"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("threshold", None),
        ("threshold", -1),
        ("average_precision", 0.1),
        ("average_precision", float("nan")),
        ("brier", 0.8),
        ("cost", 10**9),
    ],
)
def test_quality_gate(tmp_path: Path, field: str, value: float | None) -> None:
    model, results, _ = trial(tmp_path)
    quality(model, results)
    results["threshold_period"]["policy"][field] = value
    with pytest.raises(ValueError, match="quality"):
        quality(model, results)


def test_bad_calibration_or_training_identity(tmp_path: Path) -> None:
    model, results, _ = trial(tmp_path)
    results["calibration"]["slope"] = -1.0
    with pytest.raises(ValueError, match="calibration"):
        quality(model, results)
    with pytest.raises(ValueError, match="revision"):
        provenance(results, "", False, False)
