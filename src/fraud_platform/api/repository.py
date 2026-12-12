"""Parameterised PostgreSQL operations. The caller owns the transaction boundary."""

import json
from typing import Any

from sqlalchemy import Connection, text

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
from fraud_platform.api.scoring import Decision, Model, Rule


class Conflict(Exception):
    """An idempotency key or the pinned policy conflicts with this request."""


class Missing(Exception):
    """The requested payment or alert does not exist."""


def snapshot(value: object) -> str:
    # Exact NUMERIC values remain decimal strings on the wire and in JSONB.
    return json.dumps(value, default=str, allow_nan=False)


def deployment(db: Connection) -> dict[str, Any] | None:
    row = db.execute(text("SELECT * FROM ml.current_deployment")).mappings().one_or_none()
    return dict(row) if row else None


def lineage(db: Connection, version: str) -> dict[str, Any] | None:
    row = (
        db.execute(
            text("SELECT * FROM ml.model_lineage WHERE model_version = :version"),
            {"version": version},
        )
        .mappings()
        .one_or_none()
    )
    return dict(row) if row else None


def rules(db: Connection) -> list[Rule]:
    rows = db.execute(
        text("""
        SELECT DISTINCT ON (rule_id) rule_id, version, feature, minimum, enabled
        FROM fraud.rules ORDER BY rule_id, version DESC
    """)
    ).mappings()
    result = [Rule(**row) for row in rows]
    if not result:
        raise ValueError("Missing rule configuration")
    return result


