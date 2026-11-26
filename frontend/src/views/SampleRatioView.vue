<template>
  <section class="page" data-module="sample_ratio">
    <header class="page-head">
      <div>
        <h2>样本量核对</h2>
        <p class="page-desc">
          从AA预检批次取得样本核对凭证后在此办理：服务端凭凭证确定能否办理与实际采用的预检、分组，
          并固化当时分组快照；有效用户换组可复扫生成分组差异并提出复核。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记核对结果
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出核对清单
        </button>
      </div>
    </header>

    <!-- 凭证工作台 -->
    <div class="voucher-panel" data-testid="voucher-panel">
      <form class="voucher-form" @submit.prevent="runVoucherCheck">
        <label class="voucher-field">
          <span>样本核对凭证（来自AA预检通过回执）</span>
          <input
            v-model="voucher"
            data-testid="voucher-input"
            placeholder="例如 SRV-EXP-B-AA5"
            required
          />
        </label>
        <button class="btn primary" data-testid="voucher-check" type="submit" :disabled="busy">
          凭证办理核对
        </button>
        <button class="btn" data-testid="voucher-reissue" type="button" :disabled="busy" @click="reissue">
          回执丢失补办
        </button>
        <button class="btn" data-testid="voucher-snapshot" type="button" :disabled="busy" @click="loadSnapshot">
          回查采用预检与分组
        </button>
        <button class="btn" data-testid="voucher-rescan" type="button" :disabled="busy" @click="rescan">
          复扫分组差异
        </button>
      </form>
      <p v-if="panelMessage" class="panel-message" data-testid="panel-message">{{ panelMessage }}</p>
    </div>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">核对批次总数</span>
        <strong class="stat-value">{{ total }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已核对</span>
        <strong class="stat-value">{{ doneCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">偏移超标</span>
        <strong class="stat-value">{{ overCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待核对（待领取凭证）</span>
        <strong class="stat-value">{{ pendingCount }}</strong>
      </article>
    </div>

    <!-- 采用快照回查 -->
    <div v-if="snapshot" class="snapshot-card" data-testid="snapshot-card">
      <h3>该次核对实际采用的预检与分组（{{ snapshot.核对批次 }}）</h3>
      <dl class="snapshot-grid">
        <div><dt>核对状态</dt><dd>{{ snapshot.status }}</dd></div>
        <div><dt>计划比例</dt><dd>{{ snapshot.计划比例 }}</dd></div>
        <div><dt>实际比例</dt><dd>{{ snapshot.实际比例 || '—' }}</dd></div>
        <div><dt>偏移量</dt><dd>{{ snapshot.偏移量 || '—' }}</dd></div>
        <div><dt>有效样本数</dt><dd>{{ snapshot.有效样本数 ?? '—' }}</dd></div>
        <div v-if="snapshot.采用预检">
          <dt>采用预检</dt>
          <dd>
            {{ snapshot.采用预检.检验编码 }} · 第 {{ snapshot.采用预检.检验轮次 }} 轮 ·
            {{ snapshot.采用预检.判定类别 }}
          </dd>
        </div>
      </dl>
      <table v-if="snapshot.采用分组快照?.length" class="data-table">
        <thead>
          <tr><th>用户标识</th><th>核对时分组</th><th>分配批次</th><th>分配时间</th></tr>
        </thead>
        <tbody>
          <tr
            v-for="user in snapshot.采用分组快照"
            :key="user.用户标识"
            :data-testid="`snap-user-${user.用户标识}`"
          >
            <td>{{ user.用户标识 }}</td>
            <td>{{ user.分组名称 }}</td>
            <td>{{ user.分配批次 }}</td>
            <td>{{ user.分配时间 }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 分组差异 -->
    <div v-if="diffs.length" class="diff-card" data-testid="diff-card">
      <h3>有效用户换组差异（可据此提出复核）</h3>
      <table class="data-table">
        <thead>
          <tr><th>用户标识</th><th>原分组</th><th>新分组</th><th>来源核对批次</th><th>复核状态</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="diff in diffs" :key="diff.diff_id" :data-testid="`diff-${diff.diff_id}`">
            <td>{{ diff.用户标识 }}</td>
            <td>{{ diff.原分组 }}</td>
            <td>{{ diff.新分组 }}</td>
            <td>{{ diff.来源核对批次 }}</td>
            <td>{{ diff.复核状态 }}</td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`review-${diff.diff_id}`"
                :disabled="busy"
                @click="raiseReview(diff.diff_id)"
              >
                提出复核
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>核对批次</span>
        <input v-model="filterBatch" data-testid="filter-核对批次" placeholder="按核对批次检索" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>核对凭证</th>
          <th>来源预检轮次</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td><code v-if="row['核对凭证']">{{ row['核对凭证'] }}</code><span v-else class="muted-text">—</span></td>
          <td>{{ row['来源轮次'] ?? '1' }}</td>
          <td><span :class="['status-tag', `status-${row.status}`]">{{ row.status }}</span></td>
          <td class="row-actions">
            <button
              v-if="row['核对凭证']"
              class="link"
              type="button"
              :data-testid="`use-voucher-${row.id}`"
              @click="useRowVoucher(String(row['核对凭证']))"
            >
              带入凭证办理
            </button>
            <span v-else class="muted-text">无凭证不可办理</span>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 3" class="empty-state">暂无核对数据</td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记核对结果</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="busy">
            确认登记
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条核对记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  asGroupDiffs,
  asSnapshot,
  checkByVoucher,
  createEntry,
  downloadEntries,
  getRatioSnapshot,
  listEntries,
  moduleMeta,
  raiseGroupDiffReview,
  reissueRatioTodo,
  rescanGroupDiff,
} from '@/api/backend-service'
import type { ActionResult, AdoptedSnapshot, EntryRow, GroupDiff } from '@/data/types'

const meta = moduleMeta('sample_ratio')
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const panelMessage = ref('')
const filterBatch = ref('')
const showCreate = ref(false)
const busy = ref(false)
const createValues = ref<Record<string, string>>({})
const voucher = ref('')
const snapshot = ref<AdoptedSnapshot | null>(null)
const diffs = ref<GroupDiff[]>([])

const doneCount = computed(() => rows.value.filter((row) => row.status === '已核对').length)
const overCount = computed(() => rows.value.filter((row) => row.status === '偏移超标').length)
const pendingCount = computed(() => rows.value.filter((row) => row.status === '待核对').length)
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function useRowVoucher(value: string) {
  voucher.value = value
  snapshot.value = null
  diffs.value = []
  panelMessage.value = `已带入凭证 ${value}，可办理或回查`
}

function resetFilters() {
  filterBatch.value = ''
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filterBatch.value ? { 核对批次: filterBatch.value } : {})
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
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    busy.value = false
  }
}

async function guard(action: () => Promise<ActionResult>, okReload = true): Promise<ActionResult | null> {
  if (!voucher.value.trim()) {
    errorMessage.value = '请先填入样本核对凭证'
    return null
  }
  busy.value = true
  errorMessage.value = ''
  panelMessage.value = ''
  try {
    const result = await action()
    panelMessage.value = result.message
    if (!result.ok) errorMessage.value = result.message
    if (result.ok && okReload) await reload()
    return result
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '请求失败'
    return null
  } finally {
    busy.value = false
  }
}

async function runVoucherCheck() {
  const result = await guard(() => checkByVoucher(voucher.value.trim()))
  if (result?.ok) await loadSnapshot()
}

async function reissue() {
  await guard(() => reissueRatioTodo(voucher.value.trim()))
}

async function loadSnapshot() {
  const result = await guard(() => getRatioSnapshot(voucher.value.trim()), false)
  if (result?.ok) snapshot.value = asSnapshot(result)
}

async function rescan() {
  const result = await guard(() => rescanGroupDiff(voucher.value.trim()), false)
  if (result?.ok) {
    diffs.value = asGroupDiffs(result)
    await reload()
  }
}

async function raiseReview(diffId: number) {
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await raiseGroupDiffReview(diffId, '有效用户两轮之间换组，申请复核')
    panelMessage.value = result.message
    if (result.ok) {
      diffs.value = diffs.value.map((item) =>
        item.diff_id === diffId ? { ...item, 复核状态: '复核中' } : item,
      )
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复核提交失败'
  } finally {
    busy.value = false
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(
      meta.key,
      filterBatch.value ? { 核对批次: filterBatch.value } : {},
    )
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.voucher-panel {
  background: #fff;
  border: 1px solid var(--brand);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 12px;
}
.voucher-form {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  flex-wrap: wrap;
}
.voucher-field {
  flex: 1;
  min-width: 260px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.voucher-field input {
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13px;
}
.panel-message {
  margin: 8px 0 0;
  font-size: 13px;
  color: #1d4ed8;
}
.snapshot-card,
.diff-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 12px;
}
.snapshot-card h3,
.diff-card h3 {
  margin: 0 0 10px;
  font-size: 14px;
}
.snapshot-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  margin: 0 0 10px;
}
.snapshot-grid dt {
  font-size: 12px;
  color: var(--muted);
}
.snapshot-grid dd {
  margin: 2px 0 0;
  font-size: 13px;
}
.status-tag {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 10px;
}
.status-已核对 {
  background: #dcfce7;
  color: #15803d;
}
.status-偏移超标 {
  background: #fee2e2;
  color: #b91c1c;
}
.status-待核对 {
  background: #e0e7ff;
  color: #3730a3;
}
.muted-text {
  color: var(--muted);
  font-size: 12px;
}
</style>
