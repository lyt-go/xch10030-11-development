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

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
          <th v-if="isRestoreProcess">签核追溯</th>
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
          <td v-if="isRestoreProcess">
            <button
              class="link"
              type="button"
              :data-testid="`trace-${row.id}`"
              @click="openTrace(Number(row.id))"
            >
              查签核链路
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + (isRestoreProcess ? 3 : 2)" class="empty-state">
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

    <!-- 需要登记经办人的动作：申请接手 / 返工结工 -->
    <div v-if="actorModal.show" class="modal-backdrop" data-testid="actor-modal">
      <form class="modal" @submit.prevent="submitActorAction">
        <h3>{{ actorModal.action }} · 登记经办人</h3>
        <p class="page-desc">签核权限按「操作人 + 具体工艺 + 经办时指导资格」三维核验，请登记实际办理的指导人。</p>
        <label class="create-field">
          <span>经办人（指导人姓名）</span>
          <input
            v-model="actorModal.actor"
            data-testid="actor-name-input"
            placeholder="例如：秦守业"
            required
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="actorModal.show = false">取消</button>
          <button class="btn primary" data-testid="actor-submit" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : `确认办理「${actorModal.action}」` }}
          </button>
        </div>
      </form>
    </div>

    <!-- 返工签核追溯：凭证、交接单、原交验、初次施工签章 -->
    <div v-if="traceModal.show" class="modal-backdrop" data-testid="trace-modal">
      <div class="modal trace-modal">
        <h3>返工签核追溯 · 实施记录{{ traceModal.processId }}</h3>
        <div v-if="traceModal.loading" role="status">正在加载签核链路…</div>
        <div v-else-if="traceModal.error" role="alert" class="error-text">{{ traceModal.error }}</div>
        <template v-else-if="traceModal.data">
          <section class="trace-section">
            <h4>实施与指派</h4>
            <table class="data-table trace-table">
              <tbody>
                <tr v-for="(value, key) in traceModal.data.实施记录" :key="String(key)">
                  <th>{{ key }}</th>
                  <td>{{ value ?? '—' }}</td>
                </tr>
                <tr>
                  <th>修复工艺</th>
                  <td>{{ traceModal.data.修复工艺 || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </section>

          <section class="trace-section">
            <h4>工艺签核凭证（含失格留档）</h4>
            <table class="data-table trace-table">
              <thead>
                <tr><th>凭证编号</th><th>指导人</th><th>指导资格</th><th>状态</th></tr>
              </thead>
              <tbody>
                <tr v-for="item in traceModal.data.工艺签核凭证" :key="String(item.id)">
                  <td>{{ item.凭证编号 }}</td>
                  <td>{{ item.指导人 }}</td>
                  <td>{{ item.指导资格 }}</td>
                  <td>{{ item.status }}</td>
                </tr>
              </tbody>
            </table>
          </section>

          <section class="trace-section">
            <h4>签核交接单（历次凭据均可查回）</h4>
            <table class="data-table trace-table">
              <thead>
                <tr><th>单据编号</th><th>单据类型</th><th>经办人</th><th>凭据说明</th><th>状态</th></tr>
              </thead>
              <tbody>
                <tr v-for="item in traceModal.data.签核交接单" :key="String(item.id)">
                  <td>{{ item.单据编号 }}</td>
                  <td>{{ item.单据类型 }}</td>
                  <td>{{ item.经办人 || '—' }}</td>
                  <td>{{ item.凭据说明 }}</td>
                  <td>{{ item.status }}</td>
                </tr>
              </tbody>
            </table>
          </section>

          <section class="trace-section">
            <h4>原交验（实做证据仍有效）</h4>
            <table v-if="traceModal.data.原交验" class="data-table trace-table">
              <tbody>
                <tr v-for="(value, key) in traceModal.data.原交验" :key="String(key)">
                  <th>{{ key }}</th>
                  <td>{{ value ?? '—' }}</td>
                </tr>
              </tbody>
            </table>
            <p v-else class="empty-state">未关联原交验记录</p>
          </section>

          <section class="trace-section">
            <h4>现场原签章（按初次施工记录查回）</h4>
            <table class="data-table trace-table">
              <tbody>
                <tr v-for="(value, key) in traceModal.data.初次施工签章" :key="String(key)">
                  <th>{{ key }}</th>
                  <td>{{ value ?? '—' }}</td>
                </tr>
              </tbody>
            </table>
          </section>
        </template>
        <div class="page-actions">
          <button class="btn primary" data-testid="trace-close" type="button" @click="traceModal.show = false">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text" data-testid="error-message">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  fetchSignoffTrace,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  type SignoffTrace,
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

const isRestoreProcess = meta.key === 'restore_process'
// 这些动作必须带经办人，后端据此核验签核权限
const ACTOR_REQUIRED_ACTIONS = new Set(['申请接手', '返工结工'])

const actorModal = reactive<{ show: boolean; action: string; actor: string; row: EntryRow | null }>({
  show: false,
  action: '',
  actor: '',
  row: null,
})

const traceModal = reactive<{
  show: boolean
  processId: number | null
  loading: boolean
  error: string
  data: SignoffTrace['traces'][number] | null
}>({
  show: false,
  processId: null,
  loading: false,
  error: '',
  data: null,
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

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  if (ACTOR_REQUIRED_ACTIONS.has(action)) {
    actorModal.show = true
    actorModal.action = action
    actorModal.actor = ''
    actorModal.row = row
    return
  }
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function submitActorAction() {
  if (!actorModal.row) return
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(actorModal.row.id), actorModal.action, actorModal.actor)
    if (!result.ok) throw new Error(result.message)
    actorModal.show = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    creating.value = false
  }
}

async function openTrace(processId: number) {
  traceModal.show = true
  traceModal.processId = processId
  traceModal.loading = true
  traceModal.error = ''
  traceModal.data = null
  try {
    const payload = await fetchSignoffTrace(processId)
    traceModal.data = payload.traces[0] ?? null
    if (!traceModal.data) traceModal.error = '未找到该实施记录的签核链路'
  } catch (error) {
    traceModal.error = error instanceof Error ? error.message : '签核追溯加载失败'
  } finally {
    traceModal.loading = false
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
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.trace-modal {
  max-width: 880px;
  width: min(880px, 92vw);
  max-height: 86vh;
  overflow-y: auto;
}
.trace-section {
  margin-bottom: 18px;
}
.trace-section h4 {
  margin: 0 0 8px;
  font-size: 14px;
  color: var(--muted);
}
.trace-table th {
  width: 160px;
  white-space: nowrap;
  text-align: left;
}
</style>
