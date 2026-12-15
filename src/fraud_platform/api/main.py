"""FastAPI entry point. The local service never uses the migration owner's login."""

import json
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from fraud_platform.api import repository, service
from fraud_platform.api.operations import Operations
from fraud_platform.api.schemas import (
    Context,
    Kind,
    Level,
    Order,
    Page,
    Payment,
    ReplayKey,
    Review,
    Score,
    Status,
)
from fraud_platform.api.scoring import DEFAULT_VERSION, Model, ModelError
from fraud_platform.config import database_url
from fraud_platform.investigations import dashboard, routes
from fraud_platform.lifecycle.validation import load_release
from fraud_platform.reports import agent, draft, evidence

logger = logging.getLogger("uvicorn.error")
type ItemID = Annotated[int, PathParam(ge=1, le=2**63 - 1)]
type Limit = Annotated[int, Query(ge=1, le=100)]
type Search = Annotated[str | None, Query(min_length=1, max_length=128, pattern=r"^[^\x00]+$")]
type Cursor = Annotated[int, Query(ge=0, le=2**63 - 1)]


def pool(*, report: bool = False) -> Engine:
    return create_engine(
        database_url(api=not report, report=report),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_timeout=5,
        connect_args={"options": "-c statement_timeout=10000 -c lock_timeout=5000"},
        hide_parameters=True,
    )


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def create_app(
    engine: Engine | None = None, model: Model | None = None, report_engine: Engine | None = None
) -> FastAPI:
    owns_reports = report_engine is None
    owned = engine is None
    operations = Operations()
    release: dict[str, Any] | None = None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        nonlocal model, engine, release, report_engine
        if report_engine is None:
            try:
                report_engine = pool(report=True)
            except ValueError:
                logger.error('{"event":"report_configuration_invalid"}')
        if engine is None:
            try:
                engine = pool()
            except ValueError:
                logger.error('{"event":"database_configuration_invalid"}')
        if model is None:
            try:
                with database().connect() as db:
                    release = repository.deployment(db)
                if release:
                    if not release["approver"]:
                        raise ModelError("Unapproved deployment")
                    version = release["model_version"]
                    root = Path(os.getenv("FFIP_RELEASE_DIR", "artifacts/wp6/releases"))
                    model = load_release(root / version, version, release["hashes"])
                elif os.getenv("FFIP_RESEARCH_MODE") == "1":
                    model = Model.load(
                        Path(os.getenv("FFIP_MODEL_DIR", "artifacts/wp5/model")),
                        os.getenv("FFIP_MODEL_VERSION", DEFAULT_VERSION),
                    )
                else:
                    raise ModelError("No approved deployment")
            except Exception as exc:
                logger.error(json.dumps({"event": "model_load_failed", "type": type(exc).__name__}))
        try:
            yield
        finally:
            if owns_reports and report_engine is not None:
                report_engine.dispose()
                report_engine = None
            if owned and engine is not None:
                engine.dispose()
                engine = None

    app = FastAPI(
        title="FFIP research API",
        version="1.0",
        description="Synthetic payments only. Alerts require human review.",
        lifespan=lifespan,
    )

    def database() -> Engine:
        if engine is None:
            raise SQLAlchemyError("Missing database configuration")
        return engine

    app.include_router(routes.router(database))

    def current() -> Model:
        if model is None:
            raise ModelError("No verified model loaded")
        return model

    def check_release(db: Connection) -> None:
        if repository.deployment(db) != release:
            raise ModelError("Deployment changed. Restart the API to load the approved release.")

    @app.middleware("http")
    async def log_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        start = perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error(json.dumps({"event": "request_failed", "type": type(exc).__name__}))
            response = error(500, "internal_error", "Request failed")
        if request.method == "POST" and request.url.path in {
            "/api/v1/transactions",
            "/api/v1/replay",
        }:
            operations.record(start, response.status_code, getattr(request.state, "db_ms", None))
        logger.info(
            json.dumps(
                {
                    "event": "request",
                    "method": request.method,
                    "route": getattr(request.scope.get("route"), "path", None),
                    "status": response.status_code,
                    "duration_ms": round((perf_counter() - start) * 1000, 3),
                }
            )
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Do not echo request values, unknown fields' contents or credentials.
        fields = [str(e["loc"][-1]) for e in exc.errors() if e["loc"]]
        return error(422, "invalid_request", "Invalid request fields: " + ", ".join(fields[:8]))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return error(exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(repository.Missing)
    async def missing(_: Request, exc: repository.Missing) -> JSONResponse:
        return error(404, "not_found", str(exc))

    @app.exception_handler(repository.Conflict)
    async def conflict(_: Request, exc: repository.Conflict) -> JSONResponse:
        return error(409, "conflict", str(exc))

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error(json.dumps({"event": "database_failure", "type": type(exc).__name__}))
        return error(503, "database_unavailable", "Database operation failed")

    @app.exception_handler(ModelError)
    async def model_error(_: Request, exc: ModelError) -> JSONResponse:
        return error(503, "model_unavailable", str(exc))

    @app.exception_handler(agent.Unavailable)
    async def unavailable(_: Request, exc: agent.Unavailable) -> JSONResponse:
        return error(503, "agent_unavailable", str(exc))

    @app.post("/api/v1/cases/{case_id}/analyse", tags=["Investigations"])
    def analyse(case_id: ItemID, scope: draft.Request) -> draft.Report:
        """Draft a report for one linked alert. No decision or case edit is made."""
        if report_engine is None:
            raise SQLAlchemyError("Missing reporting configuration")
        if scope.method == "agent" and os.getenv("FFIP_AGENT") != "1":
            raise agent.Unavailable(
                "Local AI is off. Use the deterministic report or start WP8 AI."
            )
        data = evidence.retrieve(report_engine, case_id, scope.alert_id, scope.revision)
        return draft.generate(data, scope.method)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        version = current().version
        with database().connect() as db:
            check_release(db)
            db.execute(text("SELECT * FROM analytics.online_features(0)"))
            db.execute(text("SELECT * FROM core.replay_payment(0, 0)"))
            db.execute(text("SELECT prediction_id FROM ml.predictions LIMIT 0"))
            db.execute(text("SELECT case_id FROM fraud.investigation_cases LIMIT 0"))
            try:
                repository.rules(db)
            except ValueError as exc:
                raise ModelError("Rule configuration unavailable") from exc
        if report_engine is None and owned:
            raise SQLAlchemyError("Missing reporting configuration")
        if report_engine is not None:
            with report_engine.connect() as reader:
                reader.execute(text("SELECT 1 FROM fraud.report_input(0, 0)"))
        return {
            "status": "ready",
            "model_version": version,
            "reports": "agent" if os.getenv("FFIP_AGENT") == "1" else "deterministic",
        }

    @app.get("/api/v1/models/current")
    def policy() -> dict[str, Any]:
        candidate = current()
        with database().connect() as db:
            check_release(db)
            lineage = repository.lineage(db, candidate.version)
        return {
            **candidate.metadata,
            "purpose": "local research only",
            "lineage": lineage,
            "monitoring": dashboard.monitoring(candidate.version, lineage),
            "deployment": "approved" if release else "wp5_demo",
        }

    def submit(request: Request, payment: Payment | ReplayKey) -> Score:
        candidate = current()
        with database().begin() as db:
            start = perf_counter()
            check_release(db)
            request.state.db_ms = (perf_counter() - start) * 1000
            return service.score(db, candidate, payment)

    @app.post("/api/v1/transactions")
    def score(request: Request, payment: Payment) -> Score:
        """Score a new payment. Reusing its external ID requires identical facts."""
        return submit(request, payment)

    @app.post("/api/v1/replay")
    def replay(request: Request, key: ReplayKey) -> Score:
        """Resolve one imported payment by exact step and source row."""
        return submit(request, key)

    @app.get("/api/v1/transactions")
    def transactions(
        after: Cursor = 0,
        limit: Limit = 50,
        context: Context | None = None,
        sort: Order = "id",
        q: Search = None,
        risk: Level | None = None,
        transaction_type: Kind | None = None,
        step: Annotated[int | None, Query(ge=0, le=2_147_483_647)] = None,
    ) -> Page:
        """One row per prediction, ordered by prediction ID by default."""
        with database().connect() as db:
            return repository.page(
                db,
                alerts=False,
                after=after,
                limit=limit,
                context=context,
                step=step,
                sort=sort,
                q=q,
                risk=risk,
                transaction_type=transaction_type,
            )

    @app.get("/api/v1/transactions/{transaction_id}")
    def transaction(
        transaction_id: ItemID,
        prediction_id: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    ) -> dict[str, Any]:
        """Return the payment and the requested prediction, defaulting to the most recent."""
        with database().connect() as db:
            return repository.detail(db, transaction_id, alert=False, prediction_id=prediction_id)

    @app.get("/api/v1/alerts")
    def alerts(
        after: Cursor = 0,
        limit: Limit = 50,
        context: Context | None = None,
        sort: Order = "id",
        q: Search = None,
        risk: Level | None = None,
        transaction_type: Kind | None = None,
        status: Status | None = None,
        step: Annotated[int | None, Query(ge=0, le=2_147_483_647)] = None,
    ) -> Page:
        with database().connect() as db:
            return repository.page(
                db,
                alerts=True,
                after=after,
                limit=limit,
                context=context,
                status=status,
                step=step,
                sort=sort,
                q=q,
                risk=risk,
                transaction_type=transaction_type,
            )

    @app.get("/api/v1/alerts/{alert_id}")
    def alert(alert_id: ItemID) -> dict[str, Any]:
        with database().connect() as db:
            return repository.detail(db, alert_id, alert=True)

    @app.patch("/api/v1/alerts/{alert_id}")
    def review(alert_id: ItemID, change: Review) -> dict[str, Any]:
        with database().begin() as db:
            return repository.review(db, alert_id, change)

    @app.get("/api/v1/overview")
    def overview() -> dict[str, Any]:
        with database().connect() as db:
            return dashboard.overview(db)

    @app.get("/api/v1/metrics")
    def metrics() -> dict[str, Any]:
        with database().connect() as db:
            return {
                **repository.metrics(db),
                "operations": operations.snapshot(),
                "model_version": current().version,
            }

    return app
