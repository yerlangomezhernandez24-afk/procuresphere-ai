import { request } from '../api'
import type { Page } from '../enterprise/types'

export type Revision = { id: string; state: string; version: number }
export type SupplierProfile = {
  categories: string[]; contacts: { name: string; email: string; phone: string }[]
  documents: { title: string; kind: string; reference: string }[]
  commercial_terms: string; delivery_terms: string; payment_terms: string
}
export type Supplier = Revision & {
  code: string; legal_name: string; trade_name: string; tax_id: string; country: string; currency: string
  profile: SupplierProfile
}
export type PortalProfile = Omit<Supplier, 'version' | 'tax_id'>
export type SupplierDraft = Omit<Supplier, keyof Revision | 'profile'> & SupplierProfile
export type SupplierDetail = { supplier: Supplier; orders: Order[]; quotes: Quote[]; receipts: Receipt[]; metrics: Record<string, unknown> }
export type SupplierHistory = { version: number; state: string; reason: string | null; actor: string; created_at: string }
export type Weights = { price: number; delivery: number; quality: number }
export type Line = { position: number; description: string; quantity: string; unit: string; details: string }
export type Price = { position: number; unit_cost: string; discount: string; tax: string; extra: string }
export type Quote = Revision & {
  rfq_id: string; supplier_id: string; revision: number; previous_id: string | null; total: string; currency: string
  lead_days: number; valid_until: string; terms: string; comments: string; lines: (Line & Price & { total: string })[]
}
export type QuoteInput = { lines: Price[]; lead_days: number; valid_until: string; terms: string; comments: string }
export type RFQ = Revision & {
  description: string; category: string; req_id: string; deadline: string; opened_at: string | null
  currency: string; weights: Weights; lines: Line[]; publication_version: number | null; request_number: number
}
export type PortalRfq = Pick<RFQ, 'id' | 'state' | 'description' | 'category' | 'deadline' | 'opened_at' | 'currency' | 'weights' | 'lines' | 'publication_version'>
  & { submission_open: boolean }
export type Offer = Quote & {
  supplier: string; exclusions: string[]; score: string | null
  components: { criterion: string; value: string | number | null; normalized: string; weight: number; contribution: string; evidence: string }[]
}
export type Comparison = { method: string; currency: string; weights: Weights; offers: Offer[] }
export type Award = { id: string; state: string; proposed_by: string; supplier_id: string; quote_id: string; justification: string; evaluation: Comparison }
export type RFQDetail = { rfq: RFQ; invitations: Pick<Supplier, 'id' | 'trade_name' | 'state'>[]; award: Award | null }
export type RFQInput = {
  description: string; category: string; deadline: string; suppliers: string[]
  weights: Weights; requirements: Pick<Line, 'position' | 'unit' | 'details'>[]
}
export type Quality = { quote_id: string; score: number; evidence: string }
export type Order = Revision & {
  number: number; supplier: string; supplier_id: string; currency: string; total: string; terms: string
  expected_on: string; issued_at: string | null; rfq_id: string; req_id: string; award_id: string
  prepared_by: string; approved_by: string | null
}
export type OrderLine = Line & { pricing: Price; total: string; accepted: string; rejected: string; pending: string; cancelled: string }
export type Receipt = { id: string; order_id: string; delivery_reference: string; received_at: string; receiver: string; notes: string }
export type ReceiptLine = { position: number; delivered: string; accepted: string; rejected: string; notes: string }
export type ReceiptDetail = { receipt: Receipt; lines: (ReceiptLine & { description: string; unit: string })[] }
export type OrderDetail = {
  order: Order; lines: OrderLine[]; receipts: Receipt[]
  commitment?: Pick<Commitment, 'original' | 'held' | 'currency' | 'budget_id'> | null
  history?: { action: string; actor: string; new_state: string; occurred_at: string; correlation_id: string }[]
}
export type Commitment = {
  order_id: string; budget_id: string; original: string; held: string; currency: string; number: number; state: string
  supplier: string; allocated: string; pending_reservations: string; committed: string; available: string
}
export type Movement = { id: string; kind: string; reserved_delta: string; committed_delta: string; reason: string; occurred_at: string }
type Mutation = Revision & { receipt_id?: string | null }

