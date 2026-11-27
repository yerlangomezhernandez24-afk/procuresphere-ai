import { useCallback, useState } from 'react'
import type { Identity } from '../enterprise/types'
import { Heading, Pagination, Resource, localDate, money, timestamp, useResource } from '../enterprise/ui'
import { href } from '../navigation'
import { api2 } from './api'
import type { OrderDetail, ReceiptLine } from './api'
import { Empty, Feedback, GridTable, Section, Stage, orderNumber, quantity, titleOf, useAction } from './ui'

const receivable = ['ISSUED', 'ACKNOWLEDGED', 'PARTIALLY_RECEIVED']

export function OrderDirectory({ external = false }: { external?: boolean }) {
  const [offset, setOffset] = useState(0)
  const list = useResource(useCallback(() => api2.orders(offset, external), [offset, external]))
  return <div className="page-stack">
    <Heading title={external ? 'Mis órdenes' : 'Órdenes de compra'} description={external ? 'Órdenes emitidas a tu empresa.' : 'Órdenes desde la adjudicación hasta la última entrega.'} />
    <Resource resource={list}>{data => <Section title={external ? 'Órdenes emitidas' : 'Órdenes de la organización'}>
      {data.items.length ? <GridTable label="Órdenes de compra" heads={['Orden', 'Proveedor', 'Importe', 'Entrega prevista', 'Estado']}>
        {data.items.map(item => <tr key={item.id}><td><a href={href(external ? 'portal-order' : 'order', item.id)}>{orderNumber(item.number)}</a></td>
          <td>{item.supplier}</td><td>{money(item.currency, item.total)}</td><td>{item.expected_on}</td><td><Stage state={item.state} /></td></tr>)}
      </GridTable> : <Empty>Todavía no hay órdenes de compra visibles.</Empty>}
      <Pagination offset={offset} next={data.next_offset} onPage={setOffset} />
    </Section>}</Resource>
  </div>
}

export function OrderPage({ id, identity, external = false }: { id: string; identity: Identity; external?: boolean }) {
  const resource = useResource(useCallback(() => api2.order(id, external), [id, external]))
  return <Resource resource={resource}>{data =>
    <OrderWorkspace detail={data} identity={identity} external={external} refresh={resource.refresh} />}</Resource>
}

