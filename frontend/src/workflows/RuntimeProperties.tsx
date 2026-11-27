import type { Operator, Rule, RuleField, WorkflowNode } from './contracts'

const fields: Record<RuleField, string> = {
  invoice_state: 'Estado de factura', order_state: 'Estado de orden', currency: 'Moneda',
  total: 'Importe', duplicate: 'Duplicidad', has_exceptions: 'Excepciones abiertas',
  reconciliation: 'Resultado de conciliación', review_state: 'Estado de revisión', missing_receipt: 'Falta recepción',
}
const operators: Record<Operator, string> = {
  equals: 'Igual a', not_equals: 'Distinto de', greater_than: 'Mayor que',
  greater_than_or_equal: 'Mayor o igual', less_than: 'Menor que',
  less_than_or_equal: 'Menor o igual', in: 'En el conjunto', exists: 'Existe',
}
const ordered: Operator[] = ['greater_than', 'greater_than_or_equal', 'less_than', 'less_than_or_equal']
const initial = (field: RuleField): Rule => ({
  field, operator: 'equals', currency: field === 'total' ? 'USD' : null,
  value: ['duplicate', 'has_exceptions', 'missing_receipt'].includes(field) ? true
    : field === 'invoice_state' ? 'REVIEW_PENDING' : field === 'total' ? '0' : '',
})

export function RuntimeProperties({ node, update }: {
  node: WorkflowNode
  update: (node: WorkflowNode) => void
}) {
  if (node.type === 'condition') {
    const expression = node.config.expression
    function change(value?: Rule) {
      if (node.type === 'condition') update({ ...node, config: { ...node.config, expression: value } })
    }
    if (!expression) return <button type="button" className="button secondary" onClick={() => change(initial('invoice_state'))}>
      Configurar condición ejecutable
    </button>
    const boolean = ['duplicate', 'has_exceptions', 'missing_receipt'].includes(expression.field)
    const allowed: Operator[] = ['equals', 'not_equals', 'exists',
      ...(expression.field === 'total' ? ordered : boolean ? [] : ['in' as const])]
    return <div className="field-stack automation-rule">
      <label>Campo evaluado<select value={expression.field} onChange={(event) => change(initial(event.target.value as RuleField))}>
        {Object.entries(fields).map(([field, label]) => <option key={field} value={field}>{label}</option>)}
      </select></label>
      <label>Operador<select value={expression.operator} onChange={(event) => {
        const operator = event.target.value as Operator
        const fresh = initial(expression.field)
        change({ ...fresh, operator, value: operator === 'exists' ? null : operator === 'in' ? [''] : fresh.value,
          currency: operator === 'exists' ? null : fresh.currency })
      }}>
        {allowed.map((operator) => <option key={operator} value={operator}>{operators[operator]}</option>)}
      </select></label>
      {expression.operator !== 'exists' && (boolean
        ? <label>Valor<select value={String(expression.value)} onChange={(event) => change({ ...expression, value: event.target.value === 'true' })}>
          <option value="true">Sí</option><option value="false">No</option>
        </select></label>
        : <label>{expression.operator === 'in' ? 'Valores separados por comas' : 'Valor'}
          <input value={Array.isArray(expression.value) ? expression.value.join(',') : String(expression.value ?? '')}
            maxLength={100} onChange={(event) => change({ ...expression, value: expression.operator === 'in'
              ? event.target.value.split(',').slice(0, 12) : event.target.value })} /></label>)}
      {expression.currency !== null && <label>Moneda de la regla
        <input value={expression.currency} maxLength={3} onChange={(e) => change({ ...expression, currency: e.target.value.toUpperCase() })} />
      </label>}
    </div>
  }
  if (node.type === 'delay' || node.type === 'wait_receipt' || node.type === 'review_invoice') {
    return <>
      <label>{node.type === 'delay' ? 'Duración (segundos)' : 'Vencimiento (segundos)'}
        <input type="number" min={1} max={node.type === 'delay' ? 86400 : 604800} value={node.config.seconds}
          onChange={(event) => {
            const seconds = Math.max(1, Number(event.target.value))
            if (node.type === 'review_invoice') update({ ...node, config: { ...node.config, seconds } })
            else update({ ...node, config: { seconds } })
          }} />
      </label>
      {node.type === 'review_invoice' && <label>Prioridad
        <select value={node.config.priority} onChange={(event) =>
          update({ ...node, config: { ...node.config, priority: event.target.value === 'HIGH' ? 'HIGH' : 'NORMAL' } })}>
          <option value="NORMAL">Normal</option><option value="HIGH">Alta</option>
        </select></label>}
    </>
  }
  if (node.type === 'notification') return <label>Mensaje del aviso
    <textarea rows={3} maxLength={250} value={node.config.message}
      onChange={(event) => update({ ...node, config: { message: event.target.value } })} />
  </label>
  return null
}
