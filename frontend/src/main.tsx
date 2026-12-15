import { createRoot } from "react-dom/client"
import { useEffect, useState } from "react"
import { Accounts } from "./Accounts"
import { CaseDetail, CaseList } from "./Cases"
import { PaymentDetail } from "./Evidence"
import { Explorer } from "./Explorer"
import { Models } from "./Models"
import { Overview } from "./Overview"
import { Icon, query, refreshContext } from "./ui"
import "./style.css"

const nav = {
  overview: "Overview",
  transactions: "Transactions",
  alerts: "Alert queue",
  accounts: "Accounts",
  cases: "Investigations",
  models: "Models & health",
}
type View = keyof typeof nav
const descriptions: Record<View, string> = {
  overview: "Monitor scored payments and prioritise alerts for review.",
  transactions: "Explore stored predictions across model versions. Amounts are in simulated units.",
  alerts: "Inspect predictions, compare rule evidence and record a review.",
  accounts: "Inspect completed simulation hours and directed payment relationships.",
  cases: "Preserve evidence and document your review decisions.",
  models: "Inspect the serving policy, its latest monitoring report and live service metrics.",
}
function parse(hash: string) {
  const [route, search] = hash.replace(/^#\/?/, "").split("?")
  const [base, id = ""] = route.split("/")
  const view: View = Object.hasOwn(nav, base) ? (base as View) : "overview"
  const valid = ["overview", "models"].includes(view)
    ? false
    : view === "accounts"
      ? /^[a-zA-Z][a-zA-Z0-9_-]{0,63}$/.test(id)
      : /^\d+$/.test(id)
  return { view, id: valid ? id : "", params: new URLSearchParams(search) }
}
function Content({ view, id, params }: ReturnType<typeof parse>) {
  switch (view) {
    case "overview":
      return <Overview />
    case "models":
      return <Models />
    case "accounts":
      return <Accounts account={id} params={params} />
    case "cases":
      return id ? <CaseDetail id={id} /> : <CaseList params={params} />
    default:
      return id ? (
        <PaymentDetail path={view + "/" + id + query({ prediction_id: params.get("prediction_id") })} />
      ) : (
        <Explorer alerts={view === "alerts"} params={params} />
      )
  }
}

function App() {
  const [hash, setHash] = useState(location.hash)
  const [version, setVersion] = useState(0)
  const [agentEnabled, setAgentEnabled] = useState(false)
  const [health, setHealth] = useState("Checking API")
  const { view, id, params } = parse(hash)
  const title = id
    ? (
        { accounts: "Account ", transactions: "Transaction #", alerts: "Alert #", cases: "Case #" } as Record<
          string,
          string
        >
      )[view] + id
    : nav[view]
  useEffect(() => {
    const change = () => {
      setHash(location.hash)
      window.scrollTo(0, 0)
    }
    window.addEventListener("hashchange", change)
    return () => window.removeEventListener("hashchange", change)
  }, [])
  useEffect(() => {
    document.title = title + " · FFIP"
  }, [title])
  useEffect(() => {
    const controller = new AbortController()
    async function check() {
      try {
        const r = await fetch("/ready", { signal: controller.signal, cache: "no-store" })
        const body = await r.json()
        setAgentEnabled(r.ok && body.reports === "agent")
        setHealth(r.ok && body.status === "ready" ? "API ready" : "API unavailable")
      } catch {
        if (!controller.signal.aborted) setHealth("API unavailable")
      }
    }
    check()
    const timer = setInterval(check, 30000)
    return () => {
      controller.abort()
      clearInterval(timer)
    }
  }, [version])
  function refresh() {
    setVersion((v) => v + 1)
  }
  return (
    <refreshContext.Provider value={{ version, refresh, agentEnabled }}>
      <div className="shell">
        <aside className="sidebar">
          <a href="#/overview" className="brand" aria-label="FFIP overview">
            <svg width="36" height="38" viewBox="0 0 36 38" aria-hidden="true">
              <path fill="#59dac2" d="M2 8 18 1l16 7-16 7z" />
              <path fill="#32a497" d="m2 13 13 6v16L2 26z" />
              <path fill="#d4ffef" d="m20 19 14-6v8l-14 6z" />
            </svg>
            FFIP
          </a>
          <div className="nav-label">Workspace</div>
          <nav aria-label="Main">
            {(Object.keys(nav) as View[]).map((key) => (
              <a key={key} href={"#/" + key} aria-current={key === view ? "page" : undefined}>
                <Icon name={key} />
                {nav[key]}
              </a>
            ))}
          </nav>
          <div className="side-foot">
            <div className="status">
              <i className={"dot " + (health === "API ready" ? "ready" : "")} />
              {health}
            </div>
            <small>Local research environment</small>
          </div>
        </aside>
        <main>
          <header>
            <span>Financial Fraud Intelligence Platform</span>
            <div className="inline">
              <span className="mode">PaySim · Synthetic</span>
              <button onClick={refresh}>
                <Icon name="refresh" />
                Refresh
              </button>
            </div>
          </header>
          <div className="content">
            <div className="heading">
              {id && (
                <a className="back" href={"#/" + view}>
                  ← {nav[view]}
                </a>
              )}
              <h1>{title}</h1>
              {!id && <p>{descriptions[view]}</p>}
            </div>
            <Content key={hash} view={view} id={id} params={params} />
          </div>
        </main>
      </div>
    </refreshContext.Provider>
  )
}
createRoot(document.getElementById("root")!).render(<App />)
