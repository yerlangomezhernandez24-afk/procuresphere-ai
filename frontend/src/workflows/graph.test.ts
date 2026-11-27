import { describe, expect, it } from 'vitest'
import type { Graph, WorkflowEdge } from './contracts'
import { blankGraph, canConnect, connect, makeNode, removeNodes } from './graph'

const point = { x: 10, y: 20 }
const start = makeNode('start', point, 'start')
const end = makeNode('end', point, 'end')
const task = makeNode('task', point, 'task')
const condition = makeNode('condition', point, 'condition')
const empty: Graph = { nodes: [start, task, condition, end], edges: [] }
const edge: WorkflowEdge = { id: 'start-task', source: start.id, target: task.id, source_handle: 'next' }

describe('graph editing', () => {
  it('creates a starting graph with usable endpoints', () => {
    const graph = blankGraph()
    expect(graph.nodes.map((node) => node.type)).toEqual(['start', 'end'])
    expect(graph.edges[0]).toMatchObject({ source: graph.nodes[0].id, target: graph.nodes[1].id })
  })

  it('provides typed default configuration for each node', () => {
    expect(makeNode('human_approval', point).config).toEqual({ role: '' })
    expect(condition.config).toEqual({ rule: '' })
    expect(task.config).toEqual({ instruction: '' })
  })

  it('rejects invalid inputs, missing nodes, and self-edges', () => {
    expect(canConnect(empty, 'task', 'start', 'next')).toBe(false)
    expect(canConnect(empty, 'end', 'task', 'next')).toBe(false)
    expect(canConnect(empty, 'condition', 'end', 'next')).toBe(false)
    expect(canConnect(empty, 'task', 'missing', 'next')).toBe(false)
    expect(canConnect(empty, 'task', 'task', 'next')).toBe(false)
  })

  it('allows a connection per output and independent decision branches', () => {
    const linked = connect(empty, edge)
    expect(linked.edges).toEqual([edge])
    expect(connect(linked, { ...edge, id: 'another', target: end.id })).toBe(linked)
    const yes = connect(linked, { id: 'yes', source: condition.id, target: end.id, source_handle: 'yes' })
    expect(canConnect(yes, 'condition', 'end', 'no')).toBe(true)
    expect(empty.edges).toHaveLength(0)
  })

  it('removes incoming and outgoing edges with the deleted node', () => {
    const graph = connect(connect(empty, edge), { id: 'task-end', source: 'task', target: 'end', source_handle: 'next' })
    const pruned = removeNodes(graph, new Set(['task']))
    expect(pruned.nodes.map((node) => node.id)).toEqual(['start', 'condition', 'end'])
    expect(pruned.edges).toEqual([])
  })
})

