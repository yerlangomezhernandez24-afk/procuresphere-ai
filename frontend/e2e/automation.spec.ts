import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { mkdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { randomUUID } from 'node:crypto'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { EXAMPLE_ID, href } from '../src/navigation'
import { api, auth, dateIn, get, login, newPage, post, seedOrder } from './payablesSupport'
import type { Auth, State } from './payablesSupport'

const flowName = 'Conciliación de equipos y revisión'
const auto = href('automation')
const state = (page: Page, name: string) => page.locator('.automation-tag').and(page.getByText(name, { exact: true })).first()
const panel = (page: Page, name: string) => page.getByRole('navigation', { name: 'Centro de automatización' })
  .getByRole('button', { name, exact: true }).click()
const executionTab = (page: Page, name: string) => page.getByRole('navigation', { name: 'Detalle de ejecución' })
  .getByRole('button', { name, exact: true }).click()

async function picture(page: Page, name: string) {
  if (process.env.PROCURE_PHASE4_CAPTURE !== '1') return
  const target = resolve('..', 'docs', 'testing', process.env.PROCURE_RELEASE_EVIDENCE === '1' ? 'evidence-phase7/workflow' : 'evidence-phase4')
  mkdirSync(target, { recursive: true })
  await page.evaluate(async () => {
    await document.fonts.ready
    await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))
  })
  if (name !== '05-condicion-tipificada') {
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }))
  }
  await page.screenshot({ path: resolve(target, name + '.png'), animations: 'disabled', fullPage: true, scale: 'css' })
}

async function invoice(actor: Auth, order: State & { supplier: string }, number: string, quantity: string) {
  const source = { invoice_number: number, currency: 'USD', issued_on: dateIn(0), due_on: dateIn(30),
    reported_total: Number(quantity) * 100 + '.00', lines: [{
      item_code: 'WF-1', description: 'Equipos verificados', unit: 'EACH', quantity, unit_cost: '100.00', order_position: 1,
    }] }
  const params = new URLSearchParams({ name: number + '.json', supplier_id: order.supplier, related_id: order.id })
  const upload = await actor.client.post(api + '/documents?' + params, {
    data: Buffer.from(JSON.stringify(source)),
    headers: { ...actor.headers, 'Content-Type': 'application/octet-stream', 'Idempotency-Key': randomUUID() },
  })
  expect(upload.status(), await upload.text()).toBe(201)
  const document: State = await upload.json()
  await post(actor, '/documents/' + document.id + '/extract', { version: document.version })
  const draft = await post(actor, '/invoices', { ...source, order_id: order.id, document_id: document.id }, 201)
  return post(actor, '/invoices/' + draft.id + '/validate', { version: draft.version, reason: 'Fuente sintética revisada.' })
}

