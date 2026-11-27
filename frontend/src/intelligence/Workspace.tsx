import { Activity, BookOpen, BrainCircuit, ClipboardCheck, FileSearch, FlaskConical, Layers3, Link2, Shield, Wrench } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { errorMessage } from '../api'
import type { Identity } from '../enterprise/types'
import { href } from '../navigation'
import { ap } from '../payables/api'
import { ErrorNotice, Loading } from '../ui'
import { ai } from './api'
import type { Agent, Citation, Evaluation as EvaluationRecord, Policy, ReconciliationLine, Result, Retrieval } from './api'

const panels = [['capabilities', 'Capacidades'], ['agents', 'Agentes'], ['runs', 'Ejecuciones'], ['documents', 'Documentos'],
  ['knowledge', 'Conocimiento'], ['review', 'Revisión humana'], ['tools', 'Herramientas'], ['evaluation', 'Evaluación'],
  ['benchmark', 'Laboratorio'], ['runtime', 'Runtime']] as const
type Panel = typeof panels[number][0]
const labels: Record<string, string> = {
  MODEL_AVAILABLE: 'Modelo disponible', MODEL_UNAVAILABLE: 'Modelo no disponible', AI_RUNTIME_UNAVAILABLE: 'Inferencia deshabilitada',
  MODEL_TIMEOUT: 'Tiempo agotado', MODEL_EVALUATION_PENDING: 'Evaluación pendiente', MODEL_NO_GO: 'No apto',
  MODEL_GO_FOR_LIMITED_DEMO: 'Apto para demo limitada', MODEL_OUTPUT_INVALID: 'Salida inválida',
  QUEUED: 'En cola', RUNNING: 'En proceso', COMPLETED: 'Completada', WAITING_REVIEW: 'En revisión',
  ABSTAINED: 'Abstención', FAILED: 'Fallida', TIMED_OUT: 'Tiempo agotado', CANCELLED: 'Cancelada',
  SUPPORTED: 'Con evidencia verificada', INSUFFICIENT: 'Evidencia insuficiente', EXPIRED: 'Vigencia expirada',
  CONFLICT: 'Fuentes contradictorias', EVIDENCE_CHANGED: 'Evidencia actualizada', MODEL_ABSTAINED: 'El modelo se abstuvo',
  OPEN: 'Pendiente', APPROVED: 'Aprobada', REJECTED: 'Rechazada', CHANGES_REQUESTED: 'Cambios solicitados',
  GO_LIMITED: 'Apto para demo limitada', NO_GO: 'No apto', CONFIRMED: 'Confirmada', RETURNED: 'Devuelta',
  MATCH: 'Importes conciliados', MISMATCH: 'Diferencia de importes', INVALID: 'Datos inválidos',
  HISTORICAL_DEMO_ONLY: 'Muestra histórica limitada · generación bloqueada',
  DOMAIN_SUMMARY: 'Resumen determinista', GENERATION_VALIDATED: 'Generativa validada',
  GENERATION_REJECTED: 'Generativa rechazada', INSUFFICIENT_EVIDENCE: 'Evidencia insuficiente',
  HUMAN_REVIEW_REQUIRED: 'Revisión requerida', POLICY_NOT_FOUND: 'Política no encontrada',
  DOCUMENT_UNAVAILABLE: 'Campo o documento no disponible', MODEL_EVALUATION_CHANGED: 'La autorización de la capacidad cambió',
  EVALUATION_INCOMPLETE: 'Evaluación incompleta', INFERENCE_SAMPLE_ONLY: 'Muestra de inferencia',
  DETERMINISTIC_AVAILABLE: 'Operación disponible', RETRIEVAL_AVAILABLE: 'Evidencia disponible',
  GENERATIVE_EXPERIMENTAL: 'Experimental', GENERATIVE_NO_GO: 'Generación bloqueada',
  MEASURED_SYNTHETIC_NO_PROMOTION: 'Ensayo sintético',
}
const label = (id: string) => labels[id] ?? id
const date = (value: string | null) => value ? new Date(value).toLocaleString('es-CR') : '—'
const url = (panel: Panel) => href('intelligence') + '&panel=' + panel
const badge = (value: string) => <span className="intel-tag" data-state={value}>{label(value)}</span>

function useLoad<T>(request: () => Promise<T>, polling = false) {
  const [value, setValue] = useState<T>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const refresh = useCallback(() => setAttempt(n => n + 1), [])
  useEffect(() => {
    let alive = true
    let busy = false
    async function fetch() {
      if (busy || document.hidden) return
      busy = true
      try {
        const result = await request()
        if (alive) { setError(''); setValue(result) }
      } catch (cause) { if (alive) setError(errorMessage(cause)) } finally { busy = false }
    }
    void fetch()
    const timer = polling ? window.setInterval(() => void fetch(), 2200) : undefined
    const wake = () => { if (!document.hidden) void fetch() }
    document.addEventListener('visibilitychange', wake)
    return () => { alive = false; window.clearInterval(timer); document.removeEventListener('visibilitychange', wake) }
  }, [request, polling, attempt])
  return { value, error, refresh }
}

