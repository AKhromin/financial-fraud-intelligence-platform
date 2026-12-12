"""FastAPI contracts and real native inference, without a database or downloaded data."""

import asyncio
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from pydantic import ValidationError

from fraud_platform.analytics.snapshot import FEATURES
from fraud_platform.api.main import create_app
from fraud_platform.api.schemas import Payment, Review
from fraud_platform.api.scoring import Model, ModelError, Rule, encode
from fraud_platform.config import database_url
from fraud_platform.ml.features import ALL, GROUPS
from fraud_platform.ml.scoring import Policy


@pytest.mark.parametrize("value", [-1, True, 0.03, "0.001", "1e18", "NaN", "Infinity", None])
def test_money_is_exact(payment: dict[str, Any], value: object) -> None:
    assert Payment.model_validate(payment).amount == Decimal("25.00")
    with pytest.raises(ValidationError):
        Payment.model_validate({**payment, "amount": value})


@pytest.mark.parametrize(
    "field",
    [
        "is_fraud",
        "isFraud",
        "isFlaggedFraud",
        "newbalanceOrig",
        "destination_balance_after",
        "source_row_id",
        "model_version",
        "features",
        "threshold",
    ],
)
def test_reject_outcomes_and_internal_fields(payment: dict[str, Any], field: str) -> None:
    with pytest.raises(ValidationError):
        Payment.model_validate({**payment, field: 1})


def test_payment_and_review_validation(payment: dict[str, Any]) -> None:
    examples: list[dict[str, Any]] = [
        {"step": True},
        {"step": -1},
        {"step": 2**31},
        {"transaction_type": "MISSING"},
        {"external_transaction_id": " "},
        {"origin_account_id": "C2;drop"},
        {"destination_account_id": "M1", "destination_balance_before": 0},
    ]
    for invalid in examples:
        with pytest.raises(ValidationError):
            Payment.model_validate({**payment, **invalid})
    with pytest.raises(ValidationError):
        Review(status="CLOSED", reviewer=" ", note="test")


def test_no_fallback_to_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FFIP_DB_PASSWORD", "owner")
    monkeypatch.delenv("FFIP_API_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="FFIP_API_PASSWORD"):
        database_url(api=True)
    monkeypatch.setenv("FFIP_API_PASSWORD", "restricted")
    assert database_url(api=True).username == "ffip_api"
    assert database_url(api=True).password == "restricted"


def features() -> dict[str, Any]:
    return {
        **dict.fromkeys(FEATURES, 0),
        "transaction_type": "TRANSFER",
        "amount": Decimal("25.00"),
        "destination_balance_before": None,
        "destination_account_type": "MERCHANT",
        "is_new_recipient": True,
    }


def test_ordered_encoding_and_missing_values() -> None:
    x = encode(features(), "full")
    assert x.dtype == np.float32 and x.shape == (1, 34)
    assert x[0, ALL.index("type_TRANSFER")] == x[0, ALL.index("merchant")] == 1
    assert x[0, ALL.index("amount")] == 25
    assert np.isnan(x[0, ALL.index("destination_balance_before")])
    for group, names in GROUPS.items():
        np.testing.assert_equal(encode(features(), group), x[:, [ALL.index(k) for k in names]])
    with pytest.raises(ValueError, match="schema"):
        encode({**features(), "is_fraud": True}, "full")


def test_version_calibration_inclusive_cutoff_and_rules(model: Model, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="pinned"):
        Model.load(tmp_path, "wrong")
    with pytest.raises(ModelError):
        model.decide({"step": 1})
    decision = model.decide(features())
    assert decision.explanation and len(decision.explanation["terms"]) == 34
    expected = model.policy.predict(encode(features(), "full"))[0]
    assert decision.probability == expected
    for threshold, should_alert in [(expected, True), (None, False), (1.0, False)]:
        policy = Policy(model.policy.tree, model.policy.calibration, threshold)
        updated = replace(model, policy=policy).decide(features())
        assert (updated.explanation is not None) is should_alert
        assert updated.probability == expected
    rule = Rule("AMOUNT", 1, "amount", 25, True)
    assert rule.evidence(features()) == {"feature": "amount", "observed": 25, "minimum": 25}
    assert replace(rule, minimum=26).evidence(features()) is None
    assert replace(rule, enabled=False).evidence(features()) is None
    assert replace(rule, feature="destination_balance_before").evidence(features()) is None
    with pytest.raises(ValueError):
        replace(rule, feature="is_fraud")


@pytest.mark.parametrize("available", [True, False])
def test_explicit_failures_and_openapi(
    available: bool, model: Model, payment: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FFIP_API_PASSWORD", raising=False)
    monkeypatch.setenv("FFIP_MODEL_DIR", "/missing-policy")
    app = create_app(model=model if available else None)

    async def scenario() -> None:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/ready")).status_code == 503
            schema = (await client.get("/openapi.json")).json()
            assert "/api/v1/transactions" in schema["paths"]
            assert "/api/v1/alerts/{alert_id}" in schema["paths"]
            response = await client.post("/api/v1/transactions", json=payment)
            assert response.status_code == 503 and "fraud_probability" not in response.text
            expected = "database_unavailable" if available else "model_unavailable"
            assert response.json()["error"]["code"] == expected
            for endpoint in ("replay", "transactions"):
                result = await client.post(f"/api/v1/{endpoint}", json={**payment, "isFraud": 1})
                assert result.status_code == 422
                assert result.json()["error"]["code"] == "invalid_request"
            assert (await client.get("/api/v1/alerts?limit=101")).status_code == 422
            assert (await client.get("/unknown")).json()["error"]["code"] == "http_error"

    asyncio.run(scenario())


def test_approved_startup_is_pinned_and_never_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import MagicMock

    from conftest import trial
    from sqlalchemy import Engine

    from fraud_platform.api import repository
    from fraud_platform.ingestion.validation import checksum

    model, _, _ = trial(tmp_path)
    folder = tmp_path / model.version
    folder.mkdir()
    for file in ("model.txt", "policy.json"):
        (folder / file).write_bytes((tmp_path / file).read_bytes())
    hashes = {f"model/{file}": checksum(folder / file) for file in ("model.txt", "policy.json")}
    record: dict[str, Any] = {
        "model_version": model.version,
        "approver": "test",
        "action_id": 1,
        "hashes": hashes,
    }
    monkeypatch.setenv("FFIP_RELEASE_DIR", str(tmp_path))
    monkeypatch.setenv("FFIP_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("FFIP_MODEL_VERSION", model.version)
    monkeypatch.delenv("FFIP_RESEARCH_MODE", raising=False)
    monkeypatch.setattr(repository, "deployment", lambda _: dict(record) if record else None)
    monkeypatch.setattr(repository, "lineage", lambda *_: {"registry_version": 7})

    async def check(expected: int) -> None:
        app = create_app(engine=MagicMock(spec=Engine))
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://api"
            ) as client,
        ):
            path = "/api/v1/models/current"
            result = await client.get(path)
            assert result.status_code == expected
            if expected == 200:
                assert result.json()["deployment"] == "approved"
                record["action_id"] += 1
                assert (await client.get(path)).status_code == 503

    asyncio.run(check(200))
    record["approver"] = None
    asyncio.run(check(503))
    record["approver"] = "test"
    monkeypatch.setenv("FFIP_RESEARCH_MODE", "1")
    (folder / "policy.json").write_text("{}")
    asyncio.run(check(503))
    record.clear()
    monkeypatch.delenv("FFIP_RESEARCH_MODE")
    asyncio.run(check(503))