function OrderWorkspace({ detail, identity, external, refresh }: { detail: OrderDetail; identity: Identity; external: boolean; refresh: () => void }) {
  const { order, lines, receipts, commitment, history } = detail
  const [date, setDate] = useState(order.expected_on)
  const [reason, setReason] = useState('')
  const [receiving, setReceiving] = useState(false)
  const [receiptId, setReceiptId] = useState('')
  const action = useAction()
  const canWrite = !external && identity.permissions.includes('order.write')
  const mayReceive = !external && identity.permissions.includes('receipt.write') && receivable.includes(order.state)
  const transition = [
    canWrite && order.state === 'DRAFT' && ['submit', 'Enviar a aprobación'],
    !external && identity.permissions.includes('order.approve') && order.state === 'PENDING_APPROVAL'
      && order.prepared_by !== identity.id && ['approve', 'Aprobar orden'],
    canWrite && order.state === 'APPROVED' && order.approved_by !== identity.id && ['issue', 'Emitir orden'],
    canWrite && receivable.includes(order.state) && ['cancel', 'Cancelar cantidades pendientes'],
    canWrite && order.state === 'FULLY_RECEIVED' && ['close', 'Cerrar orden'],
    external && order.state === 'ISSUED' && ['acknowledge', 'Reconocer orden'],
  ].filter((entry): entry is string[] => Array.isArray(entry))
  function change(name: string) {
    const confirmation: Record<string, string> = {
      approve: '¿Confirmás la aprobación de la orden?',
      issue: 'La emisión convierte la reserva en un compromiso presupuestario. ¿Confirmás la emisión?',
      cancel: 'La cancelación liberará solo las cantidades pendientes. ¿Confirmás la compensación?',
    }
    if (confirmation[name] && !window.confirm(confirmation[name])) return
    const body = { version: order.version, reason: reason || null }
    void action.execute(JSON.stringify([name, body]), key => external
      ? api2.acknowledge(order.id, body, key) : api2.orderAction(order.id, name, body, key), refresh)
  }
  return <div className="page-stack">
    <a className="back-link" href={href(external ? 'portal-orders' : 'orders')}>← {external ? 'Mis órdenes' : 'Órdenes de compra'}</a>
    <Heading title={orderNumber(order.number)} description={external ? 'Orden de compra' : 'Orden de compra · ' + order.supplier}>
      <Stage state={order.state} />
    </Heading>
    <Feedback {...action} />
    <Section title="Datos de la orden" action={!external && <a href={href('rfq', order.rfq_id)}>Ver RFQ de origen</a>}>
      <dl className="budget-totals">
        <div><dt>Importe adjudicado</dt><dd>{money(order.currency, order.total)}</dd></div>
        <div><dt>Entrega prevista</dt><dd>{order.expected_on}</dd></div>
        <div><dt>Emitida</dt><dd>{order.issued_at ? timestamp(order.issued_at) : '—'}</dd></div>
      </dl>
      {order.terms && <p>{order.terms}</p>}
      <GridTable label="Cantidades de la orden" heads={['Línea', 'Ordenado', 'Aceptado', 'Rechazado', 'Pendiente', 'Anulado', 'Total']}>
        {lines.map(line => <tr key={line.position}><td>{line.description}<small>{titleOf(line.unit)}</small></td>
          <td>{quantity(line.quantity)}</td><td>{quantity(line.accepted)}</td><td>{quantity(line.rejected)}</td>
          <td>{quantity(line.pending)}</td><td>{quantity(line.cancelled)}</td><td>{money(order.currency, line.total)}</td>
        </tr>)}
      </GridTable>
    </Section>
    {canWrite && order.state === 'DRAFT' && <Section title="Programación de entrega"><form className="sourcing-form" onSubmit={event => {
      event.preventDefault()
      void action.execute('date', () => api2.editOrder(order.id, { version: order.version, expected_on: date }), refresh)
    }}>
      <label className="business-field">Nueva fecha de entrega<input type="date" min={localDate()} required value={date} onChange={event => setDate(event.target.value)} /></label>
      <div className="button-row"><button className="button secondary" disabled={action.busy || date === order.expected_on}>Guardar fecha</button></div>
    </form></Section>}
    {transition.length > 0 && <Section title="Acciones de la orden">
      {canWrite && transition.some(([name]) => name === 'cancel') && <label className="business-field">Motivo de cancelación
        <input value={reason} maxLength={500} onChange={event => setReason(event.target.value)} />
      </label>}
      <div className="button-row">{transition.map(([name, label]) => <button className={'button ' + (name === 'cancel' ? 'secondary' : 'primary')}
        key={name} disabled={action.busy || name === 'cancel' && !reason.trim()} onClick={() => change(name)}>{label}</button>)}</div>
    </Section>}
    {commitment && <Section title="Compromiso presupuestario" action={identity.permissions.includes('commitment.read') && <a href={href('commitments')}>Ver libro presupuestario</a>}>
      <dl className="budget-totals">
        <div><dt>Compromiso original</dt><dd>{money(commitment.currency, commitment.original)}</dd></div>
        <div><dt>Compromiso vigente</dt><dd>{money(commitment.currency, commitment.held)}</dd></div>
      </dl>
    </Section>}
    <Section title="Recepciones" action={mayReceive && <button className="button primary" onClick={() => setReceiving(!receiving)}>
      {receiving ? 'Cerrar recepción' : 'Registrar recepción'}</button>}>
      {receiving && <ReceiveForm detail={detail} done={refresh} />}
      {receipts.length ? <GridTable label="Recepciones registradas" heads={['Referencia', 'Registrada']}>
        {receipts.map(receipt => <tr key={receipt.id}><td>{external ? receipt.delivery_reference
          : <button className="button secondary" onClick={() => setReceiptId(receipt.id)}>{receipt.delivery_reference}</button>}</td>
          <td>{timestamp(receipt.received_at)}</td></tr>)}
      </GridTable> : <Empty>Aún no hay recepciones.</Empty>}
      {!external && receiptId && <ReceiptRecord order={order.id} id={receiptId} />}
    </Section>
    {history && <Section title="Historial de la orden">
      {history.length ? <GridTable label="Historial de la orden" heads={['Acción', 'Actor', 'Estado', 'Fecha']}>
        {history.map((row, index) => <tr key={row.correlation_id + index}><td>{orderActions[row.action] ?? row.action}</td><td>{row.actor}</td>
          <td>{row.new_state ? titleOf(row.new_state) : '—'}</td><td>{timestamp(row.occurred_at)}</td></tr>)}
      </GridTable> : <Empty>Todavía no hay eventos.</Empty>}
    </Section>}
  </div>
}

