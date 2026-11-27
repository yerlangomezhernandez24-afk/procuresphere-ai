import { ReactFlowProvider } from '@xyflow/react'
import { Activity as Pulse, ArrowLeft, CalendarClock, CircleAlert, ClipboardCheck, GitBranch, History, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { errorMessage } from '../api'
import type { Identity } from '../enterprise/types'
import { href } from '../navigation'
import { ap } from '../payables/api'
import { ErrorNotice, Loading } from '../ui'
import { GraphCanvas } from '../workflows/GraphCanvas'
import type { Selection } from '../workflows/GraphCanvas'
import { automation } from './client'
import type { Decision, ExecutionDetail, Page } from './client'

const states: Record<string, string> = {
  QUEUED: 'En cola', RUNNING: 'En ejecución', WAITING_FOR_HUMAN: 'En revisión humana',
  WAITING_FOR_AI: 'En espera de investigación', WAITING_FOR_EVENT: 'En espera de evento', WAITING_FOR_TIMER: 'En pausa', RETRY_SCHEDULED: 'Reintento previsto',
  COMPLETED: 'Completada', FAILED: 'Fallida', CANCELLED: 'Cancelada', READY: 'Listo', WAITING: 'En espera',
  SUCCEEDED: 'Correcto', PENDING: 'Pendiente', SKIPPED: 'Omitido', ABANDONED: 'Interrumpido',
  OPEN: 'Pendiente', APPROVED: 'Aprobada', REJECTED: 'Rechazada', INFORMATION_REQUESTED: 'Información solicitada',
  EXPIRED: 'Vencida', ACKNOWLEDGED: 'Revisado', DELIVERED: 'Procesado', EXHAUSTED: 'Agotado',
}
const eventNames: Record<string, string> = { InvoiceValidated: 'Factura validada', GoodsReceiptRecorded: 'Recepción registrada' }
const date = (value: string | null) => value ? new Date(value).toLocaleString('es-CR') : '—'
const elapsed = (from: string, to: string | null) => {
  const seconds = Math.max(0, Math.round(((to ? Date.parse(to) : Date.now()) - Date.parse(from)) / 1000))
  return seconds >= 60 ? Math.floor(seconds / 60) + ' min ' + (seconds % 60) + ' s' : seconds + ' s'
}
const tag = (state: string) => <span className="automation-tag" data-state={state}>{states[state] ?? state}</span>

function useQuery<T>(read: () => Promise<T>, frequent = false) {
  const [value, setValue] = useState<T>()
  const [error, setError] = useState('')
  const [generation, setGeneration] = useState(0)
  const refresh = useCallback(() => setGeneration(value => value + 1), [])
  useEffect(() => {
    let active = true
    let busy = false
    async function fetch() {
      if (busy || document.hidden) return
      busy = true
      try {
        const result = await read()
        if (active) { setValue(result); setError('') }
      } catch (cause) {
        if (active) setError(errorMessage(cause))
      } finally { busy = false }
    }
    void fetch()
    const timer = frequent ? window.setInterval(() => void fetch(), 2500) : undefined
    const wake = () => { if (!document.hidden) void fetch() }
    document.addEventListener('visibilitychange', wake)
    return () => { active = false; window.clearInterval(timer); document.removeEventListener('visibilitychange', wake) }
  }, [read, frequent, generation])
  return { value, error, refresh }
}

function DataList<T>({ data, error, next, offset, previous, children, empty = 'Sin registros para los filtros actuales.' }: {
  data?: Page<T>; error: string; offset: number; next: (offset: number) => void; previous: () => void
  children: (item: T) => ReactNode; empty?: string
}) {
  return <>{error && <ErrorNotice message={error} />}
    {data ? <><div className="automation-rows">{data.items.length ? data.items.map(children) : <p className="automation-empty">{empty}</p>}</div>
      <div className="actions automation-paging">
        <button className="button secondary" disabled={!offset} onClick={previous}>Anterior</button>
        <button className="button secondary" disabled={data.next_offset === null}
          onClick={() => { if (data.next_offset !== null) next(data.next_offset) }}>Siguiente</button>
      </div></> : !error && <Loading>Cargando registros…</Loading>}
  </>
}

type Panel = 'executions' | 'tasks' | 'events' | 'incidents' | 'runtime'
const panels: [Panel, string][] = [['executions', 'Ejecuciones'], ['tasks', 'Tareas humanas'], ['events', 'Eventos'],
  ['incidents', 'Incidentes'], ['runtime', 'Estado del runtime']]

export function AutomationWorkspace({ identity }: { identity: Identity }) {
  const allowed = identity.permissions.includes('automation.tasks') ? panels : panels.filter(([entry]) => entry !== 'tasks')
  const initial = new URLSearchParams(location.search).get('panel')
  const [panel, setPanel] = useState<Panel>(() => allowed.find(([key]) => key === initial)?.[0] ?? 'executions')
  const { value: runtime, error, refresh } = useQuery(automation.runtime, true)
  const active = Object.entries(runtime?.counts ?? {}).filter(([state]) =>
    !['COMPLETED', 'FAILED', 'CANCELLED'].includes(state)).reduce((sum, [, count]) => sum + count, 0)
  const organization = identity.organizations.find(org => org.id === identity.active_organization)
  return <div className="page-stack automation-workspace">
    <section className="automation-hero">
      <div><span className="automation-eyebrow"><Pulse size={17} /> {organization?.name}</span>
        <h1>Centro de automatización</h1>
        <p>Seguimiento de ejecuciones, decisiones humanas y eventos de facturación.</p>
      </div>
      <a className="button" href={href(identity.permissions.includes('workflow.write') ? 'studio' : 'library')}><GitBranch size={18} /> Abrir Workflow Studio</a>
    </section>
    {error && <ErrorNotice message={error}><button className="button secondary" onClick={refresh}>Actualizar</button></ErrorNotice>}
    {runtime && <div className="automation-metrics">
      <div><span>En curso</span><strong>{active}</strong></div>
      <div><span>Completadas</span><strong>{runtime.counts.COMPLETED ?? 0}</strong></div>
      <div><span>Revisión pendiente</span><strong>{runtime.open_tasks}</strong></div>
      <div><span>Incidentes abiertos</span><strong>{runtime.open_incidents}</strong></div>
    </div>}
    <section className="automation-panel">
      <nav className="automation-tabs" aria-label="Centro de automatización">
        {allowed.map(([entry, label]) => <button key={entry} aria-current={panel === entry ? 'page' : undefined}
          onClick={() => {
            setPanel(entry); history.replaceState(null, '', href('automation') + '&panel=' + entry)
          }}>{label}</button>)}
      </nav>
      {panel === 'executions' && <ExecutionList />}
      {panel === 'tasks' && <TaskList />}
      {panel === 'events' && <EventList />}
      {panel === 'incidents' && <IncidentList />}
      {panel === 'runtime' && runtime && <div className="automation-runtime">
        <h2>Estado del runtime</h2>
        <dl className="automation-facts">
          <div><dt>Modo</dt><dd>{runtime.mode === 'design' ? 'Diseño' : 'Ejecución local controlada'}</dd></div>
          <div><dt>Worker</dt><dd>{runtime.worker_online ? 'Operativo' : 'Sin señal reciente'}</dd></div>
          <div><dt>Eventos pendientes</dt><dd>{runtime.pending_events}</dd></div>
          <div><dt>Más antiguo pendiente</dt><dd>{date(runtime.oldest_event)}</dd></div>
          <div><dt>Reintentos iniciados</dt><dd>{runtime.retries}</dd></div>
          <div><dt>Tareas vencidas</dt><dd>{runtime.overdue_tasks}</dd></div>
        </dl>
      </div>}
    </section>
  </div>
}

function ExecutionList() {
  const [state, setState] = useState('')
  const [offset, setOffset] = useState(0)
  const [term, setTerm] = useState('')
  const [search, setSearch] = useState('')
  const query = useQuery(useCallback(() => automation.executions(state, offset, search), [offset, state, search]), true)
  return <section className="automation-pane" aria-label="Monitor de ejecuciones">
    <div className="automation-section-title"><h2>Monitor de ejecuciones</h2><div className="actions">
      <form className="actions" onSubmit={e => { e.preventDefault(); setSearch(term.trim()); setOffset(0) }}>
        <label>Workflow o factura<input value={term} maxLength={100} onChange={e => setTerm(e.target.value)} /></label>
        <button className="button secondary" type="submit">Buscar</button>
      </form>
      <label>Estado<select value={state} onChange={e => { setState(e.target.value); setOffset(0) }}>
        <option value="">Todos</option>{Object.entries(states).slice(0, 10).map(([key, label]) =>
          <option key={key} value={key}>{label}</option>)}
      </select></label><button className="button secondary" onClick={query.refresh}><RefreshCw size={16} /> Actualizar</button>
    </div></div>
    <DataList data={query.value} error={query.error} offset={offset} next={setOffset} previous={() => setOffset(offset - 15)}>
      {item => <a className="automation-row automation-row-link" href={href('execution', item.id)} key={item.id}>
        <span><strong>{item.workflow_name}</strong><small>{item.invoice_number} · Revisión {item.revision}</small></span>
        <span>{tag(item.state)}<small>{date(item.created_at)} · {elapsed(item.created_at, item.finished_at)}</small></span>
      </a>}
    </DataList>
  </section>
}

function TaskList() {
  const [state, setState] = useState('OPEN')
  const [priority, setPriority] = useState('')
  const [overdue, setOverdue] = useState(false)
  const [offset, setOffset] = useState(0)
  const query = useQuery(useCallback(() => automation.tasks(state, priority, overdue, offset), [state, priority, overdue, offset]), true)
  return <section className="automation-pane">
    <div className="automation-section-title"><h2>Bandeja de tareas humanas</h2><div className="actions">
      <label>Estado de tarea<select value={state} onChange={e => { setState(e.target.value); setOffset(0) }}>
        <option value="">Todos</option>{['OPEN', 'APPROVED', 'REJECTED', 'INFORMATION_REQUESTED', 'EXPIRED', 'CANCELLED'].map(key =>
          <option key={key} value={key}>{states[key]}</option>)}
      </select></label>
      <label>Prioridad<select value={priority} onChange={e => { setPriority(e.target.value); setOffset(0) }}>
        <option value="">Todas</option><option value="NORMAL">Normal</option><option value="HIGH">Alta</option>
      </select></label>
      <label className="automation-check"><input type="checkbox" checked={overdue} onChange={e => { setOverdue(e.target.checked); setOffset(0) }} /> Solo vencidas</label>
    </div></div>
    <DataList data={query.value} error={query.error} offset={offset} next={setOffset} previous={() => setOffset(offset - 15)}>
      {task => <a className="automation-row automation-row-link" href={href('automation-task', task.id)} key={task.id}>
        <span><strong>{task.invoice_number}</strong><small>{task.workflow_name}</small></span>
        <span>{tag(task.state)}<small>{task.priority === 'HIGH' ? 'Alta' : 'Normal'} · {date(task.due_at)}</small></span>
      </a>}
    </DataList>
  </section>
}

function EventList() {
  const [kind, setKind] = useState('')
  const [offset, setOffset] = useState(0)
  const query = useQuery(useCallback(() => automation.events(kind, offset), [kind, offset]), true)
  return <section className="automation-pane">
    <div className="automation-section-title"><h2>Explorador de eventos</h2><label>Tipo de evento
      <select value={kind} onChange={e => { setKind(e.target.value); setOffset(0) }}><option value="">Todos</option>
        {Object.entries(eventNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label></div>
    <DataList data={query.value} error={query.error} offset={offset} next={setOffset} previous={() => setOffset(offset - 15)}>
      {event => <details className="automation-event" key={event.id}><summary className="automation-row">
        <span><strong>{eventNames[event.kind] ?? event.kind}</strong><small>{date(event.occurred_at)} · Versión {event.subject_version}</small></span>
        {tag(event.disposition ?? 'PENDING')}
      </summary><dl className="automation-facts">
        <div><dt>Evento</dt><dd>{event.id}</dd></div><div><dt>Entidad</dt><dd>{event.subject_id}</dd></div>
        <div><dt>Correlación</dt><dd>{event.correlation_id}</dd></div><div><dt>Causa</dt><dd>{event.causation_id ?? 'Operación de dominio'}</dd></div>
        <div><dt>Intentos</dt><dd>{event.attempts}</dd></div><div><dt>Procesado</dt><dd>{date(event.handled_at)}</dd></div>
      </dl></details>}
    </DataList>
  </section>
}

function IncidentList() {
  const [offset, setOffset] = useState(0)
  const query = useQuery(useCallback(() => automation.incidents(offset), [offset]), true)
  return <section className="automation-pane">
    <div className="automation-section-title"><h2>Centro de incidentes</h2></div>
    <DataList data={query.value} error={query.error} offset={offset} next={setOffset} previous={() => setOffset(offset - 15)}
      empty="No hay incidentes técnicos registrados.">
      {item => <a className="automation-row automation-row-link" href={href('automation-incident', item.id)} key={item.id}>
        <span><strong>{item.workflow_name}</strong><small>{item.code} · {date(item.occurred_at)}</small></span>{tag(item.state)}
      </a>}
    </DataList>
  </section>
}

export function AutomationExecution({ id, identity }: { id: string; identity: Identity }) {
  const read = useCallback(() => automation.execution(id), [id])
  const query = useQuery(read, true)
  const [selected, setSelected] = useState<Selection>()
  const [failure, setFailure] = useState('')
  const [busy, setBusy] = useState(false)
  const [section, setSection] = useState<'steps' | 'activity' | 'attempts' | 'tasks'>('steps')
  if (!query.value) return query.error ? <ErrorNotice message={query.error} /> : <Loading>Cargando ejecución…</Loading>
  const item = query.value
  const finished = ['COMPLETED', 'FAILED', 'CANCELLED'].includes(item.state)
  const canCancel = !finished && (item.initiator_id === identity.id || identity.permissions.includes('automation.manage'))
  const selectedStep = item.steps.find(step => step.node_id === (selected?.kind === 'node' ? selected.id : item.node_id))
  return <div className="page-stack automation-workspace">
    <a className="back-link" href={href('automation')}><ArrowLeft size={17} /> Ejecuciones</a>
    <div className="section-heading"><div><h1>{item.workflow_name}</h1>
      <p>Ejecución · <a href={href('invoice', item.invoice_id)}>{item.invoice_number}</a> · Revisión {item.revision}</p></div>
      <div className="actions">{tag(item.state)}{canCancel && <button className="button danger" disabled={busy} onClick={async () => {
        if (!window.confirm('¿Cancelar esta ejecución? Los efectos ya confirmados se conservan.')) return
        setBusy(true); setFailure('')
        try { await automation.cancel(id); query.refresh() } catch (cause) { setFailure(errorMessage(cause)) } finally { setBusy(false) }
      }}>Cancelar ejecución</button>}</div>
    </div>
    {(query.error || failure) && <ErrorNotice message={failure || query.error} />}
    <dl className="automation-facts automation-panel">
      <div><dt>Correlación</dt><dd>{item.correlation_id}</dd></div><div><dt>Artefacto</dt><dd title={item.artifact_digest}>{item.artifact_digest.slice(0, 14)}</dd></div>
      <div><dt>Inicio</dt><dd>{date(item.started_at)}</dd></div><div><dt>Duración</dt><dd>{elapsed(item.created_at, item.finished_at)}</dd></div>
      <div><dt>Origen</dt><dd>{item.source_event ? 'Evento interno' : 'Inicio manual'}</dd></div>
      {!finished && item.state.startsWith('WAITING') && <div><dt>Vencimiento</dt><dd>{date(item.due_at)}</dd></div>}
    </dl>
    <section className="automation-panel automation-execution-graph">
      <div className="automation-section-title"><h2><span className="automation-graph-desktop">Grafo de ejecución</span><span className="automation-graph-mobile">Progreso de ejecución</span></h2><span>Nodo actual · {item.graph.nodes.find(node => node.id === item.node_id)?.name}</span></div>
      <ExecutionGraph item={item} selected={selected} setSelected={setSelected} />
      {selectedStep && <details className="automation-evidence"><summary>Resultado del nodo · {item.graph.nodes.find(node => node.id === selectedStep.node_id)?.name}</summary>
        <p>{states[selectedStep.state] ?? selectedStep.state} · {selectedStep.attempts} intentos</p>
        {selectedStep.output && <pre>{JSON.stringify(selectedStep.output, null, 2)}</pre>}</details>}
    </section>
    <section className="automation-panel">
      <nav className="automation-tabs" aria-label="Detalle de ejecución">
        {([['steps', 'Pasos'], ['activity', 'Auditoría'], ['attempts', 'Intentos'], ['tasks', 'Tareas']] as const).map(([key, label]) =>
          <button key={key} aria-current={section === key ? 'page' : undefined} onClick={() => setSection(key)}>{label}</button>)}
      </nav>
      {section === 'steps' && <div className="automation-rows automation-steps">
        {item.steps.map(step => <button className="automation-row automation-row-link" key={step.node_id}
          onClick={() => setSelected({ kind: 'node', id: step.node_id })}>
          <span><strong>{item.graph.nodes.find(node => node.id === step.node_id)?.name}</strong><small>{step.attempts} intentos</small></span>{tag(step.state)}
        </button>)}
      </div>}
      {section === 'activity' && <div className="automation-rows" aria-label="Historial de auditoría">
        {item.activity.map(entry => <details className="automation-event" key={entry.id}><summary className="automation-row">
          <span><strong>{entry.action}</strong><small>{entry.node_id ?? 'Ejecución'} · {date(entry.occurred_at)}</small></span>
          <span>{entry.new_state && tag(entry.new_state)}<small>{entry.service ?? 'Persona autorizada'}</small></span>
        </summary><p>Actor {entry.actor_id ?? entry.service} · Correlación {entry.correlation_id}</p>
          {entry.causation_id && <p>Causa {entry.causation_id}</p>}<pre>{JSON.stringify(entry.metadata, null, 2)}</pre></details>)}
      </div>}
      {section === 'attempts' && <div className="automation-rows" aria-label="Historial de intentos">
        {item.attempts.map(attempt => <div className="automation-row" key={attempt.id}>
          <span><strong>{attempt.node_id} · Intento {attempt.number}</strong><small>{attempt.worker} · {date(attempt.started_at)}</small></span>
          <span>{tag(attempt.state)}{attempt.error && <small>{attempt.error}</small>}</span>
        </div>)}
      </div>}
      {section === 'tasks' && <div className="automation-rows">
        {!item.tasks.length && <p className="automation-empty">Esta ejecución todavía no tiene tareas humanas.</p>}
        {item.tasks.map(task => <div className="automation-row" key={task.id}>
          <span><strong>{task.invoice_number} · {task.node_id}</strong><small>{date(task.due_at)}</small></span>
          {tag(task.state)}{identity.permissions.includes('automation.tasks') &&
            <a className="button secondary" href={href('automation-task', task.id)}>Abrir tarea</a>}
        </div>)}
      </div>}
    </section>
  </div>
}

function ExecutionGraph({ item, selected, setSelected }: {
  item: ExecutionDetail; selected?: Selection; setSelected: (value?: Selection) => void
}) {
  const canvas = useRef<HTMLDivElement>(null)
  const statuses = Object.fromEntries(item.steps.map(step => [step.node_id, { code: step.state, label: states[step.state] ?? step.state }]))
  return <ReactFlowProvider><GraphCanvas graph={item.graph} selected={selected} readOnly busy={false}
    canvasRef={canvas} onSelect={setSelected} onConnect={() => {}} onNodesChange={() => {}} onEdgesChange={() => {}} statuses={statuses} />
  </ReactFlowProvider>
}

export function AutomationTask({ id, identity }: { id: string; identity: Identity }) {
  const query = useQuery(useCallback(() => automation.task(id), [id]), true)
  const invoiceId = query.value?.invoice_id
  const evidence = useQuery(useCallback(() => invoiceId ? ap.invoice(invoiceId) : Promise.resolve(undefined), [invoiceId]), true)
  const [reason, setReason] = useState('')
  const [failure, setFailure] = useState('')
  const [busy, setBusy] = useState(false)
  const key = useRef<{ input: string; key: string }>(undefined)
  if (!query.value) return query.error ? <ErrorNotice message={query.error} /> : <Loading>Cargando tarea…</Loading>
  const task = query.value
  const stale = !!evidence.value && (evidence.value.stale || evidence.value.invoice.version !== task.invoice_version
    || evidence.value.current_match?.id !== task.match_id)
  const canAct = task.state === 'OPEN' && !stale && !!evidence.value && Date.parse(task.due_at) >= Date.now()
    && (!task.claimed_by || task.claimed_by === identity.id)
  async function act(decision?: Decision) {
    setFailure(''); setBusy(true)
    const value = [task.version, decision, reason.trim()].join('|')
    if (key.current?.input !== value) key.current = { input: value, key: crypto.randomUUID() }
    try {
      if (decision) await automation.decide(task, decision, reason.trim(), key.current.key)
      else await automation.claim(task)
      query.refresh(); evidence.refresh()
    } catch (cause) { setFailure(errorMessage(cause)); query.refresh() } finally { setBusy(false) }
  }
  return <div className="page-stack automation-workspace">
    <a className="back-link" href={href('automation') + '&panel=tasks'}><ArrowLeft size={17} /> Tareas humanas</a>
    <div className="section-heading"><div><h1>Revisión de {task.invoice_number}</h1><p>{task.workflow_name}</p></div>{tag(task.state)}</div>
    {(failure || query.error || evidence.error) && <ErrorNotice message={failure || query.error || evidence.error} />}
    <div className="automation-two">
      <section className="automation-panel automation-pane">
        <h2><ClipboardCheck size={20} /> Evidencia de decisión</h2>
        <dl className="automation-facts">
          <div><dt>Factura</dt><dd><a href={href('invoice', task.invoice_id)}>{task.invoice_number}</a></dd></div>
          <div><dt>Versión de factura</dt><dd>{task.invoice_version}</dd></div>
          <div><dt>Conciliación</dt><dd>{evidence.value?.current_match?.status ?? 'Cargando'}</dd></div>
          <div><dt>Importe</dt><dd>{evidence.value ? evidence.value.invoice.currency + ' ' + evidence.value.invoice.total : '—'}</dd></div>
          <div><dt>Vencimiento</dt><dd>{date(task.due_at)}</dd></div><div><dt>Prioridad</dt><dd>{task.priority === 'HIGH' ? 'Alta' : 'Normal'}</dd></div>
        </dl>
        <a className="button secondary" href={href('execution', task.execution_id)}><History size={17} /> Ver ejecución y auditoría</a>
      </section>
      <section className="automation-panel automation-pane">
        <h2><CalendarClock size={20} /> Decisión financiera simulada</h2>
        {task.state === 'OPEN' && stale && <ErrorNotice message="La evidencia cambió. Revisá el expediente antes de continuar." />}
        {task.state === 'OPEN' ? <>
          <p>{task.claimed_by ? (task.claimed_by === identity.id ? 'Aceptaste esta tarea.' : 'Tarea aceptada por otra persona.') : 'Tarea disponible para revisión independiente.'}</p>
          {!task.claimed_by && <button className="button secondary" disabled={busy || !canAct} onClick={() => void act()}>Aceptar tarea</button>}
          <label>Comentario de decisión<textarea value={reason} rows={4} maxLength={500} onChange={e => setReason(e.target.value)} /></label>
          <div className="actions">
            <button className="button primary" disabled={busy || !canAct || !reason.trim()} onClick={() => void act('approve')}>Aprobar simulación</button>
            <button className="button danger" disabled={busy || !canAct || !reason.trim()} onClick={() => void act('reject')}>Rechazar</button>
            <button className="button secondary" disabled={busy || !canAct || !reason.trim()} onClick={() => void act('request_information')}>Pedir información</button>
          </div>
        </> : <p>{task.reason ?? 'Cierre registrado en la auditoría.'}</p>}
      </section>
    </div>
  </div>
}

export function AutomationIncident({ id, identity }: { id: string; identity: Identity }) {
  const query = useQuery(useCallback(() => automation.incident(id), [id]))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (!query.value) return query.error ? <ErrorNotice message={query.error} /> : <Loading>Cargando incidente…</Loading>
  const item = query.value
  return <div className="page-stack automation-workspace">
    <a className="back-link" href={href('automation') + '&panel=incidents'}><ArrowLeft size={17} /> Incidentes</a>
    <div className="section-heading"><div><h1>Incidente de automatización</h1><p>{item.workflow_name}</p></div>{tag(item.state)}</div>
    {(error || query.error) && <ErrorNotice message={error || query.error} />}
    <section className="automation-panel automation-pane">
      <h2><CircleAlert size={20} /> {item.code}</h2><p>{item.recommendation}</p>
      <dl className="automation-facts"><div><dt>Nodo</dt><dd>{item.node_id}</dd></div>
        <div><dt>Correlación</dt><dd>{item.correlation_id}</dd></div>
        <div><dt>Registrado</dt><dd>{date(item.occurred_at)}</dd></div>
        <div><dt>Revisado</dt><dd>{date(item.resolved_at)}</dd></div></dl>
      <div className="actions"><a className="button secondary" href={href('execution', item.execution_id)}>Ver intentos en ejecución</a>
        {item.state === 'OPEN' && identity.permissions.includes('automation.manage') &&
          <button className="button primary" disabled={busy} onClick={async () => {
            setBusy(true); setError('')
            try { await automation.acknowledge(id); query.refresh() } catch (cause) { setError(errorMessage(cause)) } finally { setBusy(false) }
          }}>Marcar revisado</button>}</div>
    </section>
  </div>
}
