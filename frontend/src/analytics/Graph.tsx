import { Background, Controls, MarkerType, Position, ReactFlow, useNodesInitialized, useReactFlow } from '@xyflow/react'
import type { Edge, Node } from '@xyflow/react'
import { useEffect } from 'react'
import '@xyflow/react/dist/style.css'
import type { Row } from './api'

function FitGraph({ signature }: { signature: string }) {
  const ready = useNodesInitialized()
  const { fitView } = useReactFlow()
  useEffect(() => { if (ready) void fitView({ padding: 0.18, maxZoom: 1.1 }) }, [fitView, ready, signature])
  return null
}

function arrange(items: Row[], transitions: Row[]) {
  const ranks = new Map<string, number>()
  const incoming = new Set(transitions.filter(edge => edge.from !== edge.to).map(edge => String(edge.to)))
  const queue = items.filter(row => !incoming.has(String(row.activity)) || Number(row.starts) > 0).map(row => String(row.activity))
  if (!queue.length && items.length) queue.push(String(items[0].activity))
  queue.forEach(id => ranks.set(id, 0))
  const links = new Map<string, string[]>()
  for (const edge of transitions) {
    const source = String(edge.from)
    links.set(source, [...(links.get(source) ?? []), String(edge.to)])
  }
  for (const id of queue) {
    for (const next of links.get(id) ?? []) {
      if (ranks.has(next)) continue
      ranks.set(next, (ranks.get(id) ?? 0) + 1)
      queue.push(next)
    }
  }
  const columns = 5
  const rankSizes = new Map<number,number>()
  const bandSizes = new Map<number,number>()
  for (const row of items) {
    const rank = ranks.get(String(row.activity)) ?? 0
    const count = (rankSizes.get(rank) ?? 0) + 1
    rankSizes.set(rank,count)
    const band = Math.floor(rank / columns)
    bandSizes.set(band,Math.max(bandSizes.get(band) ?? 1,count))
  }
  const bandStarts = [0]
  for (let band = 0; band < bandSizes.size; band++) {
    bandStarts.push(bandStarts[band] + (bandSizes.get(band) ?? 1) * 82 + 34)
  }
  const slots = new Map<number,number>()
  return items.map<Node>(row => {
    const id = String(row.activity)
    const rank = ranks.get(id) ?? 0
    const band = Math.floor(rank / columns)
    const local = rank % columns
    const forward = band % 2 === 0
    const column = forward ? local : columns - 1 - local
    const slot = slots.get(rank) ?? 0
    slots.set(rank,slot+1)
    const sourcePosition = local === columns-1 ? Position.Bottom : forward ? Position.Right : Position.Left
    const targetPosition = local === 0 && band > 0 ? Position.Top : forward ? Position.Left : Position.Right
    return { id, position: { x: column * 255, y: bandStarts[band] + slot * 82 }, sourcePosition, targetPosition,
      data: { label: <><strong>{id}</strong><small>{String(row.cases)} casos · {String(row.occurrences)} ocurrencias</small></> } }
  })
}

export function ObservedGraph({ nodes, edges, duration }: { nodes: Row[]; edges: Row[]; duration: boolean }) {
  if (!nodes.length) return <p className="pa-empty">La perspectiva seleccionada aún no tiene eventos.</p>
  const linked = new Set(edges.flatMap(row => [String(row.from), String(row.to)]))
  const activities = arrange(edges.length ? nodes.filter(row => linked.has(String(row.activity))) : nodes, edges)
  const max = Math.max(1,...edges.map(row => Number(row.occurrences)))
  const transitions = edges.map<Edge>(row => {
    const source = String(row.from)
    const target = String(row.to)
    const count = Number(row.occurrences)
    const median = Number(row.median_seconds)
    return { id: source + ':' + target, source, target, type: 'smoothstep',
      label: duration ? (row.median_seconds == null ? '—' : median < 60 ? median + ' s' : (median/60).toFixed(1) + ' min') : String(count),
      markerEnd: { type: MarkerType.ArrowClosed, color: '#407b76' },
      style: { stroke: '#407b76', strokeWidth: 1.1 + 2 * count/max },
      labelStyle: { fill: '#184e4c', fontWeight: 700, fontSize: 11 }, labelBgStyle: { fill: '#f5fbfa' },
    }
  })
  return <div className="pa-graph" role="region" aria-label="Grafo de transiciones observadas">
    <ReactFlow nodes={activities} edges={transitions} fitView minZoom={0.18} maxZoom={1.6} nodesDraggable={false}
      nodesConnectable={false} panOnScroll={false} zoomOnScroll={false} proOptions={{ hideAttribution: false }}>
      <Background gap={20} color="#cbdedb" />
      <Controls showInteractive={false} />
      <FitGraph signature={activities.map(node => node.id + ':' + node.position.x + ',' + node.position.y).join('|')} />
    </ReactFlow>
  </div>
}
