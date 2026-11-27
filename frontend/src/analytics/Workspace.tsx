import { Activity, ArrowDownToLine, BarChart3, BookOpen, CalendarDays, ChevronRight, CircleDollarSign, GitBranch, ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { errorMessage } from '../api'
import type { Identity } from '../enterprise/types'
import { href } from '../navigation'
import type { View } from '../navigation'
import { ErrorNotice, Loading } from '../ui'
import { exportFile, get, list, post } from './api'
import type { Detail, Dimensions, Entry, Export, Filters, Page, Perspective, Result, Row, Scenario, Snapshot } from './api'
import { ObservedGraph } from './Graph'
import './styles.css'

const tabs = [['overview', 'Resumen'], ['spend', 'Gasto y presupuesto'], ['supplier', 'Proveedores'],
  ['process', 'Procesos y casos'], ['sla', 'Conformidad y SLA'], ['quality', 'Calidad y linaje'],
  ['scenarios', 'Simulación'], ['reports', 'Informes'], ['dictionary', 'Indicadores']] as const
type Panel = typeof tabs[number][0]
type Column = [string, string, ((row: Row) => ReactNode)?]
const human = (value: unknown) => value == null || value === '' ? '—' : typeof value === 'object'
  ? JSON.stringify(value) : typeof value === 'boolean' ? (value ? 'Sí' : 'No') : String(value)
const showTime = (value: unknown) => value ? new Date(String(value)).toLocaleString('es-CR', { timeZone: 'UTC' }) + ' UTC' : '—'
const integerFormat = new Intl.NumberFormat('es-CR')
const decimalSeparator = integerFormat.formatToParts(1.1).find(part => part.type === 'decimal')?.value ?? ','
function amount(value: unknown) {
  if (value == null) return '—'
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(String(value))
  return match ? match[1] + integerFormat.format(BigInt(match[2])) + decimalSeparator + (match[3] ?? '').padEnd(2, '0') : human(value)
}
const interval = (value: unknown) => value == null ? '—' : Number(value) < 60 ? String(value) + ' s' : (Number(value)/60).toFixed(1) + ' min'
const rate = (value: unknown) => {
  const record = value as Row | undefined
  return record?.value == null ? '—' : (Number(record.value)*100).toFixed(1) + ' % (' + record.numerator + '/' + record.denominator + ')'
}
const idOf = (row: Row) => String(row.id ?? row.number ?? '')

function useQuery<T>(path: string | null, revision = 0) {
  const [view, setView] = useState<{ path: string; value?: T; error?: string }>()
  useEffect(() => {
    let live = true
    if (path) get<T>(path).then(value => { if (live) setView({ path, value }) },
      cause => { if (live) setView({ path, error: errorMessage(cause) }) })
    return () => { live = false }
  }, [path, revision])
  return view?.path === path ? view : undefined
}

function useSave() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const request = useRef<{ body: string; token: string } | undefined>(undefined)
  async function save<T>(path: string, value: object): Promise<T | undefined> {
    const fingerprint = path + JSON.stringify(value)
    if (request.current?.body !== fingerprint) request.current = { body: fingerprint, token: crypto.randomUUID() }
    setBusy(true); setError('')
    try {
      const response = await post<T>(path, value, request.current.token)
      request.current = undefined
      return response
    } catch (cause) { setError(errorMessage(cause)); return undefined }
    finally { setBusy(false) }
  }
  return { busy, error, save }
}

function Table({ title, data, columns, empty = 'Sin registros para este conjunto.' }: {
  title: string; data: Row[]; columns: Column[]; empty?: string
}) {
  return <section className="pa-section"><h3>{title}</h3>
    {!data.length ? <p className="pa-empty">{empty}</p> : <div className="pa-table" role="region" aria-label={title} tabIndex={0}>
      <table><thead><tr>{columns.map(([key, title]) => <th key={key} scope="col">{title}</th>)}</tr></thead>
        <tbody>{data.map((row, index) => <tr key={idOf(row) + ':' + index}>{columns.map(([key, , content]) =>
          <td key={key}>{content ? content(row) : human(row[key])}</td>)}</tr>)}</tbody></table>
    </div>}</section>
}

function FetchResult({ path, children }: { path: string; children: (data: Row) => ReactNode }) {
  const query = useQuery<Result>(path)
  return query?.error ? <ErrorNotice message={query.error} /> : query?.value ? children(query.value.result) : <Loading>Consultando snapshot…</Loading>
}

const blank = { start: new Date(Date.now()-29*86400000).toISOString().slice(0, 10), end: new Date().toISOString().slice(0, 10) }
function readFilters(key: string): Filters {
  try { return JSON.parse(sessionStorage.getItem(key) ?? 'null') ?? blank } catch { return blank }
}

