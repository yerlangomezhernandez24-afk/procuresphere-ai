import { request } from '../api'
import type { Doc, Extraction } from '../payables/api'

export type Agent = { agent: string; title: string; description: string; version: number; tools: string[]
  permissions: string[]; requires_human: boolean; evaluation: string }
export type Capability = { id: string; level: 'DETERMINISTIC' | 'EVIDENCE' | 'GENERATIVE'; title: string; version: number
  dependencies: string[]; state: string; evaluation: string; scope: string; permissions: string[]
  implementation: string; blocked_reason: string | null; evidence: string; model: string | null; last_result: string | null }
export type BenchmarkRow = { model: string; variant: 'A' | 'B' | 'C' | 'D'; cases: number; attempted: number; positive: number; correct: number
  negative: number; abstained: number; false_abstention: number; correct_route?: number; correct_args?: number
  fields_exact?: number; refs_exact?: number; financial_correct?: number; financial_cases?: number
  median_ms: number | null; max_ms: number | null; failures: Record<string, number> }
export type Benchmark = { state: string; dataset: string | null; dataset_hash: string | null; rows: BenchmarkRow[]
  agent_results: (BenchmarkRow & { agent: string })[]; limits: string[] }
export type Tool = { name: string; description: string; permission: string; resource_required: boolean; read_only: boolean
  authorized_agents: string[]; resource_kind: string; timeout_ms: number; max_references: number; version: number
  argument_schema: Record<string, unknown>; expected_errors: string[] }
export type Health = { status: string; model: string; runtime_version: string | null; digest: string | null
  latency_ms: number | null; context: number; checked_at: string | null; gpu_bytes: number | null; pending: number }
export type Citation = { id: string; kind: string; resource_id: string; revision: number; digest: string; title: string
  passage: string; page: number | null; field: string | null }
export type Retrieval = { state: string; evidence: Citation[]; facts: Record<string, unknown> }
export type Policy = { id: string; revision: number; code: string; title: string; scope: string; valid_from: string
  valid_until: string | null; withdrawn: boolean; digest: string; rule_key: string | null; rule_value: string | null }
export type Run = { id: string; actor_id: string; agent: string; agent_version: number; resource_id: string | null
  correlation_id: string; model: string | null; state: string; error: string | null; latency_ms: number | null
  created_at: string; started_at: string | null; finished_at: string | null; attempts: number }
export type Proposal = { id: string; run_id: string; resource_id: string; resource_version: number; digest: string
  state: string; version: number; requester: string; reviewer: string | null; reason: string | null; expires_at: string }
export type Claim = { name: string; value: string; citation_id: string; unit: string | null; currency: string | null }
export type ReconciliationLine = { position: number; order_position: number; ordered: string; invoiced: string; received: string
  available: string; missing: string; unit: string; invoice_total: string; expected_total: string | null }
export type Result = { outcome: string; authority: string; facts: Record<string, unknown>; citations: Citation[]
  origin: string | null; claims: Claim[]; limitations: string[]; model_evaluation: string }
export type Detail = Run & { result: Result | null; proposal: Proposal | null
  events: { id: number; action: string; actor_id: string | null; service: string | null; detail: Record<string, unknown>; occurred_at: string }[] }
export type DocumentView = { document: Doc; extraction: Extraction | null
  review: null | { state: string; overrides: { field: string; value: string }[]; reason: string }
  financial: { state: string; computed?: string; reported?: string } }
export type Evaluation = { id: string; model: string; model_digest: string; agent: string; dataset_hash: string
  verdict: string; metrics: Record<string, unknown>; created_at: string }
type Page<T> = { items: T[]; next_offset: number | null }

const get = <T>(path: string) => request<T>('/ai' + path)
const post = <T>(path: string, body: unknown, key?: string) => request<T>('/ai' + path, {
  method: 'POST', body: JSON.stringify(body), headers: key ? { 'Idempotency-Key': key } : undefined,
})
export const ai = {
  agents: () => get<Agent[]>('/agents'),
  capabilities: () => get<Capability[]>('/capabilities'),
  benchmark: () => get<Benchmark>('/benchmark'),
  tools: () => get<Tool[]>('/tools'),
  health: () => get<Health>('/runtime'),
  policies: () => get<Page<Policy>>('/knowledge?limit=25'),
  search: (q: string) => get<Retrieval>('/knowledge/search?' + new URLSearchParams({ q })),
  passage: (id: string) => get<Citation>('/knowledge/passages/' + id),
  savePolicy: (body: object) => post<Policy>('/knowledge', body),
  runs: (offset: number, state: string) => {
    const query = new URLSearchParams({ limit: '15', offset: String(offset) })
    if (state) query.set('state', state)
    return get<Page<Run>>('/runs?' + query)
  },
  run: (id: string) => get<Detail>('/runs/' + id),
  start: (body: object, key: string) => post<Detail>('/runs', body, key),
  cancel: (id: string) => post<Detail>('/runs/' + id + '/cancel', {}),
  document: (id: string) => get<DocumentView>('/documents/' + id),
  reviewDocument: (id: string, body: object, key: string) => post('/documents/' + id + '/review', body, key),
  proposals: () => get<Page<Proposal>>('/proposals?limit=30'),
  decide: (item: Proposal, state: string, reason: string, key: string) =>
    post<Proposal>('/proposals/' + item.id + '/decision', { version: item.version, state, reason }, key),
  evaluations: () => get<Page<Evaluation>>('/evaluations?limit=30'),
}
