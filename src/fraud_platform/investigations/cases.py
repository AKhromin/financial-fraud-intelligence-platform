"""Every case revision attributes findings and any new evidence to a human reviewer."""

from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator
from sqlalchemy import Connection, text

from fraud_platform.api import repository
from fraud_platform.api.schemas import Account, Input, Page, ReviewNote, RowId, Status
from fraud_platform.investigations import accounts


class Capture(Input):
    alert_id: RowId
    account_id: Account
    hops: int = Field(default=2, strict=True, ge=1, le=2)
    fanout: int = Field(default=4, strict=True, ge=1, le=6)


class Finding(ReviewNote):
    alert_ids: list[RowId] = Field(default_factory=list, max_length=20)
    account_evidence: Capture | None = None

    @field_validator("alert_ids")
    @classmethod
    def unique_links(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("Duplicate alert IDs")
        return value


class OpenCase(Finding):
    title: str = Field(min_length=1, max_length=160)
    alert_ids: list[RowId] = Field(min_length=1, max_length=20)

    @field_validator("title")
    @classmethod
    def nonempty(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("A title is required")
        return value.strip()


class UpdateCase(Finding):
    revision: int = Field(strict=True, ge=1, le=2_147_483_647)
    status: Status
    outcome: Literal["SUSPICIOUS", "FALSE_POSITIVE", "INCONCLUSIVE"] | None = None

    @model_validator(mode="after")
    def require_outcome(self) -> Self:
        if (self.status == "CLOSED") != (self.outcome is not None):
            raise ValueError("Only closed cases require an outcome")
        return self


SUMMARY = """
    SELECT c.*,
        ARRAY(SELECT l.alert_id FROM fraud.case_alerts l
              WHERE l.case_id = c.case_id ORDER BY l.alert_id) AS alert_ids,
        (SELECT h.reviewer FROM fraud.case_status_history h
         WHERE h.case_id = c.case_id AND h.revision = c.revision) AS reviewer
"""


def page(
    db: Connection, after: int, limit: int, status: Status | None, alert_id: int | None
) -> Page:
    filters = ["c.case_id < :after" if after else "TRUE"]
    if status:
        filters.append("c.status = :status")
    if alert_id:
        filters.append("""EXISTS (SELECT FROM fraud.case_alerts l
                        WHERE l.case_id = c.case_id AND l.alert_id = :alert_id)""")
    query = SUMMARY + " FROM fraud.investigation_cases c WHERE " + " AND ".join(filters)
    rows = db.execute(
        text(query + " ORDER BY c.case_id DESC LIMIT :n"),
        dict(status=status, after=after, alert_id=alert_id, n=limit + 1),
    ).mappings()
    items = [dict(row) for row in rows]
    return Page(
        items=items[:limit], next_cursor=items[limit - 1]["case_id"] if len(items) > limit else None
    )


def detail(db: Connection, case_id: int) -> dict[str, Any]:
    row = (
        db.execute(
            text(
                SUMMARY
                + """,
        ARRAY(SELECT to_jsonb(h) FROM fraud.case_status_history h
              WHERE h.case_id = c.case_id ORDER BY h.revision) AS history,
        ARRAY(SELECT to_jsonb(e) FROM fraud.case_evidence e
              WHERE e.case_id = c.case_id ORDER BY e.evidence_id) AS evidence
        FROM fraud.investigation_cases c WHERE c.case_id = :id
        """
            ),
            {"id": case_id},
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise repository.Missing("Case not found")
    return dict(row)


def _capture(
    db: Connection, case_id: int, revision: int, alert_id: int, kind: str, data: dict[str, Any]
) -> None:
    db.execute(
        text("""
        INSERT INTO fraud.case_evidence (case_id, revision, alert_id, kind, snapshot)
        VALUES (:id, :revision, :alert_id, :kind, CAST(:data AS jsonb))
    """),
        dict(
            id=case_id,
            revision=revision,
            alert_id=alert_id,
            kind=kind,
            data=repository.snapshot(data),
        ),
    )


def record(
    db: Connection, finding: OpenCase | UpdateCase, case_id: int | None = None
) -> dict[str, Any]:
    """Lock before comparing revisions. The route owns a single transaction for all writes."""
    previous = None
    if isinstance(finding, OpenCase):
        case_id = db.execute(
            text("""
            INSERT INTO fraud.investigation_cases (title) VALUES (:title) RETURNING case_id
        """),
            {"title": finding.title},
        ).scalar_one()
        revision, status, outcome = 1, "OPEN", None
    else:
        row = (
            db.execute(
                text("""
            SELECT status, revision FROM fraud.investigation_cases WHERE case_id = :id FOR UPDATE
        """),
                {"id": case_id},
            )
            .mappings()
            .one_or_none()
        )
        if not row:
            raise repository.Missing("Case not found")
        if finding.revision != row["revision"]:
            raise repository.Conflict("Case changed. Refresh it before submitting a new finding.")
        previous = row["status"]
        revision, status, outcome = finding.revision + 1, finding.status, finding.outcome
        db.execute(
            text("""
            UPDATE fraud.investigation_cases SET status = :status, outcome = :outcome,
                revision = :revision, updated_at = clock_timestamp() WHERE case_id = :id
        """),
            dict(status=status, outcome=outcome, revision=revision, id=case_id),
        )
    assert case_id is not None
    db.execute(
        text("""
        INSERT INTO fraud.case_status_history
            (case_id, revision, previous_status, status, outcome, reviewer, note)
        VALUES (:id, :revision, :previous, :status, :outcome, :reviewer, :note)
    """),
        dict(
            id=case_id,
            revision=revision,
            previous=previous,
            status=status,
            outcome=outcome,
            reviewer=finding.reviewer,
            note=finding.note,
        ),
    )

    for alert_id in finding.alert_ids:
        alert = repository.detail(db, alert_id, alert=True)
        linked = db.execute(
            text("""
            INSERT INTO fraud.case_alerts (case_id, alert_id) VALUES (:id, :alert)
            ON CONFLICT DO NOTHING RETURNING alert_id
        """),
            dict(id=case_id, alert=alert_id),
        ).scalar_one_or_none()
        if not linked:
            raise repository.Conflict("Alert already belongs to this case")
        _capture(db, case_id, revision, alert_id, "ALERT", alert)

    if capture := finding.account_evidence:
        # Derive the scope from a linked alert. Never accept a client-provided snapshot.
        if not db.execute(
            text("""
            SELECT 1 FROM fraud.case_alerts WHERE case_id = :id AND alert_id = :alert
        """),
            dict(id=case_id, alert=capture.alert_id),
        ).scalar_one_or_none():
            raise repository.Conflict("Choose an alert linked to this case")
        alert = repository.detail(db, capture.alert_id, alert=True)
        if capture.account_id not in (alert["origin_account_id"], alert["destination_account_id"]):
            raise repository.Conflict("Account is not a party to this alert")
        scope = (capture.account_id, alert["step"], alert["scoring_context"])
        evidence = {
            "profile": accounts.profile(db, *scope),
            "activity": accounts.activity(db, *scope, limit=20, offset=0),
            "network": accounts.network(db, *scope, hops=capture.hops, fanout=capture.fanout),
        }
        _capture(db, case_id, revision, capture.alert_id, "ACCOUNT", evidence)
    return detail(db, case_id)