function Notice({ error, children }: { error?: string; children: ReactNode }) {
  return error ? <ErrorNotice message={error} /> : children
}

export function Intelligence({ identity }: { identity: Identity }) {
  const mayReview = identity.permissions.includes('ai.review')
  const mayReadDocuments = identity.permissions.includes('ap.read')
  const available = panels.filter(([part]) => (part !== 'review' || mayReview) && (part !== 'documents' || mayReadDocuments)
    && (part !== 'benchmark' || identity.permissions.includes('ai.operate')))
  const [panel, setPanel] = useState<Panel>(() => available.find(([key]) =>
    key === new URLSearchParams(location.search).get('panel'))?.[0] ?? 'agents')
  const health = useLoad(ai.health, true)
  return <div className="page-stack intel-workspace">
    <section className="intel-hero">
      <div><span><BrainCircuit size={18} /> {identity.organizations.find(item => item.id === identity.active_organization)?.name}</span>
        <h1>Centro de inteligencia local</h1>
        <p>Consultá disponibilidad operativa, evidencia y resultados de evaluación.</p>
      </div>
      {health.value && <aside>{badge(health.value.status)}<strong>{health.value.model}</strong>
        <small>{health.value.pending} en cola o en curso</small></aside>}
    </section>
    {health.error && <ErrorNotice message={health.error} />}
    <main className="intel-panel">
      <nav className="intel-tabs" aria-label="Inteligencia local">
        {available.map(([key, name]) => <button key={key} aria-current={panel === key ? 'page' : undefined}
          onClick={() => { setPanel(key); history.replaceState(null, '', url(key)) }}>{name}</button>)}
      </nav>
      {panel === 'capabilities' && <Capabilities />}
      {panel === 'agents' && <Agents />}
      {panel === 'benchmark' && <BenchmarkLab />}
      {panel === 'runs' && <RunList />}
      {panel === 'knowledge' && <Knowledge canWrite={identity.permissions.includes('ai.knowledge.manage')} />}
      {panel === 'documents' && <Documents canWrite={identity.permissions.includes('ap.write')} />}
      {panel === 'review' && <ReviewInbox />}
      {panel === 'tools' && <Tools />}
      {panel === 'evaluation' && <Evaluation />}
      {panel === 'runtime' && <Runtime />}
    </main>
  </div>
}

const needsQuestion = (agent: string, intent: string) => agent === 'policy' || agent === 'copilot' && intent === 'policy'
const needsResource = (agent: string, intent: string) => agent !== 'spend' && !needsQuestion(agent, intent)

function Capabilities() {
  const query = useLoad(ai.capabilities)
  const levels = [
    ['DETERMINISTIC', 'Operación empresarial'],
    ['EVIDENCE', 'Evidencia y recuperación'],
    ['GENERATIVE', 'Generación y laboratorio'],
  ] as const
  return <section className="intel-section"><h2><Layers3 size={20} /> Registro de capacidades</h2>
    <Notice error={query.error}>{query.value ? levels.map(([level, title]) => {
      const items = query.value?.filter(item => item.level === level) ?? []
      return items.length ? <section className="intel-section" key={level}><h3>{title}</h3>
        <div className="intel-rows">{items.map(item => <details className="intel-record" key={item.id}>
          <summary className="intel-row"><span><strong>{item.title}</strong><small>{item.scope}</small></span>{badge(item.state)}</summary>
          <div className="intel-result">
            {item.blocked_reason && <p>{item.blocked_reason}</p>}
            <p>Versión {item.version} · {item.implementation} · {label(item.evaluation)}</p>
            <p>{item.permissions.join(' · ')}</p>
            {item.model && <p>{item.model} · {label(item.last_result ?? 'EVALUATION_INCOMPLETE')}</p>}
            <small>{item.dependencies.join(' · ')} · {item.evidence}</small>
          </div>
        </details>)}</div>
      </section> : null
    }) : <Loading>Cargando capacidades…</Loading>}</Notice>
  </section>
}

