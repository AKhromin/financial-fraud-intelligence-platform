"""Analyst endpoints reuse the restricted scoring login and error envelope."""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query
from sqlalchemy import Engine

from fraud_platform.api.schemas import Account, Context, Page, Status
from fraud_platform.investigations import accounts, cases

type Cutoff = Annotated[int, Query(ge=0, le=2_147_483_647)]
type Limit = Annotated[int, Query(ge=1, le=100)]
type CaseID = Annotated[int, Path(ge=1, le=2**63 - 1)]


def router(database: Callable[[], Engine]) -> APIRouter:
    api = APIRouter(prefix="/api/v1", tags=["Investigations"])

    @api.get("/accounts/{account_id}")
    def profile(
        account_id: Account, before_step: Cutoff, context: Context = "replay"
    ) -> dict[str, Any]:
        """Return totals before the exclusive step, including zero for an unseen identifier."""
        with database().connect() as db:
            return accounts.profile(db, account_id, before_step, context)

    @api.get("/accounts/{account_id}/activity")
    def history(
        account_id: Account,
        before_step: Cutoff,
        context: Context = "replay",
        limit: Limit = 20,
        offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
    ) -> dict[str, Any]:
        with database().connect() as db:
            return accounts.activity(db, account_id, before_step, context, limit, offset)

    @api.get("/accounts/{account_id}/network")
    def network(
        account_id: Account,
        before_step: Cutoff,
        context: Context = "replay",
        hops: Annotated[int, Query(ge=1, le=2)] = 2,
        fanout: Annotated[int, Query(ge=1, le=6)] = 4,
    ) -> dict[str, Any]:
        """Directed historical payments within a bounded neighbourhood, not ownership links."""
        with database().connect() as db:
            return accounts.network(db, account_id, before_step, context, hops, fanout)

    @api.get("/cases")
    def index(
        after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        limit: Limit = 20,
        status: Status | None = None,
        alert_id: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    ) -> Page:
        with database().connect() as db:
            return cases.page(db, after, limit, status, alert_id)

    @api.get("/cases/{case_id}")
    def case(case_id: CaseID) -> dict[str, Any]:
        with database().connect() as db:
            return cases.detail(db, case_id)

    @api.post("/cases", status_code=201)
    def create_case(finding: cases.OpenCase) -> dict[str, Any]:
        with database().begin() as db:
            return cases.record(db, finding)

    @api.patch("/cases/{case_id}")
    def update_case(case_id: CaseID, finding: cases.UpdateCase) -> dict[str, Any]:
        """Supply the last read revision. Closing a case requires an analyst outcome."""
        with database().begin() as db:
            return cases.record(db, finding, case_id)

    return api
