import { useCallback, useState } from 'react'
import { Download, FileText, Upload } from 'lucide-react'
import type { Identity } from '../enterprise/types'
import { Heading, Pagination, Resource, timestamp, useResource } from '../enterprise/ui'
import { href } from '../navigation'
import { api2 } from '../sourcing/api'
import { Empty, Feedback, GridTable, Section, useAction } from '../sourcing/ui'
import { ap } from './api'
import type { Doc, Extraction } from './api'
import { ApBadge, apName } from './ui'

const kinds = ['INVOICE', 'ORDER', 'RECEIPT', 'QUOTATION', 'EXCEPTION', 'COMMERCIAL']

export function DocumentCenter({ identity, external = false }: { identity: Identity; external?: boolean }) {
  const [offset, setOffset] = useState(0)
  const [q, setQ] = useState('')
  const [applied, setApplied] = useState('')
  const [kind, setKind] = useState('')
  const [state, setState] = useState('')
  const [showUpload, setShowUpload] = useState(false)
  const load = useCallback(() => ap.documents(offset, { ...(kind ? { kind } : {}), ...(state ? { state } : {}), q: applied }, external),
    [offset, kind, state, applied, external])
  const list = useResource(load)
  return <div className="page-stack">
    <Heading title={external ? 'Mis facturas y documentos' : 'Centro documental'} description="Originales, clasificación y evidencia de extracción.">
      {(external || identity.permissions.includes('ap.write')) && <button className="button primary" onClick={() => setShowUpload(!showUpload)}>
        <Upload size={17} /> {showUpload ? 'Cerrar carga' : 'Importar documento'}
      </button>}
    </Heading>
    {showUpload && <Section title="Importar documento">
      <UploadForm external={external} onUploaded={id => location.assign(href(external ? 'portal-document' : 'document', id))} />
    </Section>}
    {!external && <form className="ap-filters" onSubmit={event => { event.preventDefault(); setApplied(q); setOffset(0) }}>
      <label className="business-field">Buscar por nombre<input value={q} maxLength={100} onChange={event => setQ(event.target.value)} /></label>
      <label className="business-field">Tipo documental<select value={kind} onChange={event => { setKind(event.target.value); setOffset(0) }}>
        <option value="">Todos</option>{kinds.map(item => <option value={item} key={item}>{apName(item)}</option>)}
      </select></label>
      <label className="business-field">Estado documental<select value={state} onChange={event => { setState(event.target.value); setOffset(0) }}>
        <option value="">Todos</option>{['RECEIVED', 'EXTRACTED', 'REVIEW_REQUIRED', 'VERIFIED', 'FAILED', 'UNSUPPORTED'].map(item =>
          <option value={item} key={item}>{apName(item)}</option>)}
      </select></label>
      <button className="button secondary">Buscar</button>
    </form>}
    <Resource resource={list}>{result => <Section title="Documentos incorporados">
      {result.items.length ? <GridTable label="Documentos incorporados" heads={['Archivo', 'Tipo', 'Fecha', 'Tamaño', 'Estado']}>
        {result.items.map(doc => <tr key={doc.id}><td><a href={href(external ? 'portal-document' : 'document', doc.id)}>{doc.original_name}</a></td>
          <td>{apName(doc.kind)}</td><td>{timestamp(doc.created_at)}</td><td>{Math.ceil(doc.size / 1024)} KiB</td>
          <td><ApBadge state={doc.status} /></td></tr>)}
      </GridTable> : <Empty>No hay documentos para los filtros seleccionados.</Empty>}
      <Pagination offset={offset} next={result.next_offset} onPage={setOffset} />
    </Section>}</Resource>
    {external && <SupplierInvoices />}
  </div>
}

function SupplierInvoices() {
  const [offset, setOffset] = useState(0)
  const list = useResource(useCallback(() => ap.invoices(offset, {}, true), [offset]))
  return <Section title="Facturas de mi empresa"><Resource resource={list}>{data => <>
    {data.items.length ? <GridTable label="Facturas de mi empresa" heads={['Factura', 'Importe', 'Vencimiento', 'Estado']}>
      {data.items.map(invoice => <tr key={invoice.id}><td>{invoice.invoice_number}</td>
        <td>{invoice.currency} {invoice.total}</td><td>{invoice.due_on}</td><td><ApBadge state={invoice.status} /></td></tr>)}
    </GridTable> : <Empty>Todavía no hay facturas registradas para tu proveedor.</Empty>}
    <Pagination offset={offset} next={data.next_offset} onPage={setOffset} />
  </>}</Resource></Section>
}

