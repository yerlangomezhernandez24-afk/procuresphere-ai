import type { Graph, NodeType, Output, Position, WorkflowEdge, WorkflowNode } from './contracts'

export const outputs: Record<NodeType, readonly Output[]> = {
  start: ['next'], task: ['next'], condition: ['yes', 'no'], human_approval: ['next'], end: [],
  inspect_invoice: ['next'], reconcile: ['next'], wait_receipt: ['next', 'timeout'], delay: ['next'],
  review_invoice: ['yes', 'no', 'information', 'timeout'], notification: ['next'], summary: ['next'], ai_investigate: ['yes', 'no'],
}

export const nodeLabels: Record<NodeType, string> = {
  start: 'Inicio', task: 'Tarea', condition: 'Condición', human_approval: 'Aprobación humana', end: 'Fin',
  inspect_invoice: 'Consultar factura', reconcile: 'Conciliar factura', wait_receipt: 'Esperar recepción',
  delay: 'Pausa programada', review_invoice: 'Revisión financiera', notification: 'Aviso interno', summary: 'Resumen de ejecución',
  ai_investigate: 'Consultar evidencia de conciliación',
}

export const outputLabels: Record<Output, string> = { next: 'Siguiente', yes: 'Sí', no: 'No', information: 'Pide información', timeout: 'Vencido' }

export function makeNode(type: NodeType, position: Position, id: string = crypto.randomUUID()): WorkflowNode {
  const common = { id, name: nodeLabels[type], description: '', position }
  switch (type) {
    case 'task': return { ...common, type, config: { instruction: '' } }
    case 'condition': return { ...common, type, config: { rule: '' } }
    case 'human_approval': return { ...common, type, config: { role: '' } }
    case 'wait_receipt': return { ...common, type, config: { seconds: 86400 } }
    case 'delay': return { ...common, type, config: { seconds: 10 } }
    case 'review_invoice': return { ...common, type, config: { seconds: 86400, priority: 'NORMAL' } }
    case 'notification': return { ...common, type, config: { message: '' } }
    default: return { ...common, type, config: {} }
  }
}

export function blankGraph(): Graph {
  const start = makeNode('start', { x: 0, y: 0 })
  const end = makeNode('end', { x: 0, y: 228 })
  return { nodes: [start, end], edges: [
    { id: crypto.randomUUID(), source: start.id, target: end.id, source_handle: 'next' },
  ] }
}

export function canConnect(graph: Graph, source: string, target: string, handle: Output): boolean {
  const from = graph.nodes.find((node) => node.id === source)
  const to = graph.nodes.find((node) => node.id === target)
  return Boolean(from && to && source !== target && to.type !== 'start' && outputs[from.type].includes(handle)
    && !graph.edges.some((edge) => edge.source === source && edge.source_handle === handle))
}

export function removeNodes(graph: Graph, ids: ReadonlySet<string>): Graph {
  return {
    nodes: graph.nodes.filter((node) => !ids.has(node.id)),
    edges: graph.edges.filter((edge) => !ids.has(edge.source) && !ids.has(edge.target)),
  }
}

export function connect(graph: Graph, edge: WorkflowEdge): Graph {
  return canConnect(graph, edge.source, edge.target, edge.source_handle)
    ? { ...graph, edges: [...graph.edges, edge] } : graph
}