def replay_payment(db: Connection, key: ReplayKey) -> Payment:
    row = (
        db.execute(
            text("SELECT * FROM core.replay_payment(:source_row_id, :step)"), key.model_dump()
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise Missing("No matching PaySim payment at this step")
    return Payment.model_validate(dict(row))


def identify(db: Connection, payment: Payment, context: Context, source: int | None) -> int:
    params = {**payment.model_dump(), "context": context, "source": source}
    # Serialize concurrent requests with the same external key until commit.
    # The next statement takes a fresh READ COMMITTED snapshot after any wait.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"{context}:{payment.external_transaction_id}"},
    )
    previous = (
        db.execute(
            text("""
        SELECT transaction_id, source_row_id, external_transaction_id, step, transaction_type,
               origin_account_id, destination_account_id, amount, origin_balance_before,
               destination_balance_before
        FROM core.scoring_transactions
        WHERE scoring_context = :context AND external_transaction_id = :external_transaction_id
    """),
            params,
        )
        .mappings()
        .one_or_none()
    )
    if previous:
        fields = dict(previous)
        transaction_id = int(fields.pop("transaction_id"))
        if fields.pop("source_row_id") != source or Payment.model_validate(fields) != payment:
            raise Conflict("External transaction ID already used with different facts")
        return transaction_id
    return int(
        db.execute(
            text("""
        INSERT INTO core.scoring_transactions (
            scoring_context, source_row_id, external_transaction_id, step, transaction_type,
            origin_account_id, destination_account_id, amount, origin_balance_before,
            destination_balance_before
        ) VALUES (
            :context, :source, :external_transaction_id, :step, :transaction_type,
            :origin_account_id, :destination_account_id, :amount, :origin_balance_before,
            :destination_balance_before
        ) RETURNING transaction_id
    """),
            params,
        ).scalar_one()
    )


def features_for(db: Connection, transaction_id: int) -> dict[str, Any]:
    return dict(
        db.execute(text("SELECT * FROM analytics.online_features(:id)"), {"id": transaction_id})
        .mappings()
        .one()
    )


def prediction(db: Connection, transaction_id: int, version: str, *, reused: bool) -> Score | None:
    row = (
        db.execute(
            text("""
        SELECT s.transaction_id, s.external_transaction_id, p.scoring_context,
               p.prediction_id, p.model_version, p.fraud_probability, p.risk_score, p.risk_level,
               a.alert_id IS NOT NULL AS alert_created, a.alert_id,
               ARRAY(SELECT h.rule_id FROM fraud.rule_hits h
                     WHERE h.prediction_id = p.prediction_id ORDER BY h.rule_id) AS rule_hits,
               p.inference_latency_ms
        FROM ml.predictions p JOIN core.scoring_transactions s USING (transaction_id)
        LEFT JOIN fraud.alerts a USING (prediction_id)
        WHERE p.transaction_id = :id AND p.model_version = :version
    """),
            {"id": transaction_id, "version": version},
        )
        .mappings()
        .one_or_none()
    )
    return Score(**row, reused=reused) if row else None


def persist(
    db: Connection,
    transaction_id: int,
    context: Context,
    model: Model,
    features: dict[str, Any],
    decision: Decision,
    configured: list[Rule],
) -> Score:
    db.execute(
        text("""
        INSERT INTO ml.model_versions (model_version, policy)
        VALUES (:version, CAST(:policy AS jsonb)) ON CONFLICT DO NOTHING
    """),
        {"version": model.version, "policy": snapshot(model.metadata)},
    )
    prediction_id = db.execute(
        text("""
        INSERT INTO ml.predictions (
            transaction_id, scoring_context, model_version, features, rule_versions,
            fraud_probability, risk_level, inference_latency_ms
        ) VALUES (
            :id, :context, :version, CAST(:features AS jsonb), CAST(:rules AS jsonb),
            :probability, :level, :latency
        ) RETURNING prediction_id
    """),
        {
            "id": transaction_id,
            "context": context,
            "version": model.version,
            "features": snapshot(features),
            "rules": snapshot({r.rule_id: r.version for r in configured}),
            "probability": decision.probability,
            "level": decision.level,
            "latency": decision.latency_ms,
        },
    ).scalar_one()
    hits = [
        {
            "id": prediction_id,
            "rule": rule.rule_id,
            "version": rule.version,
            "evidence": snapshot(evidence),
        }
        for rule in configured
        if (evidence := rule.evidence(features)) is not None
    ]
    if hits:
        db.execute(
            text("""
            INSERT INTO fraud.rule_hits (prediction_id, rule_id, version, evidence)
            VALUES (:id, :rule, :version, CAST(:evidence AS jsonb))
        """),
            hits,
        )
    if decision.explanation is not None:
        db.execute(
            text("""
            INSERT INTO fraud.alerts (prediction_id, explanation)
            VALUES (:id, CAST(:explanation AS jsonb))
        """),
            {"id": prediction_id, "explanation": snapshot(decision.explanation)},
        )
    result = prediction(db, transaction_id, model.version, reused=False)
    if result is None:
        raise RuntimeError("Missing prediction after insert")
    return result


SUMMARY = """
    SELECT s.transaction_id, s.external_transaction_id, s.source_row_id, s.step,
           s.transaction_type, s.amount, s.origin_account_id, s.destination_account_id,
           p.prediction_id, p.scoring_context, p.model_version, p.fraud_probability,
           p.risk_score, p.risk_level, p.scored_at, p.inference_latency_ms,
           a.alert_id, a.status, a.updated_at
"""
JOINS = """
    FROM ml.predictions p JOIN core.scoring_transactions s USING (transaction_id)
    LEFT JOIN fraud.alerts a USING (prediction_id)
"""


def page(
    db: Connection,
    *,
    alerts: bool,
    after: int,
    limit: int,
    context: Context | None,
    step: int | None = None,
    status: Status | None = None,
    sort: Order = "id",
    q: str | None = None,
    risk: Level | None = None,
    transaction_type: Kind | None = None,
) -> Page:
    # Cursors follow unique IDs, avoiding OFFSET drift as new scores arrive.
    key = "a.alert_id" if alerts else "p.prediction_id"
    filters = [f"{key} IS NOT NULL"]
    order = key if sort == "id" else f"{key} DESC"
    if sort in ("risk", "amount"):
        # Use the immutable score/amount of the cursor row, even if its review status
        # changed. The ID breaks ties, including identical probabilities.
        field = "p.risk_score" if sort == "risk" else "s.amount"
        order = f"{field} DESC, {key} DESC"
        if after:
            filters.append(
                f"({field}, {key}) < (SELECT {field}, {key} {JOINS} WHERE {key} = :after)"
            )
    elif after:
        filters.append(f"{key} > :after" if sort == "id" else f"{key} < :after")
    params: dict[str, Any] = {"after": after, "n": limit + 1}
    if q:
        filters.append("""(
            strpos(lower(s.external_transaction_id), lower(:q)) > 0
            OR strpos(lower(s.origin_account_id), lower(:q)) > 0
            OR strpos(lower(s.destination_account_id), lower(:q)) > 0
            OR s.transaction_id::text = :q OR a.alert_id::text = :q
        )""")
        params["q"] = q.strip()
    for name, column, value in (
        ("risk", "p.risk_level", risk),
        ("transaction_type", "s.transaction_type", transaction_type),
        ("context", "p.scoring_context", context),
        ("step", "s.step", step),
        ("status", "a.status", status),
    ):
        if value is not None:
            filters.append(f"{column} = :{name}")
            params[name] = value
    query = SUMMARY + JOINS + " WHERE " + " AND ".join(filters) + f" ORDER BY {order} LIMIT :n"
    items = [dict(row) for row in db.execute(text(query), params).mappings()]
    cursor = items[limit - 1][key.split(".")[1]] if len(items) > limit else None
    return Page(items=items[:limit], next_cursor=cursor)


def detail(
    db: Connection, item_id: int, *, alert: bool, prediction_id: int | None = None
) -> dict[str, Any]:
    condition = "a.alert_id = :id" if alert else "p.transaction_id = :id"
    if prediction_id is not None:
        condition += " AND p.prediction_id = :prediction_id"
    query = (
        SUMMARY
        + """,
        s.origin_balance_before, s.destination_balance_before,
        p.features, p.rule_versions, a.explanation, m.policy, to_jsonb(l) AS lineage,
        ARRAY(SELECT jsonb_build_object(
            'rule_id', h.rule_id, 'version', h.version, 'evidence', h.evidence,
            'description', r.description, 'severity', r.severity, 'detected_at', h.detected_at)
            FROM fraud.rule_hits h JOIN fraud.rules r USING (rule_id, version)
            WHERE h.prediction_id = p.prediction_id ORDER BY h.rule_id) AS rule_hits,
        ARRAY(SELECT to_jsonb(v) FROM audit.alert_reviews v
              WHERE v.alert_id = a.alert_id ORDER BY v.review_id) AS reviews
    """
        + JOINS
        + """
        JOIN ml.model_versions m ON m.model_version = p.model_version
        LEFT JOIN ml.model_lineage l ON l.model_version = p.model_version
        WHERE """
        + condition
        + " ORDER BY p.prediction_id DESC LIMIT 1"
    )
    row = (
        db.execute(text(query), {"id": item_id, "prediction_id": prediction_id})
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise Missing("Alert not found" if alert else "Transaction not found")
    return dict(row)


def review(db: Connection, alert_id: int, change: Review) -> dict[str, Any]:
    previous = db.execute(
        text("SELECT status FROM fraud.alerts WHERE alert_id = :id FOR UPDATE"), {"id": alert_id}
    ).scalar_one_or_none()
    if previous is None:
        raise Missing("Alert not found")
    if previous != change.status:
        params = {**change.model_dump(), "id": alert_id, "previous": previous}
        db.execute(
            text("""
            UPDATE fraud.alerts SET status = :status, updated_at = clock_timestamp()
            WHERE alert_id = :id
        """),
            params,
        )
        db.execute(
            text("""
            INSERT INTO audit.alert_reviews (alert_id, previous_status, status, reviewer, note)
            VALUES (:id, :previous, :status, :reviewer, :note)
        """),
            params,
        )
    return detail(db, alert_id, alert=True)


def metrics(db: Connection) -> dict[str, Any]:
    return dict(
        db.execute(
            text("""
        SELECT count(DISTINCT p.transaction_id) AS transactions, count(*) AS predictions,
               count(a.alert_id) AS alerts,
               count(*) FILTER (WHERE a.status = 'OPEN') AS open_alerts,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY inference_latency_ms) AS median_model_ms,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY inference_latency_ms) AS p95_model_ms
        FROM ml.predictions p LEFT JOIN fraud.alerts a USING (prediction_id)
    """)
        )
        .mappings()
        .one()
    )
