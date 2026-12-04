<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <section v-if="meta.scopes?.length" class="scope-panel">
      <h3>范围验收台</h3>
      <p class="page-desc">
        选一条验收报告，按范围登记客户原话试算、验收和上架。试算只读线上词库，
        没有验收的范围不会更新线上模型，退款和到账各自独立。
      </p>
      <div class="scope-picker">
        <label>
          <span>验收报告</span>
          <select v-model.number="selectedId" data-testid="scope-report">
            <option :value="0">请选择</option>
            <option v-for="row in rows" :key="String(row.id)" :value="Number(row.id)">
              {{ row.id }} · {{ row['词包名称'] }} {{ row['词包版本'] }} · {{ row['当前阶段'] }}
            </option>
          </select>
        </label>
        <button class="btn" type="button" data-testid="scope-check" :disabled="!selectedId" @click="checkRanges">
          检查可用范围
        </button>
      </div>
      <table v-if="selectedId" class="data-table">
        <thead>
          <tr><th>范围</th><th>阶段</th><th>试算覆盖</th><th>可用</th><th>说明</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="scope in scopeStates" :key="scope.范围">
            <td>{{ scope.范围 }}</td>
            <td>{{ scope.阶段 }}</td>
            <td>{{ scope.试算覆盖 ?? '—' }}</td>
            <td>{{ scope.可用 ? '可用' : '未可用' }}</td>
            <td>
              {{ scope.说明 }}
              <ul v-if="scope.冲突?.length" class="conflict-list">
                <li v-for="line in scope.冲突" :key="line">{{ line }}</li>
              </ul>
            </td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`scope-trial-${scope.范围}`" @click="startTrial(scope.范围)">试算</button>
              <button class="link" type="button" :data-testid="`scope-accept-${scope.范围}`" @click="acceptRange(scope.范围)">验收</button>
              <button class="link" type="button" :data-testid="`scope-publish-${scope.范围}`" @click="publishRange(scope.范围)">上架</button>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-if="selectedId && latestEvidence" class="evidence-card">
        <h4>生效证据 · {{ latestEvidence.范围 }}</h4>
        <p>{{ latestEvidence.报告编号 }} / 词包版本 {{ latestEvidence.词包版本 }} / {{ latestEvidence.发布时间 }}</p>
        <p>{{ latestEvidence.词条.map((item) => `${item.词号} ${item.关键词}（权重 ${item.权重}）`).join('；') }}</p>
      </div>
      <form v-if="selectedId" class="trial-form" @submit.prevent="submitTrial">
        <label>
          <span>{{ trialScope }}范围的客户原话</span>
          <textarea v-model="trialSamples" data-testid="scope-samples" placeholder="每行一条客户原话"></textarea>
        </label>
        <button class="btn primary" type="submit">登记并试算 {{ trialScope }}</button>
      </form>
      <div v-if="selectedId" class="scope-picker">
        <button class="btn ghost" type="button" data-testid="scope-cancel" @click="cancelReport">撤回整个上架</button>
        <button class="btn ghost" type="button" data-testid="scope-restore" @click="restoreReport">授权恢复</button>
        <button class="btn ghost" type="button" data-testid="scope-duplicate" @click="duplicateReport">重复上传</button>
      </div>
      <p v-if="scopeMessage" class="scope-message" data-testid="scope-message">{{ scopeMessage }}</p>
    </section>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  acceptScope,
  cancelScope,
  checkScopes,
  createEntry,
  downloadEntries,
  duplicatePack,
  listEntries,
  loadScopeReport,
  moduleMeta,
  publishScope,
  restorePack,
  runAction as applyAction,
  trialScope as runTrial,
  type ScopeState,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const selectedId = ref(0)
const scopeStates = ref<ScopeState[]>([])
const scopeMessage = ref('')
const trialScope = ref('退款')
const trialSamples = ref('')
const latestEvidence = computed(() => {
  const evidence = scopeStates.value.find((scope) => scope.生效证据)?.生效证据
  return evidence ?? null
})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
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

async function loadScopes(id: number) {
  if (!id) {
    scopeStates.value = []
    return
  }
  const report = await loadScopeReport(id)
  scopeStates.value = [report['退款'] as ScopeState, report['到账'] as ScopeState].filter(Boolean)
}

async function checkRanges() {
  scopeMessage.value = ''
  try {
    const result = await checkScopes(selectedId.value)
    scopeMessage.value = result.message
    await loadScopes(selectedId.value)
  } catch (error) {
    scopeMessage.value = error instanceof Error ? error.message : '检查失败'
  }
}

async function startTrial(scope: string) {
  trialScope.value = scope
  errorMessage.value = ''
}

async function submitTrial() {
  const samples = trialSamples.value.split('\n').map((line) => line.trim()).filter(Boolean)
  if (!samples.length) {
    scopeMessage.value = '请先填写客户原话'
    return
  }
  try {
    const result = await runTrial(selectedId.value, trialScope.value, samples)
    scopeMessage.value = result.message
    await loadScopes(selectedId.value)
  } catch (error) {
    scopeMessage.value = error instanceof Error ? error.message : '试算失败'
  }
}

async function cancelReport() {
  try {
    const result = await cancelScope(selectedId.value)
    scopeMessage.value = result.message
    await loadScopes(selectedId.value)
    await reload()
  } catch (error) {
    scopeMessage.value = error instanceof Error ? error.message : '撤回失败'
  }
}

async function restoreReport() {
  try {
    const result = await restorePack(selectedId.value)
    scopeMessage.value = result.message
    await loadScopes(selectedId.value)
  } catch (error) {
    scopeMessage.value = error instanceof Error ? error.message : '授权恢复失败'
  }
}

async function duplicateReport() {
  try {
    const result = await duplicatePack(selectedId.value)
    scopeMessage.value = result.message
    await loadScopes(selectedId.value)
  } catch (error) {
    scopeMessage.value = error instanceof Error ? error.message : '重复上传失败'
  }
}

async function acceptRange(scope: string) {
  try {
    const result = await acceptScope(selectedId.value, scope)
    scopeMessage.value = result.message
    await loadScopes(selectedId.value)
  } catch (error) {
    scopeMessage.value = error instanceof Error ? error.message : '验收失败'
  }
}

async function publishRange(scope: string) {
  try {
    const result = await publishScope(selectedId.value, scope)
    scopeMessage.value = result.message
    await loadScopes(selectedId.value)
    await reload()
  } catch (error) {
    scopeMessage.value = error instanceof Error ? error.message : '上架失败'
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    if (action === '授权恢复') {
      const result = await restorePack(Number(row.id))
      if (!result.ok) throw new Error(result.message)
      await reload()
      return
    }
    if (action === '重复上传') {
      const result = await duplicatePack(Number(row.id))
      if (!result.ok) throw new Error(result.message)
      await reload()
      return
    }
    if (action === '撤回发布') {
      await cancelScope(Number(row.id))
      await reload()
      return
    }
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
    if (meta.scopes?.length) {
      if (!rows.value.some((row) => Number(row.id) === selectedId.value)) {
        selectedId.value = rows.value.length ? Number(rows.value[0].id) : 0
      }
      await loadScopes(selectedId.value)
    }
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
