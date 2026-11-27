import { useCallback, useState } from 'react'
import { enterpriseApi } from '../enterprise/client'
import type { Detail, Identity } from '../enterprise/types'
import { Heading, Pagination, Resource, money, requestNumber, timestamp, useResource } from '../enterprise/ui'
import { href } from '../navigation'
import { api2 } from './api'
import type { Comparison, Quality, RFQDetail, RFQInput } from './api'
import { Empty, Feedback, GridTable, Section, Stage, dateInput, quantity, titleOf, useAction } from './ui'

export function RfqDirectory({ identity }: { identity: Identity }) {
  const [offset, setOffset] = useState(0)
  const [create, setCreate] = useState(false)
  const rfqs = useResource(useCallback(() => api2.rfqs(offset), [offset]))
  return <div className="page-stack">
    <Heading title="Solicitudes de cotización" description="Invitaciones privadas, comparativas y adjudicaciones.">
      {identity.permissions.includes('sourcing.write') && <button className="button primary" onClick={() => setCreate(!create)}>
        {create ? 'Cerrar formulario' : 'Nueva RFQ'}
      </button>}
    </Heading>
    {create && <NewRfq />}
    <Resource resource={rfqs}>{result => <Section title="RFQ de la organización">
      {result.items.length ? <GridTable label="Solicitudes de cotización" heads={['RFQ', 'Categoría', 'Cierre', 'Estado']}>
        {result.items.map(item => <tr key={item.id}><td><a href={href('rfq', item.id)}>{item.description}</a>
          <small>{requestNumber(item.request_number)}</small></td><td>{item.category}</td>
          <td>{timestamp(item.deadline)}</td><td><Stage state={item.state} /></td></tr>)}
      </GridTable> : <Empty>Aún no hay RFQ en esta organización.</Empty>}
      <Pagination offset={offset} next={result.next_offset} onPage={setOffset} />
    </Section>}</Resource>
  </div>
}

function NewRfq() {
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState('')
  const approved = useResource(useCallback(() => enterpriseApi.requisitions(offset, false, 'APPROVED'), [offset]))
  const req = useResource(useCallback(() => selected ? enterpriseApi.requisition(selected) : Promise.resolve(null), [selected]))
  return <Section title="Origen de la RFQ">
    <Resource resource={approved}>{result => <>
      <label className="business-field">Solicitud aprobada<select value={selected} onChange={event => setSelected(event.target.value)}>
        <option value="">Elegí una solicitud con reserva</option>
        {result.items.map(item => <option key={item.id} value={item.id}>{requestNumber(item.number)} · {item.cost_center}</option>)}
      </select></label>
      <Pagination offset={offset} next={result.next_offset} onPage={setOffset} />
    </>}</Resource>
    {selected && <Resource resource={req}>{item => item && <RfqEditor key={item.id} req={item} />}</Resource>}
  </Section>
}

