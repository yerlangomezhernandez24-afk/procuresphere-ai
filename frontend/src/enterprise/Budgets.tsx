import { Plus, WalletCards } from 'lucide-react'
import { useCallback, useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from '../api'
import { ErrorNotice } from '../ui'
import { enterpriseApi } from './client'
import type { Budget, CostCenter, Identity } from './types'
import { Heading, Pagination, Resource, localDate, money, timestamp, useResource } from './ui'

export function Budgets({ identity }: { identity: Identity }) {
  const [offset, setOffset] = useState(0)
  const [editing, setEditing] = useState<Budget | 'new'>()
  const [detail, setDetail] = useState<Budget>()
  const [notice, setNotice] = useState('')
  const load = useCallback(() => enterpriseApi.budgets(offset), [offset])
  const resource = useResource(load)
  const canWrite = identity.permissions.includes('budget.write')
  const canInspect = canWrite || identity.permissions.includes('request.read')
  return <div className="page-stack">
    <Heading title="Control presupuestario" description="Consultá asignaciones, reservas y saldo disponible por moneda.">
      {canWrite && <button className="button primary" onClick={() => { setEditing('new'); setNotice('') }}>
        <Plus size={17} /> Nuevo presupuesto
      </button>}
    </Heading>
    {notice && <p className="save-notice" role="status">{notice}</p>}
    {editing && <BudgetEditor key={editing === 'new' ? 'new' : editing.id}
      budget={editing === 'new' ? undefined : editing} onCancel={() => setEditing(undefined)} onSaved={() => {
        setEditing(undefined); setDetail(undefined); setNotice('Presupuesto guardado.'); resource.refresh()
      }} />}
    <Resource resource={resource}>{page => <section className="business-card">
      <div className="business-card-head"><WalletCards size={19} /><h2>Presupuestos</h2></div>
      {!page.items.length ? <p className="business-empty">No hay presupuestos en esta página.</p>
        : <div className="business-scroll"><table className="business-table"><thead><tr>
          <th scope="col">Centro y período</th><th scope="col">Asignado</th><th scope="col">Reservado</th>
          <th scope="col">Comprometido</th><th scope="col">Disponible</th><th scope="col">Estado</th>
          {(canInspect || canWrite) && <th scope="col">Acciones</th>}
        </tr></thead><tbody>{page.items.map(item => <tr key={item.id}>
          <td><strong>{item.cost_center}</strong><small>{item.starts_on} — {item.ends_on}</small></td>
          <td>{money(item.currency, item.allocated)}</td><td>{money(item.currency, item.reserved)}</td>
          <td>{money(item.currency, item.committed)}</td><td><strong>{money(item.currency, item.available)}</strong></td>
          <td><span className={'badge ' + (item.active ? 'ready' : '')}>{item.active ? 'Activo' : 'Cerrado'}</span></td>
          {(canInspect || canWrite) && <td><div className="row-actions">
            {canInspect && <button className="table-link" onClick={() => setDetail(item)}>Ver reservas</button>}
            {canWrite && <button className="table-link" onClick={() => { setEditing(item); setNotice('') }}>Editar</button>}
          </div></td>}
        </tr>)}</tbody></table></div>}
      <Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
    </section>}</Resource>
    {detail && <Reservations key={detail.id} budget={detail} onClose={() => setDetail(undefined)} />}
  </div>
}

function BudgetEditor({ budget, onCancel, onSaved }: { budget?: Budget; onCancel: () => void; onSaved: () => void }) {
  const catalog = useResource(enterpriseApi.centers)
  return <Resource resource={catalog}>{centers =>
    <BudgetForm budget={budget} centers={centers} onCancel={onCancel} onSaved={onSaved} />}</Resource>
}

function BudgetForm({ budget, centers, onCancel, onSaved }: {
  budget?: Budget; centers: CostCenter[]; onCancel: () => void; onSaved: () => void
}) {
  const [allocated, setAllocated] = useState(budget?.allocated ?? '')
  const [active, setActive] = useState(budget?.active ?? true)
  const [currency, setCurrency] = useState('USD')
  const [center, setCenter] = useState(centers[0]?.id ?? '')
  const [from, setFrom] = useState(localDate())
  const [to, setTo] = useState(localDate().slice(0, 4) + '-12-31')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save(event: FormEvent) {
    event.preventDefault()
    setBusy(true); setError('')
    try {
      if (budget) await enterpriseApi.updateBudget(budget, allocated, active)
      else await enterpriseApi.createBudget({ cost_center_id: center, allocated, currency, starts_on: from, ends_on: to })
      onSaved()
    } catch (cause) {
      setError(errorMessage(cause))
    } finally { setBusy(false) }
  }
  return <form className="business-card business-form" onSubmit={save}>
    <h2>{budget ? 'Editar presupuesto · ' + budget.cost_center : 'Nuevo presupuesto'}</h2>
    {error && <ErrorNotice message={error} />}
    <fieldset disabled={busy}><div className="business-fields">
      {!budget && <>
        <label>Centro de costo<select value={center} required onChange={e => setCenter(e.target.value)}>
          <option value="">Elegí un centro</option>{centers.map(item => <option key={item.id} value={item.id}>{item.code}</option>)}
        </select></label>
        <label>Moneda<input maxLength={3} pattern="[A-Z]{3}" required value={currency}
          onChange={e => setCurrency(e.target.value.toUpperCase())} /></label>
        <label>Inicio<input required type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
        <label>Fin<input required min={from} type="date" value={to} onChange={e => setTo(e.target.value)} /></label>
      </>}
      {budget && <label>Estado<select value={active ? 'active' : 'closed'} onChange={e => setActive(e.target.value === 'active')}>
        <option value="active">Activo</option><option value="closed">Cerrado</option>
      </select></label>}
      <label>Monto asignado<input inputMode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" maxLength={20}
        required value={allocated} onChange={e => setAllocated(e.target.value)} /></label>
    </div><div className="actions"><button className="button primary">Guardar presupuesto</button>
      <button type="button" className="button secondary" onClick={onCancel}>Cancelar edición</button></div></fieldset>
  </form>
}

function Reservations({ budget, onClose }: { budget: Budget; onClose: () => void }) {
  const [offset, setOffset] = useState(0)
  const load = useCallback(() => enterpriseApi.reservations(budget.id, offset), [budget.id, offset])
  return <section className="business-card">
    <div className="business-card-head"><h2>Reservas · {budget.cost_center}</h2>
      <button className="button secondary" onClick={onClose}>Cerrar detalle</button></div>
    <ReservationRows load={load} offset={offset} onPage={setOffset} />
  </section>
}

function ReservationRows({ load, offset, onPage }: {
  load: () => ReturnType<typeof enterpriseApi.reservations>; offset: number; onPage: (page: number) => void
}) {
  return <Resource resource={useResource(load)}>{items => <>
    {!items.length ? <p className="business-empty">No hay reservas en esta página.</p>
      : <div className="business-scroll"><table className="business-table">
        <thead><tr><th scope="col">Reserva</th><th scope="col">Importe original</th><th scope="col">Estado</th><th scope="col">Fecha</th></tr></thead>
        <tbody>{items.map(item => <tr key={item.id}><td>{item.id}</td>
          <td>{money(item.currency, item.amount)}</td><td>{item.state === 'CONVERTED' ? 'Convertida' : 'Pendiente'}</td>
          <td>{timestamp(item.created_at)}</td></tr>)}</tbody>
      </table></div>}
    <Pagination offset={offset} next={items.length === 40 ? offset + 40 : null} onPage={onPage} />
  </>}</Resource>
}

