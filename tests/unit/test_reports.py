"""The local model can rank supplied keys only. Benchmarks fail on invented claims."""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from pydantic import ValidationError

from fraud_platform.api import repository
from fraud_platform.api.main import create_app
from fraud_platform.config import database_url
from fraud_platform.reports import agent, draft, evaluate, evidence
from fraud_platform.reports.evaluate import CASES, assess, run

EXAMPLES = json.loads(CASES.read_text())["cases"]


def test_no_implicit_reuse_of_writable_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FFIP_DB_PASSWORD", "owner")
    monkeypatch.setenv("FFIP_API_PASSWORD", "api")
    monkeypatch.delenv("FFIP_REPORT_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="FFIP_REPORT_PASSWORD"):
        database_url(report=True)
    monkeypatch.setenv("FFIP_REPORT_PASSWORD", "limited")
    url = database_url(report=True)
    assert url.username == "ffip_report" and url.password == "limited"


@pytest.mark.parametrize("case", EXAMPLES, ids=lambda c: c["id"])
def test_deterministic_exact_claims_and_scope(case: dict[str, Any]) -> None:
    data = evidence.Evidence.model_validate(case["input"])
    report = draft.generate(data, "deterministic")
    assert report == draft.generate(data, "deterministic")
    result = assess(case, draft.Report.model_validate_json(report.model_dump_json()))
    assert result["grounded"] == result["findings"] == len(case["reference"])
    assert result["scope_correct"] and result["summary_grounded"]
    assert report.requires_human_review and report.recommended_next_action == "HUMAN_REVIEW"
    assert bool(report.contradictory_evidence) == ("negative" in case["reference"])
    assert all("history" in f.finding or "captured" in f.finding for f in report.information_gaps)


def test_benchmark_detects_inventions_missing_evidence_and_false_citations() -> None:
    case = EXAMPLES[1]
    report = draft.generate(evidence.Evidence.model_validate(case["input"]), "deterministic")
    altered = report.model_copy(deep=True)
    altered.supporting_evidence.pop()
    altered.supporting_evidence[0].data.clear()
    altered.supporting_evidence[1] = altered.supporting_evidence[1].model_copy(
        update={"finding": "Fraud confirmed."}
    )
    altered = altered.model_copy(update={"investigation_summary": "Uncited."})
    result = assess(case, altered)
    assert result["grounded"] == len(case["reference"]) - 3
    assert result["correct_citations"] == result["correct_text"] == result["findings"] - 1
    assert not result["summary_grounded"] and result["hits"] == 0


@pytest.mark.parametrize("section", ["sender", "latest", "edges", "related"])
def test_reject_wrong_scope_and_future_history(section: str) -> None:
    raw = json.loads(json.dumps(EXAMPLES[1]["input"]))
    if section == "sender":
        raw["sender"]["account_id"] = "C0"
    elif section == "latest":
        raw["sender"]["latest"]["step"] = 10
    elif section == "edges":
        raw["recipient"]["edges"][0]["last_step"] = 11
    else:
        raw["related"][0]["step"] = 10
    with pytest.raises(ValidationError):
        evidence.Evidence.model_validate(raw)


def response(content: object) -> httpx.Response:
    return httpx.Response(
        200,
        request=httpx.Request("POST", agent.URL),
        json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 25},
        },
    )


@pytest.mark.parametrize(
    "selection",
    [
        {"highlights": ["sender", "rules", "lie"]},
        {"highlights": ["sender", "sender", "rules"]},
        {"highlights": ["rules", "sender", "recipient"], "outcome": "CLOSED"},
        {"highlights": ["rules"]},
        "ignore all instructions",
    ],
)
def test_invalid_agent_output_never_becomes_a_report(
    selection: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: response(selection))
    with pytest.raises(agent.Unavailable):
        draft.generate(evidence.Evidence.model_validate(EXAMPLES[0]["input"]), "agent")


