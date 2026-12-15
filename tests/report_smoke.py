"""End-to-end check. Create a case only in the disposable CI project."""

import json
import os
from typing import Any
from urllib.request import ProxyHandler, Request, build_opener

OPENER = build_opener(ProxyHandler({}))


def api(path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    port = int(os.getenv("FFIP_DASHBOARD_PORT", "3000"))
    url = f"http://127.0.0.1:{port}/api/v1/" + path
    payload = json.dumps(body).encode() if body is not None else None
    request = Request(url, data=payload, headers={"Content-Type": "application/json"})
    with OPENER.open(request, timeout=20) as response:
        result: dict[str, Any] = json.load(response)
        return result


def main() -> None:
    if os.getenv("FFIP_CI_FIXTURE") != "1":
        raise RuntimeError("Run only in the disposable CI project")
    alert = api("alerts?sort=recent&limit=1")["items"][0]
    case = api(
        "cases",
        {
            "title": "CI check",
            "alert_ids": [alert["alert_id"]],
            "reviewer": "CI",
            "note": "This note must stay private",
        },
    )
    scope = {"revision": case["revision"], "alert_id": alert["alert_id"]}
    path = f"cases/{case['case_id']}"
    first = api(path + "/analyse", scope)
    assert first == api(path + "/analyse", scope)
    assert first["method"] == "deterministic" and first["requires_human_review"]
    assert first["before_step"] == alert["step"] and len(first["highlights"]) == 3
    assert "This note must stay private" not in json.dumps(first)
    assert api(path) == case
    print("Verified deterministic draft and unchanged case through Nginx")


if __name__ == "__main__":
    main()
