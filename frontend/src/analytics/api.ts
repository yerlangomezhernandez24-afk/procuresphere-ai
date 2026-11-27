import { downloadAttachment, request } from '../api'

export type Row = Record<string, unknown>
export type Filters = { start: string; end: string; department?: string; supplier?: string
  category?: string; currency?: string; status?: string }
export type Snapshot = { id: string; org_id: string; created_at: string
  schema_version: number; digest: string; filters: Filters }
export type Detail = Snapshot & { counts: Record<string, number>; warnings: string[]; sources: Record<string, string> }
export type Result = { snapshot_id: string; filters: Filters; captured_at: string; result: Row }
export type Page<T> = { items: T[]; next_offset: number | null }
export type Entry = { id: string; activity: string; occurred_at: string; resource_type: string; resource_id: string
  source: string; source_id: string; state: string | null; objects: Record<string, string> }
export type Scenario = { id: string; snapshot_id: string; created_at: string; parameters: Row; result: Row }
export type Export = { id: string; snapshot_id: string; kind: string; format: string; size: number; digest: string; created_at: string }
export type Perspective = { id: string; title: string; boundary: string }
export type Choice = { id: string; name: string }
export type Dimensions = { departments: Choice[]; suppliers: Choice[]; currencies: string[]; categories: string[] }
export const get = <T>(path: string) => request<T>('/analytics' + path)
export const post = <T>(path: string, body: object, key: string) => request<T>('/analytics' + path, {
  method: 'POST', body: JSON.stringify(body), headers: { 'Idempotency-Key': key },
})
export const exportFile = (item: Export) =>
  downloadAttachment('/analytics/exports/' + item.id + '/file', 'procuresphere-' + item.id + '.' + item.format)
export const list = (value: unknown): Row[] => Array.isArray(value) ? value as Row[] : []