export function Analytics({ identity }: { identity: Identity }) {
  const allow = identity.permissions.includes('analytics.write')
  const org = identity.organizations.find(item => item.id === identity.active_organization)
  const filterKey = 'procure.analytics.' + identity.active_organization
  const initial = new URLSearchParams(location.search)
  const [tab, setTab] = useState<Panel>(() => tabs.find(([value]) => value === initial.get('panel'))?.[0] ?? 'overview')
  const [selected, setSelected] = useState(initial.get('snapshot') ?? '')
  const [filters, setFilters] = useState<Filters>(() => readFilters(filterKey))
  const [revision, update] = useState(0)
  const snapshots = useQuery<Page<Snapshot>>('/snapshots?limit=100', revision)
  const dimensions = useQuery<Dimensions>('/dimensions')
  const id = selected || snapshots?.value?.items[0]?.id || ''
  const snapshot = useQuery<Detail>(id ? '/snapshots/' + id : null, revision)
  const mutation = useSave()
  const root = '/snapshots/' + id
  function select(next: string, panel: Panel) {
    setSelected(next); setTab(panel)
    const query = new URLSearchParams({ view: 'analytics', panel })
    if (next) query.set('snapshot', next)
    history.replaceState(null, '', '/?' + query)
  }
  function set<K extends keyof Filters>(key: K, value: string) {
    const updated = { ...filters, [key]: value }
    setFilters(updated); sessionStorage.setItem(filterKey, JSON.stringify(updated))
  }
  async function submit(event: FormEvent) {
    event.preventDefault()
    const settings = Object.fromEntries(Object.entries(filters).filter(([, value]) => value))
    const created = await mutation.save<Detail>('/snapshots', settings)
    if (created) { select(created.id, tab); update(n => n + 1) }
  }
  const options = dimensions?.value
  const filterSpecs = [
    ['department', 'Departamento', options?.departments.map(item => [item.id, item.name])],
    ['category', 'Categoría', options?.categories.map(item => [item, item])],
    ['supplier', 'Proveedor', options?.suppliers.map(item => [item.id, item.name])],
    ['currency', 'Moneda', options?.currencies.map(item => [item, item])],
    ['status', 'Estado de solicitud', ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'APPROVED', 'REJECTED', 'CANCELLED'].map(item => [item, item])],
  ] as const
  return <div className="page-stack pa">
    <header className="pa-hero">
      <div className="pa-kicker"><BarChart3 size={18} /> {org?.name ?? 'Organización activa'}</div>
      <h1>Analítica de compras</h1>
      <p>Indicadores, procesos y escenarios sobre datos autorizados.</p>
      <div className="pa-hero-state"><ShieldCheck size={17} /> Análisis determinista <span>·</span> Cohorte UTC</div>
    </header>
    <section className="pa-panel pa-section" aria-label="Controles de snapshot">
      <div className="pa-head"><h2>Instantáneas y filtros</h2>{snapshot?.value && <small>Captura {showTime(snapshot.value.created_at)} · {snapshot.value.counts.events} eventos</small>}</div>
      <label className="pa-snapshot">Snapshot
        <select value={id} onChange={event => select(event.target.value, tab)}>
          {!id && <option value="">Seleccionar snapshot</option>}
          {id && !snapshots?.value?.items.some(item => item.id === id) && <option value={id}>{id}</option>}
          {snapshots?.value?.items.map(item => <option key={item.id} value={item.id}>{item.filters.start} — {item.filters.end} · {showTime(item.created_at)}</option>)}
        </select>
      </label>
      {snapshot?.value && <div className="pa-strip" aria-label="Filtros aplicados al snapshot">
        <span><strong>Período UTC</strong> {snapshot.value.filters.start} — {snapshot.value.filters.end}</span>
        {filterSpecs.map(([key,title,choices])=>{
          const value = snapshot.value?.filters[key]
          return value && <span key={key}><strong>{title}</strong> {choices?.find(([id])=>id === value)?.[1] ?? value}</span>
        })}
      </div>}
      {allow && <form className="pa-controls" onSubmit={event => void submit(event)}>
        <label>Desde<input type="date" value={filters.start} onChange={e => set('start', e.target.value)} required /></label>
        <label>Hasta<input type="date" value={filters.end} onChange={e => set('end', e.target.value)} required /></label>
        {filterSpecs.map(([key, title, values]) => <label key={key}>{title}
          <select value={filters[key] ?? ''} onChange={e => set(key, e.target.value)}>
            <option value="">Todos</option>{values?.map(([value, name]) => <option value={value} key={value}>{name}</option>)}
          </select>
        </label>)}
        <button className="button primary" disabled={mutation.busy} type="submit">
          <CalendarDays size={17} /> {mutation.busy ? 'Capturando…' : 'Generar snapshot'}
        </button>
      </form>}
      {(mutation.error || snapshots?.error || snapshot?.error || dimensions?.error) &&
        <ErrorNotice message={mutation.error || snapshots?.error || snapshot?.error || dimensions?.error || ''} />}
    </section>
    <nav className="pa-tabs" aria-label="Analítica de compras">
      {tabs.map(([value, label]) => <button key={value} aria-current={value === tab ? 'page' : undefined}
        onClick={() => select(id, value)}><span>{label}</span></button>)}
    </nav>
    {tab === 'dictionary' ? <Dictionary /> : !id ? <section className="pa-panel pa-empty">La organización todavía no tiene snapshots para consultar.</section>
      : <div key={id + tab} className="pa-panels">
        <div className="pa-breadcrumb"><span>Snapshots</span><ChevronRight size={14} /><strong>{tabs.find(item => item[0] === tab)?.[1]}</strong></div>
        {tab === 'overview' && <Executive root={root} />}
        {tab === 'spend' && <Spend root={root} />}
        {tab === 'supplier' && <Suppliers root={root} />}
        {tab === 'process' && <Process root={root} />}
        {tab === 'sla' && <ServiceLevels root={root} allow={allow} />}
        {tab === 'quality' && <Quality root={root} details={snapshot?.value} />}
        {tab === 'scenarios' && <Scenarios root={root} id={id} options={options} allow={allow} />}
        {tab === 'reports' && <Reports id={id} root={root} allow={allow} />}
      </div>}
  </div>
}

