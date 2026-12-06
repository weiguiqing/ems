<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">PMC 智能体</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            销售订单<strong>确认后</strong>由本智能体连续推进（MRP → 确认计划 → 下推），直到人工卡点才停。
            看板列与销售订单一致，可左右横向滚动查看。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input
            v-model="q"
            clearable
            placeholder="单号/客户"
            style="width: 180px"
            @keyup.enter="onSearch"
            @clear="onClearSearch"
          />
          <el-select v-model="status" clearable placeholder="状态" style="width: 130px" @change="load">
            <el-option label="全部（确认后）" value="" />
            <el-option label="已确认" value="confirmed" />
            <el-option label="计划中" value="planning" />
            <el-option label="执行中" value="executing" />
            <el-option label="部分出货" value="partial_shipped" />
          </el-select>
          <el-button type="primary" :loading="loading" @click="onSearch">查询</el-button>
          <el-button :loading="loading" @click="load">刷新看板</el-button>
          <el-button type="warning" plain :loading="batching" :disabled="!runnableCount" @click="onBatch">
            推进本页可执行（{{ runnableCount }}）
          </el-button>
          <el-button type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <div v-if="board" class="summary">
          <el-tag type="danger">紧急 {{ board.counts.critical || 0 }}</el-tag>
          <el-tag type="warning">待推进 {{ board.counts.warning || 0 }}</el-tag>
          <el-tag>可代执行 {{ board.counts.executable || 0 }}</el-tag>
          <el-tag type="info">本页 {{ board.total }} 单 / {{ flatRows.length }} 行</el-tag>
        </div>

        <div class="pmc-board-scroll">
          <el-table
            v-loading="loading"
            :data="flatRows"
            border
            stripe
            size="small"
            row-key="_key"
            height="100%"
            class="pmc-board-table"
          >
            <el-table-column label="优先级" width="80" align="center" fixed="left">
              <template #default="{ row }">
                <el-tag :type="levelTag(row.item.level)" size="small" effect="plain">
                  {{ levelText(row.item.level) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" fixed="left" />
            <el-table-column v-if="canOps" label="操作" width="220" fixed="left">
              <template #default="{ row }">
                <el-button
                  v-if="row.item.stop_kind === 'executable'"
                  link
                  type="primary"
                  size="small"
                  :loading="acting === row.item.so_id"
                  @click="onRun(row.item)"
                >
                  连续推进
                </el-button>
                <el-button
                  v-else-if="navOf(row.item)"
                  link
                  type="warning"
                  size="small"
                  @click="goNav(row.item)"
                >
                  {{ row.item.primary_action?.label || '去处理' }}
                </el-button>
                <el-button link type="primary" size="small" @click="goFlow(row.item.so_id)">打开进度</el-button>
              </template>
            </el-table-column>
            <el-table-column label="齐套" width="100" align="center" fixed="left">
              <template #default="{ row }">
                <span v-if="row.item.kit_summary?.ai_kit_ratio != null">
                  {{ kitLabel(row.item.kit_summary) }}
                </span>
                <span v-else class="muted">—</span>
              </template>
            </el-table-column>

            <el-table-column
              v-for="col in visibleCols"
              :key="col.key"
              :label="col.label"
              v-bind="colSizeProps(col.key, col.width || col.minWidth || 100)"
              :fixed="colFixed(col.key)"
              :align="col.align || 'left'"
              show-overflow-tooltip
            >
              <template #default="{ row }">{{ colText(row, col.key) }}</template>
            </el-table-column>

            <el-table-column label="智能体判断" min-width="200" show-overflow-tooltip>
              <template #default="{ row }">{{ row.item.agent_message }}</template>
            </el-table-column>
            <el-table-column label="建议下一步" width="160" show-overflow-tooltip>
              <template #default="{ row }">{{ row.item.next_step_label || '—' }}</template>
            </el-table-column>
            <el-table-column label="报警" min-width="140" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="row.item.alerts?.length">
                  {{ row.item.alerts.map((a) => a.title).join('；') }}
                </span>
                <span v-else class="muted">—</span>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </div>
    </div>

    <TableLayoutDialog
      v-model="layoutDialogOpen"
      :order="layoutOrder"
      :widths="layoutWidths"
      :visible="layoutVisible"
      :frozen="layoutFrozen"
      :order-labels="SO_LAYOUT_LABELS"
      :default-order="SO_DEFAULT_ORDER"
      :default-widths="SO_DEFAULT_WIDTHS"
      @apply="applyLayout"
    />
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { fetchPmcBoard, pmcAgentRun, type PmcBoard, type PmcBoardItem, type PmcRunResult } from '@/api/pmcAgent'
import type { SalesOrder, SalesOrderLine } from '@/api/sales'
import { useTabsStore } from '@/stores/tabs'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
const { canOps } = usePagePerms('plan-pmc-schedule')


type FlatRow = {
  _key: string
  item: PmcBoardItem
  so: SalesOrder
  line: SalesOrderLine
}

type ColDef = {
  key: string
  label: string
  width?: number
  minWidth?: number
  align?: 'left' | 'center' | 'right'
}

/** 与销售订单列表 SO_COL_DEFS 对齐；列序/显隐/宽度跟账号保存 */
const SO_COLS: ColDef[] = [
  { key: 'so_no', label: 'PCBA订单号', width: 150 },
  { key: 'customer_name', label: '客户名称', minWidth: 130 },
  { key: 'customer_code', label: '客户代码', width: 100 },
  { key: 'delivery_date', label: '交期', width: 110 },
  { key: 'tax_method', label: '计税方式', width: 90 },
  { key: 'tax_rate', label: '税率%', width: 72, align: 'right' },
  { key: 'require_bom', label: '强制BOM', width: 72, align: 'center' },
  { key: 'goods_category', label: '货品类别', width: 90 },
  { key: 'material_code', label: '货品编号', minWidth: 110 },
  { key: 'material_name', label: '货品名称', minWidth: 120 },
  { key: 'spec', label: '货品规格', minWidth: 120 },
  { key: 'unit', label: '单位', width: 64 },
  { key: 'qty', label: '订单数量', width: 90, align: 'right' },
  { key: 'shipped_qty', label: '已送货数', width: 90, align: 'right' },
  { key: 'unshipped_qty', label: '未送货数', width: 90, align: 'right' },
  { key: 'shipped_total', label: '已送货累计数', width: 110, align: 'right' },
  { key: 'return_qty', label: '退货数', width: 90, align: 'right' },
  { key: 'unit_price', label: '成交单价', width: 90, align: 'right' },
  { key: 'engineering_fee', label: '工程费', width: 90, align: 'right' },
  { key: 'bom_no', label: 'BOM编号', width: 120 },
  { key: 'remark', label: '备注', minWidth: 100 },
  { key: 'status', label: '状态', width: 90 },
  { key: 'flow', label: '流程进度', width: 120 },
]
const colMeta = Object.fromEntries(SO_COLS.map((c) => [c.key, c])) as Record<string, ColDef>
const SO_DEFAULT_ORDER = SO_COLS.map((c) => c.key)
const SO_DEFAULT_WIDTHS = Object.fromEntries(
  SO_COLS.map((c) => [c.key, c.width || c.minWidth || 100]),
) as Record<string, number>
const SO_LAYOUT_LABELS = SO_COLS.map((c) => ({ key: c.key, label: c.label }))

const {
  order: layoutOrder,
  widths: layoutWidths,
  visible: layoutVisible,
  frozen: layoutFrozen,
  colWidth,
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'pmc.agent',
  defaultOrder: [...SO_DEFAULT_ORDER],
  defaultWidths: { ...SO_DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  confirmed: '已确认',
  planning: '计划中',
  executing: '执行中',
  partial_shipped: '部分出货',
  done: '已完成',
  closed: '已关闭',
  void: '作废',
}

const route = useRoute()
const router = useRouter()
const tabs = useTabsStore()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : 0
})
const loading = ref(false)
const acting = ref<number | null>(null)
const batching = ref(false)
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id'],
    seedFromSoId: true,
  })
