<template>
  <div class="pmc-pool-panel" :class="{ 'pmc-pool-panel--page': pageMode }">
    <div class="pool-head pool-head--left">
      <div class="pool-head-left">
        <strong v-if="showTitle">待排池</strong>
        <span class="muted">{{ pool.length }} 行 · 已选 {{ selectedRows.length }}</span>
      </div>
      <div class="pool-head-actions">
        <el-input
          v-model="keyword"
          class="pool-search"
          size="small"
          clearable
          placeholder="搜订单/客户工单/料号"
          style="width: 360px"
          @keyup.enter="reload"
        />
        <el-button size="small" :loading="loading" @click="reload">查询</el-button>
        <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
          列设置
        </el-button>
        <el-button
          v-if="canEdit"
          size="small"
          type="primary"
          :loading="batchRunning"
          :disabled="!selectedRows.length"
          @click="runBatchKit"
        >
          批量运算
        </el-button>
        <el-button
          v-if="canPoolDelete && canDelete"
          size="small"
          type="danger"
          plain
          :loading="deleting"
          :disabled="!selectedRows.length"
          title="彻底删除整张销售订单及全链路数据，不可恢复"
          @click="runBatchDelete"
        >
          删除
        </el-button>
        <el-button v-if="pageMode" size="small" type="success" plain @click="goSchedule">
          下一步：指挥台
        </el-button>
      </div>
    </div>

    <div class="pool-scroll" v-loading="poolLoading || batchRunning">
      <el-table
        ref="tableRef"
        :data="pool"
        size="small"
        border
        stripe
        height="100%"
        row-key="so_line_id"
        highlight-current-row
        empty-text="无可排订单行"
        @selection-change="onSelectionChange"
        @row-dblclick="openAssign"
      >
        <el-table-column type="selection" width="42" fixed="left" reserve-selection />
        <el-table-column type="index" label="序号" width="56" fixed="left" align="center" />
        <el-table-column
          v-for="col in visibleCols"
          :key="col.key"
          :prop="col.prop"
          :label="col.label"
          v-bind="colSizeProps(col.key, col.width)"
          :fixed="colFixed(col.key) || col.fixed"
          :align="col.align || 'left'"
          :show-overflow-tooltip="col.tooltip !== false"
        >
          <template #default="{ row }">
            <span v-if="col.key === 'due_date'" :class="{ 'due-late': isOverdue(row.due_date) }">
              {{ row.due_date || '—' }}
            </span>
            <span v-else-if="col.key === 'external_po_no'">
              {{ row.external_po_no || row.so_no || '—' }}
            </span>
            <span v-else-if="col.key === 'customer_wo_no'">
              {{ row.customer_wo_no || '—' }}
            </span>
            <el-tag v-else-if="col.key === 'lock'" :type="lockTag(row)" size="small" effect="plain">
              {{ lockLabel(row) }}
            </el-tag>
            <el-tag v-else-if="col.key === 'kit'" :type="kitTag(row)" size="small" effect="plain">
              {{ kitLabel(row) }}
            </el-tag>
            <el-tag
              v-else-if="col.key === 'released'"
              :type="row.released ? 'success' : 'info'"
              size="small"
              effect="plain"
            >
              {{ row.released ? '已下达' : '未下达' }}
            </el-tag>
            <span v-else-if="col.key === 'plan_no'">
              {{ row.released ? row.plan_no || row.mo_no || '—' : '—' }}
            </span>
            <span v-else>{{ col.prop ? (row as any)[col.prop] : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canOps" label="操作" width="210" fixed="right" align="center">
          <template #default="{ row }">
            <el-button
              v-if="canView && row.so_id"
              type="primary"
              link
              size="small"
              @click.stop="openKit(row)"
            >
              明细
            </el-button>
            <el-button
              v-if="canEdit && row.so_id && !row.locked"
              type="primary"
              link
              size="small"
              @click.stop="openKitCompute(row)"
            >
              运算
            </el-button>
            <el-button
              v-if="canUnaudit && row.locked && row.so_id && row.so_line_id"
              type="warning"
              link
              size="small"
              :loading="lockingKey === lockKey(row)"
              @click.stop="onUnlock(row)"
            >
              解锁
            </el-button>
            <el-button
              v-if="canEdit"
              type="primary"
              link
              size="small"
              @click.stop="openAssign(row)"
            >
              排线
            </el-button>
            <el-button
              v-if="canPoolDelete && canDelete && row.so_id"
              type="danger"
              link
              size="small"
              :loading="deletingKey === String(row.so_id)"
              @click.stop="onDeleteOne(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog
      v-model="assignOpen"
      title="挂线排产（SMT / DIP / 组装）"
      width="720px"
      class="pmc-assign-dialog"
      destroy-on-close
    >
      <el-form label-width="168px" size="default" class="pmc-assign-form">
        <el-form-item label="订单">
          <span>{{ assignForm.external_po_no || assignForm.so_no }} / {{ assignForm.material_code }}</span>
        </el-form-item>
        <el-form-item label="数量 / 交期">
          <span>{{ assignForm.order_qty }} · {{ assignForm.due_date || '—' }}</span>
        </el-form-item>
        <p class="assign-hint">
          纯插件不贴片：SMT 留空，只选 DIP。纯贴片则只选 SMT。整机组装可选组装1/2/3线。至少填一段。
          双面板可分填 SMT 标产 T/B；只填一面也可。工程标准工时带出 DIP 标产与人数；SMT 标产按同料号历史带出，均可改。
        </p>
        <p v-if="uphHint" class="assign-uph-hint">{{ uphHint }}</p>
        <el-form-item label="SMT 线体">
          <el-select
            v-model="assignForm.smt_line_no"
            filterable
            allow-create
            default-first-option
            clearable
            placeholder="纯插件可留空"
            style="width: 100%"
          >
            <el-option
              v-for="l in smtLineOptions"
              :key="l.line_no"
              :label="l.line_name ? `${l.line_no}（${l.line_name}）` : l.line_no"
              :value="l.line_no"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="DIP 线体">
          <el-select
            v-model="assignForm.dip_line_no"
            filterable
            allow-create
            default-first-option
            clearable
            placeholder="纯贴片可留空"
            style="width: 100%"
          >
            <el-option
              v-for="l in dipLineOptions"
              :key="l.line_no"
              :label="l.line_name ? `${l.line_no}（${l.line_name}）` : l.line_no"
              :value="l.line_no"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="组装线体">
          <el-select
            v-model="assignForm.assy_line_no"
            filterable
            allow-create
            default-first-option
            clearable
            placeholder="无需组装可留空"
            style="width: 100%"
          >
            <el-option
              v-for="l in assyLineOptions"
              :key="l.line_no"
              :label="l.line_name ? `${l.line_no}（${l.line_name}）` : l.line_no"
              :value="l.line_no"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="领料日">
          <el-date-picker v-model="assignForm.pick_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="SMT 标产 T/H">
          <el-input-number
            v-model="assignForm.smt_std_uph_t"
            :min="0"
            :controls="false"
            :disabled="!assignForm.smt_line_no"
            placeholder="Top"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item label="SMT 标产 B/H">
          <el-input-number
            v-model="assignForm.smt_std_uph_b"
            :min="0"
            :controls="false"
            :disabled="!assignForm.smt_line_no"
            placeholder="Bottom"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item label="DIP 标产/H">
          <el-input-number
            v-model="assignForm.dip_std_uph"
            :min="0"
            :controls="false"
            :disabled="!assignForm.dip_line_no"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item label="标准人数">
          <el-input-number
            v-model="assignForm.total_heads"
            :min="0"
            :controls="false"
            placeholder="工程标准工时"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item :label="`SMT 今日计划 ${todayStr().slice(5)}`">
          <el-input-number
            v-model="assignForm.smt_day_qty"
            :min="0"
            :controls="false"
            :disabled="!assignForm.smt_line_no"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item :label="`DIP 今日计划 ${todayStr().slice(5)}`">
          <el-input-number
            v-model="assignForm.dip_day_qty"
            :min="0"
            :controls="false"
            :disabled="!assignForm.dip_line_no"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item label="组装标产/H">
          <el-input-number
            v-model="assignForm.assy_std_uph"
            :min="0"
            :controls="false"
            :disabled="!assignForm.assy_line_no"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item :label="`组装今日计划 ${todayStr().slice(5)}`">
          <el-input-number
            v-model="assignForm.assy_day_qty"
            :min="0"
            :controls="false"
            :disabled="!assignForm.assy_line_no"
            style="width: 200px"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="assignOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="doAssign">确认挂线</el-button>
      </template>
    </el-dialog>

    <OrderKitDrawer
      v-model="kitOpen"
      :so-id="kitSoId"
      :so-no="kitSoNo"
      :so-line-ids="kitSoLineIds"
      :initial-result="kitInitialResult"
      @updated="onKitUpdated"
    />

    <el-dialog
      v-model="batchResultOpen"
      title="批量运算结果"
      width="92vw"
      top="4vh"
      destroy-on-close
      append-to-body
      class="pmc-batch-kit-dialog"
    >
      <div class="batch-kit-bar">
        <el-tag size="small" type="info" effect="plain">订单 {{ batchResult?.order_count || 0 }}</el-tag>
        <el-tag size="small" type="info" effect="plain" title="本次批量运算的成品机型数">
          共运算 {{ batchResult?.line_count || 0 }} 款
        </el-tag>
        <el-tag size="small" type="success" effect="plain" title="其中物料齐套的成品机型数">
          齐料 {{ batchResult?.ready_count ?? 0 }} 款
        </el-tag>
        <el-tag size="small" type="danger" effect="plain">缺料项 {{ batchKitShortCount }}</el-tag>
        <span v-if="batchResult?.run_at" class="muted">
          {{ String(batchResult.run_at).replace('T', ' ').slice(0, 19) }}
        </span>
        <div style="flex: 1" />
        <el-radio-group v-model="batchKitFilter" size="small">
          <el-radio-button value="short">仅缺料</el-radio-button>
          <el-radio-button value="all">全部</el-radio-button>
        </el-radio-group>
        <el-button
          v-if="canExport"
          type="primary"
          size="small"
          :disabled="!batchKitFlatRows.length"
          @click="exportBatchKitResult"
        >
          导出明细
        </el-button>
      </div>
      <el-empty
        v-if="!batchKitFlatRows.length"
        :description="batchKitFilter === 'short' ? '本次无缺料项' : '暂无运算明细'"
      />
      <el-table
        v-else
        :data="batchKitShownRows"
        size="small"
        border
        stripe
        max-height="62vh"
        empty-text="无明细"
      >
        <el-table-column prop="so_no" label="销售单" width="140" show-overflow-tooltip />
        <el-table-column prop="fg_code" label="成品料号" width="130" show-overflow-tooltip />
        <el-table-column prop="fg_name" label="成品名称" min-width="120" show-overflow-tooltip />
        <el-table-column prop="material_code" label="元件料号" width="130" show-overflow-tooltip />
        <el-table-column prop="material_name" label="元件名称" min-width="140" show-overflow-tooltip />
        <el-table-column prop="qty_per" label="单位用量" width="80" align="right" />
        <el-table-column prop="required_qty" label="需求" width="80" align="right" />
        <el-table-column prop="available_qty" label="可用" width="80" align="right" />
        <el-table-column prop="stock_location_label" label="所在仓" min-width="160" show-overflow-tooltip />
        <el-table-column prop="issued_qty" label="已领" width="72" align="right" />
        <el-table-column prop="shortage_qty" label="缺料" width="80" align="right">
          <template #default="{ row }">
            <span :class="{ 'kit-short-qty': Number(row.shortage_qty) > 0 }">{{ row.shortage_qty }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="72" align="center">
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="Number(row.shortage_qty) > 0 ? 'danger' : 'success'"
              effect="plain"
            >
              {{ Number(row.shortage_qty) > 0 ? '缺料' : '够料' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="process" label="工序" width="80" show-overflow-tooltip />
      </el-table>
      <template #footer>
        <el-button @click="batchResultOpen = false">关闭</el-button>
        <el-button
          v-if="canExport"
          type="primary"
          :disabled="!batchKitFlatRows.length"
          @click="exportBatchKitResult"
        >
          导出明细
        </el-button>
        <el-button
          type="warning"
          :disabled="!batchResult?.items?.length"
          @click="batchLockOpen = true"
        >
          批量锁料
        </el-button>
      </template>
    </el-dialog>

    <BatchKitLockPriorityDialog
      v-model="batchLockOpen"
      :result="batchResult"
      @done="onBatchLockDone"
    />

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
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePageReload } from '@/composables/usePageReload'
import { usePagePerms } from '@/composables/usePagePerms'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage, ElMessageBox } from 'element-plus'

const { canView, canEdit, canDelete, canUnaudit, canExport, canOps } = usePagePerms('plan-pmc-pool')
import OrderKitDrawer from '@/components/orders/OrderKitDrawer.vue'
import BatchKitLockPriorityDialog from '@/components/orders/BatchKitLockPriorityDialog.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { downloadExcel } from '@/utils/exportExcel'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  fetchPmcMeta,
  fetchPmcPool,
  fetchPmcSuggestUph,
  pmcAssign,
  pmcPoolDelete,
  pmcUnlockLine,
  runMcKitting,
  type McKittingResult,
  type PmcKitLock,
  type PmcLineOpt,
  type PmcMeta,
  type PmcPoolItem,
} from '@/api/planning'

type BatchKitFlatRow = {
  so_no: string
  customer_name: string
  fg_code: string
  fg_name: string
  due_date: string
  material_code: string
  material_name: string
  qty_per: number
  required_qty: number
  available_qty: number
  stock_location_label: string
  issued_qty: number
  shortage_qty: number
  process: string
}

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
  fixed?: boolean | 'left' | 'right'
}

const COL_DEFS: ColDef[] = [
  { key: 'due_date', label: '交期', prop: 'due_date', width: 100 },
  { key: 'customer_code', label: '客户', prop: 'customer_code', width: 80 },
  { key: 'external_po_no', label: '客户订单号', prop: 'external_po_no', width: 150 },
  { key: 'customer_wo_no', label: '客户工单号', prop: 'customer_wo_no', width: 150 },
  { key: 'material_code', label: '料号', prop: 'material_code', width: 130 },
  { key: 'material_name', label: '品名', prop: 'material_name', width: 160 },
  { key: 'order_qty', label: '数量', prop: 'order_qty', width: 80, align: 'right', tooltip: false },
  { key: 'lock', label: '锁料', width: 88, align: 'center', tooltip: false },
  { key: 'kit', label: '齐套', width: 88, align: 'center', tooltip: false },
  { key: 'released', label: '是否下达', width: 96, align: 'center', tooltip: false },
  { key: 'plan_no', label: '计划号', prop: 'plan_no', width: 130 },
]
const colMeta = Object.fromEntries(COL_DEFS.map((c) => [c.key, c])) as Record<string, ColDef>
const DEFAULT_ORDER = COL_DEFS.map((c) => c.key)
const DEFAULT_WIDTHS = Object.fromEntries(COL_DEFS.map((c) => [c.key, c.width])) as Record<string, number>
const ORDER_LABELS = COL_DEFS.map((c) => ({ key: c.key, label: c.label }))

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
  tableKey: 'planning.pmc-pool',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const props = withDefaults(
  defineProps<{
    /** 独立页：显示标题、去指挥台按钮，排线后可跳转 */
    pageMode?: boolean
    showTitle?: boolean
  }>(),
  { pageMode: false, showTitle: true },
)

const emit = defineEmits<{
  assigned: []
  updated: []
}>()

const route = useRoute()
const router = useRouter()

const loading = ref(false)
const poolLoading = ref(false)
const saving = ref(false)
const lockingKey = ref('')
const keyword = ref('')
const pool = ref<PmcPoolItem[]>([])
const meta = ref<PmcMeta | null>(null)
const tableRef = ref<{ clearSelection?: () => void } | null>(null)
const selectedRows = ref<PmcPoolItem[]>([])
const batchRunning = ref(false)
const deleting = ref(false)
const deletingKey = ref('')
const batchResultOpen = ref(false)
const batchResult = ref<McKittingResult | null>(null)
const batchKitFilter = ref<'all' | 'short'>('short')
const batchLockOpen = ref(false)

function uniqueSoIds(rows: PmcPoolItem[]) {
  const seen = new Set<number>()
  const ids: number[] = []
  for (const r of rows) {
    const id = Number(r.so_id || 0)
    if (id <= 0 || seen.has(id)) continue
    seen.add(id)
    ids.push(id)
  }
  return ids
}

function deleteConfirmText(rows: PmcPoolItem[], soIds: number[]) {
  const labels = [
    ...new Set(
      rows
        .filter((r) => soIds.includes(Number(r.so_id || 0)))
        .map((r) => String(r.external_po_no || r.so_no || r.so_id || '').trim())
        .filter(Boolean),
    ),
  ].slice(0, 8)
  const more = soIds.length > labels.length ? ` 等 ${soIds.length} 单` : ''
  return (
    `确认彻底删除 ${soIds.length} 张销售订单？\n` +
    `${labels.join('、')}${more}\n\n` +
    `将清除：销售订单、待排/排产、加工单、过板扫码、锁料齐套、发货出入库、清尾待办等全链路数据。\n` +
    `此操作不可恢复。`
  )
}

async function doDeleteSoIds(soIds: number[], rows: PmcPoolItem[]) {
  if (!soIds.length) {
    ElMessage.warning('请勾选要删除的订单')
    return
  }
  try {
    await ElMessageBox.confirm(deleteConfirmText(rows, soIds), '彻底删除订单', {
      type: 'warning',
      confirmButtonText: '彻底删除',
      cancelButtonText: '取消',
      distinguishCancelAndClose: true,
    })
  } catch {
    return
  }
  deleting.value = true
  if (soIds.length === 1) deletingKey.value = String(soIds[0])
  try {
    const r = await pmcPoolDelete(soIds)
    if (r.failed_count > 0) {
      const err = (r.failed || []).map((x) => x.error).filter(Boolean).slice(0, 2).join('；')
      ElMessage.warning(`${r.message || '部分失败'}${err ? `：${err}` : ''}`)
    } else {
      ElMessage.success(r.message || `已彻底删除 ${r.deleted_count} 单`)
    }
    tableRef.value?.clearSelection?.()
    selectedRows.value = []
    await loadPool()
    emit('updated')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    deleting.value = false
    deletingKey.value = ''
  }
}

async function onDeleteOne(row: PmcPoolItem) {
  const id = Number(row.so_id || 0)
  if (id <= 0) return
  await doDeleteSoIds([id], [row])
}

async function runBatchDelete() {
  const picked = selectedRows.value.filter((r) => Number(r.so_id || 0) > 0)
  const soIds = uniqueSoIds(picked)
  await doDeleteSoIds(soIds, picked)
}

async function onBatchLockDone() {
  batchResultOpen.value = false
  await loadPool()
  emit('updated')
}

const kitOpen = ref(false)
const kitSoId = ref(0)
const kitSoNo = ref('')
const kitSoLineIds = ref<number[]>([])
const kitInitialResult = ref<McKittingResult | null>(null)

function onSelectionChange(rows: PmcPoolItem[]) {
  selectedRows.value = rows || []
}

const batchKitFlatRows = computed((): BatchKitFlatRow[] => {
  const items = batchResult.value?.items || []
  const out: BatchKitFlatRow[] = []
  for (const row of items) {
    for (const c of row.components || []) {
      out.push({
        so_no: row.so_no || '',
        customer_name: row.customer_name || '',
        fg_code: row.material_code || '',
        fg_name: row.material_name || '',
        due_date: row.due_date || '',
        material_code: c.material_code || '',
        material_name: c.material_name || '',
        qty_per: Number(c.qty_per) || 0,
        required_qty: Number(c.required_qty) || 0,
        available_qty: Number(c.available_qty) || 0,
        stock_location_label: c.stock_location_label || '',
        issued_qty: Number(c.issued_qty) || 0,
        shortage_qty: Number(c.shortage_qty) || 0,
        process: c.process || '',
      })
    }
  }
  return out
})

const batchKitShownRows = computed(() => {
  if (batchKitFilter.value === 'short') {
    return batchKitFlatRows.value.filter((r) => Number(r.shortage_qty) > 0)
  }
  return batchKitFlatRows.value
})

const batchKitShortCount = computed(
  () => batchKitFlatRows.value.filter((r) => Number(r.shortage_qty) > 0).length,
)

function exportBatchKitResult() {
  const rows = batchKitShownRows.value
  if (!rows.length) {
    ElMessage.warning(batchKitFilter.value === 'short' ? '当前无缺料可导出' : '没有可导出的运算明细')
    return
  }
  const stamp = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  const name = `齐套运算明细_${stamp.getFullYear()}${p(stamp.getMonth() + 1)}${p(stamp.getDate())}_${p(stamp.getHours())}${p(stamp.getMinutes())}`
  downloadExcel(
    name,
    [
      '销售单号',
      '客户',
      '成品料号',
      '成品名称',
      '交期',
      '元件料号',
      '元件名称',
      '单位用量',
      '需求',
      '可用库存',
      '所在仓',
      '已领',
      '缺料',
      '状态',
      '工序',
    ],
    rows.map((r) => [
      r.so_no,
      r.customer_name,
      r.fg_code,
      r.fg_name,
      r.due_date,
      r.material_code,
      r.material_name,
      r.qty_per,
      r.required_qty,
      r.available_qty,
      r.stock_location_label,
      r.issued_qty,
      r.shortage_qty,
      Number(r.shortage_qty) > 0 ? '缺料' : '够料',
      r.process,
    ]),
    '齐套运算明细',
  )
  ElMessage.success(`已导出 ${rows.length} 行`)
}

const assignOpen = ref(false)
const assignForm = reactive({
  so_id: 0 as number | null,
  so_line_id: 0,
  so_no: '',
  external_po_no: '',
  material_code: '',
  order_qty: 0,
  due_date: '',
  smt_line_no: '',
  dip_line_no: '',
  assy_line_no: '',
  pick_date: todayStr(),
  smt_std_uph_t: undefined as number | undefined,
  smt_std_uph_b: undefined as number | undefined,
  dip_std_uph: undefined as number | undefined,
  assy_std_uph: undefined as number | undefined,
  total_heads: undefined as number | undefined,
  smt_day_qty: undefined as number | undefined,
  dip_day_qty: undefined as number | undefined,
  assy_day_qty: undefined as number | undefined,
})

const smtLineOptions = computed<PmcLineOpt[]>(() => meta.value?.smt_lines || [])
const dipLineOptions = computed<PmcLineOpt[]>(() => meta.value?.dip_lines || [])
const assyLineOptions = computed<PmcLineOpt[]>(() => meta.value?.assy_lines || [])
const canPoolDelete = computed(() => !!meta.value?.can_pool_delete)

function todayStr() {
  const d = new Date()
  const m = `${d.getMonth() + 1}`.padStart(2, '0')
  const day = `${d.getDate()}`.padStart(2, '0')
  return `${d.getFullYear()}-${m}-${day}`
}

function isOverdue(due: string) {
  if (!due || due.length < 10) return false
  return due.slice(0, 10) < todayStr()
}

function lockKey(row: { so_id?: number | null; so_line_id?: number | null }) {
  return `${row.so_id || 0}:${row.so_line_id || 0}`
}

function lockLabel(row: PmcKitLock) {
  if (row.locked) return row.material_lock_status_label || '已锁'
  return '未锁'
}
function lockTag(row: PmcKitLock) {
  return row.locked ? 'success' : 'info'
}
function kitLabel(row: PmcKitLock & { material_status?: string }) {
  if (row.mc_kit_status_label) return row.mc_kit_status_label
  if (row.locked) return '已锁'
  return '未运算'
}
function kitTag(row: PmcKitLock) {
  const st = (row.mc_kit_status || '').trim()
  if (st === 'ready') return 'success'
  if (st === 'partial') return 'warning'
  if (st === 'shortage' || st === 'short') return 'danger'
  return 'info'
}

function openKit(
  row: {
    so_id?: number | null
    so_line_id?: number | null
    so_no?: string
    external_po_no?: string
  },
  initial?: McKittingResult | null,
) {
  const sid = Number(row.so_id || 0)
  if (!sid) {
    ElMessage.warning('未关联销售订单，无法打开齐套明细')
    return
  }
  kitSoId.value = sid
  kitSoNo.value = String(row.external_po_no || row.so_no || '')
  const lineId = Number(row.so_line_id || 0)
  kitSoLineIds.value = lineId > 0 ? [lineId] : []
  kitInitialResult.value = initial || null
  kitOpen.value = true
}

function openKitCompute(row: {
  so_id?: number | null
  so_line_id?: number | null
  so_no?: string
  external_po_no?: string
  locked?: boolean
}) {
  if (row.locked) {
    ElMessage.warning('已锁料，请先解锁再运算')
    return
  }
  kitInitialResult.value = null
  openKit(row)
}

function applyKitResultToPool(result: McKittingResult | null) {
  if (!result?.items?.length) return
  for (const row of pool.value) {
    const lid = Number(row.so_line_id || 0)
    const sid = Number(row.so_id || 0)
    const code = String(row.material_code || '').trim()
    const hit =
      result.items.find(
        (it) =>
          (lid > 0 && Number(it.line_id) === lid) ||
          (sid > 0 &&
            Number(it.so_id) === sid &&
            code &&
            String(it.material_code || '').trim() === code),
      ) || undefined
    if (!hit) continue
    row.mc_kit_status = hit.kitting_status
    row.mc_kit_status_label = hit.kitting_status_label
    row.material_lock_status = hit.material_lock_status || row.material_lock_status
    row.material_lock_status_label =
      hit.material_lock_status_label || row.material_lock_status_label
    row.material_lock_no = hit.material_lock_no || row.material_lock_no
    row.locked = Boolean(
      hit.material_lock_status === 'locked' ||
        hit.material_lock_id ||
        row.locked,
    )
  }
}

async function runBatchKit() {
  const picked = selectedRows.value.filter((r) => Number(r.so_id || 0) > 0)
  if (!picked.length) {
    ElMessage.warning('请先勾选要运算的行')
    return
  }
  const locked = picked.filter((r) => r.locked)
  const toRun = picked.filter((r) => !r.locked)
  if (!toRun.length) {
    ElMessage.warning('勾选行均已锁料，请先解锁再运算')
    return
  }
  if (locked.length) {
    ElMessage.warning(`已跳过 ${locked.length} 行已锁料`)
  }
  const soLineIds = [
    ...new Set(toRun.map((r) => Number(r.so_line_id || 0)).filter((n) => n > 0)),
  ]
  const soIds = [...new Set(toRun.map((r) => Number(r.so_id || 0)).filter((n) => n > 0))]
  batchRunning.value = true
  try {
    const result = await runMcKitting({
      so_ids: soIds,
      so_line_ids: soLineIds.length ? soLineIds : undefined,
    })
    applyKitResultToPool(result)
    batchResult.value = result
    batchKitFilter.value = 'short'
    const n = Number(result.line_count || soLineIds.length || toRun.length) || 0
    const ready = Number(result.ready_count || 0) || 0
    const msg = result.cached
      ? `命中缓存：共运算 ${n} 款，齐料 ${ready} 款`
      : `运算完成：共运算 ${n} 款，齐料 ${ready} 款`
    ElMessage.success(msg)
    if (result.truncated) {
      ElMessage.warning(`已按上限 ${result.order_cap || 40} 张单截断，请缩小勾选`)
    }
    if (soIds.length === 1) {
      const first = toRun[0]
      kitSoId.value = soIds[0]
      kitSoNo.value = String(first.external_po_no || first.so_no || '')
      kitSoLineIds.value = soLineIds
      kitInitialResult.value = result
      kitOpen.value = true
    } else {
      batchResultOpen.value = true
    }
    emit('updated')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '批量运算失败')
  } finally {
    batchRunning.value = false
  }
}

