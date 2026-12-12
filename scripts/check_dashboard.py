"""Read-only end-to-end checks against the local dashboard, including its API proxy."""

import json
import os
from typing import Any
from urllib.parse import quote
from urllib.request import ProxyHandler, build_opener

BASE = "http://127.0.0.1:" + str(int(os.getenv("FFIP_DASHBOARD_PORT", "3000")))
OPENER = build_opener(ProxyHandler({}))


def read(path: str) -> bytes:
    with OPENER.open(BASE + path, timeout=20) as response:
        return bytes(response.read())


def api(path: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(read("/api/v1/" + path))
    return result


def main() -> None:
    assert b"/main.js" in read("/") and read("/main.css") and read("/main.js")
    assert json.loads(read("/ready"))["status"] == "ready"
    overview = api("overview")
    metrics = api("metrics")
    assert sum(overview["risk"].values()) == metrics["predictions"] > 0
    assert sum(t["alerts"] for t in overview["types"]) == metrics["alerts"] > 0
    assert api("models/current")["version"] == metrics["model_version"]
    queue = api("alerts?sort=risk&limit=10")["items"]
    scores = [row["risk_score"] for row in queue]
    assert scores == sorted(scores, reverse=True)
    alert = api(f"alerts/{queue[0]['alert_id']}")
    assert alert["explanation"]["terms"]
    selected = api(f"transactions/{alert['transaction_id']}?prediction_id={alert['prediction_id']}")
    assert selected["alert_id"] == alert["alert_id"]
    step = alert["step"]
    for account in (alert["origin_account_id"], alert["destination_account_id"]):
        root = "accounts/" + quote(account, safe="")
        scope = f"?before_step={step}&context={alert['scoring_context']}"
        assert api(root + scope)["account_id"] == account
        assert all(row["step"] < step for row in api(root + "/activity" + scope)["items"])
        graph = api(root + "/network" + scope)
        assert graph["nodes"][0]["account_id"] == account and len(graph["nodes"]) <= 21
        assert all(edge["last_step"] < step for edge in graph["edges"])
    assert isinstance(api("cases")["items"], list)
    print(
        f"Verified dashboard assets, {metrics['predictions']} predictions, {metrics['alerts']} "
        f"alerts, explanations, account history, graphs and cases. Open {BASE}"
    )


if __name__ == "__main__":
    main()
