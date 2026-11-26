/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow
  extra?: Record<string, unknown>
}

export type BatchVerdict = {
  id: number
  ok: boolean
  passed: boolean
  verdict: string
  message: string
  voucher: string | null
  ratio_id: number | null
  replayed?: boolean
}

export type BatchJobReceipt = {
  batch_no: string
  entry_ids: number[]
  total: number
  passed_count: number
  skewed_count: number
  insufficient_count: number
  vouchers: { id: number; voucher: string | null; ratio_id: number | null }[]
  results: BatchVerdict[]
  replayed?: boolean
}

export type BatchJobSummary = {
  batch_no: string
  entry_ids: number[]
  created_at: string
  updated_at: string
  passed_count: number
  total: number
}

export type GroupDiff = {
  diff_id: number
  用户标识: string
  原分组: string
  新分组: string
  分组差异: string
  来源核对批次: string
  复核状态: string
}

export type AdoptedSnapshot = {
  核对批次: string
  status: string
  计划比例: string
  实际比例: string
  偏移量: string
  有效样本数: number
  采用预检?: {
    预检ID: number
    检验编码: string
    检验轮次: string
    判定类别: string
    核对凭证: string
  }
  采用分组快照?: { 用户标识: string; 分组名称: string; 分配批次: string; 分配时间: string }[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
