import { useId, useState } from "react"
import { pointRadial } from "d3-shape"
import { accountUrl, Facts, fields, human, Load, money, number, Pager, precise, query, Section } from "./ui"
import type { Edge, GraphNode, HistoryPage, Network, OverviewData, Profile } from "./types"

export function Summary({ profile: p }: { profile: Profile }) {
  return (
    <>
      <p className="muted">
        Before step {p.before_step} · {p.context === "api" ? "PaySim and manual payments" : "PaySim only"}
      </p>
      <Facts
        items={[
          ["Historical payments", number(p.payments)],
          ["First / last step", p.payments ? p.first_step + " / " + p.last_step : "—"],
          ["Sent", number(p.sent) + " · " + money(p.amount_sent) + " units"],
          ["Received", number(p.received) + " · " + money(p.amount_received) + " units"],
          ["Distinct senders", number(p.in_degree)],
          ["Distinct recipients", number(p.out_degree)],
        ]}
      />
    </>
  )
}

export function History({ page, focus }: { page: HistoryPage; focus: string }) {
  return page.items.length ? (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Step</th>
            <th>Payment</th>
            <th>From</th>
            <th>To</th>
            <th className="num">Amount</th>
          </tr>
        </thead>
        <tbody>
          {page.items.map((t) => (
            <tr key={t.source + ":" + t.external_transaction_id}>
              <td>{t.step}</td>
              <td>
                {t.external_transaction_id}
                <small>
                  {human(t.transaction_type)} · {t.source === "api" ? "Manual" : "PaySim"}
                </small>
              </td>
              <td>{focus === t.origin_account_id ? <b>{focus}</b> : t.origin_account_id}</td>
              <td>{focus === t.destination_account_id ? <b>{focus}</b> : t.destination_account_id}</td>
              <td className="num">{money(t.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <p className="empty">No payments before this step.</p>
  )
}

function incident(e: Edge, account: string) {
  return e.origin_account_id === account || e.destination_account_id === account
}

// Give each direct neighbour a sector proportional to its second-hop branches.
function layout({ nodes, edges }: Network) {
  const branches = nodes
    .filter((n) => n.distance === 1)
    .map((parent) => ({ parent, children: [] as GraphNode[] }))
  for (const node of nodes.filter((n) => n.distance === 2)) {
    const branch = branches.find(({ parent }) =>
      edges.some((e) => incident(e, node.account_id) && incident(e, parent.account_id)),
    )
    branch?.children.push(node)
  }
  const perSlot =
    (2 * Math.PI) /
    Math.max(
      1,
      branches.reduce((n, b) => n + Math.max(1, b.children.length), 0),
    )
  const position = new Map([[nodes[0].account_id, [0, 0]]])
  let start = 0
  for (const b of branches) {
    const slots = Math.max(1, b.children.length)
    const centre = start + ((slots - 1) * perSlot) / 2
    position.set(b.parent.account_id, pointRadial(centre, nodes.length > branches.length + 1 ? 94 : 132))
    b.children.forEach((child, i) => position.set(child.account_id, pointRadial(start + i * perSlot, 184)))
    start += slots * perSlot
  }
  return position
}

export function Graph({ data, saved = false }: { data: Network; saved?: boolean }) {
  const [selected, setSelected] = useState(data.account_id)
  const marker = useId()
  const node = data.nodes.find((n) => n.account_id === selected) ?? data.nodes[0]
  const positions = layout(data)
  const neighbours = data.edges.filter((e) => incident(e, node.account_id))
  const radius = data.nodes.length > 24 ? 12 : 16
  function path(e: Edge) {
    const [x, y] = positions.get(e.origin_account_id)!
    const [a, b] = positions.get(e.destination_account_id)!
    const angle = Math.atan2(b - y, a - x)
    const reciprocal = data.edges.some(
      (t) =>
        t.origin_account_id === e.destination_account_id && t.destination_account_id === e.origin_account_id,
    )
    const cross = Math.abs(x * b - y * a) < 0.01 && x * a + y * b < 0
    const bend = reciprocal || cross ? 0.42 : 0
    const cx = (x + a) / 2 - ((b - y) * bend) / 2,
      cy = (y + b) / 2 + ((a - x) * bend) / 2
    const src = [x + Math.cos(angle + bend) * radius, y + Math.sin(angle + bend) * radius]
    const dst = [a - Math.cos(angle - bend) * (radius + 2), b - Math.sin(angle - bend) * (radius + 2)]
    return "M" + src + " Q" + cx + "," + cy + " " + dst
  }
  return (
    <>
      <p className="notice">
        Arrows show earlier payments. A connection cannot establish common ownership or a fraud ring. Metrics
        describe only the displayed accounts.
      </p>
      {data.edges.length === 0 ? (
        <p className="empty">No earlier links to other accounts. Try the other party to the payment.</p>
      ) : (
        <>
          <div className="graph">
            <svg
              viewBox="-213 -213 426 426"
              aria-label="Directed payment network. Select an account by number."
            >
              <defs>
                <marker
                  id={marker}
                  markerWidth="7"
                  markerHeight="6"
                  refX="6.5"
                  refY="3"
                  orient="auto"
                  markerUnits="userSpaceOnUse"
                >
                  <path d="M0 0L7 3L0 6Z" fill="#486d80" />
                </marker>
              </defs>
              {[94, 184].map((r) => (
                <circle r={r} key={r} fill="none" stroke="#dce6ed" strokeDasharray="4 5" />
              ))}
              {data.edges.map((e) => (
                <path
                  key={e.origin_account_id + ":" + e.destination_account_id}
                  d={path(e)}
                  markerEnd={"url(#" + marker + ")"}
                  fill="none"
                  stroke={incident(e, node.account_id) ? "#248981" : "#98aabe"}
                  strokeWidth={incident(e, node.account_id) ? 2 : 1.25}
                >
                  <title>
                    {e.origin_account_id +
                      " → " +
                      e.destination_account_id +
                      " · " +
                      e.payments +
                      " payments · " +
                      money(e.total_amount) +
                      " units"}
                  </title>
                </path>
              ))}
              {data.nodes.map((n, i) => (
                <g
                  key={n.account_id}
                  role="button"
                  aria-label={"Select " + n.account_id}
                  aria-pressed={node === n}
                  tabIndex={0}
                  transform={"translate(" + positions.get(n.account_id) + ")"}
                  onClick={() => setSelected(n.account_id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault()
                      setSelected(n.account_id)
                    }
                  }}
                >
                  <title>{n.account_id}</title>
                  <circle r={radius} fill={["#132d49", "#197c77", "#e3eafa"][n.distance]} />
                  <text
                    textAnchor="middle"
                    y={4}
                    fontSize="11"
                    fontWeight="600"
                    fill={n.distance === 2 ? "#28427f" : "white"}
                  >
                    {i + 1}
                  </text>
                </g>
              ))}
            </svg>
            <div className="graph-detail">
              <label>
                Selected account
                <select value={node.account_id} onChange={(e) => setSelected(e.target.value)}>
                  {data.nodes.map((n, i) => (
                    <option value={n.account_id} key={n.account_id}>
                      {i + 1} · {n.account_id}
                    </option>
                  ))}
                </select>
              </label>
              <Facts
                items={[
                  [
                    "Distance",
                    node.distance === 0 ? "Root" : node.distance + " hop" + (node.distance === 1 ? "" : "s"),
                  ],
                  ["In / out degree", node.in_degree + " / " + node.out_degree],
                  ["Two-way links", node.reciprocal_connections],
                  ["Betweenness", precise(node.betweenness, 4)],
                  ["Strong component", node.strong_component + " of " + data.strong_components],
                ]}
              />
              {!saved && node.distance > 0 && (
                <a className="button" href={accountUrl(node.account_id, data.before_step, data.context)}>
                  Explore this account →
                </a>
              )}
            </div>
          </div>
          <div className="scroll edge-list">
            <table>
              <thead>
                <tr>
                  <th>Sender → Recipient</th>
                  <th>Steps</th>
                  <th>Payments</th>
                  <th className="num">Total units</th>
                </tr>
              </thead>
              <tbody>
                {neighbours.map((e) => (
                  <tr key={e.origin_account_id + ":" + e.destination_account_id}>
                    <td>
                      {e.origin_account_id} → {e.destination_account_id}
                    </td>
                    <td>
                      {e.first_step}–{e.last_step}
                    </td>
                    <td>{e.payments}</td>
                    <td className="num">{money(e.total_amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <small>
        {data.nodes.length} accounts · {data.edges.length} directed links · At most {data.hops} hops and{" "}
        {data.fanout} neighbours per expansion. Ranked by count, then recency.
      </small>
    </>
  )
}

function Lookup({ account, step, context }: { account: string; step: number; context: string }) {
  return (
    <form
      className="filters panel"
      onSubmit={(e) => {
        e.preventDefault()
        const f = fields(e.currentTarget)
        location.hash = accountUrl(f.account, Number(f.step), f.context)
      }}
    >
      <label className="search">
        Account ID
        <input
          name="account"
          defaultValue={account}
          required
          pattern="[A-Za-z][A-Za-z0-9_\-]{0,63}"
          maxLength={64}
          placeholder="Sender or recipient"
        />
      </label>
      <label>
        Before step
        <input name="step" type="number" required defaultValue={step} min="0" max="2147483647" />
      </label>
      <label>
        History source
        <select name="context" defaultValue={context}>
          <option value="replay">PaySim only</option>
          <option value="api">PaySim + manual</option>
        </select>
      </label>
      <button className="primary">Inspect account</button>
    </form>
  )
}

export function Accounts({ account, params }: { account: string; params: URLSearchParams }) {
  const [hops, setHops] = useState(2),
    [fanout, setFanout] = useState(4)
  if (!account)
    return (
      <Load<OverviewData> path="overview">
        {(data) => (
          <div className="stack">
            <Lookup account="" step={Number(data.steps.at(-1)?.label ?? 0)} context="replay" />
            <Section title="Choose an account">
              <p>
                Enter an ID above or select a sender or recipient in <a href="#/transactions">Transactions</a>{" "}
                to use the payment’s step and history source.
              </p>
            </Section>
          </div>
        )}
      </Load>
    )
  const step = Number(params.get("before_step") ?? -1)
  const offset = Number(params.get("offset") ?? 0)
  const scope = { before_step: step, context: params.get("context") ?? "replay" }
  const path = "accounts/" + encodeURIComponent(account)
  const pageUrl = (n: number) => "#/" + path + query({ ...scope, offset: n })
  return (
    <div className="stack">
      <Lookup account={account} step={step} context={scope.context} />
      <div className="account-columns">
        <Section title="Account history">
          <Load<Profile> path={path + query(scope)}>{(profile) => <Summary profile={profile} />}</Load>
        </Section>
        <Section
          title="Payment network"
          action={
            <div className="inline">
              <label>
                Hops
                <select value={hops} onChange={(e) => setHops(Number(e.target.value))}>
                  <option>1</option>
                  <option>2</option>
                </select>
              </label>
              <label>
                Neighbours
                <select value={fanout} onChange={(e) => setFanout(Number(e.target.value))}>
                  {[1, 2, 3, 4, 5, 6].map((n) => (
                    <option key={n}>{n}</option>
                  ))}
                </select>
              </label>
            </div>
          }
        >
          <Load<Network> path={path + "/network" + query({ ...scope, hops, fanout })}>
            {(data) => <Graph data={data} />}
          </Load>
        </Section>
      </div>
      <Section title="Earlier payments">
        <Load<HistoryPage> path={path + "/activity" + query({ ...scope, offset })}>
          {(data) => (
            <>
              <History page={data} focus={account} />
              <Pager
                offset
                prev={offset > 0 ? pageUrl(Math.max(offset - 20, 0)) : undefined}
                next={data.next_offset ? pageUrl(data.next_offset) : null}
              />
            </>
          )}
        </Load>
      </Section>
    </div>
  )
}
