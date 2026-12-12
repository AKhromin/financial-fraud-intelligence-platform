"""Run as ffip_api with a savepoint per HTTP request and roll back all fixtures."""

import asyncio
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import Connection, text
from sqlalchemy.exc import ProgrammingError

from fraud_platform.api.main import create_app, pool
from fraud_platform.api.scoring import Model

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("FFIP_INTEGRATION") != "1", reason="Requires make verify"),
]


@pytest.fixture
def app(model: Model, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    engine = pool()
    try:
        with engine.connect() as db:
            db.begin()

            @contextmanager
            def request() -> Iterator[Connection]:
                with db.begin_nested():
                    yield db

            monkeypatch.setattr(engine, "connect", request)
            monkeypatch.setattr(engine, "begin", request)
            yield create_app(engine, model)
    finally:
        engine.dispose()


def test_api_cannot_overwrite_evidence_or_read_labels() -> None:
    engine = pool()
    try:
        with engine.connect() as db:
            for query in (
                "DELETE FROM fraud.case_alerts WHERE false",
                "DELETE FROM fraud.investigation_cases WHERE false",
                "UPDATE fraud.case_status_history SET note = 'changed' WHERE false",
                "UPDATE fraud.case_evidence SET snapshot = '{}' WHERE false",
                "SELECT * FROM ml.transaction_labels LIMIT 0",
            ):
                with pytest.raises(ProgrammingError), db.begin_nested():
                    db.execute(text(query))
    finally:
        engine.dispose()


def client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api/api/v1/")


def test_bounded_directed_history_excludes_current_future_and_manual_from_replay(
    app: FastAPI, payment: dict[str, Any]
) -> None:
    async def exercise() -> None:
        async with client(app) as c:
            root = "accounts/C1"
            scope = "?context=api&before_step=4"

            async def history() -> dict[str, Any]:
                return {
                    part: (await c.get(root + part + scope)).raise_for_status().json()
                    for part in ("", "/activity", "/network")
                }

            async def send(i: int, step: int, origin: str, destination: str) -> None:
                (
                    await c.post(
                        "transactions",
                        json={
                            **payment,
                            "external_transaction_id": f"tx-{i}",
                            "origin_account_id": origin,
                            "destination_account_id": destination,
                            "step": step,
                        },
                    )
                ).raise_for_status()

            await send(1, 1, "C1", "C2")
            await send(2, 2, "C1", "C2")
            await send(3, 3, "C2", "C1")
            await send(4, 1, "C2", "C3")
            await send(5, 1, "C3", "C4")
            initial = await history()
            assert initial[""]["payments"] == 3 and initial[""]["amount_sent"] == "50.00"
            assert initial[""]["in_degree"] == initial[""]["out_degree"] == 1
            graph = initial["/network"]
            assert [n["account_id"] for n in graph["nodes"]] == ["C1", "C2", "C3"]
            assert graph["nodes"][0]["reciprocal_connections"] == 1
            assert graph["edges"][0] == {
                "origin_account_id": "C1",
                "destination_account_id": "C2",
                "payments": 2,
                "total_amount": "50.00",
                "first_step": 1,
                "last_step": 2,
            }
            assert len(graph["edges"]) == 3
            one = (await c.get(root + "/network" + scope + "&hops=1")).json()
            assert len(one["nodes"]) == 2 and len(one["edges"]) == 2
            assert (await c.get(root + "?before_step=4")).json()["payments"] == 0
            await send(6, 4, "C1", "C4")
            await send(7, 5, "C3", "C1")
            assert await history() == initial
            earlier = (await c.get(root + "/activity" + scope + "&limit=1&offset=1")).json()
            assert earlier["next_offset"] == 2 and earlier["items"][0]["step"] == 2
            for i in range(10, 20):
                await send(i, 1, "C1", f"C{i}")
            bounded = (await c.get(root + "/network" + scope + "&fanout=2&hops=1")).json()
            assert [n["account_id"] for n in bounded["nodes"]] == ["C1", "C10", "C2"]

    asyncio.run(exercise())


def test_priority_pagination_search_and_exact_decision(
    app: FastAPI, payment: dict[str, Any]
) -> None:
    async def exercise() -> None:
        async with client(app) as c:
            assert (await c.get("overview")).json()["risk"] == {}
            scores = []
            for i, amount in enumerate(("1.00", "5.00", "5.00", "0.00")):
                response = await c.post(
                    "transactions",
                    json={**payment, "amount": amount, "external_transaction_id": f"sample-{i}"},
                )
                scores.append(response.raise_for_status().json())
            path = "alerts?sort=risk&status=OPEN&limit=2"
            first = (await c.get(path)).raise_for_status().json()
            last = first["next_cursor"]
            assert last
            (
                await c.patch(
                    f"alerts/{last}", json={"reviewer": "A", "note": "seen", "status": "IN_REVIEW"}
                )
            ).raise_for_status()
            second = (await c.get(f"{path}&after={last}")).raise_for_status().json()
            assert second["next_cursor"] is None
            expected = sorted(scores, key=lambda p: (p["risk_score"], p["alert_id"]), reverse=True)
            assert [p["alert_id"] for p in first["items"] + second["items"]] == [
                p["alert_id"] for p in expected
            ]
            params = "q=c1&context=api&transaction_type=TRANSFER&step=3&sort=amount"
            rows = (await c.get("transactions?" + params)).raise_for_status().json()["items"]
            assert [float(row["amount"]) for row in rows] == [5, 5, 1, 0]
            assert (await c.get("transactions?q=%25")).json()["items"] == []
            key = f"transactions/{rows[0]['transaction_id']}?prediction_id="
            assert (await c.get(key + str(rows[0]["prediction_id"]))).status_code == 200
            assert (await c.get(key + str(rows[1]["prediction_id"]))).status_code == 404
            summary = (await c.get("overview")).json()
            assert sum(summary["risk"].values()) == 4 and summary["reviewing"] == 1
            assert summary["steps"] == [{"label": 3, "predictions": 4, "alerts": 4}]

    asyncio.run(exercise())


def test_case_evidence_history_conflicts_and_atomic_rollback(
    app: FastAPI, payment: dict[str, Any]
) -> None:
    async def exercise() -> None:
        async with client(app) as c:
            a, b = [
                (await c.post("transactions", json={**payment, "external_transaction_id": key}))
                .raise_for_status()
                .json()["alert_id"]
                for key in ("case-a", "case-b")
            ]
            note = {"reviewer": "Analyst", "note": "Checked receipts"}
            create = {**note, "title": "Account review", "alert_ids": [a]}
            bad = await c.post("cases", json={**create, "alert_ids": [a, 2**63 - 1]})
            assert bad.status_code == 404 and (await c.get("cases")).json()["items"] == []
            res = await c.post("cases", json=create)
            assert res.status_code == 201
            opened = res.json()
            path = f"cases/{opened['case_id']}"
            evidence = opened["evidence"][0]["snapshot"]
            assert evidence["alert_id"] == a and evidence["explanation"]["terms"]
            assert evidence["rule_hits"] and evidence["status"] == "OPEN"
            (await c.patch(f"alerts/{a}", json={**note, "status": "CLOSED"})).raise_for_status()
            assert (await c.get(path)).json() == opened
            update = {**note, "revision": 1, "status": "IN_REVIEW", "alert_ids": [b]}
            for invalid in (
                {"alert_ids": [a]},
                {"account_evidence": {"alert_id": a, "account_id": "C999"}},
            ):
                assert (await c.patch(path, json={**update, **invalid})).status_code == 409
                assert (await c.get(path)).json() == opened
            update["account_evidence"] = {"alert_id": b, "account_id": "C2"}
            changed = (await c.patch(path, json=update)).raise_for_status().json()
            assert changed["alert_ids"] == [a, b] and changed["revision"] == 2
            assert (await c.patch(path, json=update)).status_code == 409
            captured = changed["evidence"][-1]
            assert captured["kind"] == "ACCOUNT" and captured["revision"] == 2
            assert captured["snapshot"]["network"]["before_step"] == 3
            close = {**note, "status": "CLOSED", "outcome": "INCONCLUSIVE", "revision": 2}
            closed = (await c.patch(path, json=close)).raise_for_status().json()
            assert [r["status"] for r in closed["history"]] == ["OPEN", "IN_REVIEW", "CLOSED"]
            assert closed["history"][-1]["outcome"] == "INCONCLUSIVE"
            assert (await c.get("overview")).json()["active_cases"] == 0
            again = (await c.post("cases", json=create)).raise_for_status().json()
            related = (await c.get(f"cases?alert_id={a}&limit=1")).json()
            assert related["next_cursor"] == again["case_id"]
            previous = (await c.get(f"cases?after={again['case_id']}&status=CLOSED")).json()
            assert previous["items"][0]["case_id"] == opened["case_id"]
            reopened = (await c.patch(path, json={**note, "revision": 3, "status": "OPEN"})).json()
            assert reopened["outcome"] is None and len(reopened["history"]) == 4

    asyncio.run(exercise())
