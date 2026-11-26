import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  AdoptedSnapshot,
  BatchJobReceipt,
  BatchJobSummary,
  EntryRow,
  GroupDiff,
  OverviewResult,
  PageResult,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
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

// ---- AA预检器：批量检验、批次回执恢复、重跑 ----

async function postJson(path: string, body: Record<string, unknown>): Promise<ActionResult> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return await response.json()
}

export async function submitAaBatch(
  entryIds: number[],
  batchNo: string | null,
): Promise<ActionResult> {
  return postJson('/api/aa_check/batch-runs', { entry_ids: entryIds, batch_no: batchNo })
}

export async function listAaBatchJobs(): Promise<{ items: BatchJobSummary[] }> {
  const response = await request('/api/aa_check/batch-runs')
  if (!response.ok) throw new Error('批量作业回执读取失败')
  return await response.json()
}

export async function getAaBatchJob(batchNo: string): Promise<ActionResult> {
  const response = await request(`/api/aa_check/batch-runs/${encodeURIComponent(batchNo)}`)
  return await response.json()
}

export async function rerunAaCheck(
  id: number,
  pDist: string | null,
): Promise<ActionResult> {
  return postJson(`/api/aa_check/${id}/rerun`, { p_dist: pDist })
}

// ---- 样本量核对：凭证驱动办理、补办、快照、分组差异 ----

export async function checkByVoucher(voucher: string): Promise<ActionResult> {
  return postJson('/api/sample_ratio/voucher-check', { voucher })
}

export async function reissueRatioTodo(voucher: string): Promise<ActionResult> {
  return postJson('/api/sample_ratio/reissue', { voucher })
}

export async function getRatioSnapshot(voucher: string): Promise<ActionResult> {
  const response = await request(`/api/sample_ratio/snapshot/${encodeURIComponent(voucher)}`)
  return await response.json()
}

export async function rescanGroupDiff(voucher: string): Promise<ActionResult> {
  return postJson('/api/sample_ratio/group-diff/rescan', { voucher })
}

export async function raiseGroupDiffReview(
  diffId: number,
  remark: string | null,
): Promise<ActionResult> {
  return postJson('/api/sample_ratio/group-diff/review', { diff_id: diffId, remark })
}

export async function reassignGroup(
  id: number,
  newGroup: string,
  reason: string,
): Promise<ActionResult> {
  return postJson(`/api/variant_assign/${id}/reassign`, { new_group: newGroup, reason })
}

export function asBatchReceipt(result: ActionResult): BatchJobReceipt | null {
  return (result.extra as BatchJobReceipt | undefined) ?? null
}

export function asSnapshot(result: ActionResult): AdoptedSnapshot | null {
  return (result.extra as AdoptedSnapshot | undefined) ?? null
}

export function asGroupDiffs(result: ActionResult): GroupDiff[] {
  const diffs = (result.extra as { diffs?: GroupDiff[] } | undefined)?.diffs
  return diffs ?? []
}
