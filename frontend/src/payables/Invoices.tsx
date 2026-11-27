import { useCallback, useState } from 'react'
import { ClipboardList, Plus } from 'lucide-react'
import type { Identity } from '../enterprise/types'
import { Heading, localDate, money, Pagination, Resource, timestamp, useResource } from '../enterprise/ui'
import { href } from '../navigation'
import { api2 } from '../sourcing/api'
import { Empty, Feedback, GridTable, Section, orderNumber, quantity, titleOf, useAction } from '../sourcing/ui'
import { ap } from './api'
import type { Detail, Doc, Extraction, InvoiceInput, Line, Match } from './api'
import { DocumentStudio } from './Documents'
import { ApBadge, apName, Events } from './ui'
import { CasePanel } from './Workspace'

const states = ['DRAFT', 'VALIDATED', 'EXCEPTION_REQUIRED', 'REVIEW_PENDING', 'SIMULATED_READY', 'RETURNED_FOR_CORRECTION', 'REJECTED']
const units = ['EACH', 'SERVICE', 'KG', 'HOUR']
const readyOrders = ['ISSUED', 'ACKNOWLEDGED', 'PARTIALLY_RECEIVED', 'FULLY_RECEIVED', 'CLOSED']
export const simulation = 'Simulated Payment Readiness — No Payment Executed'

export function InvoiceInbox({ identity, financial = false }: { identity: Identity; financial?: boolean }) {
  const [offset, setOffset] = useState(0)
  const [status, setStatus] = useState(financial ? 'REVIEW_PENDING' : '')
  const [q, setQ] = useState('')
  const [applied, setApplied] = useState('')
  const list = useResource(useCallback(() => ap.invoices(offset, { q: applied, ...(status ? { status } : {}) }), [offset, applied, status]))
  return <div className="page-stack">
    <Heading title={financial ? 'Revisión financiera' : 'Bandeja de facturas'}
      description={financial ? 'Decisiones independientes sobre expedientes conciliados.' : 'Buscá facturas por número, proveedor u orden.'}>
      {!financial && identity.permissions.includes('ap.write') && <a className="button primary" href={href('invoice-new')}>
        <Plus size={17} /> Registrar factura
      </a>}
    </Heading>
    <form className="ap-filters" onSubmit={event => { event.preventDefault(); setApplied(q); setOffset(0) }}>
      <label className="business-field">Buscar factura<input value={q} onChange={event => setQ(event.target.value)} maxLength={100} /></label>
      {!financial && <label className="business-field">Estado de factura<select value={status} onChange={event => {
        setStatus(event.target.value); setOffset(0)
      }}><option value="">Todos</option>{states.map(item => <option key={item} value={item}>{apName(item)}</option>)}</select></label>}
      <button className="button secondary">Buscar</button>
    </form>
    <Resource resource={list}>{page => <Section title={financial ? 'Decisiones pendientes' : 'Facturas registradas'}>
      {page.items.length ? <GridTable label="Facturas registradas" heads={['Factura', 'Proveedor', 'Orden', 'Vencimiento', 'Importe', 'Estado']}>
        {page.items.map(item => <tr key={item.id}><td><a href={href(financial ? 'invoice-finance' : 'invoice', item.id)}>{item.invoice_number}</a></td>
          <td>{item.supplier}</td><td>{orderNumber(item.order_number)}</td><td>{item.due_on}</td>
          <td>{money(item.currency, item.total)}</td><td><ApBadge state={item.status} /></td></tr>)}
      </GridTable> : <Empty>No hay facturas con los filtros seleccionados.</Empty>}
      <Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
    </Section>}</Resource>
  </div>
}

const blankLine = (): Line => ({ item_code: '', description: '', unit: 'EACH', quantity: '', unit_cost: '',
  discount_rate: '0', tax_rate: '0', extra: '0', order_position: null })
const simple = (value: unknown, fallback = '') => ['string', 'number'].includes(typeof value) ? String(value) : fallback