const variantNames = { A: 'Selección libre', B: 'Selección restringida', C: 'Interpretación de evidencia', D: 'Reglas del fixture' }
function BenchmarkLab() {
  const query = useLoad(ai.benchmark)
  const benchmark = query.value
  return <section className="intel-section"><h2><FlaskConical size={20} /> Laboratorio de modelos</h2>
    <Notice error={query.error}>{benchmark ? <>
      {badge(benchmark.state)}
      {benchmark.dataset && <p>{benchmark.dataset} · SHA-256 {benchmark.dataset_hash}</p>}
      {benchmark.rows.length > 0 && <div className="intel-table" tabIndex={0} role="region" aria-label="Comparación de modelos">
        <table><thead><tr><th>Modelo</th><th>Variante</th><th>Exactas</th><th>Abstención</th>
          <th>Latencia mediana</th><th>Intentos</th></tr></thead>
          <tbody>{benchmark.rows.map(row => <tr key={row.model + row.variant}>
            <th scope="row">{row.model}</th><td>{variantNames[row.variant]}</td>
            <td>{row.correct} / {row.positive}</td><td>{row.abstained} / {row.negative}</td>
            <td>{row.median_ms === null ? '—' : row.median_ms + ' ms'}</td><td>{row.variant === 'D' ? 'Reglas locales' : row.attempted + ' / ' + row.cases}</td>
          </tr>)}</tbody></table>
      </div>}
      {benchmark.limits.map(limit => <p key={limit}>{limit}</p>)}
      {!!benchmark.agent_results.length && <details><summary>Interpretación por agente</summary>
        <div className="intel-table" tabIndex={0} role="region" aria-label="Evaluación por agente">
          <table><thead><tr><th>Agente</th><th>Modelo</th><th>Evidencia exacta</th><th>Abstención</th></tr></thead>
            <tbody>{benchmark.agent_results.map(row => <tr key={row.model + row.agent}>
              <th scope="row">{row.agent}</th><td>{row.model}</td><td>{row.correct} / {row.positive}</td>
              <td>{row.abstained} / {row.negative}</td></tr>)}</tbody>
          </table>
        </div>
      </details>}
      {benchmark.rows.length > 0 && <details><summary>Resultados por tarea y errores</summary>
        <pre>{JSON.stringify(benchmark.rows, null, 2)}</pre></details>}
    </> : <Loading>Cargando benchmark…</Loading>}</Notice>
  </section>
}

function Agents() {
  const { value, error } = useLoad(ai.agents)
  const [selected, setSelected] = useState<Agent>()
  const [resource, setResource] = useState('')
  const [intent, setIntent] = useState('order')
  const [question, setQuestion] = useState('')
  const [failure, setFailure] = useState('')
  const [busy, setBusy] = useState(false)
  const key = useRef<{ input: string; token: string }>(undefined)
  async function start(event: FormEvent) {
    event.preventDefault()
    if (!selected) return
    setBusy(true); setFailure('')
    const body = { agent: selected.agent, resource_id: needsResource(selected.agent, intent) ? resource.trim() : null,
      question: question.trim(), intent: selected.agent === 'copilot' ? intent : null }
    const input = JSON.stringify(body)
    if (key.current?.input !== input) key.current = { input, token: crypto.randomUUID() }
    try {
      const result = await ai.start(body, key.current.token)
      location.assign(href('ai-run', result.id))
    } catch (cause) { setFailure(errorMessage(cause)) } finally { setBusy(false) }
  }
  return <section className="intel-section"><h2><Layers3 size={20} /> Catálogo de agentes</h2>
    <Notice error={error}>{value ? <div className="intel-agents">
      {value.map(item => <button key={item.agent} className="intel-card" aria-pressed={selected?.agent === item.agent}
        onClick={() => { setSelected(item); setFailure(''); setQuestion(''); setResource('') }}>
        <strong>{item.title}</strong><small>{item.description}</small>{badge('GENERATIVE_NO_GO')}
      </button>)}
    </div> : <Loading>Cargando catálogo…</Loading>}</Notice>
    {selected && <form className="intel-form" onSubmit={event => void start(event)} aria-label="Nueva investigación">
      <h3>{selected.title}</h3><p>{selected.tools.join(' · ')}</p>
      <p>La investigación usa evidencia autorizada del dominio.</p>
      {selected.agent === 'copilot' && <label>Ámbito
        <select value={intent} onChange={event => setIntent(event.target.value)}>
          {[['order', 'Orden'], ['request', 'Solicitud'], ['policy', 'Políticas'], ['reconciliation', 'Conciliación'],
            ['supplier', 'Proveedor'], ['budget', 'Presupuesto']].map(([id, title]) => <option key={id} value={id}>{title}</option>)}
        </select></label>}
      {needsResource(selected.agent, intent) && <label>Identificador del expediente
        <input value={resource} onChange={e => setResource(e.target.value)} maxLength={36}
          pattern="[0-9a-fA-F-]{36}" required /></label>}
      <label>{selected.agent === 'document' ? 'Campo de extracción (opcional)' : 'Pregunta'}
        <textarea maxLength={600} rows={3} value={question} onChange={e => setQuestion(e.target.value)}
          required={needsQuestion(selected.agent, intent)} /></label>
      {(selected.agent === 'policy' || (selected.agent === 'copilot' && intent === 'policy')) &&
        <small>Usá un código de política, un término o una frase del tema.</small>}
      {failure && <ErrorNotice message={failure} />}
      <div className="actions"><button className="button primary" disabled={busy}>Iniciar investigación</button></div>
    </form>}
  </section>
}

