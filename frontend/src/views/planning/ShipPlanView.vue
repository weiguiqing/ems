<template>
  <div class="erp-content erp-content--flush sp-page">
    <div class="sp-card">
      <div class="sp-toolbar">
        <div class="sp-title">
          <h2>发货计划</h2>
          <span class="sp-sub">按天 · 按订单排每日出货数 → 确认后下推销售出库</span>
        </div>
        <div class="sp-actions">
          <el-date-picker
            v-model="anchorDate"
            type="date"
            size="small"
            value-format="YYYY-MM-DD"
            style="width: 132px"
          />
          <el-input-number
            v-model="dayCount"
            :min="3"
            :max="14"
            size="small"
            controls-position="right"
          />
          <span class="muted">天</span>
          <el-button size="small" @click="shiftDays(-dayCount)">←</el-button>
          <el-button size="small" @click="shiftDays(dayCount)">→</el-button>
          <el-select v-model="category" size="small" clearable placeholder="类别" style="width: 100px" @change="reload">
            <el-option label="全部" value="" />
            <el-option label="PCBA" value="board" />
            <el-option label="整机" value="finished" />
          </el-select>
          <el-input
            v-model="keyword"
            size="small"
            clearable
            placeholder="订单 / 客户 / 料号"
            style="width: 180px"
            @keyup.enter="reload"
          />
          <el-button size="small" :loading="loading" @click="reload">查询</el-button>
          <el-button
            size="small"
            type="primary"
            plain
            title="调整固定列显隐/顺序/宽度（日期列随窗口变化，不在此调）"
            @click="layoutDialogOpen = true"
          >
            列设置
          </el-button>
          <el-button
            v-if="canAudit"
            size="small"
            type="primary"
            :loading="confirming"
            :disabled="!anchorDate"
            @click="confirmToday"
          >
            确认今日草稿
          </el-button>
          <el-button size="small" type="success" plain @click="goShipToday">去销售出库</el-button>
          <el-button size="small" :disabled="!rows.length" @click="exportBoard">导出</el-button>
        </div>
      </div>

      <div v-if="boardSummary" class="sp-summary">
        <span>{{ rows.length }} 行</span>
        <span>窗口内已排 {{ fmt(boardSummary.planned) }}</span>
        <span>可排合计 {{ fmt(boardSummary.available) }}</span>
        <span>今日计划 {{ fmt(boardSummary.todayPlan) }}</span>
      </div>

      <div class="sp-body">
        <el-table
          v-loading="loading"
          :data="rows"
          size="small"
          border
          stripe
          height="100%"
          row-key="line_key"
          empty-text="暂无可排订单（需已下达加工单）"
        >
          <el-table-column type="index" label="序号" width="52" fixed align="center" :index="(i: number) => i + 1" />
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <div v-if="col.key === 'order_model'" class="cell-stack">
                <span>{{ row.purchase_no || row.so_no || '—' }}</span>
                <span class="muted">{{ row.model_code || '—' }}</span>
              </div>
              <span v-else-if="col.key === 'customer_name'">{{ row.customer_name || '—' }}</span>
              <span v-else-if="col.key === 'model_name'">{{ row.model_name || '—' }}</span>
              <span v-else-if="col.key === 'category'">{{ catLabel(row.category) }}</span>
              <span v-else-if="col.key === 'order_qty'">{{ fmt(row.order_qty) }}</span>
              <span v-else-if="col.key === 'reserved_qty'">{{ fmt(row.reserved_qty) }}</span>
              <span
                v-else-if="col.key === 'available_qty'"
                :class="{ 'qty-zero': !(row.available_qty > 0) }"
              >
                {{ fmt(row.available_qty) }}
              </span>
            </template>
          </el-table-column>

          <el-table-column
            v-for="d in dayColumns"
            :key="d"
            :label="dayLabel(d)"
            width="86"
            align="center"
            class-name="sp-day-col"
          >
            <template #default="{ row }">
              <el-input-number
                :model-value="Number(row.day_qty?.[d] || 0) || undefined"
                :min="0"
                :precision="0"
                :controls="false"
                size="small"
                class="sp-day-input"
                :class="dayCellClass(row, d)"
                :disabled="!canEdit || isDayLocked(row, d)"
                placeholder="—"
                @change="(v: number | undefined) => onDayChange(row, d, v)"
              />
            </template>
          </el-table-column>

          <template v-for="col in trailingVisibleCols" :key="`t-${col.key}`">
            <el-table-column
              :label="col.label"
              v-bind="colSizeProps(col.key, col.width)"
              fixed="right"
              :align="col.align || 'left'"
              :show-overflow-tooltip="col.tooltip"
            >
              <template #default="{ row }">
                <span
                  v-if="col.key === 'day_qty_sum'"
                  :class="{ 'sp-over': (row.day_qty_sum || 0) > (row.order_qty || 0) }"
                >
                  {{ fmt(row.day_qty_sum) }}
                </span>
                <span v-else-if="col.key === 'mo_nos'">{{ (row.mo_nos || []).join(', ') || '—' }}</span>
              </template>
            </el-table-column>
          </template>
        </el-table>
      </div>
    </div>

    <TableLayoutDialog
      v-model="layoutDialogOpen"
      :order="layoutOrder"
      :widths="layoutWidths"
      :visible="layoutVisible"
      :frozen="layoutFrozen"
      :order-labels="ORDER_LABELS"
      :default-order="DEFAULT_ORDER"
      :default-widths="DEFAULT_WIDTHS"
      @apply="applyLayout"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { usePagePerms } from '@/composables/usePagePerms'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { downloadExcel } from '@/utils/exportExcel'
