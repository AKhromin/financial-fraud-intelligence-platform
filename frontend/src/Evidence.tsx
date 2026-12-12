import { useContext, useState } from "react"
import type { Case, Detail, Page } from "./types"
import {
  accountUrl,
  Badge,
  Facts,
  human,
  Load,
  money,
  percent,
  precise,
  refreshContext,
  SaveForm,
  Section,
  time,
  value,
} from "./ui"
import { StatusSelect } from "./Explorer"

function Contributions({ item }: { item: Detail }) {
  const [all, setAll] = useState(false)
  const shap = item.explanation
  if (!shap)
    return (
      <p className="muted">This prediction did not trigger an alert. No TreeSHAP explanation was stored.</p>
    )
  const max = Math.max(...shap.terms.map((t) => Math.abs(t.contribution)), 0.00001)
  return (
    <>
      <p className="muted">
        Signed TreeSHAP contributions to the raw model margin, before calibration. Red raises the margin and
        teal lowers it.
      </p>
      <div className="contributions">
        {shap.terms.slice(0, all ? undefined : 6).map((term) => {
          const v = term.contribution
          const w = (50 * Math.abs(v)) / max
          return (
            <div className="term" key={term.feature}>
              <div>
                {human(term.feature)}
                <small>Input · {term.value === null ? "Missing" : Number(term.value.toPrecision(6))}</small>
              </div>
              <svg width="100%" height="20" aria-hidden="true">
                <rect x="50%" width="1" height="20" fill="#bbc6d7" />
                <rect
                  x={(v < 0 ? 50 - w : 50) + "%"}
                  y={4}
                  width={w + "%"}
                  height={12}
                  rx="2"
                  fill={v < 0 ? "#25857f" : "#d25356"}
                />
              </svg>
              <b className={v > 0 ? "positive" : ""}>
                {v > 0 ? "+" : ""}
                {v.toFixed(3)}
              </b>
            </div>
          )
        })}
      </div>
      <div className="split">
        <small>
          Base {precise(shap.base, 3)} · Raw margin {precise(shap.raw_margin, 3)}
        </small>
        {shap.terms.length > 6 && (
          <button onClick={() => setAll(!all)}>
            {all ? "Show less" : "All " + shap.terms.length + " terms"}
          </button>
        )}
      </div>
    </>
  )
}

export function Evidence({ item }: { item: Detail }) {
  return (
    <>
      <Section title="Model contributions">
        <Contributions item={item} />
      </Section>
      <Section
        title="Rule evidence"
        action={<span className="muted">{item.rule_hits.length} triggered</span>}
      >
        {!item.rule_hits.length && <p className="muted">No configured rule fired.</p>}
        {item.rule_hits.map((rule) => (
          <article className="rule" key={rule.rule_id}>
            <div className="split">
              <b>{rule.description}</b>
              <Badge text={rule.severity} />
            </div>
            <p>
              {human(rule.evidence.feature)} · Observed <b>{value(rule.evidence.observed)}</b> · Minimum{" "}
              {rule.evidence.minimum}
            </p>
            <small>
              {rule.rule_id} v{rule.version} · {time(rule.detected_at)}
            </small>
          </article>
        ))}
        <p className="muted">Rules provide context. They do not change the calibrated probability.</p>
      </Section>
      <details className="panel">
        <summary>Stored feature snapshot</summary>
        <Facts items={Object.entries(item.features).map(([key, v]) => [human(key), value(v)])} />
      </details>
    </>
  )
}

