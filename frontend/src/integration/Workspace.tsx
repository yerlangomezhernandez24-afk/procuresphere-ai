import { Activity, ArrowDownToLine, Boxes, CircleAlert, FileJson, GitBranch, Link2, Plug, ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { errorMessage } from '../api'
import type { Identity } from '../enterprise/types'
import { href } from '../navigation'
import { ErrorNotice, Loading } from '../ui'
import { download, get, list, post, postFile } from './api'
import type { ListResponse, Row, Rule, Schema } from './api'
import './styles.css'

const panels = [['overview','Resumen'],['connectors','Conectores'],['contracts','Contratos y mapeo'],
  ['outbox','Outbox'],['inbox','Inbox'],['dead','DLQ'],['trace','Trazas'],['sandbox','ERP sandbox'],
  ['retention','Retención']] as const
type Panel = typeof panels[number][0]
type Column = [string, string, ((row: Row) => ReactNode)?]
const states: Record<string,string> = { DRAFT:'Borrador', ACTIVE:'Activo', PAUSED:'En pausa', ARCHIVED:'Archivado',
  PENDING:'Pendiente', LEASED:'Asignado', RETRY:'Reintento', DEAD:'Revisión DLQ', ACKNOWLEDGED:'Reconocido',
  DELIVERED:'Entregado', IN_REVIEW:'Por revisar', APPLIED:'Aplicado', REJECTED:'Rechazado',
  UNAVAILABLE:'Sin conexión', OK:'Verificado', LEASE_EXPIRED:'Lease vencido' }
const show = (value: unknown): string => value == null || value === '' ? '—' : typeof value === 'boolean' ? (value ? 'Sí' : 'No')
  : typeof value === 'object' ? JSON.stringify(value) : String(value)
const stamp = (value: unknown) => value ? new Date(String(value)).toLocaleString('es-CR',{ timeZone:'UTC' }) + ' UTC' : '—'
const id = (value: Row) => String(value.id)
const chip = (value: unknown) => <span className="ih-chip" data-state={String(value)}>{states[String(value)] ?? show(value)}</span>
const iso = () => new Date().toISOString()

function useQuery<T>(path: string | null, revision = 0) {
  const [state,setState] = useState<{ path: string; data?: T; error?: string }>()
  useEffect(() => {
    let active = true
    if (path) get<T>(path).then(data=>{if (active) setState({path,data})},cause=>{if (active) setState({path,error:errorMessage(cause)})})
    return () => { active = false }
  },[path,revision])
  return state?.path === path ? state : undefined
}
function useAction(refresh?: () => void) {
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  async function send<T>(path: string, body: unknown, raw = false) {
    setBusy(true);setError('')
    try {
      const value = await (raw ? postFile<T>(path,String(body)) : post<T>(path,body))
      refresh?.()
      return value
    } catch (cause) { setError(errorMessage(cause));return undefined }
    finally { setBusy(false) }
  }
  return {busy,error,send}
}

function Load<T>({ state, children }: { state?: { data?: T; error?: string }; children: (value: T) => ReactNode }) {
  if (state?.error) return <ErrorNotice message={state.error} />
  return state?.data !== undefined ? children(state.data) : <Loading>Consultando el Hub…</Loading>
}
function Section({ title, icon, children }: { title: string; icon?: ReactNode; children: ReactNode }) {
  return <section className="ih-panel"><h2>{icon}{title}</h2>{children}</section>
}
function Table({ name, data, columns }: { name:string; data:Row[]; columns:Column[] }) {
  return <section className="ih-table-section"><h3>{name}</h3>
    {data.length ? <div className="ih-table" role="region" aria-label={name} tabIndex={0}>
      <table><thead><tr>{columns.map(([key,title])=><th key={key} scope="col">{title}</th>)}</tr></thead>
        <tbody>{data.map((row,index)=><tr key={String(row.id ?? row.number ?? index)}>{columns.map(([key,,format])=>
          <td key={key}>{format ? format(row) : show(row[key])}</td>)}</tr>)}</tbody></table></div>
      : <p className="ih-empty">Sin registros para este filtro.</p>}</section>
}
function Json({ value }: { value: unknown }) { return <pre className="ih-json">{JSON.stringify(value,null,2)}</pre> }

export function IntegrationHub({ identity }: { identity: Identity }) {
  const full = identity.permissions.includes('integration.read')
  const manage = identity.permissions.includes('integration.manage')
  const correctionReview = identity.permissions.includes('integration.correction.review')
  const receive = identity.permissions.includes('integration.receipt')
  const org = identity.organizations.find(item=>item.id === identity.active_organization)
  const query = new URLSearchParams(location.search)
  const [panel,setPanel] = useState<Panel>(()=>full ? panels.find(([key])=>query.get('panel')===key)?.[0] ?? 'overview' : 'inbox')
  const [trace,setTrace] = useState(query.get('correlation') ?? '')
  const [revision,update] = useState(0)
  const refresh = () => update(n=>n+1)
  const connections = useQuery<Row[]>(full ? '/connectors' : null,revision)
  const schemas = useQuery<Schema>(full ? '/schemas' : null)
  function select(next: Panel, correlation = trace) {
    setPanel(next);setTrace(correlation)
    const url = new URLSearchParams({view:'integration',panel:next})
    if (correlation && next === 'trace') url.set('correlation',correlation)
    history.replaceState(null,'','/?'+url)
  }
  return <div className="page-stack ih">
    <header className="ih-hero"><div><Plug size={19}/> {org?.name ?? 'Organización activa'}</div>
      <h1>Integration Hub</h1><p>Conectores locales, entregas persistentes y recepciones con revisión humana.</p>
      <small><ShieldCheck size={16}/> Entorno de ensayo · ERP genérico</small></header>
    <nav aria-label="Integration Hub" className="ih-tabs">{panels.filter(([key])=>full || key==='inbox').map(([key,label])=>
      <button key={key} onClick={()=>select(key)} aria-current={panel===key?'page':undefined}>{label}</button>)}</nav>
    <div className="ih-body">
      <div className="ih-crumb"><span>Interoperabilidad</span> <span aria-hidden="true">›</span> <strong>{panels.find(([key])=>key===panel)?.[1]}</strong></div>
      {panel === 'overview' && <Overview revision={revision} refresh={refresh} />}
      {panel === 'connectors' && <Connectors entries={connections} schema={schemas?.data} manage={manage} refresh={refresh} revision={revision} />}
      {panel === 'contracts' && <Load state={schemas}>{schema=><MappingStudio schema={schema} entries={connections?.data ?? []} manage={manage} refresh={refresh}/>}</Load>}
      {(panel === 'outbox'||panel === 'dead') && <Outbox key={panel} dead={panel==='dead'} connectors={connections?.data ?? []} definitions={schemas?.data}
        manage={manage} correctionReview={correctionReview} trace={uuid=>select('trace',uuid)} />}
      {panel === 'inbox' && <Inbox review={receive} trace={full ? uuid=>select('trace',uuid) : undefined}/>}
      {panel === 'trace' && <Trace initial={trace}/>}
      {panel === 'sandbox' && <Sandbox connectors={connections?.data ?? []} manage={manage}/>}
      {panel === 'retention' && <Retention/>}
    </div>
  </div>
}
function Overview({ revision,refresh }: { revision:number; refresh:()=>void }) {
  const metrics = useQuery<Row>('/metrics',revision)
  const recent = useQuery<ListResponse>('/outbox?limit=6',revision)
  return <Section title="Operación de integraciones" icon={<Activity size={20}/>}>
    <button className="ih-secondary" onClick={refresh}>Actualizar</button>
    <Load state={metrics}>{row=>{
      const q = row.outbox as Row, incoming = row.inbox as Row, connectors = row.connectors as Row, rate = row.success as Row
      const cards = [['Conectores activos',connectors.ACTIVE ?? 0],['En espera',Number(q.PENDING??0)+Number(q.RETRY??0)+Number(q.LEASED??0)],
        ['Entregas confirmadas',q.DELIVERED??0],['En DLQ',q.DEAD??0],['Recepciones por revisar',incoming.IN_REVIEW??0],
        ['Reintentos',row.retries],['Conectores en enfriamiento',row.degraded]]
      return <><div className="ih-kpis">{cards.map(([key,value])=><div key={String(key)}><span>{String(key)}</span><strong>{show(value)}</strong></div>)}</div>
        <dl className="ih-facts"><div><dt>Éxito sobre entregas finalizadas</dt><dd>{show(rate.numerator)} / {show(rate.denominator)}</dd></div>
          <div><dt>Media HTTP exitosa</dt><dd>{row.delivery_mean_ms == null ? '—' : show(row.delivery_mean_ms)+' ms'}</dd></div>
          <div><dt>DLQ más antigua</dt><dd>{stamp(row.oldest_dlq)}</dd></div></dl></>
    }}</Load>
    <Load state={recent}>{data=><Table name="Últimas entregas" data={data.items}
      columns={[[ 'event_type','Evento' ],['state','Estado',row=>chip(row.state)],['attempt','Intentos'],['created_at','Fecha',row=>stamp(row.created_at)]]}/>}</Load>
  </Section>
}
function Connectors({ entries,schema,manage,refresh,revision }: { entries?: {data?:Row[];error?:string}; schema?: Schema
  manage:boolean;refresh:()=>void;revision:number }) {
  const [selected,pick] = useState('')
  const [probe,setProbe] = useState<Row>()
  const detail = useQuery<Row>(selected ? '/connectors/'+selected : null,revision)
  const action = useAction(refresh)
  const types = schema?.contracts[0]?.events as string[] | undefined
  async function create(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const values = new FormData(e.currentTarget)
    const row = await action.send<Row>('/connectors',{ name:values.get('name'),allow_receipts:values.has('receive'),
      max_attempts:Number(values.get('max')),subscribed:values.getAll('type') })
    if (row) pick(id(row))
  }
  async function command(row: Row, name: string) {
    const result = await action.send<Row>('/connectors/'+id(row)+'/command',{ revision:row.revision,action:name })
    if (result && name === 'test') setProbe(result)
  }
  return <Section title="Catálogo de conectores" icon={<Plug size={20}/>}>
    {manage && <details className="ih-detail"><summary>Registrar conector ERP sandbox</summary>
      <form className="ih-form" onSubmit={e=>void create(e)}>
        <label>Nombre<input name="name" required maxLength={80} placeholder="ERP local"/></label>
        <label>Intentos por ciclo<input type="number" name="max" min={1} max={8} defaultValue={4} required/></label>
        <label className="ih-check"><input type="checkbox" name="receive" defaultChecked/> Admite propuestas de recepción</label>
        <fieldset className="ih-wide"><legend>Eventos de salida</legend><div className="ih-checks">{types?.map(name=>
          <label className="ih-check" key={name}><input type="checkbox" name="type" value={name} defaultChecked={name==='purchase.order.issued'}/>{name}</label>)}</div>
        </fieldset><button className="button primary" disabled={!types || action.busy}>Registrar conector</button>
      </form>
    </details>}
    {action.error && <ErrorNotice message={action.error}/>}
    <Load state={entries}>{data=><Table name="Conectores del tenant" data={data} columns={[
      ['name','Conector',row=><button className="ih-link" onClick={()=>{pick(id(row));setProbe(undefined)}}>{show(row.name)}</button>],
      ['state','Estado',row=>chip(row.state)],['mapping_version','Mapa'],['last_test_result','Prueba',row=>chip(row.last_test_result)],
      ['last_test_at','Última prueba',row=>stamp(row.last_test_at)],
    ]}/>}</Load>
    {selected && <Load state={detail}>{row=><section className="ih-detail"><h3>{show(row.name)}</h3>
      <dl className="ih-facts"><div><dt>Estado</dt><dd>{chip(row.state)}</dd></div><div><dt>Tipo y dirección</dt><dd>{show(row.type)} · {show(row.direction)}</dd></div>
        <div><dt>Credencial referenciada</dt><dd>{show(row.credential_ref)}{row.revoked?' · revocada':''}</dd></div>
        <div><dt>Intentos por ciclo</dt><dd>{show(row.max_attempts)}</dd></div></dl>
      <p>{(row.subscribed as string[]).join(' · ')}</p>
      {manage && row.state !== 'ARCHIVED' && <div className="ih-actions">
        <button disabled={action.busy || Boolean(row.revoked)} onClick={()=>void command(row,'test')}>Probar conexión</button>
        {row.state==='ACTIVE' ? <button disabled={action.busy} onClick={()=>void command(row,'pause')}>Pausar</button>
          : <button className="button primary" disabled={action.busy || row.last_test_result!=='OK' || Boolean(row.revoked)}
            title={row.last_test_result!=='OK'?'Requiere una prueba exitosa':undefined} onClick={()=>void command(row,'activate')}>Activar conector</button>}
        <button disabled={action.busy} onClick={()=>void command(row,'rotate')}>Rotar credencial</button>
        {!row.revoked && <button disabled={action.busy} onClick={()=>void command(row,'revoke')}>Revocar credencial</button>}
        {row.state!=='ACTIVE' && <button disabled={action.busy} onClick={()=>void command(row,'archive')}>Archivar</button>}
      </div>}
      {probe && <p role="status">Comprobación {show(probe.last_test_result)}{probe.sandbox != null && ' · Órdenes del tenant en ERP ' + show((probe.sandbox as Row).orders)}</p>}
      <Table name="Historial del conector" data={list(row.history)} columns={[[ 'action','Acción' ],['new_state','Estado',line=>chip(line.new_state)],
        ['occurred_at','Fecha',line=>stamp(line.occurred_at)],['correlation_id','Correlación']]}/>
    </section>}</Load>}
  </Section>
}
function MappingStudio({schema,entries,manage,refresh}: {schema:Schema;entries:Row[];manage:boolean;refresh:()=>void}) {
  const [fields,setFields] = useState(schema.default_mapping.fields)
  const [selected,setSelected] = useState('')
  const [sample,setSample] = useState<Row>()
  const action = useAction(refresh)
  const entry = entries.find(row=>id(row)===selected)
  async function preview(save: boolean) {
    const result = await action.send<Row>(save?'/connectors/'+selected+'/mappings':'/mappings/preview',
      save?{fields,revision:entry?.revision}:{fields})
    if(result) setSample(result)
  }
  return <>
    <Section title="Registro de contratos" icon={<FileJson size={20}/>}>
      {schema.contracts.map(row=><details className="ih-detail" key={String(row.name)}>
        <summary>{show(row.name)} · v{show(row.version)} · {show(row.direction)}</summary><p>{show(row.compatibility)}</p><Json value={row.schema}/>
      </details>)}
    </Section>
    <Section title="Estudio de mapeo" icon={<GitBranch size={20}/>}>
      <p>Orden oficial → ERP v1. Cada campo conserva su fuente oficial. Elegí una normalización y validá la orden de ejemplo.</p>
      <div className="ih-form">
        {Object.entries(fields).map(([target,rule])=><label key={target}>{target} ← {rule.source}<select
          value={rule.operator} disabled={!manage}
          onChange={e=>setFields({...fields,[target]:{...rule,operator:e.target.value,values:{}}} as Record<string,Rule>)}>
          {['copy','text','upper','money','date'].map(op=><option key={op}>{op}</option>)}
        </select></label>)}
        <label>Conector<select value={selected} onChange={e=>setSelected(e.target.value)}>
          <option value="">Elegir conector</option>{entries.filter(item=>item.state!=='ARCHIVED').map(row=><option value={id(row)} key={id(row)}>{show(row.name)}</option>)}
        </select></label>
      </div>
      {manage && <div className="ih-actions"><button disabled={action.busy} onClick={()=>void preview(false)}>Validar transformación</button>
        <button className="button primary" disabled={!entry || action.busy} onClick={()=>void preview(true)}>Versionar y activar mapa</button></div>}
      {action.error && <ErrorNotice message={action.error}/>}
      {sample && <section className="ih-detail"><h3>Transformación validada{sample.version ? ' · v'+show(sample.version):''}</h3><Json value={sample.result}/></section>}
      <details className="ih-detail"><summary>Entrada de validación</summary><Json value={schema.order_example}/></details>
    </Section>
  </>
}

function Pager({ offset,next,move }: {offset:number;next?:number|null;move:(offset:number)=>void}) {
  return <div className="ih-actions" aria-label="Paginación"><button disabled={offset===0} onClick={()=>move(Math.max(0,offset-25))}>Anterior</button>
    <span>Desde la fila {offset+1}</span><button disabled={next==null} onClick={()=>next!=null && move(next)}>Siguiente</button></div>
}
const outputCols: Column[] = [['event_type','Evento'],['state','Estado',row=>chip(row.state)],['attempt','Intentos'],
  ['created_at','Creado',row=>stamp(row.created_at)],['resource_id','Recurso']]
function Outbox({dead,connectors,definitions,manage,correctionReview,trace}: {dead:boolean;connectors:Row[];definitions?:Schema;manage:boolean;correctionReview:boolean;trace:(uuid:string)=>void}) {
  const [filter,change] = useState(dead ? 'state=DEAD' : '')
  const [offset,move] = useState(0)
  const [picked,select] = useState('')
  const [revision,update] = useState(0)
  const refresh = () => update(n=>n+1)
  const deliveries = useQuery<ListResponse>('/outbox?'+filter+'&limit=25&offset='+offset,revision)
  const selected = useQuery<Row>(picked ? '/outbox/'+picked : null,revision)
  const action = useAction(refresh)
  const [downloadError,setDownloadError] = useState('')
  const choices = definitions?.contracts[0]?.events as string[] | undefined
  function apply(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const params = new URLSearchParams()
    for (const [key,value] of new FormData(e.currentTarget)) {
      if(value) params.set(key,['since','until'].includes(key) ? String(value)+'T00:00:00Z' : String(value))
    }
    if (dead && !params.has('state')) params.set('state','DEAD')
    move(0);change(params.toString())
  }
  async function review(e: FormEvent<HTMLFormElement>, row: Row) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    await action.send('/outbox/'+id(row)+'/review',{action:data.get('action'),reason:data.get('reason')})
  }
  async function exportRow(row: Row) {
    setDownloadError('')
    try { await download(id(row)) } catch (cause) { setDownloadError(errorMessage(cause)) }
  }
  return <Section title={dead?'Cola de revisión DLQ':'Mensajes salientes'} icon={dead?<CircleAlert size={20}/>:<ArrowDownToLine size={20}/>}>
    <form className="ih-form" onSubmit={apply}>
      <label>Estado<select name="state" defaultValue={dead?'DEAD':''}>{(dead?['DEAD','ACKNOWLEDGED']:['','PENDING','LEASED','RETRY','DELIVERED','DEAD','ACKNOWLEDGED']).map(state=>
        <option value={state} key={state}>{states[state] ?? 'Todos'}</option>)}</select></label>
      <label>Conector<select name="connector"><option value="">Todos</option>{connectors.map(row=><option key={id(row)} value={id(row)}>{show(row.name)}</option>)}</select></label>
      <label>Evento<select name="event"><option value="">Todos</option>{choices?.map(value=><option key={value}>{value}</option>)}</select></label>
      <label>Desde UTC<input name="since" type="date"/></label><label>Antes de UTC<input name="until" type="date"/></label>
      <label>Recurso (UUID)<input name="resource" maxLength={36}/></label><label>Correlación (UUID)<input name="correlation" maxLength={36}/></label>
      <button className="button primary">Aplicar filtros</button><button type="button" onClick={refresh}>Actualizar mensajes</button>
    </form>
    <Load state={deliveries}>{value=><>
      <Table name={dead?'Mensajes en DLQ':'Entregas del tenant'} data={value.items} columns={[
        ['id','Detalle',row=><button className="ih-link" onClick={()=>select(id(row))}>Abrir entrega {id(row).slice(0,8)}</button>],
        ...outputCols,['result','Resultado',row=>show((row.result as Row|null)?.classification)],
      ]}/><Pager offset={offset} next={value.next_offset} move={move}/>
    </>}</Load>
    {picked && <Load state={selected}>{row=><section className="ih-detail"><h3>Detalle de entrega</h3>
      {row.original_id != null && <p>Reemisión de <button className="ih-link" onClick={()=>select(String(row.original_id))}>{show(row.original_id)}</button></p>}
      <dl className="ih-facts"><div><dt>Entrega</dt><dd>{id(row)}</dd></div><div><dt>Estado de transporte</dt><dd>{chip(row.state)}</dd></div>
        <div><dt>Contrato · mapeo</dt><dd>v{show(row.contract_version)} · v{show(row.mapping_version)}</dd></div>
        <div><dt>Próxima disponibilidad</dt><dd>{stamp(row.available_at)}</dd></div></dl>
      <div className="ih-actions"><button onClick={()=>trace(String(row.correlation_id))}>Abrir traza</button>
        {row.resource_type==='purchase_order' && <a href={href('order',String(row.resource_id))}>Abrir orden</a>}
        <button onClick={()=>void exportRow(row)}>Descargar evidencia JSON</button></div>
      {downloadError && <ErrorNotice message={downloadError}/>}
      <Table name="Historial de intentos" data={list(row.attempts)} columns={[['number','Intento'],['outcome','Resultado',line=>chip(line.outcome)],
        ['http_status','HTTP'],['started_at','Inicio',line=>stamp(line.started_at)],['duration_ms','Duración (ms)']]}/>
      <details className="ih-detail"><summary>Payload autorizado y huella</summary><p>{show(row.body_sha256)}</p><Json value={row.payload}/></details>
      {manage && row.state==='DEAD' && <form className="ih-form" onSubmit={e=>void review(e,row)}>
        <label>Acción<select name="action"><option value="acknowledge">Reconocer</option><option value="retry">Reintentar si es seguro</option></select></label>
        <label>Justificación<input name="reason" required minLength={5} maxLength={250}/></label>
        <button className="button primary" disabled={action.busy}>Registrar revisión</button>
      </form>}
      {action.error && <ErrorNotice message={action.error}/>}
      {['DEAD','ACKNOWLEDGED'].includes(String(row.state)) && <Corrections key={id(row)} delivery={id(row)} manage={manage} review={correctionReview} />}
    </section>}</Load>}
  </Section>
}