import {
  confirmShipDay,
  fetchShipBoard,
  setShipDayQty,
  type ShipBoardRow,
} from '@/api/shipPlan'

const { canEdit, canAudit } = usePagePerms('plan-ship-plan')
const router = useRouter()

type ColDef = {
  key: string
  label: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
  trailing?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'customer_name', label: '客户', width: 120, tooltip: true },
  { key: 'order_model', label: '订单 / 料号', width: 168, tooltip: true },
  { key: 'model_name', label: '品名', width: 120, tooltip: true },
  { key: 'category', label: '类别', width: 70, align: 'center' },
  { key: 'order_qty', label: '订单数', width: 72, align: 'right' },
  { key: 'reserved_qty', label: '已排', width: 64, align: 'right' },
  { key: 'available_qty', label: '可排', width: 64, align: 'right' },
  { key: 'day_qty_sum', label: '合计', width: 72, align: 'right', trailing: true },
  { key: 'mo_nos', label: '加工单', width: 120, tooltip: true, trailing: true },
]
const colMeta = Object.fromEntries(COL_DEFS.map((c) => [c.key, c])) as Record<string, ColDef>
const DEFAULT_ORDER = COL_DEFS.map((c) => c.key)
const DEFAULT_WIDTHS = Object.fromEntries(COL_DEFS.map((c) => [c.key, c.width])) as Record<string, number>
const ORDER_LABELS = COL_DEFS.map((c) => ({ key: c.key, label: c.label }))
const TRAILING_KEYS = new Set(COL_DEFS.filter((c) => c.trailing).map((c) => c.key))

const {
  order: layoutOrder,
  widths: layoutWidths,
  visible: layoutVisible,
  frozen: layoutFrozen,
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'planning.ship-plan',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  defaultFrozen: { customer_name: true, order_model: true },
  flexKeys: ['customer_name', 'order_model', 'model_name', 'mo_nos'],
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value
    .map((k) => colMeta[k])
    .filter((c): c is ColDef => !!c && isColVisible(c.key) && !TRAILING_KEYS.has(c.key)),
)
const trailingVisibleCols = computed(() =>
  layoutOrder.value
    .map((k) => colMeta[k])
    .filter((c): c is ColDef => !!c && isColVisible(c.key) && TRAILING_KEYS.has(c.key)),
)

