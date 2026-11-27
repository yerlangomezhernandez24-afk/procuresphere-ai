import { ChevronLeft, ClipboardList, Plus, Save, Trash2 } from 'lucide-react'
import { useCallback, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from '../api'
import { href } from '../navigation'
import { ErrorNotice } from '../ui'
import { enterpriseApi } from './client'
import { priorities, statuses } from './types'
import type { CostCenter, Department, Detail, Identity, Operation, Priority, ReqInput, Status } from './types'
import { Heading, Pagination, Resource, StatusBadge, localDate, money, requestNumber, timestamp, useResource } from './ui'

export function Requisitions({ identity, inbox = false }: { identity: Identity; inbox?: boolean }) {
  const [offset, setOffset] = useState(0)
  const [status, setStatus] = useState<Status>()
  const load = useCallback(() => enterpriseApi.requisitions(offset, inbox, status), [offset, inbox, status])
  const result = useResource(load)
  return <div className="page-stack">
    <Heading title={inbox ? 'Bandeja de aprobación' : 'Solicitudes de compra'}
      description={inbox ? 'Revisá solicitudes de tu organización antes de tomar una decisión.' : 'Consultá el estado y los importes de las solicitudes.'}>
      {!inbox && identity.permissions.includes('request.write') && <a className="button primary" href={href('request-form')}>
        <Plus size={17} /> Nueva solicitud
      </a>}
    </Heading>
    {!inbox && <label className="business-filter">Estado
      <select value={status ?? ''} onChange={event => { setStatus((event.target.value || undefined) as Status | undefined); setOffset(0) }}>
        <option value="">Todos los estados</option>
        {Object.entries(statuses).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
      </select></label>}
    <Resource resource={result}>{page => <section className="business-card">
      <div className="business-card-head"><ClipboardList size={19} /><h2>{inbox ? 'Pendientes de decisión' : 'Solicitudes'}</h2></div>
      {!page.items.length ? <p className="business-empty">No hay solicitudes para esta vista.</p>
        : <div className="business-scroll"><table className="business-table"><thead><tr>
          <th scope="col">Solicitud</th><th scope="col">Solicitante</th><th scope="col">Centro de costo</th>
          <th scope="col">Importe estimado</th><th scope="col">Estado</th>
        </tr></thead><tbody>
          {page.items.map(item => <tr key={item.id}>
            <td><a className="table-link" href={href('request', item.id)}>{requestNumber(item.number)}</a>
              <small>{item.department}</small></td><td>{item.requester}</td><td>{item.cost_center}</td>
            <td>{money(item.currency, item.total)}</td><td><StatusBadge status={item.status} /></td>
          </tr>)}
        </tbody></table></div>}
      <Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
    </section>}</Resource>
  </div>
}

type Draft = Omit<ReqInput, 'lines'> & { lines: (ReqInput['lines'][number] & { key: string })[] }
const emptyLine = () => ({ key: crypto.randomUUID(), description: '', quantity: '1', unit_cost: '' })

export function RequisitionForm({ id }: { id?: string }) {
  const load = useCallback(async () => {
    const [departments, centers, existing] = await Promise.all([
      enterpriseApi.departments(), enterpriseApi.centers(), id ? enterpriseApi.requisition(id) : undefined,
    ])
    return { departments, centers, existing }
  }, [id])
  const result = useResource(load)
  return <div className="page-stack">
    <a className="back-link" href={id ? href('request', id) : href('requisitions')}><ChevronLeft size={16} /> Volver</a>
    <Heading title={id ? 'Editar borrador' : 'Nueva solicitud'} description="Ingresá los artículos o servicios y el centro de costo." />
    <Resource resource={result}>{data => data.existing && data.existing.status !== 'DRAFT'
      ? <ErrorNotice message="La solicitud debe estar en borrador para editarla." />
      : <EditForm {...data} />}</Resource>
  </div>
}

function EditForm({ departments, centers, existing }: { departments: Department[]; centers: CostCenter[]; existing?: Detail }) {
  const [draft, setDraft] = useState<Draft>(() => ({
    department_id: existing?.department_id ?? departments[0]?.id ?? '',
    cost_center_id: existing?.cost_center_id ?? centers.find(item => item.department_id === departments[0]?.id)?.id ?? '',
    justification: existing?.justification ?? '', priority: existing?.priority ?? 'NORMAL',
    needed_on: existing?.needed_on ?? localDate(), currency: existing?.currency ?? 'USD',
    lines: existing?.lines.map(line => ({ description: line.description, quantity: line.quantity,
      unit_cost: line.unit_cost, key: crypto.randomUUID() })) ?? [emptyLine()],
  }))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  function setField<K extends keyof Draft>(field: K, value: Draft[K]) {
    setDraft(old => ({ ...old, [field]: value }))
  }
  async function save(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const data = await enterpriseApi.saveRequisition({
        ...draft, currency: draft.currency.toUpperCase(),
        lines: draft.lines.map(({ description, quantity, unit_cost }) => ({ description, quantity, unit_cost })),
      }, existing)
      location.assign(href('request', data.id))
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy(false)
    }
  }
  const matching = centers.filter(center => center.department_id === draft.department_id)
  return <form className="business-card business-form" onSubmit={save}>
    {error && <ErrorNotice message={error} />}
    <fieldset disabled={busy}>
      <div className="business-fields">
        <label>Departamento<select value={draft.department_id} required onChange={event => {
          const department = event.target.value
          setDraft(old => ({ ...old, department_id: department,
            cost_center_id: centers.find(center => center.department_id === department)?.id ?? '' }))
        }}><option value="">Elegí un departamento</option>
          {departments.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <label>Centro de costo<select required value={draft.cost_center_id}
          onChange={event => setField('cost_center_id', event.target.value)}>
          <option value="">Elegí un centro</option>
          {matching.map(item => <option key={item.id} value={item.id}>{item.code} · {item.name}</option>)}
        </select></label>
        <label>Prioridad<select value={draft.priority} onChange={event => setField('priority', event.target.value as Priority)}>
          {Object.entries(priorities).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
        </select></label>
        <label>Fecha requerida<input type="date" required value={draft.needed_on} onChange={event => setField('needed_on', event.target.value)} /></label>
        <label>Moneda<input required value={draft.currency} maxLength={3} pattern="[A-Za-z]{3}"
          onChange={event => setField('currency', event.target.value.toUpperCase())} /></label>
        <label className="wide-field">Justificación<textarea required rows={3} maxLength={2000}
          value={draft.justification} onChange={event => setField('justification', event.target.value)} /></label>
      </div>
      <div className="line-head"><h2>Artículos y servicios</h2>
        <button className="button secondary" type="button" disabled={draft.lines.length >= 50}
          onClick={() => setField('lines', [...draft.lines, emptyLine()])}><Plus size={16} /> Agregar línea</button>
      </div>
      {draft.lines.map((line, index) => <div className="business-line" key={line.key}>
        {(['description', 'quantity', 'unit_cost'] as const).map((key, column) =>
          <label key={key}>{['Descripción', 'Cantidad', 'Costo unitario'][column]} {index + 1}
            <input required value={line[key]} maxLength={key === 'description' ? 250 : 20}
              inputMode={key === 'description' ? 'text' : 'decimal'}
              pattern={key === 'description' ? undefined : '[0-9]+([.][0-9]+)?'}
              onChange={event => setField('lines', draft.lines.map(item =>
                item.key === line.key ? { ...item, [key]: event.target.value } : item))} />
          </label>)}
        <button className="button danger" type="button" title="Eliminar línea"
          aria-label={'Eliminar línea ' + (index + 1)} disabled={draft.lines.length === 1}
          onClick={() => setField('lines', draft.lines.filter(item => item.key !== line.key))}><Trash2 size={17} /></button>
      </div>)}
      <p className="field-hint">El servidor calcula el total al guardar y redondea cada línea a dos decimales.</p>
      <div className="actions"><button className="button primary"><Save size={17} /> Guardar borrador</button></div>
    </fieldset>
  </form>
}

export function RequisitionDetail({ id, identity }: { id: string; identity: Identity }) {
  const load = useCallback(() => enterpriseApi.requisition(id), [id])
  const result = useResource(load)
  const [notice, setNotice] = useState('')
  return <div className="page-stack">
    <a className="back-link" href={href(identity.permissions.includes('request.review') ? 'approvals' : 'requisitions')}>
      <ChevronLeft size={16} /> Volver a solicitudes
    </a>
    {notice && <p className="save-notice" role="status">{notice}</p>}
    <Resource resource={result}>{request => <DetailPanel request={request} identity={identity}
      onChange={(notice) => { setNotice(notice); result.refresh() }} />}</Resource>
  </div>
}

function DetailPanel({ request, identity, onChange }: { request: Detail; identity: Identity; onChange: (notice: string) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [reason, setReason] = useState('')
  const retry = useRef<{ content: string; key: string } | undefined>(undefined)
  const owns = request.requester_id === identity.id
  const canEdit = owns && identity.permissions.includes('request.write') && request.status === 'DRAFT'
  const canReview = !owns && identity.permissions.includes('request.review')
  const canCancel = (identity.permissions.includes('request.cancel') || (owns && identity.permissions.includes('request.write')))
    && ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW'].includes(request.status)

  async function execute(operation: Operation) {
    if (operation === 'cancel' && !window.confirm('¿Cancelar esta solicitud?')) return
    const data = { version: request.version, ...(operation === 'reject' ? { reason: reason.trim() } : {}) }
    const content = JSON.stringify(data)
    if (operation === 'approve' && retry.current?.content !== content) {
      retry.current = { content, key: crypto.randomUUID() }
    }
    setBusy(true)
    setError('')
    try {
      const response = await enterpriseApi.transition(request.id, operation, data,
        operation === 'approve' ? retry.current?.key : undefined)
      onChange(response.status === 'APPROVED' ? 'Solicitud aprobada y reserva presupuestaria confirmada.'
        : 'Solicitud actualizada. ' + statuses[response.status] + '.')
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy(false)
    }
  }

  return <>
    <Heading title={requestNumber(request.number)} description={'Solicitud de ' + request.requester}><StatusBadge status={request.status} /></Heading>
    {error && <ErrorNotice message={error} />}
    <section className="business-card">
      <div className="business-card-head"><h2>Detalle de solicitud</h2><span>Revisión {request.version}</span></div>
      <dl className="business-details">
        <div><dt>Departamento</dt><dd>{request.department}</dd></div>
        <div><dt>Centro de costo</dt><dd>{request.cost_center}</dd></div>
        <div><dt>Fecha requerida</dt><dd>{request.needed_on}</dd></div>
        <div><dt>Prioridad</dt><dd>{priorities[request.priority]}</dd></div>
        <div><dt>Creada el</dt><dd>{timestamp(request.created_at)}</dd></div>
        <div><dt>Total estimado</dt><dd>{money(request.currency, request.total)}</dd></div>
        <div className="wide-field"><dt>Justificación</dt><dd>{request.justification}</dd></div>
      </dl>
      <div className="business-scroll"><table className="business-table requisition-lines"><thead><tr>
        <th scope="col">Descripción</th><th scope="col">Cantidad</th><th scope="col">Costo unitario</th><th scope="col">Importe</th>
      </tr></thead><tbody>{request.lines.map(line => <tr key={line.position}>
        <td>{line.description}</td><td data-label="Cantidad">{line.quantity.replace(/(\.[0-9]*?[1-9])0+$|\.0+$/, '$1')}</td>
        <td data-label="Costo unitario">{money(request.currency, line.unit_cost)}</td>
        <td data-label="Importe">{money(request.currency, line.total)}</td>
      </tr>)}</tbody></table></div>
    </section>
    <section className="business-card">
      <div className="business-card-head"><h2>Presupuesto asociado</h2></div>
      {request.budget ? <dl className="budget-totals">
        <div><dt>Saldo actual</dt><dd>{money(request.budget.currency, request.budget.available)}</dd></div>
        <div><dt>{request.reservation?.state === 'CONVERTED' ? 'Reserva original convertida' : 'Reserva de esta solicitud'}</dt><dd>{request.reservation ? money(request.reservation.currency, request.reservation.amount) : 'Pendiente'}</dd></div>
      </dl> : <p className="business-empty">No hay presupuesto activo para el centro, la moneda y la fecha requerida.</p>}
    </section>
    {request.decisions.length > 0 && <section className="business-card">
      <div className="business-card-head"><h2>Historial de decisiones</h2></div>
      {request.decisions.map(decision => <dl className="business-details" key={decision.actor_id}>
        <div><dt>Decisión</dt><dd>{statuses[decision.decision]}</dd></div>
        <div><dt>Actor</dt><dd>{decision.actor}</dd></div>
        <div><dt>Fecha</dt><dd>{timestamp(decision.occurred_at)}</dd></div>
        {decision.reason && <div className="wide-field"><dt>Motivo</dt><dd>{decision.reason}</dd></div>}
      </dl>)}
    </section>}
    {(canEdit || canCancel || (canReview && ['SUBMITTED', 'UNDER_REVIEW'].includes(request.status))) && <section className="business-card business-form">
      <h2>Acciones</h2>
      <div className="actions">
        {canEdit && <><a className="button secondary" href={href('request-form', request.id)}>Editar borrador</a>
          <button className="button primary" disabled={busy} onClick={() => void execute('submit')}>Enviar a revisión</button></>}
        {canReview && request.status === 'SUBMITTED' && <button className="button primary" disabled={busy}
          onClick={() => void execute('review')}>Iniciar revisión</button>}
        {canReview && request.status === 'UNDER_REVIEW' && <button className="button primary" disabled={busy}
          onClick={() => void execute('approve')}>Aprobar y reservar</button>}
        {canCancel && <button className="button secondary" disabled={busy} onClick={() => void execute('cancel')}>Cancelar solicitud</button>}
      </div>
      {canReview && request.status === 'UNDER_REVIEW' && <div className="rejection-actions">
        <label>Motivo del rechazo<textarea value={reason} rows={2} maxLength={1000} disabled={busy}
          onChange={event => setReason(event.target.value)} /></label>
        <button className="button danger" disabled={busy || !reason.trim()} onClick={() => void execute('reject')}>Rechazar solicitud</button>
      </div>}
    </section>}
  </>
}

