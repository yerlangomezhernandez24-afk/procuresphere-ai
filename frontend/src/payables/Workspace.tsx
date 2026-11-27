import { useCallback, useState } from 'react'
import { CircleAlert, FileCheck2, FileInput, Files, Hourglass, WalletCards } from 'lucide-react'
import type { Identity } from '../enterprise/types'
import { Heading, money, Pagination, Resource, timestamp, useResource } from '../enterprise/ui'
import { href } from '../navigation'
import { Empty, Feedback, GridTable, Section, useAction } from '../sourcing/ui'
import { ap } from './api'
import type { Case, Policy } from './api'
import { UploadForm } from './Documents'
import { ApBadge, apName, Events } from './ui'

const indicators = [
  ['received', 'Facturas registradas', Files, 'invoices'],
  ['pending', 'Pendientes', Hourglass, 'invoices'],
  ['matched', 'Conciliadas', FileCheck2, 'invoices'],
  ['blocked', 'Con discrepancias', CircleAlert, 'invoice-exceptions'],
  ['simulated', 'Aprobadas para simulación', WalletCards, 'invoices'],
  ['exceptions', 'Excepciones abiertas', FileInput, 'invoice-exceptions'],
] as const
const stateFilters = ['OPEN', 'ASSIGNED', 'UNDER_REVIEW', 'WAITING_FOR_INFORMATION', 'RESOLVED']
const operations = {
  assign: 'Asignar', review: 'Iniciar revisión', request_information: 'Solicitar información',
  comment: 'Comentar', resolve: 'Resolver excepción', reopen: 'Reabrir',
}

export function ApHome({ identity }: { identity: Identity }) {
  const board = useResource(ap.dashboard)
  return <div className="page-stack">
    <Heading title="Cuentas por pagar" description="Estado de facturas, conciliaciones y revisión financiera.">
      <a className="button primary" href={href('invoices')}>Abrir bandeja</a>
    </Heading>
    <Resource resource={board}>{data => <>
      <section aria-label="Indicadores financieros" className="feature-grid ap-metrics">
        {indicators.map(([key, label, Icon, route]) => <a className="feature-card metric" key={key} href={href(route)}>
          <span className="feature-icon"><Icon size={20} /></span><h2>{label}</h2><strong>{data[key]}</strong>
        </a>)}
      </section>
      <div className="ap-review-grid">
        <Section title="Importes por moneda">
          {data.by_currency.length ? <GridTable label="Importes por moneda" heads={['Moneda', 'Facturas', 'Importe']}>
            {data.by_currency.map(row => <tr key={row.currency}><td>{row.currency}</td><td>{row.count}</td><td>{money(row.currency, row.total)}</td></tr>)}
          </GridTable> : <Empty>Los importes aparecen al registrar facturas.</Empty>}
        </Section>
        <Section title="Antigüedad de pendientes">
          {data.aging.length ? <GridTable label="Antigüedad de pendientes" heads={['Vencimiento', 'Moneda', 'Facturas', 'Importe']}>
            {data.aging.map(row => <tr key={row.currency + row.age}><td>{apName(row.age)}</td><td>{row.currency}</td>
              <td>{row.count}</td><td>{money(row.currency, row.total)}</td></tr>)}
          </GridTable> : <Empty>No hay facturas pendientes de decisión.</Empty>}
        </Section>
      </div>
    </>}</Resource>
    <PolicyPanel editable={identity.permissions.includes('ap.policy')} />
  </div>
}

function PolicyPanel({ editable }: { editable: boolean }) {
  const record = useResource(ap.policy)
  return <Resource resource={record}>{policy => <Section title="Política de tolerancias">
    <dl className="budget-totals ap-meta">
      <div><dt>Versión</dt><dd>v{policy.version}</dd></div><div><dt>Límite monetario por línea</dt><dd>{policy.absolute}</dd></div>
      <div><dt>Límite porcentual</dt><dd>{policy.percentage}%</dd></div><div><dt>Variación de precio unitario</dt><dd>{policy.unit_price}</dd></div>
      <div><dt>Redondeo</dt><dd>{policy.rounding}</dd></div>
    </dl>
    {editable && <PolicyEditor key={policy.version} policy={policy} refresh={record.refresh} />}
  </Section>}</Resource>
}