function Inbox({ review,trace }: {review:boolean;trace?:(uuid:string)=>void}) {
  const [offset,move] = useState(0)
  const [picked,select] = useState('')
  const [revision,update] = useState(0)
  const refresh = () => update(n=>n+1)
  const entries = useQuery<ListResponse>('/inbox?offset='+offset,revision)
  const detail = useQuery<Row>(picked ? '/inbox/'+picked : null,revision)
  const action = useAction(refresh)
  async function submit(e: FormEvent<HTMLFormElement>,row: Row) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    await action.send('/inbox/'+id(row)+'/review',{action:data.get('action'),reason:data.get('reason')})
  }
  return <Section title="Recepciones entrantes" icon={<Boxes size={20}/>}>
    <p>El transporte registra una propuesta. La aplicación de cantidades requiere revisión de recepción.</p>
    <button onClick={refresh}>Actualizar recepciones</button>
    <Load state={entries}>{value=><>
      <Table name="Mensajes entrantes" data={value.items} columns={[
        ['id','Detalle',row=><button className="ih-link" onClick={()=>select(id(row))}>Abrir recepción {id(row).slice(0,8)}</button>],
        ['order_id','Orden',row=><a href={href('order',String(row.order_id))}>{show(row.order_id)}</a>],
        ['state','Estado',row=>chip(row.state)],['source','Origen'],['received_at','Recibido',row=>stamp(row.received_at)],
      ]}/><Pager offset={offset} next={value.next_offset} move={move}/></>}</Load>
    {picked && <Load state={detail}>{row=><section className="ih-detail"><h3>Detalle de recepción</h3>
      {chip(row.state)}<p>Contrato v{show(row.contract_version)} · SHA-256 <code>{show(row.content_sha256)}</code></p>
      {trace && <button onClick={()=>trace(String(row.correlation_id))}>Abrir traza</button>}
      <Json value={row.payload}/>{row.result!=null && <Json value={row.result}/>}
      {review && row.state==='IN_REVIEW' && <form className="ih-form" onSubmit={e=>void submit(e,row)}>
        <label>Decisión<select name="action"><option value="apply">Aplicar recepción</option><option value="reject">Rechazar propuesta</option></select></label>
        <label>Justificación<input name="reason" minLength={5} maxLength={250} required/></label>
        <button className="button primary" disabled={action.busy}>Confirmar decisión</button>
      </form>}
      {action.error && <ErrorNotice message={action.error}/>}
    </section>}</Load>}
    {review && <Files refresh={refresh}/>}
  </Section>
}
function Files({refresh}: {refresh:()=>void}) {
  const [file,setFile] = useState<File>()
  const [result,setResult] = useState<Row>()
  const [error,setError] = useState('')
  const action = useAction(refresh)
  async function run(mode: string) {
    if (!file) return
    setError('')
    if (file.size>65536) { setError('El archivo supera 64 KiB.'); return }
    try {
      const data = await action.send<Row>('/files/receipts?mode='+mode,await file.text(),true)
      if(data) setResult(data)
    } catch (cause) { setError(errorMessage(cause)) }
  }
  return <details className="ih-detail"><summary>Importar propuestas JSON</summary>
    <p>Usá un objeto con connector_id y hasta 20 entradas en rows, cada una del contrato erp.receipt v1.</p>
    <div className="ih-actions"><label>Archivo JSON<input type="file" accept=".json,application/json" onChange={e=>{setFile(e.target.files?.[0]);setResult(undefined)}}/></label>
      <button disabled={!file || action.busy} onClick={()=>void run('preview')}>Previsualizar archivo</button>
      <button disabled={!file || action.busy || result?.mode!=='preview'} onClick={()=>void run('submit')}>Enviar a revisión</button></div>
    {(error||action.error) && <ErrorNotice message={error||action.error}/>}
    {result && <><p>SHA-256 <code>{show(result.sha256)}</code></p>
      <Table name="Resultado por fila" data={list(result.rows)} columns={[[ 'row','Fila' ],['status','Resultado'],['code','Motivo'],['id','Propuesta']]}/></>}
  </details>
}

