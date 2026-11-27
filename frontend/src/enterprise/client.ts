import { request } from '../api'
import type { Audit, Budget, BudgetInput, CostCenter, Dashboard, Department, Detail, Identity,
  Member, Operation, Page, ReqInput, Requisition, Reservation, Status, Transition } from './types'

function write<T>(path: string, data: object, method = 'POST', headers?: HeadersInit) {
  return request<T>(path, { method, headers, body: JSON.stringify(data) })
}

export const enterpriseApi = {
  login: (email: string, password: string) => write<Identity>('/auth/login', { email, password }, 'POST', { 'X-Procure-Login': '1' }),
  me: () => request<Identity>('/auth/me'),
  logout: () => write<void>('/auth/logout', {}),
  dashboard: () => request<Dashboard>('/dashboard'),
  departments: () => request<Department[]>('/departments'),
  centers: () => request<CostCenter[]>('/cost-centers'),
  requisitions: (offset: number, inbox = false, status?: Status) => {
    const filters = new URLSearchParams({ offset: String(offset), inbox: String(inbox) })
    if (status) filters.set('status', status)
    return request<Page<Requisition>>('/requisitions?' + filters)
  },
  requisition: (id: string) => request<Detail>('/requisitions/' + encodeURIComponent(id)),
  saveRequisition: (data: ReqInput, base?: Detail) => base
    ? write<Detail>('/requisitions/' + base.id, { ...data, version: base.version }, 'PUT')
    : write<Detail>('/requisitions', data),
  transition: (id: string, operation: Operation, data: { version: number; reason?: string }, key?: string) =>
    write<Transition>('/requisitions/' + id + '/' + operation, data, 'POST', key ? { 'Idempotency-Key': key } : undefined),
  budgets: (offset: number) => request<Page<Budget>>('/budgets?offset=' + offset),
  reservations: (id: string, offset: number) => request<Reservation[]>('/budget-reservations?budget_id=' + id + '&offset=' + offset),
  createBudget: (data: BudgetInput) => write<Budget>('/budgets', data),
  updateBudget: (budget: Budget, allocated: string, active: boolean) =>
    write<Budget>('/budgets/' + budget.id, { allocated, active, version: budget.version }, 'PUT'),
  audit: (offset: number) => request<Page<Audit>>('/audit-events?offset=' + offset),
  members: (offset: number) => request<Member[]>('/memberships?offset=' + offset),
  createMember: (data: Pick<Member, 'name' | 'email' | 'roles' | 'department_id'> & { password: string }) => write<Member>('/memberships', data),
  updateMember: (data: Pick<Member, 'id' | 'roles' | 'department_id' | 'active'>) => {
    const { id, ...input } = data
    return write<Member>('/memberships/' + id, input, 'PUT')
  },
}