const status = ref(String(route.query.status || ''))
const board = ref<PmcBoard | null>(null)

const flatRows = computed<FlatRow[]>(() => {
  const out: FlatRow[] = []
  for (const item of board.value?.items || []) {
    const so: SalesOrder = item.so || {
      id: item.so_id,
      so_no: item.so_no,
      order_kind: 'normal',
      customer_name: item.customer_name,
      customer_code: item.customer_code || '',
      delivery_date: item.due_date || '',
      status: item.status,
      status_name: item.status_name,
      lines: [],
    }
    const lines = so.lines?.length
      ? so.lines
      : [
          {
            goods_category: '',
            material_code: '',
            material_name: '',
            spec: '',
            qty: item.qty ?? 0,
            unit: 'PCS',
            unit_price: 0,
            engineering_fee: 0,
            shipped_qty: item.shipped_qty ?? 0,
            shipped_total: 0,
            return_qty: 0,
            bom_no: '',
          },
        ]
    lines.forEach((line, i) => {
      out.push({
        _key: `${item.so_id}-${line.id ?? i}`,
        item,
        so,
        line,
      })
    })
  }
  return out
})

const runnableCount = computed(() => {
  const seen = new Set<number>()
  for (const r of board.value?.items || []) {
    if (r.stop_kind === 'executable') seen.add(r.so_id)
  }
  return seen.size
})

