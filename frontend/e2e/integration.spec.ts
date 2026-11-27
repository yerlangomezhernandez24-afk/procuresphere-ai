import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import { execFile } from 'node:child_process'
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { promisify } from 'node:util'
import { api, auth, get, login, newPage, post, seedOrder } from './payablesSupport'
import type { ListResponse, Row } from '../src/integration/api'

const release = process.env.PROCURE_RELEASE_EVIDENCE === '1'
const evidence = resolve('..','docs','testing',release ? 'evidence-phase7/integration' : 'evidence-phase61')
const manifest = resolve(evidence,'capture-manifest.ndjson')

const accessibilityEngine = process.env.PROCURE_AXE_SCRIPT
if (accessibilityEngine) {
  test('auditoría de reglas de accesibilidad @accessibility', async ({ page }) => {
    await login(page, 'admin')
    const surfaces = [
      ['dashboard', '/', /Panel|Dashboard|Centro de control/i],
      ['integration', '/?view=integration', 'Operación de integraciones'],
      ['connectors', '/?view=integration', 'Catálogo de conectores'],
      ['analytics', '/?view=analytics', /Analítica|Inteligencia de compras/i],
      ['governance', '/?view=intelligence&panel=agents', /Agentes/i],
    ] as const
    const results = []
    for (const [surface, route, heading] of surfaces) {
      await page.goto(route)
      if (surface === 'connectors') {
        await page.getByRole('button', { name: 'Conectores', exact: true }).click()
      }
      await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible()
      await page.addScriptTag({ path: accessibilityEngine })
      const report = await page.evaluate(async () => {
        const axe = Reflect.get(window, 'axe')
        const result = await axe.run({ runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] } })
        return {
          version: result.testEngine.version,
          passed: result.passes.length,
          incomplete: result.incomplete.map(({ id }: { id: string }) => id),
          violations: result.violations.map(({ id, impact, nodes }: { id: string; impact: string; nodes: { target: string[] }[] }) =>
            ({ id, impact, targets: nodes.map(node => node.target) })),
        }
      })
      results.push({ surface, ...report })
    }
    const minimumViewport = { width: 720, height: 450 }
    await page.setViewportSize(minimumViewport)
    await page.goto('/?view=integration')
    await expect(page.getByRole('heading', { name: 'Operación de integraciones' })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(minimumViewport.width + 1)
    console.log('RELEASE_ACCESSIBILITY ' + JSON.stringify({ surfaces: results, minimumViewport }))
  })
}
async function capture(page:Page,name:string,role:string,focus?:string){
  if(process.env.PROCURE_PHASE61_CAPTURE!=='1')return
  await page.evaluate(async()=>{await document.fonts.ready;window.scrollTo(0,0)})
  if(focus)await page.getByRole('heading',{name:focus,exact:true}).first().evaluate(node=>node.scrollIntoView({block:'start'}))
  const file=name+'.png', path=resolve(evidence,file)
  await page.screenshot({path,animations:'disabled',scale:'css'})
  appendFileSync(manifest,JSON.stringify({file,role,route:new URL(page.url()).search,viewport:page.viewportSize(),
    sha256:createHash('sha256').update(readFileSync(path)).digest('hex')})+'\n')
}
const runScript = promisify(execFile)
async function ownedSandbox(operation: 'Start' | 'Stop', service: 'ERP' | 'Worker' = 'ERP', loseAcknowledgement = false) {
  const session = process.env.PROCURE_PHASE61_SESSION!
  expect(session).toMatch(/^[a-f0-9]{12}$/)
  const args = ['-NoProfile', '-File', resolve('..', 'scripts', operation + '-IntegrationSandbox.ps1'),
    '-Session', session, '-Service', service]
  if (operation === 'Start') args.push('-ErpPort', process.env.PROCURE_ERP_TEST_PORT!, '-ApiPort', process.env.PROCURE_TEST_API_PORT!)
  if (loseAcknowledgement) args.push('-FixtureLoseAcknowledgement')
  await runScript('pwsh.exe', args, { windowsHide: true, timeout: 45000 })
}