function todayStr() {
  return new Date().toISOString().slice(0, 10)
}
function addDays(ymd: string, n: number) {
  const d = new Date(`${ymd}T00:00:00`)
  d.setDate(d.getDate() + n)
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

const loading = ref(false)
const confirming = ref(false)
const rows = ref<ShipBoardRow[]>([])
const dayColumns = ref<string[]>([])
const anchorDate = ref(todayStr())
const dayCount = ref(7)
const category = ref('')
const keyword = ref('')

function fmt(v?: number | null) {
  if (v == null || Number.isNaN(Number(v))) return '—'
  const n = Number(v)
  return Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/\.?0+$/, '')
}
function catLabel(c: string) {
  if (c === 'board') return 'PCBA'
  if (c === 'finished') return '整机'
  if (c === 'mixed') return '混合'
  return c || '—'
}
function dayLabel(ymd: string) {
  const parts = ymd.split('-')
  const isToday = ymd === todayStr()
  return `${Number(parts[1])}/${Number(parts[2])}${isToday ? '*' : ''}`
}

const boardSummary = computed(() => {
  if (!rows.value.length) return null
  const planned = rows.value.reduce((s, r) => s + Number(r.day_qty_sum || 0), 0)
  const available = rows.value.reduce((s, r) => s + Number(r.available_qty || 0), 0)
  const today = todayStr()
  const todayPlan = rows.value.reduce((s, r) => s + Number(r.day_qty?.[today] || 0), 0)
  return { planned, available, todayPlan }
})

function isDayLocked(row: ShipBoardRow, day: string) {
  const meta = row.day_meta?.[day]
  const st = String(meta?.status || '')
  return st === 'confirmed' || st === 'done'
}

function dayCellClass(row: ShipBoardRow, day: string) {
  const meta = row.day_meta?.[day]
  const st = String(meta?.status || '')
  if (st === 'confirmed' || st === 'done') return 'is-confirmed'
  if (Number(row.day_qty?.[day] || 0) > 0) return 'has-qty'
  return ''
}

async function reload() {
  loading.value = true
  try {
    const res = await fetchShipBoard({
      from_date: anchorDate.value || todayStr(),
      days: dayCount.value,
      category: category.value || undefined,
      q: keyword.value.trim() || undefined,
    })
    rows.value = res.rows || []
    dayColumns.value = res.day_columns || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
    rows.value = []
    dayColumns.value = []
  } finally {
    loading.value = false
  }
}

function shiftDays(delta: number) {
  anchorDate.value = addDays(anchorDate.value || todayStr(), delta)
  void reload()
}

