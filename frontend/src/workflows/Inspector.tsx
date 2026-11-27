import { Copy, Link2, Settings2, Trash2 } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import type { Graph, Output, WorkflowEdge, WorkflowNode, WorkflowWrite } from './contracts'
import { canConnect, nodeLabels, outputLabels, outputs } from './graph'
import { RuntimeProperties } from './RuntimeProperties'

export function Inspector({ workflow, node, edge, disabled, onWorkflow, onNode, onConnect,
  onDeleteNode, onDeleteEdge, onSelectNode, onShowWorkflow, onDuplicateNode, advanced }: {
    workflow: WorkflowWrite; node?: WorkflowNode; edge?: WorkflowEdge; disabled: boolean
    onWorkflow: (patch: Partial<Omit<WorkflowWrite, 'graph'>>) => void
    onNode: (node: WorkflowNode) => void
    onConnect: (source: string, target: string, output: Output) => void
    onDeleteNode: (id: string) => void; onDeleteEdge: (id: string) => void
    onDuplicateNode: (node: WorkflowNode) => void; advanced: boolean
    onSelectNode: (id: string) => void; onShowWorkflow: () => void
  }) {
  return <aside className="inspector" aria-label="Inspector">
    <div className="inspector-head"><span className="feature-icon"><Settings2 size={18} /></span>
      <div><h2>Inspector</h2><p>{node ? 'Propiedades del nodo' : edge ? 'Propiedades de la conexión' : 'Propiedades del workflow'}</p></div>
    </div>
    <div className="inspector-tabs">
      <button aria-pressed={!node && !edge} onClick={onShowWorkflow}>Workflow</button>
      <span className={node || edge ? 'active' : ''}>{edge ? 'Conexión' : 'Nodo'}</span>
    </div>
    <fieldset className="inspector-fields" disabled={disabled}>
      <label>Seleccionar nodo
        <select value={node?.id ?? ''} onChange={(event) => onSelectNode(event.target.value)}>
          <option value="">Seleccioná un nodo</option>
          {workflow.graph.nodes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      {node ? <NodeProperties key={node.id} node={node} graph={workflow.graph} onNode={onNode}
        onConnect={onConnect} onDelete={() => onDeleteNode(node.id)} advanced={advanced}
        onDuplicate={() => onDuplicateNode(node)} />
      : edge ? <div className="field-stack">
        <p className="inspector-summary">{workflow.graph.nodes.find((item) => item.id === edge.source)?.name}
          {' → '}{workflow.graph.nodes.find((item) => item.id === edge.target)?.name}
          {' · '}{outputLabels[edge.source_handle]}</p>
        <button className="button danger" onClick={() => onDeleteEdge(edge.id)}><Trash2 size={16} /> Eliminar conexión</button>
      </div>
      : <div className="field-stack">
        <label>Nombre del workflow<input value={workflow.name} maxLength={100}
          onChange={(event) => onWorkflow({ name: event.target.value })} /></label>
        <label>Descripción del workflow<textarea value={workflow.description} rows={3} maxLength={1000}
          onChange={(event) => onWorkflow({ description: event.target.value })} /></label>
        <label>Estado al guardar
          <select value={workflow.status} onChange={(event) =>
            onWorkflow({ status: event.target.value === 'ready' ? 'ready' : 'draft' })}>
            <option value="draft">Borrador</option><option value="ready">Diseño listo</option>
          </select>
        </label>
        <p className="field-hint">Un diseño listo requiere un grafo válido. Podés guardar un grafo incompleto como borrador.</p>
      </div>}
    </fieldset>
  </aside>
}

function NodeProperties({ node, graph, onNode, onConnect, onDelete, advanced, onDuplicate }: {
  node: WorkflowNode; graph: Graph; onNode: (node: WorkflowNode) => void
  onConnect: (source: string, target: string, output: Output) => void; onDelete: () => void
  advanced: boolean; onDuplicate: () => void
}) {
  const config = node.type === 'task' ? { label: 'Instrucción', value: node.config.instruction }
    : node.type === 'condition' ? { label: 'Regla de decisión', value: node.config.rule }
    : node.type === 'human_approval' ? { label: 'Rol de aprobación', value: node.config.role } : undefined
  function setConfig(value: string) {
    switch (node.type) {
      case 'task': onNode({ ...node, config: { instruction: value } }); break
      case 'condition': onNode({ ...node, config: { ...node.config, rule: value } }); break
      case 'human_approval': onNode({ ...node, config: { role: value } }); break
    }
  }
  const connections = graph.edges.filter((edge) => edge.source === node.id)
  return <div className="field-stack">
    <span className="inspector-summary">{nodeLabels[node.type]}</span>
    <label>Nombre del nodo<input value={node.name} maxLength={100}
      onChange={(event) => onNode({ ...node, name: event.target.value })} /></label>
    <label>Descripción del nodo<textarea value={node.description} rows={2} maxLength={1000}
      onChange={(event) => onNode({ ...node, description: event.target.value })} /></label>
    {config && <label>{config.label}<textarea value={config.value} rows={2} maxLength={250}
      onChange={(event) => setConfig(event.target.value)} /></label>}
    {advanced && <RuntimeProperties node={node} update={onNode} />}
    {outputs[node.type].length > 0 && <ConnectionForm node={node} graph={graph}
      openOutputs={outputs[node.type].filter((output) => !connections.some((edge) => edge.source_handle === output))}
      onConnect={onConnect} />}
    {advanced && node.type !== 'start' && <button className="button secondary" onClick={onDuplicate}><Copy size={16} /> Duplicar nodo</button>}
    <button className="button danger" onClick={onDelete}><Trash2 size={16} /> Eliminar nodo</button>
  </div>
}

function ConnectionForm({ graph, node, openOutputs, onConnect }: {
  graph: Graph; node: WorkflowNode; openOutputs: readonly Output[]
  onConnect: (source: string, target: string, output: Output) => void
}) {
  const [output, setOutput] = useState<Output>()
  const [target, setTarget] = useState('')
  const selected = output && openOutputs.includes(output) ? output : openOutputs[0]
  const targets = selected ? graph.nodes.filter((item) => canConnect(graph, node.id, item.id, selected)) : []
  const validTarget = targets.some((item) => item.id === target) ? target : ''
  function submit(event: FormEvent) {
    event.preventDefault()
    if (selected && validTarget) {
      onConnect(node.id, validTarget, selected)
      setTarget('')
    }
  }
  if (!selected) return null
  return <form className="connection-form" onSubmit={submit}>
    <h3>Agregar conexión</h3>
    {outputs[node.type].length > 1 && <label>Salida<select value={selected}
      onChange={(event) => setOutput(event.target.value as Output)}>
      {openOutputs.map((item) => <option value={item} key={item}>{outputLabels[item]}</option>)}
    </select></label>}
    <label>Nodo de destino<select value={validTarget} onChange={(event) => setTarget(event.target.value)}>
      <option value="">Seleccioná un destino</option>
      {targets.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>
    <button className="button secondary" disabled={!validTarget}><Link2 size={16} /> Conectar</button>
  </form>
}

