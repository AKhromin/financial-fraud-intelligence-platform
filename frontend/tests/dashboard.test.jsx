import assert from "node:assert/strict"
import test from "node:test"
import { renderToStaticMarkup as render } from "react-dom/server"
import { Graph } from "../src/Accounts"
import { Brief, CaseReport } from "../src/CaseReport"
import { Evidence } from "../src/Evidence"
import { pages, Payments } from "../src/Explorer"
import { accountUrl, money, query } from "../src/ui"

test("links carry the exclusive step and context, including step zero", () => {
  assert.equal(accountUrl("C9", 0, "api"), "#/accounts/C9?before_step=0&context=api")
  assert.equal(query({ q: "a & b", risk: "", step: 601 }), "?q=a+%26+b&step=601")
  assert.equal(money("987654321098765432.01"), "987,654,321,098,765,432.01")
})

test("cursor navigation retains the filter and sort order", () => {
  const { path, pager } = pages("alerts", new URLSearchParams("pages=15,27"), {
    sort: "risk",
    status: "OPEN",
  })
  assert.equal(path, "alerts?sort=risk&status=OPEN&limit=15&after=27")
  const html = render(pager(45))
  assert.match(html, /status=OPEN&amp;pages=15"/)
  assert.match(html, /pages=15%2C27%2C45/)
})

test("a payment links to the exact prediction, its alert and both account histories", () => {
  const item = {
    transaction_id: 2,
    prediction_id: 7,
    amount: "20.00",
    step: 9,
    scoring_context: "replay",
    external_transaction_id: "paysim-55",
    transaction_type: "TRANSFER",
    alert_id: 3,
    status: "OPEN",
    origin_account_id: "C1",
    destination_account_id: "C2",
    risk_level: "HIGH",
    risk_score: 76,
  }
  const html = render(<Payments items={[item]} alerts={false} />)
  assert.match(html, /transactions\/2\?prediction_id=7/)
  assert.match(html, /alerts\/3/)
  for (const id of ["C1", "C2"])
    assert.ok(html.includes("accounts/" + id + "?before_step=9&amp;context=replay"))
})

test("margin signs and separate rule observations survive rendering", () => {
  const item = {
    explanation: {
      base: 1,
      raw_margin: 2,
      terms: [
        { feature: "amount", value: 2, contribution: 2 },
        { feature: "age", value: null, contribution: -1 },
      ],
    },
    features: { age: null },
    rule_hits: [
      {
        rule_id: "NEW",
        version: 1,
        severity: "LOW",
        description: "New",
        evidence: { feature: "new", observed: true, minimum: 1 },
        detected_at: "2026-01-01T00:00:00Z",
      },
    ],
  }
  const html = render(<Evidence item={item} />)
  for (const label of ["+2.000", "-1.000", "Missing", "Rule evidence", "true"])
    assert.ok(html.includes(label))
})

test("the graph renders two hops, reciprocal arrows, cross-links and an isolated root", () => {
  const nodes = ["C1", "C2", "C3", "C4"].map((account_id, i) => ({
    account_id,
    distance: [0, 1, 1, 2][i],
    in_degree: 1,
    out_degree: 2,
    reciprocal_connections: 1,
    betweenness: 0.5,
    strong_component: 1,
  }))
  const edges = [
    [0, 1],
    [1, 0],
    [0, 2],
    [1, 2],
    [2, 3],
  ].map(([a, b]) => ({
    origin_account_id: nodes[a].account_id,
    destination_account_id: nodes[b].account_id,
    payments: 1,
    total_amount: "1.50",
    first_step: 1,
    last_step: 1,
  }))
  const data = { account_id: "C1", hops: 2, fanout: 4, strong_components: 3, nodes, edges }
  const html = render(<Graph data={data} />)
  assert.equal(html.match(/marker-end=/g).length, edges.length)
  assert.equal(html.match(/role="button"/g).length, nodes.length)
  assert.doesNotMatch(html, /undefined|NaN/)
  assert.match(render(<Graph data={{ ...data, nodes: nodes.slice(0, 1), edges: [] }} />), /No earlier links/)
})

test("reports require a reviewer and distinguish highlights, counterevidence and gaps", () => {
  const actions = render(<CaseReport item={{ alert_ids: [2, 5], case_id: 1, revision: 3 }} />)
  assert.match(actions, /Human review required/)
  assert.match(actions, /Alert #5/)
  assert.doesNotMatch(actions, /<form/)
  const fact = (id) => ({ evidence_id: id, source: "account_history", finding: "<example>", data: { step: 3 } })
  const html = render(<Brief report={{
    method: "agent", alert_id: 2, revision: 3, risk_assessment: "HIGH", snapshot_id: 1,
    context: "replay", before_step: 4, highlights: ["EV-a", "EV-b", "EV-c"],
    supporting_evidence: [fact("EV-a")], contradictory_evidence: [fact("EV-b")],
    information_gaps: [fact("EV-c")],
  }} />)
  for (const label of ["Local AI", "EV-a", "EV-b", "EV-c", "before step 4", "Information gaps",
                       "Terms lowering", "Download report JSON", "&lt;example&gt;"])
    assert.ok(html.includes(label))
  assert.doesNotMatch(html, /<example>|undefined|Save findings/)
})