function initialInput(doc?: Doc, extraction?: Extraction | null, detail?: Detail): InvoiceInput {
  const invoice = detail?.invoice
  const detected = extraction?.result.payload ?? {}
  const found = Array.isArray(detected.lines) ? detected.lines : []
  return {
    order_id: invoice?.order_id ?? doc?.related_id ?? '',
    invoice_number: invoice?.invoice_number ?? simple(detected.invoice_number),
    fiscal_key: invoice?.fiscal_key ?? (simple(detected.fiscal_key) || null),
    currency: invoice?.currency ?? simple(detected.currency, 'USD'),
    issued_on: invoice?.issued_on ?? simple(detected.issued_on, localDate()),
    due_on: invoice?.due_on ?? simple(detected.due_on, localDate()),
    terms: invoice?.terms ?? simple(detected.terms),
    document_id: invoice?.document_id ?? doc?.id ?? null,
    reported_total: invoice?.reported_total ?? simple(detected.reported_total),
    lines: detail?.lines.map(({ item_code, description, unit, quantity, unit_cost, discount_rate, tax_rate, extra, order_position }) =>
      ({ item_code, description, unit, quantity, unit_cost, discount_rate, tax_rate, extra, order_position })) ?? (found.length
      ? found.map(item => ({
        item_code: simple(item?.item_code), description: simple(item?.description), unit: units.includes(item?.unit) ? item.unit : 'EACH',
        quantity: simple(item?.quantity), unit_cost: simple(item?.unit_cost), discount_rate: simple(item?.discount_rate, '0'),
        tax_rate: simple(item?.tax_rate, '0'), extra: simple(item?.extra, '0'),
        order_position: /^\d+$/.test(simple(item?.order_position)) ? Number(item.order_position) : null,
      })) : [blankLine()]),
  }
}

export function NewInvoice({ id }: { id?: string }) {
  const source = useResource(useCallback(async () => id ? Promise.all([ap.document(id), ap.extraction(id)]) : null, [id]))
  return <div className="page-stack">
    <a className="back-link" href={href('invoices')}>← Bandeja de facturas</a>
    <Heading title="Registrar factura" description="Revisá la fuente y asociá cada línea a la posición de la orden." />
    <Resource resource={source}>{current => <InvoiceEditor doc={current?.[0]} extraction={current?.[1]} />}</Resource>
  </div>
}