function RunList() {
  const [offset, setOffset] = useState(0)
  const [state, setState] = useState('')
  const query = useLoad(useCallback(() => ai.runs(offset, state), [offset, state]), true)
  return <section className="intel-section"><h2><Activity size={20} /> Ejecuciones</h2>
    <label>Estado de actividad
      <select value={state} onChange={event => { setState(event.target.value); setOffset(0) }}>
        <option value="">Todos</option>
        <option value="COMPLETED">Completadas</option>
        <option value="ABSTAINED">Abstenciones</option>
        <option value="FAILED">Fallidas o rechazadas</option>
        <option value="WAITING_REVIEW">En revisión</option>
      </select>
    </label>
    <Notice error={query.error}>{query.value ? <>
      <div className="intel-rows">{query.value.items.length ? query.value.items.map(item =>
        <a className="intel-row" key={item.id} href={href('ai-run', item.id)}>
          <span><strong>{item.agent}</strong><small>{date(item.created_at)} · {item.resource_id ?? 'Consulta de organización'}</small></span>{badge(item.state)}
        </a>) : <p>No hay investigaciones registradas para esta cuenta.</p>}</div>
      <div className="actions"><button className="button secondary" disabled={!offset} onClick={() => setOffset(offset-15)}>Anterior</button>
        <button className="button secondary" disabled={query.value.next_offset === null}
          onClick={() => setOffset(query.value?.next_offset ?? 0)}>Siguiente</button></div>
    </> : <Loading>Cargando ejecuciones…</Loading>}</Notice>
  </section>
}

function Resource({ citation }: { citation: Citation }) {
  const routes = { document: 'ai-document', invoice: 'invoice', order: 'order', rfq: 'rfq', request: 'request',
    supplier: 'supplier', exceptions: 'invoice-exception' } as const
  if (citation.kind in routes) return <a href={href(routes[citation.kind as keyof typeof routes], citation.resource_id)}>Abrir expediente</a>
  if (citation.kind === 'budget' || citation.kind === 'spend') return <a href={href('budgets')}>Consultar presupuestos</a>
  return null
}

function Citations({ list }: { list: Citation[] }) {
  const [opened, setOpened] = useState<Citation>()
  const [failure, setFailure] = useState('')
  async function inspect(citation: Citation) {
    setFailure(''); setOpened(undefined)
    try { setOpened(citation.kind === 'policy' ? await ai.passage(citation.id) : citation) }
    catch (cause) { setFailure(errorMessage(cause)) }
  }
  return <div className="intel-citations">
    {list.map(citation => <button className="intel-row" key={citation.id} onClick={() => void inspect(citation)}>
      <span><strong><Link2 size={15} /> {citation.title}</strong><small>Revisión {citation.revision}
        {citation.page ? ' · Página ' + citation.page : ''}</small></span><span>Abrir cita</span>
    </button>)}
    {failure && <ErrorNotice message={failure} />}
    {opened && <section className="intel-inspector" aria-label="Inspector de citas">
      <h3>{opened.title}</h3><blockquote>{opened.passage}</blockquote>
      <small>Referencia {opened.id} · SHA-256 {opened.digest}</small><Resource citation={opened} />
      <button className="button secondary" onClick={() => setOpened(undefined)}>Cerrar cita</button>
    </section>}
  </div>
}

function Knowledge({ canWrite }: { canWrite: boolean }) {
  const items = useLoad(ai.policies)
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<Retrieval>()
  const [error, setError] = useState('')
  const [edit, setEdit] = useState<Policy | null | undefined>()
  async function search(event: FormEvent) {
    event.preventDefault(); setError(''); setResult(undefined)
    try { setResult(await ai.search(question.trim())) } catch (cause) { setError(errorMessage(cause)) }
  }
  return <section className="intel-section"><div className="intel-heading"><h2><BookOpen size={20} /> Centro de conocimiento</h2>
    {canWrite && <button className="button secondary" onClick={() => setEdit(null)}>Nueva política</button>}</div>
    <form className="actions intel-search" onSubmit={event => void search(event)}>
      <label>Buscar políticas y procedimientos<input value={question} onChange={e => setQuestion(e.target.value)}
        maxLength={600} required /></label><button className="button primary">Buscar evidencia</button>
    </form>
    {error && <ErrorNotice message={error} />}
    {result && <div className="intel-result">{badge(result.state)}<Citations list={result.evidence} /></div>}
    {edit !== undefined && <PolicyForm key={edit?.id ?? 'new'} item={edit} close={() => setEdit(undefined)}
      saved={() => { setEdit(undefined); items.refresh() }} />}
    <Notice error={items.error}>{items.value ? <div className="intel-rows">
      {items.value.items.map(item => <div key={item.id} className="intel-row">
        <span><strong>{item.title}</strong><small>{item.code} · Revisión {item.revision} · {item.valid_from}</small></span>
        {canWrite && <button className="button secondary" onClick={() => setEdit(item)}>Nueva revisión</button>}
      </div>)}
      {!items.value.items.length && <p>No hay políticas publicadas en el ámbito actual.</p>}
    </div> : <Loading>Cargando políticas…</Loading>}</Notice>
  </section>
}

