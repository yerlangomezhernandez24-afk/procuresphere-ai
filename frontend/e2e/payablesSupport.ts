import { expect, request } from '@playwright/test'
import type { APIRequestContext, Browser, Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'

export const api = '/api/v1'
export type Auth = { headers: Record<string, string>; client: APIRequestContext }
export type State = { id: string; version: number; state: string }
export const dateIn = (n: number) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10)

export function account(role: string): { email: string; password: string } {
  return JSON.parse(readFileSync(process.env.PROCURE_TEST_DEMO!, 'utf8'))[role]
}

export async function auth(baseURL: string, role: string): Promise<Auth> {
  const client = await request.newContext({ baseURL })
  const check = await client.post(api + '/auth/login', { headers: { 'X-Procure-Login': '1' }, data: account(role) })
  expect(check.status()).toBe(200)
  const identity = await check.json()
  return { client, headers: { 'X-CSRF-Token': identity.csrf_token, 'X-Organization-ID': identity.active_organization } }
}

export async function post<T = State>(actor: Auth, path: string, data: object, wanted = 200): Promise<T> {
  const response = await actor.client.post(api + path, { data, headers: { ...actor.headers, 'Idempotency-Key': randomUUID() } })
  expect(response.status(), path + ' → ' + await response.text()).toBe(wanted)
  return response.json()
}

export async function get<T>(actor: Auth, path: string): Promise<T> {
  const response = await actor.client.get(api + path, { headers: actor.headers })
  expect(response.ok(), path + ' → ' + await response.text()).toBeTruthy()
  return response.json()
}

export async function seedOrder(baseURL: string, quantity: string, first: string) {
  const actors: Auth[] = []
  for (const role of ['requester', 'approver', 'procurement', 'vendor_atlas', 'reviewer', 'receiving']) actors.push(await auth(baseURL, role))
  const [requester, approver, buyer, vendor, reviewer, receiver] = actors
  try {
    const [dept] = await get<{ id: string }[]>(requester, '/departments')
    const [center] = await get<{ id: string }[]>(requester, '/cost-centers')
    const atlas = await get<{ items: { id: string }[] }>(buyer, '/suppliers?q=ATLAS-01')
    const req = await post(requester, '/requisitions', { department_id: dept.id, cost_center_id: center.id,
      justification: 'Demostración de conciliación de suministros', needed_on: dateIn(5), priority: 'NORMAL', currency: 'USD',
      lines: [{ description: 'Equipos verificados', quantity, unit_cost: '120.00' }] }, 201)
    const submitted = await post(requester, '/requisitions/' + req.id + '/submit', { version: req.version })
    const review = await post(approver, '/requisitions/' + req.id + '/review', { version: submitted.version })
    await post(approver, '/requisitions/' + req.id + '/approve', { version: review.version })
    const draft = (await post<{ rfq: State }>(buyer, '/rfqs', { req_id: req.id, suppliers: [atlas.items[0].id],
      description: 'Compra para conciliación sintética', category: 'Equipos',
      deadline: new Date(Date.now() + 4 * 86400000).toISOString(), weights: { price: 70, delivery: 30, quality: 0 } }, 201)).rfq
    const rfqPath = '/rfqs/' + draft.id
    const published = await post(buyer, rfqPath + '/lifecycle/publish', { version: draft.version })
    const quote = await post(vendor, '/supplier-portal' + rfqPath + '/quotations', {
      lines: [{ position: 1, unit_cost: '100.00' }], lead_days: 4, valid_until: dateIn(45), terms: '30 días',
    }, 201)
    await post(vendor, '/supplier-portal/quotations/' + quote.id + '/submit', { version: quote.version })
    const closed = await post(buyer, rfqPath + '/lifecycle/close', { version: published.version })
    const evaluation = await post(buyer, rfqPath + '/lifecycle/evaluate', { version: closed.version })
    const proposed = await post(buyer, rfqPath + '/awards', { version: evaluation.version, quote_id: quote.id,
      justification: 'Menor valor sintético conforme a los requisitos.' }, 201)
    const award = await post(reviewer, rfqPath + '/awards/' + proposed.id + '/confirm', { version: proposed.version })
    const order = await post(buyer, '/purchase-orders', { award_id: award.id, expected_on: dateIn(7) }, 201)
    const root = '/purchase-orders/' + order.id
    const awaiting = await post(buyer, root + '/lifecycle/submit', { version: order.version })
    const reviewed = await post(approver, root + '/lifecycle/approve', { version: awaiting.version })
    const issued = await post(buyer, root + '/lifecycle/issue', { version: reviewed.version })
    if (!first) return { ...issued, supplier: atlas.items[0].id }
    const receipt = await post(receiver, root + '/receipts', { version: issued.version, delivery_reference: 'ACTA-001',
      lines: [{ position: 1, delivered: first, accepted: first, rejected: '0' }] }, 201)
    return { ...receipt, supplier: atlas.items[0].id }
  } finally {
    await Promise.all([requester, approver, buyer, vendor, reviewer, receiver].map(actor => actor.client.dispose()))
  }
}

export async function login(page: Page, role: string) {
  const credentials = account(role)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
  await page.getByLabel('Correo electrónico').focus()
  await page.keyboard.insertText(credentials.email)
  await page.keyboard.press('Tab')
  await page.keyboard.insertText(credentials.password)
  await page.getByRole('button', { name: 'Ingresar' }).click()
  await expect(page.getByRole('button', { name: 'Cerrar sesión' })).toBeVisible()
}

export async function newPage(browser: Browser, baseURL: string, role: string) {
  const context = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1000 } })
  const page = await context.newPage()
  await login(page, role)
  return { context, page }
}


export async function matchedInvoice(actor: Auth, base: string, number = 'PH51-EVIDENCIA-30') {
  const order = await seedOrder(base, '30', '28')
  const source = { invoice_number: number, currency: 'USD', issued_on: dateIn(0),
    due_on: dateIn(30), reported_total: '3000.00',
    lines: [{ item_code: 'AI30', description: 'Equipos verificados', unit: 'EACH', quantity: '30', unit_cost: '100.00', order_position: 1 }] }
  const parameters = new URLSearchParams({ name: 'Factura-sintetica-30.json', supplier_id: order.supplier, related_id: order.id })
  const response = await actor.client.post(api + '/documents?' + parameters, { data: Buffer.from(JSON.stringify(source)),
    headers: { ...actor.headers, 'Content-Type': 'application/octet-stream', 'Idempotency-Key': randomUUID() } })
  expect(response.status()).toBe(201)
  const doc: State = await response.json()
  await post(actor, '/documents/' + doc.id + '/extract', { version: doc.version })
  const bill = await post(actor, '/invoices', { ...source, order_id: order.id, document_id: doc.id }, 201)
  const approved = await post(actor, '/invoices/' + bill.id + '/validate', { version: bill.version, reason: 'Revisión sintética trazable.' })
  await post(actor, '/invoices/' + bill.id + '/match', { version: approved.version })
  return { id: bill.id, document: doc.id }
}