export function InvoiceEditor({ doc, extraction, detail, onSaved }: {
  doc?: Doc; extraction?: Extraction | null; detail?: Detail; onSaved?: () => void
}) {
  const [input, setInput] = useState(() => initialInput(doc, extraction, detail))
  const [reason, setReason] = useState('')
  const [offset, setOffset] = useState(0)
  const [docOffset, setDocOffset] = useState(0)
  const orders = useResource(useCallback(() => api2.orders(offset), [offset]))
  const order = useResource(useCallback(() => input.order_id ? api2.order(input.order_id) : Promise.resolve(null), [input.order_id]))
  const docs = useResource(useCallback(() => ap.documents(docOffset, { kind: 'INVOICE' }), [docOffset]))
  const action = useAction()
  const original = detail?.invoice
  const selectedDocument = doc ?? detail?.document
  function change<K extends keyof InvoiceInput>(key: K, value: InvoiceInput[K]) {
    setInput(current => ({ ...current, [key]: value }))
  }
  function changeLine<K extends keyof Line>(index: number, field: K, value: Line[K]) {
    setInput(current => ({ ...current, lines: current.lines.map((line, i) => i === index ? { ...line, [field]: value } : line) }))
  }
  return <Section title={original ? 'Nueva revisión de factura' : 'Datos de factura'}>
    <form className="sourcing-form" onSubmit={event => {
      event.preventDefault()
      void action.execute(JSON.stringify([input, original?.version, reason]), key => ap.save(input, key, original, reason), saved => {
        if (onSaved) onSaved()
        else location.assign(href('invoice', saved.id))
      })
    }}>
      <Feedback {...action} />
      <div className="field-grid">
        <Resource resource={orders}>{page => <div>
          <label className="business-field">Orden asociada<select value={input.order_id} disabled={Boolean(original || doc?.related_id)} required
            onChange={event => setInput(current => ({ ...current, order_id: event.target.value,
              lines: current.lines.map(line => ({ ...line, order_position: null })) }))}>
            <option value="">Elegí una orden emitida</option>
            {input.order_id && !page.items.some(row => row.id === input.order_id) && <option value={input.order_id}>
              {order.data ? orderNumber(order.data.order.number) : input.order_id}
            </option>}
            {page.items.filter(candidate => readyOrders.includes(candidate.state) && (!doc || doc.supplier_id === candidate.supplier_id))
              .map(row => <option key={row.id} value={row.id}>{orderNumber(row.number)} · {row.supplier}</option>)}
          </select></label>
          <Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
        </div>}</Resource>
        <label className="business-field">Número de factura<input required maxLength={150} value={input.invoice_number}
          readOnly={Boolean(original)} onChange={event => change('invoice_number', event.target.value)} /></label>
        <label className="business-field">Clave comercial<input maxLength={150} value={input.fiscal_key ?? ''}
          readOnly={Boolean(original)} onChange={event => change('fiscal_key', event.target.value || null)} /></label>
        <label className="business-field">Fecha de emisión<input required type="date" value={input.issued_on} onChange={event => change('issued_on', event.target.value)} /></label>
        <label className="business-field">Vencimiento<input required type="date" value={input.due_on} min={input.issued_on}
          onChange={event => change('due_on', event.target.value)} /></label>
        <label className="business-field">Moneda<input required pattern="[A-Z]{3}" maxLength={3} value={input.currency}
          onChange={event => change('currency', event.target.value.toUpperCase())} /></label>
        <label className="business-field">Total declarado<input required type="number" min="0.01" step="0.01" value={input.reported_total}
          onChange={event => change('reported_total', event.target.value)} /></label>
        <label className="business-field">Condiciones de pago<input value={input.terms} maxLength={2000} onChange={event => change('terms', event.target.value)} /></label>
        {!doc && <Resource resource={docs}>{page => <div>
          <label className="business-field">Documento original<select value={input.document_id ?? ''} onChange={event => change('document_id', event.target.value || null)}>
            <option value="">Adjuntar después</option>
            {selectedDocument && !page.items.some(item => item.id === selectedDocument.id) &&
              <option value={selectedDocument.id}>{selectedDocument.original_name}</option>}
            {page.items.filter(item => !order.data || item.supplier_id === order.data.order.supplier_id).map(item =>
              <option value={item.id} key={item.id}>{item.original_name}</option>)}
          </select></label>
          <Pagination offset={docOffset} next={page.next_offset} onPage={setDocOffset} />
        </div>}</Resource>}
      </div>
      {doc && <p className="sourcing-note">Fuente <a href={href('document', doc.id)}>{doc.original_name}</a></p>}
      <Resource resource={order}>{data => data && <p className="sourcing-note">Orden {orderNumber(data.order.number)} · {data.order.supplier} · {data.receipts.length} recepción(es)</p>}</Resource>
      {input.lines.map((line, index) => <fieldset key={index}><legend>Línea {index + 1}</legend><div className="field-grid">
        {([['item_code', 'Código de producto'], ['description', 'Descripción']] as const).map(([field, title]) =>
          <label className="business-field" key={field}>{title} {index + 1}<input required maxLength={150} value={line[field]}
            onChange={event => changeLine(index, field, event.target.value)} /></label>)}
        <label className="business-field">Unidad {index + 1}<select value={line.unit} onChange={event => changeLine(index, 'unit', event.target.value)}>
          {units.map(unit => <option key={unit} value={unit}>{titleOf(unit)}</option>)}
        </select></label>
        {([['quantity', 'Cantidad', '0.001'], ['unit_cost', 'Precio unitario', '0.01'], ['discount_rate', 'Descuento %', '0.01'],
          ['tax_rate', 'Impuesto %', '0.01'], ['extra', 'Cargo adicional', '0.01']] as const).map(([field, title, step]) =>
          <label className="business-field" key={field}>{title} {index + 1}<input required type="number" inputMode="decimal" step={step}
            min={field === 'quantity' || field === 'unit_cost' ? step : '0'} max={field.endsWith('_rate') ? '100' : undefined}
            value={line[field]} onChange={event => changeLine(index, field, event.target.value)} /></label>)}
        <label className="business-field">Línea de orden {index + 1}<select value={line.order_position ?? ''}
          onChange={event => changeLine(index, 'order_position', event.target.value ? Number(event.target.value) : null)}>
          <option value="">Sin asociación</option>
          {order.data?.lines.map(item => <option key={item.position} value={item.position}>{item.position} · {item.description}</option>)}
        </select></label>
      </div>
        {input.lines.length > 1 && <button type="button" className="button secondary" onClick={() => change('lines', input.lines.filter((_, i) => i !== index))}>
          Quitar línea {index + 1}
        </button>}
      </fieldset>)}
      {original && <label className="business-field">Motivo de corrección<textarea value={reason} required maxLength={1000}
        onChange={event => setReason(event.target.value)} /></label>}
      <div className="button-row">
        <button type="button" className="button secondary" disabled={input.lines.length >= 50}
          onClick={() => change('lines', [...input.lines, blankLine()])}>Agregar línea</button>
        <button className="button primary" disabled={action.busy || !input.order_id}>Guardar {original ? 'revisión' : 'factura'}</button>
      </div>
    </form>
  </Section>
}

