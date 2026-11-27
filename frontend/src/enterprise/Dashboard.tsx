import { CheckCircle2, ClipboardList, Clock3, WalletCards, XCircle } from 'lucide-react'
import { SourcingMetrics } from '../sourcing/Ledger'
import { enterpriseApi } from './client'
import type { Identity } from './types'
import { AuditTable, Heading, Resource, money, useResource } from './ui'

export function DashboardPage({ identity }: { identity: Identity }) {
  const stats = useResource(enterpriseApi.dashboard)
  const org = identity.organizations.find(item => item.id === identity.active_organization)
  return <div className="page-stack">
    <Heading title="Dashboard" description={org?.name} />
    <Resource resource={stats}>{data => <>
      <section className="feature-grid" aria-label="Estado de solicitudes">
        {[
          ['Solicitudes pendientes', data.pending, Clock3],
          ['Solicitudes aprobadas', data.approved, CheckCircle2],
          ['Solicitudes rechazadas', data.rejected, XCircle],
        ].map(([label, value, Icon]) => {
          const MetricIcon = Icon as typeof ClipboardList
          return <article className="feature-card metric" key={String(label)}>
            <span className="feature-icon"><MetricIcon size={20} /></span>
            <h2>{String(label)}</h2><strong>{String(value)}</strong>
          </article>
        })}
      </section>
      <section className="business-card" aria-label="Presupuesto vigente">
        <div className="business-card-head"><WalletCards size={19} /><h2>Presupuesto vigente</h2></div>
        {data.budget.length === 0 && <p className="business-empty">La organización no tiene presupuestos vigentes.</p>}
        {data.budget.map(group => <dl className="budget-totals" key={group.currency}>
          <div><dt>Asignado</dt><dd>{money(group.currency, group.allocated)}</dd></div>
          <div><dt>Reservado</dt><dd>{money(group.currency, group.reserved)}</dd></div>
          <div><dt>Comprometido</dt><dd>{money(group.currency, group.committed)}</dd></div>
          <div><dt>Disponible</dt><dd>{money(group.currency, group.available)}</dd></div>
        </dl>)}
      </section>
      {identity.permissions.includes('procurement.read') && <SourcingMetrics />}
      <section className="business-card">
        <div className="business-card-head"><ClipboardList size={19} /><h2>Actividad reciente</h2></div>
        <AuditTable items={data.activity} compact />
      </section>
    </>}</Resource>
  </div>
}

