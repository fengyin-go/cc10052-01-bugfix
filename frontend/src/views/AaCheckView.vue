<template>
  <section class="page" data-module="aa_check">
    <header class="page-head">
      <div>
        <h2>AA预检器</h2>
        <p class="page-desc">
          多选待检验记录一次提交，服务端逐条判定；通过与P值偏斜分别统计，
          通过结果签发样本核对凭证，凭凭证到样本量核对模块办理。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记AA检验
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出AA检验清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">检验总数</span>
        <strong class="stat-value">{{ total }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">真实通过（凭证可办核对）</span>
        <strong class="stat-value">{{ passCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">样本充足但P值偏斜</span>
        <strong class="stat-value">{{ skewedCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">样本量不足</span>
        <strong class="stat-value">{{ insufficientCount }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>检验编码</span>
        <input v-model="filterCode" data-testid="filter-检验编码" placeholder="按检验编码检索" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <!-- 批量操作条 -->
    <div class="batch-bar" data-testid="batch-bar">
      <label class="batch-select-all">
        <input
          type="checkbox"
          data-testid="select-all"
          :checked="allPendingSelected"
          :indeterminate.prop="somePendingSelected"
          @change="toggleSelectAll"
        />
        全选待检验（已选 {{ selectedIds.length }} 条）
      </label>
      <button
        class="btn primary"
        data-testid="submit-batch"
        type="button"
        :disabled="!selectedIds.length || submitting"
        @click="submitBatch"
      >
        {{ submitting ? '提交中…' : '批量检验选中记录' }}
      </button>
      <button
        class="btn"
        data-testid="retry-batch"
        type="button"
        :disabled="!currentBatchNo || submitting"
        @click="retryBatch"
      >
        按原批次号重试
      </button>
      <span class="batch-hint">提交后保留批次回执，请求超时可用同一批次号恢复，无需重建一批。</span>
    </div>

    <!-- 批量回执：逐条判定与通过总数 -->
    <div v-if="receipt" class="receipt-card" data-testid="batch-receipt">
      <div class="receipt-head">
        <strong>批次回执 {{ receipt.batch_no }}{{ receipt.replayed ? '（原批次恢复）' : '' }}</strong>
        <span>
          共 {{ receipt.total }} 条 · 通过 {{ receipt.passed_count }} · P值偏斜
          {{ receipt.skewed_count }} · 样本不足 {{ receipt.insufficient_count }}
        </span>
      </div>
      <table class="data-table receipt-table">
        <thead>
          <tr><th>记录ID</th><th>判定</th><th>是否通过</th><th>说明</th><th>样本核对凭证 / 待办</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in receipt.results" :key="item.id" :data-testid="`receipt-row-${item.id}`">
            <td>{{ item.id }}</td>
            <td>
              <span :class="['verdict-tag', verdictClass(item.verdict)]">{{ item.verdict }}</span>
            </td>
            <td>{{ item.passed ? '通过' : '不通过' }}</td>
            <td>{{ item.message }}</td>
            <td>
              <template v-if="item.voucher">
                <code data-testid="voucher">{{ item.voucher }}</code>
                <button class="link" type="button" @click="copyVoucher(item.voucher)">复制凭证</button>
              </template>
              <span v-else class="muted-text">无（未通过不可核对）</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 历史批次回执，可从原批次恢复查看 -->
    <div class="job-history" data-testid="job-history">
      <span class="muted-text">历史批量作业：</span>
      <button
        v-for="job in batchJobs"
        :key="job.batch_no"
        class="link job-chip"
        type="button"
        :data-testid="`job-${job.batch_no}`"
        @click="recoverJob(job.batch_no)"
      >
        {{ job.batch_no }}（通过 {{ job.passed_count }}/{{ job.total }}）
      </button>
      <span v-if="!batchJobs.length" class="muted-text">暂无</span>
    </div>

    <table class="data-table">
      <thead>
        <tr>
          <th>选择</th>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>检验轮次</th>
          <th>当前状态</th>
          <th>核对凭证</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="String(row.id)"
          :data-testid="`row-${row.id}`"
          :data-status="String(row.status)"
        >
          <td>
            <input
              v-if="row.status === '待检验'"
              type="checkbox"
              :data-testid="`check-${row.id}`"
              :value="Number(row.id)"
              v-model="selectedIds"
            />
            <span v-else class="muted-text">—</span>
          </td>
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row['检验轮次'] ?? '1' }}</td>
          <td>
            <span :class="['status-tag', `status-${row.status}`]">{{ row.status }}</span>
          </td>
          <td>
            <code v-if="row['核对凭证']">{{ row['核对凭证'] }}</code>
            <span v-else class="muted-text">—</span>
          </td>
          <td class="row-actions">
            <button
              v-if="row.status === '待检验'"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-执行AA检验`"
              @click="runSingle(row)"
            >
              执行AA检验
            </button>
            <button
              v-if="row.status !== '待检验'"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-重跑检验`"
              @click="openRerun(row)"
            >
              重跑检验（新轮次）
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 5" class="empty-state">暂无AA检验数据，可先登记</td>
        </tr>
      </tbody>
    </table>

    <!-- 登记弹窗 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记AA检验</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 重跑弹窗：新轮次独立记录 -->
    <div v-if="rerunTarget" class="modal-backdrop" data-testid="rerun-modal">
      <form class="modal" @submit.prevent="submitRerun">
        <h3>重跑检验（登记新一轮，原结论保留）</h3>
        <p class="muted-text">
          来源：{{ rerunTarget['检验编码'] }}（实验 {{ rerunTarget['实验编码'] }}，
          轮次 {{ rerunTarget['检验轮次'] ?? '1' }}）
        </p>
        <label class="create-field">
          <span>新一轮 P值分布</span>
          <input v-model="rerunPDist" data-testid="rerun-pdist" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="rerunTarget = null">取消</button>
          <button class="btn primary" data-testid="submit-rerun" type="submit" :disabled="submitting">
            登记新一轮预检
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条AA检验记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  getAaBatchJob,
  listAaBatchJobs,
  listEntries,
  moduleMeta,
  rerunAaCheck,
  runAction as applyAction,
  submitAaBatch,
  asBatchReceipt,
} from '@/api/backend-service'
import type {
  ActionResult,
  BatchJobReceipt,
  BatchJobSummary,
  EntryRow,
} from '@/data/types'

const meta = moduleMeta('aa_check')
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filterCode = ref('')
const showCreate = ref(false)
const creating = ref(false)
const submitting = ref(false)
const createValues = ref<Record<string, string>>({})
const selectedIds = ref<number[]>([])
const receipt = ref<BatchJobReceipt | null>(null)
const currentBatchNo = ref<string | null>(null)
const batchJobs = ref<BatchJobSummary[]>([])
const rerunTarget = ref<EntryRow | null>(null)
const rerunPDist = ref('0.5')

const pendingRows = computed(() => rows.value.filter((row) => row.status === '待检验'))
const allPendingSelected = computed(
  () => pendingRows.value.length > 0 && selectedIds.value.length === pendingRows.value.length,
)
const somePendingSelected = computed(
  () => selectedIds.value.length > 0 && !allPendingSelected.value,
)
const passCount = computed(() => rows.value.filter((row) => row.status === '已通过').length)
const skewedCount = computed(
  () => rows.value.filter((row) => row['判定类别'] === 'P值分布偏斜').length,
)
const insufficientCount = computed(
  () => rows.value.filter((row) => row['判定类别'] === '样本量不足').length,
)
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function verdictClass(verdict: string): string {
  if (verdict === '通过') return 'verdict-pass'
  if (verdict === '样本量不足') return 'verdict-insufficient'
  if (verdict === 'P值分布偏斜') return 'verdict-skewed'
  return 'verdict-skip'
}

function toggleSelectAll(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  selectedIds.value = checked ? pendingRows.value.map((row) => Number(row.id)) : []
}

function resetFilters() {
  filterCode.value = ''
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filterCode.value ? { 检验编码: filterCode.value } : {})
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function applyReceipt(result: ActionResult) {
  const data = asBatchReceipt(result)
  if (data) {
    receipt.value = data
    currentBatchNo.value = data.batch_no
  }
}

async function submitBatch() {
  if (!selectedIds.value.length) return
  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await submitAaBatch([...selectedIds.value], currentBatchNo.value)
    if (!result.ok) throw new Error(result.message)
    applyReceipt(result)
    await Promise.all([reload(), loadJobs()])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量检验失败'
  } finally {
    submitting.value = false
  }
}

async function retryBatch() {
  if (!currentBatchNo.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    // 用同一批次号重试，服务端只补处理未办结记录，通过数只计一次。
    const result = await submitAaBatch([...selectedIds.value], currentBatchNo.value)
    if (!result.ok) throw new Error(result.message)
    applyReceipt(result)
    await Promise.all([reload(), loadJobs()])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批次重试失败'
  } finally {
    submitting.value = false
  }
}

async function loadJobs() {
  try {
    const payload = await listAaBatchJobs()
    batchJobs.value = payload.items
  } catch {
    batchJobs.value = []
  }
}

async function recoverJob(batchNo: string) {
  errorMessage.value = ''
  try {
    const result = await getAaBatchJob(batchNo)
    if (!result.ok) throw new Error(result.message)
    const data = asBatchReceipt(result)
    if (data) {
      receipt.value = data
      currentBatchNo.value = data.batch_no
      selectedIds.value = [...data.entry_ids]
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批次恢复失败'
  }
}

async function runSingle(row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), '执行AA检验')
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function openRerun(row: EntryRow) {
  rerunTarget.value = row
  rerunPDist.value = String(row['P值分布'] ?? '0.5')
}

async function submitRerun() {
  if (!rerunTarget.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await rerunAaCheck(Number(rerunTarget.value.id), rerunPDist.value)
    if (!result.ok) throw new Error(result.message)
    rerunTarget.value = null
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '重跑登记失败'
  } finally {
    submitting.value = false
  }
}

async function copyVoucher(voucher: string) {
  try {
    await navigator.clipboard.writeText(voucher)
  } catch {
    errorMessage.value = '凭证复制失败，请手动选择文本复制'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(
      meta.key,
      filterCode.value ? { 检验编码: filterCode.value } : {},
    )
    rows.value = payload.items
    total.value = payload.total
    // 清理已不存在的选中项，保留仍待检验的选择。
    const pendingIds = new Set(pendingRows.value.map((row) => Number(row.id)))
    selectedIds.value = selectedIds.value.filter((id) => pendingIds.has(id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(async () => {
  await Promise.all([reload(), loadJobs()])
})
</script>

<style scoped>
.batch-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 12px;
}
.batch-select-all {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}
.batch-hint {
  color: var(--muted);
  font-size: 12px;
}
.receipt-card {
  background: #fff;
  border: 1px solid var(--brand);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 12px;
}
.receipt-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  font-size: 13px;
}
.receipt-table {
  margin-top: 6px;
}
.verdict-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
}
.verdict-pass {
  background: #dcfce7;
  color: #15803d;
}
.verdict-skewed {
  background: #fef3c7;
  color: #b45309;
}
.verdict-insufficient {
  background: #fee2e2;
  color: #b91c1c;
}
.verdict-skip {
  background: #e2e8f0;
  color: #475569;
}
.status-tag {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 10px;
}
.status-已通过 {
  background: #dcfce7;
  color: #15803d;
}
.status-未通过 {
  background: #fee2e2;
  color: #b91c1c;
}
.status-待检验 {
  background: #e0e7ff;
  color: #3730a3;
}
.muted-text {
  color: var(--muted);
  font-size: 12px;
}
.job-history {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.job-chip {
  font-size: 12px;
  background: #f1f5f9;
  padding: 3px 8px;
  border-radius: 10px;
}
</style>
