import { useContext, useState } from "react"
import type { Case, Investigation, Page, Status } from "./types"
import {
  Badge,
  fields,
  human,
  Load,
  money,
  precise,
  query,
  refreshContext,
  SaveForm,
  Section,
  time,
} from "./ui"
import { pages, StatusSelect } from "./Explorer"
import { CaseReport } from "./CaseReport"
import { Evidence } from "./Evidence"
import { Graph, History, Summary } from "./Accounts"

export function CaseList({ params }: { params: URLSearchParams }) {
  const filters = { status: params.get("status") ?? "", alert_id: params.get("alert_id") ?? "" }
  const { path, pager } = pages("cases", params, filters)
  return (
    <section className="panel">
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault()
          location.hash = "#/cases" + query(fields(e.currentTarget))
        }}
      >
        <StatusSelect initial={filters.status} all />
        <label>
          Linked alert ID
          <input name="alert_id" type="number" min="1" defaultValue={filters.alert_id} placeholder="Any" />
        </label>
        <button className="primary">Apply</button>
        <a href="#/alerts" className="button">
          Open case from alert →
        </a>
      </form>
      <Load<Page<Case>> path={path}>
        {(data) =>
          data.items.length ? (
            <>
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Investigation</th>
                      <th>Alerts</th>
                      <th>Status</th>
                      <th>Outcome</th>
                      <th>Reviewer</th>
                      <th>Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((c) => (
                      <tr key={c.case_id}>
                        <td className="wrap">
                          <a className="strong" href={"#/cases/" + c.case_id}>
                            #{c.case_id} · {c.title}
                          </a>
                        </td>
                        <td>{c.alert_ids.length}</td>
                        <td>
                          <Badge text={c.status} />
                        </td>
                        <td>{c.outcome ? human(c.outcome) : "—"}</td>
                        <td className="wrap">{c.reviewer}</td>
                        <td>{time(c.updated_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {pager(data.next_cursor)}
            </>
          ) : (
            <p className="empty">
              No matching investigations. Select an alert in the <a href="#/alerts">alert queue</a> to create
              a case.
            </p>
          )
        }
      </Load>
    </section>
  )
}

function Update({ item }: { item: Investigation }) {
  const [status, setStatus] = useState<Status>(item.status)
  const { refresh } = useContext(refreshContext)
  const captures = item.evidence.flatMap((e) => (e.kind === "ALERT" ? [e.snapshot] : []))
  return (
    <Section title="Record findings">
      <SaveForm
        method="PATCH"
        path={"cases/" + item.case_id}
        done={refresh}
        submit="Save findings"
        body={({ capture, link, ...f }) => {
          const [alert, account] = capture.split(":")
          const ids = link ? link.split(",").map((id) => Number(id.trim())) : []
          if (
            ids.some((n) => !Number.isSafeInteger(n) || n < 1) ||
            new Set(ids).size !== ids.length ||
            ids.length > 20
          )
            throw new Error("Use up to 20 different numeric alert IDs, separated by commas.")
          return {
            ...f,
            revision: item.revision,
            alert_ids: ids,
            account_evidence: capture ? { alert_id: Number(alert), account_id: account } : null,
          }
        }}
      >
        <StatusSelect initial={item.status} onChange={setStatus} />
        {status === "CLOSED" && (
          <label>
            Review outcome
            <select name="outcome" defaultValue={item.outcome || ""} required>
              <option value="">Choose an outcome</option>
              <option value="SUSPICIOUS">Suspicious</option>
              <option value="FALSE_POSITIVE">False positive</option>
              <option value="INCONCLUSIVE">Inconclusive</option>
            </select>
          </label>
        )}
        <label>
          Link more alerts
          <input name="link" placeholder="Optional numeric IDs, e.g. 3, 7" />
        </label>
        <label>
          Attach historical evidence
          <select name="capture">
            <option value="">No new account snapshot</option>
            {captures.map((a) => (
              <optgroup key={a.alert_id} label={"Alert #" + a.alert_id + " · Before step " + a.step}>
                <option value={a.alert_id + ":" + a.origin_account_id}>Sender · {a.origin_account_id}</option>
                <option value={a.alert_id + ":" + a.destination_account_id}>
                  Recipient · {a.destination_account_id}
                </option>
              </optgroup>
            ))}
          </select>
        </label>
        <small>
          Includes up to 20 payments and two hops with four neighbours per account. Case status is separate
          from alert review.
        </small>
      </SaveForm>
    </Section>
  )
}
export function CaseDetail({ id }: { id: string }) {
  return (
    <Load<Investigation> path={"cases/" + id}>
      {(item) => (
        <div className="columns">
          <div className="stack">
            <Section title={item.title} action={<Badge text={item.status} />}>
              <div className="links">
                {item.alert_ids.map((a) => (
                  <a className="button" key={a} href={"#/alerts/" + a}>
                    Alert #{a} →
                  </a>
                ))}
              </div>
              <p>
                {item.outcome ? "Reviewer outcome · " + human(item.outcome) : "Awaiting a review outcome"}
              </p>
            </Section>
            <CaseReport key={item.revision} item={item} />
            <Section title="Evidence" action={<small>Saved at capture time</small>}>
              {item.evidence.map((e) => (
                <details key={e.evidence_id} className="snapshot">
                  <summary>
                    {e.kind === "ALERT"
                      ? "Alert #" + e.alert_id + " · " + e.snapshot.external_transaction_id
                      : "Account " + e.snapshot.profile.account_id + " · Alert #" + e.alert_id}
                    <small>
                      Revision {e.revision} · {time(e.captured_at)}
                    </small>
                  </summary>
                  {e.kind === "ALERT" ? (
                    <>
                      <p>
                        {e.snapshot.origin_account_id} → {e.snapshot.destination_account_id} · Step{" "}
                        {e.snapshot.step}
                      </p>
                      <p>
                        {money(e.snapshot.amount)} units · Risk {precise(e.snapshot.risk_score)} / 100 ·{" "}
                        {e.snapshot.model_version}
                      </p>
                      <Evidence item={e.snapshot} />
                    </>
                  ) : (
                    <>
                      <Summary profile={e.snapshot.profile} />
                      <Graph data={e.snapshot.network} saved />
                      <History page={e.snapshot.activity} focus={e.snapshot.profile.account_id} />
                      {e.snapshot.activity.next_offset && (
                        <small>Only the latest 20 payments were captured.</small>
                      )}
                    </>
                  )}
                </details>
              ))}
            </Section>
            <Section title="Status history">
              <ol className="timeline">
                {[...item.history].reverse().map((h) => (
                  <li key={h.revision}>
                    <b>
                      {h.previous_status ? human(h.previous_status) + " → " : ""}
                      {human(h.status)}
                      {h.outcome ? " · " + human(h.outcome) : ""}
                    </b>
                    <small>
                      Revision {h.revision} · {h.reviewer} · {time(h.recorded_at)}
                    </small>
                    <p>{h.note}</p>
                  </li>
                ))}
              </ol>
            </Section>
          </div>
          <aside>
            <Update item={item} />
          </aside>
        </div>
      )}
    </Load>
  )
}