function PolicyForm({ item, close, saved }: { item: Policy | null; close: () => void; saved: () => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true); setError('')
    try {
      await ai.savePolicy({ revision: item?.revision ?? 0, code: String(form.get('code')).toUpperCase(), title: form.get('title'),
        scope: form.get('scope'), valid_from: form.get('from'), valid_until: form.get('until') || null,
        passages: [{ heading: form.get('heading'), body: form.get('passage') }] })
      saved()
    } catch (cause) { setError(errorMessage(cause)) } finally { setBusy(false) }
  }
  return <form className="intel-form" onSubmit={event => void publish(event)}>
    <h3>{item ? 'Nueva revisión de ' + item.code : 'Publicar política'}</h3>
    <div className="intel-fields">
      <label>Código<input name="code" maxLength={48} defaultValue={item?.code} readOnly={!!item} required /></label>
      <label>Título<input name="title" defaultValue={item?.title} maxLength={120} required /></label>
      <label>Ámbito<select name="scope" defaultValue={item?.scope}><option value="INTERNAL">Interno</option><option value="COMPLIANCE">Cumplimiento</option></select></label>
      <label>Vigente desde<input name="from" type="date" required /></label>
      <label>Vigente hasta<input name="until" type="date" /></label>
      <label>Título del pasaje<input name="heading" maxLength={120} required /></label>
    </div>
    <label>Pasaje<textarea name="passage" rows={5} maxLength={2000} required /></label>
    {error && <ErrorNotice message={error} />}
    <div className="actions"><button className="button primary" disabled={busy}>Publicar política</button>
      <button type="button" className="button secondary" onClick={close}>Cerrar</button></div>
  </form>
}

function Documents({ canWrite }: { canWrite: boolean }) {
  const query = useLoad(useCallback(() => ap.documents(0), []))
  return <section className="intel-section"><div className="intel-heading"><h2><FileSearch size={20} /> Inteligencia documental</h2>
    <a className="button secondary" href={href('documents')}>{canWrite ? 'Incorporar y extraer documento' : 'Abrir centro documental'}</a>
  </div>
  <Notice error={query.error}>{query.value ? <div className="intel-rows">{query.value.items.length ? query.value.items.map(doc =>
    <a className="intel-row" key={doc.id} href={href('ai-document', doc.id)}>
      <span><strong>{doc.original_name}</strong><small>{doc.kind} · {doc.size} bytes · v{doc.version}</small></span>{badge(doc.status)}
    </a>) : <p>Incorporá un documento autorizado para inspeccionar su extracción.</p>}</div> : <Loading>Cargando documentos…</Loading>}</Notice>
  </section>
}

function ReviewInbox() {
  const query = useLoad(ai.proposals, true)
  return <section className="intel-section"><h2><ClipboardCheck size={20} /> Propuestas para revisión</h2>
    <Notice error={query.error}>{query.value ? <div className="intel-rows">
      {query.value.items.map(item => <a className="intel-row" key={item.id} href={href('ai-run', item.run_id)}>
        <span><strong>Propuesta de conciliación · v{item.resource_version}</strong><small>{item.resource_id} · {date(item.expires_at)}</small></span>{badge(item.state)}
      </a>)}
      {!query.value.items.length && <p>No hay propuestas en esta organización.</p>}
    </div> : <Loading>Cargando propuestas…</Loading>}</Notice>
  </section>
}

function Tools() {
  const query = useLoad(ai.tools)
  return <section className="intel-section"><h2><Wrench size={20} /> Herramientas de lectura</h2>
    <p>El servidor MCP local usa stdio y una autorización temporal acotada a una herramienta y un alcance.</p>
    <Notice error={query.error}>{query.value ? <div className="intel-rows">{query.value.map(item =>
      <div className="intel-row" key={item.name}>
        <span><strong>{item.name}</strong><small>{item.description}</small>
          <small>{item.resource_kind} · {item.authorized_agents.join(', ')} · v{item.version}</small></span>
        <span><strong>{item.permission}</strong><small>{item.timeout_ms} ms por sentencia · hasta {item.max_references} citas</small></span>
      </div>)}</div> : <Loading>Cargando herramientas…</Loading>}</Notice>
  </section>
}

function fraction(value: unknown) {
  if (!value || typeof value !== 'object' || !('correct' in value) || !('cases' in value) ||
      typeof value.correct !== 'number' || typeof value.cases !== 'number' || !value.cases) return '—'
  return value.correct + ' / ' + value.cases
}

