import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { appendFileSync, mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { randomUUID } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { href } from '../src/navigation'
import { api, auth, dateIn, get, login, newPage, post, seedOrder } from './payablesSupport'
import type { Auth, State } from './payablesSupport'

const home = href('intelligence')
const on = process.env.PROCURE_AI === '1'
const section = (page: Page, name: string) => page.getByRole('navigation', { name: 'Inteligencia local' })
  .getByRole('button', { name, exact: true }).click()
const status = (page: Page, name: string) => page.locator('.intel-tag').and(page.getByText(name, { exact: true })).first()
async function picture(page: Page, name: string, role = 'Cuentas por pagar') {
  if (process.env.PROCURE_PHASE5_CAPTURE !== '1') return
  const focus = process.env.PROCURE_PHASE5_CAPTURE_ONLY?.split(',')
  if (focus?.length && !focus.includes(name)) return
  const path = resolve('..', '.runtime', 'phase5-browser-current')
  mkdirSync(path, { recursive: true })
  await page.evaluate(async () => { await document.fonts.ready; window.scrollTo(0, 0) })
  const file = name + '.png'
  await page.screenshot({ path: resolve(path, file), fullPage: true, animations: 'disabled', scale: 'css' })
  const view = new URL(page.url())
  appendFileSync(resolve('..', '.runtime', 'phase5-browser-current-routes.ndjson'), JSON.stringify({ file, role, route: view.pathname + view.search }) + '\n')
}

async function invoice(actor: Auth, order: State & { supplier: string }) {
  const source = { invoice_number: 'AI-EVIDENCIA-0030', currency: 'USD', issued_on: dateIn(0),
    due_on: dateIn(30), reported_total: '3000.00',
    lines: [{ item_code: 'AI30', description: 'Equipos verificados', unit: 'EACH', quantity: '30', unit_cost: '100.00', order_position: 1 }] }
  const params = new URLSearchParams({ name: 'Factura-sintetica-30.json', supplier_id: order.supplier, related_id: order.id })
  const response = await actor.client.post(api + '/documents?' + params, { data: Buffer.from(JSON.stringify(source)),
    headers: { ...actor.headers, 'Content-Type': 'application/octet-stream', 'Idempotency-Key': randomUUID() } })
  expect(response.status()).toBe(201)
  const doc: State = await response.json()
  await post(actor, '/documents/' + doc.id + '/extract', { version: doc.version })
  const bill = await post(actor, '/invoices', { ...source, order_id: order.id, document_id: doc.id }, 201)
  return { doc, bill }
}

test('evidencia documental, conocimiento autorizado y conciliación con el modelo local', async ({ page, browser, baseURL }) => {
  test.setTimeout(210000)
  await login(page, 'payables')
  await page.goto(home)
  await expect(page.getByRole('heading', { name: 'Centro de inteligencia local' })).toBeVisible()
  if (!on) {
    await expect(status(page, 'Inferencia deshabilitada')).toBeVisible()
    await section(page, 'Runtime')
    await picture(page, '13-runtime-deshabilitado')
    await page.goto(href('invoices'))
    await expect(page.getByRole('heading', { name: /Bandeja de facturas|Facturas con revisión/ })).toBeVisible()
    return
  }
  await expect(status(page, 'Modelo disponible')).toBeVisible({ timeout: 18000 })
  await expect(page.getByRole('heading', { name: 'Catálogo de agentes' })).toBeVisible()
  await picture(page, '01-centro-y-catalogo')
  const admin = await newPage(browser, baseURL!, 'admin')
  const analyst = await auth(baseURL!, 'payables')
  try {
    await admin.page.goto(home + '&panel=knowledge')
    await admin.page.getByRole('button', { name: 'Nueva política' }).click()
    await admin.page.getByLabel('Código').fill('SINT-AI-30')
    await admin.page.getByLabel('Título', { exact: true }).fill('Política sintética de homologación')
    await admin.page.getByLabel('Vigente desde').fill(dateIn(0))
    await admin.page.getByLabel('Título del pasaje').fill('Homologación y responsable')
    await admin.page.getByLabel('Pasaje', { exact: true }).fill('La homologación exige la aprobación del Comité de Compras. El requisito se verifica antes de iniciar una contratación.')
    await admin.page.getByRole('button', { name: 'Publicar política' }).click()
    await expect(admin.page.getByText('Política sintética de homologación', { exact: true })).toBeVisible()
    await picture(admin.page, '02-politica-publicada', 'Administración')
    await section(page, 'Conocimiento')
    await page.getByLabel('Buscar políticas y procedimientos').fill('homologación')
    await page.getByRole('button', { name: 'Buscar evidencia' }).click()
    await page.getByRole('button', { name: /Política sintética.*Abrir cita/ }).click()
    await expect(page.getByRole('region', { name: 'Inspector de citas' })).toContainText('Comité de Compras')
    await picture(page, '03-cita-vigente')
    await section(page, 'Agentes')
    await page.getByRole('button', { name: /Políticas y cumplimiento/ }).click()
    await page.getByLabel('Pregunta').fill('homologación')
    await picture(page, '04-consulta-asistida')
    await page.getByRole('button', { name: 'Iniciar investigación' }).click()
    await expect(page.getByRole('heading', { name: 'Actividad persistida' })).toBeVisible()
    await expect(status(page, 'Completada')).toBeVisible({ timeout: 55000 })
    await expect(status(page, 'Evidencia disponible')).toBeVisible()
    await expect(page.getByText('Resumen determinista', { exact: true })).toBeVisible()
    await picture(page, '05-respuesta-validada')

    const order = await seedOrder(baseURL!, '30', '28')
    const { doc, bill } = await invoice(analyst, order)
    await page.goto(href('ai-document', doc.id))
    await expect(status(page, 'Importes conciliados')).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Campos extraídos' })).toBeVisible()
    await picture(page, '06-procedencia-documental')
    await page.getByLabel('Motivo de revisión').fill('Cotejé el archivo sintético y los importes con el original.')
    await page.getByRole('button', { name: 'Confirmar extracción' }).click()
    await expect(status(page, 'Confirmada')).toBeVisible()
    await picture(page, '07-extraccion-revisada')
    const validated = await post(analyst, '/invoices/' + bill.id + '/validate', { version: bill.version, reason: 'Revisión de factura independiente de la extracción.' })
    await post(analyst, '/invoices/' + bill.id + '/match', { version: validated.version })
    await page.goto(home)
    await page.getByRole('button', { name: /Investigación de conciliación/ }).click()
    await page.getByLabel('Identificador del expediente').fill(bill.id)
    await page.getByRole('button', { name: 'Iniciar investigación' }).click()
    await expect(status(page, 'Completada')).toBeVisible({ timeout: 55000 })
    await expect(page.getByRole('region', { name: 'Conciliación oficial' })).toContainText('EXCEPTION_REQUIRED')
    await page.getByRole('button', { name: /Línea 1.*Abrir cita/ }).click()
    await expect(page.getByRole('region', { name: 'Inspector de citas' })).toContainText('faltan 2')
    const final = await get<{ invoice: { status: string }; decisions: unknown[] }>(analyst, '/invoices/' + bill.id)
    expect(final.invoice.status).toBe('EXCEPTION_REQUIRED')
    expect(final.decisions).toHaveLength(0)
    await picture(page, '08-conciliacion-con-evidencia')
    await page.goto(home + '&panel=tools')
    await expect(page.getByText('get_reconciliation_result', { exact: true })).toBeVisible()
    await picture(page, '09-registro-mcp')
    await section(page, 'Runtime')
    await expect(page.getByText('Versión de Ollama', { exact: true })).toBeVisible()
    await picture(page, '10-runtime-cliente')
    const evaluationFixture = resolve('..', '.runtime', 'phase5-inference.json')
    if (process.env.PROCURE_EVAL_OWNER_URL && existsSync(evaluationFixture)) {
      const python = resolve('..', 'backend', '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
      execFileSync(python, [resolve('..', 'scripts', 'Register-AIEvaluation.py')], { windowsHide: true })
    }
    await page.setViewportSize({ width: 820, height: 1050 })
    await section(page, 'Evaluación')
    await expect(page.getByRole('heading', { name: 'Evaluación de IA' })).toBeVisible()
    if (existsSync(evaluationFixture)) await expect(page.getByText('policy · qwen2.5:1.5b', { exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
    await picture(page, '11-tablet-evaluacion')
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(home)
    await expect(page.getByRole('heading', { name: 'Catálogo de agentes' })).toBeVisible()
    await expect(page.getByRole('button', { name: /Políticas y cumplimiento/ })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
    await picture(page, '12-movil-catalogo')
    await page.keyboard.press('Tab')
    expect(await page.evaluate(() => document.activeElement?.tagName)).not.toBe('BODY')
  } finally {
    await analyst.client.dispose()
    await admin.context.close()
  }
})
