<template>
  <div class="erp-content">
    <div class="erp-page-card pt-page">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">生产任务</h2>
          <p class="pt-sub">
            与指挥台同一套节奏：已排日计划优先 · 同线拖拽/加急置顶同步
          </p>
        </div>
        <div class="pt-actions">
          <el-radio-group v-model="stage" size="small" @change="onStageChange">
            <el-radio-button value="smt">SMT</el-radio-button>
            <el-radio-button value="dip">DIP</el-radio-button>
            <el-radio-button value="assy">组装</el-radio-button>
          </el-radio-group>
          <el-select
            v-model="lineFilter"
            clearable
            filterable
            size="small"
            placeholder="全部线体"
            style="width: 160px"
          >
            <el-option
              v-for="ln in metaLines"
              :key="ln.line_no"
              :label="ln.line_name || ln.line_no"
              :value="ln.line_no"
            />
          </el-select>
          <el-date-picker
            v-model="day"
            type="date"
            size="small"
            value-format="YYYY-MM-DD"
            style="width: 140px"
            @change="reload"
          />
          <el-input
            v-model="keyword"
            clearable
            size="small"
            placeholder="订单/料号/客户"
            style="width: 180px"
            @keyup.enter="reload"
            @clear="reload"
          />
          <el-button size="small" :loading="loading" @click="reload">刷新</el-button>
          <el-button size="small" type="primary" plain @click="goCommand">生产指挥台</el-button>
        </div>
      </div>

      <div class="pt-kpi">
        <div class="pt-kpi-item">
          <div class="pt-kpi-label">线体</div>
          <div class="pt-kpi-val">{{ metaLines.length }}</div>
        </div>
        <div class="pt-kpi-item">
          <div class="pt-kpi-label">有任务线</div>
          <div class="pt-kpi-val">{{ linesWithTasks }}</div>
        </div>
        <div class="pt-kpi-item">
          <div class="pt-kpi-label">任务数</div>
          <div class="pt-kpi-val">{{ board?.kpi?.task_count ?? rows.length }}</div>
        </div>
        <div class="pt-kpi-item">
          <div class="pt-kpi-label">今日计划</div>
          <div class="pt-kpi-val">{{ board?.kpi?.plan_today ?? 0 }}</div>
        </div>
        <div class="pt-kpi-item">
          <div class="pt-kpi-label">今日实绩</div>
          <div class="pt-kpi-val">{{ board?.kpi?.actual_today ?? 0 }}</div>
        </div>
        <div class="pt-kpi-item" :class="rateClass(board?.kpi?.achieve_rate)">
          <div class="pt-kpi-label">达成率</div>
          <div class="pt-kpi-val">
            {{ board?.kpi?.achieve_rate != null ? board.kpi.achieve_rate + '%' : '—' }}
          </div>
        </div>
        <div class="pt-kpi-item">
          <div class="pt-kpi-label">已下达</div>
          <div class="pt-kpi-val">{{ board?.kpi?.released_count ?? 0 }}</div>
        </div>
      </div>

      <el-table
        v-loading="loading"
        :data="rows"
        size="small"
        border
        stripe
        height="100%"
        class="pt-table"
        empty-text="暂无挂线任务"
        :row-class-name="rowClass"
      >
        <el-table-column type="index" label="序" width="52" align="center" />
        <el-table-column prop="line_text" label="线体" width="140" fixed show-overflow-tooltip>
          <template #default="{ row }">
            <div class="pt-stack">
              <span>{{ row.line_name || row.line_no || '—' }}</span>
              <span v-if="row.line_name && row.line_no" class="muted">{{ row.line_no }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="status_label" label="状态" width="96" align="center">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status)" size="small" effect="plain">
              {{ row.status_label || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="order_text" label="订单 / 料号" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">
            <div class="pt-stack">
              <span>{{ row.customer_code || '—' }} · {{ row.external_po_no || row.so_no || '—' }}</span>
              <span class="muted">{{ row.material_code }} {{ row.material_name }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="order_qty" label="批量" width="88" align="right">
          <template #default="{ row }">{{ row.order_qty || 0 }}</template>
        </el-table-column>
        <el-table-column label="排产" width="72" align="center">
          <template #default="{ row }">
            <el-tag v-if="Number(row.day_qty_sum || 0) > 0" type="success" size="small" effect="plain">
              已排
            </el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="day_qty_sum" label="计划合计" width="88" align="right">
          <template #default="{ row }">{{ Number(row.day_qty_sum || 0) || 0 }}</template>
        </el-table-column>
        <el-table-column prop="plan_today" label="今日计划" width="100" align="right">
          <template #default="{ row }">{{ row.plan_today || 0 }}</template>
        </el-table-column>
        <el-table-column prop="actual_today" label="今日实绩" width="100" align="right">
          <template #default="{ row }">{{ row.actual_today || 0 }}</template>
        </el-table-column>
        <el-table-column prop="due_date" label="交期" width="120">
          <template #default="{ row }">{{ row.due_date || '—' }}</template>
        </el-table-column>
        <el-table-column prop="mo_text" label="加工单" width="160" show-overflow-tooltip>
          <template #default="{ row }">
            <el-button v-if="row.mo_no" link type="primary" @click="goMo(row)">
              {{ row.mo_no }}
            </el-button>
            <span v-else class="muted">未下达</span>
          </template>
        </el-table-column>
        <el-table-column prop="lock_text" label="锁料" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="lockTag(row)" size="small" effect="plain">{{ row.lock_text }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { usePageReload } from '@/composables/usePageReload'
import { useTabsStore } from '@/stores/tabs'
import {
  fetchPmcBoard,
  fetchPmcMeta,
  type PmcBoard,
  type PmcLineOpt,
  type PmcTask,
} from '@/api/planning'
import { sortPmcBoardTasks } from '@/utils/pmcBoardSort'

const router = useRouter()
const tabs = useTabsStore()

const stage = ref<'smt' | 'dip' | 'assy'>('smt')
const day = ref(new Date().toISOString().slice(0, 10))
const keyword = ref('')
const lineFilter = ref('')
const loading = ref(false)
const metaLines = ref<PmcLineOpt[]>([])
const board = ref<PmcBoard | null>(null)

const linesWithTasks = computed(() => {
  const set = new Set(
    (board.value?.items || [])
      .map((t) => (t.line_no || '').trim())
      .filter(Boolean),
  )
  return set.size
})

type TaskRow = PmcTask & {
  line_text: string
  order_text: string
  mo_text: string
  lock_text: string
}

function lockLabel(row: PmcTask) {
  return row.material_lock_status_label || (row.locked ? '已锁' : '未锁')
}

const rows = computed(() => {
  const list = (board.value?.items || []).map((t): TaskRow => ({
    ...t,
    status_label: t.status_label || t.status || '',
    line_text: [t.line_name, t.line_no].filter(Boolean).join(' '),
    order_text: [
      t.customer_code,
      t.external_po_no,
      t.so_no,
      t.material_code,
      t.material_name,
    ]
      .filter(Boolean)
      .join(' '),
    mo_text: t.mo_no || '未下达',
    lock_text: lockLabel(t),
  }))
  const ln = (lineFilter.value || '').trim()
  const filtered = ln ? list.filter((t) => (t.line_no || '').trim() === ln) : list
  // 与指挥台同一套：已排日计划优先 → 线体 → 加急 sort_order
  return sortPmcBoardTasks(filtered)
})

function rowClass({ row }: { row: TaskRow }) {
  return Number(row.day_qty_sum || 0) > 0 ? 'row-planned' : ''
}

function statusTag(st: string) {
  const s = (st || '').toLowerCase()
  if (s === 'released' || s === 'running') return 'success'
  if (s === 'hold') return 'warning'
  if (s === 'scheduled') return 'primary'
  return 'info'
}

function lockTag(row: PmcTask) {
  if (row.locked || row.material_lock_status === 'locked') return 'success'
  return 'info'
}

function rateClass(rate?: number | null) {
  if (rate == null) return ''
  if (rate >= 100) return 'is-good'
  if (rate >= 80) return 'is-ok'
  return 'is-bad'
}

async function reload() {
  loading.value = true
  try {
    const meta = await fetchPmcMeta()
    metaLines.value =
      stage.value === 'dip'
        ? meta.dip_lines || []
        : stage.value === 'assy'
          ? meta.assy_lines || []
          : meta.smt_lines || []
    board.value = await fetchPmcBoard(stage.value, day.value || '', keyword.value.trim())
  } catch (e) {
    board.value = null
    ElMessage.error(e instanceof Error ? e.message : '加载生产任务失败')
  } finally {
    loading.value = false
  }
}

function onStageChange() {
  lineFilter.value = ''
  void reload()
}

function goCommand() {
  const path = '/planning/pmc-schedule'
  tabs.openTab(path, '生产指挥台')
  void router.push(path)
}

function goMo(row: PmcTask) {
  const parts = [
    row.mo_no ? `q=${encodeURIComponent(row.mo_no)}` : '',
    row.line_no ? `work_line=${encodeURIComponent(row.line_no)}` : '',
    row.so_id ? `so_id=${row.so_id}` : '',
  ].filter(Boolean)
  const path = parts.length ? `/production/orders?${parts.join('&')}` : '/production/orders'
  tabs.openTab('/production/orders', '生产制令单')
  void router.push(path)
}

onMounted(() => {
  void reload()
})

usePageReload(reload)
</script>

<style scoped>
.pt-page {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
}
.pt-sub {
  margin: 4px 0 0;
  color: var(--erp-text-muted, #94a3b8);
  font-size: 13px;
}
.pt-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.pt-kpi {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 0 0 12px;
  flex-shrink: 0;
}
.pt-kpi-item {
  min-width: 88px;
  padding: 8px 12px;
  border: 1px solid var(--erp-border, #e2e8f0);
  border-radius: 8px;
  background: #f8fafc;
}
.pt-kpi-label {
  font-size: 12px;
  color: var(--erp-text-muted, #64748b);
}
.pt-kpi-val {
  margin-top: 2px;
  font-size: 18px;
  font-weight: 600;
  color: #0f172a;
}
.pt-kpi-item.is-good .pt-kpi-val {
  color: #047857;
}
.pt-kpi-item.is-ok .pt-kpi-val {
  color: #b45309;
}
.pt-kpi-item.is-bad .pt-kpi-val {
  color: #b91c1c;
}
.pt-table {
  flex: 1;
  min-height: 280px;
}
.pt-stack {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.3;
}
.pt-stack .muted,
.muted {
  color: var(--erp-text-muted, #94a3b8);
  font-size: 12px;
}
:deep(.pt-table .row-planned > td) {
  background: #f0fdf4;
}
</style>
