import { Activity, BarChart3, BookOpen, Boxes, BrainCircuit, Building2, ChevronRight, CircleAlert, CircleHelp, ClipboardCheck, FileCheck2, Files,
  ClipboardList, Gauge, LayoutGrid, LogOut, PackageCheck, Plug, ReceiptText, ScrollText, Store, UsersRound, WalletCards, Workflow } from 'lucide-react'
import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError, api, chooseOrganization, errorMessage, forgetOrganization, setSessionContext } from './api'
import { AuditLog, Memberships } from './enterprise/Administration'
import { Budgets } from './enterprise/Budgets'
import { Login } from './enterprise/Login'
import { RequisitionDetail, RequisitionForm, Requisitions } from './enterprise/Requisitions'
import { enterpriseApi } from './enterprise/client'
import type { Identity } from './enterprise/types'
import { EXAMPLE_ID, getRoute, href } from './navigation'
import type { View } from './navigation'
import { Library } from './pages/Library'
import { Overview } from './pages/Overview'
import { System } from './pages/System'
import { Commitments } from './sourcing/Ledger'
import './sourcing/styles.css'
import './payables/styles.css'
import './automation/styles.css'
import './intelligence/styles.css'
import { ErrorNotice, Loading } from './ui'
import { Studio } from './workflows/Studio'
import type { SystemStatus } from './workflows/contracts'

const IntegrationHub = lazy(() => import('./integration/Workspace').then(module => ({ default: module.IntegrationHub })))
const AnalyticsPage = lazy(() => import('./analytics/Workspace').then(module => ({ default: module.Analytics })))
const IntelligencePage = lazy(() => import('./intelligence/Workspace').then(module => ({ default: module.Intelligence })))
const IntelligenceRun = lazy(() => import('./intelligence/Workspace').then(module => ({ default: module.IntelligenceRun })))
const IntelligenceDocument = lazy(() => import('./intelligence/Workspace').then(module => ({ default: module.IntelligenceDocument })))
const AutomationWorkspace = lazy(() => import('./automation/Workspace').then(module => ({ default: module.AutomationWorkspace })))
const AutomationExecution = lazy(() => import('./automation/Workspace').then(module => ({ default: module.AutomationExecution })))
const AutomationTask = lazy(() => import('./automation/Workspace').then(module => ({ default: module.AutomationTask })))
const AutomationIncident = lazy(() => import('./automation/Workspace').then(module => ({ default: module.AutomationIncident })))
const DashboardPage = lazy(() => import('./enterprise/Dashboard').then(module => ({ default: module.DashboardPage })))
const OrderDirectory = lazy(() => import('./sourcing/Orders').then(module => ({ default: module.OrderDirectory })))
const OrderPage = lazy(() => import('./sourcing/Orders').then(module => ({ default: module.OrderPage })))
const PortalRfq = lazy(() => import('./sourcing/Portal').then(module => ({ default: module.PortalRfq })))
const SupplierPortal = lazy(() => import('./sourcing/Portal').then(module => ({ default: module.SupplierPortal })))
const RfqDirectory = lazy(() => import('./sourcing/Rfqs').then(module => ({ default: module.RfqDirectory })))
const RfqPage = lazy(() => import('./sourcing/Rfqs').then(module => ({ default: module.RfqPage })))
const SupplierDirectory = lazy(() => import('./sourcing/Suppliers').then(module => ({ default: module.SupplierDirectory })))
const SupplierPage = lazy(() => import('./sourcing/Suppliers').then(module => ({ default: module.SupplierPage })))

const DocumentCenter = lazy(() => import('./payables/Documents').then(module => ({ default: module.DocumentCenter })))
const DocumentRoute = lazy(() => import('./payables/Documents').then(module => ({ default: module.DocumentRoute })))
const InvoiceInbox = lazy(() => import('./payables/Invoices').then(module => ({ default: module.InvoiceInbox })))
const InvoicePage = lazy(() => import('./payables/Invoices').then(module => ({ default: module.InvoicePage })))
const NewInvoice = lazy(() => import('./payables/Invoices').then(module => ({ default: module.NewInvoice })))
const ApHome = lazy(() => import('./payables/Workspace').then(module => ({ default: module.ApHome })))
const Exceptions = lazy(() => import('./payables/Workspace').then(module => ({ default: module.Exceptions })))
const SingleException = lazy(() => import('./payables/Workspace').then(module => ({ default: module.SingleException })))

