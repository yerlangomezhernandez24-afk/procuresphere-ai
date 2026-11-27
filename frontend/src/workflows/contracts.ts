export type NodeType = 'start' | 'task' | 'condition' | 'human_approval' | 'end'
  | 'inspect_invoice' | 'reconcile' | 'wait_receipt' | 'delay' | 'review_invoice' | 'notification' | 'summary' | 'ai_investigate'
export type RuleField = 'invoice_state' | 'order_state' | 'currency' | 'total' | 'duplicate' | 'has_exceptions'
  | 'reconciliation' | 'review_state' | 'missing_receipt'
export type Operator = 'equals' | 'not_equals' | 'greater_than' | 'greater_than_or_equal' | 'less_than'
  | 'less_than_or_equal' | 'in' | 'exists'
export type Rule = { field: RuleField; operator: Operator; value: string | boolean | string[] | null; currency: string | null }
export type Output = 'next' | 'yes' | 'no' | 'timeout' | 'information'
export type Position = { x: number; y: number }
export type RevisionStatus = 'draft' | 'ready'

type NodeBase = { id: string; name: string; description: string; position: Position }
type Config = {
  start: Record<string, never>
  task: { instruction: string }
  condition: { rule: string; expression?: Rule | null }
  human_approval: { role: string }
  end: Record<string, never>
  inspect_invoice: Record<string, never>
  reconcile: Record<string, never>
  wait_receipt: { seconds: number }
  delay: { seconds: number }
  review_invoice: { seconds: number; priority: 'NORMAL' | 'HIGH' }
  notification: { message: string }
  summary: Record<string, never>
  ai_investigate: Record<string, never>
}
export type WorkflowNode = {
  [K in NodeType]: NodeBase & { type: K; config: Config[K] }
}[NodeType]

export type WorkflowEdge = { id: string; source: string; target: string; source_handle: Output }
export type Graph = { nodes: WorkflowNode[]; edges: WorkflowEdge[] }
export type Issue = { code: string; message: string; node_id: string | null; edge_id: string | null }
export type Validation = { valid: boolean; issues: Issue[] }
export type WorkflowWrite = { name: string; description: string; status: RevisionStatus; graph: Graph }
export type WorkflowSummary = Omit<WorkflowWrite, 'graph'> & {
  id: string; version: number; is_example: boolean; updated_at: string
}
export type Workflow = WorkflowSummary & { graph: Graph; validation: Validation }
export type WorkflowPage = { items: WorkflowSummary[]; next_offset: number | null }
export type SystemStatus = {
  version: string; mode: 'design' | 'controlled_local'; execution_enabled: boolean; database: string; schema_version: number | string; auth_required?: boolean
}