function RfqEditor({ req, detail }: { req?: Detail; detail?: RFQDetail }) {
  const rfq = detail?.rfq
  const items = rfq?.lines ?? req?.lines.map(line => ({ ...line, unit: 'EACH', details: '' })) ?? []
  const action = useAction()
  const [supplierOffset, setSupplierOffset] = useState(0)
  const [supplierFilter, setSupplierFilter] = useState('')
  const eligible = useResource(useCallback(() => api2.suppliers(supplierOffset, { state: 'ACTIVE', q: supplierFilter }), [supplierOffset, supplierFilter]))
  const [description, setDescription] = useState(rfq?.description ?? '')
  const [category, setCategory] = useState(rfq?.category ?? '')
  const [deadline, setDeadline] = useState(rfq ? dateInput(rfq.deadline) : '')
  const [suppliers, setSuppliers] = useState(detail?.invitations.map(item => item.id) ?? [])
  const [weights, setWeights] = useState(rfq?.weights ?? { price: 70, delivery: 30, quality: 0 })
  const [requirements, setRequirements] = useState(items.map(({ position, unit, details }) => ({ position, unit, details })))
  function save() {
    const data: RFQInput = { description, category, deadline: new Date(deadline).toISOString(), suppliers, weights, requirements }
    void action.execute('rfq-save', () => api2.saveRfq(data, req?.id ?? rfq?.req_id ?? '', rfq),
      saved => location.assign(href('rfq', saved.rfq.id)))
  }
  return <form className="sourcing-form" onSubmit={event => { event.preventDefault(); save() }}>
    <Feedback {...action} />
    <div className="field-grid">
      <label className="business-field">Nombre de la RFQ<input required maxLength={150} value={description} onChange={event => setDescription(event.target.value)} /></label>
      <label className="business-field">Categoría<input required maxLength={150} value={category} onChange={event => setCategory(event.target.value)} /></label>
      <label className="business-field">Cierre de ofertas<input required type="datetime-local" value={deadline} onChange={event => setDeadline(event.target.value)} /></label>
    </div>
    <fieldset><legend>Pesos de evaluación en porcentaje</legend><div className="field-grid">
      {(['price', 'delivery', 'quality'] as const).map(key => <label key={key} className="business-field">{titleOf(key)}
        <input type="number" min="0" max="100" required value={weights[key]}
          onChange={event => setWeights({ ...weights, [key]: Number(event.target.value) })} />
      </label>)}
    </div></fieldset>
    <fieldset><legend>Requisitos por línea</legend>
      {requirements.map((entry, index) => <div className="field-grid" key={entry.position}>
        <label className="business-field">{items[index].description} · {quantity(items[index].quantity)}<select value={entry.unit}
          onChange={event => setRequirements(requirements.map(item => item.position === entry.position ? { ...item, unit: event.target.value } : item))}>
          {['EACH', 'SERVICE', 'KG', 'HOUR'].map(unit => <option key={unit} value={unit}>{titleOf(unit)}</option>)}
        </select></label>
        <label className="business-field">Especificación de línea {entry.position}<input value={entry.details} maxLength={2000}
          onChange={event => setRequirements(requirements.map(item => item.position === entry.position ? { ...item, details: event.target.value } : item))} />
        </label>
      </div>)}
    </fieldset>
    <fieldset><legend>Invitaciones a proveedores activos</legend>
      <label className="business-field">Filtrar proveedores<input maxLength={100} value={supplierFilter} onChange={event => {
        setSupplierOffset(0); setSupplierFilter(event.target.value)
      }} /></label>
      <p className="sourcing-note">{suppliers.length} de 25 seleccionados</p>
      <Resource resource={eligible}>{result => <>
      {result.items.length ? <div className="sourcing-filters">{result.items.map(item => <label className="sourcing-check" key={item.id}>
        <input type="checkbox" checked={suppliers.includes(item.id)} disabled={suppliers.length >= 25 && !suppliers.includes(item.id)} onChange={event => setSuppliers(event.target.checked
          ? [...suppliers, item.id] : suppliers.filter(id => id !== item.id))} />{item.trade_name}
      </label>)}</div> : <Empty>No hay proveedores activos elegibles.</Empty>}
      <Pagination offset={supplierOffset} next={result.next_offset} onPage={setSupplierOffset} />
      </>}</Resource></fieldset>
    <div className="button-row"><button className="button primary" disabled={action.busy || weights.price + weights.delivery + weights.quality !== 100}>Guardar RFQ</button></div>
  </form>
}

export function RfqPage({ id, identity }: { id: string; identity: Identity }) {
  const detail = useResource(useCallback(() => api2.rfq(id), [id]))
  return <Resource resource={detail}>{data => <RfqWorkspace detail={data} identity={identity} refresh={detail.refresh} />}</Resource>
}