const execCards = [['requests', 'Solicitudes registradas'], ['orders_issued', 'Órdenes emitidas'], ['orders_open', 'Órdenes abiertas'],
  ['receipt_pending', 'Recepción pendiente'], ['receipt_partial', 'Recepciones parciales'], ['invoices', 'Facturas'], ['invoices_matched', 'Conciliadas'],
  ['exceptions', 'Excepciones abiertas'], ['rfq_open', 'RFQ abiertas'], ['receipt_complete', 'Recepciones de cierre']] as const
const domains: Record<string, View> = { request: 'request', order: 'order', invoice: 'invoice', document: 'document',
  exception: 'invoice-exception', rfq: 'rfq', workflow: 'execution', supplier: 'supplier' }
function ResourceLink({ kind, id, title }: { kind: string; id: string; title?: unknown }) {
  const view = domains[kind]
  return view ? <a href={href(view, id)}>{human(title ?? id)}</a> : <span>{human(title ?? id)}</span>
}

function Executive({ root }: { root: string }) {
  const [record, setRecord] = useState('orders')
  return <><section className="pa-panel pa-section"><h2>Resumen ejecutivo</h2>
    <FetchResult path={root + '/overview'}>{data => <>
      <div className="pa-metrics">{execCards.map(([key, label]) => <button className="pa-kpi" key={key}
        onClick={() => setRecord(key.includes('invoice') ? 'invoices' : key === 'requests' || key === 'rfq_open'
          ? 'requests' : key === 'exceptions' ? 'exceptions' : 'orders')}>
        <span>{label}</span><strong>{human(data[key])}</strong><small>Ver respaldo</small></button>)}</div>
      <div className="pa-strip">
        <span>Conciliación inicial <strong>{rate(data.initial_match)}</strong></span>
        <span>Puntualidad <strong>{rate(data.on_time)}</strong></span>
        <span>Participación RFQ <strong>{rate(data.participation)}</strong></span>
        <span>SLA cerrado <strong>{rate(data.sla)}</strong></span>
        <span>Mediana de aprobación <strong>{interval((data.approval_time as Row).median_seconds)}</strong></span>
        <span>Adjudicación <strong>{interval((data.awarding_time as Row).median_seconds)}</strong></span>
        <span>Recepción completa <strong>{interval((data.delivery_time as Row).median_seconds)}</strong></span>
        <span>Resolución de excepción <strong>{interval((data.resolution_time as Row).median_seconds)}</strong></span>
      </div>
      {Number(data.requests) > 0 && <div className="pa-states" aria-label="Distribución de solicitudes">
        {Object.entries(data.request_states as Row).map(([state,count])=><div key={state}>
          <span>{state}</span><meter min={0} max={Number(data.requests)} value={Number(count)} aria-label={state} /><strong>{human(count)}</strong>
        </div>)}
      </div>}
      <label>Registros de respaldo<select value={record} onChange={e => setRecord(e.target.value)}>
        {Object.keys(data.records as Row).map(item => <option value={item} key={item}>{({ orders: 'Órdenes', invoices: 'Facturas', requests: 'Solicitudes', exceptions: 'Excepciones' } as Record<string,string>)[item]}</option>)}
      </select></label>
      <Table title="Registros de respaldo" data={list((data.records as Row)[record])} columns={[
        ['id', 'Expediente', row => <ResourceLink kind={record === 'invoices' ? 'invoice' : record.slice(0,-1)}
          id={idOf(row)} title={row.number ?? row.invoice_number ?? row.code} />],
        ['state', 'Estado', row => human(row.state ?? row.status)], ['currency', 'Moneda'],
        ['total', 'Importe', row => amount(row.total)],
      ]} />
    </>}</FetchResult>
  </section><section className="pa-panel pa-section"><h2>Panorama financiero</h2><FetchResult path={root + '/spend'}>{data =>
    <Table title="Importe emitido y compromiso de la cohorte" data={list(data.order_totals)} columns={[
      ['currency', 'Moneda'], ['total', 'Ordenado', row => amount(row.total)], ['held', 'Compromiso de órdenes', row => amount(row.held)],
    ]} />}</FetchResult></section></>
}

const moneyColumns: Column[] = [
  ['currency', 'Moneda'], ['allocated', 'Autorizado', row => amount(row.allocated)],
  ['reserved', 'Reserva pendiente', row => amount(row.reserved)], ['committed', 'Compromiso', row => amount(row.committed)],
  ['available', 'Disponible', row => amount(row.available)],
]
function Spend({ root }: { root: string }) {
  const [slice, setSlice] = useState('category')
  return <section className="pa-panel pa-section"><h2><CircleDollarSign size={20} /> Gasto y presupuesto</h2>
    <p>Importes del dominio por moneda y tipo de documento.</p>
    <FetchResult path={root + '/spend'}>{data => <>
      <div className="pa-split">
        <Table title="Órdenes" data={list(data.order_totals)} columns={[['currency', 'Moneda'], ['total', 'Ordenado', row => amount(row.total)]]} />
        <Table title="Facturas conciliadas" data={list(data.reconciled_invoices)} columns={[['currency', 'Moneda'], ['total', 'Conciliado', row => amount(row.total)]]} />
      </div>
      <label>Vista de gasto<select value={slice} onChange={event => setSlice(event.target.value)}>
        <option value="category">Categoría</option><option value="department">Departamento</option><option value="supplier">Proveedor</option>
      </select></label>
      <Table title="Distribución de órdenes" data={list(data[slice])} columns={[
        [slice, 'Dimensión'], ['currency', 'Moneda'], ['total', 'Ordenado', row => amount(row.total)],
        ['held','Compromiso', row => amount(row.held)],
      ]} />
      <Table title="Inteligencia presupuestaria" data={list(data.budgets)} columns={[[ 'department','Departamento' ], ...moneyColumns]} />
      <Table title="Tendencia de órdenes por emisión" data={list(data.received_trend)} columns={[
        ['month','Mes'], ['currency','Moneda'], ['total','Ordenado', row => amount(row.total)],
      ]} />
      <Table title="Precios unitarios comparables" data={list(data.comparison)} columns={[
        ['description','Descripción'], ['category','Categoría'], ['currency','Moneda'], ['unit','Unidad'],
        ['count','Líneas'], ['min','Mínimo', row=>amount(row.min)], ['max','Máximo', row=>amount(row.max)],
      ]} />
    </>}</FetchResult>
  </section>
}

