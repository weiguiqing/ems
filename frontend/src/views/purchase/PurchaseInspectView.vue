<template>
  <div class="erp-content erp-content--flush inspect-page">
    <KgwListPage :loading="loading" :total="displayRows.length" :show-search="false" @refresh="load">
      <template #actions>
        <span class="inspect-title">采购入库送检</span>
        <el-button size="small" type="primary" plain @click="layoutDialogOpen = true">列设置</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </template>
      <template #extra-actions>
        <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
      </template>
      <el-table
        v-loading="loading"
        :data="displayRows"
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
            <span v-if="col.key === 'lines'">{{ (row.lines || []).map((l: InspectLine) => `${l.material_code} 送${l.qty}/合${l.pass_qty}/不${l.fail_qty}`).join('；') }}</span>
            <span v-else>{{ col.prop ? row[col.prop as keyof InspectDoc] : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canOps" label="操作" width="340" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.status === 'draft'" link type="primary" @click="openJudge(row)">IQC判定</el-button>
            <el-button v-if="(row.status === 'judged') && canUnaudit" link type="warning" @click="onReverseJudge(row)">反审判定</el-button>
            <el-button
              v-if="row.status === 'judged' && (row.result === 'pass' || row.result === 'partial')"
              link
              type="success"
              @click="onReceipt(row)"
            >
              生成入库
            </el-button>
            <el-button
              v-if="row.status === 'judged' && (row.result === 'fail' || row.result === 'partial')"
              link
              type="danger"
              @click="onReturn(row)"
            >
              生成退货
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
    </KgwListPage>

    <el-dialog v-model="judgeOpen" title="IQC 判定" width="640px" destroy-on-close>
      <el-table :data="judgeLines" border size="small">
        <el-table-column prop="material_code" label="料号" width="120" />
        <el-table-column prop="qty" label="送检量" width="90" />
        <el-table-column label="合格" width="120">
          <template #default="{ row }"><el-input-number v-model="row.pass_qty" :min="0" :max="row.qty" size="small" /></template>
        </el-table-column>
        <el-table-column label="不合格" width="120">
          <template #default="{ row }"><el-input-number v-model="row.fail_qty" :min="0" :max="row.qty" size="small" /></template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="judgeOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onJudge">提交判定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  createReceiptFromInspect,
  createReturnFromInspect,
  fetchInspects,
  judgeInspect,
  reverseInspect,
  type InspectDoc,
} from '@/api/purchase'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('prd-purchase-inspect')



type InspectLine = NonNullable<InspectDoc['lines']>[number]

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'inspect_no', label: '送检单号', prop: 'inspect_no', width: 150 },
  { key: 'po_no', label: '采购单', prop: 'po_no', width: 140 },
  { key: 'status', label: '状态', prop: 'status', width: 90 },
  { key: 'result', label: '结果', prop: 'result', width: 90 },
  { key: 'lines', label: '行摘要', width: 200 },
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
  tableKey: 'purchase.inspect',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const router = useRouter()
const route = useRoute()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const loading = ref(false)
const saving = ref(false)
const rows = ref<InspectDoc[]>([])
const judgeOpen = ref(false)
const currentId = ref(0)
const judgeLines = ref<Array<{ line_id: number; material_code: string; qty: number; pass_qty: number; fail_qty: number }>>([])
const focusQ = computed(() => String(route.query.q || '').trim().toLowerCase())
const focusId = computed(() => Number(route.query.id || 0) || 0)

const displayRows = computed(() => {
  const q = focusQ.value
  const id = focusId.value
  let list = rows.value
  if (q) {
    const hit = list.filter(
      (r) =>
        (r.inspect_no || '').toLowerCase().includes(q) ||
        (r.po_no || '').toLowerCase().includes(q),
    )
    if (hit.length) list = hit
  }
  if (id > 0) {
    const hit = list.filter((r) => r.id === id)
    if (hit.length) list = hit
  }
  return list
})