const orderActions: Record<string, string> = {
  'order.created': 'Creación', 'order.updated': 'Cambio de fecha', 'order.submit': 'Envío a aprobación',
  'order.approve': 'Aprobación', 'order.issue': 'Emisión', 'order.acknowledged': 'Reconocimiento',
  'order.cancel': 'Cancelación de pendientes', 'order.close': 'Cierre', 'receipt.created': 'Recepción registrada',
}

function ReceiveForm({ detail, done }: { detail: OrderDetail; done: () => void }) {
  const [lines, setLines] = useState<ReceiptLine[]>(detail.lines.filter(line => Number(line.pending) > 0).map(line =>
    ({ position: line.position, delivered: '', accepted: '0', rejected: '0', notes: '' })))
  const [reference, setReference] = useState('')
  const [notes, setNotes] = useState('')
  const action = useAction()
  function editLine(position: number, field: keyof Omit<ReceiptLine, 'position'>, value: string) {
    setLines(rows => rows.map(row => row.position === position ? { ...row, [field]: value } : row))
  }
  return <form className="sourcing-form" onSubmit={event => {
    event.preventDefault()
    const body = { version: detail.order.version, delivery_reference: reference, notes, lines: lines.filter(row => row.delivered !== '') }
    void action.execute(JSON.stringify(body), key => api2.receive(detail.order.id, body, key), done)
  }}>
    <Feedback {...action} />
    <div className="field-grid">
      <label className="business-field">Referencia de entrega<input required value={reference} maxLength={150} onChange={event => setReference(event.target.value)} /></label>
      <label className="business-field">Observaciones de la recepción<input value={notes} maxLength={2000} onChange={event => setNotes(event.target.value)} /></label>
    </div>
    {lines.map(row => {
      const source = detail.lines.find(line => line.position === row.position)!
      const step = source.unit === 'EACH' ? '1' : '0.001'
      return <fieldset key={row.position}><legend>{source.description} · Pendiente {quantity(source.pending)}</legend>
        <div className="field-grid">
          {([['delivered', 'Entregado'], ['accepted', 'Aceptado'], ['rejected', 'Rechazado']] as const).map(([field, title]) =>
            <label className="business-field" key={field}>{title} · línea {row.position}<input type="number" min="0" max={source.pending}
              step={step} value={row[field]} onChange={event => editLine(row.position, field, event.target.value)} /></label>
          )}
          <label className="business-field">Observación · línea {row.position}<input maxLength={2000} value={row.notes}
            required={Number(row.rejected) > 0} onChange={event => editLine(row.position, 'notes', event.target.value)} /></label>
        </div>
      </fieldset>
    })}
    <div className="button-row"><button className="button primary" disabled={action.busy || !lines.some(row => row.delivered !== '')}>Confirmar recepción</button></div>
  </form>
}

function ReceiptRecord({ order, id }: { order: string; id: string }) {
  const receipt = useResource(useCallback(() => api2.receipt(order, id), [order, id]))
  return <Resource resource={receipt}>{record => <div className="sourcing-form">
    <h3>{record.receipt.delivery_reference} · {record.receipt.receiver}</h3>
    <p>{record.receipt.notes}</p>
    <GridTable label="Detalle de recepción" heads={['Línea', 'Entregado', 'Aceptado', 'Rechazado', 'Observación']}>
      {record.lines.map(row => <tr key={row.position}><td>{row.description}</td><td>{quantity(row.delivered)}</td>
        <td>{quantity(row.accepted)}</td><td>{quantity(row.rejected)}</td><td>{row.notes || '—'}</td></tr>)}
    </GridTable>
  </div>}</Resource>
}