function Suppliers({ root }: { root: string }) {
  const [picked, setPicked] = useState<Row>()
  return <section className="pa-panel pa-section"><h2>Desempeño de proveedores</h2><FetchResult path={root + '/suppliers'}>{data =>
    <><Table title="Ficha por categoría" data={list(data.rows)} columns={[
      ['supplier', 'Proveedor', row => <button className="pa-link" onClick={() => setPicked(row)}>{human(row.supplier)}</button>],
      ['category', 'Categoría'], ['orders', 'Órdenes'], ['complete', 'Completas'], ['partial', 'Parciales'],
      ['punctual','Puntualidad',row=>rate(row.punctual)], ['participation','Participación RFQ',row=>rate(row.participation)],
      ['receipts_with_rejections','Recepciones con rechazo'], ['invoice_exceptions','Facturas con excepción'],
    ]} />{picked && <section className="pa-panel"><h3>{human(picked.supplier)} · {human(picked.category)}</h3>
      <p>Mediana de respuesta {interval((picked.response_time as Row).median_seconds)}</p>
      <ul>{(picked.order_ids as string[]).map(id => <li key={id}><ResourceLink kind="order" id={id} /></li>)}</ul>
    </section>}</>}</FetchResult></section>
}

const kinds: Record<string,string> = { source_to_pay: 'request', request: 'request', order: 'order', invoice: 'invoice',
  exception: 'exception', workflow: 'workflow' }
const sourceNames: Record<string, string> = { request: 'Solicitud', order: 'Orden', invoice: 'Factura', receipt: 'Recepción',
  exception: 'Excepción', document: 'Documento', budget: 'Presupuesto', workflow: 'Workflow', rfq: 'RFQ', supplier: 'Proveedor' }
const states: Record<string,string> = { CONFORMS: 'Conforme', BREACH: 'Orden incorrecto', REFERENCE_DIFFERENCE: 'Diferencia con referencia',
  INSUFFICIENT_DATA: 'Datos insuficientes', INCOMPLETE: 'Incompleto', NOT_APPLICABLE: 'No aplica', COMPLETED: 'En objetivo',
  BREACHED: 'Vencido', AT_RISK: 'En riesgo', ACTIVE: 'Activo', UNKNOWN: 'Sin reloj válido', ON_TRACK: 'En plazo', WITHIN_TARGET: 'En plazo',
  IN_PROGRESS: 'En progreso', NOT_STARTED: 'Sin iniciar' }
function PerspectivePicker({ value, change }: { value: string; change: (value: string) => void }) {
  const perspectives = useQuery<Perspective[]>('/perspectives')
  return <label className="pa-perspective">Perspectiva<select value={value} onChange={e => change(e.target.value)}>
    {perspectives?.value ? perspectives.value.map(item => <option key={item.id} value={item.id}>{item.title}</option>)
      : <option value={value}>Origen a pago</option>}</select>
    <small>{perspectives?.value?.find(item => item.id === value)?.boundary}</small></label>
}
const eventColumns: Column[] = [['activity','Actividad'], ['occurred_at','Fecha UTC', row=>showTime(row.occurred_at)],
  ['resource_type','Expediente', row=><ResourceLink kind={String(row.resource_type)} id={String(row.resource_id)} title={sourceNames[String(row.resource_type)]} />],
  ['state','Estado registrado'], ['source','Fuente'], ['source_id','Identificador de origen']]
