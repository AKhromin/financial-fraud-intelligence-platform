"""HTTP through PostgreSQL. The outer test transaction always rolls back."""

import asyncio
import os
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import ProgrammingError, SQLAlchemyError

from fraud_platform.api import repository, service
from fraud_platform.api.main import create_app, pool
from fraud_platform.api.schemas import Payment, ReplayKey
from fraud_platform.api.scoring import Model
from fraud_platform.config import database_url
from fraud_platform.ingestion.loader import ingest
from fraud_platform.investigations import accounts

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("FFIP_INTEGRATION") != "1", reason="Requires make verify"),
]


@pytest.fixture
def engine() -> Iterator[Engine]:
    api = pool()
    try:
        yield api
    finally:
        api.dispose()


def test_runtime_access_is_limited(engine: Engine) -> None:
    with engine.connect() as db:
        assert db.execute(text("SELECT current_user")).scalar_one() == "ffip_api"
        for table in (
            "staging.paysim_transactions",
            "ml.transaction_labels",
            "ml.candidates",
            "audit.model_actions",
            "audit.pipeline_runs",
            "core.transactions",
            "core.accounts",
            "analytics.features_v1",
        ):
            with pytest.raises(ProgrammingError), db.begin_nested():
                db.execute(text(f"SELECT * FROM {table} LIMIT 0"))
        for table in (
            "fraud.rules",
            "ml.predictions",
            "core.scoring_transactions",
            "audit.model_actions",
            "ml.candidates",
        ):
            with pytest.raises(ProgrammingError), db.begin_nested():
                db.execute(text(f"DELETE FROM {table} WHERE false"))


def test_ingest_replay_and_history_isolation(sample_csv: Path, model: Model) -> None:
    owner = create_engine(database_url())
    try:
        with owner.connect() as db:
            # Open the outer transaction before the loader starts its own savepoints.
            assert db.execute(text("SELECT count(*) FROM core.transactions")).scalar_one() == 0
            driver = db.connection.driver_connection
            assert isinstance(driver, psycopg.Connection)
            ingest(driver, sample_csv)
            payload = Payment(
                external_transaction_id="manual",
                step=2,
                transaction_type="CASH_OUT",
                origin_account_id="C1",
                destination_account_id="M9",
                amount=Decimal("90"),
                origin_balance_before=Decimal("100"),
            )
            service.score(db, model, payload)
            key = ReplayKey(step=3, source_row_id=5, model_version=model.version)
            scored = service.score(db, model, key)
            assert scored.alert_created and scored.alert_id
            detail = repository.detail(db, scored.transaction_id, alert=False)
            assert detail["features"]["outgoing_count_24h"] == 2
            assert detail["features"]["prior_counterparty_count"] == 1
            assert detail["features"]["destination_balance_before"] is None
            assert detail["model_version"] == model.version
            before = accounts.profile(db, "C1", 3, "replay")
            assert before["payments"] == 2 and before["amount_sent"] == "42.50"
            assert accounts.profile(db, "C1", 3, "api")["amount_sent"] == "132.50"
            graph = accounts.network(db, "M9", 3, "replay", 2, 4)
            assert [n["account_id"] for n in graph["nodes"]] == ["M9", "C1", "C2"]
            assert all(edge["payments"] == 1 for edge in graph["edges"])
            later = accounts.network(db, "C1", 4, "replay", 1, 4)
            assert later["nodes"][0]["reciprocal_connections"] == 1
            assert accounts.profile(db, "C1", 4, "replay")["payments"] == 4
            assert service.score(db, model, key).reused
            with pytest.raises(repository.Conflict):
                service.score(db, model, key.model_copy(update={"model_version": "different"}))
            with pytest.raises(repository.Missing):
                service.score(db, model, key.model_copy(update={"step": 4}))
            assert db.execute(text("SELECT count(*) FROM core.transactions")).scalar_one() == 4
    finally:
        owner.dispose()


def test_scoring_review_and_atomic_failure(
    engine: Engine,
    model: Model,
    payment: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with engine.connect() as db:
        db.begin()

        @contextmanager
        def request() -> Iterator[Connection]:
            # A request still has its own commit/rollback boundary, inside the test's transaction.
            with db.begin_nested():
                yield db

        monkeypatch.setattr(engine, "begin", request)
        monkeypatch.setattr(engine, "connect", request)
        app = create_app(engine, model)

        async def exercise() -> None:
            async with (
                app.router.lifespan_context(app),
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://api"
                ) as client,
            ):
                assert (await client.get("/ready")).status_code == 200
                tx = "/api/v1/transactions"
                alerts = "/api/v1/alerts"
                first = (await client.post(tx, json=payment)).raise_for_status().json()
                assert first["risk_score"] == pytest.approx(100 * first["fraud_probability"])
                assert first["rule_hits"] == ["NEW_COUNTERPARTY"]
                assert first["alert_created"] and not first["reused"]
                repeated = (await client.post(tx, json=payment)).json()
                assert repeated == {**first, "reused": True}
                conflict = await client.post(tx, json={**payment, "amount": "1"})
                assert conflict.status_code == 409
                assert (await client.get(f"{tx}/9223372036854775807")).status_code == 404
                link = f"{alerts}/{first['alert_id']}"
                evidence = (await client.get(link)).json()
                assert evidence["explanation"]["terms"]
                assert evidence["rule_hits"][0]["version"] == 1
                assert evidence["rule_hits"][0]["evidence"]["observed"] is True
                assert evidence["status"] == "OPEN"
                change = {"reviewer": "tester", "note": "Checked evidence", "status": "IN_REVIEW"}
                for _ in range(2):
                    reviewed = (await client.patch(link, json=change)).json()
                    assert len(reviewed["reviews"]) == 1 and reviewed["status"] == "IN_REVIEW"
                assert (await client.get(f"{alerts}?status=OPEN")).json()["items"] == []

                later = {**payment, "external_transaction_id": "test-2", "step": 4}
                with monkeypatch.context() as fail:

                    def fail_after_writes(*args: Any, **kwargs: Any) -> None:
                        if not kwargs["reused"]:
                            raise SQLAlchemyError("private driver message")

                    fail.setattr(repository, "prediction", fail_after_writes)
                    failure = await client.post(tx, json=later)
                    assert failure.status_code == 503 and "private" not in failure.text
                for table in (
                    "core.scoring_transactions",
                    "ml.predictions",
                    "fraud.alerts",
                    "fraud.rule_hits",
                ):
                    assert db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 1
                second = (await client.post(tx, json=later)).raise_for_status().json()
                item = (await client.get(f"{tx}/{second['transaction_id']}")).json()
                assert item["features"]["outgoing_count_1h"] == 1
                assert not item["rule_hits"]
                page = (await client.get(f"{tx}?limit=1&context=api")).json()
                assert page["next_cursor"] == first["prediction_id"]
                final = (await client.get(f"{tx}?after={page['next_cursor']}")).json()
                assert final["items"][0]["prediction_id"] == second["prediction_id"]
                assert final["next_cursor"] is None
                metrics = (await client.get("/api/v1/metrics")).json()
                assert metrics["predictions"] == 2
                assert metrics["operations"]["requests"] == 5
                assert metrics["operations"]["errors"] == 2
                assert metrics["operations"]["server_errors"] == 1
                assert metrics["operations"]["database_ms"]["p95"] >= 0

        asyncio.run(exercise())