function list<T>(path: string, offset = 0, values: Record<string, string> = {}) {
  return request<Page<T>>(path + '?' + new URLSearchParams({ offset: String(offset), ...values }))
}
export function write<T>(path: string, body: object, method: 'POST' | 'PUT' = 'POST', key?: string) {
  return request<T>(path, { method, body: JSON.stringify(body), headers: key ? { 'Idempotency-Key': key } : undefined })
}
export const api2 = {
  suppliers: (offset: number, values?: Record<string, string>) => list<Supplier>('/suppliers', offset, values),
  supplier: (id: string) => request<SupplierDetail>('/suppliers/' + id),
  supplierHistory: (id: string, offset: number) => list<SupplierHistory>('/suppliers/' + id + '/history', offset),
  saveSupplier: (data: SupplierDraft, base?: Supplier) => base
    ? write<Supplier>('/suppliers/' + base.id, { ...data, version: base.version }, 'PUT')
    : write<Supplier>('/suppliers', data),
  supplierAction: (id: string, action: string, data: object) => write<Supplier>('/suppliers/' + id + '/lifecycle/' + action, data),
  provision: (id: string, account: object) => write<object>('/suppliers/' + id + '/accounts', account),
  accounts: (id: string) => request<{ id: string; name: string; email: string; active: boolean }[]>('/suppliers/' + id + '/accounts'),
  rfqs: (offset: number) => list<RFQ>('/rfqs', offset),
  rfq: (id: string) => request<RFQDetail>('/rfqs/' + id),
  saveRfq: (data: RFQInput, reqId: string, existing?: RFQ) => existing
    ? write<RFQDetail>('/rfqs/' + existing.id, { ...data, version: existing.version }, 'PUT')
    : write<RFQDetail>('/rfqs', { ...data, req_id: reqId }),
  rfqAction: (id: string, action: string, body: object, key: string) => write<Mutation>('/rfqs/' + id + '/lifecycle/' + action, body, 'POST', key),
  comparison: (id: string, quality: Quality[]) => write<Comparison>('/rfqs/' + id + '/comparison', { quality }),
  propose: (id: string, data: object, key: string) => write<Mutation>('/rfqs/' + id + '/awards', data, 'POST', key),
  award: (rfq: string, award: string, action: string, data: object, key: string) =>
    write<Mutation>('/rfqs/' + rfq + '/awards/' + award + '/' + action, data, 'POST', key),
  orders: (offset: number, external = false) => list<Order>((external ? '/supplier-portal' : '') + '/purchase-orders', offset),
  order: (id: string, external = false) => request<OrderDetail>((external ? '/supplier-portal' : '') + '/purchase-orders/' + id),
  createOrder: (award_id: string, expected_on: string, key: string) => write<Mutation>('/purchase-orders', { award_id, expected_on }, 'POST', key),
  editOrder: (id: string, body: object) => write<Mutation>('/purchase-orders/' + id, body, 'PUT'),
  orderAction: (id: string, action: string, body: object, key: string) => write<Mutation>('/purchase-orders/' + id + '/lifecycle/' + action, body, 'POST', key),
  receive: (id: string, body: object, key: string) => write<Mutation>('/purchase-orders/' + id + '/receipts', body, 'POST', key),
  receipt: (id: string, receipt: string) => request<ReceiptDetail>('/purchase-orders/' + id + '/receipts/' + receipt),
  commitments: (offset: number) => list<Commitment>('/procurement/commitments', offset),
  movements: (id: string) => request<Movement[]>('/procurement/commitments/' + id + '/movements'),
  dashboard: () => request<Record<string, number>>('/procurement/dashboard'),
  profile: () => request<PortalProfile>('/supplier-portal/profile'),
  invitations: (offset: number) => list<RFQ>('/supplier-portal/rfqs', offset),
  invited: (id: string) => request<PortalRfq>('/supplier-portal/rfqs/' + id),
  quotations: (id: string, offset: number) => list<Quote>('/supplier-portal/rfqs/' + id + '/quotations', offset),
  saveQuote: (rfq: string, body: QuoteInput, base?: Quote) => base
    ? write<Quote>('/supplier-portal/quotations/' + base.id, { ...body, version: base.version }, 'PUT')
    : write<Quote>('/supplier-portal/rfqs/' + rfq + '/quotations', body),
  quoteAction: (id: string, action: string, body: object, key: string) => write<Mutation>('/supplier-portal/quotations/' + id + '/' + action, body, 'POST', key),
  acknowledge: (id: string, body: object, key: string) => write<Mutation>('/supplier-portal/purchase-orders/' + id + '/acknowledge', body, 'POST', key),
}
