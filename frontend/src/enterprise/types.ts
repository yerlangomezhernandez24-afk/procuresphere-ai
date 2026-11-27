export type Organization = { id: string; slug: string; name: string; roles: Role[] }
export type Identity = {
  id: string; name: string; email: string; active_organization: string | null
  organizations: Organization[]; permissions: string[]; csrf_token: string
  principal_kind?: 'internal' | 'supplier'; supplier_id?: string | null
}
export type Role = 'org_admin' | 'requester' | 'approver' | 'budget_manager' | 'procurement_officer' | 'auditor'
  | 'receiving_officer' | 'payables_analyst' | 'financial_approver'
export const roles: Record<Role, string> = {
  org_admin: 'Administración', requester: 'Solicitante', approver: 'Aprobación',
  budget_manager: 'Presupuesto', procurement_officer: 'Compras', auditor: 'Auditoría',
  receiving_officer: 'Recepción', payables_analyst: 'Cuentas por pagar', financial_approver: 'Aprobación financiera',
}
export type Page<T> = { items: T[]; next_offset: number | null }
export type Department = { id: string; name: string }
export type CostCenter = Department & { department_id: string; code: string }
export type Status = 'DRAFT' | 'SUBMITTED' | 'UNDER_REVIEW' | 'APPROVED' | 'REJECTED' | 'CANCELLED'
export const statuses: Record<Status, string> = {
  DRAFT: 'Borrador', SUBMITTED: 'Enviada', UNDER_REVIEW: 'En revisión',
  APPROVED: 'Aprobada', REJECTED: 'Rechazada', CANCELLED: 'Cancelada',
}
export type Priority = 'LOW' | 'NORMAL' | 'HIGH' | 'URGENT'
export const priorities: Record<Priority, string> = {
  LOW: 'Baja', NORMAL: 'Normal', HIGH: 'Alta', URGENT: 'Urgente',
}
export type LineInput = { description: string; quantity: string; unit_cost: string }
export type ReqInput = {
  department_id: string; cost_center_id: string; justification: string; priority: Priority
  needed_on: string; currency: string; lines: LineInput[]
}
export type Requisition = Omit<ReqInput, 'lines' | 'justification'> & {
  id: string; number: number; requester_id: string; requester: string; department: string
  cost_center: string; total: string; status: Status; version: number; created_at: string; updated_at: string
}
export type Detail = Requisition & {
  justification: string; lines: (LineInput & { position: number; total: string })[]
  budget: Budget | null; reservation: Reservation | null; decisions: Decision[]
}
export type BudgetInput = { cost_center_id: string; currency: string; starts_on: string; ends_on: string; allocated: string }
export type Budget = BudgetInput & { id: string; cost_center: string; reserved: string; committed: string; available: string; active: boolean; version: number }
export type Reservation = { id: string; requisition_id: string; budget_id: string; currency: string; amount: string; created_at: string; state: 'PENDING' | 'CONVERTED' }
export type Decision = { actor_id: string; actor: string; decision: 'APPROVED' | 'REJECTED'; reason: string | null; occurred_at: string }
export type Audit = {
  id: string; org_id: string; actor_id: string; actor: string; action: string; resource: string
  resource_id: string; correlation_id: string; previous_state: string | null; new_state: string | null
  outcome: string; occurred_at: string; actor_kind?: 'internal' | 'supplier'
}
export type Dashboard = {
  pending: number; approved: number; rejected: number
  budget: Pick<Budget, 'currency' | 'allocated' | 'reserved' | 'committed' | 'available'>[]
  activity: Audit[]
}
export type Member = { id: string; name: string; email: string; roles: Role[]; department_id: string | null; active: boolean }
export type Operation = 'submit' | 'review' | 'approve' | 'reject' | 'cancel'
export type Transition = { id: string; status: Status; version: number; reservation_id: string | null }