function RfqWorkspace({ detail, identity, refresh }: { detail: RFQDetail; identity: Identity; refresh: () => void }) {
  const { rfq, award } = detail
  const action = useAction()
  const [edit, setEdit] = useState(false)
  const [reason, setReason] = useState('')
  const [expected, setExpected] = useState('')
  const canWrite = identity.permissions.includes('sourcing.write')
  const mayDecide = identity.permissions.includes('award.review') && award?.proposed_by !== identity.id
  const transitions = [
    { name: 'publish', label: 'Publicar RFQ', states: ['DRAFT'] },
    { name: 'close', label: 'Cerrar ofertas', states: ['OPEN'] },
    { name: 'evaluate', label: 'Iniciar evaluación', states: ['CLOSED'] },
    { name: 'cancel', label: 'Cancelar RFQ', states: ['DRAFT', 'OPEN', 'CLOSED', 'EVALUATING'] },
  ].filter(item => item.states.includes(rfq.state))
  function change(name: string) {
    const confirmation: Record<string, string> = {
      publish: 'Publicar fija las líneas, los pesos y las invitaciones de esta RFQ. ¿Confirmás la publicación?',
      close: 'El cierre impide enviar o revisar ofertas. ¿Confirmás el cierre?',
      cancel: 'La RFQ quedará cancelada con el motivo indicado. ¿Confirmás la cancelación?',
    }
    if (confirmation[name] && !window.confirm(confirmation[name])) return
    const body = { version: rfq.version, reason: reason || null }
    void action.execute(JSON.stringify([name, body]), key => api2.rfqAction(rfq.id, name, body, key), refresh)
  }
  function decide(name: string, awardId: string) {
    if (!window.confirm(name === 'confirm' ? '¿Confirmás la adjudicación de esta revisión?' : '¿Rechazás esta propuesta de adjudicación?')) return
    const body = { version: rfq.version, reason: reason || null }
    void action.execute(JSON.stringify([name, body]), key => api2.award(rfq.id, awardId, name, body, key), refresh)
  }
  return <div className="page-stack">
    <a className="back-link" href={href('rfqs')}>← Solicitudes de cotización</a>
    <Heading title={rfq.description} description={rfq.category + ' · ' + requestNumber(rfq.request_number)}>
      <Stage state={rfq.state} />
    </Heading>
    <Feedback {...action} />
    <Section title="Condiciones publicadas">
      <dl className="budget-totals">
        <div><dt>Cierre</dt><dd>{timestamp(rfq.deadline)}</dd></div>
        <div><dt>Divisa</dt><dd>{rfq.currency}</dd></div>
        <div><dt>Versión publicada</dt><dd>{rfq.publication_version ?? '—'}</dd></div>
      </dl>
      <Requirements lines={rfq.lines} />
    </Section>
    <Section title="Proveedores invitados">
      {detail.invitations.length ? <GridTable label="Invitaciones" heads={['Proveedor', 'Homologación']}>
        {detail.invitations.map(item => <tr key={item.id}><td><a href={href('supplier', item.id)}>{item.trade_name}</a></td>
          <td><Stage state={item.state} /></td></tr>)}
      </GridTable> : <Empty>Todavía no se han agregado invitaciones.</Empty>}
    </Section>
    {canWrite && transitions.length > 0 && <Section title="Acciones de RFQ">
      <label className="business-field">Motivo de la acción<input value={reason} maxLength={500}
        onChange={event => setReason(event.target.value)} /></label>
      <div className="button-row">
        {rfq.state === 'DRAFT' && <button className="button secondary" onClick={() => setEdit(!edit)}>{edit ? 'Cerrar edición' : 'Editar RFQ'}</button>}
        {transitions.map(item => <button key={item.name} className="button secondary" disabled={action.busy || item.name === 'cancel' && !reason.trim()}
          onClick={() => change(item.name)}>{item.label}</button>)}
      </div>
      {edit && <RfqEditor detail={detail} />}
    </Section>}
    {award && <Section title="Adjudicación">
      <p><Stage state={award.state} /> <strong>{award.evaluation.offers.find(row => row.id === award.quote_id)?.supplier}</strong></p>
      <p>{award.justification}</p>
      {award.state === 'PROPOSED' && mayDecide && <>
        <label className="business-field">Motivo de la decisión<input value={reason} maxLength={500}
          onChange={event => setReason(event.target.value)} /></label>
        <div className="button-row">
          <button className="button primary" disabled={action.busy} onClick={() => decide('confirm', award.id)}>Confirmar adjudicación</button>
          <button className="button secondary" disabled={action.busy || !reason.trim()} onClick={() => decide('reject', award.id)}>Rechazar adjudicación</button>
        </div>
      </>}
      {award.state === 'CONFIRMED' && identity.permissions.includes('order.write') && <form className="sourcing-form" onSubmit={event => {
        event.preventDefault()
        void action.execute('order-create:' + expected, key => api2.createOrder(award.id, expected, key),
          saved => location.assign(href('order', saved.id)))
      }}>
        <label className="business-field">Fecha prevista de entrega<input type="date" value={expected} required
          onChange={event => setExpected(event.target.value)} /></label>
        <div className="button-row"><button className="button primary" disabled={action.busy}>Crear orden</button></div>
      </form>}
    </Section>}
    {['CLOSED', 'EVALUATING', 'AWARDED'].includes(rfq.state)
      ? <EvaluationPanel detail={detail} canPropose={canWrite && rfq.state === 'EVALUATING' && !award} refresh={refresh} />
      : rfq.state === 'OPEN' && <Section title="Ofertas confidenciales"><Empty>La comparativa estará disponible después de cerrar las ofertas.</Empty></Section>}
  </div>
}

export function Requirements({ lines }: { lines: RFQDetail['rfq']['lines'] }) {
  return <GridTable label="Requisitos" heads={['Línea', 'Cantidad', 'Especificación']}>
    {lines.map(line => <tr key={line.position}><td>{line.description}</td><td>{quantity(line.quantity)} · {titleOf(line.unit)}</td>
      <td>{line.details || '—'}</td></tr>)}
  </GridTable>
}