function Paginate({ offset, next, update }: { offset: number; next?: number | null; update: (value: number) => void }) {
  return <div className="pa-pager" aria-label="Paginación">
    <button type="button" disabled={offset === 0} onClick={() => update(Math.max(offset-25,0))}>Anterior</button>
    <span>Desde la fila {offset + 1}</span>
    <button type="button" disabled={next == null} onClick={() => next != null && update(next)}>Siguiente</button>
  </div>
}
function CaseList({ root, perspective, filter }: { root: string; perspective: string; filter: string }) {
  const [offset, setOffset] = useState(0)
  const [picked, setPicked] = useState('')
  const query = useQuery<Page<Row>>(root + '/cases?' + filter + '&limit=25&offset=' + offset)
  return <><Table title="Casos observados y censurados" data={query?.value?.items ?? []} columns={[
    ['reference','Caso',row=><button className="pa-link" onClick={()=>setPicked(idOf(row))}>{human(row.reference)}</button>],
    ['state','Estado'], ['complete','Completo'], ['elapsed_seconds','Tiempo observado',row=>interval(row.elapsed_seconds)],
    ['variant','Variante'],
  ]} />{query?.error && <ErrorNotice message={query.error} />}
    <Paginate offset={offset} next={query?.value?.next_offset} update={setOffset} />
    {picked && <section className="pa-detail">
      <FetchResult path={root + '/cases/' + picked + '?perspective=' + perspective}>{result => <>
        <h3>Historial del caso</h3><p><ResourceLink kind={kinds[perspective]} id={picked} title={result.reference} /> · {human(result.state)}</p>
        <Table title="Eventos del caso" data={list(result.events)} columns={eventColumns} />
      </>}</FetchResult>
    </section>}</>
}
function EventLog({ root }: { root: string }) {
  const [offset, setOffset] = useState(0)
  const rows = useQuery<Page<Entry>>(root + '/events?limit=25&offset=' + offset)
  return <details className="pa-detail"><summary>Bitácora canónica completa</summary>
    {rows?.error && <ErrorNotice message={rows.error} />}
    <Table title="Registro de eventos" data={list(rows?.value?.items)} columns={eventColumns} />
    <Paginate offset={offset} next={rows?.value?.next_offset} update={setOffset} />
  </details>
}
function Process({ root }: { root: string }) {
  const [perspective, setPerspective] = useState('source_to_pay')
  const [variant, setVariant] = useState('')
  const [state, setState] = useState('')
  const [measure, setMeasure] = useState('frequency')
  const [minimum, setMinimum] = useState(1)
  const filter = new URLSearchParams({ perspective })
  if (variant) filter.set('variant', variant)
  if (state.trim()) filter.set('state', state.trim())
  const durations: Column[] = [['count','Intervalos'], ['median_seconds','Mediana',row=>interval(row.median_seconds)],
    ['p90_seconds','P90',row=>interval(row.p90_seconds)]]
  return <section className="pa-panel pa-section"><h2><GitBranch size={20} /> Procesos observados</h2>
    <div className="pa-controls"><PerspectivePicker value={perspective} change={value=>{setPerspective(value);setVariant('');setState('')}} />
      <label>Estado del caso<input placeholder="Todos" value={state} onChange={e=>setState(e.target.value.toUpperCase())} /></label>
      <label>Modo de aristas<select value={measure} onChange={e=>setMeasure(e.target.value)}><option value="frequency">Frecuencia</option>
        <option value="duration">Tiempo transcurrido</option></select></label>
      <label>Frecuencia mínima<input type="number" min={1} max={40000} value={minimum}
        onChange={e=>setMinimum(Math.max(1,Number(e.target.value)))} /></label>
    </div>
    {variant && <button type="button" onClick={()=>setVariant('')}>Quitar filtro de variante {variant}</button>}
    <FetchResult path={root + '/process?' + filter}>{data => {
      const edges = list(data.edges).filter(edge=>Number(edge.occurrences)>=minimum)
        .sort((a,b)=>Number(b[measure === 'duration' ? 'median_seconds' : 'occurrences'])-Number(a[measure === 'duration' ? 'median_seconds' : 'occurrences']))
      return <>
        <div className="pa-strip"><span><strong>{human(data.observed)}</strong> de {human(data.cases)} casos observados</span>
          <span><strong>{human(data.complete)}</strong> completos</span><span><strong>{human(data.missing_events)}</strong> sin eventos</span>
          <span>Mediana <strong>{interval((data.duration as Row).median_seconds)}</strong></span></div>
        <ObservedGraph nodes={list(data.nodes)} edges={edges} duration={measure === 'duration'} />
        <Table title={measure === 'duration' ? 'Intervalos entre actividades' : 'Transiciones observadas'} data={edges}
          columns={[[ 'from','Desde' ], [ 'to','Hasta' ], ['occurrences','Ocurrencias'], ['cases','Casos distintos'], ...durations]} />
        <Table title="Actividades y retrabajo" data={list(data.nodes)} columns={[[ 'activity','Actividad' ], ['occurrences','Ocurrencias'],
          ['cases','Casos distintos'], ['starts','Inicios'], ['ends','Cierres'], ['rework','Repeticiones en un caso']]} />
        <Table title="Variantes" data={list(data.variants)} columns={[
          ['id','Variante',row=><button className="pa-link" onClick={()=>setVariant(idOf(row))}>{idOf(row)}</button>],
          ['sequence','Secuencia',row=><span className="pa-sequence">{(row.sequence as string[]).join(' → ')}</span>],
          ['count','Prevalencia',row=>human(row.count) + ' de ' + human(row.population)], ['complete','Completos'],
          ['seconds','Mediana',row=>interval((row.seconds as Row).median_seconds)],
        ]} />
      </>
    }}</FetchResult>
    <CaseList key={String(filter)} root={root} filter={String(filter)} perspective={perspective} />
    <EventLog root={root} />
  </section>
}
const slaKinds = { approval:'Aprobación', rfq:'Adjudicación', receipt:'Recepción', exception:'Excepciones', finance:'Revisión financiera' }
function ServiceLevels({ root, allow }: { root: string; allow: boolean }) {
  const [perspective,setPerspective] = useState('source_to_pay')
  const [key,setKey] = useState<keyof typeof slaKinds>('approval')
  const [target,setTarget] = useState(1440)
  const [revision,update] = useState(0)
  const [saved,setSaved] = useState<Row>()
  const policies = useQuery<Row[]>('/sla/policies', revision)
  const mutation = useSave()
  async function setPolicy(e: FormEvent) {
    e.preventDefault()
    const version = Number(policies?.value?.find(row => row.key === key)?.version ?? 0)
    const result = await mutation.save<Row>('/sla/policies', { key, version, target_minutes: target })
    if (result) { setSaved(result); update(n=>n+1) }
  }
  return <><section className="pa-panel pa-section"><h2><Activity size={20} /> Niveles de servicio</h2>
    <FetchResult path={root + '/sla'}>{data => <>
      <div className="pa-strip"><span>{human(data.calendar)}</span><span>Cierres en objetivo <strong>{rate(data.compliance)}</strong></span>
        {Object.entries(data.states as Row).map(([state,count])=><span key={state}>{states[state] ?? state} <strong>{human(count)}</strong></span>)}</div>
      <Table title="Relojes de SLA" data={list(data.rows)} columns={[
        ['key','Objetivo',row=>slaKinds[row.key as keyof typeof slaKinds] ?? human(row.key)],
        ['case_id','Expediente',row=><ResourceLink kind={String(({ approval:'request',rfq:'rfq',receipt:'order',exception:'exception',finance:'invoice' } as Record<string,string>)[String(row.key)])} id={String(row.case_id)} />],
        ['state','Estado',row=>states[String(row.state)] ?? human(row.state)], ['start','Inicio',row=>showTime(row.start)],
        ['deadline','Vencimiento',row=>showTime(row.deadline)], ['seconds','Tiempo',row=>interval(row.seconds)],
        ['policy_version','Versión'], ['closed','Cerrado'],
      ]} />
    </>}</FetchResult>
    {allow && <details className="pa-detail"><summary>Versionar política para futuras capturas</summary>
      <form className="pa-controls" onSubmit={e=>void setPolicy(e)}>
        <label>Reloj<select value={key} onChange={e=>setKey(e.target.value as keyof typeof slaKinds)}>
          {Object.entries(slaKinds).map(([id,label])=><option value={id} key={id}>{label}</option>)}
        </select></label>
        <label>Objetivo en minutos<input type="number" required min={1} max={525600}
          value={target} onChange={e=>setTarget(Number(e.target.value))} /></label>
        <button className="primary" disabled={!policies?.value || mutation.busy}>Guardar nueva versión</button>
      </form>
      {policies?.error && <ErrorNotice message={policies.error} />}{mutation.error && <ErrorNotice message={mutation.error} />}
      {saved && <p role="status">Política guardada · versión {human(saved.version)}. Se aplicará en la próxima captura.</p>}
    </details>}
  </section><section className="pa-panel pa-section"><h2>Conformidad por reglas</h2>
    <PerspectivePicker value={perspective} change={setPerspective} />
    <FetchResult path={root + '/conformance?perspective=' + perspective}>{data => <>
      <p>{human(data.scope)}</p>
      <Table title="Evaluación de cobertura y secuencia" data={list(data.rows)} columns={[
        ['case_id','Caso',row=><ResourceLink kind={kinds[perspective]} id={String(row.case_id)} />],
        ['state','Resultado',row=>states[String(row.state)] ?? human(row.state)], ['rule','Regla'], ['events','Evidencia'],
      ]} />
    </>}</FetchResult>
  </section></>
}
function Quality({ root, details }: { root: string; details?: Detail }) {
  const [kind,setKind] = useState('request')
  const [resource,setResource] = useState('')
  const [lineage,setLineage] = useState('')
  return <><section className="pa-panel pa-section"><h2><ShieldCheck size={20} /> Calidad de datos</h2>
    {details && <><p>Huella SHA-256 <code>{details.digest}</code></p>
      <ul>{details.warnings.map(warning=><li key={warning}>{warning}</li>)}</ul></>}
    <FetchResult path={root + '/quality'}>{data => <>
      <div className="pa-strip"><span>Examinados <strong>{human(data.examined)}</strong></span><span>Aceptados <strong>{human(data.accepted)}</strong></span>
        <span>Casos completos <strong>{human(data.complete)}</strong></span><span>Incompletos <strong>{human(data.incomplete)}</strong></span>
        <span>Sin eventos <strong>{human(data.without_events)}</strong></span></div>
      <Table title="Hallazgos" data={list(data.issues ?? data.findings)} columns={[
        ['code','Indicador'], ['severity','Tratamiento'], ['count','Registros'], ['examples','Identificadores'],
      ]} />
      <Table title="Fuentes y cobertura" data={Object.entries(details?.sources ?? {}).map(([id,source])=>({ id, source, count: details?.counts[id] }))}
        columns={[[ 'id','Colección' ],[ 'source','Fuente' ],[ 'count','Filas' ]]} />
    </>}</FetchResult>
  </section><section className="pa-panel pa-section"><h2>Linaje por expediente</h2>
    <form className="pa-controls" onSubmit={e=>{e.preventDefault();setLineage(root + '/lineage/' + kind + '/' + encodeURIComponent(resource.trim()))}}>
      <label>Tipo<select value={kind} onChange={e=>setKind(e.target.value)}>
        {Object.entries(sourceNames).map(([value,label])=><option value={value} key={value}>{label}</option>)}
      </select></label>
      <label>Identificador (UUID)<input value={resource} maxLength={36} onChange={e=>setResource(e.target.value)} required /></label>
      <button type="submit">Consultar linaje</button>
    </form>
    {lineage && <FetchResult path={lineage}>{data => <><p>{human(data.source)}</p>
      <pre className="pa-pre">{JSON.stringify(data.record,null,2)}</pre><Table title="Eventos vinculados" data={list(data.events)} columns={eventColumns} />
    </>}</FetchResult>}
  </section></>
}

