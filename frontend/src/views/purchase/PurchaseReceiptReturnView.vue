<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ isReturn ? '采购退货' : '采购入库 / 验收' }}</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            {{
              isReturn
                ? '不合格确认退货（不入 RAW 原料仓）'
                : '仅合格数量过账入 RAW 原料仓；过账生成应付挂钩点'
            }}
          </p>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button @click="load">刷新</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table
          v-if="!isReturn"
          v-loading="loading"
          :data="displayReceipts"
          border
          stripe
          size="small"
          height="100%"
          highlight-current-row
          :row-class-name="rowClassName"
        >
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
              <span v-if="col.key === 'lines'">{{ (row.lines || []).map((l: SummaryLine) => `${l.material_code}×${l.qty}`).join('；') }}</span>
              <span v-else>{{ col.prop ? row[col.prop as keyof ReceiptDoc] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="160" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="canAudit && row.status === 'draft'"
                link
                type="success"
                :loading="acting === row.id"
                @click="onPost(row)"
              >
                过账入库
              </el-button>
              <el-button
                v-else-if="canUnaudit && row.status === 'posted'"
                link
                type="warning"
                :loading="acting === row.id"
                @click="onReverse(row)"
              >
                反审
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-table
          v-else
          v-loading="loading"
          :data="displayReturns"
          border
          stripe
          size="small"
          height="100%"
          highlight-current-row
          :row-class-name="rowClassName"
        >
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
              <span v-if="col.key === 'lines'">{{ (row.lines || []).map((l: SummaryLine) => `${l.material_code}×${l.qty}`).join('；') }}</span>
              <span v-else>{{ col.prop ? row[col.prop as keyof ReturnDoc] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="160" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status === 'draft'" link type="danger" :loading="acting === row.id" @click="onConfirm(row)">
                确认退货
              </el-button>
              <el-button
                v-if="canUnaudit && row.status === 'confirmed'"
                link
                type="warning"
                :loading="acting === row.id"
                @click="onReverseReturn(row)"
              >
                反审
              </el-button>
            </template>
          </el-table-column>
        </el-table>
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
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { usePagePerms } from '@/composables/usePagePerms'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'

const { canUnaudit, canAudit, canOps } = usePagePerms('prd-purchase-receipt')
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  confirmReturn,
  fetchReceipts,
  fetchReturns,
  postReceipt,
  reverseReceipt,
  reverseReturn,
  type ReceiptDoc,
  type ReturnDoc } from '@/api/purchase'
import { fetchSalesOrder } from '@/api/sales'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'

type SummaryLine = NonNullable<ReceiptDoc['lines']>[number]

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const route = useRoute()
const router = useRouter()
const isReturn = computed(() => route.meta.purchaseKind === 'return')

const COL_DEFS = computed<ColDef[]>(() => [
  {
    key: 'doc_no',
    label: isReturn.value ? '退货单号' : '入库单号',
    prop: isReturn.value ? 'return_no' : 'receipt_no',
    width: 150,
  },
  { key: 'po_no', label: '采购单', prop: 'po_no', width: 140 },
  {
    key: 'warehouse_code',
    label: isReturn.value ? '仓' : '仓库',
    prop: 'warehouse_code',
    width: 90,
  },
  { key: 'status', label: '状态', prop: 'status', width: 90 },
  { key: 'lines', label: '行摘要', width: 180 },
])
const colMeta = computed(() => Object.fromEntries(COL_DEFS.value.map((c) => [c.key, c])) as Record<string, ColDef>)
const DEFAULT_ORDER = ['doc_no', 'po_no', 'warehouse_code', 'status', 'lines']
const DEFAULT_WIDTHS: Record<string, number> = {
  doc_no: 150,
  po_no: 140,
  warehouse_code: 90,
  status: 90,
  lines: 180,
}
const ORDER_LABELS = computed(() => COL_DEFS.value.map((c) => ({ key: c.key, label: c.label })))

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
  tableKey: 'purchase.receipt-return',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  flexKeys: ['doc_no', 'po_no', 'lines'],
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta.value[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const loading = ref(false)
const acting = ref<number | ''>('')
const receipts = ref<ReceiptDoc[]>([])
const returns = ref<ReturnDoc[]>([])
const focusId = computed(() => Number(route.query.id || 0) || 0)
const focusQ = computed(() => String(route.query.q || '').trim().toLowerCase())

const displayReceipts = computed(() => {
  const id = focusId.value
  const q = focusQ.value
  if (!id && !q) return receipts.value
  const hit = receipts.value.filter(
    (r) => (id > 0 && r.id === id) || (q && (r.receipt_no || '').toLowerCase().includes(q)),
  )
  return hit.length ? hit : receipts.value
})

const displayReturns = computed(() => {
  const id = focusId.value
  const q = focusQ.value
  if (!id && !q) return returns.value
  const hit = returns.value.filter(
    (r) => (id > 0 && r.id === id) || (q && (r.return_no || '').toLowerCase().includes(q)),
  )
  return hit.length ? hit : returns.value
})

function rowClassName({ row }: { row: { id: number } }) {
  return focusId.value > 0 && row.id === focusId.value ? 'is-focus-doc' : ''
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    if (isReturn.value) returns.value = (await fetchReturns()).items || []
    else receipts.value = (await fetchReceipts()).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function onReverse(row: ReceiptDoc) {
  try {
    await ElMessageBox.confirm(
      `反审入库单 ${row.receipt_no}？将扣回库存、作废入库流水并回退采购已收；应付未核销时作废。`,
      '反审入库',
      { type: 'warning', confirmButtonText: '确认反审', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  acting.value = row.id
  try {
    await reverseReceipt(row.id)
    ElMessage.success('已反审，单据回草稿')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    acting.value = ''
  }
}

async function onPost(row: ReceiptDoc) {
  try {
    await ElMessageBox.confirm(
      `过账入库单 ${row.receipt_no}？合格数量将写入 RAW 原料仓。`,
      '过账入库',
      { type: 'warning', confirmButtonText: '确认过账', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  acting.value = row.id
  try {
    await postReceipt(row.id)
    ElMessage.success('已过账入 RAW 原料仓')
    await load()
    let qHint = row.receipt_no || undefined
    if (routeSoId.value) {
      try {
        const so = await fetchSalesOrder(routeSoId.value)
        qHint = (so.external_po_no || so.so_no || '').trim() || qHint
      } catch {
        /* keep receipt_no */
      }
    }
    await offerNextStep(router, NextStepPresets.afterPurchaseReceiptPosted({ q: qHint }))
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '过账失败')
  } finally {
    acting.value = ''
  }
}

async function onReverseReturn(row: ReturnDoc) {
  try {
    await ElMessageBox.confirm(
      `反审退货单 ${row.return_no}？将回退采购行退货数量，单据回草稿。`,
      '反审退货',
      { type: 'warning', confirmButtonText: '确认反审', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  acting.value = row.id
  try {
    await reverseReturn(row.id)
    ElMessage.success('退货已反审')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    acting.value = ''
  }
}

async function onConfirm(row: ReturnDoc) {
  try {
    await ElMessageBox.confirm(
      `确认退货单 ${row.return_no}？将回写采购行退货数量。`,
      '确认退货',
      { type: 'warning', confirmButtonText: '确认', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  acting.value = row.id
  try {
    await confirmReturn(row.id)
    ElMessage.success('退货已确认')
    await load()
    if (routeSoId.value) {
      await offerNextStep(router, {
        message: '退货已确认。可回采购单继续跟其它到货，或回订单流程。',
        primary: { label: '订单流程', path: `/orders`, query: { so_id: String(routeSoId.value) } },
      })
    } else {
      await offerNextStep(router, {
        message: '退货已确认。可回采购单继续跟其它到货，或回订单流程。',
        primary: {
          label: '去采购单',
          path: '/purchase/orders',
          query: row.po_no ? { q: row.po_no } : undefined,
        },
      })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    acting.value = ''
  }
}

usePageReload(load)
watch(isReturn, load)
watch(
  () => [route.query.so_id, route.query.id, route.query.q],
  () => {
    void load()
  },
)
</script>

<style scoped>
:deep(tr.is-focus-doc > td.el-table__cell) {
  background: #eff6ff !important;
}
</style>
