import { useCallback, useState } from 'react'
import { Heading, Pagination, Resource, localDate, money, timestamp, useResource } from '../enterprise/ui'
import { href } from '../navigation'
import { api2 } from './api'
import type { PortalRfq as Invitation, Price, Quote } from './api'
import { Requirements } from './Rfqs'
import { Empty, Feedback, GridTable, Section, Stage, quantity, titleOf, useAction } from './ui'

export function SupplierPortal({ showInvoices = false }: { showInvoices?: boolean }) {
  const [offset, setOffset] = useState(0)
  const profile = useResource(api2.profile)
  const invites = useResource(useCallback(() => api2.invitations(offset), [offset]))
  return <div className="page-stack">
    <Heading title="Portal del proveedor" description="Consultá tus invitaciones, cotizaciones y órdenes.">
      {showInvoices && <a className="button primary" href={href('portal-ap')}>Mis facturas y documentos</a>}
    </Heading>
    <Resource resource={profile}>{item => <Section title="Perfil comercial" action={<Stage state={item.state} />}>
      <dl className="budget-totals">
        <div><dt>Nombre comercial</dt><dd>{item.trade_name}</dd></div>
        <div><dt>Razón social</dt><dd>{item.legal_name}</dd></div>
        <div><dt>Código</dt><dd>{item.code}</dd></div>
        <div><dt>País y moneda</dt><dd>{item.country} · {item.currency}</dd></div>
      </dl>
      <dl className="business-details">
        <div><dt>Categorías</dt><dd>{item.profile.categories.join(', ') || 'Sin categorías'}</dd></div>
        <div><dt>Condiciones comerciales</dt><dd>{item.profile.commercial_terms || 'Por acordar'}</dd></div>
        <div><dt>Entrega</dt><dd>{item.profile.delivery_terms || 'Por acordar'}</dd></div>
        <div><dt>Pago informativo</dt><dd>{item.profile.payment_terms || 'Por acordar'}</dd></div>
      </dl>
      {item.profile.documents.length > 0 && <GridTable label="Mis documentos de homologación" heads={['Documento', 'Referencia']}>
        {item.profile.documents.map((doc, index) => <tr key={index}><td>{doc.title}</td><td>{doc.reference}</td></tr>)}
      </GridTable>}
    </Section>}</Resource>
    <Resource resource={invites}>{data => <Section title="Mis invitaciones">
      {data.items.length ? <GridTable label="Mis invitaciones" heads={['RFQ', 'Cierre', 'Estado']}>{data.items.map(item =>
        <tr key={item.id}><td><a href={href('portal-rfq', item.id)}>{item.description}</a><small>{item.category}</small></td>
          <td>{timestamp(item.deadline)}</td><td><Stage state={item.state} /></td></tr>)
      }</GridTable> : <Empty>Todavía no hay invitaciones para tu cuenta.</Empty>}
      <Pagination offset={offset} next={data.next_offset} onPage={setOffset} />
    </Section>}</Resource>
  </div>
}

export function PortalRfq({ id }: { id: string }) {
  const invited = useResource(useCallback(() => api2.invited(id), [id]))
  return <Resource resource={invited}>{item => <PortalOffer item={item} />}</Resource>
}