const tabs = [
  ['summary', 'Resumen'], ['lines', 'Líneas'], ['source', 'Documento'], ['match', 'Conciliación'],
  ['exceptions', 'Excepciones'], ['finance', 'Revisión financiera'], ['activity', 'Actividad'],
] as const
type Tab = typeof tabs[number][0]

export function InvoicePage({ id, identity, financial = false }: { id: string; identity: Identity; financial?: boolean }) {
  const record = useResource(useCallback(() => ap.invoice(id), [id]))
  const [tab, setTab] = useState<Tab>(financial ? 'finance' : 'summary')
  const [editing, setEditing] = useState(false)
  return <Resource resource={record}>{data => <div className="page-stack">
    <a className="back-link" href={href(financial ? 'finance' : 'invoices')}>← {financial ? 'Revisión financiera' : 'Bandeja de facturas'}</a>
    <Heading title={data.invoice.invoice_number} description={data.invoice.supplier + ' · ' + orderNumber(data.invoice.order_number)}>
      <ApBadge state={data.invoice.status} />
    </Heading>
    {data.invoice.status === 'SIMULATED_READY' && <div className="save-notice ap-simulation" role="status">{simulation}</div>}
    {data.stale && <div className="ap-warning" role="alert">La conciliación está obsoleta. Repetí la comparación antes de decidir.</div>}
    <nav aria-label="Secciones de factura" className="ap-tabs">{tabs.map(([key, label]) =>
      <button type="button" className="button secondary" aria-pressed={tab === key} key={key} onClick={() => setTab(key)}>{label}</button>)}
    </nav>
    {tab === 'summary' && <InvoiceSummary data={data} identity={identity} refresh={record.refresh} editing={editing} toggle={() => setEditing(!editing)} />}
    {tab === 'lines' && <InvoiceLines data={data} />}
    {tab === 'source' && (data.document
      ? <DocumentStudio doc={data.document} identity={identity} refresh={record.refresh} embedded />
      : <Section title="Documento de origen"><Empty>La factura está pendiente de documento.</Empty></Section>)}
    {tab === 'match' && <Matching data={data} identity={identity} refresh={record.refresh} />}
    {tab === 'exceptions' && (data.exceptions.length ? data.exceptions.map(item =>
      <CasePanel item={item} identity={identity} supplier={data.invoice.supplier_id} refresh={record.refresh} key={item.id} />) :
      <Section title="Excepciones"><Empty>El expediente todavía no tiene discrepancias registradas.</Empty></Section>)}
    {tab === 'finance' && <Financial data={data} identity={identity} refresh={record.refresh} />}
    {tab === 'activity' && <Trace id={data.invoice.id} />}
  </div>}</Resource>
}

function InvoiceSummary({ data, identity, refresh, editing, toggle }: {
  data: Detail; identity: Identity; refresh: () => void; editing: boolean; toggle: () => void
}) {
  const { invoice } = data
  const [reason, setReason] = useState('')
  const action = useAction()
  const writable = identity.permissions.includes('ap.write') && !['SIMULATED_READY', 'REJECTED'].includes(invoice.status)
  return <>
    <Section title="Resumen de factura">
      <dl className="budget-totals ap-meta">
        <div><dt>Orden</dt><dd><a href={href('order', invoice.order_id)}>{orderNumber(invoice.order_number)}</a></dd></div>
        <div><dt>Fecha de emisión</dt><dd>{invoice.issued_on}</dd></div><div><dt>Vencimiento</dt><dd>{invoice.due_on}</dd></div>
        {([['Subtotal', invoice.subtotal], ['Descuento', invoice.discount], ['Impuestos', invoice.tax],
          ['Total calculado', invoice.total], ['Total declarado', invoice.reported_total]] as const).map(([label, value]) =>
          <div key={label}><dt>{label}</dt><dd>{money(invoice.currency, value)}</dd></div>)}
        <div><dt>Revisión de contenido</dt><dd>{invoice.content_version}</dd></div>
        {invoice.terms && <div><dt>Condiciones de pago</dt><dd>{invoice.terms}</dd></div>}
      </dl>
      {writable && <div className="button-row ap-padded"><button className="button secondary" onClick={toggle}>
        {editing ? 'Cerrar corrección' : 'Corregir factura'}
      </button></div>}
    </Section>
    {editing && writable && <InvoiceEditor detail={data} onSaved={() => { toggle(); refresh() }} />}
    {writable && invoice.status === 'DRAFT' && <Section title="Validación documental">
      <form className="sourcing-form" onSubmit={event => { event.preventDefault(); void action.execute('validate:' + invoice.version + ':' + reason,
        key => ap.command(invoice, 'validate', { reason }, key), refresh) }}>
        <Feedback {...action} />
        <label className="business-field">Constancia de revisión<textarea required maxLength={1000} value={reason} onChange={event => setReason(event.target.value)} /></label>
        <div className="button-row"><button className="button primary" disabled={action.busy}>Validar factura</button></div>
      </form>
    </Section>}
  </>
}

