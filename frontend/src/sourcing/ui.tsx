import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { errorMessage } from '../api'
import { ErrorNotice } from '../ui'

const titles: Record<string, string> = {
  DRAFT: 'Borrador', PENDING_REVIEW: 'En homologación', ACTIVE: 'Activo', SUSPENDED: 'Suspendido',
  BLOCKED: 'Bloqueado', ARCHIVED: 'Archivado', OPEN: 'Abierta', CLOSED: 'Cerrada', EVALUATING: 'En evaluación',
  AWARDED: 'Adjudicada', CANCELLED: 'Cancelada', SUBMITTED: 'Enviada', WITHDRAWN: 'Retirada',
  SUPERSEDED: 'Reemplazada', SELECTED: 'Seleccionada', NOT_SELECTED: 'No seleccionada',
  PROPOSED: 'Propuesta', CONFIRMED: 'Confirmada', REJECTED: 'Rechazada',
  PENDING_APPROVAL: 'Pendiente de aprobación', APPROVED: 'Aprobada', ISSUED: 'Emitida',
  ACKNOWLEDGED: 'Reconocida', PARTIALLY_RECEIVED: 'Recepción parcial', FULLY_RECEIVED: 'Recepción completa',
  EACH: 'Unidad', SERVICE: 'Servicio', KG: 'Kilogramo', HOUR: 'Hora',
  price: 'Precio', delivery: 'Plazo', quality: 'Calidad',
  supplier_not_eligible: 'Proveedor no elegible', quotation_expired: 'Vigencia vencida',
  manual_score_missing: 'Falta evaluación manual', incompatible_quotation: 'Oferta incompatible',
}
export const titleOf = (state: string) => titles[state] ?? state
export const orderNumber = (number: number) => 'OC-' + String(number).padStart(6, '0')
export const quantity = (value: string) => value.replace(/(\.[0-9]*?[1-9])0+$|\.0+$/, '$1')
export const dateInput = (value: string) => {
  const d = new Date(value)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

export function Stage({ state }: { state: string }) {
  const tone = ['ACTIVE', 'APPROVED', 'AWARDED', 'CONFIRMED', 'FULLY_RECEIVED', 'SELECTED'].includes(state)
    ? 'ready' : ['BLOCKED', 'CANCELLED', 'REJECTED'].includes(state) ? 'alert-stage' : ''
  return <span className={'badge ' + tone}>{titleOf(state)}</span>
}

export function Section({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return <section className="business-card"><div className="business-card-head"><h2>{title}</h2>{action}</div>{children}</section>
}

export function GridTable({ label, heads, children }: { label: string; heads: string[]; children: ReactNode }) {
  return <div className="business-scroll sourcing-table" role="region" aria-label={label} tabIndex={0}>
    <table className="business-table"><thead><tr>{heads.map(head => <th scope="col" key={head}>{head}</th>)}</tr></thead>
      <tbody>{children}</tbody></table>
  </div>
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="business-empty">{children}</p>
}

export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const keys = useRef(new Map<string, string>())
  const locked = useRef(false)
  async function execute<T>(signature: string, handler: (key: string) => Promise<T>,
                            success: (data: T) => void, message = 'Operación registrada.') {
    if (locked.current) return
    locked.current = true
    setBusy(true); setError(''); setNotice('')
    const key = keys.current.get(signature) ?? crypto.randomUUID()
    keys.current.set(signature, key)
    try {
      const value = await handler(key)
      keys.current.delete(signature)
      setNotice(message)
      success(value)
    } catch (cause) {
      setError(errorMessage(cause))
    } finally { locked.current = false; setBusy(false) }
  }
  return { busy, execute, error, notice }
}

export function Feedback({ error, notice }: { error: string; notice: string }) {
  return <>{error && <ErrorNotice message={error} />}{notice && <div role="status" className="save-notice">{notice}</div>}</>
}
