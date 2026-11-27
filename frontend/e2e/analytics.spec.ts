import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { api, auth, dateIn, get, login, matchedInvoice, newPage, post, seedOrder } from './payablesSupport'
import type { Detail, Entry, Export, Page as ApiPage, Result } from '../src/analytics/api'

const metricsFile = resolve('..','.runtime','phase6-browser-metrics.ndjson')
async function capture(page: Page, name: string, role: string, focus?: string) {
  if (process.env.PROCURE_PHASE5_CAPTURE !== '1') return
  const dir = resolve('..','docs','testing',process.env.PROCURE_RELEASE_EVIDENCE === '1' ? 'evidence-phase7/analytics' : 'evidence-phase6')
  mkdirSync(dir,{ recursive:true })
  await page.evaluate(async () => { await document.fonts.ready; window.scrollTo(0,0) })
  if (focus) await page.getByText(focus,{ exact:true }).first().evaluate(node => node.scrollIntoView({ block:'start' }))
  const artifact = name + '.png'
  const path = resolve(dir,artifact)
  await page.screenshot({ path, animations:'disabled', scale:'css' })
  appendFileSync(resolve(dir,'capture-manifest.ndjson'),JSON.stringify({ file: artifact, role,
    route: new URL(page.url()).search, viewport: page.viewportSize(),
    sha256: createHash('sha256').update(readFileSync(path)).digest('hex') })+'\n')
}

