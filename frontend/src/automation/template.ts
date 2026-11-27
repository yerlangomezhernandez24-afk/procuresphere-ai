import type { Graph, NodeType, Output } from '../workflows/contracts'
import { makeNode } from '../workflows/graph'

export function reconciliationTemplate(): Graph {
  const nodes: [string, NodeType, string, number, number][] = [
    ['start', 'start', 'Factura validada', 298, 0], ['match', 'reconcile', 'Conciliación inicial', 298, 110],
    ['check', 'condition', '¿Lista para revisión?', 298, 220], ['review', 'review_invoice', 'Revisión independiente', 20, 465],
    ['receiving', 'condition', '¿Falta recepción?', 578, 330], ['wait', 'wait_receipt', 'Recepción adicional', 578, 440],
    ['again', 'reconcile', 'Segunda conciliación', 578, 550],
    ['verify', 'condition', '¿Coinciden las tres fuentes?', 578, 660],
    ['done', 'end', 'Decisión registrada', 20, 790], ['blocked', 'end', 'Cerrar con seguimiento', 578, 790],
  ]
  const connections: [string, Output, string][] = [
    ['start', 'next', 'match'], ['match', 'next', 'check'], ['check', 'yes', 'review'], ['check', 'no', 'receiving'],
    ['receiving', 'yes', 'wait'], ['receiving', 'no', 'blocked'],
    ['wait', 'next', 'again'], ['wait', 'timeout', 'blocked'], ['again', 'next', 'verify'],
    ['verify', 'yes', 'review'], ['verify', 'no', 'blocked'], ['review', 'yes', 'done'], ['review', 'no', 'blocked'],
    ['review', 'information', 'blocked'], ['review', 'timeout', 'blocked'],
  ]
  return {
    nodes: nodes.map(([id, type, name, x, y]) => {
      const node = { ...makeNode(type, { x, y }, id), name }
      if (node.type === 'condition') node.config.expression = {
        field: id === 'receiving' ? 'missing_receipt' : 'invoice_state', operator: 'equals',
        value: id === 'receiving' ? true : 'REVIEW_PENDING', currency: null,
      }
      return node
    }),
    edges: connections.map(([source, source_handle, target], i) => ({ id: 'edge' + i, source, source_handle, target })),
  }
}
