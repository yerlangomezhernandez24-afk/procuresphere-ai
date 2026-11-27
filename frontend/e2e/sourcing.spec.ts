import { expect, request, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { mkdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { EXAMPLE_ID, href } from '../src/navigation'

type Account = { email: string; password: string }
type Revision = { id: string; version: number }

function account(role: string) {
  const seed = process.env.PROCURE_TEST_DEMO
  if (!seed) throw new Error('Faltan los datos sintéticos aislados.')
  return (JSON.parse(readFileSync(seed, 'utf8')) as Record<string, Account>)[role]
}

const dateIn = (days: number) => new Date(Date.now() + days * 86400000).toISOString().slice(0, 10)

async function open(page: Page, role: string) {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  const credentials = account(role)
  await page.getByLabel('Correo electrónico').focus()
  await page.keyboard.insertText(credentials.email)
  await page.keyboard.press('Tab')
  await expect(page.getByLabel('Contraseña')).toBeFocused()
  await page.keyboard.insertText(credentials.password)
  await page.getByRole('button', { name: 'Ingresar' }).click()
  await expect(page.getByRole('button', { name: 'Cerrar sesión' })).toBeVisible()
}

async function confirm(page: Page, name: string) {
  page.once('dialog', dialog => void dialog.accept())
  await page.getByRole('button', { name }).click()
}

async function navigate(page: Page, label: string) {
  await page.getByRole('navigation', { name: 'Navegación principal' }).getByRole('link', { name: label, exact: true }).click()
}

async function evidence(page: Page, name: string, section?: Locator) {
  if (process.env.PROCURE_PHASE2_CAPTURE !== '1') return
  const selected = process.env.PROCURE_PHASE2_CAPTURE_ONLY?.split(',').map(item => item.trim())
  if (selected?.length && !selected.includes(name)) return
  const directory = resolve('..', 'docs', 'testing', process.env.PROCURE_RELEASE_EVIDENCE === '1' ? 'evidence-phase7/sourcing' : 'evidence-phase2')
  mkdirSync(directory, { recursive: true })
  await page.evaluate(async () => {
    await document.fonts.ready
    window.scrollTo({ top: 0, behavior: 'instant' })
    await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))
  })
  const options = { path: resolve(directory, name + '.png'), animations: 'disabled' as const, scale: 'css' as const }
  if (section) await section.screenshot(options)
  else await page.screenshot({ ...options, fullPage: true })
}

async function approvedRequest(origin: string) {
  const contexts = await Promise.all(['requester', 'approver'].map(async role => {
    const client = await request.newContext({ baseURL: origin })
    const response = await client.post('/api/v1/auth/login', { data: account(role), headers: { 'X-Procure-Login': '1' } })
    expect(response.status()).toBe(200)
    const identity = await response.json()
    const headers = { 'X-CSRF-Token': identity.csrf_token, 'X-Organization-ID': identity.active_organization }
    return { client, headers }
  }))
  const [applicant, reviewer] = contexts
  try {
    const departmentReply = await applicant.client.get('/api/v1/departments')
    const centerReply = await applicant.client.get('/api/v1/cost-centers')
    expect(departmentReply.ok()).toBeTruthy()
    expect(centerReply.ok()).toBeTruthy()
    const [dept] = await departmentReply.json()
    const [center] = await centerReply.json()
    const created = await applicant.client.post('/api/v1/requisitions', {
      headers: applicant.headers,
      data: {
        department_id: dept.id, cost_center_id: center.id, justification: 'Renovación sintética para verificación del flujo',
        needed_on: dateIn(2), priority: 'NORMAL', currency: 'USD',
        lines: [{ description: 'Computadoras portátiles', quantity: '5', unit_cost: '900.00' },
          { description: 'Monitores', quantity: '5', unit_cost: '180.00' }],
      },
    })
    expect(created.status()).toBe(201)
    const original = await created.json()
    const transition = async (actor: typeof applicant, event: string, record: Revision) => {
      const reply = await actor.client.post('/api/v1/requisitions/' + original.id + '/' + event, {
        headers: { ...actor.headers, 'Idempotency-Key': randomUUID() }, data: { version: record.version },
      })
      expect(reply.status()).toBe(200)
      return reply.json()
    }
    await transition(reviewer, 'approve', await transition(reviewer, 'review', await transition(applicant, 'submit', original)))
    return original.id as string
  } finally {
    await Promise.all(contexts.map(({ client }) => client.dispose()))
  }
}

