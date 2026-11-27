import { expect, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { EXAMPLE_ID } from '../src/navigation'

const exampleName = 'IT Equipment Procurement Approval'

async function evidence(page: Page, name: string) {
  if (process.env.PROCURE_CAPTURE !== '1') return
  const folder = resolve('..', 'docs', 'testing', 'evidence')
  mkdirSync(folder, { recursive: true })
  await page.evaluate(() => document.fonts.ready.then(() => undefined))
  await page.screenshot({ path: resolve(folder, name + '.png'), fullPage: true })
}

function node(page: Page, name: string) {
  return page.getByTestId('graph-node').filter({ has: page.getByText(name, { exact: true }) })
}

async function selectNode(page: Page, name: string) {
  const select = page.getByLabel('Seleccionar nodo')
  await select.selectOption({ label: name })
}

async function connectWithInspector(page: Page, source: string, target: string) {
  await selectNode(page, source)
  await page.getByLabel('Nodo de destino').selectOption({ label: target })
  await page.getByRole('button', { name: 'Conectar', exact: true }).click()
}

async function handleCenter(locator: Locator) {
  await expect(locator).toBeVisible()
  const box = await locator.boundingBox()
  if (!box) throw new Error('El puerto no está visible')
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 }
}

test('navega al caso sintético, inspecciona el grafo y consulta el sistema', async ({ page }, info) => {
  const desktop = info.project.name === 'desktop'
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Vista general' })).toBeVisible()
  await expect(page.getByText('API operativa', { exact: true })).toBeVisible()
  if (desktop) await evidence(page, '01-vista-general')

  await page.getByRole('link', { name: 'Biblioteca', exact: true }).click()
  await expect(page.getByRole('link', { name: new RegExp(exampleName) })).toBeVisible()
  if (desktop) await evidence(page, '02-biblioteca')
  await page.getByRole('link', { name: new RegExp(exampleName) }).click()
  await expect(page.getByRole('heading', { name: exampleName })).toBeVisible()
  await expect(page.getByText('7 nodos · 7 conexiones', { exact: true })).toBeVisible()
  await expect(page.getByText('Grafo válido', { exact: true })).toBeVisible()
  await expect(page.locator('.react-flow__edge')).toHaveCount(7)
  if (desktop) {
    await node(page, '¿Requiere aprobación?').click()
    await expect(page.getByTestId('rf__minimap').locator('rect')).toHaveCount(7)
  } else {
    await selectNode(page, '¿Requiere aprobación?')
  }
  await expect(page.getByLabel('Regla de decisión')).toHaveValue('El importe supera el umbral de la política interna.')
  if (!desktop) {
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await page.getByRole('heading', { name: exampleName }).scrollIntoViewIfNeeded()
    await evidence(page, '06-studio-movil')
  } else {
    await evidence(page, '03-studio-inspector')
  }

  await page.getByRole('link', { name: 'Estado del sistema' }).click()
  await expect(page.getByRole('heading', { name: 'API operativa' })).toBeVisible()
  await expect(page.getByText('Esquema 1 disponible')).toBeVisible()
  await expect(page.getByRole('link', { name: 'OpenAPI' })).toHaveAttribute('href', '/api/v1/docs')
  if (desktop) await evidence(page, '07-estado-del-sistema')
})

