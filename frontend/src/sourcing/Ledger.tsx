import { useCallback, useState } from 'react'
import { Heading, Pagination, Resource, money, timestamp, useResource } from '../enterprise/ui'
import { href } from '../navigation'
import { api2 } from './api'
import type { Commitment } from './api'
import { Empty, GridTable, Section, Stage, orderNumber } from './ui'

export function Commitments({ canReadOrder }: { canReadOrder: boolean }) {
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<Commitment>()
  const commitments = useResource(useCallback(() => api2.commitments(offset), [offset]))
  return <div className="page-stack">
    <Heading title="Libro de compromisos" description="Conversiones de reservas y ajustes por cancelación de órdenes." />
    <Resource resource={commitments}>{data => <Section title="Compromisos por orden">
      {data.items.length ? <GridTable label="Compromisos presupuestarios" heads={['Orden', 'Proveedor', 'Original', 'Vigente', 'Estado', 'Movimientos']}>
        {data.items.map(row => <tr key={row.order_id}><td>{canReadOrder ? <a href={href('order', row.order_id)}>{orderNumber(row.number)}</a>
          : orderNumber(row.number)}</td><td>{row.supplier}</td><td>{money(row.currency, row.original)}</td>
          <td>{money(row.currency, row.held)}</td><td><Stage state={row.state} /></td>
          <td><button className="button secondary" onClick={() => setSelected(row)}>Ver movimientos</button></td>
        </tr>)}
      </GridTable> : <Empty>Los compromisos aparecen al emitir una orden de compra.</Empty>}
      <Pagination offset={offset} next={data.next_offset} onPage={setOffset} />
    </Section>}</Resource>
    {selected && <MovementLog item={selected} />}
  </div>
}

function MovementLog({ item }: { item: Commitment }) {
  const log = useResource(useCallback(() => api2.movements(item.order_id), [item.order_id]))
  return <Section title={'Movimientos · ' + orderNumber(item.number)}>
    <dl className="budget-totals">
      {[
        ['Asignado', item.allocated], ['Reservas pendientes', item.pending_reservations],
        ['Comprometido', item.committed], ['Disponible', item.available],
      ].map(([label, amount]) => <div key={label}><dt>{label}</dt><dd>{money(item.currency, amount)}</dd></div>)}
    </dl>
    <Resource resource={log}>{rows => <GridTable label="Movimientos de la orden" heads={['Movimiento', 'Cambio de reserva', 'Cambio comprometido', 'Motivo', 'Fecha']}>
      {rows.map(row => <tr key={row.id}><td>{movementName[row.kind] ?? row.kind}</td><td>{money(item.currency, row.reserved_delta)}</td>
        <td>{money(item.currency, row.committed_delta)}</td><td>{row.reason}</td><td>{timestamp(row.occurred_at)}</td></tr>)}
    </GridTable>}</Resource>
  </Section>
}

const movementName: Record<string, string> = {
  CONVERSION: 'Conversión de reserva',
  CANCELLATION: 'Compensación por cancelación',
}

const sourcingMetrics: Record<string, string> = {
  active_suppliers: 'Proveedores activos', supplier_reviews: 'Homologaciones pendientes', open_rfqs: 'RFQ abiertas',
  due_rfqs: 'RFQ con cierre en 7 días', pending_awards: 'Adjudicaciones pendientes', open_orders: 'Órdenes abiertas',
  partial_orders: 'Recepciones parciales', fulfilled_orders: 'Órdenes entregadas', submitted_revisions: 'Revisiones en RFQ cerradas',
}

export function SourcingMetrics() {
  const resource = useResource(api2.dashboard)
  return <Section title="Actividad de compras"><Resource resource={resource}>{data =>
    <dl className="budget-totals sourcing-metrics">
      {Object.entries(sourcingMetrics).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{data[key]}</dd></div>)}
    </dl>
  }</Resource></Section>
}