function EvaluationPanel({ detail, canPropose, refresh }: { detail: RFQDetail; canPropose: boolean; refresh: () => void }) {
  const { rfq, award } = detail
  const initial = useResource(useCallback(() => api2.comparison(rfq.id, []), [rfq.id]))
  const [calculated, setCalculated] = useState<Comparison>()
  const [ratings, setRatings] = useState<Record<string, { score: string; evidence: string }>>({})
  const [used, setUsed] = useState<Quality[]>([])
  const [selected, setSelected] = useState('')
  const [justification, setJustification] = useState('')
  const action = useAction()
  return <Section title="Comparativa de ofertas">
    <Feedback {...action} />
    <Resource resource={initial}>{data => {
      const table = award?.evaluation ?? calculated ?? data
      const quality = Object.entries(ratings).filter(([, value]) => value.score !== '' && value.evidence.trim())
        .map(([quote_id, value]) => ({ quote_id, score: Number(value.score), evidence: value.evidence }))
      return <>
        <p className="sourcing-note">Precio {table.weights.price}% · Plazo {table.weights.delivery}% · Calidad {table.weights.quality}%</p>
        {table.offers.length ? <GridTable label="Comparativa" heads={['Proveedor', 'Total', 'Plazo', 'Puntaje', 'Evaluación']}>
          {table.offers.map(offer => <tr key={offer.id}>
            <td>{offer.supplier}<small>Revisión {offer.revision}</small></td><td>{money(offer.currency, offer.total)}</td><td>{offer.lead_days} días</td>
            <td>{offer.score ?? '—'}</td><td>{offer.exclusions.length ? offer.exclusions.map(titleOf).join(', ')
              : <details><summary>Ver desglose</summary>{offer.components.map(component => <p key={component.criterion}>
                {titleOf(component.criterion)} · {component.contribution} puntos. {component.evidence}</p>)}</details>}
              <details><summary>Ver líneas y condiciones</summary><p>{offer.terms}</p><p>{offer.comments}</p>
                <ul>{offer.lines.map(line => <li key={line.position}>{line.description} · {money(offer.currency, line.total)}</li>)}</ul>
              </details></td>
          </tr>)}
        </GridTable> : <Empty>Todavía no hay revisiones enviadas para evaluar.</Empty>}
        {canPropose && table.weights.quality > 0 && table.offers.length > 0 && <form className="sourcing-form" onSubmit={event => {
          event.preventDefault()
          void action.execute('compare', () => api2.comparison(rfq.id, quality), next => { setCalculated(next); setUsed(quality) }, 'Comparativa recalculada.')
        }}>
          <fieldset><legend>Evaluación cualitativa</legend>{table.offers.map(offer => {
            const entry = ratings[offer.id] ?? { score: '', evidence: '' }
            return <div className="field-grid" key={offer.id}>
              <label className="business-field">Puntaje de {offer.supplier}<input type="number" min="0" max="100" value={entry.score}
                onChange={event => setRatings({ ...ratings, [offer.id]: { ...entry, score: event.target.value } })} /></label>
              <label className="business-field">Evidencia de {offer.supplier}<input maxLength={500} value={entry.evidence}
                onChange={event => setRatings({ ...ratings, [offer.id]: { ...entry, evidence: event.target.value } })} /></label>
            </div>
          })}</fieldset>
          <div className="button-row"><button className="button secondary" disabled={action.busy}>Calcular con evidencias</button></div>
        </form>}
        {canPropose && table.offers.some(offer => !offer.exclusions.length) && <form className="sourcing-form" onSubmit={event => {
          event.preventDefault()
          const body = { version: rfq.version, quote_id: selected, justification, quality: used }
          void action.execute(JSON.stringify(body), key => api2.propose(rfq.id, body, key), refresh)
        }}>
          <div className="field-grid">
            <label className="business-field">Oferta para adjudicar<select required value={selected} onChange={event => setSelected(event.target.value)}>
              <option value="">Elegí una revisión</option>{table.offers.filter(row => !row.exclusions.length).map(row =>
                <option key={row.id} value={row.id}>{row.supplier} · revisión {row.revision}</option>)}
            </select></label>
            <label className="business-field">Justificación de la adjudicación<textarea required maxLength={500} value={justification}
              onChange={event => setJustification(event.target.value)} /></label>
          </div>
          <div className="button-row"><button className="button primary" disabled={action.busy}>Proponer adjudicación</button></div>
        </form>}
      </>
    }}</Resource>
  </Section>
}
