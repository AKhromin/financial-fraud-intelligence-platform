import { useContext, useState } from "react"
import type { Investigation, Risk } from "./types"
import { Badge, human, refreshContext, request, Section } from "./ui"

type Method = "deterministic" | "agent"
type Finding = {
  evidence_id: string
  source: string
  finding: string
  data: Record<string, unknown>
}
type Draft = {
  method: Method
  case_id: number
  revision: number
  alert_id: number
  snapshot_id: number
  before_step: number
  context: string
  evidence_sha256: string
  risk_assessment: Risk
  highlights: string[]
  supporting_evidence: Finding[]
  contradictory_evidence: Finding[]
  information_gaps: Finding[]
}

function download(report: Draft) {
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" })
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = `case-${report.case_id}-r${report.revision}-alert-${report.alert_id}-${report.method}.json`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function Citation({ item }: { item: Finding }) {
  return (
    <details className="citation">
      <summary>
        {item.finding}
        <small>{item.evidence_id} · {human(item.source)}</small>
      </summary>
      <pre>{JSON.stringify(item.data, null, 2)}</pre>
    </details>
  )
}

export function Brief({ report }: { report: Draft }) {
  const groups: [string, Finding[]][] = [
    ["Supporting evidence", report.supporting_evidence],
    ["Terms lowering the model margin", report.contradictory_evidence],
    ["Information gaps", report.information_gaps],
  ]
  const items = groups.flatMap(([, rows]) => rows)
  return (
    <article className="brief">
      <div className="split">
        <b>{report.method === "agent" ? "Local AI" : "Fixed rules"} · Alert #{report.alert_id}</b>
        <span className="inline">Model risk <Badge text={report.risk_assessment} /></span>
      </div>
      <small>
        Revision {report.revision} · Snapshot #{report.snapshot_id} · {human(report.context)} history before step{" "}
        {report.before_step}
      </small>
      <h3>Review priorities</h3>
      <div className="priorities">
        {report.highlights.map((id) => (
          <Citation key={id} item={items.find((f) => f.evidence_id === id)!} />
        ))}
      </div>
      <details className="all-findings">
        <summary>All findings and sources ({items.length})</summary>
        {groups.map(([title, rows]) => (
          <div key={title}>
            <h3>{title}</h3>
            {rows.map((f) => <Citation key={f.evidence_id} item={f} />)}
            {!rows.length && <small>None recorded in this report.</small>}
          </div>
        ))}
      </details>
      <small>
        Historical queries use the data available now. Late entries can change the results. Payment links
        cannot establish ownership. Model contributions do not establish causation.
      </small>
      <button onClick={() => download(report)}>Download report JSON</button>
    </article>
  )
}

export function CaseReport({ item }: { item: Investigation }) {
  const { agentEnabled } = useContext(refreshContext)
  const [alert, setAlert] = useState(item.alert_ids[0])
  const [reports, setReports] = useState<Partial<Record<Method, Draft>>>({})
  const [method, setMethod] = useState<Method>("deterministic")
  const [busy, setBusy] = useState<Method>()
  const [error, setError] = useState("")
  const current = reports[method]

  async function show(target: Method) {
    setError("")
    if (reports[target]) {
      setMethod(target)
      return
    }
    setBusy(target)
    try {
      const report = await request<Draft>("cases/" + item.case_id + "/analyse", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ revision: item.revision, alert_id: alert, method: target }),
      })
      if (current && current.evidence_sha256 !== report.evidence_sha256)
        throw new Error("Historical evidence changed. Refresh the case before comparing drafts.")
      setReports({ ...reports, [target]: report })
      setMethod(target)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(undefined)
    }
  }

  return (
    <Section title="Investigation report" action={<span className="review-required">Human review required</span>}>
      <p className="muted">
        Inspect three priorities and expand any finding to check its source. Only a reviewer can record an outcome.
      </p>
      {item.alert_ids.length > 1 && (
        <label>
          Linked alert
          <select value={alert} disabled={!!busy} onChange={(event) => {
            setAlert(Number(event.target.value))
            setReports({})
            setError("")
          }}>
            {item.alert_ids.map((id) => <option key={id} value={id}>Alert #{id}</option>)}
          </select>
        </label>
      )}
      <div className="links report-actions">
        {(["deterministic", "agent"] as const).map((target) => (
          (target === "deterministic" || agentEnabled) && (
            <button key={target} disabled={!!busy}
              className={(current?.method ?? "deterministic") === target ? "primary" : ""}
              aria-pressed={!!current && method === target} onClick={() => show(target)}>
              {busy === target ? "Preparing…" : target === "agent" ? "Local AI ranking" : "Deterministic report"}
            </button>
          )
        ))}
      </div>
      {!agentEnabled && <small>Start with <code>make wp8-agent</code> to compare local AI ranking.</small>}
      {error && <p role="alert" className="error">{error}</p>}
      {current && <Brief key={method} report={current} />}
    </Section>
  )
}