function rowClassName({ row }: { row: InspectDoc }) {
  return focusId.value > 0 && row.id === focusId.value ? 'is-focus-doc' : ''
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    rows.value = (await fetchInspects()).items || []
    await focusFromQuery()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function openJudge(row: InspectDoc) {
  currentId.value = row.id
  judgeLines.value = (row.lines || []).map((l) => ({
    line_id: l.id,
    material_code: l.material_code,
    qty: l.qty,
    pass_qty: l.qty,
    fail_qty: 0,
  }))
  judgeOpen.value = true
}

async function onJudge() {
  saving.value = true
  const id = currentId.value
  const passSum = judgeLines.value.reduce((s, l) => s + Number(l.pass_qty || 0), 0)
  const failSum = judgeLines.value.reduce((s, l) => s + Number(l.fail_qty || 0), 0)
  try {
    await judgeInspect(
      id,
      judgeLines.value.map((l) => ({ line_id: l.line_id, pass_qty: l.pass_qty, fail_qty: l.fail_qty })),
    )
    ElMessage.success('已判定')
    judgeOpen.value = false
    await load()
    const row = rows.value.find((r) => r.id === id)
    if (!row) return
    if (passSum > 0) {
      await offerNextStep(router, {
        ...NextStepPresets.afterPurchaseInspectPass({ q: row.inspect_no || row.po_no }),
        primary: { label: '去采购入库', run: () => onReceipt(row) },
        ...(failSum > 0
          ? { secondary: { label: '先建退货', run: () => onReturn(row) } }
          : { laterText: '稍后' }),
      })
    } else if (failSum > 0) {
      await offerNextStep(router, {
        message: '判定全部不合格。下一步：生成退货单。',
        primary: { label: '生成退货', run: () => onReturn(row) },
        type: 'warning',
      })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '判定失败')
  } finally {
    saving.value = false
  }
}

async function onReverseJudge(row: InspectDoc) {
  try {
    await ElMessageBox.confirm(
      `反审判定 ${row.inspect_no}？将回退采购行合格/不合格量，送检回草稿。若已生成入库/退货须先处理。`,
      '反审判定',
      { type: 'warning', confirmButtonText: '确认反审', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await reverseInspect(row.id)
    ElMessage.success('判定已反审')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

async function onReceipt(row: InspectDoc) {
  try {
    const r = await createReceiptFromInspect(row.id)
    ElMessage.success(`已建入库单 ${r.receipt_no}`)
    const parts = [
      `id=${r.id}`,
      routeSoId.value ? `so_id=${routeSoId.value}` : '',
      r.receipt_no || row.po_no ? `q=${encodeURIComponent(r.receipt_no || row.po_no || '')}` : '',
    ].filter(Boolean)
    const path = `/purchase/receipt?${parts.join('&')}`
    await offerNextStep(router, {
      message: '入库单已生成。下一步：过账入 RAW。',
      primary: { label: '打开入库单', path },
    })
    if (router.currentRoute.value.fullPath !== path) await router.push(path)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReturn(row: InspectDoc) {
  try {
    const r = await createReturnFromInspect(row.id)
    ElMessage.success(`已建退货单 ${r.return_no}`)
    const parts = [
      `id=${r.id}`,
      routeSoId.value ? `so_id=${routeSoId.value}` : '',
      r.return_no || row.po_no ? `q=${encodeURIComponent(r.return_no || row.po_no || '')}` : '',
    ].filter(Boolean)
    const path = `/purchase/return?${parts.join('&')}`
    await offerNextStep(router, {
      message: '退货单已生成。下一步：确认退货。',
      primary: { label: '打开退货单', path },
    })
    if (router.currentRoute.value.fullPath !== path) await router.push(path)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function focusFromQuery() {
  const id = Number(route.query.id || 0)
  if (!id) return
  const hit = rows.value.find((r) => r.id === id)
  if (!hit) return
  if (hit.status === 'draft') openJudge(hit)
}

watch(
  () => [route.query.so_id, route.query.q, route.query.id],
  () => {
    void load()
  },
)

usePageReload(async () => {
  await load()
  await focusFromQuery()
})
</script>

<style scoped>
.inspect-page {
  height: 100%;
  min-height: 0;
  position: relative;
}
.inspect-title {
  font-size: 14px;
  font-weight: 600;
  color: #0f172a;
  margin-right: 4px;
}
:deep(tr.is-focus-doc > td.el-table__cell) {
  background: #eff6ff !important;
}
</style>
