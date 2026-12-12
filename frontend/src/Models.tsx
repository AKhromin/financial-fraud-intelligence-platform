import { Facts, human, Load, number, percent, precise, Section } from "./ui"
import type { Metrics, Model } from "./types"

function Monitoring({ monitoring: report }: Model) {
  if (!report)
    return (
      <Section title="Monitoring">
        <p className="muted">
          No matching WP6 report for this experiment. Register the model and run monitoring to populate this
          view.
        </p>
      </Section>
    )
  const p = report.performance,
    w = report.window
  return (
    <>
      <Section title="Delayed outcomes">
        <p>
          Steps {w.start}–{w.end} · As of step {w.as_of} · {w.delay} hour delay
        </p>
        <Facts
          items={[
            ["Mature labels", number(report.labelled)],
            ["Pending", number(report.pending)],
          ]}
        />
        {p ? (
          <>
            <Facts
              items={[
                ["Precision", percent(p.precision)],
                ["Recall", percent(p.recall)],
                ["Brier score", p.brier.toPrecision(4)],
              ]}
            />
            <h3>Calibration on mature labels</h3>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Bin</th>
                    <th>Rows</th>
                    <th>Predicted</th>
                    <th>Observed</th>
                  </tr>
                </thead>
                <tbody>
                  {p.reliability.map((r) => (
                    <tr key={r.bin}>
                      <td>{r.bin}</td>
                      <td>{r.rows}</td>
                      <td>{percent(r.predicted)}</td>
                      <td>{percent(r.observed)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p>No mature outcomes in this report.</p>
        )}
      </Section>
      <Section title="Distribution drift">
        <small>Total variation from the WP6 reference period</small>
        <Facts
          items={Object.entries(report.total_variation).map(([key, n]) => [human(key), precise(n, 4)])}
        />
        <p className="notice">
          {report.warnings.length
            ? "Report warnings · " + report.warnings.map((k) => human(k.replace("drift.", ""))).join(", ")
            : "No report warnings."}
        </p>
      </Section>
    </>
  )
}
export function Models() {
  return (
    <div className="columns">
      <div className="stack">
        <Load<Model> path="models/current">
          {(m) => (
            <>
              <Section title="Active policy">
                <Facts
                  items={[
                    ["Model", m.version],
                    ["Deployment", m.deployment === "approved" ? "Approved" : "Research demo"],
                    [
                      "Candidate",
                      m.candidate.family + " · " + m.candidate.group + " · " + m.candidate.strategy,
                    ],
                    ["Inputs", m.columns.length],
                    ["Alert threshold", m.threshold === null ? "Disabled" : percent(m.threshold)],
                    ["Calibration slope", precise(m.calibration.slope, 5)],
                    ["Intercept", precise(m.calibration.intercept, 5)],
                    ["Registry version", m.lineage?.registry_version ?? "Unregistered"],
                    ["MLflow run", m.lineage?.run_id ?? "—"],
                  ]}
                />
              </Section>
              <Monitoring {...m} />
            </>
          )}
        </Load>
      </div>
      <Section title="Scoring service">
        <Load<Metrics> path="metrics">
          {(m) => (
            <>
              <p>Last {number(m.operations.requests)} requests in this process</p>
              <Facts
                items={[
                  ["Requests / s", precise(m.operations.requests_per_second)],
                  ["Errors", m.operations.errors],
                  ["Server errors", m.operations.server_errors],
                  ["Request p95 (ms)", precise(m.operations.request_ms?.p95)],
                  ["Database p95 (ms)", precise(m.operations.database_ms?.p95)],
                ]}
              />
              <h3>All stored predictions</h3>
              <Facts
                items={[
                  ["Predictions", number(m.predictions)],
                  ["Alerts", number(m.alerts)],
                  ["Model median (ms)", precise(m.median_model_ms)],
                  ["Model p95 (ms)", precise(m.p95_model_ms)],
                ]}
              />
            </>
          )}
        </Load>
        <p className="muted">
          Request statistics reset on restart. Replay results on synthetic data do not establish production
          performance.
        </p>
      </Section>
    </div>
  )
}