async function onKitUpdated() {
  kitInitialResult.value = null
  await loadPool()
  emit('updated')
}

async function loadMeta() {
  if (!meta.value) meta.value = await fetchPmcMeta()
}

async function loadPool() {
  poolLoading.value = true
  try {
    const res = await fetchPmcPool(keyword.value.trim(), 500)
    pool.value = res.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '待排池加载失败')
  } finally {
    poolLoading.value = false
  }
}

async function reload() {
  loading.value = true
  try {
    await loadMeta()
    await loadPool()
  } finally {
    loading.value = false
  }
}

function goSchedule() {
  void router.push('/planning/pmc-schedule')
}

const uphHint = ref('')

async function openAssign(row: PmcPoolItem) {
  assignForm.so_id = Number(row.so_id || 0) || null
  assignForm.so_line_id = row.so_line_id
  assignForm.so_no = row.so_no
  assignForm.external_po_no = row.external_po_no
  assignForm.material_code = row.material_code
  assignForm.order_qty = row.order_qty
  assignForm.due_date = row.due_date
  assignForm.smt_line_no = ''
  assignForm.dip_line_no = ''
  assignForm.assy_line_no = ''
  assignForm.pick_date = todayStr()
  assignForm.smt_std_uph_t = undefined
  assignForm.smt_std_uph_b = undefined
  assignForm.dip_std_uph = undefined
  assignForm.assy_std_uph = undefined
  assignForm.total_heads = undefined
  assignForm.smt_day_qty = undefined
  assignForm.dip_day_qty = undefined
  assignForm.assy_day_qty = undefined
  uphHint.value = ''
  assignOpen.value = true
  const code = (row.material_code || '').trim()
  if (!code) return
  try {
    const sug = await fetchPmcSuggestUph(code, row.customer_code || '')
    const clean = (v: unknown) => {
      const n = Number(v)
      if (!Number.isFinite(n) || n <= 0) return undefined
      const r1 = Math.round(n * 10) / 10
      return Math.abs(r1 - Math.round(r1)) < 1e-9 ? Math.round(r1) : r1
    }
    const t = clean(sug.smt_std_uph_t ?? sug.smt_std_uph)
    const b = clean(sug.smt_std_uph_b)
    const d = clean(sug.dip_std_uph)
    if (t != null) assignForm.smt_std_uph_t = t
    if (b != null) assignForm.smt_std_uph_b = b
    if (d != null) assignForm.dip_std_uph = d
    if (sug.total_heads != null && Number(sug.total_heads) > 0) {
      assignForm.total_heads = Math.round(Number(sug.total_heads))
    }
    // 历史线体可选带出（空着才填，不覆盖人工已选）
    const smtLn = (sug.smt_line_no || '').trim()
    const dipLn = (sug.dip_line_no || '').trim()
    if (smtLn && !assignForm.smt_line_no) assignForm.smt_line_no = smtLn
    if (dipLn && !assignForm.dip_line_no) assignForm.dip_line_no = dipLn
    const bits: string[] = []
    if (assignForm.smt_std_uph_t != null || assignForm.smt_std_uph_b != null) {
      bits.push(
        `SMT ${[assignForm.smt_std_uph_t, assignForm.smt_std_uph_b].filter((v) => v != null).join('/')}/H`,
      )
    }
    if (assignForm.dip_std_uph != null) bits.push(`DIP ${assignForm.dip_std_uph}/H`)
    if (assignForm.total_heads != null) bits.push(`人数 ${assignForm.total_heads}`)
    const src = String(sug.source || '')
    const fromEng = src.includes('eng_std_work_hour')
    const prefix = fromEng ? '已按工程标准工时带出' : '已按历史标产带出'
    uphHint.value = bits.length ? `${prefix}：${bits.join(' · ')}` : '同料号暂无标产，请手工填写'
  } catch {
    uphHint.value = '标产读取失败，请手工填写'
  }
}