test('crea, conecta, valida, guarda, recarga, detecta un error y lo corrige', async ({ page }, info) => {
  const browserErrors: string[] = []
  page.on('pageerror', (error) => browserErrors.push(error.message))
  const desktop = info.project.name === 'desktop'
  const name = 'Workflow QA ' + info.project.name
  const save = page.getByRole('button', { name: 'Guardar', exact: true })
  const validate = page.getByRole('button', { name: 'Validar', exact: true })
  await page.goto('/')
  await page.getByRole('link', { name: 'Nuevo workflow' }).click()
  await expect(page.getByRole('heading', { name: 'Nuevo workflow' })).toBeVisible()
  await page.getByLabel('Nombre del workflow').fill(name)
  await page.getByLabel('Estado al guardar').selectOption('ready')

  const initialEdge = page.locator('.react-flow__edge').first()
  await initialEdge.focus()
  await initialEdge.press('Enter')
  await page.getByRole('button', { name: 'Eliminar conexión' }).click()
  await expect(page.getByText('2 nodos · 0 conexiones')).toBeVisible()

  await page.getByRole('button', { name: 'Agregar Tarea' }).click()
  await page.getByLabel('Nombre del nodo').fill('Comparar cotizaciones')
  await page.getByLabel('Instrucción').fill('Comprobar dos cotizaciones sintéticas.')
  if (desktop) {
    const task = node(page, 'Comparar cotizaciones')
    const taskBox = await task.boundingBox()
    if (!taskBox) throw new Error('La tarea no está visible')
    const point = { x: taskBox.x + 39, y: taskBox.y + 25 }
    await page.mouse.move(point.x, point.y)
    await page.mouse.down()
    await page.mouse.move(point.x - 135, point.y + 24, { steps: 12 })
    await page.mouse.up()
    await expect.poll(async () => (await task.boundingBox())?.x ?? -1).toBeLessThan(taskBox.x - 100)

    const out = await handleCenter(node(page, 'Inicio').locator('.react-flow__handle.source'))
    const input = await handleCenter(task.locator('.react-flow__handle.target'))
    await page.mouse.move(out.x, out.y)
    await page.mouse.down()
    await page.mouse.move(input.x, input.y, { steps: 16 })
    await page.mouse.up()
    await expect(page.getByText('3 nodos · 1 conexión')).toBeVisible()
  } else {
    await connectWithInspector(page, 'Inicio', 'Comparar cotizaciones')
  }
  await connectWithInspector(page, 'Comparar cotizaciones', 'Fin')
  await validate.click()
  await expect(page.getByText('Grafo válido', { exact: true })).toBeVisible()
  await save.click()
  await expect(page.getByText('Revisión 1 guardada.')).toBeVisible()
  await expect(page).toHaveURL(/id=[a-f0-9-]+/)
  if (desktop) await evidence(page, '04-workflow-guardado')

  await page.reload()
  await expect(page.getByRole('heading', { name })).toBeVisible()
  await expect(node(page, 'Comparar cotizaciones')).toBeVisible()
  await selectNode(page, 'Comparar cotizaciones')
  await expect(page.getByLabel('Instrucción')).toHaveValue('Comprobar dos cotizaciones sintéticas.')
  await selectNode(page, 'Fin')
  await page.getByRole('button', { name: 'Eliminar nodo' }).click()
  await validate.click()
  const errors = page.getByRole('region', { name: 'Errores del grafo' })
  await expect(errors.getByText('Agregá al menos un nodo de fin.')).toBeVisible()
  await save.click()
  await expect(page.getByRole('alert').getByText('Corregí el grafo para marcarlo como listo.')).toBeVisible()
  if (desktop) await evidence(page, '05-error-de-validacion')

  await page.getByRole('button', { name: 'Agregar Fin' }).click()
  await connectWithInspector(page, 'Comparar cotizaciones', 'Fin')
  await validate.click()
  await expect(page.getByText('Grafo válido', { exact: true })).toBeVisible()
  await save.click()
  await expect(page.getByText('Revisión 2 guardada.')).toBeVisible()
  await page.getByRole('link', { name: 'Biblioteca', exact: true }).last().click()
  await page.getByRole('link', { name: new RegExp(name) }).click()
  await expect(page.getByRole('heading', { name })).toBeVisible()
  await expect(page.getByText('Revisión 2', { exact: true })).toBeVisible()
  expect(browserErrors).toEqual([])
})

test('edita, guarda y recupera el ejemplo desde la biblioteca', async ({ page, request }, info) => {
  const sample = await (await request.get('/api/v1/workflows/' + EXAMPLE_ID)).json()
  const description = 'Revisión sintética verificada en ' + info.project.name + '.'
  await page.goto('/?view=studio&id=' + EXAMPLE_ID)
  await selectNode(page, '¿Requiere aprobación?')
  await page.getByLabel('Descripción del nodo').fill(description)
  await page.getByRole('button', { name: 'Validar' }).click()
  await expect(page.getByText('Grafo válido', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Guardar', exact: true }).click()
  await expect(page.getByText('Revisión ' + (Number(sample.version) + 1) + ' guardada.')).toBeVisible()
  await page.getByRole('link', { name: 'Biblioteca', exact: true }).last().click()
  await page.getByRole('link', { name: new RegExp(exampleName + '.*Ejemplo sintético') }).click()
  await selectNode(page, '¿Requiere aprobación?')
  await expect(page.getByLabel('Descripción del nodo')).toHaveValue(description)
})

test('conserva los cambios locales cuando otra edición guarda primero', async ({ page, request }) => {
  const url = '/api/v1/workflows'
  const seed = await (await request.get(url + '/' + EXAMPLE_ID)).json()
  const { graph, name, description, status } = seed
  const created = await request.post(url, { data: { graph, name, description, status } })
  expect(created.status()).toBe(201)
  const { id } = await created.json()
  await page.goto('/?view=studio&id=' + id)
  await page.getByLabel('Nombre del workflow').fill('Edición local')
  const external = await request.put(url + '/' + id, { data: {
    graph, name: 'Edición guardada', description, status, version: 1,
  } })
  expect(external.status()).toBe(200)
  await page.getByRole('button', { name: 'Guardar', exact: true }).click()
  await expect(page.getByRole('alert').getByText(/Existe una revisión más reciente/)).toBeVisible()
  await expect(page.getByLabel('Nombre del workflow')).toHaveValue('Edición local')
  const current = await (await request.get(url + '/' + id)).json()
  expect(current.name).toBe('Edición guardada')
  expect(current.version).toBe(2)
})

test('ofrece reintentar al perder la conexión con la biblioteca', async ({ page }) => {
  await page.route('**/api/v1/workflows?offset=0', (route) => route.abort())
  await page.goto('/?view=library')
  await expect(page.getByRole('alert').getByText('No se pudo conectar con la API local.')).toBeVisible()
  await page.unroute('**/api/v1/workflows?offset=0')
  await page.getByRole('button', { name: 'Reintentar' }).click()
  await expect(page.getByRole('heading', { name: 'Workflows guardados' })).toBeVisible()
})

