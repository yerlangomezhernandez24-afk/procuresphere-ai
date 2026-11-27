import { Building2, Plus, Search } from 'lucide-react'
import { useCallback, useState } from 'react'
import type { FormEvent } from 'react'
import type { Identity } from '../enterprise/types'
import { Heading, Pagination, Resource, money, timestamp, useResource } from '../enterprise/ui'
import { href } from '../navigation'
import { api2 } from './api'
import type { Supplier, SupplierDetail as Details, SupplierDraft } from './api'
import { Empty, Feedback, GridTable, Section, Stage, orderNumber, titleOf, useAction } from './ui'

const supplierStates = ['DRAFT', 'PENDING_REVIEW', 'ACTIVE', 'SUSPENDED', 'BLOCKED', 'ARCHIVED']
const actions: Record<string, string> = {
  submit: 'Enviar a homologación', qualify: 'Homologar proveedor', suspend: 'Suspender',
  block: 'Bloquear proveedor', reactivate: 'Reactivar', archive: 'Archivar',
}
const required: (keyof SupplierDraft)[] = ['code', 'legal_name', 'trade_name', 'tax_id', 'country', 'currency']
const textLabels = ['Código', 'Razón social', 'Nombre comercial', 'Identificación fiscal', 'País', 'Moneda']
const blank: SupplierDraft = {
  code: '', legal_name: '', trade_name: '', tax_id: '', country: 'CR', currency: 'USD',
  categories: [], contacts: [], documents: [], commercial_terms: '', delivery_terms: '', payment_terms: '',
}
const documentKinds = {
  REGISTRATION: 'Registro', CAPABILITY: 'Capacidad', INSURANCE: 'Seguro', OTHER: 'Otro',
}

export function SupplierDirectory({ identity }: { identity: Identity }) {
  const [query, setQuery] = useState('')
  const [filters, setFilters] = useState({ q: '', state: '', sort: 'name' })
  const [offset, setOffset] = useState(0)
  const [creating, setCreating] = useState(false)
  const load = useCallback(() => api2.suppliers(offset, Object.fromEntries(
    Object.entries(filters).filter(([, value]) => value))), [filters, offset])
  const data = useResource(load)
  const canWrite = identity.permissions.includes('supplier.write')
  return <div className="page-stack">
    <Heading title="Directorio de proveedores" description="Gestioná perfiles, elegibilidad y operaciones relacionadas.">
      {canWrite && <button className="button primary" onClick={() => setCreating(!creating)}>
        <Plus size={17} /> {creating ? 'Cerrar formulario' : 'Nuevo proveedor'}
      </button>}
    </Heading>
    {creating && <SupplierForm onSaved={item => location.assign(href('supplier', item.id))} />}
    <form className="sourcing-filters" onSubmit={event => {
      event.preventDefault(); setOffset(0); setFilters(old => ({ ...old, q: query.trim() }))
    }}>
      <label className="business-field">Buscar proveedor<input value={query} maxLength={100} placeholder="Nombre o código"
        onChange={event => setQuery(event.target.value)} /></label>
      <button className="button secondary"><Search size={16} /> Buscar</button>
      <label className="business-field">Estado<select value={filters.state} onChange={event => {
        setOffset(0); setFilters(old => ({ ...old, state: event.target.value }))
      }}><option value="">Todos</option>
        {supplierStates.map(state => <option key={state} value={state}>{titleOf(state)}</option>)}
      </select></label>
      <label className="business-field">Orden<select value={filters.sort} onChange={event => {
        setOffset(0); setFilters(old => ({ ...old, sort: event.target.value }))
      }}><option value="name">Razón social</option><option value="recent">Recientes</option></select></label>
    </form>
    <Resource resource={data}>{page => <Section title="Proveedores">
      {page.items.length ? <GridTable label="Directorio de proveedores" heads={['Código', 'Proveedor', 'País', 'Moneda', 'Estado']}>
        {page.items.map(item => <tr key={item.id}><td>{item.code}</td>
          <td><a className="table-link" href={href('supplier', item.id)}>{item.trade_name}</a>
            {item.trade_name !== item.legal_name && <small>{item.legal_name}</small>}</td>
          <td>{item.country}</td><td>{item.currency}</td><td><Stage state={item.state} /></td></tr>)}
      </GridTable> : <Empty>No hay proveedores para los filtros seleccionados.</Empty>}
      <Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
    </Section>}</Resource>
  </div>
}