const amounts: Column[] = [['baseline_cost','Costo base',row=>amount(row.baseline_cost)],
  ['alternative_cost','Costo alternativo',row=>amount(row.alternative_cost)], ['cost_delta','Diferencia',row=>amount(row.cost_delta)],
  ['cost_delta_percent','Cambio porcentual',row=>row.cost_delta_percent == null ? '—' : amount(row.cost_delta_percent) + ' %'],
  ['baseline_available','Disponible base',row=>amount(row.baseline_available)],
  ['alternative_available','Disponible alternativo',row=>amount(row.alternative_available)],
  ['available_delta','Cambio de disponibilidad',row=>amount(row.available_delta)]]
function Scenarios({ root, id, options, allow }: { root: string; id: string; options?: Dimensions; allow: boolean }) {
  const [selected,setSelected] = useState<Scenario>()
  const [revision,update] = useState(0)
  const [currency,setCurrency] = useState('CRC')
  const [base,setBase] = useState('')
  const [vendor,setVendor] = useState('')
  const scenarioList = useQuery<Page<Scenario>>(root + '/scenarios',revision)
  const spend = useQuery<Result>(root + '/spend')
  const orders = list(spend?.value?.result.orders).filter(row=>row.currency === currency)
  const budgets = list(spend?.value?.result.budget_rows).filter(row=>row.currency === currency && row.active)
  const mutation = useSave()
  const item = selected ?? scenarioList?.value?.items[0]
  async function calculate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    const body: Row = { snapshot_id: id, currency }
    for (const [key,value] of data) {
      if (value !== '' && key !== 'scenario_currency') body[key] = key.endsWith('_minutes') ? Number(value) : value
    }
    const created = await mutation.save<Scenario>('/scenarios',body)
    if (created) { setSelected(created); update(n=>n+1) }
  }
  return <><section className="pa-panel pa-section"><h2>Comparador de escenarios</h2>
    <p>Calcula el efecto de supuestos explícitos sobre la instantánea. Las aprobaciones, órdenes y presupuestos operativos quedan fuera de esta operación.</p>
    {allow && <form className="pa-controls" aria-label="Parámetros de simulación" onSubmit={e=>void calculate(e)}>
      <label>Nombre<input name="name" required maxLength={80} placeholder="Ajuste de precio" /></label>
      <label>Moneda del escenario<select name="scenario_currency" value={currency} onChange={e=>{setCurrency(e.target.value);setBase('')}}>
        {[...new Set(['CRC','USD',...(options?.currencies ?? [])])].map(value=><option key={value}>{value}</option>)}
      </select></label>
      <label>Base de cálculo<select name="order_id" value={base} onChange={e=>setBase(e.target.value)}>
        <option value="">Costo hipotético</option>{orders.map(row=><option key={idOf(row)} value={idOf(row)}>{human(row.number)}</option>)}
      </select></label>
      {!base && <label>Costo hipotético<input name="hypothetical_cost" type="number" min={0} step="0.01" required /></label>}
      {!base && <label>Presupuesto<select name="budget_id"><option value="">Presupuestos activos de la moneda</option>
        {budgets.map(row=><option key={idOf(row)} value={idOf(row)}>{human(row.department)} · {amount(row.available)}</option>)}</select></label>}
      <label>Cambio de precio (%)<input name="price_percent" type="number" defaultValue={0} min={-100} max={1000} step="0.01" required /></label>
      <label>Cambio de presupuesto (%)<input name="budget_percent" type="number" defaultValue={0} min={-100} max={1000} step="0.01" required /></label>
      <label>Retraso (minutos)<input name="delay_minutes" type="number" defaultValue={0} min={0} max={525600} required /></label>
      <label>Recepción (%)<input name="received_percent" type="number" defaultValue={100} min={0} max={100} step="0.01" required /></label>
      <label>Proveedor alternativo<select name="supplier_id" value={vendor} onChange={e=>setVendor(e.target.value)}>
        <option value="">Sin sustitución</option>{options?.suppliers.map(row=><option key={row.id} value={row.id}>{row.name}</option>)}</select></label>
      {vendor && <label>Costo del sustituto<input name="supplier_cost" type="number" min={0} step="0.01" required /></label>}
      <label>Umbral de revisión<input name="approval_threshold" type="number" min={0} step="0.01" /></label>
      <label>Reducción de espera (minutos)<input name="wait_reduction_minutes" type="number" defaultValue={0} min={0} max={525600} required /></label>
      <button className="primary" disabled={mutation.busy}>Calcular escenario</button>
    </form>}
    {mutation.error && <ErrorNotice message={mutation.error} />}{scenarioList?.error && <ErrorNotice message={scenarioList.error} />}
    {item && <div className="pa-detail"><h3>{human(item.parameters.name)} · {human(item.result.currency)}</h3>
      <Table title="Base y alternativa" data={[item.result]} columns={amounts} />
      <dl className="pa-strip"><div><dt>Recepción pendiente</dt><dd>{human(item.result.remaining_delivery_percent)} %</dd></div>
        <div><dt>Espera neta</dt><dd>{human(item.result.net_wait_minutes)} min</dd></div><div><dt>Revisión por umbral</dt><dd>{human(item.result.needs_review)}</dd></div>
        <div><dt>Compromiso hipotético</dt><dd>{amount(item.result.hypothetical_commitment)}</dd></div></dl>
      <p>Algoritmo {human(item.result.algorithm)} · {showTime(item.created_at)} · Orden afectada {human((item.result.affected_orders as string[]).length || 'Hipotética')}</p>
      <ul>{[...item.result.assumptions as string[],...item.result.warnings as string[]].map(value=><li key={value}>{value}</li>)}</ul>
    </div>}
    <Table title="Escenarios guardados" data={list(scenarioList?.value?.items)} columns={[
      ['parameters','Escenario',row=><button className="pa-link" onClick={()=>setSelected(row as Scenario)}>{human((row.parameters as Row).name)}</button>],
      ['created_at','Fecha UTC',row=>showTime(row.created_at)], ['id','Identificador'],
    ]} />
  </section>
  <section className="pa-panel pa-section"><h2>Señales para revisión</h2>
    <FetchResult path={root + '/recommendations'}>{data=><Table title="Recomendaciones y respaldo" data={list(data.rows)}
      columns={[[ 'rule','Revisión' ],[ 'metric','Indicador' ],[ 'threshold','Umbral' ],[ 'value','Observación' ],
        ['resources','Evidencia',row=><span className="pa-sequence">{(row.resources as string[]).join(' · ')}</span>],['limits','Alcance']]} />}</FetchResult>
  </section></>
}
const reports = { overview: 'Resumen ejecutivo', spend: 'Gasto', budget: 'Presupuesto', supplier: 'Proveedores',
  process: 'Procesos', sla: 'Niveles de servicio', quality: 'Calidad', scenario: 'Simulación' }