function Trace({initial}: {initial:string}) {
  const [value,setValue] = useState(initial)
  const [selected,pick] = useState(initial)
  const trace = useQuery<Row>(selected ? '/trace/'+encodeURIComponent(selected) : null)
  return <Section title="Explorador de trazas" icon={<GitBranch size={20}/>}>
    <form className="ih-form" onSubmit={e=>{e.preventDefault();pick(value.trim())}}>
      <label>Correlación (UUID)<input value={value} onChange={e=>setValue(e.target.value)} required maxLength={36}/></label>
      <button className="button primary">Consultar traza</button>
    </form>
    {selected && <Load state={trace}>{result=><>
      <Table name="Eventos de negocio" data={list(result.events)} columns={[[ 'event_type','Evento' ],['resource_id','Recurso'],['source','Fuente'],
        ['occurred_at','Fecha',row=>stamp(row.occurred_at)],['contract_version','Contrato']]}/>
      <Table name="Entregas y confirmaciones" data={list(result.deliveries)} columns={[...outputCols,
        ['result','Confirmación',row=>stamp(((row.result as Row|null)?.ack as Row|null)?.recorded_at)]]}/>
      <Table name="Intentos de la traza" data={list(result.attempts)} columns={[[ 'number','Intento' ],['outcome','Resultado',row=>chip(row.outcome)],
        ['http_status','HTTP'],['duration_ms','Duración (ms)'],['started_at','Inicio',row=>stamp(row.started_at)]]}/>
      <Table name="Recepciones y revisión" data={list(result.inbox)} columns={[[ 'id','Propuesta' ],['source','Fuente'],['state','Estado',row=>chip(row.state)],
        ['received_at','Recepción',row=>stamp(row.received_at)],['reviewed_at','Revisión',row=>stamp(row.reviewed_at)]]}/>
      <Table name="Ejecuciones vinculadas" data={list(result.workflow)} columns={[[ 'execution_id','Ejecución' ],['action','Actividad'],
        ['new_state','Estado'],['occurred_at','Fecha',row=>stamp(row.occurred_at)]]}/>
      <Table name="Auditoría correlacionada" data={list(result.audit)} columns={[[ 'action','Acción' ],['resource_id','Recurso'],
        ['new_state','Estado'],['occurred_at','Fecha',row=>stamp(row.occurred_at)]]}/>
    </>}</Load>}
  </Section>
}