function Evaluation() {
  const query = useLoad(ai.evaluations)
  const records = query.value?.items ?? []
  const grouped = new Map<string, EvaluationRecord[]>()
  for (const record of records) grouped.set(record.agent, [...(grouped.get(record.agent) ?? []), record])
  return <section className="intel-section"><h2><FlaskConical size={20} /> Evaluación de IA</h2>
    <Notice error={query.error}>{query.value ? <>
      {records.length ? <div className="intel-table" tabIndex={0} role="region" aria-label="Comparación de evaluaciones">
        <table><thead><tr><th>Agente</th><th>Histórico · selección global</th><th>Independiente · respondibles</th>
          <th>Abstención independiente</th><th>Dictamen independiente</th></tr></thead>
          <tbody>{[...grouped].map(([agent, entries]) => {
            const historical = entries.find(item => item.metrics.scope === 'Selección sintética de evidencia')
            const current = entries.find(item => item.metrics.evaluation_scope === 'inference_only')
            return <tr key={agent}><th scope="row">{agent}</th>
              <td>{fraction(historical?.metrics)}</td><td>{fraction(current?.metrics.answered)}</td>
              <td>{fraction(current?.metrics.abstention)}</td>
              <td>{current ? badge(String(current.metrics.sample_verdict)) : badge('EVALUATION_INCOMPLETE')}</td></tr>
          })}</tbody>
        </table>
      </div> : <p>La organización todavía no tiene evaluaciones registradas.</p>}
      <div className="intel-rows">{records.map(item => <details key={item.id} className="intel-record">
        <summary className="intel-row"><span><strong>{item.agent} · {item.model}</strong>
          <small>{String(item.metrics.dataset_label ?? 'Selección histórica')} · {date(item.created_at)}</small></span>
          {badge(item.metrics.evaluation_scope === 'inference_only' ? String(item.metrics.sample_verdict)
            : item.verdict === 'GO_LIMITED' ? 'HISTORICAL_DEMO_ONLY' : item.verdict)}</summary>
        <pre>{JSON.stringify(item.metrics, null, 2)}</pre><small>Conjunto SHA-256 {item.dataset_hash}</small>
      </details>)}</div>
    </> : <Loading>Cargando evaluaciones…</Loading>}</Notice>
  </section>
}

function Runtime() {
  const query = useLoad(ai.health, true)
  return <section className="intel-section"><h2><Shield size={20} /> Runtime y salud</h2>
    <Notice error={query.error}>{query.value ? <div className="intel-fields intel-status">
      <div><strong>Estado</strong>{badge(query.value.status)}</div>
      <div><strong>Modelo</strong><span>{query.value.model}</span></div>
      <div><strong>Versión de Ollama</strong><span>{query.value.runtime_version ?? '—'}</span></div>
      <div><strong>Contexto</strong><span>{query.value.context} tokens</span></div>
      <div><strong>Última comprobación</strong><span>{date(query.value.checked_at)}</span></div>
      <div><strong>Latencia de comprobación</strong><span>{query.value.latency_ms === null ? '—' : query.value.latency_ms + ' ms'}</span></div>
      <div><strong>VRAM observada</strong><span>{query.value.gpu_bytes === null ? 'Sin observación' : query.value.gpu_bytes + ' bytes'}</span></div>
      <div><strong>Digest</strong><span>{query.value.digest ?? '—'}</span></div>
    </div> : <Loading>Consultando el runtime…</Loading>}</Notice>
  </section>
}

function ReconciliationEvidence({ result }: { result: Result }) {
  const facts = result.facts
  if (!facts.invoice_id || !facts.order_id) return null
  const lines = Array.isArray(facts.lines) ? facts.lines as ReconciliationLine[] : []
  return <section className="intel-result intel-section" aria-label="Conciliación oficial">
    <h3>Conciliación oficial</h3>
    <p>Orden {String(facts.order_number)} · Factura {String(facts.invoice_number)}</p>
    <p>Estado {String(facts.invoice_status)} · Motor {String(facts.reconciliation ?? 'Sin resultado')} · Total {String(facts.invoice_total)} {String(facts.currency)}</p>
    {Array.isArray(facts.issue_codes) && facts.issue_codes.length > 0 && <p>Excepciones {facts.issue_codes.join(' · ')}</p>}
    {facts.related != null && <details><summary>Solicitud, proveedor, recepciones y política</summary>
      <pre>{JSON.stringify({
        solicitud_y_proveedor: facts.related, recepciones: facts.receipts, documento: facts.document_status,
        política_aplicada: facts.matching_policy_applied, política_vigente: facts.matching_policy_current,
        diferencias: facts.differences, toleradas: facts.tolerated_differences,
      }, null, 2)}</pre></details>}
    {!!lines.length && <div className="intel-table" tabIndex={0} role="region" aria-label="Cantidades e importes oficiales">
      <table><thead><tr><th>Línea</th><th>Unidad</th><th>Ordenada</th><th>Facturada</th><th>Aceptada</th>
        <th>Disponible</th><th>Faltante</th><th>Importe</th><th>Esperado</th></tr></thead>
        <tbody>{lines.map(line => <tr key={line.position}><th scope="row">{line.position}</th><td>{line.unit}</td>
          <td>{line.ordered}</td><td>{line.invoiced}</td><td>{line.received}</td><td>{line.available}</td>
          <td><strong>{line.missing}</strong></td><td>{line.invoice_total} {String(facts.currency)}</td>
          <td>{line.expected_total ? line.expected_total + ' ' + String(facts.order_currency ?? facts.currency) : '—'}</td></tr>)}</tbody>
      </table>
    </div>}
  </section>
}

