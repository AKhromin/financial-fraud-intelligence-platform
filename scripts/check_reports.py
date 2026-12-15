"""Check an existing case through Nginx. The only POST requests generate read-only drafts."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any
from urllib.request import Request

from check_dashboard import BASE, OPENER, api


def check_sources(report: dict[str, Any], snapshot: dict[str, Any]) -> int:
    facts = (
        report["supporting_evidence"]
        + report["contradictory_evidence"]
        + report["information_gaps"]
    )
    by_id = {f["evidence_id"]: f for f in facts}
    assert len(facts) == len(by_id)
    assert len(set(report["highlights"])) == len(report["highlights"]) == 3
    assert report["investigation_summary"] == " ".join(
        f"[{key}] {by_id[key]['finding']}" for key in report["highlights"]
    )
    assert report["requires_human_review"] and report["recommended_next_action"] == "HUMAN_REVIEW"
    assert report["risk_assessment"] == snapshot["risk_level"]
    step = snapshot["step"]
    assert report["before_step"] == step and report["context"] == snapshot["scoring_context"]
    prefix = f"EV-{report['snapshot_id']}-"
    payment = by_id[prefix + "payment"]["data"]
    for key in ("prediction_id", "model_version", "amount", "step", "fraud_probability"):
        assert payment[key] == snapshot[key]
    hits = [
        {key: h[key] for key in ("rule_id", "version", "evidence")} for h in snapshot["rule_hits"]
    ]
    assert by_id[prefix + "rules"]["data"]["hits"] == hits
    terms = snapshot["explanation"]["terms"]
    for sign, key in ((1, "positive"), (-1, "negative")):
        if candidates := [t for t in terms if t["contribution"] * sign > 0]:
            assert by_id[prefix + key]["data"] == max(
                candidates, key=lambda t: abs(t["contribution"])
            )
    for role, field in (("sender", "origin_account_id"), ("recipient", "destination_account_id")):
        subject = snapshot[field]
        root = f"accounts/{subject}"
        scope = f"?before_step={step}&context={report['context']}"
        profile = api(root + scope)
        stats = by_id[prefix + role]["data"]
        assert all(profile[key] == value for key, value in stats.items())
        if profile["payments"]:
            latest = by_id[prefix + role + "_latest"]["data"]
            first = api(root + "/activity" + scope + "&limit=1")["items"][0]
            assert all(first[key] == value for key, value in latest.items())
            edges = by_id[prefix + role + "_network"]["data"]["edges"]
            expected = api(root + "/network" + scope)["edges"]
            assert edges == sorted(
                expected, key=lambda e: (e["origin_account_id"], e["destination_account_id"])
            )
            assert all(e["last_step"] < step for e in edges)
    return len(facts)


def check(case_id: int, compare: bool) -> dict[str, Any]:
    path = f"cases/{case_id}"
    case = api(path)
    methods = ["deterministic", "agent"] if compare else ["deterministic"]
    times: dict[str, list[float]] = {m: [] for m in methods}
    total = 0
    for i, alert in enumerate(case["alert_ids"]):
        item = next(e for e in case["evidence"] if e["alert_id"] == alert and e["kind"] == "ALERT")
        drafts: list[dict[str, Any]] = []
        # Alternate first method to share any warm-cache advantage.
        for method in reversed(methods) if i % 2 else methods:
            payload = {"revision": case["revision"], "alert_id": alert, "method": method}
            request = Request(
                BASE + "/api/v1/" + path + "/analyse",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
            )
            start = perf_counter()
            with OPENER.open(request, timeout=30) as response:
                report = json.load(response)
            times[method].append(round(1000 * (perf_counter() - start), 3))
            assert report["case_id"] == case_id and report["snapshot_id"] == item["evidence_id"]
            assert all(report[k] == v for k, v in payload.items())
            drafts.append(report)
        for other in drafts[1:]:
            for key in (
                "supporting_evidence",
                "contradictory_evidence",
                "information_gaps",
                "evidence_sha256",
            ):
                assert drafts[0][key] == other[key]
        for report in drafts:
            count = check_sources(report, item["snapshot"])
            if report["method"] == "deterministic":
                total += count
    assert case == api(path)
    return {
        "scope": "One case via the dashboard proxy. One request per linked alert and method.",
        "alerts": len(case["alert_ids"]),
        "findings_per_method": total,
        "case_unchanged": True,
        "timing_ms": {
            k: {"samples": t, "median": median(t), "max": max(t)} for k, t in times.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=int, required=True)
    parser.add_argument("--agent", action="store_true")
    args = parser.parse_args()
    result = check(args.case, args.agent)
    now = datetime.now(timezone.utc)  # noqa: UP017
    folder = Path("artifacts/wp8/http")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / now.strftime("%Y%m%dT%H%M%S%fZ.json")
    content = json.dumps({"created_at": now.isoformat(), **result}, indent=2)
    path.write_text(content + "\n")
    print(path, content)


if __name__ == "__main__":
    main()