function Sandbox({ connectors,manage }: {connectors:Row[];manage:boolean}) {
  const [connector,setConnector] = useState('')
  const pending = useRef<{ fingerprint:string; id:string; occurred_at:string }|undefined>(undefined)
  const [result,setResult] = useState<Row>()
  const action = useAction()
  const delivered = useQuery<ListResponse>(connector?'/outbox?state=DELIVERED&event=purchase.order.issued&connector='+connector:null)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    const order = delivered?.data?.items.find(row=>id(row)===data.get('delivery'))
    if (!order) return
    const body = {order_id:order.resource_id,correlation_id:order.correlation_id,contract_version:1,
      reference:data.get('reference'),lines:[{position:Number(data.get('position')),
        delivered:data.get('quantity'),accepted:data.get('quantity'),rejected:'0'}]}
    const fingerprint = connector+JSON.stringify(body)
    if (pending.current?.fingerprint !== fingerprint) {
      pending.current = {fingerprint,id:crypto.randomUUID(),occurred_at:iso()}
    }
    const { id: messageId, occurred_at } = pending.current
    const item = await action.send<Row>('/connectors/'+connector+'/sandbox/receipts',{...body,id:messageId,occurred_at})
    if(item) { pending.current=undefined;setResult(item) }
  }
  return <Section title="ERP sandbox" icon={<Link2 size={20}/>}>
    <p>Consulta entregas confirmadas y pedile al proceso ERP que envíe una propuesta firmada al Inbox.</p>
    <form className="ih-form" onSubmit={e=>void submit(e)}>
      <label>Conector activo<select value={connector} onChange={e=>{setConnector(e.target.value);setResult(undefined)}} required>
        <option value="">Elegir conector</option>{connectors.filter(row=>row.state==='ACTIVE').map(row=>
          <option key={id(row)} value={id(row)}>{show(row.name)}</option>)}</select></label>
      <label>Orden sincronizada<select name="delivery" required disabled={!delivered?.data?.items.length}>
        <option value="">Elegir orden</option>{delivered?.data?.items.map(row=><option key={id(row)} value={id(row)}>{show(row.resource_id)}</option>)}
      </select></label>
      {manage && <>
        <label>Referencia<input name="reference" required maxLength={70} pattern="[A-Za-z0-9_.\-]+"/></label>
        <label>Posición<input name="position" type="number" min={1} max={50} defaultValue={1} required/></label>
        <label>Cantidad<input name="quantity" type="number" min=".001" step=".001" required/></label>
        <button className="button primary" disabled={action.busy || !delivered?.data?.items.length}>Enviar recepción de ensayo</button>
      </>}
    </form>
    {(action.error||delivered?.error) && <ErrorNotice message={action.error||delivered?.error||''}/>}
    {result && <p role="status">Transporte aceptado · {chip(result.state)} · {show(result.id)}</p>}
    {connector && <Load state={delivered}>{value=><Table name="Órdenes sincronizadas" data={value.items}
      columns={[[ 'resource_id','Orden',row=><a href={href('order',String(row.resource_id))}>{show(row.resource_id)}</a>],
        ['finished_at','Confirmación',row=>stamp(row.finished_at)],['correlation_id','Correlación']]}/>}</Load>}
  </Section>
}
function Retention() {
  const [revision,update] = useState(0)
  const report = useQuery<Row>('/retention',revision)
  return <Section title="Retención · vista previa" icon={<ShieldCheck size={20}/>}>
    <p>Estimación por antigüedad para revisión y archivo autorizado. Las huellas e identificadores de deduplicación requieren conservación.</p>
    <button onClick={()=>update(n=>n+1)}>Recalcular vista previa</button>
    <Load state={report}>{value=><><p>Calculado {stamp(value.evaluated_at)} · <strong>Dry-run</strong></p>
      <Table name="Impacto por colección" data={list(value.rows)} columns={[[ 'collection','Colección' ],['days','Días propuestos'],
        ['candidates','Candidatos'],['oldest','Más antiguo',row=>stamp(row.oldest)],['guard','Dependencia']]}/></>}</Load>
  </Section>
}

