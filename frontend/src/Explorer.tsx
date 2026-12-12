import type { Page, Payment, Status } from "./types"
import {
  accountUrl,
  Badge,
  fields,
  human,
  Icon,
  Load,
  money,
  Pager,
  precise,
  query,
  risks,
  statusOptions,
  types,
} from "./ui"

export function Payments({ items, alerts }: { items: Payment[]; alerts: boolean }) {
  if (!items.length)
    return <p className="empty">{alerts ? "No matching alerts." : "No matching predictions."}</p>
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>{alerts ? "Alert" : "Transaction"}</th>
            <th>Type</th>
            <th>Sender → Recipient</th>
            <th className="num">Amount</th>
            <th>Risk / 100</th>
            <th>Status</th>
            <th aria-label="Inspect" />
          </tr>
        </thead>
        <tbody>
          {items.map((p) => {
            const link = alerts
              ? "#/alerts/" + p.alert_id
              : "#/transactions/" + p.transaction_id + "?prediction_id=" + p.prediction_id
            const peer = (id: string) => (
              <a className="account" href={accountUrl(id, p.step, p.scoring_context)}>
                {id}
              </a>
            )
            return (
              <tr key={p.prediction_id}>
                <td>
                  <a href={link} className="strong">
                    {alerts ? "AL-" + p.alert_id : p.external_transaction_id}
                  </a>
                  <small>
                    Step {p.step} · {p.scoring_context === "api" ? "API" : "Replay"}
                  </small>
                </td>
                <td>{human(p.transaction_type)}</td>
                <td>
                  {peer(p.origin_account_id)}
                  <br />
                  {peer(p.destination_account_id)}
                </td>
                <td className="num">{money(p.amount)}</td>
                <td>
                  <div className="risk">
                    <b>{precise(p.risk_score)}</b>
                    <Badge text={p.risk_level} />
                  </div>
                </td>
                <td>
                  {p.status ? (
                    <a href={"#/alerts/" + p.alert_id}>
                      <Badge text={p.status} />
                    </a>
                  ) : (
                    <span className="muted">No alert</span>
                  )}
                </td>
                <td>
                  <a className="inspect" href={link} aria-label={"Inspect " + p.external_transaction_id}>
                    <Icon name="arrow" />
                  </a>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function pages(base: string, params: URLSearchParams, filters: Record<string, string>, limit = 15) {
  const stack = (params.get("pages") || "").split(",").filter((v) => /^\d+$/.test(v))
  const page = (ids: string[]) => "#/" + base + query({ ...filters, pages: ids.join(",") })
  return {
    path: base + query({ ...filters, limit, after: stack.at(-1) }),
    pager: (next: number | null) => (
      <Pager
        prev={stack.length ? page(stack.slice(0, -1)) : undefined}
        next={next ? page([...stack, String(next)]) : null}
      />
    ),
  }
}
export function StatusSelect({
  initial,
  all,
  exclude,
  onChange,
}: {
  initial: string
  all?: boolean
  exclude?: Status
  onChange?: (status: Status) => void
}) {
  return (
    <label>
      Status
      <select name="status" defaultValue={initial} onChange={(e) => onChange?.(e.target.value as Status)}>
        {all && <option value="">All statuses</option>}
        {statusOptions
          .filter((s) => s !== exclude)
          .map((s) => (
            <option key={s} value={s}>
              {human(s)}
            </option>
          ))}
      </select>
    </label>
  )
}
export function Explorer({ alerts, params }: { alerts: boolean; params: URLSearchParams }) {
  const base = alerts ? "alerts" : "transactions"
  const filters: Record<string, string> = {}
  for (const key of [
    "q",
    "step",
    "context",
    "sort",
    "risk",
    "transaction_type",
    ...(alerts ? ["status"] : []),
  ])
    filters[key] = params.get(key) ?? ""
  filters.sort ||= alerts ? "risk" : "recent"
  const { path, pager } = pages(base, params, filters)
  return (
    <section className="panel">
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault()
          location.hash = "#/" + base + query(fields(e.currentTarget))
        }}
      >
        <label className="search">
          Search
          <input
            type="search"
            name="q"
            maxLength={128}
            defaultValue={filters.q}
            placeholder="Payment, account or ID"
          />
        </label>
        <label>
          Step
          <input
            type="number"
            name="step"
            min={0}
            max={2147483647}
            defaultValue={filters.step}
            placeholder="Any"
          />
        </label>
        <label>
          Type
          <select name="transaction_type" defaultValue={filters.transaction_type}>
            <option value="">All types</option>
            {types.map((t) => (
              <option key={t} value={t}>
                {human(t)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Risk
          <select name="risk" defaultValue={filters.risk}>
            <option value="">All levels</option>
            {risks.map((t) => (
              <option key={t} value={t}>
                {human(t)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Source
          <select name="context" defaultValue={filters.context}>
            <option value="">All sources</option>
            <option value="api">API</option>
            <option value="replay">Replay</option>
          </select>
        </label>
        {alerts && <StatusSelect initial={filters.status} all />}
        <label>
          Sort by
          <select name="sort" defaultValue={filters.sort}>
            <option value="risk">Highest risk</option>
            <option value="amount">Largest amount</option>
            <option value="recent">Newest ID</option>
            <option value="id">Oldest ID</option>
          </select>
        </label>
        <button className="primary">
          <Icon name="search" />
          Apply
        </button>
        <button
          type="reset"
          onClick={() => {
            location.hash = "#/" + base
          }}
        >
          Reset
        </button>
      </form>
      <Load<Page<Payment>> path={path}>
        {(data) => (
          <>
            <Payments items={data.items} alerts={alerts} />
            {pager(data.next_cursor)}
          </>
        )}
      </Load>
    </section>
  )
}
