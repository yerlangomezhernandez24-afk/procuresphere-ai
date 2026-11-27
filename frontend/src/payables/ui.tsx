import type { Event } from './api'
import { timestamp } from '../enterprise/ui'
import { Empty, GridTable } from '../sourcing/ui'

const labels: Record<string, string> = {
  DRAFT: 'Borrador', VALIDATED: 'Validada', EXCEPTION_REQUIRED: 'Con discrepancias', REVIEW_PENDING: 'Revisión pendiente',
  SIMULATED_READY: 'Aprobada para simulación', APPROVED_FOR_SIMULATION: 'Aprobada para simulación', REJECTED: 'Rechazada',
  RETURNED_FOR_CORRECTION: 'Devuelta para corregir', MATCHED: 'Conciliada', MATCHED_WITH_TOLERANCE: 'Conciliada con tolerancia',
  PARTIAL_MATCH: 'Coincidencia parcial', BLOCKED: 'Bloqueada', RECEIVED: 'Recibido', EXTRACTED: 'Campos extraídos',
  REVIEW_REQUIRED: 'Revisión de campos requerida', VERIFIED: 'Verificado', UNSUPPORTED: 'Formato sin extracción automática', FAILED: 'Extracción fallida',
  OPEN: 'Abierta', ASSIGNED: 'Asignada', UNDER_REVIEW: 'En revisión', WAITING_FOR_INFORMATION: 'Esperando información', RESOLVED: 'Resuelta',
  QUANTITY_MISMATCH: 'Cantidad sin respaldo', MISSING_RECEIPT: 'Falta recepción', PRICE_MISMATCH: 'Diferencia de precio',
  TAX_MISMATCH: 'Diferencia de impuesto', DISCOUNT_MISMATCH: 'Diferencia de descuento', UNIT_MISMATCH: 'Unidad diferente',
  CURRENCY_MISMATCH: 'Moneda incompatible', UNAUTHORIZED_SUPPLIER: 'Proveedor no elegible', INVALID_PURCHASE_ORDER: 'Orden inválida',
  UNMAPPED_INVOICE_LINE: 'Línea sin asociación', PRICE_TOLERANCE: 'Dentro de tolerancia', POSSIBLE_DUPLICATE: 'Posible duplicado',
  CONFIRMED_DUPLICATE: 'Duplicado confirmado', INVOICE: 'Factura', COMMERCIAL: 'Comercial', ORDER: 'Orden',
  RECEIPT: 'Recepción', QUOTATION: 'Cotización', EXCEPTION: 'Evidencia de excepción',
  HIGH: 'Alta', NORMAL: 'Normal', LOW: 'Baja', CURRENT: 'Por vencer', '1_30': '1–30 días', '31_60': '31–60 días', '61_PLUS': '61 días o más',
  malformed_pdf: 'El PDF está dañado', malformed_xml: 'El XML está mal formado', scan_manual_review: 'PDF sin texto seleccionable',
  encrypted_pdf: 'El PDF está cifrado', xml_schema_not_supported: 'Esquema XML fuera del formato local',
  'ap.invoice.create': 'Factura registrada', 'ap.invoice.edit': 'Factura corregida', 'ap.invoice.validate': 'Factura validada',
  'ap.invoice.match': 'Conciliación ejecutada', 'ap.invoice.decision': 'Decisión financiera', 'ap.document.upload': 'Documento incorporado',
  'ap.document.extract': 'Extracción registrada', 'ap.document.verify': 'Fuente verificada', 'ap.exception.detect': 'Discrepancia detectada',
  'ap.exception.assign': 'Responsable asignado', 'ap.exception.resolve': 'Excepción resuelta', 'ap.exception.review': 'Revisión iniciada',
  'ap.exception.request_information': 'Información solicitada', 'ap.exception.comment': 'Comentario registrado',
  'ap.exception.reopen': 'Excepción reabierta', 'ap.exception.reconciled': 'Discrepancia corregida por conciliación',
}

export const apName = (key: string) => labels[key] ?? key

export function ApBadge({ state }: { state: string }) {
  const isGood = ['MATCHED', 'MATCHED_WITH_TOLERANCE', 'VERIFIED', 'SIMULATED_READY', 'RESOLVED'].includes(state)
  const isAlert = ['BLOCKED', 'EXCEPTION_REQUIRED', 'FAILED', 'REJECTED', 'PARTIAL_MATCH'].includes(state)
  return <span className={'badge ' + (isGood ? 'ready' : isAlert ? 'alert-stage' : '')}>{apName(state)}</span>
}

export function Events({ items }: { items: (Event & { resource?: string })[] }) {
  if (!items.length) return <Empty>No hay actividad registrada.</Empty>
  return <GridTable label="Actividad" heads={['Evento', 'Actor', 'Fecha', 'Evidencia']}>
    {items.map(row => <tr key={row.id}><td><strong>{apName(row.action)}</strong>{row.resource && <small>{row.resource}</small>}</td>
      <td>{row.actor}</td><td>{timestamp(row.occurred_at)}</td><td><details><summary>Ver correlación</summary>
        <p className="ap-code">{row.correlation_id}</p>
        {!!row.metadata.reason && <p>{String(row.metadata.reason)}</p>}
        {!!row.metadata.version && <small>Versión {String(row.metadata.version)}</small>}
      </details></td></tr>)}
  </GridTable>
}
