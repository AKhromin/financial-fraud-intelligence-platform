import { createContext, useContext, useEffect, useState, type ReactNode, type FormEvent } from "react"

export const refreshContext = createContext({ version: 0, agentEnabled: false, refresh: () => {} })
export const statusOptions = ["OPEN", "IN_REVIEW", "CLOSED"] as const
export const risks = ["LOW", "MODERATE", "HIGH", "CRITICAL"] as const
export const types = ["PAYMENT", "TRANSFER", "CASH_OUT", "CASH_IN", "DEBIT"]
export const human = (v: string) =>
  v
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/^./, (s) => s.toUpperCase())
export const number = (n: number) => n.toLocaleString("en-GB")
export const money = (raw: string) => {
  const [whole, fraction = ""] = String(raw).split(".")
  return BigInt(whole).toLocaleString("en-GB") + "." + fraction.padEnd(2, "0")
}
export const precise = (n: number | null | undefined, digits = 2) => (n == null ? "—" : n.toFixed(digits))
export const percent = (n: number | null) => (n == null ? "—" : (n * 100).toFixed(2) + "%")
export const time = (s: string) =>
  new Date(s).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
export const value = (v: unknown) => (v == null ? "Missing" : String(v))
export function query(filters: Record<string, string | number | undefined | null>) {
  const params = new URLSearchParams()
  for (const [key, v] of Object.entries(filters)) if (v != null && v !== "") params.set(key, String(v))
  const encoded = params.toString()
  return encoded ? "?" + encoded : ""
}
export function fields(form: HTMLFormElement) {
  return Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, String(v).trim()]))
}
export function accountUrl(id: string, step: number, context: string) {
  return "#/accounts/" + encodeURIComponent(id) + query({ before_step: step, context })
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const r = await fetch("/api/v1/" + path, { ...init, cache: "no-store" })
  if (!r.ok) {
    const body = await r.json().catch(() => null)
    throw new Error(body?.error?.message ?? "API unavailable (HTTP " + r.status + ").")
  }
  return r.json()
}
export function Load<T>({ path, children }: { path: string; children: (data: T) => ReactNode }) {
  const { version, refresh } = useContext(refreshContext)
  const key = path + "#" + version
  const [result, setResult] = useState<{ key: string; data?: T; error?: string }>()
  useEffect(() => {
    const controller = new AbortController()
    request<T>(path, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setResult({ key, data })
      })
      .catch((e) => {
        if (!controller.signal.aborted) setResult({ key, error: e.message })
      })
    return () => controller.abort()
  }, [key, path])
  if (!result || result.key !== key)
    return (
      <div role="status" className="empty">
        Loading…
      </div>
    )
  if (result.error)
    return (
      <div role="alert" className="error">
        {result.error} <button onClick={refresh}>Retry</button>
      </div>
    )
  return children(result.data!)
}
export function SaveForm({
  path,
  method,
  body,
  done,
  submit,
  children,
}: {
  path: string
  method: "POST" | "PATCH"
  body: (f: Record<string, string>) => object
  done: (data: { case_id?: number }) => void
  submit: string
  children: ReactNode
}) {
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError("")
    try {
      const content = body(fields(e.currentTarget))
      const result = await request<{ case_id?: number }>(path, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(content),
      })
      done(result)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={save} className="stack form">
      {children}
      <label>
        Reviewer
        <input required name="reviewer" autoComplete="off" maxLength={80} placeholder="Your name" />
      </label>
      <label>
        Findings
        <textarea
          required
          name="note"
          maxLength={1000}
          rows={3}
          placeholder="Describe the evidence and your reasoning"
        />
      </label>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      <button className="primary" disabled={busy}>
        {busy ? "Saving…" : submit}
      </button>
    </form>
  )
}
export function Badge({ text }: { text: string }) {
  return <span className={"badge " + text}>{human(text)}</span>
}
export function Section({
  title,
  action,
  children,
}: {
  title: string
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="panel">
      <div className="section-title">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  )
}
export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="facts">
      {items.map(([name, val]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>{val}</dd>
        </div>
      ))}
    </dl>
  )
}
export function Pager({ next, prev, offset }: { next: string | null; prev?: string; offset?: boolean }) {
  if (!next && !prev) return null
  return (
    <div className="pager">
      {prev ? (
        <a className="button" href={prev}>
          ← Previous
        </a>
      ) : (
        <span />
      )}
      <span className="muted">{offset ? "Newest step first" : "Results update on refresh"}</span>
      {next ? (
        <a className="button" href={next}>
          Next →
        </a>
      ) : (
        <span />
      )}
    </div>
  )
}

const marks = {
  overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  transactions: "M3 7h17l-4-4 M21 17H4l4 4",
  alerts: "M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3z M12 9v4 M12 16.5v.2",
  cases: "M3 7V5a1 1 0 0 1 1-1h6l2 3h8a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z M3 10h18",
  accounts:
    "M12 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M5 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M19 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M12 8v4H5v3 M12 12h7v3",
  models: "M2 12h5l3-9 4 18 3-9h5",
  refresh: "M20 5v6h-6 M4 19v-6h6 M20 10a8.2 8.2 0 0 0-15-3 M4 14a8.2 8.2 0 0 0 15 3",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0 M15 15l6 6",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v5l3 2",
}
export function Icon({ name }: { name: keyof typeof marks }) {
  return (
    <svg
      className="icon"
      aria-hidden="true"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={marks[name]} />
    </svg>
  )
}