function Review({ item }: { item: Detail }) {
  const { refresh } = useContext(refreshContext)
  const [create, setCreate] = useState(false)
  if (!item.alert_id || !item.status) return null
  return (
    <>
      <Section title="Alert review" action={<Badge text={item.status} />}>
        <SaveForm
          path={"alerts/" + item.alert_id}
          method="PATCH"
          body={(f) => f}
          done={refresh}
          submit="Save review"
        >
          <StatusSelect
            initial={item.status === "OPEN" ? "IN_REVIEW" : item.status === "IN_REVIEW" ? "CLOSED" : "OPEN"}
            exclude={item.status}
          />
        </SaveForm>
        {item.reviews.length > 0 && (
          <ol className="timeline">
            {[...item.reviews].reverse().map((r) => (
              <li key={r.review_id}>
                <b>
                  {r.reviewer} · {human(r.status)}
                </b>
                <small>{time(r.reviewed_at)}</small>
                <p>{r.note}</p>
              </li>
            ))}
          </ol>
        )}
      </Section>
      <Section title="Investigations">
        <Load<Page<Case>> path={"cases?alert_id=" + item.alert_id + "&limit=100"}>
          {(data) => (
            <>
              {data.items.map((c) => (
                <p key={c.case_id}>
                  <a href={"#/cases/" + c.case_id}>
                    Case #{c.case_id} · {c.title}
                  </a>
                </p>
              ))}
              {data.next_cursor && <a href={"#/cases?alert_id=" + item.alert_id}>All linked cases</a>}
              {!data.items.length && (
                <p className="muted">
                  No case linked yet. A case preserves this alert’s evidence and records your findings.
                </p>
              )}
            </>
          )}
        </Load>
        <button type="button" onClick={() => setCreate(!create)}>
          {create ? "Cancel" : "Create case"}
        </button>
        {create && (
          <SaveForm
            path="cases"
            method="POST"
            submit="Open investigation"
            done={(result) => {
              location.hash = "#/cases/" + result.case_id
            }}
            body={({ capture, ...f }) => ({
              ...f,
              alert_ids: [item.alert_id],
              account_evidence: capture ? { alert_id: item.alert_id, account_id: capture } : null,
            })}
          >
            <label>
              Case title
              <input name="title" maxLength={160} required />
            </label>
            <label>
              Attach account history and network
              <select name="capture">
                <option value="">Alert evidence only</option>
                <option value={item.origin_account_id}>Sender · {item.origin_account_id}</option>
                <option value={item.destination_account_id}>Recipient · {item.destination_account_id}</option>
              </select>
            </label>
          </SaveForm>
        )}
      </Section>
    </>
  )
}

export function PaymentDetail({ path }: { path: string }) {
  return (
    <Load<Detail> path={path}>
      {(item) => {
        const peer = (id: string) => <a href={accountUrl(id, item.step, item.scoring_context)}>{id} →</a>
        return (
          <div className="columns">
            <div className="stack">
              <Section title={item.external_transaction_id} action={<Badge text={item.risk_level} />}>
                <div className="highlight">
                  <div>
                    <small>Amount · simulated units</small>
                    <b>{money(item.amount)}</b>
                  </div>
                  <div>
                    <small>Risk score / 100</small>
                    <b>{precise(item.risk_score)}</b>
                  </div>
                </div>
                <Facts
                  items={[
                    ["Sender", peer(item.origin_account_id)],
                    ["Recipient", peer(item.destination_account_id)],
                    [
                      "Payment",
                      human(item.transaction_type) + " · Step " + item.step + " · " + item.scoring_context,
                    ],
                    ["Prediction", "#" + item.prediction_id + " · " + time(item.scored_at)],
                    ["Probability", percent(item.fraud_probability)],
                    [
                      "Alert threshold",
                      item.policy.threshold === null ? "Disabled" : percent(item.policy.threshold),
                    ],
                    ["Policy", item.model_version],
                    ["Inference", precise(item.inference_latency_ms, 3) + " ms"],
                  ]}
                />
              </Section>
              <Evidence item={item} />
            </div>
            <aside className="stack">
              {item.alert_id ? (
                <Review item={item} />
              ) : (
                <Section title="Review">
                  <p className="muted">No alert was created for this prediction.</p>
                </Section>
              )}
            </aside>
          </div>
        )
      }}
    </Load>
  )
}
