import { ReactFlowProvider, useReactFlow } from '@xyflow/react'
import type { Connection } from '@xyflow/react'
import { BadgeCheck, ChevronLeft, CircleAlert, GitCommitHorizontal, Maximize2, Minimize2, Plus, Save, ScanLine, Search } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { api, ApiError, errorMessage } from '../api'
import { automation } from '../automation/client'
import type { Catalog } from '../automation/client'
import { reconciliationTemplate } from '../automation/template'
import { href } from '../navigation'
import { ErrorNotice, Loading, ModeNotice } from '../ui'
import type { Graph, NodeType, Output, Validation, Workflow, WorkflowWrite } from './contracts'
import { blankGraph, connect, makeNode, nodeLabels, removeNodes } from './graph'
import { GraphCanvas, nodeIcons, nodeSize } from './GraphCanvas'
import type { Selection } from './GraphCanvas'
import { Inspector } from './Inspector'

const WorkflowPanel = lazy(() => import('../automation/WorkflowPanel').then(module => ({ default: module.WorkflowPanel })))
const types: NodeType[] = ['start', 'task', 'condition', 'human_approval', 'end']

export function Studio({ workflowId, readOnly = false, advanced = false, enabled = false, permissions = [] }: {
  workflowId?: string; readOnly?: boolean; advanced?: boolean; enabled?: boolean; permissions?: string[]
}) {
  const [loaded, setLoaded] = useState<Workflow>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!workflowId) return
    let active = true
    api.get(workflowId).then(
      (result) => { if (active) setLoaded(result) },
      (cause: unknown) => { if (active) setError(errorMessage(cause)) },
    )
    return () => { active = false }
  }, [attempt, workflowId])

  if (error) return <div className="page-stack"><h1>Workflow Studio</h1>
    <ErrorNotice message={error}><div className="actions">
      <button className="button secondary" onClick={() => { setError(''); setAttempt(attempt + 1) }}>Reintentar</button>
      <a className="button secondary" href={href('library')}>Volver a biblioteca</a>
    </div></ErrorNotice>
  </div>
  if (workflowId && !loaded) return <Loading>Cargando el workflow…</Loading>
  if (!workflowId && readOnly) return <ErrorNotice message="Tu rol puede consultar workflows guardados.">
    <a className="button secondary" href={href('library')}>Abrir biblioteca</a>
  </ErrorNotice>
  return <ReactFlowProvider><Editor initial={loaded} readOnly={readOnly} advanced={advanced} enabled={enabled} permissions={permissions} /></ReactFlowProvider>
}

