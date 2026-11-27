import { downloadAttachment, request } from '../api'
import type { Page } from '../enterprise/types'
import { write } from '../sourcing/api'
import type { Revision } from '../sourcing/api'

export type Doc = {
  id: string; supplier_id: string | null; kind: string; related_id: string | null; supersedes_id: string | null
  original_name: string; mime: string; size: number; sha256: string; status: string; version: number; created_at: string
}
export type Line = {
  item_code: string; description: string; unit: string; quantity: string; unit_cost: string
  discount_rate: string; tax_rate: string; extra: string; order_position: number | null
}
export type PriceLine = Line & { position: number; base: string; discount: string; net: string; tax: string; total: string }
export type Invoice = {
  id: string; order_id: string; order_number: number; supplier_id: string; supplier: string; invoice_number: string
  fiscal_key: string | null; currency: string; issued_on: string; due_on: string; terms: string; document_id: string | null
  subtotal: string; tax: string; discount: string; total: string; reported_total: string; status: string; version: number
  content_version: number; current_run_id: string | null; created_at: string
}
export type InvoiceInput = Pick<Invoice, 'order_id' | 'invoice_number' | 'fiscal_key' | 'currency' | 'issued_on' | 'due_on' | 'terms' | 'document_id' | 'reported_total'>
  & { lines: Line[] }
export type Extraction = {
  document_version: number; status: string; method: string
  result: { fields: { field: string; original: string; normalized: string; page: number | null; fragment: string; method: string }[]
    pages: string[]; issues: string[]; payload: Record<string, unknown> }
}
export type Policy = { version: number; absolute: string; percentage: string; unit_price: string; rounding: string }
type Difference = { code: string; position: number; expected: string | null; actual: string | null }
export type Match = {
  id: string; invoice_revision: number; order_version: number; policy_version: number; status: string
  correlation_id: string; created_at: string; result: { engine: string; policy: Policy; issues: Difference[]; tolerated: Difference[]
    lines: { position: number; order_position: number | null; ordered: string; received: string; previously_invoiced: string
      available: string; invoiced: string; unit: string; expected_total: string | null; invoice_total: string; receipt_ids: string[] }[] }
}
export type Case = {
  id: string; invoice_id: string; invoice_number: string; code: string; invoice_position: number; candidate_id: string | null
  severity: string; state: string; owner_id: string | null; owner: string | null; version: number; evidence: Record<string, unknown>; updated_at: string
}
export type Decision = { id: string; match_id: string; decision: string; reason: string; actor: string; correlation_id: string; created_at: string }
export type Event = { id: string; action: string; actor: string; metadata: Record<string, unknown>; correlation_id: string; occurred_at: string }
type TraceEvent = Event & { resource: string; resource_id: string }
export type Detail = { invoice: Invoice; lines: PriceLine[]; document: Doc | null; current_match: Match | null; stale: boolean
  exceptions: Case[]; decisions: Decision[]; activity: Event[] }
export type Dashboard = { received: number; pending: number; matched: number; blocked: number; simulated: number; exceptions: number
  by_currency: { currency: string; count: number; total: string }[]; aging: { currency: string; age: string; count: number; total: string }[] }

const documentRoot = (external: boolean) => external ? '/supplier-portal/invoice-documents' : '/documents'
const paginate = <T>(path: string, offset: number, params?: Record<string, string>) =>
  request<Page<T>>(path + '?' + new URLSearchParams({ offset: String(offset), ...params }))

export const ap = {
  dashboard: () => request<Dashboard>('/payables-dashboard'),
  documents: (offset: number, filters?: Record<string, string>, external = false) => paginate<Doc>(documentRoot(external), offset, filters),
  document: (id: string, external = false) => request<Doc>(documentRoot(external) + '/' + id),
  extraction: (id: string) => request<Extraction | null>('/documents/' + id + '/extraction'),
  download: (doc: Doc, external = false) => downloadAttachment(documentRoot(external) + '/' + doc.id + '/download', doc.original_name),
  upload: (file: File, params: Record<string, string>, key: string, external = false) =>
    request<Revision>(documentRoot(external) + '?' + new URLSearchParams({ name: file.name, ...params }), {
      method: 'POST', body: file, headers: { 'Content-Type': 'application/octet-stream', 'Idempotency-Key': key },
    }),
  extract: (doc: Doc, key: string) => write<Revision>('/documents/' + doc.id + '/extract', { version: doc.version }, 'POST', key),
  invoices: (offset: number, filters?: Record<string, string>, external = false) =>
    paginate<Invoice>(external ? '/supplier-portal/invoices' : '/invoices', offset, filters),
  invoice: (id: string) => request<Detail>('/invoices/' + id),
  save: (data: InvoiceInput, key: string, base?: Invoice, reason?: string) => base
    ? write<Revision>('/invoices/' + base.id, { ...data, version: base.version, reason }, 'PUT', key)
    : write<Revision>('/invoices', data, 'POST', key),
  command: (item: Invoice, action: string, data: object, key: string) =>
    write<Revision>('/invoices/' + item.id + '/' + action, { version: item.version, ...data }, 'POST', key),
  matches: (id: string, offset: number) => paginate<Match>('/invoices/' + id + '/matches', offset),
  trace: (id: string, offset: number) => paginate<TraceEvent>('/invoices/' + id + '/trace', offset),
  exceptions: (offset: number, filter?: Record<string, string>) => paginate<Case>('/invoice-exceptions', offset, filter),
  exception: (id: string) => request<Case>('/invoice-exceptions/' + id),
  caseActivity: (id: string) => request<Event[]>('/invoice-exceptions/' + id + '/activity'),
  caseAction: (item: Case, data: object, key: string) =>
    write<Revision>('/invoice-exceptions/' + item.id + '/actions', { ...data, version: item.version }, 'POST', key),
  caseOwners: () => request<{ id: string; name: string }[]>('/invoice-exception-owners'),
  policy: () => request<Policy>('/matching-policy'),
  savePolicy: (data: Omit<Policy, 'version'> & { reason: string }, key: string) => write<Revision>('/matching-policy', data, 'POST', key),
}
