import { downloadAttachment, request } from '../api'

export type Row = Record<string, unknown>
export type ListResponse = { items: Row[]; next_offset: number | null }
export type Rule = { source: string; operator: string; values?: Record<string,string> }
export type Schema = { contracts: Row[]; order_example: Row; default_mapping: { fields: Record<string,Rule> } }
export const get = <T>(path: string) => request<T>('/integration' + path)
export const post = <T>(path: string, value: unknown) => request<T>('/integration' + path, { method: 'POST', body: JSON.stringify(value) })
export const postFile = <T>(path: string, body: string) => request<T>('/integration' + path, { method: 'POST', body })
export const download = (id: string) => downloadAttachment('/integration/outbox/' + id + '/file','integration-' + id + '.json')
export const list = (value: unknown): Row[] => Array.isArray(value) ? value as Row[] : []