const nav = [
  { id: 'overview', label: 'Vista general', icon: LayoutGrid },
  { id: 'dashboard', label: 'Dashboard', icon: Gauge, permissions: ['dashboard.read'] },
  { id: 'requisitions', label: 'Solicitudes', icon: ClipboardList, permissions: ['request.read', 'request.own'] },
  { id: 'approvals', label: 'Aprobaciones', icon: ClipboardCheck, permissions: ['request.review'] },
  { id: 'suppliers', label: 'Proveedores', icon: Store, permissions: ['procurement.read'] },
  { id: 'rfqs', label: 'Cotizaciones', icon: ReceiptText, permissions: ['procurement.read'] },
  { id: 'orders', label: 'Órdenes de compra', icon: PackageCheck, permissions: ['procurement.read'] },
  { id: 'payables', label: 'Cuentas por pagar', icon: WalletCards, permissions: ['ap.read'] },
  { id: 'invoices', label: 'Facturas', icon: FileCheck2, permissions: ['ap.read'] },
  { id: 'documents', label: 'Documentos', icon: Files, permissions: ['ap.read'] },
  { id: 'invoice-exceptions', label: 'Excepciones', icon: CircleAlert, permissions: ['ap.read'] },
  { id: 'finance', label: 'Revisión financiera', icon: ClipboardCheck, permissions: ['ap.decide'] },
  { id: 'commitments', label: 'Compromisos', icon: WalletCards, permissions: ['commitment.read'] },
  { id: 'budgets', label: 'Presupuestos', icon: WalletCards, permissions: ['budget.read'] },
  { id: 'integration', label: 'Integration Hub', icon: Plug, permissions: ['integration.read', 'integration.receipt'] },
  { id: 'analytics', label: 'Analítica empresarial', icon: BarChart3, permissions: ['analytics.read'] },
  { id: 'audit', label: 'Auditoría', icon: ScrollText, permissions: ['audit.read'] },
  { id: 'members', label: 'Membresías', icon: UsersRound, permissions: ['membership.write'] },
  { id: 'intelligence', label: 'Inteligencia local', icon: BrainCircuit, permissions: ['ai.use'] },
  { id: 'automation', label: 'Automatización', icon: Activity, permissions: ['automation.read'] },
  { id: 'studio', label: 'Workflow Studio', icon: Workflow },
  { id: 'library', label: 'Biblioteca', icon: BookOpen },
  { id: 'status', label: 'Estado del sistema', icon: Activity },
] as const

const portalNav = [
  { id: 'portal', label: 'Mis invitaciones', icon: Store },
  { id: 'portal-orders', label: 'Mis órdenes', icon: PackageCheck },
] as const

