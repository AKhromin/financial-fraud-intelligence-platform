"""Exercise the restricted login and the case boundary on the disposable test database."""

import os
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from fraud_platform.api import repository, service
from fraud_platform.api.main import pool
from fraud_platform.api.schemas import Payment, Review
from fraud_platform.api.scoring import Model
from fraud_platform.config import database_url
from fraud_platform.investigations import cases
from fraud_platform.reports import draft, evidence

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("FFIP_INTEGRATION") != "1", reason="Requires make verify"),
]


def test_report_login_has_only_the_approved_function() -> None:
    engine = pool(report=True)
    try:
        with engine.connect() as db:
            assert db.scalar(text("SELECT current_user")) == "ffip_report"
            assert db.scalar(text("SHOW transaction_read_only")) == "on"
            # Default read-only is a convenience. Grants must enforce isolation independently.
            db.rollback()
            db.execute(text("SET TRANSACTION READ WRITE"))
            for sql in (
                "SELECT * FROM fraud.case_evidence",
                "SELECT * FROM fraud.case_status_history",
                "SELECT * FROM ml.transaction_labels",
                "SELECT * FROM core.transactions",
                "SELECT fraud.report_party('C1', 1, 'api')",
                "SELECT * FROM analytics.investigation_activity('C1', 1, 'api')",
                "UPDATE fraud.alerts SET status='CLOSED' WHERE false",
                "DELETE FROM fraud.investigation_cases WHERE false",
            ):
                with pytest.raises(ProgrammingError), db.begin_nested():
                    db.execute(text(sql))
        with pytest.raises(repository.Missing):
            evidence.retrieve(engine, 1, 1, 1)
    finally:
        engine.dispose()


def test_report_observes_only_linked_alert_and_earlier_activity(
    model: Model,
    payment: dict[str, Any],
) -> None:
    # The owner can call the same gated function inside the uncommitted test transaction.
    engine = create_engine(database_url())
    try:
        with engine.connect() as db:

            def submit(key: str, step: int) -> int:
                item = Payment.model_validate(
                    {**payment, "external_transaction_id": key, "step": step}
                )
                score = service.score(db, model, item)
                assert score.alert_id
                return score.alert_id

            prior = submit("before", 2)
            target = submit("focus", 3)
            note: dict[str, Any] = {"reviewer": "Private", "note": "Never include these notes"}
            repository.review(db, target, Review(status="IN_REVIEW", **note))
            case = cases.record(db, cases.OpenCase(title="Secret", alert_ids=[target], **note))
            cid = case["case_id"]

            def fetch(alert: int) -> dict[str, Any] | None:
                row = (
                    db.execute(
                        text("SELECT * FROM fraud.report_input(:c,:a)"), {"c": cid, "a": alert}
                    )
                    .mappings()
                    .one_or_none()
                )
                return dict(row) if row else None

            assert fetch(prior) is None
            raw = fetch(target)
            assert raw and "Private" not in str(raw) and "Never include" not in str(raw)
            data = evidence.Evidence(case_id=cid, **raw)
            assert data.sender.payments == data.recipient.payments == 1
            assert data.recipient.amount_received == "25.00"
            assert data.sender.edges[0].last_step == 2 and data.related[0].alert_id == prior
            assert draft.generate(data, "deterministic").alert_id == target
            submit("same-hour", 3)
            submit("future", 4)
            assert fetch(target) == raw
            assert cases.detail(db, cid) == case
    finally:
        engine.dispose()
