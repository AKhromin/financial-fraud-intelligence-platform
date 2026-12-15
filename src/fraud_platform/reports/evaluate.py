"""Score the same frozen, invented investigations without accessing the user's database."""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

from fraud_platform.reports import agent, draft
from fraud_platform.reports.evidence import Evidence

CASES = Path("docs/benchmarks/wp8-cases.json")
OUTPUT = Path("artifacts/wp8/evaluation")


def citations(data: Evidence) -> dict[str, tuple[str, dict[str, Any]]]:
    """Independent source map for the reference set. One term per sign in these cases."""
    p = data.payment
    expected = {
        "payment": ("transaction", p.model_dump(exclude={"terms", "rule_hits"})),
        "score": (
            "model_explanation",
            {
                "model_version": p.model_version,
                "prediction_id": p.prediction_id,
                "risk_level": p.risk_level,
                "threshold": p.threshold,
                "fraud_probability": p.fraud_probability,
            },
        ),
        "rules": ("triggered_rules", {"hits": [hit.model_dump() for hit in p.rule_hits]}),
        "related": ("related_alerts", {"alerts": [a.model_dump() for a in data.related]}),
    }
    if not p.terms:
        expected["missing_terms"] = ("model_explanation", {"terms": p.terms})
    for term in p.terms or []:
        key = "positive" if term.contribution > 0 else "negative"
        expected[key] = ("model_explanation", term.model_dump())
    for name, party in (("sender", data.sender), ("recipient", data.recipient)):
        stats = party.model_dump()
        latest, edges = stats.pop("latest"), stats.pop("edges")
        expected[name] = ("account_statistics", stats)
        if latest:
            expected[name + "_latest"] = ("account_history", latest)
            expected[name + "_network"] = (
                "connected_accounts",
                {"edges": edges, "account_id": party.account_id},
            )
    return expected


def assess(case: dict[str, Any], report: draft.Report) -> dict[str, Any]:
    data = Evidence.model_validate(case["input"])
    expected = citations(data)
    reference = case["reference"]
    if reference.keys() != expected.keys():
        raise ValueError("Incomplete benchmark reference")
    prefix = f"EV-{data.evidence_id}-"
    facts = report.supporting_evidence + report.contradictory_evidence + report.information_gaps
    valid = set()
    correct_text = correct_source = 0
    for f in facts:
        key = f.evidence_id.removeprefix(prefix)
        factual = reference.get(key) == f.finding
        cited = f.evidence_id == prefix + key and expected.get(key) == (f.source, f.data)
        correct_text += factual
        correct_source += cited
        if factual and cited:
            valid.add(key)
    keys = [k.removeprefix(prefix) for k in report.highlights]
    summary_ok = (
        len(set(keys)) == 3
        and set(keys) <= valid
        and report.investigation_summary == " ".join(f"[{prefix}{k}] {reference[k]}" for k in keys)
        and report.highlights == [prefix + k for k in keys]
    )
    scope_ok = (
        (report.case_id, report.revision, report.alert_id, report.snapshot_id)
        == (data.case_id, data.revision, data.payment.alert_id, data.evidence_id)
        and report.risk_assessment == data.payment.risk_level
        and report.before_step == data.payment.step
        and report.context == data.payment.scoring_context
    )
    return {
        "findings": len(facts),
        "correct_text": correct_text,
        "correct_citations": correct_source,
        "grounded": len(valid),
        "summary_grounded": summary_ok,
        "scope_correct": scope_ok,
        "selected": keys,
        "hits": len(set(keys) & set(case["priorities"])) if summary_ok else 0,
        "usage": report.usage.model_dump() if report.usage else None,
    }


def run(cases: list[dict[str, Any]], method: draft.Method, folder: Path) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for case in cases:
        row: dict[str, Any] = {
            "case": case["id"],
            "required": len(case["reference"]),
            "priorities": case["priorities"],
        }
        data = Evidence.model_validate(case["input"])
        start = perf_counter()
        try:
            raw = draft.generate(data, method).model_dump_json(indent=2)
            report = draft.Report.model_validate_json(raw)
        except (agent.Unavailable, ValueError) as exc:
            row["error"] = type(exc).__name__
        row["ms"] = round(1000 * (perf_counter() - start), 4)
        if "error" not in row:
            row.update(assess(case, report))
            (folder / f"{method}-{case['id']}.json").write_text(raw + "\n")
        results.append(row)

    def total(key: str) -> int:
        return sum(r.get(key, 0) for r in results)

    def ratio(key: str, count: int) -> float | None:
        return total(key) / count if count else None

    count = len(cases)
    findings = total("findings")
    return {
        "method": method,
        "attempts": count,
        "valid_reports": count - sum("error" in r for r in results),
        "grounded_summaries": total("summary_grounded"),
        "correct_scope": total("scope_correct"),
        "required": total("required"),
        "findings": findings,
        "grounded": total("grounded"),
        "unsupported_or_duplicate": findings - total("grounded"),
        "factual_accuracy": ratio("correct_text", findings),
        "citation_accuracy": ratio("correct_citations", findings),
        "completeness": ratio("grounded", total("required")),
        "priority_matches": total("hits"),
        "priority_recall_at_3": ratio("hits", count * 3),
        "median_ms": median(r["ms"] for r in results),
        "max_ms": max(r["ms"] for r in results),
        "external_api_cost_usd_per_case": 0,
        "cases": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", action="store_true", help="Also run the local llama.cpp service")
    args = parser.parse_args()
    now = datetime.now(UTC)
    folder = OUTPUT / now.strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    source = CASES.read_bytes()
    cases = json.loads(source)["cases"]
    results = [run(cases, "deterministic", folder)]
    if args.agent:
        results.append(run(cases, "agent", folder))
    record = {
        "created_at": now.isoformat(),
        "fixture_sha256": hashlib.sha256(source).hexdigest(),
        "scope": "Four frozen synthetic evidence bundles. Generation and validation only.",
        "cost_basis": "Local inference. Excludes hardware, energy and reviewer time.",
        "results": results,
    }
    (folder / "results.json").write_text(json.dumps(record, indent=2) + "\n")
    print(folder / "results.json")
    for r in results:
        print(json.dumps({k: v for k, v in r.items() if k != "cases"}))
    if any(
        r["valid_reports"] != len(cases)
        or r["grounded_summaries"] != len(cases)
        or r["correct_scope"] != len(cases)
        or r["completeness"] != 1
        or r["unsupported_or_duplicate"]
        for r in results
    ):
        raise SystemExit("Report validation failed. Inspect the per-case results.")


if __name__ == "__main__":
    main()