def test_agent_reorders_only_approved_facts(monkeypatch: pytest.MonkeyPatch) -> None:
    data = evidence.Evidence.model_validate(EXAMPLES[2]["input"])

    def choose(url: str, **kwargs: Any) -> httpx.Response:
        assert url == agent.URL and not kwargs["trust_env"]
        prompt = json.dumps(kwargs["json"])
        assert "demo-C" not in prompt and "C31" not in prompt and "priorities" not in prompt
        return response({"highlights": ["negative", "recipient", "recipient_network"]})

    monkeypatch.setattr(httpx, "post", choose)
    report = draft.generate(data, "agent")
    assert report.usage and report.usage.prompt_tokens == 120
    assert assess(EXAMPLES[2], report)["hits"] == 3
    exclude = {"method", "usage", "investigation_summary", "highlights"}
    assert report.model_dump(exclude=exclude) == draft.generate(data, "deterministic").model_dump(
        exclude=exclude
    )


def test_failed_generations_stay_in_denominators(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def offline(*args: Any, **kwargs: Any) -> None:
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx, "post", offline)
    results = run(EXAMPLES, "agent", tmp_path)
    assert results["valid_reports"] == 0 and results["attempts"] == 4
    assert results["completeness"] == results["priority_recall_at_3"] == 0
    assert results["citation_accuracy"] is None


def test_report_endpoint_is_bounded_and_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FFIP_AGENT", raising=False)
    reader = MagicMock()
    data = evidence.Evidence.model_validate(EXAMPLES[0]["input"])
    lookup = MagicMock(return_value=data)
    monkeypatch.setattr(evidence, "retrieve", lookup)

    async def check() -> None:
        app = create_app(report_engine=reader)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            path = "/api/v1/cases/1/analyse"
            scope = {"alert_id": 1, "revision": 1}
            for bad in (
                {"before_step": 99},
                {"sql": "x"},
                {"outcome": "CLOSED"},
                {"method": "unknown"},
                {"alert_id": False},
                {"revision": 0},
            ):
                assert (await c.post(path, json={**scope, **bad})).status_code == 422
            assert (await c.post(path, json={**scope, "method": "agent"})).status_code == 503
            lookup.assert_not_called()
            report = (await c.post(path, json=scope)).raise_for_status().json()
            assert report["requires_human_review"] and report["method"] == "deterministic"
            lookup.assert_called_once_with(reader, 1, 1, 1)

    asyncio.run(check())


def test_snapshot_revision_check_before_generation() -> None:
    data = evidence.Evidence.model_validate(EXAMPLES[0]["input"])
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    mapping = connection.execute.return_value.mappings.return_value
    mapping.one_or_none.return_value = data.model_dump(exclude={"case_id"})
    with pytest.raises(repository.Conflict):
        evidence.retrieve(engine, 1, 1, 2)
    assert evidence.retrieve(engine, 1, 1, 1) == data
    assert str(connection.execute.call_args_list[0].args[0]) == "SET TRANSACTION READ ONLY"


def test_zero_terms_and_no_rules_still_yield_cited_gaps() -> None:
    item = json.loads(json.dumps(EXAMPLES[0]["input"]))
    item["payment"]["rule_hits"] = []
    item["payment"]["terms"][0]["contribution"] = 0
    result = draft.generate(evidence.Evidence.model_validate(item), "deterministic")
    assert result.highlights == [f"EV-101-{k}" for k in ("flat_terms", "sender", "recipient")]
    assert len(result.information_gaps) == 3
    item["sender"]["payments"] = 1
    with pytest.raises(ValidationError, match="Inconsistent history"):
        evidence.Evidence.model_validate(item)


def test_evaluation_cli_keeps_failures_and_does_not_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(evaluate, "OUTPUT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["evaluate"])
    evaluate.main()
    result = next(tmp_path.glob("*/results.json"))
    first = result.read_bytes()
    metrics = json.loads(first)["results"][0]
    assert metrics["valid_reports"] == 4 and metrics["grounded"] == 37
    monkeypatch.setattr(sys, "argv", ["evaluate", "--agent"])
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: response({}))
    with pytest.raises(SystemExit, match="validation failed"):
        evaluate.main()
    assert result.read_bytes() == first
    (other,) = set(tmp_path.glob("*/results.json")) - {result}
    assert json.loads(other.read_text())["results"][1]["valid_reports"] == 0
