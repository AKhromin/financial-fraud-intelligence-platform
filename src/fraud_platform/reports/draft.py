"""Render cited claims once. Only their priority can vary between methods."""

import hashlib
from typing import Any, Literal

from pydantic import Field

from fraud_platform.api.schemas import Context, Input, Level, RowId, Step
from fraud_platform.investigations.accounts import describe_graph
from fraud_platform.reports import agent
from fraud_platform.reports.evidence import Evidence, Party

type Method = Literal["deterministic", "agent"]
type Section = Literal["supporting_evidence", "contradictory_evidence", "information_gaps"]
type Source = Literal[
    "transaction",
    "model_explanation",
    "triggered_rules",
    "account_statistics",
    "account_history",
    "connected_accounts",
    "related_alerts",
]


class Request(Input):
    alert_id: RowId
    revision: RowId
    method: Method = "deterministic"


class Finding(Input):
    evidence_id: str
    source: Source
    finding: str
    data: dict[str, Any]


class Report(Input):
    case_id: RowId
    revision: RowId
    alert_id: RowId
    snapshot_id: RowId
    context: Context
    before_step: Step
    evidence_sha256: str
    method: Method
    investigation_summary: str
    highlights: list[str] = Field(min_length=3, max_length=3)
    supporting_evidence: list[Finding]
    contradictory_evidence: list[Finding]
    information_gaps: list[Finding]
    risk_assessment: Level
    recommended_next_action: Literal["HUMAN_REVIEW"] = "HUMAN_REVIEW"
    requires_human_review: Literal[True] = True
    usage: agent.Usage | None


