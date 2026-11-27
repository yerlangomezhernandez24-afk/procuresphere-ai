import { ReactFlowProvider } from '@xyflow/react'
import { Beaker, GitBranch, Layers3, Play, ScanLine, ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { errorMessage } from '../api'
import { href } from '../navigation'
import { ap } from '../payables/api'
import type { Invoice } from '../payables/api'
import { ErrorNotice } from '../ui'
import type { Validation, Workflow } from '../workflows/contracts'
import { GraphCanvas } from '../workflows/GraphCanvas'
import { nodeLabels, outputLabels } from '../workflows/graph'
import type { NodeType, Output } from '../workflows/contracts'
import { automation } from './client'
import type { Simulation, Version, VersionDetail } from './client'

export function WorkflowPanel({ workflow, dirty, enabled, permissions, onValidate }: {
  workflow: Workflow; dirty: boolean; enabled: boolean; permissions: string[]
  onValidate: (validation: Validation) => void
}) {
  const [history, setHistory] = useState<Version[]>([])
  const [nextOffset, setNextOffset] = useState<number | null>(null)
  const [seenVersion, setSeenVersion] = useState<VersionDetail>()
  const [comparison, setComparison] = useState<VersionDetail>()
  const [sample, setSample] = useState<Simulation[]>()
  const [outcome, setOutcome] = useState('MATCHED')
  const [event, setEvent] = useState('')
  const [invoices, setInvoices] = useState<Invoice[]>()
  const [invoiceOffset, setInvoiceOffset] = useState<number | null>(0)
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const key = useRef<{ invoice: string; revision: number; token: string }>(undefined)
  const canvas = useRef<HTMLDivElement>(null)
  const current = history.find(item => item.revision === workflow.version)
  const published = history.find(item => item.state === 'PUBLISHED')
  const canPublish = permissions.includes('automation.publish')
  const canStart = permissions.includes('automation.start') && enabled
  const canValidate = permissions.includes('workflow.write') && !workflow.is_example

  useEffect(() => {
    let alive = true
    automation.versions(workflow.id).then(page => {
      if (alive) { setHistory(page.items); setNextOffset(page.next_offset) }
    }, (failure: unknown) => { if (alive) setError(errorMessage(failure)) })
    return () => { alive = false }
  }, [workflow.id, workflow.version])

  async function action(operation: () => Promise<void>) {
    setBusy(true); setError(''); setMessage('')
    try { await operation() } catch (failure) { setError(errorMessage(failure)) } finally { setBusy(false) }
  }
  async function refresh() {
    const page = await automation.versions(workflow.id)
    setHistory(page.items); setNextOffset(page.next_offset)
  }
  async function listInvoices() {
    if (invoiceOffset === null) return
    const page = await ap.invoices(invoiceOffset)
    setInvoices(old => [...(old ?? []), ...page.items.filter(item =>
      ['VALIDATED', 'REVIEW_PENDING', 'EXCEPTION_REQUIRED'].includes(item.status))])
    setInvoiceOffset(page.next_offset)
  }

  return <section className="automation-panel" aria-label="Publicación y simulación">
    <div className="automation-section-title">
      <div><h2><Layers3 size={20} /> Versiones y ejecución</h2>
        <p>Revisión guardada {workflow.version} · {current?.state ? versionLabels[current.state] : 'Cargando historial'}</p></div>
      {current?.digest && <code title={current.digest}>SHA-256 {current.digest.slice(0, 12)}</code>}
    </div>
    {error && <ErrorNotice message={error} />}
    {message && <p className="save-notice" role="status">{message}</p>}
    <div className="actions automation-publish-actions">
      {canValidate && <button className="button secondary" disabled={busy || dirty} onClick={() => void action(async () => {
        const result = await automation.compile(workflow.id, workflow.version)
        onValidate(result.validation)
        setMessage(result.validation.valid ? 'Revisión ejecutable validada.' : 'La revisión tiene errores de ejecución.')
        await refresh()
      })}><ScanLine size={17} /> Validar para ejecución</button>}
      {canPublish && current?.state === 'VALIDATED' && <><label>Disparador de la publicación
        <select value={event} onChange={e => setEvent(e.target.value)}><option value="">Manual</option>
          <option value="InvoiceValidated">Factura validada</option></select>
      </label><button className="button primary" disabled={busy || dirty} onClick={() => void action(async () => {
        await automation.publish(workflow.id, workflow.version, event || null)
        await refresh()
        setMessage('Revisión ' + workflow.version + ' publicada.')
      })}><ShieldCheck size={17} /> Publicar revisión</button></>}
      {canPublish && published && <button className="button secondary" disabled={busy} onClick={() => {
        if (!window.confirm('¿Deshabilitar nuevos inicios de esta publicación?')) return
        void action(async () => { await automation.disable(workflow.id, published.revision); await refresh(); setMessage('Publicación deshabilitada.') })
      }}>Deshabilitar publicación</button>}
      {!dirty && !workflow.is_example && <label>Resultado de muestra
        <select value={outcome} onChange={e => setOutcome(e.target.value)}>
          <option value="MATCHED">Coincide</option><option value="PARTIAL_MATCH">Recepción parcial</option>
          <option value="BLOCKED">Bloqueada</option>
        </select>
      </label>}
      {!workflow.is_example && <button className="button secondary" disabled={busy || dirty} onClick={() => void action(async () => {
        setSample(await automation.simulate(workflow.id, workflow.version, outcome))
        setMessage('Simulación completada con datos de muestra.')
      })}><Beaker size={17} /> Simular revisión</button>}
    </div>
    {canStart && published && <div className="automation-run-launch">
      <h3>Iniciar una ejecución</h3>
      {!invoices ? <button className="button secondary" disabled={busy} onClick={() => void action(listInvoices)}>Cargar facturas aptas</button>
        : <div className="actions">
          <label>Factura para ejecutar<select value={selected} onChange={e => setSelected(e.target.value)}>
            <option value="">Seleccioná una factura</option>
            {invoices.map(invoice => <option key={invoice.id} value={invoice.id}>{invoice.invoice_number} · {invoice.supplier}</option>)}
          </select></label>
          {invoiceOffset !== null && <button className="button secondary" disabled={busy}
            onClick={() => void action(listInvoices)}>Más facturas</button>}
          <button className="button primary" disabled={!selected || busy} onClick={() => void action(async () => {
            if (key.current?.invoice !== selected || key.current.revision !== published.revision) {
              key.current = { invoice: selected, revision: published.revision, token: crypto.randomUUID() }
            }
            const run = await automation.execute(workflow.id, published.revision, selected, key.current.token)
            location.assign(href('execution', run.id))
          })}><Play size={17} /> Iniciar revisión {published.revision}</button>
        </div>}
    </div>}
    {sample && <section className="automation-simulation" aria-label="Resultado simulación">
      <h3>Ruta prevista</h3>
      <ol>{sample.map(step => <li key={step.node_id}>
        <strong>{nodeLabels[step.kind as NodeType] ?? step.kind}</strong>
        <span>{step.branch ? outputLabels[step.branch as Output] : 'Cierre'}</span>
        <details><summary>Evidencia de simulación</summary><pre>{JSON.stringify(step.explanation, null, 2)}</pre></details>
      </li>)}</ol>
    </section>}
    <details className="automation-history"><summary><GitBranch size={18} /> Historial de versiones</summary>
      <div className="automation-rows">{history.map(item => <div className="automation-row" key={item.revision}>
        <span><strong>Revisión {item.revision} · {item.name}</strong><small>{item.event ?? 'Manual'} · {new Date(item.saved_at).toLocaleString('es-CR')}</small></span>
        <span className="automation-tag" data-state={item.state}>{versionLabels[item.state]}</span>
        <button className="button secondary" disabled={busy} onClick={() => void action(async () => {
          const version = await automation.version(workflow.id, item.revision)
          const previous = history.find(entry => entry.revision === item.revision - 1)
          setSeenVersion(version)
          setComparison(previous ? await automation.version(workflow.id, previous.revision) : undefined)
        })}>Abrir revisión {item.revision}</button>
      </div>)}</div>
      {nextOffset !== null && <button className="button secondary" disabled={busy} onClick={() => void action(async () => {
        const page = await automation.versions(workflow.id, nextOffset)
        setHistory(previous => [...previous, ...page.items]); setNextOffset(page.next_offset)
      })}>Más revisiones</button>}
    </details>
    {seenVersion && <section className="automation-version-preview">
      <div className="automation-section-title"><h3>Revisión {seenVersion.revision} · Solo lectura</h3>
        <button className="button secondary" onClick={() => setSeenVersion(undefined)}>Cerrar revisión</button></div>
      {comparison && <p>{difference(comparison.graph, seenVersion.graph)}</p>}
      <ReactFlowProvider key={seenVersion.revision}><GraphCanvas graph={seenVersion.graph} busy={false} readOnly
        canvasRef={canvas} onSelect={() => {}} onConnect={() => {}} onNodesChange={() => {}} onEdgesChange={() => {}} /></ReactFlowProvider>
    </section>}
  </section>
}

const versionLabels: Record<Version['state'], string> = {
  DRAFT: 'Borrador', VALIDATED: 'Validada', PUBLISHED: 'Publicada', RETIRED: 'Retirada', DISABLED: 'Deshabilitada',
}
function difference(previous: VersionDetail['graph'], current: VersionDetail['graph']) {
  const old = new Map(previous.nodes.map(node => [node.id, node]))
  const ids = new Set(current.nodes.map(node => node.id))
  const added = current.nodes.filter(node => !old.has(node.id)).map(node => node.name)
  const removed = previous.nodes.filter(node => !ids.has(node.id)).map(node => node.name)
  const edited = current.nodes.filter(node => old.has(node.id) && JSON.stringify(old.get(node.id)) !== JSON.stringify(node)).map(node => node.name)
  const oldLinks = new Set(previous.edges.map(edge => [edge.source, edge.source_handle, edge.target].join('→')))
  const currentLinks = new Set(current.edges.map(edge => [edge.source, edge.source_handle, edge.target].join('→')))
  const addedLinks = [...currentLinks].filter(value => !oldLinks.has(value)).length
  const removedLinks = [...oldLinks].filter(value => !currentLinks.has(value)).length
  return [
    added.length ? 'Agregados ' + added.join(', ') : undefined,
    removed.length ? 'Eliminados ' + removed.join(', ') : undefined,
    edited.length ? 'Modificados ' + edited.join(', ') : undefined,
    addedLinks || removedLinks ? addedLinks + ' conexiones agregadas y ' + removedLinks + ' retiradas' : undefined,
  ].filter(Boolean).join(' · ') || 'El grafo coincide con la revisión anterior.'
}