export function UploadForm({ external = false, previous, fixed, onUploaded }: {
  external?: boolean; previous?: Doc; fixed?: { supplier_id: string; kind: string; related_id: string }; onUploaded: (id: string) => void
}) {
  const [file, setFile] = useState<File>()
  const [supplier, setSupplier] = useState(previous?.supplier_id ?? fixed?.supplier_id ?? '')
  const [kind, setKind] = useState(previous?.kind ?? fixed?.kind ?? 'INVOICE')
  const [related, setRelated] = useState(previous?.related_id ?? fixed?.related_id ?? '')
  const [offset, setOffset] = useState(0)
  const list = useResource(useCallback(() => external || fixed || previous ? Promise.resolve(null) : api2.suppliers(offset), [external, fixed, previous, offset]))
  const action = useAction()
  return <form className="sourcing-form" onSubmit={event => {
    event.preventDefault()
    if (!file) return
    const fields: Record<string, string> = { kind }
    if (supplier && !external) fields.supplier_id = supplier
    if (related) fields.related_id = related.trim()
    if (previous) fields.supersedes_id = previous.id
    void action.execute(JSON.stringify([file.name, file.size, file.lastModified, fields]), key => ap.upload(file, fields, key, external), saved => onUploaded(saved.id))
  }}>
    <Feedback {...action} />
    <div className="field-grid">
      <label className="business-field">Archivo de origen<input type="file" accept=".pdf,.xml,.json" required
        onChange={event => setFile(event.target.files?.[0])} /></label>
      {!external && !fixed && !previous && <>
        <label className="business-field">Clase de documento<select value={kind} onChange={event => setKind(event.target.value)}>
          {kinds.map(item => <option value={item} key={item}>{apName(item)}</option>)}
        </select></label>
        <Resource resource={list}>{result => result && <div>
          <label className="business-field">Proveedor del documento<select value={supplier} required={kind === 'INVOICE'}
            onChange={event => setSupplier(event.target.value)}>
            <option value="">Elegí un proveedor</option>
            {result.items.map(item => <option key={item.id} value={item.id}>{item.trade_name}</option>)}
          </select></label>
          <Pagination offset={offset} next={result.next_offset} onPage={setOffset} />
        </div>}</Resource>
      </>}
      {!external && !fixed && <label className="business-field">Referencia relacionada (UUID)<input value={related} maxLength={36}
        onChange={event => setRelated(event.target.value)} /></label>}
    </div>
    <p className="sourcing-note">PDF, XML o JSON · hasta 2 MiB por archivo.</p>
    <div className="button-row"><button className="button primary" disabled={action.busy || !file || file.size > 2097152}>
      <Upload size={16} /> Incorporar archivo
    </button></div>
    {file && file.size > 2097152 && <p role="alert">El archivo supera el máximo de 2 MiB.</p>}
  </form>
}

export function DocumentRoute({ id, identity, external = false }: { id: string; identity: Identity; external?: boolean }) {
  const record = useResource(useCallback(() => ap.document(id, external), [id, external]))
  return <Resource resource={record}>{doc => <DocumentStudio doc={doc} identity={identity} refresh={record.refresh} external={external} />}</Resource>
}

