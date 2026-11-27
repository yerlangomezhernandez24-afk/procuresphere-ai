import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { appendFileSync, mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { href } from '../src/navigation'
import { auth, dateIn, get, login, matchedInvoice, newPage, post } from './payablesSupport'
import type { Detail } from '../src/intelligence/api'

const home = href('intelligence')
const runtimeEnabled = process.env.PROCURE_AI === '1'
const state = (page: Page, value: string) => page.locator('.intel-tag[data-state="' + value + '"]').first()

async function evidence(page: Page, name: string, role: string) {
  if (process.env.PROCURE_PHASE5_CAPTURE !== '1') return
  const folder = resolve('..', 'docs', 'testing', process.env.PROCURE_RELEASE_EVIDENCE === '1' ? 'evidence-phase7/governance' : 'evidence-phase52')
  mkdirSync(folder, { recursive: true })
  await page.evaluate(async () => { await document.fonts.ready; window.scrollTo(0, 0) })
  const file = name + '.png'
  await page.screenshot({ path: resolve(folder, file), fullPage: true, animations: 'disabled', scale: 'css' })
  const route = new URL(page.url())
  appendFileSync(resolve('..', '.runtime', process.env.PROCURE_RELEASE_EVIDENCE === '1' ? 'phase7-governance-visual.ndjson' : 'phase52-visual.ndjson'), JSON.stringify({
    file, role, route: route.pathname + route.search, viewport: page.viewportSize(),
  }) + '\n')
}

test('gobierno, evidencia y continuidad sin usar inferencia', async ({ page, browser, baseURL }) => {
  test.setTimeout(180000)
  const admin = await auth(baseURL!, 'admin')
  const payables = await auth(baseURL!, 'payables')
  const analyst = await newPage(browser, baseURL!, 'payables')
  const apPage = analyst.page
  try {
    if (runtimeEnabled) {
      await login(page, 'admin')
      await page.goto(home + '&panel=capabilities')
      await expect(page.getByRole('heading', { name: 'Registro de capacidades' })).toBeVisible()
      await expect(state(page, 'DETERMINISTIC_AVAILABLE')).toBeVisible()
      await expect(page.locator('.intel-tag[data-state=GENERATIVE_NO_GO]')).toHaveCount(7)
      await evidence(page, '01-registro-capacidades', 'Administración')
      await page.goto(home + '&panel=agents')
      await expect(page.locator('.intel-card')).toHaveCount(7)
      await expect(page.locator('.intel-card [data-state=GENERATIVE_NO_GO]')).toHaveCount(7)
      await evidence(page, '02-agentes-bloqueados', 'Administración')
      await page.goto(home + '&panel=benchmark')
      const compare = page.getByRole('region', { name: 'Comparación de modelos' })
      await expect(compare).toContainText('qwen2.5:1.5b')
      await expect(compare).toContainText('qwen3:0.6b')
      await expect(compare).toContainText('Reglas del fixture')
      await evidence(page, '03-comparacion-modelos', 'Administración')
      await page.getByText('Interpretación por agente', { exact: true }).click()
      await expect(page.getByRole('region', { name: 'Evaluación por agente' })).toContainText('reconciliation')
      await evidence(page, '04-benchmark', 'Administración')
      await page.goto(home + '&panel=runtime')
      await expect(state(page, 'MODEL_AVAILABLE')).toBeVisible({ timeout: 25000 })
      await evidence(page, '05-modelo-disponible', 'Administración')
      return
    }

    const dossier = await matchedInvoice(payables, baseURL!, 'PH52-CANON-30')
    await apPage.goto(home + '&panel=runtime')
    await expect(state(apPage, 'AI_RUNTIME_UNAVAILABLE')).toBeVisible()
    await evidence(apPage, '06-runtime-deshabilitado', 'Cuentas por pagar')
    await apPage.goto(href('invoices'))
    await expect(apPage.getByText('PH52-CANON-30', { exact: true })).toBeVisible()
    await evidence(apPage, '07-continuidad-empresarial', 'Cuentas por pagar')

    await post(admin, '/ai/knowledge', { revision: 0, code: 'PH52-LG', title: 'Limpieza de granuladores',
      scope: 'INTERNAL', valid_from: dateIn(0), passages: [{ heading: 'Limpieza',
        body: 'La limpieza de granuladores debe tener un certificado trazable.' }] }, 201)
    await apPage.goto(home + '&panel=knowledge')
    await apPage.getByLabel('Buscar políticas y procedimientos').fill('granuladores')
    await apPage.getByRole('button', { name: 'Buscar evidencia' }).click()
    await apPage.getByRole('button', { name: /Limpieza de granuladores.*Abrir cita/ }).click()
    await expect(apPage.getByRole('region', { name: 'Inspector de citas' })).toContainText('certificado trazable')
    await evidence(apPage, '08-cita-autorizada', 'Cuentas por pagar')

    const documentRun = await post<Detail>(payables, '/ai/runs', { agent: 'document', resource_id: dossier.document,
      question: 'reported_total' }, 202)
    await apPage.goto(href('ai-run', documentRun.id))
    await expect(state(apPage, 'RETRIEVAL_AVAILABLE')).toBeVisible()
    await expect(apPage.getByText('Resumen determinista', { exact: true })).toBeVisible()
    await apPage.getByRole('button', { name: /reported_total.*Abrir cita/ }).click()
    await expect(apPage.getByRole('region', { name: 'Inspector de citas' })).toContainText('3000')
    await evidence(apPage, '09-recuperacion-documental', 'Cuentas por pagar')

    const result = await post<Detail>(payables, '/ai/runs', { agent: 'reconciliation', resource_id: dossier.id }, 202)
    await apPage.goto(href('ai-run', result.id))
    await expect(state(apPage, 'RETRIEVAL_AVAILABLE')).toBeVisible()
    await expect(apPage.getByRole('region', { name: 'Conciliación oficial' })).toContainText('EXCEPTION_REQUIRED')
    await apPage.getByRole('button', { name: /Línea 1.*Abrir cita/ }).click()
    await expect(apPage.getByRole('region', { name: 'Inspector de citas' })).toContainText('faltan 2')
    await evidence(apPage, '10-conciliacion-determinista', 'Cuentas por pagar')
    const official = await get<Detail>(payables, '/ai/runs/' + result.id)
    expect(official.model).toBeNull()
    expect(official.proposal).toBeNull()
    await apPage.setViewportSize({ width: 390, height: 844 })
    expect(await apPage.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
    await evidence(apPage, '11-conciliacion-movil', 'Cuentas por pagar')
    await apPage.setViewportSize({ width: 1440, height: 1000 })

    const absent = await post<Detail>(payables, '/ai/runs', { agent: 'policy', question: 'Reparaciones orbitales' }, 202)
    await apPage.goto(href('ai-run', absent.id))
    await expect(state(apPage, 'POLICY_NOT_FOUND')).toBeVisible()
    await apPage.goto(home + '&panel=runs')
    await apPage.getByLabel('Estado de actividad').selectOption('ABSTAINED')
    await expect(apPage.locator('a.intel-row')).toHaveCount(1)
    await evidence(apPage, '12-abstenciones', 'Cuentas por pagar')

    await apPage.goto(href('ai-document', dossier.document))
    await expect(state(apPage, 'MATCH')).toBeVisible()
    await apPage.getByLabel('Motivo de revisión').fill('Se cotejaron las cantidades del documento sintético con el original.')
    await apPage.getByRole('button', { name: 'Confirmar extracción' }).click()
    await expect(state(apPage, 'CONFIRMED')).toBeVisible()
    await evidence(apPage, '13-revision-humana', 'Cuentas por pagar')
    await apPage.goto(home + '&panel=tools')
    await expect(apPage.getByText('get_reconciliation_result', { exact: true })).toBeVisible()
    await evidence(apPage, '14-registro-mcp', 'Cuentas por pagar')
  } finally {
    await admin.client.dispose()
    await payables.client.dispose()
    await analyst.context.close()
  }
})