function SupplierForm({ existing, onSaved }: { existing?: Supplier; onSaved: (supplier: Supplier) => void }) {
  const [data, setData] = useState<SupplierDraft>(() => existing ? {
    ...Object.fromEntries(required.map(key => [key, existing[key as keyof Supplier]])),
    ...existing.profile,
  } as SupplierDraft : blank)
  const [categoryText, setCategoryText] = useState(data.categories.join(', '))
  const action = useAction()
  function save(event: FormEvent) {
    event.preventDefault()
    const payload = { ...data, categories: categoryText.split(',').map(x => x.trim()).filter(Boolean) }
    void action.execute(JSON.stringify(payload), () => api2.saveSupplier(payload, existing), onSaved, 'Perfil guardado.')
  }
  return <form className="business-card business-form" onSubmit={save}>
    <h2>{existing ? 'Editar perfil' : 'Nuevo proveedor'}</h2><Feedback {...action} />
    <fieldset disabled={action.busy}>
      <div className="business-fields">{required.map((key, index) => <label key={key}>{textLabels[index]}
        <input required maxLength={key === 'country' ? 2 : key === 'currency' ? 3 : key === 'code' ? 32 : 150}
          value={String(data[key])} onChange={event => setData(old => ({
            ...old, [key]: ['code', 'country', 'currency'].includes(key) ? event.target.value.toUpperCase() : event.target.value,
          }))}/></label>)}
        <label className="wide-field">Categorías (separadas por comas)<input value={categoryText} onChange={e => setCategoryText(e.target.value)} /></label>
      </div>
      <div className="line-head"><h2>Contactos</h2><button type="button" className="button secondary"
        disabled={data.contacts.length >= 20} onClick={() => setData(old => ({
          ...old, contacts: [...old.contacts, { name: '', email: '', phone: '' }],
        }))}>Agregar contacto</button></div>
      {data.contacts.map((contact, index) => <div className="business-line" key={index}>
        {(['name', 'email', 'phone'] as const).map((key, field) => <label key={key}>{['Nombre', 'Correo', 'Teléfono'][field]} {index+1}
          <input required type={key === 'email' ? 'email' : key === 'phone' ? 'tel' : 'text'} value={contact[key]}
            onChange={event => setData(old => ({ ...old, contacts: old.contacts.map((row, i) =>
              i === index ? { ...row, [key]: event.target.value } : row) }))}/></label>)}
        <button className="button danger" type="button" onClick={() =>
          setData(old => ({ ...old, contacts: old.contacts.filter((_, i) => i !== index) }))}>Quitar</button>
      </div>)}
      <div className="line-head"><div><h2>Homologación</h2><p className="field-hint">Metadatos de evidencia</p></div>
        <button className="button secondary" type="button" disabled={data.documents.length >= 20}
          onClick={() => setData(old => ({
            ...old, documents: [...old.documents, { title: '', kind: 'REGISTRATION', reference: '' }],
          }))}>Agregar documento</button></div>
      {data.documents.map((document, index) => <div className="business-line" key={index}>
        <label>Título del documento<input required value={document.title}
          onChange={event => setData(old => ({ ...old, documents: old.documents.map((row, i) =>
            i === index ? { ...row, title: event.target.value } : row) }))}/></label>
        <label>Clase<select value={document.kind} onChange={event => setData(old => ({ ...old, documents: old.documents.map((row, i) =>
          i === index ? { ...row, kind: event.target.value } : row) }))}>
          {Object.entries(documentKinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label>Referencia<input required value={document.reference}
          onChange={event => setData(old => ({ ...old, documents: old.documents.map((row, i) =>
            i === index ? { ...row, reference: event.target.value } : row) }))}/></label>
        <button type="button" className="button danger" onClick={() =>
          setData(old => ({ ...old, documents: old.documents.filter((_, i) => i !== index) }))}>Quitar</button>
      </div>)}
      <div className="business-fields">{(['commercial_terms', 'delivery_terms', 'payment_terms'] as const).map((key, i) =>
        <label key={key}>{['Condiciones comerciales', 'Condiciones de entrega', 'Términos de pago'][i]}
          <textarea maxLength={2000} value={data[key]} onChange={event =>
            setData(old => ({ ...old, [key]: event.target.value }))}/></label>)}</div>
      <div className="actions"><button className="button primary">Guardar proveedor</button></div>
    </fieldset>
  </form>
}

export function SupplierPage({ id, identity }: { id: string; identity: Identity }) {
  const load = useCallback(() => api2.supplier(id), [id])
  const result = useResource(load)
  return <div className="page-stack">
    <a className="back-link" href={href('suppliers')}>Volver a proveedores</a>
    <Resource resource={result}>{data => <SupplierPanel data={data} identity={identity} refresh={result.refresh} />}</Resource>
  </div>
}

export function SupplierOverview({ supplier }: { supplier: Supplier }) {
  const profile = supplier.profile
  return <Section title="Perfil comercial">
    <dl className="business-details">
      <div><dt>Razón social</dt><dd>{supplier.legal_name}</dd></div>
      <div><dt>Código</dt><dd>{supplier.code}</dd></div>
      <div><dt>País y moneda</dt><dd>{supplier.country} · {supplier.currency}</dd></div>
      {supplier.tax_id && <div><dt>Identificación fiscal</dt><dd>{supplier.tax_id}</dd></div>}
      <div><dt>Categorías</dt><dd>{profile.categories.join(', ') || 'Sin categorías'}</dd></div>
      <div><dt>Condiciones comerciales</dt><dd>{profile.commercial_terms || 'Sin condiciones'}</dd></div>
      <div><dt>Entrega</dt><dd>{profile.delivery_terms || 'Por acordar'}</dd></div>
      <div><dt>Pago informativo</dt><dd>{profile.payment_terms || 'Por acordar'}</dd></div>
    </dl>
    {profile.contacts.length > 0 && <GridTable label="Contactos" heads={['Contacto', 'Correo', 'Teléfono']}>
      {profile.contacts.map((contact, i) => <tr key={i}><td>{contact.name}</td><td>{contact.email}</td><td>{contact.phone}</td></tr>)}
    </GridTable>}
    {profile.documents.length > 0 && <GridTable label="Evidencia de homologación" heads={['Documento', 'Clase', 'Referencia']}>
      {profile.documents.map((doc, i) => <tr key={i}><td>{doc.title}</td><td>{documentKinds[doc.kind as keyof typeof documentKinds]}</td><td>{doc.reference}</td></tr>)}
    </GridTable>}
  </Section>
}

function SupplierPanel({ data, identity, refresh }: { data: Details; identity: Identity; refresh: () => void }) {
  const item = data.supplier
  const [editing, setEditing] = useState(false)
  const [reason, setReason] = useState('')
  const action = useAction()
  const [historyOffset, setHistoryOffset] = useState(0)
  const load = useCallback(() => api2.supplierHistory(item.id, historyOffset), [item.id, historyOffset])
  const history = useResource(load)
  const canWrite = identity.permissions.includes('supplier.write')
  const canReview = identity.permissions.includes('supplier.review')
  const moves = canReview ? ({
    DRAFT: ['archive'], PENDING_REVIEW: ['qualify', 'block'], ACTIVE: ['suspend', 'block', 'archive'],
    SUSPENDED: ['block', 'reactivate', 'archive'], BLOCKED: ['reactivate', 'archive'],
  } as Record<string, string[]>)[item.state] ?? [] : []
  const available = [...(canWrite && item.state === 'DRAFT' ? ['submit'] : []), ...moves]
  return <>
    <Heading title={item.trade_name} description={'Supplier 360 · ' + item.code}><Stage state={item.state} /></Heading>
    <Feedback {...action} />
    <SupplierOverview supplier={item} />
    <div className="actions">{canWrite && item.state !== 'ARCHIVED' && <button className="button secondary"
      onClick={() => setEditing(!editing)}>{editing ? 'Cerrar edición' : 'Editar perfil'}</button>}</div>
    {editing && <SupplierForm existing={item} onSaved={() => { setEditing(false); refresh() }} />}
    {available.length > 0 && <section className="business-card business-form">
      <h2>Elegibilidad y homologación</h2>
      {moves.length > 0 && <label>Motivo de la decisión<textarea maxLength={1000} value={reason}
        onChange={event => setReason(event.target.value)}/></label>}
      <div className="actions">{available.map(op => <button className={'button ' + (op === 'block' ? 'danger' : 'secondary')}
        key={op} disabled={action.busy || (op !== 'submit' && !reason.trim())} onClick={() => {
          if ((op === 'block' || op === 'archive') && !window.confirm('¿Confirmás ' + actions[op].toLowerCase() + '?')) return
          const body = { version: item.version, reason: reason.trim() || null }
          void action.execute(op + JSON.stringify(body), () => api2.supplierAction(item.id, op, body), refresh)
        }}>{actions[op]}</button>)}</div>
    </section>}
    {identity.permissions.includes('supplier.accounts') && <Accounts id={item.id} />}
    <Section title="Desempeño operativo">
      <dl className="business-details">{[
        ['issued', 'Órdenes emitidas'], ['fulfilled', 'Órdenes completadas'], ['partial', 'Recepción parcial'],
        ['late_receipts', 'Entregas tardías'], ['rejected', 'Unidades rechazadas'], ['invitations', 'Invitaciones RFQ'],
      ].map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{String(data.metrics[key] ?? 'Sin datos')}</dd></div>)}</dl>
    </Section>
    <Section title="Operaciones relacionadas">
      <GridTable label="Operaciones del proveedor" heads={['Tipo', 'Documento', 'Detalle']}>
        {data.orders.map(order => <tr key={order.id}><td>Orden</td><td><a className="table-link" href={href('order', order.id)}>{orderNumber(order.number)}</a></td>
          <td>{money(order.currency, order.total)} · {titleOf(order.state)}</td></tr>)}
        {data.quotes.map(quote => <tr key={quote.id}><td>Oferta</td><td><a className="table-link" href={href('rfq', quote.rfq_id)}>Revisión {quote.revision}</a></td>
          <td>{money(quote.currency, quote.total)} · {titleOf(quote.state)}</td></tr>)}
        {data.receipts.map(receipt => <tr key={receipt.id}><td>Recepción</td>
          <td><a className="table-link" href={href('order', receipt.order_id)}>{receipt.delivery_reference}</a></td>
          <td>{timestamp(receipt.received_at)}</td></tr>)}
        {!data.orders.length && !data.quotes.length && !data.receipts.length && <tr><td colSpan={3}>Todavía no hay operaciones visibles.</td></tr>}
      </GridTable>
    </Section>
    <Resource resource={history}>{page => <Section title="Historial de proveedor">
      <GridTable label="Historial de proveedor" heads={['Revisión', 'Estado', 'Actor', 'Motivo', 'Fecha']}>{page.items.map(row =>
        <tr key={row.version}><td>{row.version}</td><td><Stage state={row.state}/></td><td>{row.actor}</td>
          <td>{row.reason || '—'}</td><td>{timestamp(row.created_at)}</td></tr>)}</GridTable>
      <Pagination offset={historyOffset} next={page.next_offset} onPage={setHistoryOffset}/>
    </Section>}</Resource>
  </>
}

function Accounts({ id }: { id: string }) {
  const action = useAction()
  const [open, setOpen] = useState(false)
  const [values, setValues] = useState({ name: '', email: '', password: '' })
  const load = useCallback(() => api2.accounts(id), [id])
  const list = useResource(load)
  return <Section title="Accesos al portal" action={<button className="button secondary" onClick={() => setOpen(!open)}>
      <Building2 size={16}/> {open ? 'Cerrar' : 'Aprovisionar cuenta'}
    </button>}>
    <Resource resource={list}>{accounts => accounts.length ? <GridTable label="Cuentas de proveedor" heads={['Nombre', 'Correo', 'Acceso']}>
      {accounts.map(item => <tr key={item.id}><td>{item.name}</td><td>{item.email}</td><td>{item.active ? 'Activo' : 'Deshabilitado'}</td></tr>)}
    </GridTable> : <Empty>Sin cuentas asociadas.</Empty>}</Resource>
    {open && <form className="business-form" onSubmit={event => {
      event.preventDefault()
      void action.execute('provision', () => api2.provision(id, values), () => {
        setValues({ name: '', email: '', password: '' }); list.refresh()
      }, 'Cuenta local aprovisionada.')
    }}><Feedback {...action}/><fieldset disabled={action.busy}>
      <div className="business-fields">
        <label>Nombre<input required value={values.name} onChange={e => setValues(old => ({ ...old, name: e.target.value }))}/></label>
        <label>Correo sintético .test<input required type="email" value={values.email} onChange={e => setValues(old => ({ ...old, email: e.target.value }))}/></label>
        <label>Contraseña inicial<input required type="password" autoComplete="new-password" minLength={16}
          value={values.password} onChange={e => setValues(old => ({ ...old, password: e.target.value }))}/></label>
      </div><div className="actions"><button className="button primary">Crear acceso</button></div>
    </fieldset></form>}
  </Section>
}