export function IntelligenceRun({ id, identity }: { id: string; identity: Identity }) {
  const query = useLoad(useCallback(() => ai.run(id), [id]), true)
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const key = useRef<{ input: string; value: string }>(undefined)
  const item = query.value
  if (!item) return <Notice error={query.error}><Loading>Cargando investigación…</Loading></Notice>
  const proposal = item.proposal
  const mayReview = proposal && proposal.requester !== identity.id && identity.permissions.includes('ai.review')
  const canCancel = ['QUEUED', 'RUNNING'].includes(item.state)
    && (item.actor_id === identity.id || identity.permissions.includes('ai.operate'))
  const active = proposal?.state === 'OPEN' && item.result?.outcome === 'SUPPORTED' && Date.parse(proposal.expires_at) > Date.now()
  async function decide(state: string) {
    if (!proposal) return
    setError(''); setBusy(true)
    const input = state + proposal.version + reason.trim()
    if (key.current?.input !== input) key.current = { input, value: crypto.randomUUID() }
    try { await ai.decide(proposal, state, reason.trim(), key.current.value); query.refresh() }
    catch (cause) { setError(errorMessage(cause)); query.refresh() } finally { setBusy(false) }
  }
  return <div className="page-stack intel-workspace">
    <a className="back-link" href={url('runs')}>← Ejecuciones</a>
    <div className="intel-heading"><div><h1>Investigación · {item.agent}</h1><p>Correlación {item.correlation_id}</p></div>{badge(item.state)}</div>
    {(error || query.error) && <ErrorNotice message={error || query.error} />}
    {item.error && <ErrorNotice message={label(item.error)} />}
    <div className="intel-split">
      <section className="intel-panel intel-section"><h2>Resultado y evidencia</h2>
        {item.result ? <>
          {badge(item.result.outcome)}<p>{label(item.result.origin ?? (item.result.authority === 'DOMAIN'
            ? 'DOMAIN_SUMMARY' : 'GENERATION_VALIDATED'))}</p>
          {item.result.origin === 'GENERATION_REJECTED' && <p>Se muestra el resumen determinista del expediente.</p>}
          <p>{label(item.result.model_evaluation)}{item.latency_ms ? ' · ' + item.latency_ms + ' ms' : ''}</p>
          {(item.result.limitations ?? []).map(limit => <p key={limit}>{limit}</p>)}
          <ReconciliationEvidence result={item.result} />
          <Citations list={item.result.citations} />
          {!!item.result.claims?.length && <details><summary>Valores y referencias</summary>
            <ul>{item.result.claims.map(value => <li key={value.name + value.citation_id}>
              {value.name} · {value.value} {value.unit ?? value.currency ?? ''} · {item.result?.citations.find(cite => cite.id === value.citation_id)?.title}
            </li>)}</ul>
          </details>}
          {!!Object.keys(item.result.facts).length && <details><summary>Datos estructurados del expediente</summary>
            <pre>{JSON.stringify(item.result.facts, null, 2)}</pre></details>}
        </> : <p>La ejecución aún no tiene un resultado disponible.</p>}
        {canCancel && <button className="button danger" disabled={busy} onClick={async () => {
          setError(''); setBusy(true)
          try { await ai.cancel(id); query.refresh() } catch (cause) { setError(errorMessage(cause)) } finally { setBusy(false) }
        }}>Cancelar investigación</button>}
      </section>
      <section className="intel-panel intel-section"><h2>Actividad persistida</h2>
        <ol className="intel-timeline">{item.events.map(event => <li key={event.id}>
          <strong>{event.action}</strong><small>{date(event.occurred_at)} · {event.service ? 'Worker' : 'Persona autorizada'}</small>
          <details><summary>Datos registrados</summary><pre>{JSON.stringify(event.detail, null, 2)}</pre></details>
        </li>)}</ol>
      </section>
    </div>
    {proposal && <section className="intel-panel intel-section"><div className="intel-heading">
      <h2><ClipboardCheck size={19} /> Propuesta de tratamiento</h2>{badge(proposal.state)}</div>
      <p>Versión del expediente {proposal.resource_version} · Vence {date(proposal.expires_at)}</p>
      <small>{proposal.digest}</small>
      {proposal.reason && <p>{proposal.reason}</p>}
      {mayReview && active && <><label>Justificación de revisión<textarea value={reason} onChange={e => setReason(e.target.value)}
        maxLength={500} rows={3} /></label><div className="actions">
        <button className="button primary" disabled={busy || !reason.trim()} onClick={() => void decide('APPROVED')}>Aprobar recomendación</button>
        <button className="button danger" disabled={busy || !reason.trim()} onClick={() => void decide('REJECTED')}>Rechazar</button>
        <button className="button secondary" disabled={busy || !reason.trim()} onClick={() => void decide('CHANGES_REQUESTED')}>Solicitar cambios</button>
      </div></>}
    </section>}
  </div>
}