function Editor({ initial, readOnly, advanced, enabled, permissions }: {
  initial?: Workflow; readOnly: boolean; advanced: boolean; enabled: boolean; permissions: string[]
}) {
  const [workflow, setWorkflow] = useState<WorkflowWrite>(() => initial
    ? { name: initial.name, description: initial.description, status: initial.status, graph: initial.graph }
    : { name: 'Nuevo workflow', description: '', status: 'draft', graph: blankGraph() })
  const [saved, setSaved] = useState(initial)
  const [dirty, setDirty] = useState(false)
  const [selected, setSelected] = useState<Selection>()
  const [validation, setValidation] = useState<Validation | undefined>(initial?.validation)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [conflict, setConflict] = useState(false)
  const [catalog, setCatalog] = useState<Catalog[]>([])
  const [librarySearch, setLibrarySearch] = useState('')
  const [category, setCategory] = useState('')
  const [expanded, setExpanded] = useState(false)
  useEffect(() => {
    if (!advanced) return
    let alive = true
    automation.catalog().then(items => { if (alive) setCatalog(items) },
      (failure: unknown) => { if (alive) setError(errorMessage(failure)) })
    return () => { alive = false }
  }, [advanced])
  const [busy, setBusy] = useState<'save' | 'validate'>()
  const canvasRef = useRef<HTMLDivElement>(null)
  const flow = useReactFlow()

  useEffect(() => {
    if (!dirty) return
    function confirmExit(event: BeforeUnloadEvent) {
      event.preventDefault()
    }
    window.addEventListener('beforeunload', confirmExit)
    return () => window.removeEventListener('beforeunload', confirmExit)
  }, [dirty])

  function editGraph(update: (graph: Graph) => Graph, structureChanged = true) {
    setWorkflow((previous) => ({ ...previous, graph: update(previous.graph) }))
    setDirty(true)
    setNotice('')
    if (structureChanged) setValidation(undefined)
  }

  function addNode(type: NodeType, screenPoint?: { x: number; y: number }) {
    const box = canvasRef.current?.getBoundingClientRect()
    if (!box || workflow.graph.nodes.length >= 150) return
    const center = flow.screenToFlowPosition(screenPoint ?? { x: box.left + box.width / 2, y: box.top + box.height / 2 })
    const preferred = { x: center.x - nodeSize.width / 2, y: center.y - nodeSize.height / 2 }
    const before = flow.screenToFlowPosition({ x: box.left + 12, y: box.top + 12 })
    const after = flow.screenToFlowPosition({ x: box.right - 12, y: box.bottom - 48 })
    const candidates = [[0, 0], [0, 94], [0, -94], [236, 0], [-236, 0], [236, 94], [-236, 94]]
      .map(([x, y]) => ({ x: preferred.x + x, y: preferred.y + y }))
    const free = candidates.filter((point) => workflow.graph.nodes.every((node) =>
      Math.abs(node.position.x - point.x) >= nodeSize.width + 8
      || Math.abs(node.position.y - point.y) >= nodeSize.height + 8))
    const position = free.find((point) => point.x >= before.x && point.y >= before.y
      && point.x + nodeSize.width <= after.x && point.y + nodeSize.height <= after.y)
      ?? free[0] ?? {
        x: preferred.x,
        y: Math.max(preferred.y, ...workflow.graph.nodes.map((node) => node.position.y + 94)),
      }
    const node = makeNode(type, position)
    editGraph((graph) => ({ ...graph, nodes: [...graph.nodes, node] }))
    setSelected({ kind: 'node', id: node.id })
    if (position.x < before.x || position.y < before.y
      || position.x + nodeSize.width > after.x || position.y + nodeSize.height > after.y) {
      void flow.setCenter(position.x + nodeSize.width / 2, position.y + nodeSize.height / 2, { zoom: flow.getZoom() })
    }
  }

  function addEdge(source: string, target: string, output: Output) {
    if (workflow.graph.edges.length >= 400) return
    const edge = { id: crypto.randomUUID(), source, target, source_handle: output }
    editGraph((graph) => connect(graph, edge))
  }

  function dragConnection(connection: Connection) {
    addEdge(connection.source, connection.target, (connection.sourceHandle ?? 'next') as Output)
  }

  async function check() {
    setBusy('validate')
    setError('')
    setNotice('')
    try {
      setValidation(await api.validate(workflow.graph))
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy(undefined)
    }
  }

  async function save() {
    if (!workflow.name.trim() || workflow.graph.nodes.some((node) => !node.name.trim())) {
      setError('El nombre del workflow y de cada nodo es obligatorio.')
      setNotice('')
      return
    }
    setBusy('save')
    setError('')
    setNotice('')
    setConflict(false)
    try {
      const result = await api.save(workflow, saved?.id, saved?.version)
      setSaved(result)
      const { name, description, status, graph } = result
      setWorkflow({ name, description, status, graph })
      setValidation(result.validation)
      setNotice('Revisión ' + result.version + ' guardada.')
      setDirty(false)
      if (!saved) history.replaceState(null, '', href('studio', result.id))
    } catch (cause) {
      if (cause instanceof ApiError) {
        if (cause.detail.validation) setValidation(cause.detail.validation)
        if (cause.status === 409) setConflict(true)
      }
      setError(errorMessage(cause))
    } finally {
      setBusy(undefined)
    }
  }

  const node = selected?.kind === 'node' ? workflow.graph.nodes.find((item) => item.id === selected.id) : undefined
  const edge = selected?.kind === 'edge' ? workflow.graph.edges.find((item) => item.id === selected.id) : undefined
  const validationLabel = validation?.valid ? 'Grafo válido' : validation ? 'Requiere correcciones' : 'Validación pendiente'

  const palette = advanced
    ? [...catalog, ...types.filter(type => type === 'task' || type === 'human_approval').map(type => ({
      kind: type, name: nodeLabels[type], category: 'Diseño histórico', description: 'Disponible como diseño.',
    }))].filter(item => (!category || category === item.category)
      && (item.name + ' ' + item.description).toLowerCase().includes(librarySearch.trim().toLowerCase()))
    : types.map(type => ({ kind: type, name: nodeLabels[type], description: '' }))

  return <div className={'studio' + (expanded ? ' studio-expanded' : '')}>
    <div className="studio-top">
      <a className="back-link" href={href('library')}><ChevronLeft size={16} /> Biblioteca</a>
      <ModeNotice active={enabled && !initial?.is_example} />
    </div>
    <div className="section-heading studio-heading">
      <div className="studio-title"><h1>{workflow.name.trim() || 'Workflow sin nombre'}</h1>
        <div className="studio-meta"><span><GitCommitHorizontal size={16} /> {saved ? 'Revisión ' + saved.version : 'Sin guardar'}</span>
          <span>{initial?.is_example ? 'Ejemplo sintético' : 'Workflow Studio'}</span>
          {dirty && <span className="dirty">Cambios sin guardar</span>}
        </div>
      </div>
      <div className="actions studio-actions">
        {advanced && <button className="button secondary" onClick={() => setExpanded(value => !value)}>
          {expanded ? <Minimize2 size={17} /> : <Maximize2 size={17} />}{expanded ? 'Salir de vista ampliada' : 'Ampliar editor'}
        </button>}
        <button className="button secondary" disabled={!!busy} onClick={() => void check()}>
          <ScanLine size={18} /> {busy === 'validate' ? 'Validando…' : 'Validar'}</button>
        {readOnly ? <span className="badge">Solo lectura</span>
          : <button className="button primary" disabled={!!busy || Boolean(saved && !dirty)} onClick={() => void save()}>
            <Save size={17} /> {busy === 'save' ? 'Guardando…' : advanced && saved ? 'Guardar revisión' : 'Guardar'}</button>}
      </div>
    </div>
    {error && <ErrorNotice message={error}>
      {conflict && saved && <a className="button secondary" href={href('studio', saved.id)}>Abrir última revisión</a>}
    </ErrorNotice>}
    {notice && <div className="save-notice" role="status"><BadgeCheck size={17} /> {notice}</div>}
    <div className="editor">
      <section className="editor-left" aria-label="Editor de grafos">
        {!readOnly && <div className="node-palette">
          <span className="palette-title"><Plus size={17} /> Agregar nodo</span>
          {advanced && <div className="automation-palette-filter">
            <label><Search size={15} /> Buscar nodos<input value={librarySearch} onChange={e => setLibrarySearch(e.target.value)} /></label>
            <label>Categoría<select value={category} onChange={e => setCategory(e.target.value)}>
              <option value="">Todas</option>{[...new Set(catalog.map(item => item.category).concat('Diseño histórico'))].map(item =>
                <option key={item} value={item}>{item}</option>)}
            </select></label>
            {!saved && <button className="button secondary" onClick={() => {
              if (dirty && !window.confirm('¿Reemplazar el grafo sin guardar con la plantilla?')) return
              editGraph(reconciliationTemplate)
              setSelected(undefined)
              setTimeout(() => void flow.fitView({ padding: 0.12, maxZoom: 1 }), 45)
            }}>Usar flujo de conciliación</button>}
          </div>}
          <div className="palette-options">{palette.map((entry) => {
            const type = entry.kind as NodeType
            const Icon = nodeIcons[type]
            return <button className="palette-button" key={type} disabled={!!busy || workflow.graph.nodes.length >= 150}
              title={entry.description} draggable={advanced} onDragStart={advanced ? e => {
                e.dataTransfer.setData('application/x-procure-node', type)
                e.dataTransfer.effectAllowed = 'copy'
              } : undefined}
              onClick={() => addNode(type)} aria-label={'Agregar ' + nodeLabels[type]}>
              <Icon size={16} className={'palette-icon ' + type} />{nodeLabels[type]}
            </button>
          })}{advanced && !palette.length && <span>Sin nodos para esta búsqueda.</span>}</div>
        </div>}
        <GraphCanvas graph={workflow.graph} selected={selected} busy={!!busy} readOnly={readOnly}
          validation={validation} canvasRef={canvasRef} onSelect={setSelected} onConnect={dragConnection}
          onPaletteDrop={advanced && !readOnly ? e => {
            e.preventDefault()
            const kind = e.dataTransfer.getData('application/x-procure-node')
            if (Object.hasOwn(nodeLabels, kind) && !busy) addNode(kind as NodeType, { x: e.clientX, y: e.clientY })
          } : undefined}
          onNodesChange={(changes) => {
            const selections = changes.filter((change) => change.type === 'select')
            const item = selections.find((change) => change.selected)
            if (item) setSelected({ kind: 'node', id: item.id })
            else if (selected?.kind === 'node' && selections.some((change) => change.id === selected.id)) setSelected(undefined)
            const removed = new Set(changes.filter((change) => change.type === 'remove').map((change) => change.id))
            const moved = new Map(changes.flatMap((change) =>
              change.type === 'position' && change.position ? [[change.id, change.position] as const] : []))
            if (removed.size || moved.size) {
              editGraph((graph) => {
                const remaining = removed.size ? removeNodes(graph, removed) : graph
                if (!moved.size) return remaining
                return { ...remaining, nodes: remaining.nodes.map((item) => {
                  const position = moved.get(item.id)
                  return position ? { ...item, position } : item
                }) }
              }, removed.size > 0)
            }
          }}
          onEdgesChange={(changes) => {
            const selections = changes.filter((change) => change.type === 'select')
            const item = selections.find((change) => change.selected)
            if (item) setSelected({ kind: 'edge', id: item.id })
            else if (selected?.kind === 'edge' && selections.some((change) => change.id === selected.id)) setSelected(undefined)
            const removed = new Set(changes.filter((change) => change.type === 'remove').map((change) => change.id))
            if (removed.size) editGraph((graph) => ({ ...graph, edges: graph.edges.filter((item) => !removed.has(item.id)) }))
          }} />
        <div className="canvas-footer">
          <span>{workflow.graph.nodes.length} {workflow.graph.nodes.length === 1 ? 'nodo' : 'nodos'} · {workflow.graph.edges.length} {workflow.graph.edges.length === 1 ? 'conexión' : 'conexiones'}</span>
          <span role="status" className={'graph-status ' + (validation ? (validation.valid ? 'valid' : 'invalid') : '')}>
            {validation?.valid ? <BadgeCheck size={16} /> : <CircleAlert size={16} />}{validationLabel}
          </span>
        </div>
      </section>
      <Inspector workflow={workflow} node={node} edge={edge} disabled={!!busy || readOnly} advanced={advanced}
        onDuplicateNode={item => {
          if (workflow.graph.nodes.length >= 150) return
          const copy = { ...item, id: crypto.randomUUID(), name: (item.name.slice(0, 92) + ' (copia)'),
            position: { x: item.position.x + 34, y: item.position.y + 82 } }
          editGraph(graph => ({ ...graph, nodes: [...graph.nodes, copy] }))
          setSelected({ kind: 'node', id: copy.id })
        }}
        onShowWorkflow={() => setSelected(undefined)}
        onSelectNode={(id) => setSelected(id ? { kind: 'node', id } : undefined)}
        onWorkflow={(patch) => { setWorkflow((prev) => ({ ...prev, ...patch })); setDirty(true); setNotice('') }}
        onNode={(updated) => editGraph((graph) => ({
          ...graph, nodes: graph.nodes.map((item) => item.id === updated.id ? updated : item),
        }))}
        onConnect={addEdge}
        onDeleteNode={(id) => { editGraph((graph) => removeNodes(graph, new Set([id]))); setSelected(undefined) }}
        onDeleteEdge={(id) => {
          editGraph((graph) => ({ ...graph, edges: graph.edges.filter((item) => item.id !== id) })); setSelected(undefined)
        }} />
    </div>
    {validation && !validation.valid && <section className="validation-panel" aria-label="Errores del grafo">
      <h2><CircleAlert size={19} /> Errores de validación <span>{validation.issues.length}</span></h2>
      <ul>{validation.issues.map((issue, index) => <li key={index}>
        {issue.node_id || issue.edge_id
          ? <button onClick={() => {
            if (issue.node_id) setSelected({ kind: 'node', id: issue.node_id })
            else if (issue.edge_id) setSelected({ kind: 'edge', id: issue.edge_id })
          }}>{issue.message}</button>
          : issue.message}
      </li>)}</ul>
    </section>}
    {advanced && saved && <Suspense fallback={<Loading>Cargando historial y publicación…</Loading>}>
      <WorkflowPanel workflow={saved} dirty={dirty} enabled={enabled} permissions={permissions} onValidate={setValidation} />
    </Suspense>}
  </div>
}

