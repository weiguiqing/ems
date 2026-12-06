<template>
  <ShipFlowShell
    title="销售出库"
    subtitle="提交发货申请→本页审核（可合并）→打印发货单；计划仅核算完成率"
    step="issue"
    :loading="loading"
    :so-id="routeSoId"
    list-title="发货计划汇总"
    :list-count="planShipRows.length"
    :stats="issueStats"
  >
    <template #toolbar>
      <el-date-picker
        v-model="planDateFilter"
        type="date"
        size="small"
        value-format="YYYY-MM-DD"
        placeholder="计划日"
        clearable
        style="width: 132px"
        @change="loadShipPlanPanel"
      />
      <el-select v-model="categoryFilter" size="small" clearable placeholder="类别" style="width: 100px" @change="loadShipPlanPanel">
        <el-option label="全部" value="" />
        <el-option label="PCBA" value="board" />
        <el-option label="整机" value="finished" />
      </el-select>
      <el-input
        v-model="q"
        clearable
        size="small"
        placeholder="计划号/客户/订单/料号"
        style="width: 180px"
        @keyup.enter="onSearch"
        @clear="onClearSearch"
      />
      <el-checkbox v-model="hideCompleted" size="small" @change="loadShipPlanPanel">隐藏已完成</el-checkbox>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <el-button size="small" @click="onSearch">查询</el-button>
      <el-button
        v-if="canOps"
        size="small"
        type="success"
        :disabled="!planShipable.length"
        @click="openPlanBatchShip"
      >
        发货{{ planShipable.length ? `（${planShipable.length}）` : '' }}
      </el-button>
      <el-button size="small" @click="docsOpen = true">出库单（{{ rowsShown.length }}）</el-button>
      <el-button size="small" type="warning" plain :loading="pendingLoading" @click="openPendingApprove">
        待审发货{{ pendingCount ? `（${pendingCount}）` : '' }}
      </el-button>
      <el-button size="small" @click="goPackBoxes">批次记录</el-button>
      <el-button v-if="routeShipPlanId" size="small" @click="clearShipPlan">清除计划过滤</el-button>
    </template>

    <el-table
      ref="planTableRef"
      :data="planShipRows"
      border
      stripe
      size="small"
      height="100%"
      row-key="row_key"
      empty-text="暂无已确认发货计划"
      @selection-change="onPlanSelectionChange"
    >
      <el-table-column v-if="canOps" type="selection" width="42" fixed :selectable="planRowSelectable" />
      <el-table-column type="index" label="序号" width="52" fixed align="center" :index="(i: number) => i + 1" />
      <el-table-column
        v-for="col in visibleCols"
        :key="col.key"
        :prop="col.prop"
        :label="col.label"
        v-bind="colSizeProps(col.key, col.width)"
        :fixed="colFixed(col.key)"
        :align="col.align || 'left'"
        :show-overflow-tooltip="col.tooltip"
      >
        <template #default="{ row }">
          <div v-if="col.key === 'model'" class="cell-stack">
            <span>{{ row.model_code || '—' }}</span>
            <span class="muted">{{ row.model_name || '' }}</span>
          </div>
          <span v-else-if="col.key === 'category'">{{ catLabel(row.category) }}</span>
          <span
            v-else-if="col.key === 'packed_qty'"
            :class="{ 'qty-stock': row.packed_qty > 0, 'qty-muted': !(row.packed_qty > 0) }"
          >
            {{ row.packed_qty || 0 }}
          </span>
          <span v-else-if="col.key === 'remain_qty'" :class="{ 'qty-hot': row.remain_qty > 0 }">
            {{ row.remain_qty }}
          </span>
          <span
            v-else-if="col.key === 'board_stock_qty'"
            :class="{ 'qty-stock': row.board_stock_qty > 0, 'qty-muted': !(row.board_stock_qty > 0) }"
          >
            {{ row.board_stock_qty || 0 }}
          </span>
          <span
            v-else-if="col.key === 'finished_stock_qty'"
            :class="{ 'qty-stock': row.finished_stock_qty > 0, 'qty-muted': !(row.finished_stock_qty > 0) }"
          >
            {{ row.finished_stock_qty || 0 }}
          </span>
          <span
            v-else-if="col.key === 'awaiting_qty'"
            :class="{ 'qty-hot': row.awaiting_qty > 0, 'qty-muted': !(row.awaiting_qty > 0) }"
          >
            {{ row.awaiting_qty || 0 }}
          </span>
          <span v-else-if="col.key === 'pending_qty'" :class="{ 'qty-hot': row.pending_qty > 0 }">
            {{ row.pending_qty || 0 }}
          </span>
          <span v-else>{{ col.prop ? row[col.prop as keyof PlanShipRow] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="88" fixed="right">
        <template #default="{ row }">
          <el-button
            link
            type="primary"
            :class="{ 'is-muted-ship': !(row.pending_qty > 0) }"
            :title="shipDisabledReason(row)"
            @click="onShipClick(row)"
          >
            发货
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <template #extra>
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
    <TableLayoutDialog
      v-model="docsLayoutDialogOpen"
      :order="docsLayoutOrder"
      :widths="docsLayoutWidths"
      :visible="docsLayoutVisible"
      :frozen="docsLayoutFrozen"
      :order-labels="DOCS_ORDER_LABELS"
      :default-order="DOCS_DEFAULT_ORDER"
      :default-widths="DOCS_DEFAULT_WIDTHS"
      @apply="applyDocsLayout"
    />
    <el-drawer v-model="docsOpen" title="出库单" size="720px" destroy-on-close>
      <div style="margin-bottom: 8px; display: flex; gap: 8px; flex-wrap: wrap">
        <el-button size="small" type="primary" @click="openFromSo">从销售订单下推</el-button>
        <el-button size="small" @click="openManual">手工建单</el-button>
        <el-button
          size="small"
          type="primary"
          plain
          title="调整列显隐/顺序/宽度（跟账号保存）"
          @click="docsLayoutDialogOpen = true"
        >
          列设置
        </el-button>
      </div>
      <el-table
        :data="rowsShown"
        border
        stripe
        size="small"
        height="calc(100vh - 160px)"
        highlight-current-row
        @row-click="openDoc"
      >
        <el-table-column
          v-for="col in docsVisibleCols"
          :key="col.key"
          :prop="col.prop"
          :label="col.label"
          v-bind="docsColSizeProps(col.key, col.width)"
          :fixed="docsColFixed(col.key)"
          :align="col.align || 'left'"
          :show-overflow-tooltip="col.tooltip"
        >
          <template #default="{ row }">
            <el-tag v-if="col.key === 'status'" :type="docAuditTagType(row.status)" size="small" effect="plain">
              {{ docAuditLabel(row.status) }}
            </el-tag>
            <span v-else-if="col.key === 'lines_summary'">
              {{
                (row.lines || [])
                  .map((l: { material_code: string; qty: number }) => `${l.material_code}×${l.qty}`)
                  .join('；') || '—'
              }}
            </span>
            <span v-else>{{ col.prop ? row[col.prop as keyof SalesIssue] : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canOps" label="操作" width="72">
          <template #default="{ row }">
            <el-button link type="primary" @click.stop="openDoc(row)">打开</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <el-dialog v-model="soOpen" title="从销售订单下推出库" width="420px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="销售订单ID"><el-input-number v-model="soId" :min="1" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="soOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onFromSo">下推</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="manualOpen" title="手工销售出库" width="720px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="客户"><el-input v-model="form.customer_name" /></el-form-item>
        <el-form-item label="销售单号"><el-input v-model="form.so_no" placeholder="可选" /></el-form-item>
        <el-table :data="form.lines" border size="small">
          <el-table-column label="料号" min-width="120">
            <template #default="{ row }"><el-input v-model="row.material_code" size="small" /></template>
          </el-table-column>
          <el-table-column label="品名" min-width="120">
            <template #default="{ row }"><el-input v-model="row.material_name" size="small" /></template>
          </el-table-column>
          <el-table-column label="数量" width="110">
            <template #default="{ row }"><el-input-number v-model="row.qty" :min="0" size="small" controls-position="right" /></template>
          </el-table-column>
          <el-table-column label="单价" width="110">
            <template #default="{ row }"><el-input-number v-model="row.unit_price" :min="0" size="small" controls-position="right" /></template>
          </el-table-column>
        </el-table>
        <el-button style="margin-top: 8px" @click="form.lines.push({ material_code: '', material_name: '', qty: 1, unit_price: 0 })">加一行</el-button>
      </el-form>
      <template #footer>
        <el-button @click="manualOpen = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="onManual">保存</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="drawerOpen" :title="drawerTitle" size="720px" destroy-on-close>
      <template v-if="current">
        <el-descriptions :column="1" size="small" border>
          <el-descriptions-item label="出库单号">{{ current.issue_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="docAuditTagType(current.status)" size="small">{{ docAuditLabel(current.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="销售订单">{{ current.so_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ current.customer_name || '—' }}</el-descriptions-item>
        </el-descriptions>
        <div style="margin: 12px 0 6px; font-size: 13px; font-weight: 600">明细</div>
        <el-table :data="current.lines || []" border size="small" max-height="280">
          <el-table-column prop="material_code" label="料号" width="130" />
          <el-table-column prop="material_name" label="品名" min-width="120" show-overflow-tooltip />
          <el-table-column prop="qty" label="数量" width="80" />
          <el-table-column prop="unit_price" label="单价" width="90" />
        </el-table>
        <div style="margin-top: 16px; display: flex; gap: 8px; flex-wrap: wrap">
          <el-button v-if="canExport" @click="exportDoc">导出</el-button>
          <el-button v-if="(current.status === 'draft') && canAudit" type="success" :loading="acting === `post-${current.id}`" @click="onApprove(current)">
            审核
          </el-button>
          <el-button v-if="current.status === 'posted'" @click="openPack(current)">打包条码</el-button>
          <el-button
            v-if="current.status === 'posted'"
            type="primary"
            :loading="acting === `del-${current.id}`"
            @click="onDelivery(current)"
          >
            生成发货单
          </el-button>
          <el-button v-if="current.status === 'posted'" type="danger" plain @click="goAftersalesReturn(current)">
            售后退货
          </el-button>
          <el-button v-if="(current.status === 'posted') && canUnaudit" type="warning" :loading="acting === `rev-${current.id}`" @click="onReverse(current)">
            反审
          </el-button>
        </div>
      </template>
    </el-drawer>

    <el-dialog v-model="packOpen" title="登记打包条码" width="480px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="出库单">{{ packRow?.issue_no }}</el-form-item>
        <el-form-item label="条码" required><el-input v-model="pack.barcode" /></el-form-item>
        <el-form-item label="箱号"><el-input v-model="pack.box_no" /></el-form-item>
        <el-form-item label="数量"><el-input-number v-model="pack.qty" :min="0.001" /></el-form-item>
      </el-form>
      <p style="font-size: 12px; color: var(--erp-text-muted); margin: 0 8px 8px">
        可在此登记箱唛条码；合箱业务走销售出库单本页即可。
      </p>
      <template #footer>
        <el-button @click="packOpen = false">取消</el-button>
        <el-button v-if="canAdd" type="primary" :loading="saving" @click="onPack">登记</el-button>
      </template>
    </el-dialog>

    <ShipDialog
      v-model="shipOpen"
      :line-key="shipTarget.lineKey"
      :pending-qty="shipTarget.pendingQty"
      :lines="shipTarget.lines"
      :ship-plan-id="shipTarget.shipPlanId || undefined"
      @shipped="onPlanShipped"
      @go-approve="openPendingApprove"
    />

    <el-drawer
      v-model="pendingOpen"
      title="待审发货 · 合并审核"
      size="720px"
      destroy-on-close
      @open="loadPendingApprovals"
    >
      <p class="pending-tip">勾选同一客户的待审批次，审核后合并成一张发货单；可选「审核并打印」。</p>
      <div class="pending-toolbar">
        <el-button size="small" :loading="pendingLoading" @click="loadPendingApprovals">刷新</el-button>
        <span class="muted">已选 {{ pendingSelected.length }} / {{ pendingItems.length }}</span>
        <div style="flex: 1" />
        <el-button
          v-if="canApproveShip"
          size="small"
          type="success"
          :disabled="!pendingSelected.length"
          :loading="pendingActing && !pendingPrintAfter"
          @click="onApproveMerge(false)"
        >
          审核
        </el-button>
        <el-button
          v-if="canApproveShip"
          size="small"
          type="primary"
          :disabled="!pendingSelected.length"
          :loading="pendingActing && pendingPrintAfter"
          @click="onApproveMerge(true)"
        >
          审核并打印
        </el-button>
        <span v-else class="muted">无发货审核权限</span>
      </div>
      <el-table
        ref="pendingTableRef"
        v-loading="pendingLoading"
        :data="pendingItems"
        border
        stripe
        size="small"
        height="calc(100vh - 220px)"
        row-key="id"
        empty-text="暂无待审发货"
        @selection-change="onPendingSelectionChange"
      >
        <el-table-column v-if="canApproveShip" type="selection" width="42" :selectable="pendingSelectable" />
        <el-table-column type="index" label="#" width="48" align="center" />
        <el-table-column prop="shipment_no" label="批次号" width="150" show-overflow-tooltip />
        <el-table-column prop="customer_name" label="客户" min-width="120" show-overflow-tooltip />
        <el-table-column prop="purchase_no" label="订单号" width="130" show-overflow-tooltip />
        <el-table-column prop="product_goods_name" label="品名" min-width="100" show-overflow-tooltip />
        <el-table-column prop="qty" label="数量" width="72" align="right" />
        <el-table-column prop="ship_date" label="出库日" width="100" />
        <el-table-column prop="operator" label="登记人" width="88" show-overflow-tooltip />
      </el-table>
    </el-drawer>
    </template>
  </ShipFlowShell>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { TableInstance } from 'element-plus'
import { docAuditLabel, docAuditTagType } from '@/utils/docAudit'
import { downloadExcel } from '@/utils/exportExcel'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import ShipDialog, { type ShipLineBrief } from '@/components/orders/ShipDialog.vue'
import ShipFlowShell from '@/components/shipping/ShipFlowShell.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { isShipApprover } from '@/auth/access'
import { useAuthStore } from '@/stores/auth'
import {
  approveMergeShipments,
  fetchPendingShipApprovals,
  type PendingShipApprovalItem,
} from '@/api/packing'
import { fetchFinishedGoods } from '@/api/warehouse'
import {
  createDeliveryFromIssue,
  createIssueFromSo,
  fetchIssueReady,
  createSalesIssue,
  fetchSalesIssues,
  fetchSalesIssue,
  fetchPackBarcodes,
  approveSalesIssue,
  reverseSalesIssue,
  registerPackBarcode,
  voidSalesIssue,
  type SalesIssue,
} from '@/api/shipping'

type PlanShipRow = {
  row_key: string
  ship_plan_id: number
  ship_plan_no: string
  plan_date: string
  line_key: string
  customer_id: string
  customer_name: string
  purchase_no: string
  model_code: string
  model_name: string
  category: string
  plan_qty: number
  packed_qty: number
  shipped_qty: number
  remain_qty: number
  board_stock_qty: number
  finished_stock_qty: number
  awaiting_qty: number
  pending_qty: number
  open_box_count: number
  sealed_box_count: number
  box_count: number
  box_nos: string
}

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('ship-issue')
const auth = useAuthStore()
const canApproveShip = computed(() => isShipApprover(auth.user))

const pendingOpen = ref(false)
const pendingLoading = ref(false)
const pendingActing = ref(false)
const pendingPrintAfter = ref(false)
const pendingItems = ref<PendingShipApprovalItem[]>([])
const pendingSelected = ref<PendingShipApprovalItem[]>([])
const pendingTableRef = ref<TableInstance>()
const pendingCount = computed(() => pendingItems.value.length)

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'plan_date', label: '计划日', prop: 'plan_date', width: 100 },
  { key: 'ship_plan_no', label: '计划号', prop: 'ship_plan_no', width: 130, tooltip: true },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120, tooltip: true },
  { key: 'purchase_no', label: '订单号', prop: 'purchase_no', width: 140, tooltip: true },
  { key: 'model', label: '料号 / 品名', width: 160, tooltip: true },
  { key: 'category', label: '类别', width: 70, align: 'center' },
  { key: 'plan_qty', label: '计划数', prop: 'plan_qty', width: 76, align: 'right' },
  { key: 'packed_qty', label: '已包装数', prop: 'packed_qty', width: 88, align: 'right' },
  { key: 'shipped_qty', label: '已发', prop: 'shipped_qty', width: 64, align: 'right' },
  { key: 'remain_qty', label: '计划剩余', prop: 'remain_qty', width: 80, align: 'right' },
  { key: 'board_stock_qty', label: 'PCBA半成品', prop: 'board_stock_qty', width: 100, align: 'right' },
  { key: 'finished_stock_qty', label: '整机成品', prop: 'finished_stock_qty', width: 88, align: 'right' },
  { key: 'awaiting_qty', label: '待审', prop: 'awaiting_qty', width: 64, align: 'right' },
  { key: 'pending_qty', label: '可发', prop: 'pending_qty', width: 64, align: 'right' },
  { key: 'box_count', label: '箱数', prop: 'box_count', width: 60, align: 'right' },
  { key: 'box_nos', label: '箱号', prop: 'box_nos', width: 140, tooltip: true },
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
  tableKey: 'shipping.sales-issue',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  defaultFrozen: { plan_date: true },
  flexKeys: ['model', 'box_nos', 'customer_name', 'purchase_no', 'ship_plan_no'],
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const DOCS_COL_DEFS: ColDef[] = [
  { key: 'issue_no', label: '出库单号', prop: 'issue_no', width: 150 },
  { key: 'so_no', label: '销售订单', prop: 'so_no', width: 140 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120, tooltip: true },
  { key: 'status', label: '状态', width: 90 },
  { key: 'lines_summary', label: '行摘要', width: 160, tooltip: true },
]
const docsColMeta = Object.fromEntries(DOCS_COL_DEFS.map((c) => [c.key, c])) as Record<string, ColDef>
const DOCS_DEFAULT_ORDER = DOCS_COL_DEFS.map((c) => c.key)
const DOCS_DEFAULT_WIDTHS = Object.fromEntries(DOCS_COL_DEFS.map((c) => [c.key, c.width])) as Record<
  string,
  number
>
const DOCS_ORDER_LABELS = DOCS_COL_DEFS.map((c) => ({ key: c.key, label: c.label }))
const {
  order: docsLayoutOrder,
  widths: docsLayoutWidths,
  visible: docsLayoutVisible,
  frozen: docsLayoutFrozen,
  colSizeProps: docsColSizeProps,
  colFixed: docsColFixed,
  isColVisible: isDocsColVisible,
  applyLayout: applyDocsLayout,
} = useTableLayout({
  tableKey: 'shipping.sales-issue-docs',
  defaultOrder: [...DOCS_DEFAULT_ORDER],
  defaultWidths: { ...DOCS_DEFAULT_WIDTHS },
  headerFreeze: false,
  flexKeys: ['customer_name', 'lines_summary'],
})
const docsLayoutDialogOpen = ref(false)
const docsVisibleCols = computed(() =>
  docsLayoutOrder.value
    .map((k) => docsColMeta[k])
    .filter((c): c is ColDef => !!c && isDocsColVisible(c.key)),
)

function catLabel(c: string) {
  if (c === 'board' || c === 'pcba') return 'PCBA'
  if (c === 'finished' || c === 'self_purchase') return '整机'
  if (c === 'mixed') return '混合'
  return c || '—'
}

function shipDisabledReason(row: PlanShipRow) {
  if ((row.pending_qty || 0) > 0) return '按已封箱库存发货（不限计划剩余）'
  if ((row.awaiting_qty || 0) > 0) return '已有发货待审核，请先审结后再发'
  if ((row.open_box_count || 0) > 0) return '有未封箱，请先封箱后再发'
  if ((row.packed_qty || 0) > 0) return '已包装但无可发封箱库存'
  return '无已封箱库存，暂不可发'
}

function onShipClick(row: PlanShipRow) {
  if (!(row.pending_qty > 0)) {
    ElMessage.warning(shipDisabledReason(row))
    return
  }
  openPlanShip(row)
}

const router = useRouter()
const route = useRoute()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const routeShipPlanId = computed(() => {
  const n = Number(route.query.ship_plan_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const planShipRows = ref<PlanShipRow[]>([])
const planSelected = ref<PlanShipRow[]>([])
const planTableRef = ref<TableInstance>()
const planDateFilter = ref('')
const categoryFilter = ref('')
const hideCompleted = ref(true)
const docsOpen = ref(false)
const planShipable = computed(() => planShipRows.value.filter((r) => (r.pending_qty || 0) > 0))
const shipOpen = ref(false)
const shipTarget = reactive<{
  lineKey: string
  pendingQty: number
  lines: ShipLineBrief[]
  shipPlanId: number
}>({ lineKey: '', pendingQty: 0, lines: [], shipPlanId: 0 })
const loading = ref(false)
const saving = ref(false)
const acting = ref('')
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id', 'create'],
    seedFromSoId: true,
  })
const rows = ref<SalesIssue[]>([])
const readyAll = ref<
  Array<{
    fg_id: number
    receipt_no: string
    mo_no: string
    so_id?: number | null
    so_no: string
    material_code: string
    qty: number
  }>
>([])
const ready = computed(() => {
  let list = readyAll.value
  if (routeSoId.value) {
    const byId = list.filter((r) => Number(r.so_id || 0) === routeSoId.value)
    if (byId.length || list.some((r) => r.so_id != null && Number(r.so_id) > 0)) {
      list = byId
    } else if (q.value.trim()) {
      const sk = q.value.trim().toLowerCase()
      list = list.filter((r) => String(r.so_no || '').toLowerCase().includes(sk))
    }
  }
  const k = q.value.trim().toLowerCase()
  if (!k || routeSoId.value) return list
  return list.filter((r) =>
    [r.receipt_no, r.mo_no, r.so_no, r.material_code].some((x) => String(x || '').toLowerCase().includes(k)),
  )
})
const soOpen = ref(false)
const soId = ref(routeSoId.value || 1)
let offeredCreateFromSo = false
const rowsShown = computed(() => {
  const sid = routeSoId.value
  const k = q.value.trim().toLowerCase()
  let list = rows.value
  if (sid) {
    const hit = list.filter((r) => Number(r.so_id || 0) === sid)
    if (hit.length) list = hit
  }
  if (!k || sid) return list
  return list.filter((r) =>
    [r.issue_no, r.so_no, r.customer_name].some((x) => String(x || '').toLowerCase().includes(k)),
  )
})
const manualOpen = ref(false)
const packOpen = ref(false)
const packRow = ref<SalesIssue | null>(null)
const pack = reactive({ barcode: '', box_no: '', qty: 1 })
const drawerOpen = ref(false)
const current = ref<SalesIssue | null>(null)
const drawerTitle = computed(() => (current.value ? `销售出库 ${current.value.issue_no}` : '销售出库'))
const issueStats = computed(() => {
  const remain = planShipRows.value.reduce((s, r) => s + Number(r.remain_qty || 0), 0)
  const packed = planShipRows.value.reduce((s, r) => s + Number(r.packed_qty || 0), 0)
  const board = planShipRows.value.reduce((s, r) => s + Number(r.board_stock_qty || 0), 0)
  const finished = planShipRows.value.reduce((s, r) => s + Number(r.finished_stock_qty || 0), 0)
  const awaiting = planShipRows.value.reduce((s, r) => s + Number(r.awaiting_qty || 0), 0)
  const shipableQty = planShipRows.value.reduce((s, r) => s + Number(r.pending_qty || 0), 0)
  return [
    { label: '计划行', value: planShipRows.value.length, hot: planShipRows.value.length > 0 },
    { label: '计划剩余', value: remain, hot: remain > 0 },
    { label: '已包装', value: packed, hot: packed > 0 },
    { label: 'PCBA库存', value: board, hot: board > 0 },
    { label: '整机库存', value: finished, hot: finished > 0 },
    { label: '待审', value: awaiting, hot: awaiting > 0 },
    { label: '可发', value: shipableQty, hot: shipableQty > 0 },
  ]
})
const form = reactive({
  customer_name: '',
  so_no: '',
  lines: [{ material_code: '', material_name: '', qty: 1, unit_price: 0 }] })

async function onSearch() {
  await syncRouteFromInput()
  await load()
}

async function onClearSearch() {
  q.value = ''
  await syncRouteFromInput()
  await load()
}

function mapFgToPlanRow(fg: {
  line_key: string
  ship_plan_id?: number | null
  ship_plan_no?: string
  plan_date?: string
  customer_id?: string
  customer_name?: string
  purchase_no?: string
  model_code?: string
  model_name?: string
  category?: string
  plan_qty?: number
  plan_shipped_qty?: number
  plan_remain_qty?: number
  packed_qty?: number
  inbound_qty?: number
  shipped_qty?: number
  board_stock_qty?: number
  finished_stock_qty?: number
  awaiting_qty?: number
  shippable_qty?: number
  pending_qty?: number
  open_box_count?: number
  sealed_box_count?: number
  box_count?: number
  sealed_box_nos?: string
  box_nos?: string
}): PlanShipRow {
  const remain = Number(fg.plan_remain_qty ?? 0)
  const planQty = Number(fg.plan_qty || 0)
  const planShipped = Number(fg.plan_shipped_qty ?? 0)
  const stock =
    Number(fg.board_stock_qty || 0) + Number(fg.finished_stock_qty || 0) || Number(fg.pending_qty || 0)
  // 可发跟库存走，不跟计划剩余挂钩
  const shipable = Number(fg.shippable_qty != null ? fg.shippable_qty : stock)
  return {
    row_key: `${fg.ship_plan_id || 0}|${fg.line_key}`,
    ship_plan_id: Number(fg.ship_plan_id || 0),
    ship_plan_no: String(fg.ship_plan_no || ''),
    plan_date: String(fg.plan_date || ''),
    line_key: fg.line_key,
    customer_id: fg.customer_id || '',
    customer_name: fg.customer_name || '',
    purchase_no: fg.purchase_no || '',
    model_code: fg.model_code || '',
    model_name: fg.model_name || '',
    category: String(fg.category || ''),
    plan_qty: planQty,
    packed_qty: Number(fg.packed_qty || fg.inbound_qty || 0),
    shipped_qty: planShipped,
    remain_qty: remain,
    board_stock_qty: Number(fg.board_stock_qty || 0),
    finished_stock_qty: Number(fg.finished_stock_qty || 0),
    awaiting_qty: Number(fg.awaiting_qty || 0),
    pending_qty: shipable,
    open_box_count: Number(fg.open_box_count || 0),
    sealed_box_count: Number(fg.sealed_box_count || 0),
    box_count: Number(fg.box_count || 0),
    box_nos: String(fg.sealed_box_nos || fg.box_nos || ''),
  }
}

async function loadShipPlanPanel() {
  const pid = routeShipPlanId.value
  const kw = q.value.trim() || undefined
  const cat = categoryFilter.value || undefined
  const [planRows, stockRows] = await Promise.all([
    fetchFinishedGoods({
      shipPlanId: pid || undefined,
      packToday: true,
      planDate: pid ? undefined : planDateFilter.value || 'all',
      category: cat,
      keyword: kw,
    }),
    // 有库存即可发：补入未挂在当前计划窗口、但仍有封箱库存的行
    pid
      ? Promise.resolve([])
      : fetchFinishedGoods({
          onlyWithInbound: true,
          category: cat,
          keyword: kw,
        }),
  ])
  const byKey = new Map<string, PlanShipRow>()
  for (const fg of planRows || []) {
    const row = mapFgToPlanRow(fg)
    // 隐藏已完成：计划剩余=0 且无可发库存
    if (hideCompleted.value && row.remain_qty <= 1e-6 && row.pending_qty <= 0 && row.plan_qty > 0) {
      continue
    }
    byKey.set(row.line_key, row)
  }
  for (const fg of stockRows || []) {
    const lk = fg.line_key
    if (!lk || byKey.has(lk)) continue
    const pending = Number(fg.pending_qty || 0)
    if (pending <= 0) continue
    const catNorm = String(fg.category || categoryFilter.value || '')
    const isBoard = !catNorm || catNorm === 'board' || catNorm === 'pcba'
    byKey.set(
      lk,
      mapFgToPlanRow({
        ...fg,
        category: catNorm || (isBoard ? 'board' : 'finished'),
        board_stock_qty: isBoard ? pending : 0,
        finished_stock_qty: isBoard ? 0 : pending,
        shippable_qty: pending,
        plan_qty: 0,
        plan_shipped_qty: 0,
        plan_remain_qty: 0,
      }),
    )
  }
  planShipRows.value = [...byKey.values()].sort((a, b) => {
    const stockDiff = Number(b.pending_qty || 0) - Number(a.pending_qty || 0)
    if (stockDiff) return stockDiff
    return String(a.customer_name || '').localeCompare(String(b.customer_name || ''), 'zh')
  })
  planSelected.value = []
  planTableRef.value?.clearSelection?.()
}

async function load(opts?: { quiet?: boolean }) {
  await ensureInitialSeed()
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const [list, wait] = await Promise.all([fetchSalesIssues({ q: q.value || undefined }), fetchIssueReady()])
    rows.value = list.items || []
    readyAll.value = wait.items || []
    await loadShipPlanPanel()
    if (routeSoId.value) soId.value = routeSoId.value
    await maybeOfferCreateFromSo()
    await maybeFocusSoIssue()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function planRowSelectable(row: PlanShipRow) {
  return (row.pending_qty || 0) > 0
}

function onPlanSelectionChange(rowsSel: PlanShipRow[]) {
  planSelected.value = rowsSel
}

function openPlanShip(row: PlanShipRow) {
  shipTarget.lineKey = row.line_key
  shipTarget.pendingQty = row.pending_qty || 0
  shipTarget.lines = []
  shipTarget.shipPlanId = row.ship_plan_id || 0
  shipOpen.value = true
}

function openPlanBatchShip() {
  const picks = planSelected.value.filter((r) => (r.pending_qty || 0) > 0)
  const source = picks.length ? picks : planShipable.value
  if (!source.length) {
    ElMessage.warning('暂无可发货行（需已包装待出库）')
    return
  }
  const custIds = [...new Set(source.map((r) => (r.customer_id || '').trim()).filter(Boolean))]
  if (custIds.length !== 1) {
    ElMessage.warning('批量发货须为同一客户，请先勾选同一客户行')
    return
  }
  const planIds = [...new Set(source.map((r) => r.ship_plan_id).filter(Boolean))]
  if (planIds.length !== 1) {
    ElMessage.warning('批量发货须为同一发货计划，请先勾选同一计划行')
    return
  }
  shipTarget.lineKey = ''
  shipTarget.pendingQty = source.reduce((s, r) => s + (r.pending_qty || 0), 0)
  shipTarget.shipPlanId = planIds[0]
  shipTarget.lines = source.map((r) => ({
    line_key: r.line_key,
    purchase_no: r.purchase_no,
    model_code: r.model_code,
    pending_qty: r.pending_qty || 0,
    customer_id: r.customer_id,
    customer_name: r.customer_name,
  }))
  shipOpen.value = true
}

function clearShipPlan() {
  const next = { ...route.query } as Record<string, string>
  delete next.ship_plan_id
  delete next.plan_no
  void router.replace({ path: route.path, query: next })
}

async function onPlanShipped() {
  shipOpen.value = false
  await loadShipPlanPanel()
  void refreshPendingCount()
}

async function refreshPendingCount() {
  try {
    const data = await fetchPendingShipApprovals(200)
    if (!pendingOpen.value) pendingItems.value = data.items || []
  } catch {
    /* ignore badge refresh errors */
  }
}

async function maybeFocusSoIssue() {
  if (Number(route.query.id || 0) > 0) return
  if (!routeSoId.value) return
  const hit =
    rowsShown.value.find((r) => r.status === 'posted') ||
    rowsShown.value.find((r) => r.status !== 'void')
  if (!hit) return
  if (current.value?.id === hit.id) {
    await maybeOpenPack(current.value)
    return
  }
  await openDoc(hit)
}

async function maybeOfferCreateFromSo() {
  if (offeredCreateFromSo || !routeSoId.value) return
  if (Number(route.query.id || 0) > 0) return
  const sid = routeSoId.value
  const wantCreate = String(route.query.create || '') === '1'
  const hasIssue = rows.value.some(
    (r) => r.status !== 'void' && (Number(r.so_id || 0) === sid || (q.value && r.so_no === q.value)),
  )
  if (hasIssue) return
  const readyForSo = ready.value.length > 0
  if (!readyForSo) return
  offeredCreateFromSo = true
  if (wantCreate) {
    soId.value = sid
    await onFromSo()
    const next = { ...route.query }
    delete next.create
    await router.replace({ query: next })
    return
  }
  try {
    await ElMessageBox.confirm(
      '本单成品已入库且尚无出库单。是否按销售订单下推销售出库？',
      '下推出库',
      { type: 'info', confirmButtonText: '下推', cancelButtonText: '稍后' },
    )
    soId.value = sid
    await onFromSo()
  } catch {
    /* 稍后 */
  }
}

function openFromSo() {
  if (routeSoId.value) soId.value = routeSoId.value
  soOpen.value = true
}

async function onFromSo() {
  saving.value = true
  try {
    const iss = await createIssueFromSo(soId.value)
    ElMessage.success(`已下推 ${iss.issue_no}`)
    soOpen.value = false
    await load()
    await offerNextStep(router, {
      message: '出库单已生成。下一步：审核出库。',
      primary: { label: '打开出库单', run: () => openDoc(iss) },
      type: 'success',
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下推失败')
  } finally {
    saving.value = false
  }
}

function openManual() {
  form.customer_name = ''
  form.so_no = ''
  form.lines = [{ material_code: '', material_name: '', qty: 1, unit_price: 0 }]
  manualOpen.value = true
}

async function onManual() {
  saving.value = true
  try {
    await createSalesIssue({ ...form, lines: form.lines })
    ElMessage.success('已建出库单')
    manualOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

const packOpenedFor = ref(0)
async function maybeOpenPack(doc: SalesIssue) {
  if (doc.status !== 'posted') return
  const wantPack = String(route.query.pack || '') === '1'
  if (!wantPack && packOpenedFor.value === doc.id) return
  let hasPack = (doc.pack_barcodes || []).length > 0
  if (!hasPack) {
    try {
      const res = await fetchPackBarcodes(doc.id)
      hasPack = (res.items || []).length > 0
    } catch {
      /* ignore */
    }
  }
  if (!(wantPack || !hasPack)) return
  packOpenedFor.value = doc.id
  openPack(doc)
}

async function openDoc(row: SalesIssue) {
  try {
    current.value = await fetchSalesIssue(row.id)
    drawerOpen.value = true
    if (route.query.id !== String(row.id)) {
      await router.replace({ query: { ...route.query, id: String(row.id) } })
    }
    await maybeOpenPack(current.value)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '打开失败')
  }
}

function exportDoc() {
  const doc = current.value
  const lines = doc?.lines || []
  if (!doc || !lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `销售出库_${doc.issue_no}`,
    ['料号', '品名', '数量', '单价'],
    lines.map((l) => [l.material_code, l.material_name, l.qty, l.unit_price]),
  )
}

async function onApprove(row: SalesIssue) {
  acting.value = `post-${row.id}`
  try {
    const doc = await approveSalesIssue(row.id)
    ElMessage.success('已审核出库')
    if (current.value?.id === row.id) current.value = doc
    await load()
    await offerNextStep(
      router,
      {
        ...NextStepPresets.afterSalesIssueApproved({
          id: doc.id,
          q: doc.issue_no || doc.so_no || undefined,
          so_id: doc.so_id || routeSoId.value || null,
        }),
        primary: { label: '去打包', run: () => openPack(doc) },
        secondary: { label: '去送货单', run: () => onDelivery(doc) },
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  } finally {
    acting.value = ''
  }
}

async function onReverse(row: SalesIssue) {
  try {
    await ElMessageBox.confirm(`反审出库单 ${row.issue_no}？将回退库存过账。`, '反审', { type: 'warning' })
  } catch {
    return
  }
  acting.value = `rev-${row.id}`
  try {
    const doc = await reverseSalesIssue(row.id)
    ElMessage.success('已反审')
    if (current.value?.id === row.id) current.value = doc
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    acting.value = ''
  }
}

async function onVoid(row: SalesIssue) {
  try {
    await voidSalesIssue(row.id)
    ElMessage.success('已作废')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

function openPack(row: SalesIssue) {
  packRow.value = row
  pack.barcode = ''
  pack.box_no = ''
  pack.qty = 1
  packOpen.value = true
}

async function onPack() {
  if (!packRow.value) return
  const row = packRow.value
  saving.value = true
  try {
    await registerPackBarcode({
      issue_id: row.id,
      barcode: pack.barcode,
      box_no: pack.box_no,
      qty: pack.qty,
      material_code: row.lines?.[0]?.material_code })
    ElMessage.success('打包条码已登记')
    packOpen.value = false
    await load()
    if (row.status === 'posted') {
      await offerNextStep(router, {
        message: '打包条码已登记。下一步：生成发货单。',
        primary: { label: '去发货', run: () => onDelivery(row) },
        type: 'success',
      })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '登记失败')
  } finally {
    saving.value = false
  }
}

function goAftersalesReturn(row: SalesIssue) {
  const sid = row.so_id || routeSoId.value
  const parts = [
    `issue_id=${row.id}`,
    'create=1',
    sid ? `so_id=${sid}` : '',
    row.issue_no ? `q=${encodeURIComponent(row.issue_no)}` : '',
  ].filter(Boolean)
  void router.push(`/aftersales/returns?${parts.join('&')}`)
}

function openPendingApprove() {
  pendingOpen.value = true
}

function onPendingSelectionChange(rows: PendingShipApprovalItem[]) {
  pendingSelected.value = rows
}

function pendingSelectable(row: PendingShipApprovalItem) {
  if (!pendingSelected.value.length) return true
  const cust = (pendingSelected.value[0]?.customer_name || '').trim()
  return (row.customer_name || '').trim() === cust
}

async function loadPendingApprovals() {
  pendingLoading.value = true
  try {
    const data = await fetchPendingShipApprovals(200)
    pendingItems.value = data.items || []
    pendingSelected.value = []
    pendingTableRef.value?.clearSelection?.()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载待审失败')
  } finally {
    pendingLoading.value = false
  }
}

async function onApproveMerge(printAfter: boolean) {
  const rows = pendingSelected.value
  if (!rows.length) {
    ElMessage.warning('请勾选待审批次')
    return
  }
  const custs = [...new Set(rows.map((r) => (r.customer_name || '').trim()))]
  if (custs.length > 1) {
    ElMessage.error('只能合并同一客户的待审出库')
    return
  }
  const totalQty = rows.reduce((s, r) => s + Number(r.qty || 0), 0)
  try {
    await ElMessageBox.confirm(
      `审核 ${rows.length} 笔（${custs[0] || '未填客户'}，共 ${totalQty} 片）并合并为一张发货单？`,
      printAfter ? '审核并打印' : '审核发货',
      { type: 'warning', confirmButtonText: printAfter ? '审核并打印' : '审核', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  pendingActing.value = true
  pendingPrintAfter.value = printAfter
  try {
    const res = await approveMergeShipments(rows.map((r) => r.id))
    ElMessage.success(res.message || '已审核')
    if (printAfter && res.slip_id) {
      window.open(`/static/ship_print.html?slip_id=${res.slip_id}`, '_blank')
    } else if (printAfter && res.shipment_ids?.[0]) {
      window.open(`/static/ship_print.html?id=${res.shipment_ids[0]}`, '_blank')
    }
    await loadPendingApprovals()
    await loadShipPlanPanel()
    if (!pendingItems.value.length) pendingOpen.value = false
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  } finally {
    pendingActing.value = false
    pendingPrintAfter.value = false
  }
}

function goPackBoxes() {
  const qq = (current.value?.issue_no || current.value?.so_no || q.value || '').trim()
  const parts = [
    qq ? `q=${encodeURIComponent(qq)}` : '',
    routeSoId.value || current.value?.so_id
      ? `so_id=${routeSoId.value || current.value?.so_id}`
      : '',
  ].filter(Boolean)
  void router.push(parts.length ? `/warehouse/pack-boxes?${parts.join('&')}` : '/warehouse/pack-boxes')
}

async function onDelivery(row: SalesIssue) {
  acting.value = `del-${row.id}`
  try {
    const d = await createDeliveryFromIssue(row.id)
    ElMessage.success(`已建发货单 ${d.delivery_no}`)
    const qq = encodeURIComponent(d.delivery_no || row.issue_no || row.so_no || q.value || '')
    const sid = row.so_id || d.so_id || routeSoId.value
    const parts = [
      d.id ? `id=${d.id}` : '',
      qq ? `q=${qq}` : '',
      sid ? `so_id=${sid}` : '',
    ].filter(Boolean)
    await router.push(parts.length ? `/shipping/deliveries?${parts.join('&')}` : '/shipping/deliveries')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    acting.value = ''
  }
}

watch(
  () => [route.query.q, route.query.so_id, route.query.create, route.query.ship_plan_id],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    const n = Number(route.query.so_id || 0)
    if (n > 0) {
      soId.value = n
      offeredCreateFromSo = false
    }
    if (String(route.query.create || '') === '1') offeredCreateFromSo = false
    void load()
  },
)

watch(
  () => String(route.query.pending_approve || ''),
  (v) => {
    if (v === '1') openPendingApprove()
  },
  { immediate: true },
)

onMounted(() => {
  void refreshPendingCount()
})

watch(
  () => [route.query.id, route.query.pack, route.query.so_id],
  async ([id]) => {
    const n = Number(id || 0)
    if (n > 0) {
      try {
        if (current.value?.id !== n) {
          current.value = await fetchSalesIssue(n)
          drawerOpen.value = true
        }
        if (current.value) await maybeOpenPack(current.value)
      } catch {
        /* ignore deep-link miss */
      }
      return
    }
    if (routeSoId.value && rows.value.length) await maybeFocusSoIssue()
  },
  { immediate: true },
)

usePageReload(load)
</script>

<style scoped>
.cell-stack {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.25;
}
.muted {
  font-size: 12px;
  color: var(--erp-text-muted, #909399);
}
.qty-hot {
  color: #e6a23c;
  font-weight: 600;
}
.qty-stock {
  color: #67c23a;
  font-weight: 600;
}
.qty-muted {
  color: var(--erp-text-muted, #909399);
}
.is-muted-ship {
  opacity: 0.45;
}
.pending-tip {
  margin: 0 0 10px;
  color: var(--erp-text-muted, #909399);
  font-size: 13px;
  line-height: 1.45;
}
.pending-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
</style>