function Reports({ id, root, allow }: { id: string; root: string; allow: boolean }) {
  const [kind,setKind] = useState<keyof typeof reports>('overview')
  const [format,setFormat] = useState('csv')
  const [scenario,setScenario] = useState('')
  const [perspective,setPerspective] = useState('source_to_pay')
  const [offset,setOffset] = useState(0)
  const [revision,update] = useState(0)
  const [error,setError] = useState('')
  const [latest,setLatest] = useState<Export>()
  const generated = useQuery<Page<Export>>('/exports?limit=25&offset=' + offset, revision)
  const options = useQuery<Page<Scenario>>(kind === 'scenario' ? root + '/scenarios' : null)
  const mutation = useSave()
  async function generate(e: FormEvent) {
    e.preventDefault()
    const result = await mutation.save<Export>('/reports', { snapshot_id: id, kind, format, perspective, scenario_id: kind === 'scenario' ? scenario : null })
    if (result) { setLatest(result); setOffset(0); update(n=>n+1) }
  }
  async function download(item: Export) {
    setError('')
    try { await exportFile(item) } catch (cause) { setError(errorMessage(cause)) }
  }
  const rows = generated?.value?.items ?? []
  const visible = latest && !rows.some(row=>row.id === latest.id) ? [latest,...rows] : rows
  return <section className="pa-panel pa-section"><h2><ArrowDownToLine size={20} /> Informes y exportaciones</h2>
    <p>Cada archivo conserva organización, snapshot, filtros, cobertura, definiciones y huella verificable.</p>
    {allow && <form className="pa-controls" aria-label="Parámetros del informe" onSubmit={e=>void generate(e)}>
      <label>Informe<select name="kind" value={kind} onChange={e=>setKind(e.target.value as keyof typeof reports)}>
        {Object.entries(reports).map(([value,label])=><option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Formato<select value={format} onChange={e=>setFormat(e.target.value)}><option value="csv">CSV</option><option value="json">JSON</option></select></label>
      {kind === 'process' && <PerspectivePicker value={perspective} change={setPerspective} />}
      {kind === 'scenario' && <label>Escenario<select name="scenario_id" value={scenario} required onChange={e=>setScenario(e.target.value)}>
        <option value="">Elegir escenario</option>{options?.value?.items.map(item=><option value={item.id} key={item.id}>{human(item.parameters.name)}</option>)}</select></label>}
      <button className="primary" disabled={mutation.busy}>Generar archivo</button>
    </form>}
    {latest && <p role="status">Archivo disponible · {latest.format.toUpperCase()}</p>}
    {(error || mutation.error || generated?.error) && <ErrorNotice message={error || mutation.error || generated?.error || ''} />}
    <Table title="Archivos de esta organización" data={list(visible)} columns={[
      ['kind','Informe',row=>reports[row.kind as keyof typeof reports]], ['format','Formato'], ['size','Bytes'],
      ['created_at','Fecha UTC',row=>showTime(row.created_at)], ['snapshot_id','Snapshot'],
      ['digest','SHA-256',row=><code>{human(row.digest)}</code>],
      ['id','Descarga',row=><button type="button" onClick={()=>void download(row as Export)}>Descargar {human(row.format).toUpperCase()}</button>],
    ]} />
    <Paginate offset={offset} next={generated?.value?.next_offset} update={setOffset} />
  </section>
}
function Dictionary() {
  const definitions = useQuery<Row[]>('/metrics')
  return <section className="pa-panel pa-section"><h2><BookOpen size={20} /> Diccionario de indicadores</h2>
    {definitions?.error && <ErrorNotice message={definitions.error} />}
    <div className="pa-dictionary">{definitions?.value?.map(row=><details className="pa-detail" key={idOf(row)}>
      <summary>{human(row.name)} <small>v{human(row.version)}</small></summary>
      <p>{human(row.description)}</p><code>{human(row.formula)}</code>
      <dl>{[['unit','Unidad'],['source','Fuente'],['numerator','Numerador'],['denominator','Denominador'],
        ['dimensions','Dimensiones'],['missing','Datos ausentes'],['owner','Responsable'],['limits','Límites']].map(([key,title])=>
        <div key={key}><dt>{title}</dt><dd>{Array.isArray(row[key]) ? (row[key] as string[]).join(', ') : human(row[key])}</dd></div>)}</dl>
    </details>)}</div>
  </section>
}