function PortalOffer({ item }: { item: Invitation }) {
  const [offset, setOffset] = useState(0)
  const [editor, setEditor] = useState<Quote | true>()
  const quotes = useResource(useCallback(() => api2.quotations(item.id, offset), [item.id, offset]))
  const action = useAction()
  const within = item.submission_open
  function change(quote: Quote, method: string) {
    if (!window.confirm(method === 'submit' ? '¿Confirmás el envío de esta revisión de oferta?' : '¿Confirmás retirar esta revisión?')) return
    const body = { version: quote.version }
    void action.execute(JSON.stringify([quote.id, method, body]), key => api2.quoteAction(quote.id, method, body, key), () => {
      setEditor(undefined); quotes.refresh()
    })
  }
  return <div className="page-stack">
    <a href={href('portal')} className="back-link">← Mis invitaciones</a>
    <Heading title={item.description} description={item.category}><Stage state={item.state} /></Heading>
    <Section title="Requisitos y plazo">
      <p className="sourcing-note">Divisa {item.currency} · Cierre {timestamp(item.deadline)} · Versión {item.publication_version}</p>
      {item.state === 'OPEN' && !within && <p className="sourcing-note">El plazo para enviar ofertas venció.</p>}
      <Requirements lines={item.lines} />
    </Section>
    <Feedback {...action} />
    <Resource resource={quotes}>{result => {
      const latest = offset === 0 ? result.items[0] : undefined
      const mayCreate = within && !offset && latest?.state !== 'DRAFT'
      return <Section title="Mis revisiones de oferta" action={mayCreate && !editor &&
        <button className="button primary" onClick={() => setEditor(true)}>{latest ? 'Nueva revisión' : 'Preparar oferta'}</button>}>
        {editor && <QuoteEditor key={editor === true ? 'new' : editor.id} item={item}
          base={editor === true ? undefined : editor} previous={editor === true ? latest : undefined} done={() => {
            setEditor(undefined); quotes.refresh()
          }} cancel={() => setEditor(undefined)} />}
        {result.items.length ? <GridTable label="Historial de ofertas" heads={['Revisión', 'Importe', 'Vigencia', 'Estado', 'Acciones']}>
          {result.items.map(row => <tr key={row.id}><td>Revisión {row.revision}
            <details><summary>Ver condiciones</summary><p>{row.terms}</p><p>{row.comments}</p>
              <ul>{row.lines.map(line => <li key={line.position}>{line.description} · {money(row.currency, line.total)}</li>)}</ul>
            </details></td><td>{money(row.currency, row.total)}</td><td>{row.valid_until}</td><td><Stage state={row.state} /></td>
            <td>{within && row.state === 'DRAFT' && <div className="button-row">
              <button className="button secondary" disabled={action.busy || Boolean(editor)} onClick={() => setEditor(row)}>Editar oferta</button>
              <button className="button primary" disabled={action.busy || Boolean(editor)} onClick={() => change(row, 'submit')}>Enviar oferta</button>
            </div>}{within && row.state === 'SUBMITTED' && <button className="button secondary" disabled={action.busy}
              onClick={() => change(row, 'withdraw')}>Retirar oferta</button>}</td>
          </tr>)}
        </GridTable> : <Empty>Aún no has registrado una oferta para esta invitación.</Empty>}
        <Pagination offset={offset} next={result.next_offset} onPage={setOffset} />
      </Section>
    }}</Resource>
  </div>
}

function QuoteEditor({ item, base, previous, done, cancel }: {
  item: Invitation; base?: Quote; previous?: Quote; done: () => void; cancel: () => void
}) {
  const source = base ?? previous
  const action = useAction()
  const [prices, setPrices] = useState<Price[]>(item.lines.map(line => {
    const old = source?.lines.find(entry => entry.position === line.position)
    return { position: line.position, unit_cost: old?.unit_cost ?? '', discount: old?.discount ?? '0', tax: old?.tax ?? '0', extra: old?.extra ?? '0' }
  }))
  const [lead, setLead] = useState(source?.lead_days.toString() ?? '')
  const [valid, setValid] = useState(source?.valid_until ?? '')
  const [terms, setTerms] = useState(source?.terms ?? '')
  const [comments, setComments] = useState(source?.comments ?? '')
  const fields = [['unit_cost', 'Precio unitario'], ['discount', 'Descuento %'], ['tax', 'Impuesto %'], ['extra', 'Cargo fijo']] as const
  return <form className="sourcing-form" onSubmit={event => {
    event.preventDefault()
    void action.execute('quote-save', () => api2.saveQuote(item.id, {
      lines: prices, lead_days: Number(lead), valid_until: valid, terms, comments,
    }, base), done)
  }}>
    <Feedback {...action} />
    {item.lines.map((line, index) => <fieldset key={line.position}>
      <legend>{line.description} · {quantity(line.quantity)} {titleOf(line.unit)}</legend>
      <div className="field-grid">{fields.map(([field, label]) => <label className="business-field" key={field}>{label} · línea {line.position}
        <input required type="number" inputMode="decimal" min="0" step="0.01" max={field === 'discount' || field === 'tax' ? 100 : undefined}
          value={prices[index][field]} onChange={event => setPrices(prices.map(entry => entry.position === line.position
            ? { ...entry, [field]: event.target.value } : entry))} />
      </label>)}</div>
    </fieldset>)}
    <div className="field-grid">
      <label className="business-field">Plazo en días<input type="number" min="1" max="730" required value={lead} onChange={event => setLead(event.target.value)} /></label>
      <label className="business-field">Oferta válida hasta<input type="date" min={localDate()} required value={valid} onChange={event => setValid(event.target.value)} /></label>
      <label className="business-field">Condiciones comerciales<textarea value={terms} maxLength={2000} onChange={event => setTerms(event.target.value)} /></label>
      <label className="business-field">Observaciones de la oferta<textarea value={comments} maxLength={2000} onChange={event => setComments(event.target.value)} /></label>
    </div>
    <div className="button-row">
      <button type="submit" className="button primary" disabled={action.busy}>Guardar borrador de oferta</button>
      <button type="button" className="button secondary" disabled={action.busy} onClick={cancel}>Cerrar formulario</button>
    </div>
  </form>
}
