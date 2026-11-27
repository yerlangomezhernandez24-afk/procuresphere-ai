import { request } from '../api'
import type { Graph, Validation } from '../workflows/contracts'

export type RunState = 'QUEUED' | 'RUNNING' | 'WAITING_FOR_HUMAN' | 'WAITING_FOR_EVENT' | 'WAITING_FOR_TIMER'
  | 'WAITING_FOR_AI' | 'RETRY_SCHEDULED' | 'COMPLETED' | 'FAILED' | 'CANCELLED'
export type Page<T> = { items: T[]; next_offset: number | null }
export type Version = {
  revision: number; name: string; state: 'DRAFT' | 'VALIDATED' | 'PUBLISHED' | 'RETIRED' | 'DISABLED'
  saved_at: string; digest: string | null; runtime: number | null; event: string | null; published_at: string | null
}
export type VersionDetail = Version & { graph: Graph }
export type Execution = {
  id: string; workflow_id: string; revision: number; workflow_name: string; invoice_id: string; invoice_number: string
  source_event: string | null; correlation_id: string; initiator_id: string; state: RunState; node_id: string
  created_at: string; started_at: string | null; finished_at: string | null; due_at: string
}
export type Step = { node_id: string; state: string; attempts: number; output: Record<string, unknown> | null
  entered_at: string | null; ended_at: string | null }
export type Activity = { id: number; action: string; actor_id: string | null; service: string | null
  correlation_id: string; causation_id: string | null; node_id: string | null; attempt_id: string | null
  occurred_at: string; previous_state: string | null; new_state: string | null; metadata: Record<string, unknown> }
export type Attempt = { id: string; node_id: string; number: number; worker: string; state: string; error: string | null
  started_at: string; ended_at: string | null }
export type HumanTask = {
  id: string; execution_id: string; invoice_id: string; invoice_number: string; workflow_name: string; node_id: string
  state: string; priority: 'NORMAL' | 'HIGH'; version: number; invoice_version: number; match_id: string
  due_at: string; claimed_by: string | null; decided_by: string | null; reason: string | null
}
export type ExecutionDetail = Execution & { graph: Graph; artifact_digest: string; steps: Step[]
  attempts: Attempt[]; activity: Activity[]; tasks: HumanTask[] }
export type Runtime = { mode: 'design' | 'controlled_local'; worker_online: boolean; counts: Partial<Record<RunState, number>>
  pending_events: number; oldest_event: string | null; open_tasks: number; overdue_tasks: number
  open_incidents: number; retries: number }
export type BusinessEvent = { id: string; kind: string; subject_id: string; subject_version: number
  correlation_id: string; causation_id: string | null; occurred_at: string; handled_at: string | null
  disposition: string | null; attempts: number }
export type Incident = { id: string; execution_id: string; correlation_id: string; workflow_name: string
  node_id: string; code: string; state: string; recommendation: string; occurred_at: string; resolved_at: string | null }
export type Catalog = { kind: string; name: string; category: string; description: string; effect: string; attempts: number }
export type Simulation = { node_id: string; kind: string; branch: string | null; explanation: Record<string, unknown> }
export type Decision = 'approve' | 'reject' | 'request_information'

const root = '/automation'
const get = <T>(path: string) => request<T>(root + path)
function post<T>(path: string, body: unknown, key?: string) {
  return request<T>(root + path, { method: 'POST', body: JSON.stringify(body),
    headers: key ? { 'Idempotency-Key': key } : undefined })
}
export function filters(values: Record<string, string | number | boolean | undefined>) {
  return '?' + new URLSearchParams(Object.entries(values).filter(([, value]) =>
    value !== undefined && value !== '').map(([key, value]) => [key, String(value)]))
}
export const automation = {
  catalog: () => get<Catalog[]>('/catalog'),
  runtime: () => get<Runtime>('/status'),
  versions: (workflow: string, offset = 0) => get<Page<Version>>('/workflows/' + workflow + '/versions?offset=' + offset),
  version: (workflow: string, revision: number) => get<VersionDetail>('/workflows/' + workflow + '/versions/' + revision),
  compile: (workflow: string, revision: number) =>
    post<{ validation: Validation; digest: string | null; runtime: number }>('/workflows/' + workflow + '/compile', { revision }),
  publish: (workflow: string, revision: number, event: string | null) =>
    post<VersionDetail>('/workflows/' + workflow + '/publish', { revision, event }),
  disable: (workflow: string, revision: number) => post<VersionDetail>('/workflows/' + workflow + '/disable', { revision }),
  simulate: (workflow: string, revision: number, outcome: string) =>
    post<Simulation[]>('/workflows/' + workflow + '/simulate', { revision, outcome }),
  execute: (workflow_id: string, revision: number, invoice_id: string, key: string) =>
    post<Execution>('/executions', { workflow_id, revision, invoice_id }, key),
  executions: (state: string, offset: number, q: string) => get<Page<Execution>>('/executions' + filters({ state, offset, q, limit: 15 })),
  execution: (id: string) => get<ExecutionDetail>('/executions/' + id),
  cancel: (id: string) => post<Execution>('/executions/' + id + '/cancel', {}),
  tasks: (state: string, priority: string, overdue: boolean, offset: number) =>
    get<Page<HumanTask>>('/tasks' + filters({ state, priority, overdue, offset, limit: 15 })),
  task: (id: string) => get<HumanTask>('/tasks/' + id),
  claim: (task: HumanTask) => post<HumanTask>('/tasks/' + task.id + '/claim', { revision: task.version }),
  decide: (task: HumanTask, decision: Decision, reason: string, key: string) =>
    post<HumanTask>('/tasks/' + task.id + '/decision', { decision, revision: task.version, reason }, key),
  events: (kind: string, offset: number) => get<Page<BusinessEvent>>('/events' + filters({ kind, offset, limit: 15 })),
  incidents: (offset: number) => get<Page<Incident>>('/incidents' + filters({ offset, limit: 15 })),
  incident: (id: string) => get<Incident>('/incidents/' + id),
  acknowledge: (id: string) => post<Incident>('/incidents/' + id + '/acknowledge', {}),
}
