export type Status = "OPEN" | "IN_REVIEW" | "CLOSED"
export type Risk = "LOW" | "MODERATE" | "HIGH" | "CRITICAL"
export type Context = "api" | "replay"
export type Page<T> = { items: T[]; next_cursor: number | null }
export type Activity = {
  step: number
  external_transaction_id: string
  transaction_type: string
  amount: string
  origin_account_id: string
  destination_account_id: string
}
export type Payment = Activity & {
  transaction_id: number
  prediction_id: number
  model_version: string
  scoring_context: Context
  alert_id: number | null
  status: Status | null
  risk_level: Risk
  risk_score: number
  fraud_probability: number
  scored_at: string
  inference_latency_ms: number
}
export type Note = { reviewer: string; note: string; status: Status; previous_status: Status | null }
export type Detail = Payment & {
  explanation: {
    base: number
    raw_margin: number
    terms: { feature: string; value: number | null; contribution: number }[]
  } | null
  rule_hits: {
    rule_id: string
    description: string
    severity: string
    version: number
    detected_at: string
    evidence: { feature: string; observed: boolean | string | number; minimum: number }
  }[]
  policy: { threshold: number | null }
  features: Record<string, unknown>
  reviews: (Note & { review_id: number; reviewed_at: string })[]
}
export type Profile = {
  account_id: string
  context: Context
  before_step: number
  sent: number
  received: number
  payments: number
  amount_sent: string
  amount_received: string
  first_step: number | null
  last_step: number | null
  in_degree: number
  out_degree: number
}
export type HistoryPage = { items: (Activity & { source: Context })[]; next_offset: number | null }
export type GraphNode = {
  account_id: string
  distance: number
  in_degree: number
  out_degree: number
  reciprocal_connections: number
  betweenness: number
  strong_component: number
}
export type Edge = Pick<Activity, "origin_account_id" | "destination_account_id"> & {
  payments: number
  total_amount: string
  first_step: number
  last_step: number
}
export type Network = Pick<Profile, "account_id" | "before_step" | "context"> & {
  nodes: GraphNode[]
  edges: Edge[]
  strong_components: number
  hops: number
  fanout: number
}
export type Case = {
  case_id: number
  title: string
  status: Status
  outcome: string | null
  reviewer: string
  alert_ids: number[]
  revision: number
  updated_at: string
}
export type Investigation = Case & {
  history: (Note & { revision: number; outcome: string | null; recorded_at: string })[]
  evidence: ({ alert_id: number; revision: number; evidence_id: number; captured_at: string } & (
    | { kind: "ALERT"; snapshot: Detail }
    | { kind: "ACCOUNT"; snapshot: { profile: Profile; activity: HistoryPage; network: Network } }
  ))[]
}
export type Bucket = { label: string | number; predictions: number; alerts: number }
export type OverviewData = {
  critical_open: number
  reviewing: number
  active_cases: number
  risk: Partial<Record<Risk, number>>
  types: Bucket[]
  steps: Bucket[]
}
export type Metrics = {
  transactions: number
  predictions: number
  alerts: number
  open_alerts: number
  median_model_ms: number | null
  p95_model_ms: number | null
  model_version: string
  operations: {
    requests: number
    errors: number
    server_errors: number
    requests_per_second: number | null
    request_ms: { p95: number } | null
    database_ms: { p95: number } | null
  }
}
export type Model = {
  version: string
  deployment: string
  threshold: number | null
  candidate: { family: string; group: string; strategy: string }
  calibration: { slope: number; intercept: number }
  columns: string[]
  lineage: { run_id: string; registry_version: number } | null
  monitoring: {
    window: { start: number; end: number; as_of: number; delay: number }
    labelled: number
    pending: number
    total_variation: Record<string, number>
    warnings: string[]
    performance: {
      precision: number | null
      recall: number | null
      brier: number
      reliability: { bin: number; rows: number; predicted: number; observed: number }[]
    } | null
  } | null
}
