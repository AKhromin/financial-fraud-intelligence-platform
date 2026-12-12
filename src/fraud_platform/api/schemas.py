"""Explicit public input contracts. Reject unrecognised fields, including outcomes."""

from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fraud_platform.ingestion.validation import ACCOUNT, money

type Context = Literal["api", "replay"]
type Status = Literal["OPEN", "IN_REVIEW", "CLOSED"]
type Level = Literal["LOW", "MODERATE", "HIGH", "CRITICAL"]
type Kind = Literal["CASH_IN", "CASH_OUT", "DEBIT", "PAYMENT", "TRANSFER"]
type Order = Literal["id", "recent", "risk", "amount"]
type Account = Annotated[str, Field(pattern=f"^{ACCOUNT.pattern}$")]
type Step = Annotated[int, Field(strict=True, ge=0, le=2_147_483_647)]
type RowId = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Payment(Input):
    external_transaction_id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")
    step: Step
    transaction_type: Kind
    origin_account_id: Account
    destination_account_id: Account
    amount: Decimal
    origin_balance_before: Decimal
    destination_balance_before: Decimal | None = None

    @field_validator("amount", "origin_balance_before", "destination_balance_before", mode="before")
    @classmethod
    def exact_cents(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        if not isinstance(value, str | int | Decimal) or isinstance(value, bool):
            raise ValueError("Send amounts as decimal strings or whole units")
        return money(str(value), "amount or opening balance")

    @model_validator(mode="after")
    def merchant_balance(self) -> Self:
        if (
            self.destination_account_id.startswith("M")
            and self.destination_balance_before is not None
        ):
            raise ValueError("Merchant opening balances must be omitted")
        return self


class ReplayKey(Input):
    source_row_id: RowId
    step: Step
    model_version: str = Field(pattern=r"^wp4-[a-f0-9]{16}$")


class ReviewNote(Input):
    reviewer: str = Field(min_length=1, max_length=80)
    note: str = Field(min_length=1, max_length=1000)

    @field_validator("reviewer", "note")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("A reviewer and a reason are required")
        return value.strip()


class Review(ReviewNote):
    status: Status


class Score(BaseModel):
    transaction_id: int
    external_transaction_id: str
    scoring_context: Context
    prediction_id: int
    model_version: str
    fraud_probability: float = Field(ge=0, le=1)
    risk_score: float = Field(ge=0, le=100)
    risk_level: Level
    alert_created: bool
    alert_id: int | None
    rule_hits: list[str]
    inference_latency_ms: float = Field(ge=0)
    reused: bool


class Page(BaseModel):
    items: list[dict[str, Any]]
    next_cursor: int | None
