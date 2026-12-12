"""Offline validation of graph metrics, analyst inputs and report selection."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from fraud_platform.api.main import create_app
from fraud_platform.investigations.accounts import describe_graph
from fraud_platform.investigations.cases import OpenCase, UpdateCase
from fraud_platform.investigations.dashboard import monitoring

NOTE = {"note": "Reviewed evidence", "reviewer": "Analyst"}


def test_directed_subgraph_has_distinct_distances_and_components() -> None:
    edges = [
        {"origin_account_id": a, "destination_account_id": b}
        for a, b in [("C1", "C2"), ("C2", "C1"), ("C2", "C3")]
    ]
    graph = describe_graph("C1", edges)
    root, bridge, end = graph["nodes"]
    assert graph["strong_components"] == 2
    assert root["strong_component"] == bridge["strong_component"] != end["strong_component"]
    assert bridge["in_degree"] == 1 and bridge["out_degree"] == 2
    assert bridge["betweenness"] == 0.5
    assert root["reciprocal_connections"] == 1 and end["reciprocal_connections"] == 0
    assert [n["distance"] for n in graph["nodes"]] == [0, 1, 2]
    assert describe_graph("M8", [])["nodes"][0]["distance"] == 0


@pytest.mark.parametrize(
    "invalid",
    [
        {"title": " "},
        {"reviewer": "\x00"},
        {"note": "  "},
        {"alert_ids": []},
        {"alert_ids": [3, 3]},
        {"alert_ids": [False]},
        {"alert_ids": list(range(1, 23))},
        {"snapshot": {"risk": 100}},
        {"outcome": "SUSPICIOUS"},
        {"account_evidence": {"alert_id": 1, "account_id": "C1", "before_step": 999}},
    ],
)
def test_opening_requires_named_findings_and_distinct_alerts(invalid: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        OpenCase.model_validate({**NOTE, "title": "Review", "alert_ids": [1], **invalid})


@pytest.mark.parametrize(
    "invalid",
    [
        {"revision": 0},
        {"revision": True},
        {"status": "CLOSED"},
        {"outcome": "FALSE_POSITIVE"},
        {"status": "CLOSED", "outcome": "CONFIRMED_FRAUD"},
    ],
)
def test_case_outcomes_are_human_assessments(invalid: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        UpdateCase.model_validate({**NOTE, "revision": 1, "status": "IN_REVIEW", **invalid})


def test_invalid_investigation_requests_never_reach_database() -> None:
    async def check() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://api/api/v1/"
        ) as client:
            for path in (
                "accounts/C1",
                "accounts/C1?before_step=-1",
                "accounts/@bad?before_step=2",
                "accounts/C1/activity?before_step=0&limit=101",
                "accounts/C1/network?before_step=3&hops=3",
                "accounts/C1/network?before_step=3&fanout=7",
                "alerts?sort=arbitrary",
                "transactions?q=%00",
                "cases?alert_id=0",
            ):
                response = await client.get(path)
                assert response.status_code == 422, path
                assert response.json()["error"]["code"] == "invalid_request"

    asyncio.run(check())


def test_dashboard_selects_only_matching_aggregate_report(tmp_path: Path) -> None:
    lineage = {"run_id": "good", "registry_version": 1}
    version = "wp4-example"
    for clock in (601, 625, 650):
        payload = {
            **lineage,
            "model_version": version,
            "window": {"as_of": clock},
            "labelled": 0,
            "pending": 865,
            "total_variation": {},
            "performance": None,
            "warnings": [],
            "reference": {"private": True},
        }
        if clock == 650:
            payload["run_id"] = "different"
        (tmp_path / f"{version}-601-601-asof-{clock}-delay-24.json").write_text(json.dumps(payload))
    (tmp_path / f"{version}-601-601-asof-700-delay-24.json").write_text("{")
    assert monitoring(version, None, tmp_path) is None
    assert monitoring(version, {**lineage, "registry_version": 2}, tmp_path) is None
    report = monitoring(version, lineage, tmp_path)
    assert report and report["window"]["as_of"] == 625 and "reference" not in report