test('Requisición aprobada, tres ofertas, adjudicación, orden y dos recepciones', async ({ page, browser, baseURL }, info) => {
  test.skip(info.project.name !== 'desktop', 'Flujo mutante único; el otro caso verifica móvil y tablet.')
  test.setTimeout(120000)
  const reqId = await approvedRequest(baseURL!)
  const contexts = await Promise.all(['vendor_atlas', 'vendor_beacon', 'vendor_cedar', 'reviewer', 'approver', 'auditor'].map(async role => {
    const context = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1000 } })
    return { role, context, page: await context.newPage() }
  }))
  try {
    const [atlas, beacon, cedar, reviewer, approver, auditor] = contexts.map(entry => entry.page)
    await open(page, 'procurement')
    await expect(page.getByRole('heading', { name: 'Actividad de compras' })).toBeVisible()
    await navigate(page, 'Proveedores')
    await expect(page.getByRole('link', { name: 'Atlas Circuit Labs' })).toBeVisible()
    await page.getByLabel('Buscar proveedor').fill('sin resultados')
    await page.getByRole('button', { name: 'Buscar', exact: true }).click()
    await expect(page.getByText('No hay proveedores para los filtros seleccionados.')).toBeVisible()
    await page.getByLabel('Buscar proveedor').fill('')
    await page.getByRole('button', { name: 'Buscar', exact: true }).click()
    await expect(page.getByRole('link', { name: 'Atlas Circuit Labs' })).toBeVisible()
    await evidence(page, '02-directorio')
    await page.getByRole('link', { name: 'Atlas Circuit Labs' }).click()
    await expect(page.getByRole('heading', { name: 'Atlas Circuit Labs' })).toBeVisible()
    await evidence(page, '03-supplier-360')

    await navigate(page, 'Cotizaciones')
    await page.getByRole('button', { name: 'Nueva RFQ' }).click()
    await page.getByLabel('Solicitud aprobada').selectOption(reqId)
    const name = 'Renovación de puestos de ingeniería'
    await page.getByLabel('Nombre de la RFQ').fill(name)
    await page.getByLabel('Categoría').fill('Equipamiento tecnológico')
    const deadline = new Date(Date.now() + 3 * 86400000)
    await page.getByLabel('Cierre de ofertas').fill(new Date(deadline.getTime() - deadline.getTimezoneOffset() * 60000).toISOString().slice(0, 16))
    await page.getByLabel('Especificación de línea 1').fill('Memoria mínima 16 GB; entrega individual')
    await page.getByLabel('Especificación de línea 2').fill('Pantalla 24 pulgadas con cable')
    for (const vendor of ['Atlas Circuit Labs', 'Beacon Peripheral Works', 'Cedar Node Supply']) {
      await page.getByRole('checkbox', { name: vendor }).check()
    }
    await page.getByRole('button', { name: 'Guardar RFQ' }).click()
    await expect(page.getByRole('heading', { name })).toBeVisible()
    const rfq = new URL(page.url()).searchParams.get('id')
    await confirm(page, 'Publicar RFQ')
    await expect(page.getByRole('heading', { name: 'Ofertas confidenciales' })).toBeVisible()
    await evidence(page, '05-rfq')

    for (const [index, vendor] of [atlas, beacon, cedar].entries()) {
      await open(vendor, contexts[index].role)
      await expect(vendor.getByRole('heading', { name: 'Portal del proveedor' })).toBeVisible()
      await expect(vendor.getByRole('link', { name: 'Presupuestos' })).toHaveCount(0)
      await expect(vendor.getByRole('link', { name })).toBeVisible()
      if (!index) await evidence(vendor, '04-portal')
      await vendor.getByRole('link', { name }).click()
      await vendor.getByRole('button', { name: 'Preparar oferta' }).click()
      await vendor.getByLabel('Precio unitario · línea 1').fill(String(840 + index * 10))
      await vendor.getByLabel('Precio unitario · línea 2').fill(String(160 + index * 10))
      await vendor.getByLabel('Plazo en días').fill(String(index + 5))
      await vendor.getByLabel('Oferta válida hasta').fill(dateIn(45))
      await vendor.getByLabel('Condiciones comerciales').fill('Precios de demostración en USD. Entrega en una sede.')
      if (!index) await evidence(vendor, '06-cotizacion')
      await vendor.getByRole('button', { name: 'Guardar borrador de oferta' }).click()
      await confirm(vendor, 'Enviar oferta')
      await expect(vendor.getByText('Enviada', { exact: true })).toBeVisible()
    }
    await confirm(page, 'Cerrar ofertas')
    await page.getByRole('button', { name: 'Iniciar evaluación' }).click()
    await expect(page.getByRole('region', { name: 'Comparativa' }).getByRole('row')).toHaveCount(4)
    await expect(page.getByRole('region', { name: 'Comparativa' }).getByText('100.00', { exact: true })).toBeVisible()
    await expect(page.getByLabel('Oferta para adjudicar')).toBeVisible()
    await page.getByText('Ver desglose', { exact: true }).first().click()
    await expect(page.getByText('Precio · 70.00 puntos.', { exact: false })).toBeVisible()
    await evidence(page, '07-comparacion', page.getByRole('heading', { name: 'Comparativa de ofertas' }).locator('../..'))
    await page.getByLabel('Oferta para adjudicar').selectOption({ label: 'Atlas Circuit Labs · revisión 1' })
    await page.getByLabel('Justificación de la adjudicación').fill('Oferta de mayor puntuación y plazo verificable.')
    await page.getByRole('button', { name: 'Proponer adjudicación' }).click()
    await expect(page.getByText('Propuesta', { exact: true })).toBeVisible()

    await open(reviewer, 'reviewer')
    await reviewer.goto('/?view=rfq&id=' + rfq)
    await expect(reviewer.getByRole('button', { name: 'Confirmar adjudicación' })).toBeVisible()
    await evidence(reviewer, '08-adjudicacion')
    await confirm(reviewer, 'Confirmar adjudicación')
    await expect(reviewer.getByText('Confirmada', { exact: true })).toBeVisible()

    await page.reload()
    await page.getByLabel('Fecha prevista de entrega').fill(dateIn(15))
    await page.getByRole('button', { name: 'Crear orden' }).click()
    await expect(page.getByRole('heading', { name: /^OC-\d+$/ })).toBeVisible()
    const orderUrl = new URL(page.url())
    await expect(page.getByText('Borrador', { exact: true }).first()).toBeVisible()
    await evidence(page, '18-orden-preparada')
    const orderLabel = await page.getByRole('heading', { name: /^OC-\d+$/ }).innerText()
    await page.getByRole('button', { name: 'Enviar a aprobación' }).click()
    await expect(page.getByText('Pendiente de aprobación', { exact: true }).first()).toBeVisible()

    await open(approver, 'approver')
    await approver.goto(orderUrl.pathname + orderUrl.search)
    await expect(approver.getByRole('button', { name: 'Aprobar orden' })).toBeVisible()
    await evidence(approver, '09-aprobacion-orden')
    await confirm(approver, 'Aprobar orden')
    await expect(approver.getByText('Aprobada', { exact: true }).first()).toBeVisible()
    await page.reload()
    await confirm(page, 'Emitir orden')
    await expect(page.getByRole('heading', { name: 'Compromiso presupuestario' })).toBeVisible()
    await evidence(page, '10-orden-emitida')

    await navigate(atlas, 'Mis órdenes')
    await atlas.getByRole('link', { name: orderLabel }).click()
    await atlas.getByRole('button', { name: 'Reconocer orden' }).click()
    await expect(atlas.getByText('Reconocida', { exact: true })).toBeVisible()
    await navigate(beacon, 'Mis órdenes')
    await expect(beacon.getByText('Todavía no hay órdenes de compra visibles.')).toBeVisible()
    await beacon.goto('/?view=portal-order&id=' + orderUrl.searchParams.get('id'))
    await expect(beacon.getByRole('alert')).toContainText('No se encontró la orden.')
    await beacon.goto(href('budgets'))
    await expect(beacon.getByRole('alert')).toContainText('Tu rol no permite acceder a esta vista.')
    await evidence(beacon, '19-acceso-denegado')

    await page.reload()
    await page.getByRole('button', { name: 'Registrar recepción' }).click()
    await page.getByLabel('Referencia de entrega').fill('ENTREGA-01')
    await page.getByLabel('Entregado · línea 1').fill('3')
    await page.getByLabel('Aceptado · línea 1').fill('2')
    await page.getByLabel('Rechazado · línea 1').fill('1')
    await page.getByLabel('Observación · línea 1').fill('Embalaje dañado, requiere reemplazo')
    await page.getByRole('button', { name: 'Confirmar recepción' }).click()
    await expect(page.getByText('Recepción parcial', { exact: true }).first()).toBeVisible()
    await page.getByRole('button', { name: 'ENTREGA-01' }).click()
    await expect(page.getByRole('region', { name: 'Detalle de recepción' })).toContainText('Embalaje dañado')
    await evidence(page, '11-recepcion-parcial')

    await page.getByRole('button', { name: 'Registrar recepción' }).click()
    await page.getByLabel('Referencia de entrega').fill('ENTREGA-02')
    await page.getByLabel('Entregado · línea 1').fill('3')
    await page.getByLabel('Aceptado · línea 1').fill('3')
    await page.getByLabel('Entregado · línea 2').fill('5')
    await page.getByLabel('Aceptado · línea 2').fill('5')
    await page.getByRole('button', { name: 'Confirmar recepción' }).click()
    await expect(page.getByText('Recepción completa', { exact: true }).first()).toBeVisible()
    await evidence(page, '12-recepcion-completa')

    await navigate(page, 'Compromisos')
    await page.getByRole('button', { name: 'Ver movimientos' }).click()
    await expect(page.getByRole('region', { name: 'Movimientos de la orden' })).toContainText('Conversión de reserva')
    await expect(page.getByText('USD 5,000.00', { exact: true }).first()).toBeVisible()
    await evidence(page, '13-compromiso')
    await navigate(page, 'Dashboard')
    await expect(page.getByText('Órdenes entregadas', { exact: true }).locator('..')).toContainText('1')
    await evidence(page, '01-dashboard')

    await open(auditor, 'auditor')
    await navigate(auditor, 'Auditoría')
    await expect(auditor.getByText('Recepción registrada', { exact: true }).first()).toBeVisible()
    await evidence(auditor, '14-auditoria')

    await page.goto(href('studio', EXAMPLE_ID))
    await expect(page.getByText('Design Mode — Execution Not Enabled', { exact: true })).toBeVisible()
    await expect(page.locator('.react-flow__node')).toHaveCount(7)
    await evidence(page, '20-workflow-studio')
  } finally {
    await Promise.all(contexts.map(entry => entry.context.close()))
  }
})

test('Teclado, separación de interfaz y adaptación en móvil y tablet', async ({ page }, info) => {
  test.skip(info.project.name !== 'mobile', 'Capturas y aserciones de adaptación.')
  await open(page, 'vendor_atlas')
  await expect(page.getByRole('navigation', { name: 'Navegación principal' }).getByRole('link')).toHaveCount(2)
  await expect(page.getByRole('heading', { name: 'Portal del proveedor' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await evidence(page, '16-movil-portal')
  await page.getByRole('button', { name: 'Cerrar sesión' }).click()
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()

  await open(page, 'procurement')
  await navigate(page, 'Proveedores')
  await expect(page.getByRole('heading', { name: 'Directorio de proveedores' })).toBeVisible()
  const table = page.getByRole('region', { name: 'Directorio de proveedores' })
  await table.focus()
  await expect(table).toBeFocused()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await evidence(page, '15-movil-directorio')
  await page.setViewportSize({ width: 820, height: 1180 })
  await page.getByRole('link', { name: 'Atlas Circuit Labs' }).click()
  await expect(page.getByRole('heading', { name: 'Atlas Circuit Labs' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(820)
  await evidence(page, '17-tablet-proveedor')
})