class Catalogue:
    """Approved tools over one validated read. No conversation or free-form model claims."""

    def __init__(self, evidence: Evidence):
        self.evidence = evidence
        self.sections: dict[Section, list[Finding]] = {
            "supporting_evidence": [],
            "contradictory_evidence": [],
            "information_gaps": [],
        }
        self.options: dict[str, Finding] = {}
        self.transaction()
        self.explanation()
        self.rules()
        self.account("sender", evidence.sender)
        self.account("recipient", evidence.recipient)
        self.related_alerts()

    def add(
        self,
        key: str,
        source: Source,
        finding: str,
        data: dict[str, Any],
        section: Section = "supporting_evidence",
        *,
        highlight: bool = True,
    ) -> None:
        item = Finding(
            evidence_id=f"EV-{self.evidence.evidence_id}-{key}",
            source=source,
            finding=finding,
            data=data,
        )
        self.sections[section].append(item)
        if highlight:
            self.options[key] = item

    def transaction(self) -> None:
        p = self.evidence.payment
        self.add(
            "payment",
            "transaction",
            f"{p.external_transaction_id} · {p.transaction_type} of {p.amount} units "
            f"from {p.origin_account_id} to {p.destination_account_id} at step {p.step}.",
            p.model_dump(exclude={"terms", "rule_hits"}),
            highlight=False,
        )
        self.add(
            "score",
            "model_explanation",
            f"{p.model_version} assigned {p.risk_level} risk "
            f"with calibrated probability {p.fraud_probability:.6f}.",
            p.model_dump(
                include={
                    "prediction_id",
                    "model_version",
                    "risk_level",
                    "fraud_probability",
                    "threshold",
                }
            ),
            highlight=False,
        )

    def explanation(self) -> None:
        terms = self.evidence.payment.terms
        if not terms:
            self.add(
                "missing_terms",
                "model_explanation",
                "No model contributions were captured.",
                {"terms": terms},
                "information_gaps",
            )
            return
        if not any(t.contribution for t in terms):
            self.add(
                "flat_terms",
                "model_explanation",
                "All captured model contributions were zero.",
                {"terms": [t.model_dump() for t in terms]},
                "information_gaps",
            )
            return
        for sign, key in ((1, "positive"), (-1, "negative")):
            term = max(terms, key=lambda t: t.contribution * sign)
            if term.contribution * sign > 0:
                self.add(
                    key,
                    "model_explanation",
                    f"{term.feature} contributed {term.contribution:+.6g} to the raw model margin.",
                    term.model_dump(),
                    "supporting_evidence" if sign > 0 else "contradictory_evidence",
                )

    def rules(self) -> None:
        hits = self.evidence.payment.rule_hits
        details = [
            f"{hit.rule_id} v{hit.version} ({hit.evidence.feature} = {hit.evidence.observed}, "
            f"minimum {hit.evidence.minimum:g})"
            for hit in hits
        ]
        self.add(
            "rules",
            "triggered_rules",
            "Triggered " + ", ".join(details) + "." if hits else "No rule hits were recorded.",
            {"hits": [h.model_dump() for h in hits]},
            highlight=bool(hits),
        )

    def account(self, role: str, party: Party) -> None:
        label = role.capitalize()
        stats = party.model_dump(exclude={"edges", "latest"})
        if not party.payments:
            self.add(
                role,
                "account_statistics",
                f"No {role} history before step {party.before_step}.",
                stats,
                "information_gaps",
            )
            return
        self.add(
            role,
            "account_statistics",
            f"{label} had {party.payments} earlier "
            f"{'payment' if party.payments == 1 else 'payments'}. Sent {party.amount_sent} "
            f"and received {party.amount_received} units.",
            stats,
        )
        latest = party.latest
        assert latest is not None
        self.add(
            role + "_latest",
            "account_history",
            f"One payment in the {role}’s latest active hour was {latest.external_transaction_id} "
            f"for {latest.amount} units at step {latest.step}.",
            latest.model_dump(),
            highlight=False,
        )
        edges = [edge.model_dump() for edge in party.edges]
        root = describe_graph(party.account_id, edges)["nodes"][0]
        self.add(
            role + "_network",
            "connected_accounts",
            f"{label} network includes {root['in_degree']} incoming, "
            f"{root['out_degree']} outgoing and {root['reciprocal_connections']} "
            f"two-way {'connection' if root['reciprocal_connections'] == 1 else 'connections'} "
            "within two hops and four neighbours per expansion.",
            {"account_id": party.account_id, "edges": edges},
        )

    def related_alerts(self) -> None:
        items = self.evidence.related
        ids = ", ".join(f"#{a.alert_id} at step {a.step}" for a in items)
        self.add(
            "related",
            "related_alerts",
            f"Earlier alerts sharing a party (up to five) include {ids}."
            if items
            else "No earlier alerts shared a party in this scoring context.",
            {"alerts": [a.model_dump() for a in items]},
            highlight=bool(items),
        )

    def brief(self, method: Method) -> tuple[list[Finding], agent.Usage | None]:
        # A fixed heuristic gives immediate rule and prior alert evidence precedence.
        priority = (
            "rules",
            "related",
            "positive",
            "negative",
            "missing_terms",
            "flat_terms",
            "sender",
            "recipient",
            "sender_network",
            "recipient_network",
        )
        usage = None
        if method == "agent":
            options = {k: v.finding for k, v in self.options.items()}
            keys, usage = agent.choose(options)
        else:
            keys = [k for k in priority if k in self.options][:3]
        return [self.options[key] for key in keys], usage


def generate(evidence: Evidence, method: Method) -> Report:
    catalogue = Catalogue(evidence)
    brief, usage = catalogue.brief(method)
    return Report(
        case_id=evidence.case_id,
        revision=evidence.revision,
        alert_id=evidence.payment.alert_id,
        snapshot_id=evidence.evidence_id,
        context=evidence.payment.scoring_context,
        before_step=evidence.payment.step,
        evidence_sha256=hashlib.sha256(evidence.model_dump_json().encode()).hexdigest(),
        method=method,
        investigation_summary=" ".join(f"[{item.evidence_id}] {item.finding}" for item in brief),
        highlights=[item.evidence_id for item in brief],
        supporting_evidence=catalogue.sections["supporting_evidence"],
        contradictory_evidence=catalogue.sections["contradictory_evidence"],
        information_gaps=catalogue.sections["information_gaps"],
        risk_assessment=evidence.payment.risk_level,
        usage=usage,
    )
