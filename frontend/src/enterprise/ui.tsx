import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { errorMessage } from '../api'
import { ErrorNotice, Loading } from '../ui'
import type { Audit, Status } from './types'
import { statuses } from './types'

export function useResource<T>(load: () => Promise<T>) {
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState<{ data?: T; error?: string }>({})
  useEffect(() => {
    let active = true
    setState({})
    void load().then(data => { if (active) setState({ data }) },
      cause => { if (active) setState({ error: errorMessage(cause) }) })
    return () => { active = false }
  }, [attempt, load])
  const refresh = useCallback(() => setAttempt(value => value + 1), [])
  return { ...state, refresh }
}

export function Resource<T>({ resource, children }: {
  resource: ReturnType<typeof useResource<T>>; children: (data: T) => ReactNode
}) {
  if (resource.error) return <ErrorNotice message={resource.error}>
    <button className="button secondary" onClick={resource.refresh}>Reintentar</button>
  </ErrorNotice>
  if (resource.data === undefined) return <Loading>Consultando datos…</Loading>
  return <>{children(resource.data)}</>
}

export function Heading({ title, description, children }: {
  title: string; description?: string; children?: ReactNode
}) {
  return <div className="section-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{children}</div>
}

export function Pagination({ offset, next, onPage }: {
  offset: number; next: number | null; onPage: (offset: number) => void
}) {
  if (!offset && next === null) return null
  return <div className="pagination">
    <button className="button secondary" disabled={!offset} onClick={() => onPage(Math.max(offset - 40, 0))}>Anterior</button>
    <button className="button secondary" disabled={next === null} onClick={() => next !== null && onPage(next)}>Siguiente</button>
  </div>
}

export function money(currency: string, decimal: string) {
  const [whole, fraction = ''] = decimal.split('.')
  return currency + ' ' + whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '.' + fraction.padEnd(2, '0')
}

const stamp = new Intl.DateTimeFormat('es-CR', { dateStyle: 'medium', timeStyle: 'short' })
export const timestamp = (value: string) => stamp.format(new Date(value))
export const requestNumber = (value: number) => 'PR-' + String(value).padStart(6, '0')
export const localDate = () => new Intl.DateTimeFormat('sv-SE', {
  year: 'numeric', month: '2-digit', day: '2-digit',
}).format(new Date())

export function StatusBadge({ status }: { status: Status }) {
  return <span className={'badge enterprise-status ' + status.toLowerCase()}>{statuses[status]}</span>
}

const actions: Record<string, string> = {
  'requisition.created': 'Solicitud creada', 'requisition.updated': 'Borrador actualizado',
  'requisition.submit': 'Solicitud enviada', 'requisition.review': 'Revisión iniciada',
  'requisition.approve': 'Solicitud aprobada', 'requisition.reject': 'Solicitud rechazada',
  'requisition.cancel': 'Solicitud cancelada', 'budget.reserved': 'Reserva registrada',
  'budget.created': 'Presupuesto creado', 'budget.updated': 'Presupuesto actualizado',
  'membership.created': 'Cuenta incorporada', 'membership.updated': 'Membresía actualizada',
  'workflow.created': 'Workflow creado', 'workflow.updated': 'Workflow actualizado',
  'supplier.created': 'Proveedor creado', 'supplier.updated': 'Proveedor actualizado',
  'supplier.submit': 'Homologación solicitada', 'supplier.qualify': 'Proveedor homologado',
  'supplier.suspend': 'Proveedor suspendido', 'supplier.block': 'Proveedor bloqueado',
  'supplier.reactivate': 'Proveedor reactivado', 'supplier.archive': 'Proveedor archivado',
  'supplier.account_created': 'Cuenta de proveedor habilitada', 'rfq.created': 'RFQ creada',
  'rfq.updated': 'RFQ editada', 'rfq.publish': 'RFQ publicada', 'rfq.close': 'Ofertas cerradas',
  'rfq.evaluate': 'Evaluación iniciada', 'rfq.cancel': 'RFQ cancelada',
  'quotation.created': 'Borrador de oferta creado', 'quotation.updated': 'Borrador de oferta editado',
  'quotation.submit': 'Oferta enviada', 'quotation.withdraw': 'Oferta retirada', 'quotation.superseded': 'Oferta reemplazada',
  'award.proposed': 'Adjudicación propuesta', 'award.confirm': 'Adjudicación confirmada', 'award.reject': 'Adjudicación rechazada',
  'order.created': 'Orden creada', 'order.updated': 'Orden editada', 'order.submit': 'Orden enviada a aprobación',
  'order.approve': 'Orden aprobada', 'order.issue': 'Orden emitida', 'order.acknowledged': 'Orden reconocida',
  'order.cancel': 'Cantidades pendientes canceladas', 'order.close': 'Orden cerrada',
  'budget.converted': 'Reserva convertida en compromiso', 'budget.compensated': 'Compromiso compensado',
  'receipt.created': 'Recepción registrada',
}

export function AuditTable({ items, compact = false }: { items: Audit[]; compact?: boolean }) {
  if (!items.length) return <p className="business-empty">Todavía no hay eventos visibles en esta organización.</p>
  return <div className="business-scroll"><table className="business-table"><thead><tr>
    <th scope="col">Acción</th><th scope="col">Actor</th><th scope="col">Fecha</th>
    {!compact && <><th scope="col">Cambio y resultado</th><th scope="col">Referencia</th></>}
  </tr></thead><tbody>{items.map(event => <tr key={event.id}>
    <td><strong>{actions[event.action] ?? event.action}</strong><small>{event.resource}</small></td>
    <td>{event.actor}{event.actor_kind === 'supplier' && <small>Proveedor</small>}</td><td><time dateTime={event.occurred_at}>{timestamp(event.occurred_at)}</time></td>
    {!compact && <><td>{event.previous_state ?? '—'} → {event.new_state ?? '—'}<small>Confirmado</small></td>
      <td><details><summary>Ver identificadores</summary><div className="audit-identifiers">
        <span>Recurso {event.resource_id}</span><span>Correlación {event.correlation_id}</span>
      </div></details></td></>}
  </tr>)}</tbody></table></div>
}

