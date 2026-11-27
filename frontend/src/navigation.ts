export type View = 'overview' | 'studio' | 'library' | 'status' | 'dashboard' | 'requisitions'
  | 'request' | 'request-form' | 'approvals' | 'budgets' | 'audit' | 'members'
  | 'suppliers' | 'supplier' | 'rfqs' | 'rfq' | 'orders' | 'order' | 'commitments'
  | 'portal' | 'portal-rfq' | 'portal-orders' | 'portal-order' | 'portal-ap' | 'portal-document'
  | 'payables' | 'documents' | 'document' | 'invoices' | 'invoice' | 'invoice-new' | 'invoice-finance'
  | 'finance' | 'invoice-exceptions' | 'invoice-exception' | 'automation' | 'execution' | 'automation-task' | 'automation-incident' | 'intelligence' | 'ai-run' | 'ai-document' | 'analytics' | 'integration'
const views = new Set<View>(['overview', 'studio', 'library', 'status', 'dashboard', 'requisitions',
  'request', 'request-form', 'approvals', 'budgets', 'audit', 'members', 'suppliers', 'supplier', 'rfqs', 'rfq',
  'orders', 'order', 'commitments', 'portal', 'portal-rfq', 'portal-orders', 'portal-order', 'portal-ap', 'portal-document',
  'payables', 'documents', 'document', 'invoices', 'invoice', 'invoice-new', 'invoice-finance', 'finance', 'invoice-exceptions', 'invoice-exception', 'automation', 'execution', 'automation-task', 'automation-incident', 'intelligence', 'ai-run', 'ai-document', 'analytics', 'integration'])

export function href(view: View, id?: string) {
  const query = new URLSearchParams({ view })
  if (id) query.set('id', id)
  return '/?' + query.toString()
}

export function getRoute(): { view: View; id?: string } {
  const query = new URLSearchParams(location.search)
  const view = query.get('view') as View | null
  return { view: view && views.has(view) ? view : 'overview', id: query.get('id') || undefined }
}

export const EXAMPLE_ID = '42e52da6-e85e-4d83-b37d-b8da27217933'