function unshippedOf(line: SalesOrderLine) {
  const qn = Number(line.qty || 0)
  const s = Number(line.shipped_qty || 0)
  return Math.max(0, Math.round((qn - s) * 10000) / 10000)
}

function kitLabel(summary: { ai_kit_ratio?: number | string; ai_kit_missing_count?: number | string }) {
  const ratio = Number(summary.ai_kit_ratio)
  if (!Number.isFinite(ratio)) return '—'
  const pct = Math.round(ratio * 100)
  const miss = Number(summary.ai_kit_missing_count || 0)
  if (miss > 0) return `${pct}%·缺${miss}`
  return `${pct}%`
}

function colText(row: FlatRow, key: string) {
  const { so, line, item } = row
  switch (key) {
    case 'so_no':
      return so.so_no || item.so_no || '—'
    case 'customer_name':
      return so.customer_name || item.customer_name || '—'
    case 'customer_code':
      return so.customer_code || item.customer_code || '—'
    case 'delivery_date':
      return so.delivery_date || item.due_date || '—'
    case 'tax_method':
      return so.tax_method || '—'
    case 'tax_rate':
      return line.tax_rate ?? so.tax_rate ?? 0
    case 'require_bom':
      return so.require_bom ? '是' : '否'
    case 'goods_category':
      return line.goods_category || '—'
    case 'material_code':
      return line.material_code || '—'
    case 'material_name':
      return line.material_name || '—'
    case 'spec':
      return line.spec || '—'
    case 'unit':
      return line.unit || '—'
    case 'qty':
      return line.qty ?? 0
    case 'shipped_qty':
      return line.shipped_qty ?? 0
    case 'unshipped_qty':
      return unshippedOf(line)
    case 'shipped_total':
      return line.shipped_total ?? 0
    case 'return_qty':
      return line.return_qty ?? 0
    case 'unit_price':
      return line.unit_price ?? 0
    case 'engineering_fee':
      return line.engineering_fee ?? 0
    case 'bom_no':
      return line.bom_no || '—'
    case 'remark':
      return so.remark || '—'
    case 'status':
      return item.status_name || so.status_name || STATUS_LABEL[so.status] || so.status || '—'
    case 'flow':
      return item.next_step_label || '—'
    default:
      return '—'
  }
}

function summarizeRun(r: PmcRunResult) {
  const done = (r.steps || []).map((s) => s.label).join(' → ')
  const head = done ? `已执行：${done}` : '未执行自动步骤'
  return `${r.so_no || ''} ${head}；停在：${r.stop_reason || '—'}`
}

function levelTag(lv: string) {
  if (lv === 'critical') return 'danger'
  if (lv === 'warning') return 'warning'
  return 'info'
}

