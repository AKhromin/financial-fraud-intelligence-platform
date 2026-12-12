import { useState } from "react"
import { arc, pie } from "d3-shape"
import type { Metrics, OverviewData, Page, Payment } from "./types"
import { Badge, human, Icon, Load, number, precise, risks, Section } from "./ui"
import { Payments } from "./Explorer"

function RiskDistribution({ risk }: Pick<OverviewData, "risk">) {
  const series = risks.map((level) => ({ level, count: risk[level] ?? 0 }))
  const arcs = pie<(typeof series)[number]>()
    .sort(null)
    .value((d) => d.count)(series)
  const path = arc<(typeof arcs)[number]>().innerRadius(70).outerRadius(88)
  const total = series.reduce((acc, x) => acc + x.count, 0)
  return (
    <Section title="Risk distribution">
      <div className="distribution">
        <svg role="img" aria-label={number(total) + " predictions by risk level"} viewBox="-100 -100 200 200">
          <circle r={79} stroke="#eef1f6" fill="none" strokeWidth={18} />
          {arcs.map((d) => (
            <path key={d.data.level} d={path(d) ?? ""} className={d.data.level}>
              <title>{human(d.data.level) + " · " + number(d.data.count)}</title>
            </path>
          ))}
          <text textAnchor="middle" y="3" fontSize={total > 999999 ? 21 : 30} fontWeight="650">
            {number(total)}
          </text>
          <text textAnchor="middle" y="24" fontSize="13" fill="#687890">
            Predictions
          </text>
        </svg>
        <div className="legend">
          {series.map(({ level, count }) => (
            <a key={level} href={"#/transactions?risk=" + level}>
              <i className={"dot " + level} />
              {human(level)}
              <b>{number(count)}</b>
            </a>
          ))}
        </div>
      </div>
    </Section>
  )
}

function ActivityChart({ steps, types }: Pick<OverviewData, "steps" | "types">) {
  const [byStep, setByStep] = useState(steps.length > 1)
  const data = byStep ? steps : types
  const max = Math.max(...data.map((row) => row.predictions), 1)
  return (
    <Section
      title="Scoring activity"
      action={
        <div className="switch">
          <button aria-pressed={!byStep} onClick={() => setByStep(false)}>
            By type
          </button>
          <button aria-pressed={byStep} onClick={() => setByStep(true)}>
            By step
          </button>
        </div>
      }
    >
      {!data.length ? (
        <p className="empty">Run a replay to see activity.</p>
      ) : (
        <div className="bars">
          <div className="bar-row bar-head">
            <span>{byStep ? "Step" : "Type"}</span>
            <span />
            <span>Scores</span>
            <span>Alerts</span>
          </div>
          {data.map((row) => {
            const filter = byStep ? "step=" + row.label : "transaction_type=" + row.label
            return (
              <div key={row.label} className="bar-row">
                <a href={"#/transactions?" + filter}>{human(String(row.label))}</a>
                <svg aria-hidden="true" height="12" width="100%">
                  <rect fill="#eff3f8" rx="4" width="100%" height="12" />
                  <rect fill="#25857f" rx="4" width={(100 * row.predictions) / max + "%"} height="12" />
                </svg>
                <b>{number(row.predictions)}</b>
                <a className={"bar-alert" + (row.alerts ? " hot" : "")} href={"#/alerts?" + filter}>
                  {number(row.alerts)}
                </a>
              </div>
            )
          })}
        </div>
      )}
      {byStep && steps.length === 24 && <small>Showing the latest 24 scored steps.</small>}
    </Section>
  )
}

export function Overview() {
  return (
    <div className="stack">
      <Load<OverviewData> path="overview">
        {(data) => (
          <>
            <Load<Metrics> path="metrics">
              {(m) => (
                <div className="stats">
                  {(
                    [
                      [
                        "transactions",
                        "Transactions",
                        number(m.transactions),
                        number(m.predictions) + " predictions",
                        "transactions",
                      ],
                      [
                        "alerts",
                        "Open alerts",
                        number(m.open_alerts),
                        number(data.critical_open) + " critical · " + number(data.reviewing) + " in review",
                        "alerts?status=OPEN",
                      ],
                      ["cases", "Active cases", number(data.active_cases), "Open and in review", "cases"],
                      [
                        "clock",
                        "Median inference",
                        precise(m.median_model_ms),
                        "P95 · " + precise(m.p95_model_ms) + " ms",
                        "models",
                      ],
                    ] as const
                  ).map(([icon, label, val, caption, url]) => (
                    <a className={"panel stat " + icon} href={"#/" + url} key={label}>
                      <div>
                        {label}
                        <span className="tile">
                          <Icon name={icon} />
                        </span>
                      </div>
                      <strong>
                        {val}
                        {icon === "clock" && <em> ms</em>}
                      </strong>
                      <small>{caption}</small>
                    </a>
                  ))}
                </div>
              )}
            </Load>
            <div className="charts">
              <ActivityChart {...data} />
              <RiskDistribution risk={data.risk} />
            </div>
          </>
        )}
      </Load>
      <Section
        title="Priority alerts"
        action={
          <a href="#/alerts?status=OPEN" className="inline">
            View open queue <Icon name="arrow" />
          </a>
        }
      >
        <Load<Page<Payment>> path="alerts?sort=risk&status=OPEN&limit=5">
          {(page) =>
            page.items.length ? (
              <Payments items={page.items} alerts />
            ) : (
              <div className="empty">
                <Badge text="OPEN" /> No alerts waiting for review.
              </div>
            )
          }
        </Load>
      </Section>
    </div>
  )
}