type CorrectionHistory = { eligibility:string; mapping_versions:number[]; items:Row[] }
function Corrections({delivery,manage,review}: {delivery:string;manage:boolean;review:boolean}) {
  const [revision,update] = useState(0)
  const [record,select] = useState('')
  const root = '/outbox/'+delivery+'/corrections'
  const history = useQuery<CorrectionHistory>(root,revision)
  const action = useAction(()=>update(n=>n+1))
  async function propose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields=new FormData(event.currentTarget)
    const persisted=await action.send<Row>(root,{mapping_version:Number(fields.get('map')),reason:fields.get('reason')})
    if(persisted)select(id(persisted))
  }
  async function decide(event: FormEvent<HTMLFormElement>, picked:Row) {
    event.preventDefault()
    const fields=new FormData(event.currentTarget)
    await action.send<Row>('/corrections/'+id(picked)+'/review',{action:fields.get('action'),reason:fields.get('reason')})
  }
  return <section className="ih-detail" aria-label="Reemisión controlada"><h3>Reemisión controlada</h3>
    <Load state={history}>{entry=>{
      const eligible=entry.eligibility==='REJECTED_BEFORE_EFFECT'
      const item=entry.items.find(row=>id(row)===record)
      const hasActive=entry.items.some(row=>['PROPOSED','APPROVED'].includes(String(row.state)))
      return <>
        <p>{eligible ? 'Evidencia de rechazo anterior a cualquier efecto. Se requiere revisión independiente.'
          : 'La reemisión requiere evidencia de rechazo anterior a cualquier efecto.'}</p>
        {eligible && manage && !hasActive && entry.mapping_versions.length===0 && <p>Guardá una versión posterior en el estudio de mapeo.</p>}
        {eligible && manage && !hasActive && entry.mapping_versions.length>0 && <form className="ih-form" onSubmit={e=>void propose(e)}>
          <label>Versión posterior del mapa<select name="map" required>{entry.mapping_versions.map(n=><option key={n} value={n}>{n}</option>)}</select></label>
          <label>Justificación de corrección<input name="reason" minLength={5} maxLength={250} required/></label>
          <button className="button primary" disabled={action.busy}>Registrar propuesta</button>
        </form>}
        <Table name="Historial de correcciones" data={entry.items} columns={[
          ['id','Identificador',row=><button className="ih-link" onClick={()=>select(id(row))}>{id(row)}</button>],
          ['state','Estado',row=>chip(row.state)],['mapping_version','Versión'],['submitted_at','Propuesta',row=>stamp(row.submitted_at)],
          ['reviewed_at','Revisión',row=>stamp(row.reviewed_at)],
        ]}/>
        {item && <section className="ih-detail"><h3>Propuesta de corrección</h3>
          <p>{show(item.justification)} · SHA-256 <code>{show(item.content_sha256)}</code></p>
          <Json value={item.corrected_payload}/>
          {review && item.state==='PROPOSED' && <form className="ih-form" onSubmit={e=>void decide(e,item)}>
            <label>Decisión sobre la corrección<select name="action"><option value="approve">Aprobar y encolar</option><option value="reject">Rechazar propuesta</option></select></label>
            <label>Justificación independiente<input name="reason" required minLength={5} maxLength={250}/></label>
            <button className="button primary" disabled={action.busy}>Confirmar revisión</button>
          </form>}
        </section>}
      </>
    }}</Load>
    {action.error && <ErrorNotice message={action.error}/>}
  </section>
}
