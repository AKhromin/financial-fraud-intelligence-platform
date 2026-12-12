"""MLflow REST client for a local, artifact-proxy tracking server."""

import contextlib
import hashlib
import json
import re
from collections.abc import Iterator
from pathlib import Path
from time import time_ns
from typing import Any

import httpx

NAME = "ffip-paysim"
API = "/api/2.0/mlflow/"


def now_ms() -> int:
    return time_ns() // 1_000_000


def location(info: dict[str, Any]) -> str:
    path = f"{info['experiment_id']}/{info['run_id']}/artifacts"
    if not re.fullmatch(r"\d+/[0-9a-f]{32}/artifacts", path) or (
        info["artifact_uri"] != f"mlflow-artifacts:/{path}"
    ):
        raise ValueError("Expected an MLflow-proxied run artifact directory")
    return f"/api/2.0/mlflow-artifacts/artifacts/{path}"


class Tracker:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def post(self, resource: str, **body: Any) -> dict[str, Any]:
        response = self.client.post(API + resource, json=body)
        return dict(response.raise_for_status().json())

    def experiment(self) -> str:
        response = self.client.get(
            API + "experiments/get-by-name", params={"experiment_name": NAME}
        )
        if response.is_error and response.json().get("error_code") == "RESOURCE_DOES_NOT_EXIST":
            return str(self.post("experiments/create", name=NAME)["experiment_id"])
        return str(response.raise_for_status().json()["experiment"]["experiment_id"])

    @contextlib.contextmanager
    def run(self, commit: str, job: str) -> Iterator[dict[str, Any]]:
        info = self.post(
            "runs/create",
            experiment_id=self.experiment(),
            start_time=now_ms(),
            run_name=f"{job}-{commit[:8]}",
            tags=[{"key": "mlflow.source.git.commit", "value": commit}],
        )["run"]["info"]
        try:
            yield info
        except Exception:
            # Preserve the original failure even if the server has gone away.
            with contextlib.suppress(httpx.HTTPError):
                self.post("runs/update", run_id=info["run_id"], status="FAILED", end_time=now_ms())
            raise
        self.post("runs/update", run_id=info["run_id"], status="FINISHED", end_time=now_ms())

    def stage(self, info: dict[str, Any], stage: str) -> None:
        print(stage, flush=True)
        self.post("runs/set-tag", run_id=info["run_id"], key=f"stage.{stage}", value="passed")

    def log(
        self,
        info: dict[str, Any],
        report: dict[str, Any],
        provenance: dict[str, Any],
        files: dict[str, Path],
    ) -> dict[str, str]:
        selected = report["selected"]
        params = {
            **provenance,
            **report["settings"],
            "model_version": report["version"],
            "selected": selected,
            "threshold": report["threshold_period"]["policy"]["threshold"],
            **{f"estimator.{k}": v for k, v in report["selection"][selected]["params"].items()},
            **{f"calibration.{k}": v for k, v in report["calibration"].items()},
            **{f"environment.{k}": v for k, v in report["environment"].items()},
        }
        metrics = {
            f"{section}.{key}": value
            for section in ("threshold_period", "test")
            for key, value in report[section]["policy"].items()
            if value is not None
        }
        metrics.update(
            {
                f"selection.{key}.ap": item["average_precision"]
                for key, item in report["selection"].items()
            }
        )
        self.post(
            "runs/log-batch",
            run_id=info["run_id"],
            params=[{"key": k, "value": str(v)} for k, v in params.items()],
            metrics=[{"key": k, "value": v, "timestamp": now_ms()} for k, v in metrics.items()],
        )
        hashes = {}
        for name, path in files.items():
            data = path.read_bytes()
            self.client.put(
                f"{location(info)}/{name}",
                content=data,
                headers={"Content-Type": "application/octet-stream"},
            ).raise_for_status()
            hashes[name] = hashlib.sha256(data).hexdigest()
        return hashes

    def register(self, info: dict[str, Any], version: str) -> int:
        created = self.client.post(API + "registered-models/create", json={"name": NAME})
        if created.is_error and created.json().get("error_code") != "RESOURCE_ALREADY_EXISTS":
            created.raise_for_status()
        item = self.post(
            "model-versions/create",
            name=NAME,
            source=info["artifact_uri"] + "/model",
            run_id=info["run_id"],
            tags=[{"key": "ffip.policy", "value": version}],
        )["model_version"]
        return int(item["version"])

    def fetch(
        self, run_id: str, number: int, hashes: dict[str, str], folder: Path
    ) -> dict[str, Any]:
        """Do not follow a mutable alias or an arbitrary model source URL."""
        info = (
            self.client.get(API + "runs/get", params={"run_id": run_id})
            .raise_for_status()
            .json()["run"]["info"]
        )
        item = (
            self.client.get(
                API + "model-versions/get", params={"name": NAME, "version": str(number)}
            )
            .raise_for_status()
            .json()["model_version"]
        )
        if (
            info["run_id"] != run_id
            or info["status"] != "FINISHED"
            or info["lifecycle_stage"] != "active"
            or item["run_id"] != run_id
            or item["status"] != "READY"
            or int(item["version"]) != number
            or item["name"] != NAME
            or item["source"] != info["artifact_uri"] + "/model"
        ):
            raise ValueError("Registry version does not match the finished run")
        prefix = location(info)

        def verified(name: str) -> bytes:
            data = self.client.get(f"{prefix}/{name}").raise_for_status().content
            if hashlib.sha256(data).hexdigest() != hashes[name]:
                raise ValueError(f"Artifact digest mismatch for {name}")
            return data

        policy = verified("model/policy.json")
        filename = json.loads(policy)["model"]
        if filename not in {"model.txt", "model.ubj"}:
            raise ValueError("Unexpected native model name")
        (folder / "policy.json").write_bytes(policy)
        (folder / filename).write_bytes(verified(f"model/{filename}"))
        return dict(json.loads(verified("report.json")))