export function DocumentStudio({ doc, identity, refresh, external = false, embedded = false }: {
  doc: Doc; identity: Identity; refresh: () => void; external?: boolean; embedded?: boolean
}) {
  const extraction = useResource(useCallback(() => external ? Promise.resolve(null) : ap.extraction(doc.id), [doc.id, external, doc.version]))
  const action = useAction()
  const [revise, setRevise] = useState(false)
  const editable = !external && identity.permissions.includes('ap.write')
  return <div className="page-stack">
    {!embedded && <><a className="back-link" href={href(external ? 'portal-ap' : 'documents')}>← Documentos</a>
      <Heading title={doc.original_name} description={apName(doc.kind)}><ApBadge state={doc.status} /></Heading></>}
    <Section title="Metadatos del original" action={<button className="button secondary" disabled={action.busy}
      onClick={() => void action.execute('download', () => ap.download(doc, external), () => {}, 'Descarga solicitada.')}>
      <Download size={16} /> Descargar original
    </button>}>
      <dl className="budget-totals ap-meta">
        <div><dt>Tipo y tamaño</dt><dd>{doc.mime} · {doc.size} bytes</dd></div>
        <div><dt>Incorporado</dt><dd>{timestamp(doc.created_at)}</dd></div>
        <div><dt>Versión</dt><dd>{doc.version}</dd></div>
        <div><dt>SHA-256</dt><dd className="ap-code">{doc.sha256}</dd></div>
        {doc.supersedes_id && <div><dt>Documento previo</dt><dd><a href={href(external ? 'portal-document' : 'document', doc.supersedes_id)}>Abrir revisión previa</a></dd></div>}
      </dl>
      <div className="sourcing-form"><Feedback {...action} />
        {editable && !embedded && <div className="button-row">
          {doc.status !== 'VERIFIED' && <button className="button primary" disabled={action.busy}
            onClick={() => void action.execute('extract:' + doc.version, key => ap.extract(doc, key), refresh)}>Extraer campos</button>}
          {doc.kind === 'INVOICE' && ['EXTRACTED', 'REVIEW_REQUIRED', 'UNSUPPORTED'].includes(doc.status) &&
            <a className="button secondary" href={href('invoice-new', doc.id)}><FileText size={16} /> Preparar factura</a>}
          <button className="button secondary" onClick={() => setRevise(!revise)}>{revise ? 'Cerrar versión' : 'Cargar versión corregida'}</button>
        </div>}
      </div>
    </Section>
    {revise && <Section title="Versión corregida"><UploadForm previous={doc} onUploaded={id => location.assign(href('document', id))} /></Section>}
    {!external && <Resource resource={extraction}>{result => result ? <DocumentPreview extraction={result} /> :
      <Section title="Revisión documental"><Empty>El documento está pendiente de extracción.</Empty></Section>}</Resource>}
  </div>
}

function DocumentPreview({ extraction }: { extraction: Extraction }) {
  const [zoom, setZoom] = useState(1)
  const { result } = extraction
  return <div className="ap-review-grid">
    <Section title={result.pages.length ? 'Texto del documento' : 'Vista de datos estructurados'}
      action={<div className="button-row"><button className="button secondary" aria-label="Reducir texto" disabled={zoom <= 1} onClick={() => setZoom(zoom - .15)}>−</button>
        <button className="button secondary" aria-label="Ampliar texto" disabled={zoom >= 1.6} onClick={() => setZoom(zoom + .15)}>+</button></div>}>
      {result.pages.length ? result.pages.map((page, index) => <div className="ap-preview" key={index}><h3>Página {index + 1}</h3>
        <pre style={{ fontSize: zoom + 'rem' }}>{page}</pre></div>)
        : Object.keys(result.payload).length ? <pre className="ap-preview" style={{ fontSize: zoom + 'rem' }}>{JSON.stringify(result.payload, null, 2)}</pre>
          : <Empty>El documento no produjo una vista de texto.</Empty>}
    </Section>
    <Section title="Campos extraídos" action={<ApBadge state={extraction.status} />}>
      {result.issues.length > 0 && <div className="ap-warning" role="status">{result.issues.map(issue => <p key={issue}>{apName(issue)}</p>)}</div>}
      {result.fields.length ? <GridTable label="Campos extraídos" heads={['Campo', 'Valor original', 'Página']}>
        {result.fields.map((entry, index) => <tr key={entry.field + index}><td>{entry.field}<small>{entry.method}</small></td>
          <td><details><summary>{entry.normalized}</summary><p>{entry.fragment}</p></details></td><td>{entry.page ?? '—'}</td></tr>)}
      </GridTable> : <Empty>No se recuperaron campos.</Empty>}
    </Section>
  </div>
}