function PolicyEditor({ policy, refresh }: { policy: Policy; refresh: () => void }) {
  const [open, setOpen] = useState(false)
  const [data, setData] = useState({ absolute: policy.absolute, percentage: policy.percentage, unit_price: policy.unit_price,
    rounding: policy.rounding, reason: '' })
  const action = useAction()
  return <div className="ap-padded"><button className="button secondary" onClick={() => setOpen(!open)}>{open ? 'Cerrar edición' : 'Versionar política'}</button>
    {open && <form className="sourcing-form" onSubmit={event => {
      event.preventDefault()
      void action.execute(JSON.stringify(data), key => ap.savePolicy(data, key), refresh)
    }}>
      <Feedback {...action} />
      <div className="field-grid">
        {([['absolute', 'Tope monetario', '1000'], ['percentage', 'Porcentaje', '100'], ['unit_price', 'Precio unitario', '1000'],
          ['rounding', 'Redondeo tolerado', '0.05']] as const).map(([field, label, max]) =>
          <label className="business-field" key={field}>{label}<input type="number" min="0" max={max} step="0.01" required value={data[field]}
            onChange={event => setData({ ...data, [field]: event.target.value })} /></label>)}
      </div>
      <label className="business-field">Motivo de política<textarea value={data.reason} required maxLength={1000}
        onChange={event => setData({ ...data, reason: event.target.value })} /></label>
      <div className="button-row"><button className="button primary" disabled={action.busy}>Crear versión de política</button></div>
    </form>}
  </div>
}