export function App() {
  const [{ view, id }] = useState(getRoute)
  const [system, setSystem] = useState<{ status?: SystemStatus; error?: string }>({})
  const [authRequired, setAuthRequired] = useState<boolean>()
  const [identity, setIdentity] = useState<Identity | null>()
  const [identityError, setIdentityError] = useState('')
  const refresh = useCallback(async () => {
    setSystem({})
    try {
      const [status] = await Promise.all([api.status(), api.health()])
      setSystem({ status })
      setAuthRequired(Boolean(status.auth_required))
    } catch (error) {
      setSystem({ error: errorMessage(error) })
    }
  }, [])
  const acceptIdentity = useCallback((user: Identity) => {
    setSessionContext(user.csrf_token, user.active_organization)
    setIdentity(user)
  }, [])
  const syncIdentity = useCallback(async () => {
    setIdentityError('')
    try {
      const user = await enterpriseApi.me().catch(cause => {
        if (cause instanceof ApiError && cause.detail.code === 'organization_forbidden') {
          forgetOrganization()
          return enterpriseApi.me()
        }
        throw cause
      })
      acceptIdentity(user)
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) { forgetOrganization(); setIdentity(null) }
      else setIdentityError(errorMessage(cause))
    }
  }, [acceptIdentity])
  useEffect(() => { void refresh() }, [refresh])
  useEffect(() => {
    if (authRequired) void syncIdentity()
  }, [authRequired, syncIdentity])
  useEffect(() => {
    const expire = () => { forgetOrganization(); setIdentity(null) }
    window.addEventListener('procure:session-expired', expire)
    return () => window.removeEventListener('procure:session-expired', expire)
  }, [])

  async function logout() {
    setIdentityError('')
    try {
      await enterpriseApi.logout()
      forgetOrganization()
      location.assign('/')
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) { forgetOrganization(); location.assign('/') }
      else setIdentityError(errorMessage(cause))
    }
  }

  if (authRequired === undefined && !system.error) return <Loading>Consultando el entorno…</Loading>
  if (authRequired === undefined && system.error) return <main className="main">
    <ErrorNotice message={system.error}><button className="button secondary" onClick={() => void refresh()}>Reintentar</button></ErrorNotice>
  </main>
  if (authRequired && !identity) {
    if (identityError) return <main className="main">
      <ErrorNotice message={identityError}><button className="button secondary" onClick={() => void syncIdentity()}>Reintentar</button></ErrorNotice>
    </main>
    if (identity === undefined) return <Loading>Verificando sesión…</Loading>
    return <Login onLogin={user => {
      acceptIdentity(user)
      if (user.principal_kind === 'supplier' && !view.startsWith('portal')) location.assign(href('portal'))
      if (user.principal_kind !== 'supplier' && view === 'overview' && user.active_organization) location.assign(href('dashboard'))
    }} />
  }
  const external = identity?.principal_kind === 'supplier'
  const hasPayables = Boolean(system.status?.database === 'PostgreSQL')
  const hasAutomation = identity?.permissions.some(permission => permission.startsWith('automation.')) ?? false
  const canEditWorkflow = !authRequired || Boolean(identity?.permissions.includes('workflow.write'))
  const allowed = external ? portalNav : nav.filter(item => !('permissions' in item)
    || item.permissions.some(permission => identity?.permissions.includes(permission)))
  const section: Partial<Record<View, View>> = {
    request: 'requisitions', 'request-form': 'requisitions', supplier: 'suppliers', rfq: 'rfqs', order: 'orders',
    'portal-rfq': 'portal', 'portal-order': 'portal-orders', 'portal-ap': 'portal', 'portal-document': 'portal',
    document: 'documents', invoice: 'invoices', 'invoice-new': 'invoices', 'invoice-finance': 'finance',
    'invoice-exception': 'invoice-exceptions', execution: 'automation', 'automation-task': 'automation', 'automation-incident': 'automation', 'ai-run': 'intelligence', 'ai-document': 'intelligence',
  }
  const navView = external && view === 'overview' ? 'portal' : section[view] ?? view
  const base: Partial<Record<View, ReactNode>> = external ? {} : {
    overview: <Overview canEdit={canEditWorkflow} executionEnabled={system.status?.execution_enabled} />,
    studio: <Studio workflowId={id} readOnly={!canEditWorkflow} advanced={hasAutomation}
      enabled={system.status?.execution_enabled} permissions={identity?.permissions} />,
    library: <Library canEdit={canEditWorkflow} />,
    status: <System {...system} onRefresh={() => void refresh()} />,
  }
  if (identity && external) {
    base.overview = base.portal = <SupplierPortal showInvoices={hasPayables} />
    if (hasPayables) base['portal-ap'] = <DocumentCenter identity={identity} external />
    base['portal-orders'] = <OrderDirectory external />
    if (id) {
      base['portal-rfq'] = <PortalRfq id={id} />
      base['portal-order'] = <OrderPage id={id} identity={identity} external />
      if (hasPayables) base['portal-document'] = <DocumentRoute id={id} identity={identity} external />
    }
  }
  if (identity && !external) {
    if (identity.permissions.includes('ai.use')) {
      base.intelligence = <IntelligencePage identity={identity} />
      if (id) {
        base['ai-run'] = <IntelligenceRun id={id} identity={identity} />
        if (identity.permissions.includes('ap.read')) base['ai-document'] = <IntelligenceDocument id={id} identity={identity} />
      }
    }
    if (identity.permissions.includes('automation.read')) {
      base.automation = <AutomationWorkspace identity={identity} />
      if (id) {
        base.execution = <AutomationExecution id={id} identity={identity} />
        base['automation-incident'] = <AutomationIncident id={id} identity={identity} />
        if (identity.permissions.includes('automation.tasks')) base['automation-task'] = <AutomationTask id={id} identity={identity} />
      }
    }
    const canReadOrder = identity.permissions.includes('procurement.read')
    if (canReadOrder) {
      base.suppliers = <SupplierDirectory identity={identity} />
      base.rfqs = <RfqDirectory identity={identity} />
      base.orders = <OrderDirectory />
      if (id) {
        base.supplier = <SupplierPage id={id} identity={identity} />
        base.rfq = <RfqPage id={id} identity={identity} />
        base.order = <OrderPage id={id} identity={identity} />
      }
    }
    if (identity.permissions.includes('ap.read')) {
      base.payables = <ApHome identity={identity} />
      base.invoices = <InvoiceInbox identity={identity} />
      base.documents = <DocumentCenter identity={identity} />
      base['invoice-exceptions'] = <Exceptions identity={identity} />
      if (id) {
        base.invoice = <InvoicePage id={id} identity={identity} />
        base.document = <DocumentRoute id={id} identity={identity} />
        base['invoice-exception'] = <SingleException id={id} identity={identity} />
      }
    }
    if (identity.permissions.includes('ap.write')) base['invoice-new'] = <NewInvoice id={id} />
    if (identity.permissions.includes('ap.decide')) {
      base.finance = <InvoiceInbox identity={identity} financial />
      if (id) base['invoice-finance'] = <InvoicePage id={id} identity={identity} financial />
    }
    if (identity.permissions.includes('commitment.read')) base.commitments = <Commitments canReadOrder={canReadOrder} />
    const mayRead = identity.permissions.some(permission => ['request.read', 'request.own'].includes(permission))
    base.dashboard = <DashboardPage identity={identity} />
    if (mayRead) {
      base.requisitions = <Requisitions identity={identity} />
      if (id) base.request = <RequisitionDetail id={id} identity={identity} />
    }
    if (identity.permissions.includes('request.write')) base['request-form'] = <RequisitionForm id={id} />
    if (identity.permissions.includes('request.review')) base.approvals = <Requisitions identity={identity} inbox />
    if (identity.permissions.includes('budget.read')) base.budgets = <Budgets identity={identity} />
    if (identity.permissions.some(permission => ['integration.read', 'integration.receipt'].includes(permission))) {
      base.integration = <IntegrationHub key={identity.active_organization} identity={identity} />
    }
    if (identity.permissions.includes('analytics.read')) base.analytics = <AnalyticsPage key={identity.active_organization} identity={identity} />
    if (identity.permissions.includes('audit.read')) base.audit = <AuditLog />
    if (identity.permissions.includes('membership.write')) base.members = <Memberships />
  }

  return <div className="shell">
    <a className="skip-link" href="#main-content">Ir al contenido</a>
    <aside className="sidebar">
      <a href={href(external ? 'portal' : 'overview')} className="brand">
        <span className="brand-icon"><Boxes size={25} strokeWidth={1.65} /></span>
        <span>ProcureSphere <b>AI</b><small>PROCUREMENT PLATFORM</small></span>
      </a>
      <nav aria-label="Navegación principal">
        {(external ? [{ label: 'Portal', items: allowed }] : [
          { label: 'Compras', items: allowed.filter(item => ['overview', 'dashboard', 'requisitions', 'approvals', 'suppliers', 'rfqs', 'orders'].includes(item.id)) },
          { label: 'Facturación', items: allowed.filter(item => ['payables', 'invoices', 'documents', 'invoice-exceptions', 'finance'].includes(item.id)) },
          { label: 'Control', items: allowed.filter(item => ['integration', 'analytics', 'commitments', 'budgets', 'audit', 'members'].includes(item.id)) },
          { label: 'Diseño y sistema', items: allowed.filter(item => ['intelligence', 'automation', 'studio', 'library', 'status'].includes(item.id)) },
        ]).filter(group => group.items.length).map(group => <div className="nav-group" key={group.label}>
          <span className="nav-label">{group.label}</span>
          {group.items.map(({ id: item, label, icon: Icon }) => <a key={item}
            href={href(item, item === 'studio' && !canEditWorkflow ? EXAMPLE_ID : undefined)} aria-current={navView === item ? 'page' : undefined}>
            <Icon size={19} strokeWidth={1.75} /><span>{label}</span>
          </a>)}
        </div>)}
      </nav>
      <div className="sidebar-bottom">
        <CircleHelp size={18} /><div>Entorno local<small>ProcureSphere AI{system.status && ' · v' + system.status.version}</small></div>
      </div>
    </aside>
    <div className="workspace">
      <header className={'topbar' + (identity ? ' signed-in' : '')}>
        <div className="breadcrumbs"><span>Espacio de trabajo</span><ChevronRight size={14} />
          <strong>{allowed.find(item => item.id === navView)?.label}</strong>
        </div>
        <div className="identity-bar">
          {identity && <>
            {!external && identity.organizations.length > 0 && <label className="organization-select"><Building2 size={16} />
              <span className="sr-only">Organización activa</span>
              <select value={identity.active_organization ?? ''} onChange={event => {
                chooseOrganization(event.target.value)
                location.assign(href('dashboard'))
              }}>
                {identity.organizations.map(org => <option value={org.id} key={org.id}>{org.name}</option>)}
              </select>
            </label>}
            <span className="signed-in-name">{identity.name}</span>
            <button className="button secondary logout-button" onClick={() => void logout()}>
              <LogOut size={16} /><span>Cerrar sesión</span>
            </button>
          </>}
          {!external && <a className="api-status" href={href('status')}>
            <span className={system.status ? 'online' : system.error ? 'offline' : ''} />
            {system.status ? 'API operativa' : system.error ? 'API sin conexión' : 'Consultando API'}
          </a>}
        </div>
      </header>
      <main id="main-content" className={view === 'studio' ? 'main studio-main' : 'main'}>
        {identityError && <ErrorNotice message={identityError} />}
        {identity && !identity.active_organization && view !== 'status'
          ? <ErrorNotice message="Tu cuenta requiere una membresía activa para acceder a la organización." />
          : <Suspense fallback={<Loading>Cargando vista…</Loading>}>
            {base[view] ?? <ErrorNotice message="Tu rol no permite acceder a esta vista." />}
          </Suspense>}
      </main>
    </div>
  </div>
}

