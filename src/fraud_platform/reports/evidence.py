"""The only database boundary for a case report. No caller-supplied account or cutoff."""

from typing import Annotated, Self

from pydantic import Field, model_validator
from sqlalchemy import Engine, text

from fraud_platform.api import repository
from fraud_platform.api.schemas import Account, Context, Input, Kind, Level, RowId, Step

type Amount = Annotated[str, Field(pattern=r"^\d{1,18}(\.\d{1,2})?$")]
type Total = Annotated[str, Field(pattern=r"^\d+(\.\d{1,2})?$")]
type Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9_]{1,80}$")]
type External = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")]


class Term(Input):
    feature: Name
    contribution: float = Field(allow_inf_nan=False)
    value: float | None = Field(allow_inf_nan=False)


class Observation(Input):
    feature: Name
    observed: bool | int | float | Total
    minimum: float


class Hit(Input):
    rule_id: Name
    version: RowId
    evidence: Observation


class Payment(Input):
    alert_id: RowId
    prediction_id: RowId
    external_transaction_id: External
    step: Step
    scoring_context: Context
    origin_account_id: Account
    destination_account_id: Account
    transaction_type: Kind
    amount: Amount
    model_version: str = Field(pattern=r"^wp4-[0-9a-f]{16}$")
    risk_level: Level
    fraud_probability: float = Field(ge=0, le=1)
    threshold: float | None = Field(ge=0, le=1)
    terms: list[Term] | None
    rule_hits: list[Hit]


class History(Input):
    step: Step
    external_transaction_id: External
    source: Context
    amount: Amount
    origin_account_id: Account
    destination_account_id: Account


class Link(Input):
    origin_account_id: Account
    destination_account_id: Account
    payments: int = Field(gt=0)
    total_amount: Total
    first_step: Step
    last_step: Step


class Party(Input):
    account_id: Account
    before_step: Step
    payments: int = Field(ge=0)
    sent: int = Field(ge=0)
    received: int = Field(ge=0)
    amount_sent: Total
    amount_received: Total
    latest: History | None
    edges: list[Link] = Field(max_length=420)


class Related(Input):
    alert_id: RowId
    step: Step
    external_transaction_id: External


class Evidence(Input):
    case_id: RowId
    revision: RowId
    evidence_id: RowId
    payment: Payment
    sender: Party
    recipient: Party
    related: list[Related] = Field(max_length=5)

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        p = self.payment
        for party, account in (
            (self.sender, p.origin_account_id),
            (self.recipient, p.destination_account_id),
        ):
            if party.account_id != account or party.before_step != p.step:
                raise ValueError("Party or cutoff does not match this alert")
            if bool(party.payments) != bool(party.latest):
                raise ValueError("Inconsistent history")
            if (latest := party.latest) and (
                latest.step >= p.step
                or account not in (latest.origin_account_id, latest.destination_account_id)
                or (p.scoring_context == "replay" and latest.source != "replay")
            ):
                raise ValueError("Out-of-scope activity")
            if any(not edge.first_step <= edge.last_step < p.step for edge in party.edges):
                raise ValueError("Out-of-scope network")
        if any(a.step >= p.step or a.alert_id == p.alert_id for a in self.related):
            raise ValueError("Out-of-scope related alert")
        return self


def retrieve(engine: Engine, case_id: int, alert_id: int, revision: int) -> Evidence:
    # Finish the read transaction and release the connection before any model call.
    with engine.connect() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        row = (
            db.execute(
                text("SELECT * FROM fraud.report_input(:case, :alert)"),
                {"case": case_id, "alert": alert_id},
            )
            .mappings()
            .one_or_none()
        )
    if not row:
        raise repository.Missing("No such case and linked alert")
    if row["revision"] != revision:
        raise repository.Conflict("Case changed. Refresh before generating another report.")
    return Evidence(case_id=case_id, **row)
