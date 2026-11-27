import { Activity, Code2, Database, FileJson, Layers3, RefreshCw } from 'lucide-react'
import { ErrorNotice, Loading, ModeNotice } from '../ui'
import type { SystemStatus } from '../workflows/contracts'

export function System({ status, error, onRefresh }: {
  status?: SystemStatus; error?: string; onRefresh: () => void
}) {
  return <div className="page-stack">
    <div className="section-heading"><div><h1>Estado del sistema</h1>
      <p>Consultá la API local y el estado de la persistencia.</p></div><ModeNotice active={status?.execution_enabled} /></div>
    <div className="actions">
      <button className="button secondary" onClick={onRefresh}><RefreshCw size={16} /> Actualizar estado</button>
      <a className="button secondary" href="/api/v1/docs"><Code2 size={17} /> OpenAPI</a>
      <a className="button secondary" href="/api/v1/openapi.json"><FileJson size={17} /> Contrato JSON</a>
    </div>
    {!status && !error && <Loading>Consultando el backend…</Loading>}
    {error && <ErrorNotice message={error} />}
    {status && <div className="feature-grid">
      <article className="feature-card"><span className="feature-icon"><Activity size={21} /></span><h2>API operativa</h2><p>FastAPI · v{status.version}</p></article>
      <article className="feature-card"><span className="feature-icon"><Database size={21} /></span><h2>{status.database}</h2><p>Esquema {status.schema_version} disponible</p></article>
      <article className="feature-card"><span className="feature-icon"><Layers3 size={21} /></span><h2>{status.execution_enabled ? 'Ejecución local' : 'Modo de diseño'}</h2>
        <p>{status.execution_enabled ? 'Controlada por publicación, permisos y worker' : 'Ejecución deshabilitada'}</p></article>
    </div>}
  </div>
}