export function Exceptions({ identity }: { identity: Identity }) {
  const [offset, setOffset] = useState(0)
  const [state, setState] = useState('')
  const [owner, setOwner] = useState('')
  const canManage = identity.permissions.includes('ap.exception')
  const owners = useResource(useCallback(() => canManage ? ap.caseOwners() : Promise.resolve([]), [canManage]))
  const list = useResource(useCallback(() => ap.exceptions(offset, { ...(state ? { state } : {}), ...(owner ? { owner_id: owner } : {}) }),
    [offset, state, owner]))
  return <div className="page-stack">
    <Heading title="Centro de excepciones" description="Asignación, revisión y resolución trazables de discrepancias." />
    <div className="ap-filters">
      <label className="business-field">Estado de excepción<select value={state} onChange={event => { setState(event.target.value); setOffset(0) }}>
        <option value="">Todos</option>{stateFilters.map(item => <option value={item} key={item}>{apName(item)}</option>)}
      </select></label>
      {canManage && <Resource resource={owners}>{result => <label className="business-field">Responsable asignado<select value={owner}
        onChange={event => { setOwner(event.target.value); setOffset(0) }}><option value="">Todos</option>
        {result.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
      </select></label>}</Resource>}
    </div>
    <Resource resource={list}>{page => <Section title="Excepciones registradas">
      {page.items.length ? <GridTable label="Excepciones registradas" heads={['Discrepancia', 'Factura', 'Prioridad', 'Responsable', 'Estado', 'Actualizada']}>
        {page.items.map(item => <tr key={item.id}><td><a href={href('invoice-exception', item.id)}>{apName(item.code)}</a></td>
          <td><a href={href('invoice', item.invoice_id)}>{item.invoice_number}</a></td><td>{apName(item.severity)}</td>
          <td>{item.owner ?? 'Sin asignar'}</td><td><ApBadge state={item.state} /></td><td>{timestamp(item.updated_at)}</td></tr>)}
      </GridTable> : <Empty>No hay excepciones con los filtros seleccionados.</Empty>}
      <Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
    </Section>}</Resource>
  </div>
}

export function SingleException({ id, identity }: { id: string; identity: Identity }) {
  const result = useResource(useCallback(async () => {
    const item = await ap.exception(id)
    const invoice = await ap.invoice(item.invoice_id)
    return { item, invoice }
  }, [id]))
  return <div className="page-stack"><a className="back-link" href={href('invoice-exceptions')}>← Centro de excepciones</a>
    <Resource resource={result}>{({ item, invoice }) => <>
      <Heading title={apName(item.code)} description={item.invoice_number}><ApBadge state={item.state} /></Heading>
      <CasePanel item={item} identity={identity} supplier={invoice.invoice.supplier_id} refresh={result.refresh} />
    </>}</Resource>
  </div>
}

export function CasePanel({ item, identity, supplier, refresh }: { item: Case; identity: Identity; supplier: string; refresh: () => void }) {
  const [operation, setOperation] = useState<keyof typeof operations>('comment')
  const [reason, setReason] = useState('')
  const [owner, setOwner] = useState(item.owner_id ?? identity.id)
  const [attachment, setAttachment] = useState('')
  const [upload, setUpload] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const action = useAction()
  const writable = identity.permissions.includes('ap.exception')
  const owners = useResource(useCallback(() => writable ? ap.caseOwners() : Promise.resolve([]), [writable]))
  const timeline = useResource(useCallback(() => ap.caseActivity(item.id), [item.id, item.version]))
  const available: (keyof typeof operations)[] = ['comment']
  if (item.state === 'RESOLVED') available.push('reopen')
  else {
    available.push('assign', 'resolve')
    if (['ASSIGNED', 'WAITING_FOR_INFORMATION'].includes(item.state)) available.push('review')
    if (['ASSIGNED', 'UNDER_REVIEW'].includes(item.state)) available.push('request_information')
  }
  return <Section title={apName(item.code)} action={<ApBadge state={item.state} />}>
    <dl className="budget-totals ap-meta"><div><dt>Factura</dt><dd><a href={href('invoice', item.invoice_id)}>{item.invoice_number}</a></dd></div>
      <div><dt>Responsable</dt><dd>{item.owner ?? 'Sin asignar'}</dd></div>
      <div><dt>Prioridad</dt><dd>{apName(item.severity)}</dd></div>
      <div><dt>Observado</dt><dd>{String(item.evidence.actual ?? item.evidence.signal ?? '—')}</dd></div>
      <div><dt>Esperado</dt><dd>{String(item.evidence.expected ?? '—')}</dd></div>
      {typeof item.evidence.invoice_number === 'string' && <div><dt>Coincidencia</dt><dd>{item.evidence.invoice_number}</dd></div>}
    </dl>
    {writable && <div className="ap-padded">
      <button className="button secondary" onClick={() => setUpload(!upload)}>{upload ? 'Cerrar evidencias' : 'Adjuntar evidencia'}</button>
      {upload && <UploadForm fixed={{ supplier_id: supplier, kind: 'EXCEPTION', related_id: item.id }} onUploaded={id => {
        setAttachment(id); setUpload(false)
      }} />}
      <form className="sourcing-form" onSubmit={event => {
        event.preventDefault()
        const body = { action: operation, reason, owner_id: operation === 'assign' ? owner : null,
          evidence_id: attachment || null, duplicate_confirmed: operation === 'resolve' && confirmed }
        void action.execute(JSON.stringify(body) + item.version, key => ap.caseAction(item, body, key), refresh)
      }}>
        <Feedback {...action} />
        <div className="field-grid">
          <label className="business-field">Acción de excepción<select value={operation} onChange={event => setOperation(event.target.value as keyof typeof operations)}>
            {available.map(op => <option key={op} value={op}>{operations[op]}</option>)}
          </select></label>
          {operation === 'assign' && <Resource resource={owners}>{result => <label className="business-field">Responsable<select required value={owner}
            onChange={event => setOwner(event.target.value)}><option value="">Seleccioná</option>
            {result.map(person => <option key={person.id} value={person.id}>{person.name}</option>)}
          </select></label>}</Resource>}
        </div>
        <label className="business-field">Motivo de la excepción<textarea required maxLength={1000} value={reason} onChange={event => setReason(event.target.value)} /></label>
        {operation === 'resolve' && item.code === 'POSSIBLE_DUPLICATE' && <label><input type="checkbox" checked={confirmed}
          onChange={event => setConfirmed(event.target.checked)} /> Confirmar duplicado</label>}
        {attachment && <p>El documento se incluirá en el evento.</p>}
        <div className="button-row"><button className="button primary" disabled={action.busy}>Registrar acción</button></div>
      </form>
    </div>}
    <div className="ap-padded"><h3>Historial de la excepción</h3></div>
    <Resource resource={timeline}>{events => <Events items={events} />}</Resource>
  </Section>
}
