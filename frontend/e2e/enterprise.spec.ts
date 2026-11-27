import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { mkdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { EXAMPLE_ID } from '../src/navigation'

type Account = { email: string; password: string }

function credentials(label: string): Account {
  if (!process.env.PROCURE_TEST_DEMO) throw new Error('Falta la semilla de pruebas de Playwright.')
  return (JSON.parse(readFileSync(process.env.PROCURE_TEST_DEMO, 'utf8')) as Record<string, Account>)[label]
}

async function evidence(page: Page, name: string) {
  if (process.env.PROCURE_PHASE1_CAPTURE !== '1') return
  const directory = resolve('..', 'docs', 'testing', 'evidence-phase1')
  mkdirSync(directory, { recursive: true })
  await page.evaluate(async () => { await document.fonts.ready })
  await page.screenshot({ path: resolve(directory, name + '.png'), fullPage: true })
}

async function login(page: Page, role: string) {
  const account = credentials(role)
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  await page.getByLabel('Correo electrónico').focus()
  await page.keyboard.insertText(account.email)
  await page.keyboard.press('Tab')
  await expect(page.getByLabel('Contraseña')).toBeFocused()
  await page.keyboard.insertText(account.password)
  await page.getByRole('button', { name: 'Ingresar' }).click()
  await expect(page.getByRole('button', { name: 'Cerrar sesión' })).toBeVisible()
}

async function logout(page: Page) {
  await page.getByRole('button', { name: 'Cerrar sesión' }).click()
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
}

async function newRequest(page: Page, suffix = '') {
  await page.getByRole('link', { name: 'Solicitudes', exact: true }).click()
  await page.getByRole('link', { name: 'Nueva solicitud' }).click()
  await page.getByLabel('Justificación').fill('Renovación sintética de equipos de infraestructura' + suffix)
  await page.getByLabel('Descripción 1').fill('Computadoras portátiles')
  await page.getByLabel('Cantidad 1').fill('5')
  await page.getByLabel('Costo unitario 1').fill('900.00')
  await page.getByRole('button', { name: 'Agregar línea' }).click()
  await page.getByLabel('Descripción 2').fill('Monitores')
  await page.getByLabel('Cantidad 2').fill('5')
  await page.getByLabel('Costo unitario 2').fill('180.00')
  await page.getByRole('button', { name: 'Guardar borrador' }).click()
  await expect(page.getByRole('heading', { name: /^PR-\d+$/ })).toBeVisible()
  await expect(page.getByText('USD 5,400.00', { exact: true })).toBeVisible()
  return page.getByRole('heading', { name: /^PR-\d+$/ }).innerText()
}

test('recorre compras y presupuesto en el viewport asignado', async ({ page }, info) => {
  const mobile = info.project.name === 'mobile'
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  if (!mobile) await evidence(page, '01-login')
  await login(page, 'requester')
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Presupuesto vigente' })).toBeVisible()
  const number = await newRequest(page, mobile ? ' (móvil).' : '.')
  if (mobile) {
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await evidence(page, '09-movil')
    return
  }

  await evidence(page, '04-detalle')
  await page.getByRole('button', { name: 'Enviar a revisión' }).click()
  await expect(page.getByRole('status').getByText('Solicitud actualizada. Enviada.')).toBeVisible()
  await page.getByRole('link', { name: 'Solicitudes', exact: true }).click()
  await expect(page.getByRole('link', { name: number })).toBeVisible()
  await evidence(page, '03-solicitudes')
  await logout(page)

  await login(page, 'approver')
  await page.getByRole('link', { name: 'Aprobaciones' }).click()
  await expect(page.getByRole('link', { name: number })).toBeVisible()
  await evidence(page, '05-bandeja')
  await page.getByRole('link', { name: number }).click()
  await page.getByRole('button', { name: 'Iniciar revisión' }).click()
  await expect(page.getByRole('button', { name: 'Aprobar y reservar' })).toBeVisible()
  const approving = page.waitForResponse(response =>
    response.url().endsWith('/approve') && response.request().method() === 'POST')
  await page.getByRole('button', { name: 'Aprobar y reservar' }).click()
  const first = await approving
  expect(first.status()).toBe(200)
  await expect(page.getByText('Solicitud aprobada y reserva presupuestaria confirmada.')).toBeVisible()
  const requestHeaders = await first.request().allHeaders()
  const retry = await page.request.post(first.url(), {
    data: first.request().postDataJSON(),
    headers: { 'x-csrf-token': requestHeaders['x-csrf-token'],
      'x-organization-id': requestHeaders['x-organization-id'],
      'idempotency-key': requestHeaders['idempotency-key'] },
  })
  expect(retry.status()).toBe(200)
  expect(await retry.json()).toEqual(await first.json())

  await page.getByRole('link', { name: 'Presupuestos' }).click()
  await expect(page.getByText('USD 4,600.00', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Ver reservas' }).click()
  const reservation = page.getByRole('table').last().getByRole('row').filter({ hasText: 'USD 5,400.00' })
  await expect(reservation).toHaveCount(1)
  await evidence(page, '06-presupuesto')
  await logout(page)

  await login(page, 'auditor')
  await expect(page.getByRole('region', { name: 'Presupuesto vigente' }).getByText('USD 4,600.00')).toBeVisible()
  await evidence(page, '02-dashboard')
  await page.getByRole('link', { name: 'Auditoría' }).click()
  await expect(page.getByText('Solicitud aprobada', { exact: true })).toBeVisible()
  await expect(page.getByText('Jordan Vega', { exact: true }).first()).toBeVisible()
  await evidence(page, '07-auditoria')
  await logout(page)

  await login(page, 'admin')
  await page.getByLabel('Organización activa').selectOption({ label: 'Pacific Operations Group' })
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByText('USD 3,500.00', { exact: true }).first()).toBeVisible()
  await page.getByRole('link', { name: 'Solicitudes', exact: true }).click()
  await expect(page.getByText('No hay solicitudes para esta vista.')).toBeVisible()
  await expect(page.getByRole('link', { name: number })).toHaveCount(0)
})

test('edita un workflow autenticado y recupera su revisión', async ({ page }, info) => {
  await page.goto('/')
  await login(page, 'requester')
  await page.getByRole('link', { name: 'Biblioteca', exact: true }).click()
  await page.getByRole('link', { name: /IT Equipment Procurement Approval/ }).click()
  await expect(page.getByText('Design Mode — Execution Not Enabled')).toBeVisible()
  await expect(page.getByText('7 nodos · 7 conexiones')).toBeVisible()
  await page.getByLabel('Seleccionar nodo').selectOption({ label: '¿Requiere aprobación?' })
  await expect(page.getByLabel('Regla de decisión')).toBeVisible()
  if (info.project.name === 'desktop') await evidence(page, '08-studio')
  const text = 'Descripción verificada con PostgreSQL · ' + info.project.name
  await page.getByLabel('Descripción del nodo').fill(text)
  await page.getByRole('button', { name: 'Validar' }).click()
  await expect(page.getByText('Grafo válido', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByRole('status').getByText(/Revisión \d+ guardada/)).toBeVisible()
  await page.reload()
  await page.getByLabel('Seleccionar nodo').selectOption({ label: '¿Requiere aprobación?' })
  await expect(page.getByLabel('Descripción del nodo')).toHaveValue(text)
  await expect(page).toHaveURL(new RegExp(EXAMPLE_ID))
})