async function doAssign() {
  // el-select 清空后可能是 undefined，纯组装时 SMT/DIP 常空，不能直接 .trim()
  const smtNo = String(assignForm.smt_line_no || '').trim()
  const dipNo = String(assignForm.dip_line_no || '').trim()
  const assyNo = String(assignForm.assy_line_no || '').trim()
  if (!smtNo && !dipNo && !assyNo) {
    ElMessage.warning('请至少选择 SMT / DIP / 组装 线体')
    return
  }
  saving.value = true
  try {
    const smtLine = smtLineOptions.value.find((l) => l.line_no === smtNo)
    const dipLine = dipLineOptions.value.find((l) => l.line_no === dipNo)
    const assyLine = assyLineOptions.value.find((l) => l.line_no === assyNo)
    await pmcAssign({
      so_line_id: assignForm.so_line_id,
      smt_line_no: smtNo || undefined,
      dip_line_no: dipNo || undefined,
      assy_line_no: assyNo || undefined,
      smt_line_name: smtNo ? (smtLine?.line_name as string) || smtNo : undefined,
      dip_line_name: dipNo ? (dipLine?.line_name as string) || dipNo : undefined,
      assy_line_name: assyNo ? (assyLine?.line_name as string) || assyNo : undefined,
      pick_date: assignForm.pick_date || todayStr(),
      smt_std_uph_t: smtNo ? assignForm.smt_std_uph_t : undefined,
      smt_std_uph_b: smtNo ? assignForm.smt_std_uph_b : undefined,
      dip_std_uph: dipNo ? assignForm.dip_std_uph : undefined,
      assy_std_uph: assyNo ? assignForm.assy_std_uph : undefined,
      day: todayStr(),
      smt_day_qty: smtNo ? assignForm.smt_day_qty : undefined,
      dip_day_qty: dipNo ? assignForm.dip_day_qty : undefined,
      assy_day_qty: assyNo ? assignForm.assy_day_qty : undefined,
    })
    assignOpen.value = false
    const parts = [
      smtNo ? `SMT=${smtNo}` : '',
      dipNo ? `DIP=${dipNo}` : '',
      assyNo ? `组装=${assyNo}` : '',
    ].filter(Boolean)
    ElMessage.success(`已挂线 ${parts.join(' · ')}`)
    emit('assigned')
    await reload()
    if (props.pageMode) {
      const q = String(assignForm.external_po_no || assignForm.so_no || keyword.value || '').trim()
      await offerNextStep(
        router,
        NextStepPresets.afterPoolAssign({
          q,
          so_id: Number(assignForm.so_id || 0) || null,
        }),
      )
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '挂线失败')
  } finally {
    saving.value = false
  }
}