function InvoiceLines({ data }: { data: Detail }) {
  const { lines, invoice } = data
  return <Section title="Líneas de factura"><GridTable label="Líneas de factura" heads={['Producto', 'Posición OC', 'Cantidad', 'Precio', 'Descuento', 'Impuesto', 'Cargo', 'Total']}>
    {lines.map(line => <tr key={line.position}><td>{line.item_code}<small>{line.description}</small></td><td>{line.order_position ?? 'Sin asociar'}</td>
      <td>{quantity(line.quantity)} {titleOf(line.unit)}</td><td>{money(invoice.currency, line.unit_cost)}</td>
      <td>{money(invoice.currency, line.discount)}</td><td>{money(invoice.currency, line.tax)}</td>
      <td>{money(invoice.currency, line.extra)}</td><td>{money(invoice.currency, line.total)}</td></tr>)}
  </GridTable></Section>
}

function Matching({ data, identity, refresh }: { data: Detail; identity: Identity; refresh: () => void }) {
  const { invoice } = data
  const action = useAction()
  const [offset, setOffset] = useState(0)
  const history = useResource(useCallback(() => ap.matches(invoice.id, offset), [invoice.id, invoice.version, offset]))
  const [selected, setSelected] = useState<Match>()
  const current = selected ?? data.current_match
  const editable = identity.permissions.includes('ap.match') && ['VALIDATED', 'EXCEPTION_REQUIRED', 'REVIEW_PENDING'].includes(invoice.status)
  return <>
    <Section title="Conciliación de tres documentos" action={editable && <button className="button primary" disabled={action.busy}
      onClick={() => void action.execute('match:' + invoice.version, key => ap.command(invoice, 'match', {}, key), refresh)}>
      <ClipboardList size={16} /> Ejecutar conciliación
    </button>}>
      <Feedback {...action} />
      {current ? <MatchPanel item={current} currency={invoice.currency} /> : <Empty>Todavía no se ha ejecutado una conciliación.</Empty>}
    </Section>
    <Resource resource={history}>{page => <Section title="Historial de conciliaciones">
      {page.items.length ? <GridTable label="Historial de conciliaciones" heads={['Resultado', 'Política', 'Fecha', 'Evidencia']}>
        {page.items.map(item => <tr key={item.id}><td><ApBadge state={item.status} /></td><td>v{item.policy_version}</td>
          <td>{timestamp(item.created_at)}</td><td><button className="button secondary" onClick={() => setSelected(item)}>Ver ejecución</button></td></tr>)}
      </GridTable> : <Empty>No hay ejecuciones históricas.</Empty>}
      {selected && <button className="button secondary ap-margin" onClick={() => setSelected(undefined)}>Ver resultado vigente</button>}
      <Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
    </Section>}</Resource>
  </>
}

