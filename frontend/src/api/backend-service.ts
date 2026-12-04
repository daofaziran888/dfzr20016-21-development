import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---- 词库验收报告：按退款、到账两个范围独立试算、验收和上架 ----

export type ScopeState = {
  范围: string
  阶段: string
  可用: boolean
  可上架: boolean
  须重新试算: boolean
  可继续发布: boolean
  冲突: string[]
  说明: string
  试算覆盖?: string | null
  生效证据?: {
    报告编号: string
    词包版本: string
    范围: string
    发布时间: string
    词条: Record<string, string>[]
  } | null
}

export async function importWordPack(payload: {
  词包名称: string
  词包版本: string
  来源: string
  明细: Record<string, string>[]
  负责人?: string
  备注说明?: string
}): Promise<ActionResult> {
  const response = await request('/api/word_acceptance/packs', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

async function scopeAction(
  id: number,
  path: string,
  payload: Record<string, unknown>,
): Promise<ActionResult> {
  const response = await request(`/api/word_acceptance/${id}/${path}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export function trialScope(id: number, scope: string, samples: string[]) {
  return scopeAction(id, 'trial', { 范围: scope, 样本: samples })
}

export function acceptScope(id: number, scope: string, operator = '主管') {
  return scopeAction(id, 'accept', { 范围: scope, 操作人: operator })
}

export function publishScope(id: number, scope: string) {
  return scopeAction(id, 'publish', { 范围: scope })
}

export function cancelScope(id: number, scope = '') {
  return scopeAction(id, 'cancel', { 范围: scope })
}

export function restorePack(id: number) {
  return scopeAction(id, 'restore', { 范围: '' })
}

export function duplicatePack(id: number) {
  return scopeAction(id, 'duplicate', { 范围: '' })
}

export function checkScopes(id: number) {
  return scopeAction(id, 'check', { 范围: '' })
}

export async function loadScopeReport(id: number): Promise<Record<string, unknown>> {
  const response = await request(`/api/word_acceptance/${id}/scopes`)
  if (!response.ok) throw new Error('范围状态读取失败')
  return await response.json()
}
