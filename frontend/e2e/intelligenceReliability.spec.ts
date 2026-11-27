import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { execFileSync, spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { appendFileSync, existsSync, mkdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { href } from '../src/navigation'
import { auth, dateIn, get, login, matchedInvoice, newPage, post } from './payablesSupport'
import type { Auth } from './payablesSupport'
import type { Detail } from '../src/intelligence/api'

const root = resolve('..')
const home = href('intelligence')
const backend = resolve(root, 'backend')
const python = resolve(backend, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const commands = resolve(backend, 'tests', 'phase51_browser_fixture.py')
const capture = process.env.PROCURE_PHASE5_CAPTURE === '1'
const fixtureEnvironment = { ...process.env, PYTHONPATH: backend }
const runPolicy = (actor: Auth, question: string) => post<Detail>(actor, '/ai/runs', { agent: 'policy', question }, 202)
const tag = (page: Page, state: string) => page.locator('.intel-tag[data-state="' + state + '"]').first()

function fixture(...args: string[]) {
  execFileSync(python, [commands, ...args], { cwd: backend, env: fixtureEnvironment, windowsHide: true, timeout: 58000 })
}

async function shot(page: Page, name: string, role = 'Cuentas por pagar') {
  if (!capture) return
  const folder = resolve(root, 'docs', 'testing', 'evidence-phase51')
  mkdirSync(folder, { recursive: true })
  const file = name + '.png'
  await page.evaluate(async () => { await document.fonts.ready; window.scrollTo(0, 0) })
  await page.screenshot({ path: resolve(folder, file), fullPage: true, animations: 'disabled', scale: 'css' })
  const view = new URL(page.url())
  appendFileSync(resolve(root, '.runtime', 'phase51-visual-routes.ndjson'), JSON.stringify({
    file, role, route: view.pathname + view.search, viewport: page.viewportSize(),
  }) + '\n')
}


test('operación de IA, trazabilidad y contingencia empresarial', async ({ page, browser, baseURL }) => {
  test.setTimeout(220000)
  if (process.env.PROCURE_AI !== '1') {
    await login(page, 'payables')
    await page.goto(home + '&panel=runtime')
    await expect(tag(page, 'AI_RUNTIME_UNAVAILABLE')).toBeVisible()
    await shot(page, '13-runtime-deshabilitado')
    const analyst = await auth(baseURL!, 'payables')
    try { await matchedInvoice(analyst, baseURL!) } finally { await analyst.client.dispose() }
    await page.goto(href('invoices'))
    await expect(page.getByRole('heading', { name: /Bandeja de facturas|Facturas con revisión/ })).toBeVisible()
    await expect(page.getByText('PH51-EVIDENCIA-30', { exact: true })).toBeVisible()
    await shot(page, '14-continuidad-facturas')
    return
  }

  fixture('probe')
  const ownerEnvironment = process.env.PROCURE_EVAL_OWNER_URL
  expect(ownerEnvironment).toBeTruthy()
  execFileSync(python, [resolve(root, 'scripts', 'Register-AIEvaluation.py')], { windowsHide: true, timeout: 20000 })
  const independent = resolve(root, '.runtime', 'phase51-acceptance.json')
  if (existsSync(independent)) {
    execFileSync(python, [resolve(root, 'scripts', 'Register-Phase51Evaluation.py')], { windowsHide: true, timeout: 20000 })
  }
  const admin = await auth(baseURL!, 'admin')
  const analyst = await auth(baseURL!, 'payables')
  const finance = await newPage(browser, baseURL!, 'finance')
  const analystPage = await newPage(browser, baseURL!, 'payables')
  try {
    await login(page, 'admin')
    await page.goto(home)
    await expect(tag(page, 'MODEL_AVAILABLE')).toBeVisible()
    await expect(page.locator('.intel-card')).toHaveCount(7)
    await shot(page, '01-siete-agentes', 'Administración')
    await page.goto(home + '&panel=evaluation')
    await expect(page.getByRole('region', { name: 'Comparación de evaluaciones' })).toBeVisible()
    await expect(page.getByRole('rowheader', { name: 'reconciliation' })).toBeVisible()
    if (!existsSync(independent)) throw new Error('Falta el informe independiente para capturar la comparación.')
    await expect(page.getByRole('cell', { name: /\d+ \/ 10/ }).first()).toBeVisible()
    await shot(page, '02-comparacion', 'Administración')
    const reconciliationMetrics = page.locator('details.intel-record').filter({
      hasText: 'reconciliation · qwen2.5:1.5b',
    }).first()
    await reconciliationMetrics.locator('summary').click()
    await expect(reconciliationMetrics.getByText('Conjunto SHA-256', { exact: false })).toBeVisible()
    await shot(page, '03-metricas-por-agente', 'Administración')
    await page.setViewportSize({ width: 820, height: 1100 })
    await expect(page.getByRole('region', { name: 'Comparación de evaluaciones' })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
    await shot(page, '15-tablet-evaluacion', 'Administración')
    await page.setViewportSize({ width: 1440, height: 1000 })

    await post(admin, '/ai/knowledge', { revision: 0, code: 'PH51-CALIBRACION', title: 'Calibración de balanzas',
      scope: 'INTERNAL', valid_from: dateIn(0), passages: [{ heading: 'Calibración',
        body: 'La calibración se revisa anualmente. Metrología conserva el certificado firmado.' }] }, 201)
    page = analystPage.page
    await page.goto(home + '&panel=knowledge')
    await page.getByLabel('Buscar políticas y procedimientos').fill('calibración')
    await page.getByRole('button', { name: 'Buscar evidencia' }).click()
    await page.getByRole('button', { name: /Calibración de balanzas.*Abrir cita/ }).click()
    await expect(page.getByRole('region', { name: 'Inspector de citas' })).toContainText('Metrología')
    await shot(page, '04-inspector-citas')
    const missing = await runPolicy(analyst, 'drones submarinos')
    fixture('abstain')
    await page.goto(href('ai-run', missing.id))
    await expect(tag(page, 'POLICY_NOT_FOUND')).toBeVisible()
    await shot(page, '05-abstencion')
    fixture('scope', 'policy')
    const selected = await runPolicy(analyst, 'calibración')
    fixture('policy-real')
    await page.goto(href('ai-run', selected.id))
    await expect(tag(page, 'SUPPORTED')).toBeVisible()
    await expect(page.getByText('Generativa validada', { exact: true })).toBeVisible()
    await shot(page, '06-respuesta-validada')

    const { id: bill } = await matchedInvoice(analyst, baseURL!)
    const failed = await post<Detail>(analyst, '/ai/runs', { agent: 'reconciliation', resource_id: bill }, 202)
    fixture('scope', 'reconciliation')
    fixture('reject')
    await page.goto(href('ai-run', failed.id))
    await expect(page.getByText('Generativa rechazada', { exact: true })).toBeVisible()
    await expect(page.getByRole('region', { name: 'Conciliación oficial' })).toContainText('EXCEPTION_REQUIRED')
    await shot(page, '07-respuesta-rechazada')
    await page.getByRole('button', { name: /Línea 1.*Abrir cita/ }).click()
    await expect(page.getByRole('region', { name: 'Inspector de citas' })).toContainText('faltan 2')
    await shot(page, '08-conciliacion-cantidades')
    await page.setViewportSize({ width: 390, height: 844 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
    await shot(page, '16-movil-conciliacion')
    await page.setViewportSize({ width: 1440, height: 1000 })

    await page.goto(home + '&panel=tools')
    await expect(page.getByText('get_reconciliation_result', { exact: true })).toBeVisible()
    await shot(page, '09-registro-mcp')
    const pending = await post<Detail>(analyst, '/ai/runs', { agent: 'reconciliation', resource_id: bill }, 202)
    const marker = resolve(root, '.runtime', 'phase51-visual-' + randomUUID() + '.json')
    const child = spawn(python, [commands, 'recover-after', marker], { cwd: backend, env: fixtureEnvironment, windowsHide: true, stdio: 'ignore' })
    const stop = () => {
      if (child.exitCode !== null || !child.pid) return
      if (process.platform === 'win32') execFileSync('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true })
      else child.kill('SIGKILL')
    }
    try {
      await expect.poll(() => existsSync(marker), { timeout: 28000 }).toBeTruthy()
      expect(JSON.parse(readFileSync(marker, 'utf8')).id).toBe(pending.id)
      await page.goto(href('ai-run', pending.id))
      await expect(page.getByRole('heading', { name: 'Propuesta de tratamiento' })).toBeVisible()
      await shot(page, '10-propuesta-pendiente')
      stop()
      fixture('restart')
      await finance.page.goto(href('ai-run', pending.id))
      await expect(finance.page.getByRole('button', { name: 'Aprobar recomendación' })).toBeVisible()
      await shot(finance.page, '11-propuesta-recuperada', 'Finanzas')
      const recovered = await get<Detail>(analyst, '/ai/runs/' + pending.id)
      expect(recovered.attempts).toBe(1)
      expect(recovered.proposal?.state).toBe('OPEN')
    } finally { if (child.exitCode === null && child.signalCode === null && !child.killed) { try { stop() } catch {} } }
    await page.goto(home + '&panel=runtime')
    await expect(tag(page, 'MODEL_AVAILABLE')).toBeVisible()
    await shot(page, '12-runtime-disponible')
    fixture('offline')
    await expect(tag(page, 'MODEL_UNAVAILABLE')).toBeVisible({ timeout: 15000 })
    await shot(page, '17-modelo-no-disponible')
    const financial = await get<{ invoice: { status: string }; decisions: unknown[] }>(analyst, '/invoices/' + bill)
    expect(financial.invoice.status).toBe('EXCEPTION_REQUIRED')
    expect(financial.decisions).toHaveLength(0)
  } finally {
    await admin.client.dispose()
    await analyst.client.dispose()
    await finance.context.close()
    await analystPage.context.close()
  }
})