function MatchPanel({ item, currency }: { item: Match; currency: string }) {
  const policy = item.result.policy
  return <>
    <div className="ap-match-banner"><ApBadge state={item.status} /><span>Política v{policy.version} · {policy.percentage}% · {money(currency, policy.absolute)} · precio unitario {policy.unit_price}</span></div>
    <GridTable label="Comparativa de tres documentos" heads={['Posición OC', 'Ordenado', 'Recibido', 'Facturado antes', 'Disponible', 'Factura actual', 'Total esperado', 'Total facturado', 'Recepciones']}>
      {item.result.lines.map(row => <tr key={row.position}>
        <td>{row.order_position ?? 'Sin asociar'}<small>{titleOf(row.unit)}</small></td>
        <td>{quantity(row.ordered)}</td><td>{quantity(row.received)}</td><td>{quantity(row.previously_invoiced)}</td>
        <td>{quantity(row.available)}</td><td>{quantity(row.invoiced)}</td>
        <td>{row.expected_total ? money(currency, row.expected_total) : '—'}</td><td>{money(currency, row.invoice_total)}</td>
        <td>{row.receipt_ids.length ? <details><summary>{row.receipt_ids.length} vinculada(s)</summary>{row.receipt_ids.map(id => <p className="ap-code" key={id}>{id}</p>)}</details> : '—'}</td>
      </tr>)}
    </GridTable>
    {[...item.result.issues, ...item.result.tolerated].length > 0 && <GridTable label="Diferencias" heads={['Regla', 'Línea', 'Observado', 'Esperado']}>
      {[...item.result.issues, ...item.result.tolerated].map((entry, index) => <tr key={entry.code + index}>
        <td><strong>{apName(entry.code)}</strong></td><td>{entry.position || 'General'}</td><td>{entry.actual ?? '—'}</td><td>{entry.expected ?? '—'}</td></tr>)}
    </GridTable>}
  </>
}

function Financial({ data, identity, refresh }: { data: Detail; identity: Identity; refresh: () => void }) {
  const { invoice } = data
  const [reason, setReason] = useState('')
  const [decision, setDecision] = useState('APPROVED_FOR_SIMULATION')
  const action = useAction()
  const allowed = invoice.status === 'REVIEW_PENDING' && !data.stale && identity.permissions.includes('ap.decide')
  return <Section title="Revisión financiera">
    <dl className="budget-totals ap-meta"><div><dt>Importe</dt><dd>{money(invoice.currency, invoice.total)}</dd></div>
      <div><dt>Orden</dt><dd><a href={href('order', invoice.order_id)}>{orderNumber(invoice.order_number)}</a></dd></div>
      <div><dt>Documento</dt><dd>{data.document ? <a href={href('document', data.document.id)}>{data.document.original_name}</a> : 'Pendiente'}</dd></div>
      <div><dt>Excepciones abiertas</dt><dd>{data.exceptions.filter(item => item.state !== 'RESOLVED').length}</dd></div></dl>
    {data.current_match && <MatchPanel item={data.current_match} currency={invoice.currency} />}
    {allowed && <form className="sourcing-form" onSubmit={event => {
      event.preventDefault()
      if (!window.confirm('¿Confirmás la decisión financiera simulada?')) return
      void action.execute(JSON.stringify([invoice.version, decision, reason]), key => ap.command(invoice, 'financial-decision', { decision, reason }, key), refresh)
    }}>
      <Feedback {...action} /><label className="business-field">Decisión financiera<select value={decision} onChange={event => setDecision(event.target.value)}>
        {['APPROVED_FOR_SIMULATION', 'REJECTED', 'RETURNED_FOR_CORRECTION'].map(item => <option key={item} value={item}>{apName(item)}</option>)}
      </select></label>
      <label className="business-field">Justificación financiera<textarea required maxLength={1000} value={reason} onChange={event => setReason(event.target.value)} /></label>
      <div className="button-row"><button className="button primary" disabled={action.busy}>Registrar decisión</button></div>
    </form>}
    {data.decisions.length ? <GridTable label="Decisiones financieras" heads={['Decisión', 'Responsable', 'Justificación', 'Fecha']}>
      {data.decisions.map(item => <tr key={item.id}><td><ApBadge state={item.decision} /></td><td>{item.actor}</td><td>{item.reason}</td><td>{timestamp(item.created_at)}</td></tr>)}
    </GridTable> : !allowed && <Empty>Todavía no se registró una decisión financiera.</Empty>}
  </Section>
}

function Trace({ id }: { id: string }) {
  const [offset, setOffset] = useState(0)
  const data = useResource(useCallback(() => ap.trace(id, offset), [id, offset]))
  return <Section title="Trazabilidad del expediente"><Resource resource={data}>{page => <>
    <Events items={page.items} /><Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
  </>}</Resource></Section>
}