test('analítica, autorización, escenarios y descargas en Chrome', async ({ page, browser, baseURL }) => {
  test.setTimeout(240000)
  if (process.env.PROCURE_PHASE5_CAPTURE === '1') {
    const dir = resolve('..','docs','testing',process.env.PROCURE_RELEASE_EVIDENCE === '1' ? 'evidence-phase7/analytics' : 'evidence-phase6')
    mkdirSync(dir,{recursive:true})
    writeFileSync(resolve(dir,'capture-manifest.ndjson'),'')
  }
  const base = baseURL!
  const admin = await auth(base,'admin')
  const payables = await auth(base,'payables')
  try {
    const dossier = await matchedInvoice(payables,base,'PH6-MED-30')
    const orders = []
    for (const [quantity, receipt] of [['8','8'],['10','8'],['12','12'],['15','4'],['16','16']]) {
      orders.push(await seedOrder(base,quantity,receipt))
    }
    const before = performance.now()
    const snap = await post<Detail>(admin,'/analytics/snapshots',{ start:dateIn(-10), end:dateIn(0), currency:'USD' },201)
    const capturedMs = Math.round(performance.now()-before)
    expect(snap.counts.orders).toBe(6)
    expect(snap.counts.events).toBeGreaterThan(100)
    const root = '/analytics/snapshots/' + snap.id
    const graphStart = performance.now()
    const graph = await get<Result>(admin,root+'/process')
    const graphMs = Math.round(performance.now()-graphStart)
    expect(graph.result.cases).toBe(6)
    expect((graph.result.variants as unknown[]).length).toBeGreaterThan(1)
    const reportStart = performance.now()
    const output = await post<Export>(admin,'/analytics/reports',{ snapshot_id:snap.id, kind:'process',format:'json' },201)
    appendFileSync(metricsFile,JSON.stringify({counts:snap.counts, capture_ms:capturedMs, graph_ms:graphMs,
      report_ms:Math.round(performance.now()-reportStart), report_bytes:output.size})+'\n')

    await login(page,'admin')
    await page.getByRole('link',{ name:'Analítica empresarial' }).click()
    await expect(page.getByRole('heading',{ name:'Analítica de compras' })).toBeVisible()
    await expect(page.getByRole('region',{ name:'Registros de respaldo' })).toBeVisible()
    await capture(page,'01-resumen','Administración')
    const panel = async (tab: string, heading: string) => {
      await page.getByRole('button',{ name:tab, exact:true }).click()
      await expect(page.getByRole('heading',{ name:heading, exact:true })).toBeVisible()
    }
    await panel('Gasto y presupuesto','Gasto y presupuesto')
    await expect(page.getByRole('region',{ name:'Inteligencia presupuestaria' })).toContainText('USD')
    await page.getByRole('heading',{ name:'Inteligencia presupuestaria' }).scrollIntoViewIfNeeded()
    await capture(page,'02-gasto-presupuesto','Administración','Gasto y presupuesto')
    await capture(page,'02a-presupuesto','Administración','Inteligencia presupuestaria')
    await panel('Proveedores','Desempeño de proveedores')
    await expect(page.getByRole('region',{ name:'Ficha por categoría' })).toContainText('Atlas')
    await capture(page,'03-proveedores','Administración','Desempeño de proveedores')
    await panel('Procesos y casos','Procesos observados')
    await expect(page.getByRole('region',{ name:'Grafo de transiciones observadas' })).toBeVisible()
    await expect(page.getByRole('region',{ name:'Transiciones observadas', exact:true })).toContainText('order.issue')
    await page.locator('.pa-graph .react-flow__node').first().waitFor()
    await capture(page,'04-grafo-frecuencia','Administración','Procesos observados')
    await page.getByLabel('Modo de aristas').selectOption('duration')
    await expect(page.getByRole('region',{ name:'Intervalos entre actividades' })).toContainText('receip')
    const caseButton = page.getByRole('region',{ name:'Casos observados y censurados' }).getByRole('button').first()
    await caseButton.click()
    await expect(page.getByRole('region',{ name:'Eventos del caso' })).toContainText('requisition')
    await capture(page,'05-casos-intervalos','Administración','Intervalos entre actividades')
    await capture(page,'05a-variantes-casos','Administración','Variantes')
    await page.getByText('Bitácora canónica completa',{exact:true}).click()
    await expect(page.getByRole('region',{name:'Registro de eventos'})).toContainText('requisition')
    await capture(page,'05b-eventos','Administración','Historial del caso')
    await panel('Conformidad y SLA','Niveles de servicio')
    await expect(page.getByRole('region',{ name:'Relojes de SLA' })).toContainText('Aprobación')
    await expect(page.getByRole('region',{ name:'Evaluación de cobertura y secuencia' })).toBeVisible()
    await capture(page,'06-sla-conformidad','Administración','Niveles de servicio')
    await capture(page,'06a-conformidad','Administración','Conformidad por reglas')
    await panel('Calidad y linaje','Calidad de datos')
    await expect(page.getByRole('region',{ name:'Fuentes y cobertura' })).toContainText('purchase_orders')
    await page.getByLabel('Tipo').selectOption('invoice')
    await page.getByLabel('Identificador (UUID)').fill(dossier.id)
    await page.getByRole('button',{ name:'Consultar linaje' }).click()
    await expect(page.getByRole('region',{ name:'Eventos vinculados' })).toContainText('ap.invoice')
    await capture(page,'07-calidad-linaje','Administración','Calidad de datos')
    await capture(page,'07a-linaje','Administración','Linaje por expediente')
    const eventPage = await get<ApiPage<Entry>>(admin,root+'/events?limit=10')
    expect(eventPage.items).toHaveLength(10)
    expect(eventPage.next_offset).toBe(10)

    await panel('Simulación','Comparador de escenarios')
    page.setDefaultTimeout(8000)
    const simulation = page.getByRole('form',{ name:'Parámetros de simulación' })
    await simulation.locator('[name=name]').fill('Precio +15 %')
    await simulation.locator('[name=scenario_currency]').selectOption('USD')
    await simulation.locator('[name=hypothetical_cost]').fill('8000')
    await simulation.locator('[name=price_percent]').fill('15')
    await simulation.locator('[name=received_percent]').fill('60')
    await page.getByRole('button',{ name:'Calcular escenario' }).click()
    await expect(page.getByRole('region',{ name:'Base y alternativa' })).toContainText(/9[\s.\u00a0\u202f]?200/)
    await expect(page.getByRole('region',{ name:'Recomendaciones y respaldo' })).toContainText('concentración')
    await capture(page,'08-simulacion-recomendaciones','Administración','Comparador de escenarios')
    await capture(page,'08a-comparacion','Administración','Base y alternativa')

    await panel('Informes','Informes y exportaciones')
    await page.locator('select[name=kind]').selectOption('scenario')
    await page.locator('select[name=scenario_id]').selectOption({ label:'Precio +15 %' })
    await page.getByRole('button',{ name:'Generar archivo' }).click()
    await expect(page.getByRole('status')).toContainText('CSV')
    const downloaded = page.waitForEvent('download')
    await page.getByRole('button',{ name:'Descargar CSV' }).click()
    expect((await downloaded).suggestedFilename()).toMatch(/\.csv$/)
    await capture(page,'09-informes','Administración','Informes y exportaciones')
    await panel('Indicadores','Diccionario de indicadores')
    await page.locator('summary').filter({ hasText:/^Disponibilidad/ }).click()
    await expect(page.getByText('SUM(allocated − reserved)',{exact:true})).toBeVisible()
    await capture(page,'10-diccionario','Administración','Diccionario de indicadores')

    const audit = await newPage(browser,base,'auditor')
    try {
      await audit.page.setViewportSize({ width:820,height:1100 })
      await audit.page.goto('/?view=analytics&panel=overview&snapshot='+snap.id)
      await expect(audit.page.getByRole('region',{ name:'Registros de respaldo' })).toBeVisible()
      await expect(audit.page.getByRole('button',{ name:'Generar snapshot' })).toHaveCount(0)
      await capture(audit.page,'11-tablet-auditoria','Auditoría')
      await audit.page.setViewportSize({ width:390,height:844 })
      await audit.page.goto('/?view=analytics&panel=process&snapshot='+snap.id)
      await expect(audit.page.getByRole('region',{ name:'Grafo de transiciones observadas' })).toBeVisible()
      const mobileWidth = await audit.page.evaluate(()=>({ document:document.documentElement.scrollWidth, viewport:innerWidth }))
      expect(mobileWidth.document,JSON.stringify(mobileWidth)).toBeLessThanOrEqual(mobileWidth.viewport+1)
      await capture(audit.page,'12-movil-procesos','Auditoría','Procesos observados')
    } finally { await audit.context.close() }
    const prohibited = await payables.client.get(api+root+'/overview',{headers:payables.headers})
    expect(prohibited.status()).toBe(403)
    expect(orders).toHaveLength(5)
    await page.goto('/?view=intelligence&panel=agents')
    await expect(page.locator('.intel-tag[data-state=GENERATIVE_NO_GO]')).toHaveCount(7)
    await capture(page,'13-agentes-bloqueados','Administración','Catálogo de agentes')
  } finally { await Promise.all([admin.client.dispose(),payables.client.dispose()]) }
})
