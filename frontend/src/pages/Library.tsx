import { ArrowUpRight, Plus, Workflow } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage } from '../api'
import { href } from '../navigation'
import { EmptyState, ErrorNotice, Loading } from '../ui'
import type { WorkflowPage } from '../workflows/contracts'

const date = new Intl.DateTimeFormat('es-CR', { dateStyle: 'medium', timeStyle: 'short' })

export function Library({ canEdit = true }: { canEdit?: boolean }) {
  const [offset, setOffset] = useState(0)
  const [result, setResult] = useState<WorkflowPage>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let active = true
    api.list(offset).then(
      (data) => { if (active) setResult(data) },
      (cause: unknown) => { if (active) setError(errorMessage(cause)) },
    )
    return () => { active = false }
  }, [offset, retry])

  const load = useCallback((nextOffset: number) => {
    setResult(undefined)
    setError('')
    setOffset(nextOffset)
    setRetry((attempt) => attempt + 1)
  }, [])

  return <div className="page-stack">
    <div className="section-heading"><div><h1>Biblioteca</h1><p>Abrí y editá los workflows guardados.</p></div>
      {canEdit && <a className="button primary" href={href('studio')}><Plus size={18} /> Nuevo workflow</a>}
    </div>
    {error && <ErrorNotice message={error}><button className="button secondary" onClick={() => load(offset)}>Reintentar</button></ErrorNotice>}
    {!result && !error && <Loading>Cargando workflows…</Loading>}
    {result?.items.length === 0 && <EmptyState title="Sin workflows en esta página"
      description="Creá un diseño o volvé a la página anterior.">
      {offset > 0 && <button className="button secondary" onClick={() => load(offset - 40)}>Anterior</button>}
    </EmptyState>}
    {result && result.items.length > 0 && <section className="library-card" aria-label="Workflows guardados">
      <div className="library-label"><h2>Workflows guardados</h2><span>{result.items.length} en esta página</span></div>
      <table className="library-table">
        <thead><tr><th scope="col">Workflow</th><th scope="col">Estado</th><th scope="col">Revisión</th><th scope="col">Último guardado</th></tr></thead>
        <tbody>{result.items.map((item) => <tr key={item.id}>
          <td><a href={href('studio', item.id)} className="library-item">
            <span className="feature-icon"><Workflow size={20} /></span>
            <span><strong>{item.name} <ArrowUpRight size={14} /></strong>
              <small>{item.is_example ? 'Ejemplo sintético' : item.description || 'Sin descripción'}</small></span>
          </a></td>
          <td data-label="Estado"><span className={'badge ' + item.status}>{item.status === 'ready' ? 'Diseño listo' : 'Borrador'}</span></td>
          <td data-label="Revisión">v{item.version}</td>
          <td data-label="Guardado"><time dateTime={item.updated_at}>{date.format(new Date(item.updated_at))}</time></td>
        </tr>)}</tbody>
      </table>
      {(offset > 0 || result.next_offset !== null) && <div className="pagination">
        <button className="button secondary" disabled={offset === 0} onClick={() => load(offset - 40)}>Anterior</button>
        <button className="button secondary" disabled={result.next_offset === null}
          onClick={() => load(result.next_offset ?? offset)}>Siguiente</button>
      </div>}
    </section>}
  </div>
}