test('Studio, simulación, publicación, recepción y decisión independiente con evidencia visual', async ({ page, browser, baseURL }) => {
  test.setTimeout(210000)
  const contexts: Awaited<ReturnType<typeof newPage>>[] = []
  const serverClients: Auth[] = []
  await login(page, 'payables')
  for (const role of ['admin', 'finance']) contexts.push(await newPage(browser, baseURL!, role))
  const [admin, finance] = contexts.map(item => item.page)
  try {
    await page.goto(auto)
    await expect(page.getByRole('heading', { name: 'Centro de automatización' })).toBeVisible()
    await expect(page.getByText('Sin registros para los filtros actuales.')).toBeVisible()
    await picture(page, '01-centro-inicial')
    await panel(page, 'Estado del runtime')
    await expect(page.getByText('Operativo', { exact: true })).toBeVisible()
    const version = JSON.parse(readFileSync(resolve('package.json'), 'utf8')).version
    await expect(page.getByText('ProcureSphere AI · v' + version, { exact: true })).toBeVisible()
    await picture(page, '02-estado-worker')
    await page.goto(href('studio', EXAMPLE_ID))
    await expect(page.getByText('Design Mode — Execution Not Enabled', { exact: true })).toBeVisible()
    await page.goto(auto)

    await page.getByRole('link', { name: 'Abrir Workflow Studio' }).click()
    await expect(page.getByRole('heading', { name: 'Nuevo workflow' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Agregar Conciliar factura' })).toBeVisible()
    await picture(page, '03-studio-lienzo-inicial')
    await page.getByLabel('Buscar nodos').fill('recepción')
    await expect(page.getByRole('button', { name: 'Agregar Esperar recepción' })).toBeVisible()
    await picture(page, '04-biblioteca-busqueda')
    await page.getByLabel('Buscar nodos').clear()
    await page.getByRole('button', { name: 'Usar flujo de conciliación' }).click()
    await page.getByLabel('Nombre del workflow').fill(flowName)
    await page.getByLabel('Seleccionar nodo').selectOption('check')
    await expect(page.getByLabel('Campo evaluado')).toHaveValue('invoice_state')
    await picture(page, '05-condicion-tipificada')
    await page.getByRole('button', { name: 'Agregar Aviso interno' }).click()
    await page.getByRole('button', { name: 'Validar', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Errores de validación' })).toBeVisible()
    await picture(page, '06-error-de-validacion')
    await page.getByRole('button', { name: 'Eliminar nodo', exact: true }).click()
    await page.getByRole('button', { name: 'Ajustar vista' }).click()
    await page.getByRole('button', { name: 'Guardar', exact: true }).click()
    await expect(page.getByText('Revisión 1 guardada.', { exact: true })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Versiones y ejecución' })).toBeVisible()
    await expect(page.getByText('Revisión guardada 1 · Borrador', { exact: true })).toBeVisible()
    await picture(page, '07-proceso-guardado')
    const studio = new URL(page.url()).search
    const workflow = new URL(page.url()).searchParams.get('id')!
    await page.getByRole('button', { name: 'Validar para ejecución' }).click()
    await expect(page.getByText('Revisión ejecutable validada.', { exact: true })).toBeVisible()
    await picture(page, '08-compilacion-valida')
    await page.getByLabel('Resultado de muestra').selectOption('PARTIAL_MATCH')
    await page.getByRole('button', { name: 'Simular revisión' }).click()
    await expect(page.getByRole('heading', { name: 'Ruta prevista' })).toBeVisible()
    await picture(page, '09-simulacion-recepcion-parcial')

    await admin.goto('/' + studio)
    await admin.getByLabel('Disparador de la publicación').selectOption('InvoiceValidated')
    await admin.getByRole('button', { name: 'Publicar revisión' }).click()
    await expect(admin.getByText('Revisión 1 publicada.', { exact: true })).toBeVisible()
    await picture(admin, '10-publicacion-por-evento')
    await admin.getByText('Historial de versiones', { exact: true }).click()
    await admin.getByRole('button', { name: 'Abrir revisión 1' }).click()
    await expect(admin.getByRole('heading', { name: 'Revisión 1 · Solo lectura' })).toBeVisible()
    await picture(admin, '11-version-solo-lectura')

    for (const role of ['payables', 'receiving', 'admin']) serverClients.push(await auth(baseURL!, role))
    const [ap, receiver, release] = serverClients
    const order = await seedOrder(baseURL!, '30', '28')
    const bill = await invoice(ap, order, 'AUT-REC-0030', '30')
    await page.goto(auto)
    await expect(state(page, 'En espera de evento')).toBeVisible({ timeout: 25000 })
    await picture(page, '12-monitor-espera-evento')
    const link = page.getByRole('link', { name: /Conciliación de equipos.*AUT-REC-0030/ })
    await link.click()
    const execution = new URL(page.url()).searchParams.get('id')!
    await expect(page.getByRole('heading', { name: 'Grafo de ejecución' })).toBeVisible()
    await expect(page.locator('[data-node-id=wait]')).toHaveAttribute('data-step-state', 'WAITING')
    await picture(page, '13-grafo-espera-recepcion')
    await page.getByRole('button', { name: /Conciliación inicial.*Correcto/ }).click()
    await page.getByText('Resultado del nodo · Conciliación inicial', { exact: true }).click()
    await expect(page.getByText(/PARTIAL_MATCH/)).toBeVisible()
    await picture(page, '14-evidencia-conciliacion')
    await post(receiver, '/purchase-orders/' + order.id + '/receipts', { version: order.version, delivery_reference: 'ACTA-002',
      lines: [{ position: 1, delivered: '2', accepted: '2', rejected: '0' }] }, 201)
    await expect(state(page, 'En revisión humana')).toBeVisible({ timeout: 25000 })
    await page.locator('[data-node-id=review]').click()
    await picture(page, '15-grafo-revision-humana')

    await finance.goto(auto + '&panel=tasks')
    await expect(finance.getByRole('link', { name: /AUT-REC-0030/ })).toBeVisible()
    await picture(finance, '16-bandeja-revision')
    await finance.getByRole('link', { name: /AUT-REC-0030/ }).click()
    await expect(finance.getByRole('heading', { name: 'Evidencia de decisión' })).toBeVisible()
    await expect(finance.getByRole('button', { name: 'Aceptar tarea' })).toBeEnabled()
    await picture(finance, '17-detalle-evidencia-humana')
    await finance.getByRole('button', { name: 'Aceptar tarea' }).click()
    await expect(finance.getByText('Aceptaste esta tarea.')).toBeVisible()
    await finance.getByLabel('Comentario de decisión').fill('Cotejé las dos recepciones y el documento.')
    await picture(finance, '18-tarea-aceptada')
    await finance.getByRole('button', { name: 'Aprobar simulación' }).click()
    await expect(state(finance, 'Aprobada')).toBeVisible()
    await picture(finance, '19-decision-independiente')
    await expect(state(page, 'Completada')).toBeVisible({ timeout: 20000 })
    await page.reload()
    await expect(state(page, 'Completada')).toBeVisible()
    await picture(page, '20-ejecucion-finalizada')
    await executionTab(page, 'Auditoría')
    await expect(page.getByText('effect.committed', { exact: true }).first()).toBeVisible()
    await picture(page, '21-auditoria')
    await executionTab(page, 'Intentos')
    await expect(page.getByText(/match · Intento 1/)).toBeVisible()
    await picture(page, '22-intentos')
    const approved = await get<{ invoice: { status: string }; decisions: unknown[] }>(ap, '/invoices/' + bill.id)
    expect(approved.invoice.status).toBe('SIMULATED_READY')
    expect(approved.decisions).toHaveLength(1)

    await page.goto(auto)
    await panel(page, 'Eventos')
    await page.locator('summary.automation-row').filter({ hasText: 'Recepción registrada' }).first().click()
    await expect(page.locator('details.automation-event[open]').getByText('Correlación', { exact: true })).toBeVisible()
    await picture(page, '23-explorador-eventos')
    await panel(page, 'Incidentes')
    await expect(page.getByText('No hay incidentes técnicos registrados.')).toBeVisible()
    await picture(page, '24-centro-incidentes')

    const second = await seedOrder(baseURL!, '10', '10')
    await post(release, '/automation/workflows/' + workflow + '/disable', { revision: 1 })
    const manual = await post<{ id: string; version: number }>(release, '/workflows', {
      name: 'Pausa programada de verificación', graph: { nodes: [
        { id: 'start', type: 'start', name: 'Inicio', position: { x: 0, y: 0 } },
        { id: 'wait', type: 'delay', name: 'Pausa de verificación', position: { x: 0, y: 110 }, config: { seconds: 20 } },
        { id: 'end', type: 'end', name: 'Cierre', position: { x: 0, y: 220 } },
      ], edges: [{ id: 'e1', source: 'start', target: 'wait' }, { id: 'e2', source: 'wait', target: 'end' }] },
    }, 201)
    await post(release, '/automation/workflows/' + manual.id + '/compile', { revision: manual.version })
    await post(release, '/automation/workflows/' + manual.id + '/publish', { revision: manual.version })
    const later = await invoice(ap, second, 'AUT-TIMER-0010', '10')
    await page.goto(href('studio', manual.id))
    await page.getByRole('button', { name: 'Cargar facturas aptas' }).click()
    await page.getByLabel('Factura para ejecutar').selectOption(later.id)
    await picture(page, '25-preparar-inicio-manual')
    await page.getByRole('button', { name: 'Iniciar revisión 1' }).click()
    await expect(state(page, 'En pausa')).toBeVisible({ timeout: 10000 })
    await picture(page, '26-temporizador-duradero')
    page.once('dialog', dialog => dialog.accept())
    await page.getByRole('button', { name: 'Cancelar ejecución' }).click()
    await expect(state(page, 'Cancelada')).toBeVisible()
    await picture(page, '27-ejecucion-cancelada')

    await page.setViewportSize({ width: 820, height: 1024 })
    await page.goto(auto)
    await expect(page.getByRole('heading', { name: 'Centro de automatización' })).toBeVisible()
    await expect(page.getByText('Completadas', { exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBeTruthy()
    await picture(page, '28-centro-tablet')
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(href('execution', execution))
    await expect(page.getByRole('heading', { name: flowName })).toBeVisible()
    await expect(page.getByRole('button', { name: /Conciliación inicial.*Correcto/ })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBeTruthy()
    await picture(page, '29-pasos-movil')
    await page.keyboard.press('Tab')
    expect(await page.evaluate(() => document.activeElement?.tagName)).not.toBe('BODY')
  } finally {
    await Promise.all(contexts.map(item => item.context.close()))
    await Promise.all(serverClients.map(actor => actor.client.dispose()))
  }
})


test('contención PostgreSQL, reintentos acotados e incidente visible', async ({ page, baseURL }) => {
  test.setTimeout(120000)
  const release = await auth(baseURL!, 'admin')
  const analyst = await auth(baseURL!, 'payables')
  const backend = resolve('..', 'backend')
  const lockFixture = resolve(backend, 'tests', 'phase4_visual_fault_fixture.py')
  const python = resolve(backend, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')
  await login(page, 'payables')
  try {
    const order = await seedOrder(baseURL!, '10', '10')
    const bill = await invoice(analyst, order, 'AUT-INCIDENT-0010', '10')
    const workflow = await post<{ id: string; version: number }>(release, '/workflows', {
      name: 'Conciliación con orden en actualización', graph: { nodes: [
        { id: 'start', type: 'start', name: 'Inicio', position: { x: 0, y: 0 } },
        { id: 'match', type: 'reconcile', name: 'Conciliar factura', position: { x: 0, y: 110 } },
        { id: 'end', type: 'end', name: 'Cierre', position: { x: 0, y: 220 } },
      ], edges: [{ id: 'ln1', source: 'start', target: 'match' }, { id: 'ln2', source: 'match', target: 'end' }] },
    }, 201)
    await post(release, '/automation/workflows/' + workflow.id + '/compile', { revision: workflow.version })
    await post(release, '/automation/workflows/' + workflow.id + '/publish', { revision: workflow.version })
    const lock = spawn(python, [lockFixture, order.id], { cwd: backend,
      env: { ...process.env, PYTHONPATH: backend }, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] })
    const exited = once(lock, 'close')
    try {
      const output = await Promise.race([once(lock.stdout, 'data'), exited.then(() => [])])
      expect(String(output[0])).toContain('LOCKED')
      const run = await post(analyst, '/automation/executions', {
        workflow_id: workflow.id, revision: workflow.version, invoice_id: bill.id,
      }, 201)
      await page.goto(href('execution', run.id))
      await expect(state(page, 'Reintento previsto')).toBeVisible({ timeout: 26500 })
      await picture(page, '30-reintento-por-contencion')
      await expect(state(page, 'Fallida')).toBeVisible({ timeout: 39000 })
      await executionTab(page, 'Intentos')
      await expect(page.getByText('match · Intento 3')).toBeVisible()
      await expect(page.getByText('database_transient', { exact: true })).toHaveCount(3)
      await picture(page, '31-intentos-agotados')
      const actual = await get<{ invoice: { status: string }; decisions: unknown[] }>(analyst, '/invoices/' + bill.id)
      expect(actual.invoice.status).toBe('VALIDATED')
      expect(actual.decisions).toHaveLength(0)
      await page.goto(auto + '&panel=incidents')
      await page.getByRole('link', { name: /Conciliación con orden en actualización/ }).click()
      await expect(page.getByRole('heading', { name: 'Incidente de automatización' })).toBeVisible()
      await expect(page.getByText('database_transient', { exact: true })).toBeVisible()
      await picture(page, '32-incidente-tecnico')
    } finally {
      lock.stdin.end()
      await exited
    }
  } finally {
    await Promise.all([release.client.dispose(), analyst.client.dispose()])
  }
})