export function IntelligenceDocument({ id, identity }: { id: string; identity: Identity }) {
  const query = useLoad(useCallback(() => ai.document(id), [id]))
  const [corrections, setCorrections] = useState<Record<string, string>>({})
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const key = useRef<{ input: string; value: string }>(undefined)
  const item = query.value
  if (!item) return <Notice error={query.error}><Loading>Cargando evidencia documental…</Loading></Notice>
  async function submit(state: string) {
    if (!item?.extraction) return
    setBusy(true); setError('')
    const body = { document_version: item.document.version, extraction_version: item.extraction.document_version,
      corrections: Object.entries(corrections).filter(([, value]) => value.trim()).map(([field, value]) => ({ field, value })),
      reason: reason.trim(), state }
    const input = JSON.stringify(body)
    if (key.current?.input !== input) key.current = { input, value: crypto.randomUUID() }
    try { await ai.reviewDocument(id, body, key.current.value); query.refresh() }
    catch (cause) { setError(errorMessage(cause)) } finally { setBusy(false) }
  }
  const canReview = identity.permissions.includes('ap.write') && !!item.extraction && !item.review
  return <div className="page-stack intel-workspace">
    <a className="back-link" href={url('documents')}>← Inteligencia documental</a>
    <div className="intel-heading"><div><h1>{item.document.original_name}</h1><p>Documento v{item.document.version} · {item.extraction?.method ?? 'Extracción pendiente'}</p></div>{badge(item.financial.state)}</div>
    {(error || query.error) && <ErrorNotice message={error || query.error} />}
    <div className="intel-split">
      <section className="intel-panel intel-section"><h2>Original y procedencia</h2>
        <p>SHA-256 <code>{item.document.sha256}</code></p>
        <button className="button secondary" onClick={() => void ap.download(item.document).catch(cause => setError(errorMessage(cause)))}>Descargar original autorizado</button>
        {item.extraction?.result.pages.map((body, index) => <details key={index}><summary>Página {index+1}</summary><pre>{body}</pre></details>)}
        {item.financial.computed && <p>Total calculado {item.financial.computed} · Total declarado {item.financial.reported}</p>}
        {item.extraction?.result.issues.length ? <ul>{item.extraction.result.issues.map(issue => <li key={issue}>{issue}</li>)}</ul> : null}
      </section>
      <section className="intel-panel intel-section"><h2>Campos extraídos</h2>
        {item.extraction ? <div className="intel-document-fields">{item.extraction.result.fields.map((field, index) =>
          <div className="intel-field" key={field.field + index}>
            <strong>{field.field}</strong><span>{field.normalized}</span><small>{field.page ? 'Página ' + field.page + ' · ' : ''}{field.fragment}</small>
            {canReview && <label>Valor corregido · {field.field}<input value={corrections[field.field] ?? ''}
              maxLength={500} onChange={event => setCorrections(data => ({ ...data, [field.field]: event.target.value }))} /></label>}
          </div>)}</div> : <p>El original todavía requiere extracción en el centro documental.</p>}
      </section>
    </div>
    <section className="intel-panel intel-section"><h2>Revisión de la extracción</h2>
      {item.review ? <>{badge(item.review.state)}<p>{item.review.reason}</p>
        <ul>{item.review.overrides.map(field => <li key={field.field}>{field.field} · {field.value}</li>)}</ul></>
      : canReview ? <><label>Motivo de revisión<textarea value={reason} rows={3} maxLength={500}
        onChange={e => setReason(e.target.value)} /></label><div className="actions">
        <button className="button primary" disabled={busy || !reason.trim()} onClick={() => void submit('CONFIRMED')}>Confirmar extracción</button>
        <button className="button secondary" disabled={busy || !reason.trim()} onClick={() => void submit('RETURNED')}>Devolver extracción</button>
      </div></> : <p>La revisión requiere una extracción disponible y un rol autorizado.</p>}
    </section>
  </div>
}