const daySaving = new Set<string>()
async function onDayChange(row: ShipBoardRow, day: string, qty: number | undefined) {
  const key = `${row.line_key}:${day}`
  if (daySaving.has(key) || !canEdit.value) return
  const next = Number(qty || 0)
  const prev = Number(row.day_qty?.[day] || 0)
  if (next === prev) return
  if (isDayLocked(row, day)) {
    ElMessage.warning('已确认/已完成的日格不可改，请先反审对应计划')
    await reload()
    return
  }
  daySaving.add(key)
  try {
    const res = await setShipDayQty({
      line_key: row.line_key,
      plan_date: day,
      qty: next,
    })
    const idx = rows.value.findIndex((r) => r.line_key === row.line_key)
    if (idx >= 0) {
      const cur = { ...rows.value[idx] }
      const day_qty = { ...(cur.day_qty || {}) }
      day_qty[day] = Number(res.day_qty ?? next)
      const day_meta = { ...(cur.day_meta || {}) }
      if (day_qty[day] > 0) {
        day_meta[day] = {
          ...(day_meta[day] || {}),
          plan_id: res.plan_id,
          status: 'draft',
        }
      } else {
        delete day_meta[day]
      }
      const day_qty_sum = Object.values(day_qty).reduce((s, v) => s + Number(v || 0), 0)
      // 乐观更新可排：差额回写
      const delta = next - prev
      const available_qty = Math.max(0, Number(cur.available_qty || 0) - delta)
      const reserved_qty = Math.max(0, Number(cur.reserved_qty || 0) + delta)
      rows.value[idx] = {
        ...cur,
        day_qty,
        day_meta,
        day_qty_sum,
        planned_in_range: day_qty_sum,
        available_qty,
        reserved_qty,
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
    await reload()
  } finally {
    daySaving.delete(key)
  }
}

async function confirmToday() {
  const day = todayStr()
  try {
    await ElMessageBox.confirm(`确认 ${day} 全部草稿发货计划？确认后下推销售出库。`, '确认今日', {
      type: 'warning',
    })
    confirming.value = true
    const res = await confirmShipDay(day)
    ElMessage.success(
      res.confirmed_count > 0
        ? `已确认 ${res.confirmed_count} 张计划`
        : '今日没有待确认的草稿',
    )
    await reload()
    if (res.confirmed_count > 0) {
      try {
        await ElMessageBox.confirm('是否前往销售出库？', '去销售出库', {
          type: 'success',
          confirmButtonText: '去销售出库',
          cancelButtonText: '稍后',
        })
        goShipToday()
      } catch {
        /* 稍后 */
      }
    }
  } catch (e) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(e instanceof Error ? e.message : '确认失败')
  } finally {
    confirming.value = false
  }
}

function goShipToday() {
  router.push({
    path: '/shipping/issues',
    query: { plan_date: todayStr() },
  })
}

function exportBoard() {
  if (!rows.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  const headers = [
    '序号',
    '客户',
    '订单号',
    '料号',
    '品名',
    '类别',
    '订单数',
    '已排',
    '可排',
    ...dayColumns.value,
    '合计',
  ]
  const data = rows.value.map((r, i) => [
    i + 1,
    r.customer_name || '',
    r.purchase_no || r.so_no || '',
    r.model_code || '',
    r.model_name || '',
    catLabel(r.category),
    Number(r.order_qty || 0),
    Number(r.reserved_qty || 0),
    Number(r.available_qty || 0),
    ...dayColumns.value.map((d) => Number(r.day_qty?.[d] || 0)),
    Number(r.day_qty_sum || 0),
  ])
  downloadExcel(
    `发货日排_${anchorDate.value}_${dayCount.value}天`,
    headers,
    data,
  )
  ElMessage.success(`已导出 ${rows.value.length} 行`)
}

watch([anchorDate, dayCount], () => {
  void reload()
})

usePageReload(reload)
reload()
</script>

<style scoped>
.sp-page {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
}
.sp-card {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  background: var(--erp-panel, #fff);
  border: 1px solid var(--erp-border, #e5e7eb);
  border-radius: 8px;
  padding: 12px 14px;
}
.sp-toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.sp-title h2 {
  margin: 0;
  font-size: 16px;
}
.sp-sub {
  display: block;
  margin-top: 2px;
  font-size: 12px;
  color: var(--erp-text-muted, #909399);
}
.sp-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.muted {
  color: var(--erp-text-muted, #909399);
  font-size: 12px;
}
.sp-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  margin: 0 0 8px;
  padding: 6px 10px;
  font-size: 13px;
  background: var(--erp-bg-soft, #f5f7fa);
  border-radius: 6px;
}
.sp-body {
  flex: 1;
  min-height: 200px;
}
.cell-stack {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.25;
}
.cell-stack .muted {
  font-size: 12px;
}
.qty-zero {
  color: var(--erp-text-muted, #909399);
}
.sp-over {
  color: #f56c6c;
  font-weight: 600;
}
.sp-day-input {
  width: 72px;
}
.sp-day-input :deep(.el-input__inner) {
  text-align: center;
  padding-left: 4px;
  padding-right: 4px;
}
.sp-day-input.has-qty :deep(.el-input__wrapper) {
  box-shadow: 0 0 0 1px #67c23a inset;
}
.sp-day-input.is-confirmed :deep(.el-input__wrapper) {
  background: #f0f9eb;
  box-shadow: 0 0 0 1px #95d475 inset;
}
</style>