async function onUnlock(row: { so_id?: number | null; so_line_id?: number | null }) {
  if (!row.so_id || !row.so_line_id) return
  try {
    await ElMessageBox.confirm('解锁后释放该机型行占库，确认？', '解锁', { type: 'warning' })
  } catch {
    return
  }
  lockingKey.value = lockKey(row)
  try {
    await pmcUnlockLine(row.so_id, row.so_line_id)
    ElMessage.success('已解锁')
    await reload()
    emit('updated')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '解锁失败')
  } finally {
    lockingKey.value = ''
  }
}

function seedKeywordFromRoute() {
  const q = String(route.query.q || route.query.so_no || '').trim()
  if (q) keyword.value = q
}

watch(
  () => [route.query.q, route.query.so_no, route.query.so_id],
  (now) => {
    seedKeywordFromRoute()
    const has = now.some((x) => String(x ?? '').trim())
    if (!has) return
    void reload()
  },
)

usePageReload(() => {
  void reload()
})
onMounted(() => {
  seedKeywordFromRoute()
})

defineExpose({ reload, loadPool })
</script>

<style scoped>
.pmc-pool-panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
  flex: 1;
  overflow: hidden;
}
.pmc-pool-panel--page {
  padding: 6px 14px 8px;
}
.pool-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 4px;
  flex-shrink: 0;
}
.pool-head--left {
  justify-content: flex-start;
}
.pool-head-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.pool-head-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.pool-search :deep(.el-input__wrapper) {
  border: 2px solid #606266 !important;
  box-shadow: none !important;
}
.pool-search :deep(.el-input__wrapper:hover) {
  border-color: #303133 !important;
}
.pool-search :deep(.el-input__wrapper.is-focus) {
  border-color: var(--el-color-primary) !important;
  box-shadow: none !important;
}
.pool-head-actions :deep(.el-button) {
  border: 2px solid #606266;
}
.pool-scroll {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.due-late {
  color: #c45656;
  font-weight: 600;
}
.muted {
  color: var(--erp-text-muted, #64748b);
  font-size: 12px;
}
.batch-kit-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
}
.kit-short-qty {
  color: #c45656;
  font-weight: 600;
}
</style>

<style>
.pmc-batch-kit-dialog.el-dialog {
  max-width: 1400px;
}
.pmc-batch-kit-dialog .el-dialog__body {
  padding-top: 8px;
  padding-bottom: 4px;
}
</style>

<style>
/* dialog 挂到 body，需非 scoped */
.pmc-assign-dialog .el-dialog__body {
  padding-top: 12px;
  padding-bottom: 8px;
}
.pmc-assign-dialog .pmc-assign-form .el-form-item__label {
  white-space: nowrap;
  line-height: 32px;
}
.pmc-assign-dialog .el-form-item {
  margin-bottom: 16px;
}
.pmc-assign-dialog .assign-hint {
  margin: 0 0 12px 168px;
  color: var(--el-color-warning-dark-2, #b88230);
  font-size: 13px;
  line-height: 1.4;
}
.pmc-assign-dialog .assign-uph-hint {
  margin: -4px 0 12px 168px;
  color: var(--el-color-success-dark-2, #529b2e);
  font-size: 13px;
  line-height: 1.4;
}
</style>