async function erpHealthy() {
  try {
    const reply = await fetch('http://127.0.0.1:' + process.env.PROCURE_ERP_TEST_PORT + '/health', { signal: AbortSignal.timeout(1000) })
    return reply.ok
  } catch {
    return false
  }
}
test('gobierno de conectores, entrega HTTP, Inbox, recuperación y trazas',async({page,browser,baseURL})=>{
  test.setTimeout(360000)
  page.setDefaultTimeout(9000)
  if(process.env.PROCURE_PHASE61_CAPTURE==='1'){
    mkdirSync(evidence,{recursive:true})
    writeFileSync(manifest,'')
  }
  if(release) await page.setViewportSize({width:1440,height:900})
  const base=baseURL!, admin=await auth(base,'admin')
  try{
    await login(page,'admin')
    await page.getByRole('link',{name:'Integration Hub'}).click()
    const panel=async(tab:string, heading:string)=>{
      await page.getByRole('navigation',{name:'Integration Hub'}).getByRole('button',{name:tab,exact:true}).click()
      await expect(page.getByRole('heading',{name:heading,exact:true})).toBeVisible()
    }
    if(release) {
      await page.getByRole('navigation',{name:'Integration Hub'}).getByRole('button',{name:'Resumen',exact:true}).focus()
      await page.keyboard.press('Tab')
      const keyboardTarget=page.getByRole('navigation',{name:'Integration Hub'}).getByRole('button',{name:'Conectores',exact:true})
      await expect(keyboardTarget).toBeFocused()
      expect(await keyboardTarget.evaluate(node=>getComputedStyle(node).outlineStyle)).not.toBe('none')
      await page.keyboard.press('Enter')
    }
    await panel('Conectores','Catálogo de conectores')
    await page.getByText('Registrar conector ERP sandbox',{exact:true}).click()
    await page.locator('input[name=name]').fill('ERP local de Chrome')
    await page.locator('input[name=max]').fill('8')
    await page.getByRole('button',{name:'Registrar conector',exact:true}).click()
    await expect(page.getByRole('heading',{name:'ERP local de Chrome',exact:true})).toBeVisible()
    await page.getByRole('button',{name:'Probar conexión',exact:true}).click()
    await expect(page.getByText(/Comprobación OK/)).toBeVisible()
    await page.getByRole('button',{name:'Activar conector',exact:true}).click()
    await expect(page.getByRole('button',{name:'Pausar',exact:true})).toBeVisible()
    await capture(page,'02-conector','Administración','Catálogo de conectores')
    await capture(page,'02a-detalle-conector','Administración','ERP local de Chrome')
    await panel('Contratos y mapeo','Estudio de mapeo')
    await page.getByText(/erp.order · v1/).click()
    await capture(page,'03-contratos','Administración','Registro de contratos')
    await page.getByRole('button',{name:'Validar transformación'}).click()
    await expect(page.getByRole('heading',{name:'Transformación validada',exact:true})).toBeVisible()
    await capture(page,'04-mapeo','Administración','Estudio de mapeo')
    await capture(page,'04a-transformacion','Administración','Transformación validada')

    await ownedSandbox('Stop')
    await panel('Conectores','Catálogo de conectores')
    await page.getByRole('region',{name:'Conectores del tenant'}).getByRole('button',{name:'ERP local de Chrome'}).click()
    await page.getByRole('button',{name:'Probar conexión',exact:true}).click()
    await expect(page.getByText(/Comprobación UNAVAILABLE/)).toBeVisible()
    await capture(page,'05-conector-indisponible','Administración','ERP local de Chrome')
    const order=await seedOrder(base,'30','')
    const route='/integration/outbox?resource='+order.id
    const out=async()=>(await get<ListResponse>(admin,route)).items[0]
    await expect.poll(async()=>String((await out())?.state),{timeout:20000}).toBe('RETRY')
    await panel('Outbox','Mensajes salientes')
    await page.getByRole('button',{name:/Abrir entrega/}).first().click()
    await expect(page.getByRole('region',{name:'Historial de intentos'})).toContainText(/TRANSPORT_UNAVAILABLE|TIMEOUT/)
    await capture(page,'06-reintento','Administración','Detalle de entrega')
    await ownedSandbox('Stop', 'Worker')
    await ownedSandbox('Start', 'ERP', true)
    await expect.poll(erpHealthy).toBe(true)
    await ownedSandbox('Start', 'Worker')
    await expect.poll(erpHealthy, { timeout: 35000 }).toBe(false)
    await ownedSandbox('Stop')
    await ownedSandbox('Start')
    await expect.poll(async()=>String((await out())?.state),{timeout:60000}).toBe('DELIVERED')
    const delivered=await out()
    const connectorPath='/integration/connectors/'+String(delivered.connector_id)
    const activeConnector=await get<Row>(admin,connectorPath)
    const checked=await post<Row>(admin,connectorPath+'/command',{revision:activeConnector.revision,action:'test'})
    expect(checked.sandbox).toMatchObject({orders:1,deliveries:1})
    await page.getByRole('button',{name:'Actualizar mensajes'}).click()
    await expect(page.getByRole('region',{name:'Entregas del tenant'})).toContainText('Entregado')
    await capture(page,'07-outbox-entregado','Administración','Mensajes salientes')
    await capture(page,'07a-recuperacion','Administración','Detalle de entrega')
    const download=page.waitForEvent('download')
    await page.getByRole('button',{name:'Descargar evidencia JSON'}).click()
    expect((await download).suggestedFilename()).toMatch(/\.json$/)
    await panel('ERP sandbox','ERP sandbox')
    await page.locator('.ih-panel select').first().selectOption(String(delivered.connector_id))
    await page.locator('select[name=delivery]').selectOption(String(delivered.id))
    await page.locator('input[name=reference]').fill('ERP-CH-28')
    await page.locator('input[name=quantity]').fill('28')
    await page.getByRole('button',{name:'Enviar recepción de ensayo'}).click()
    await expect(page.getByText(/Transporte aceptado/)).toBeVisible()
    await capture(page,'08-erp-recepcion','Administración','ERP sandbox')
    await panel('Inbox','Recepciones entrantes')
    await page.getByRole('button',{name:/Abrir recepción/}).first().click()
    await expect(page.getByRole('heading',{name:'Detalle de recepción'})).toBeVisible()
    await capture(page,'09-inbox','Administración','Recepciones entrantes')
    await capture(page,'09a-propuesta','Administración','Detalle de recepción')

    const receiver=await newPage(browser,base,'receiving')
    try{
      await receiver.page.goto('/?view=integration')
      await receiver.page.getByRole('button',{name:/Abrir recepción/}).first().click()
      await receiver.page.locator('input[name=reason]').fill('Recepción de 28 unidades cotejada con el ERP.')
      await receiver.page.getByRole('button',{name:'Confirmar decisión'}).click()
      await expect(receiver.page.getByRole('region',{name:'Mensajes entrantes'})).toContainText('Aplicado')
      await receiver.page.setViewportSize({width:820,height:1100})
      await capture(receiver.page,'10-tablet-revision','Recepción','Detalle de recepción')
      await receiver.page.setViewportSize({width:390,height:844})
      const width=await receiver.page.evaluate(()=>[document.documentElement.scrollWidth,innerWidth])
      expect(width[0]).toBeLessThanOrEqual(width[1]+1)
      await capture(receiver.page,'11-movil-inbox','Recepción','Recepciones entrantes')
    }finally{await receiver.context.close()}

    await page.getByRole('button',{name:'Abrir traza'}).click()
    await expect(page.getByRole('region',{name:'Eventos de negocio'})).toContainText('procurement.receipt.recorded')
    await capture(page,'12-traza','Administración','Explorador de trazas')
    await panel('ERP sandbox','ERP sandbox')
    await page.locator('.ih-panel select').first().selectOption(String(delivered.connector_id))
    await page.locator('select[name=delivery]').selectOption(String(delivered.id))
    await page.locator('input[name=reference]').fill('ERP-CH-RECHAZADO')
    await page.locator('input[name=quantity]').fill('3')
    await page.getByRole('button',{name:'Enviar recepción de ensayo'}).click()
    await expect(page.getByText('El sandbox o el Hub rechazaron el intercambio.',{exact:true})).toBeVisible()
    await capture(page,'12a-recepcion-rechazada','Administración','ERP sandbox')
    const primary='/integration/connectors/'+String(delivered.connector_id)
    const current=await get<Row>(admin,primary)
    await post<Row>(admin,primary+'/command',{revision:current.revision,action:'pause'})
    const single=await post<Row>(admin,'/integration/connectors',{name:'ERP · un intento',max_attempts:1},201)
    const command='/integration/connectors/'+String(single.id)+'/command'
    const probe=await post<Row>(admin,command,{revision:single.revision,action:'test'})
    await post<Row>(admin,command,{revision:probe.revision,action:'activate'})
    await ownedSandbox('Stop')
    const delayed=await seedOrder(base,'2','')
    const dead=async()=>(await get<ListResponse>(admin,'/integration/outbox?resource='+delayed.id+'&connector='+String(single.id))).items[0]
    await expect.poll(async()=>String((await dead())?.state),{timeout:18000}).toBe('DEAD')
    await ownedSandbox('Start')
    await panel('DLQ','Cola de revisión DLQ')
    await expect(page.getByRole('region',{name:'Mensajes en DLQ'})).toContainText('Revisión DLQ')
    await page.getByRole('button',{name:/Abrir entrega/}).first().click()
    await expect(page.getByRole('region',{name:'Historial de intentos'})).toContainText(/TRANSPORT_UNAVAILABLE|TIMEOUT/)
    await capture(page,'13-dlq','Administración','Cola de revisión DLQ')
    if (release) await expect(page.getByRole('region',{name:'Reemisión controlada'})).toContainText('La reemisión requiere evidencia')
    await capture(page,'13a-detalle-dlq','Administración','Detalle de entrega')
    await panel('Retención','Retención · vista previa')
    await expect(page.getByRole('region',{name:'Impacto por colección'})).toContainText('snapshots')
    await capture(page,'14-retencion','Administración','Retención · vista previa')
    await panel('Resumen','Operación de integraciones')
    await expect(page.getByRole('region',{name:'Últimas entregas'})).toContainText('Entregado')
    if(release) {
      await page.setViewportSize({width:1920,height:1080})
      await capture(page,'01a-resumen-amplio','Administración')
      await page.setViewportSize({width:1440,height:900})
    }
    await capture(page,'01-resumen','Administración')
    const invalid=await admin.client.post(api+'/integration/webhooks/receipts',{data:{},headers:{'Content-Type':'application/json'}})
    expect(invalid.status()).toBe(401)
    await page.goto('/?view=intelligence&panel=agents')
    await expect(page.locator('.intel-tag[data-state=GENERATIVE_NO_GO]')).toHaveCount(7)
    await capture(page,'15-agentes-bloqueados','Administración')
    const metrics=await get<Row>(admin,'/integration/metrics')
    expect((metrics.success as Row).numerator).toBe(1)
    if (release) {
      await page.goto('/?view=status')
      await expect(page.getByRole('heading',{name:'Estado del sistema'})).toBeVisible()
      await capture(page,'16-configuracion-local','Administración')
    }
  }finally{await admin.client.dispose()}
})
