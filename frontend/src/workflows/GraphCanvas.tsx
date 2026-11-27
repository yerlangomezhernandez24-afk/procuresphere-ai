import {
  Background, BackgroundVariant, Handle, MiniMap, Position, ReactFlow, useReactFlow,
} from '@xyflow/react'
import type { Connection, Edge, EdgeChange, Node, NodeChange, NodeProps } from '@xyflow/react'
import { Bell, BrainCircuit, CircleStop, ClipboardCheck, Clock3, FileSearch, GitBranch, ListTodo, Maximize, Minus, PackageCheck, Play, Plus, Scale, ScrollText, UserRoundCheck } from 'lucide-react'
import { useMemo } from 'react'
import type { DragEvent, RefObject } from 'react'
import type { Graph, Output, Validation, WorkflowNode } from './contracts'
import { canConnect, nodeLabels, outputLabels, outputs } from './graph'

export const nodeIcons = { start: Play, task: ListTodo, condition: GitBranch, human_approval: UserRoundCheck, end: CircleStop,
  inspect_invoice: FileSearch, reconcile: Scale, wait_receipt: PackageCheck, delay: Clock3, review_invoice: ClipboardCheck,
  notification: Bell, summary: ScrollText, ai_investigate: BrainCircuit }
export const nodeSize = { width: 214, height: 64 }

export type Selection = { kind: 'node' | 'edge'; id: string }
type CanvasNode = Node<{ node: WorkflowNode; invalid: boolean; status?: { code: string; label: string } }, 'workflow'>

function GraphNode({ data, selected }: NodeProps<CanvasNode>) {
  const { node, invalid, status } = data
  const Icon = nodeIcons[node.type]
  return <div className={'graph-node ' + node.type + (selected ? ' selected' : '') + (invalid ? ' invalid' : '')}
    data-testid="graph-node" data-node-id={node.id} data-step-state={status?.code}>
    {node.type !== 'start' && <Handle type="target" position={Position.Top} id="in" />}
    <span className={'mini-icon ' + node.type}><Icon size={18} strokeWidth={1.9} /></span>
    <div className="graph-node-text">
      {node.name !== nodeLabels[node.type] && <small>{nodeLabels[node.type]}</small>}
      <strong title={node.name}>{node.name}</strong>{status && <small className="canvas-step-state">{status.label}</small>}
    </div>
    {outputs[node.type].map((handle, i) => <Handle key={handle} type="source" id={handle}
      className={'port-' + handle} position={Position.Bottom}
      style={{ left: ((i + 1) * 100 / (outputs[node.type].length + 1)) + '%' }} />)}
  </div>
}

const nodeTypes = { workflow: GraphNode }
const fit = { padding: 0.16, maxZoom: 1.1 }
const ariaLabels = {
  'node.a11yDescription.default': 'Presioná Enter para seleccionar y Escape para salir.',
  'node.a11yDescription.keyboardDisabled': 'Presioná Enter para seleccionar.',
  'edge.a11yDescription.default': 'Presioná Enter para seleccionar y Escape para salir.',
}
const marker = { type: 'arrowclosed', width: 15, height: 15, color: '#6b829b' } as const

export function GraphCanvas({ graph, selected, busy, readOnly, validation, canvasRef, onSelect, onConnect,
  onNodesChange, onEdgesChange, statuses, onPaletteDrop }: {
    graph: Graph; selected?: Selection; busy: boolean; readOnly: boolean; validation?: Validation
    canvasRef: RefObject<HTMLDivElement | null>; onSelect: (selection?: Selection) => void
    onConnect: (connection: Connection) => void; onNodesChange: (changes: NodeChange<CanvasNode>[]) => void
    onEdgesChange: (changes: EdgeChange[]) => void
    statuses?: Record<string, { code: string; label: string }>
    onPaletteDrop?: (event: DragEvent<HTMLDivElement>) => void
  }) {
  const flow = useReactFlow()
  const { nodes, edges } = useMemo(() => {
    const nodeIssues = new Set(validation?.issues.map((issue) => issue.node_id))
    const edgeIssues = new Set(validation?.issues.map((issue) => issue.edge_id))
    const canvasNodes: CanvasNode[] = graph.nodes.map((node) => ({
      id: node.id, type: 'workflow', position: node.position, data: { node, invalid: nodeIssues.has(node.id), status: statuses?.[node.id] },
      ...nodeSize, measured: nodeSize,
      selected: selected?.kind === 'node' && selected.id === node.id,
      ariaLabel: node.name + ' · ' + nodeLabels[node.type],
    }))
    const byId = new Map(canvasNodes.map((node) => [node.id, node]))
    const canvasEdges: Edge[] = graph.edges.map((edge) => ({
      id: edge.id, source: edge.source, target: edge.target, sourceHandle: edge.source_handle,
      targetHandle: 'in', type: 'smoothstep', markerEnd: marker,
      label: edge.source_handle === 'next' ? undefined : outputLabels[edge.source_handle],
      labelBgPadding: [6, 4], labelBgBorderRadius: 5, labelBgStyle: { fill: '#fff' },
      labelStyle: { fill: '#304660', fontWeight: 700 },
      selected: selected?.kind === 'edge' && selected.id === edge.id,
      style: edgeIssues.has(edge.id) ? { stroke: '#bb3949' } : undefined,
      ariaLabel: (byId.get(edge.source)?.data.node.name ?? edge.source) + ' a '
        + (byId.get(edge.target)?.data.node.name ?? edge.target) + ' · ' + outputLabels[edge.source_handle],
    }))
    return { nodes: canvasNodes, edges: canvasEdges }
  }, [graph, selected, validation, statuses])

  return <div className="canvas" ref={canvasRef} aria-label="Lienzo del workflow"
    onDragOver={onPaletteDrop ? (event) => event.preventDefault() : undefined} onDrop={onPaletteDrop}>
    <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
      fitView fitViewOptions={fit} minZoom={0.15} maxZoom={2} zoomOnScroll={false}
      nodesDraggable={!busy && !readOnly} nodesConnectable={!busy && !readOnly} elementsSelectable={!busy}
      deleteKeyCode={busy || readOnly ? null : ['Delete', 'Backspace']}
      onNodeClick={(_, node) => onSelect({ kind: 'node', id: node.id })}
      onEdgeClick={(_, edge) => onSelect({ kind: 'edge', id: edge.id })}
      onPaneClick={() => onSelect()}
      onConnect={onConnect} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
      isValidConnection={(value) =>
        !busy && canConnect(graph, value.source, value.target, (value.sourceHandle ?? 'next') as Output)}
      ariaLabelConfig={ariaLabels}>
      <Background variant={BackgroundVariant.Dots} gap={21} size={1.5} color="#b9c9d9" />
      <MiniMap className="canvas-map" style={{ width: 124, height: 86 }} ariaLabel="Mapa del workflow" pannable zoomable
        nodeColor={(node) => node.selected ? '#087e74' : '#b5c8dd'} />
    </ReactFlow>
    <div className="canvas-controls" aria-label="Controles de vista">
      <button title="Acercar" aria-label="Acercar" onClick={() => void flow.zoomIn()}><Plus size={19} /></button>
      <button title="Alejar" aria-label="Alejar" onClick={() => void flow.zoomOut()}><Minus size={19} /></button>
      <button title="Ajustar vista" aria-label="Ajustar vista" onClick={() => void flow.fitView(fit)}><Maximize size={17} /></button>
    </div>
    {nodes.length === 0 && <p className="canvas-empty">Agregá un nodo para crear el workflow.</p>}
  </div>
}

