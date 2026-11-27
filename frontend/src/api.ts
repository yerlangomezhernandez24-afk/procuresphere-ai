import type { Graph, SystemStatus, Validation, Workflow, WorkflowPage, WorkflowWrite } from './workflows/contracts'

type ErrorDetail = { code?: string; message?: string; current_version?: number; validation?: Validation }

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly detail: ErrorDetail) {
    super(detail.message ?? 'No se pudo completar la solicitud.')
  }
}

const orgStorageKey = 'procure.active-organization'
let csrf = ''

export function chooseOrganization(id: string) {
  sessionStorage.setItem(orgStorageKey, id)
}

export function forgetOrganization() {
  sessionStorage.removeItem(orgStorageKey)
  csrf = ''
}

export function setSessionContext(token: string, id: string | null) {
  csrf = token
  if (id) chooseOrganization(id)
  else sessionStorage.removeItem(orgStorageKey)
}

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers)
  const organization = sessionStorage.getItem(orgStorageKey)
  if (organization) headers.set('X-Organization-ID', organization)
  if (options?.body) {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
    if (csrf) headers.set('X-CSRF-Token', csrf)
  }
  let response: Response
  try {
    response = await fetch('/api/v1' + path, {
      ...options, headers, credentials: 'same-origin',
    })
  } catch {
    throw new ApiError(0, { message: 'No se pudo conectar con la API local.' })
  }
  if (response.status === 204) return undefined as T
  if (response.status === 401 && !path.startsWith('/auth/')) {
    window.dispatchEvent(new Event('procure:session-expired'))
  }
  const body = await response.json().catch(() => undefined)
  if (!response.ok || body === undefined) {
    const fallback = response.status >= 500 || body === undefined
      ? 'La API local no está disponible. Verificá que el backend esté iniciado.'
      : 'No se pudo completar la solicitud.'
    throw new ApiError(response.status, body?.detail ?? { message: fallback })
  }
  return body as T
}

export async function downloadAttachment(path: string, name: string) {
  const headers = new Headers()
  const organization = sessionStorage.getItem(orgStorageKey)
  if (organization) headers.set('X-Organization-ID', organization)
  const response = await fetch('/api/v1' + path, { headers, credentials: 'same-origin' })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new ApiError(response.status, body?.detail ?? { message: 'No se pudo descargar el documento.' })
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const api = {
  status: () => request<SystemStatus>('/status'),
  health: () => request<{ status: 'ok'; database: 'ok' }>('/health'),
  list: (offset: number) => request<WorkflowPage>('/workflows?offset=' + offset),
  get: (id: string) => request<Workflow>('/workflows/' + encodeURIComponent(id)),
  validate: (graph: Graph) => request<Validation>('/workflows/validate', {
    method: 'POST', body: JSON.stringify(graph),
  }),
  save: (data: WorkflowWrite, id?: string, version?: number) =>
    request<Workflow>(id ? '/workflows/' + encodeURIComponent(id) : '/workflows', {
      method: id ? 'PUT' : 'POST', body: JSON.stringify(id ? { ...data, version } : data),
    }),
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'Ocurrió un error inesperado.'
}