function levelText(lv: string) {
  if (lv === 'critical') return '紧急'
  if (lv === 'warning') return '推进'
  return '关注'
}

function navOf(item: PmcBoardItem): string {
  const n = item.primary_action?.navigate
  return typeof n === 'string' ? n.trim() : ''
}

function goNav(item: PmcBoardItem) {
  const nav = navOf(item)
  if (!nav) {
    goFlow(item.so_id)
    return
  }
  const title = item.primary_action?.label || '去处理'
  // 已有查询串则直达；否则补 so_id / q，避免落到无上下文列表
  if (nav.includes('?') || nav.includes('so_id=') || nav.includes('id=')) {
    tabs.openTab(nav, title)
    router.push(nav)
    return
  }
  const parts = [
    item.so_id ? `so_id=${item.so_id}` : '',
    item.so_no ? `q=${encodeURIComponent(item.so_no)}` : '',
  ].filter(Boolean)
  const path = parts.length ? `${nav.split('?')[0]}?${parts.join('&')}` : nav
  tabs.openTab(path, title)
  router.push(path)
}

function goFlow(soId: number) {
  const path = `/orders?so_id=${soId}&open=flow`
  tabs.openTab(path, '流程')
  router.push(path)
}

async function onSearch() {
  await syncRouteFromInput()
  await load()
}

async function onClearSearch() {
  q.value = ''
  await syncRouteFromInput()
  await load()
}

async function load(opts?: { quiet?: boolean }) {
  await ensureInitialSeed()
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    board.value = await fetchPmcBoard({
      q: q.value || undefined,
      status: status.value || undefined,
      limit: 40,
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

watch(
  () => [route.query.q, route.query.so_id, route.query.status],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    if (route.query.status != null) status.value = String(route.query.status)
    void load()
  },
)

async function onRun(row: PmcBoardItem) {
  try {
    await ElMessageBox.confirm(
      `PMC 智能体将连续推进 ${row.so_no}：MRP → 确认计划 → 下推，直到人工卡点。`,
      '连续推进',
      { type: 'warning', confirmButtonText: '开始推进', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  acting.value = row.so_id
  try {
    const r = await pmcAgentRun(row.so_id)
    if (r.stopped === 'error') ElMessage.error(summarizeRun(r))
    else ElMessage.success(summarizeRun(r))
    await load()
    const nav =
      (r.navigate || '').trim() ||
      navOf((board.value?.items || []).find((x) => x.so_id === row.so_id) || row)
    if (r.stopped !== 'error' && nav) {
      try {
        await ElMessageBox.confirm(
          `${summarizeRun(r)}\n\n下一步：${r.next_action_label || r.stop_reason || '去处理'}`,
          '人工卡点',
          { type: 'success', confirmButtonText: r.next_action_label || '去处理', cancelButtonText: '稍后' },
        )
        tabs.openTab(nav, r.next_action_label || '去处理')
        router.push(nav)
      } catch {
        /* 稍后 */
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '推进失败')
  } finally {
    acting.value = null
  }
}

async function onBatch() {
  const rows = (board.value?.items || []).filter((r) => r.stop_kind === 'executable')
  if (!rows.length) return
  try {
    await ElMessageBox.confirm(
      `将对本页 ${rows.length} 张可执行订单连续推进到人工卡点。`,
      '批量连续推进',
      { type: 'warning', confirmButtonText: '开始', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  batching.value = true
  let ok = 0
  let fail = 0
  try {
    for (const row of rows) {
      acting.value = row.so_id
      try {
        const r = await pmcAgentRun(row.so_id)
        if (r.stopped === 'error') fail += 1
        else ok += 1
      } catch {
        fail += 1
      }
    }
    ElMessage.success(`批量完成：成功 ${ok}，失败 ${fail}`)
    await load()
  } finally {
    acting.value = null
    batching.value = false
  }
}

usePageReload(load)
</script>

<style scoped>
.summary {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.muted {
  color: var(--erp-text-muted);
}
.pmc-board-scroll {
  width: 100%;
  overflow-x: auto;
}
.pmc-board-table {
  min-width: 2200px;
}
</style>
