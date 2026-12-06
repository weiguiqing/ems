<template>
  <KgwListPage :loading="loading" :total="displayItems.length" :show-search="false" @refresh="load">
    <template #extra-actions>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
    </template>
    <template #filters>
      <span class="hint">采购项须填预计交期；客供项标「客供」后确认计划不卡交期。</span>
      <el-button size="small" type="primary" plain @click="load">刷新</el-button>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <el-table v-loading="loading" :data="displayItems" border stripe size="small" max-height="360" highlight-current-row>
      <el-table-column type="index" label="#" width="48" />
      <el-table-column
        v-for="col in visibleCols"
        :key="col.key"
        :prop="col.prop"
        :label="col.label"
        v-bind="colSizeProps(col.key, col.width)"
        :fixed="colFixed(col.key)"
        :align="col.align || 'left'"
        :show-overflow-tooltip="col.tooltip !== false"
      >
        <template #default="{ row }">
          <span v-if="col.key === 'so_nos'">{{ (row.so_nos || []).join(', ') || '—' }}</span>
          <el-tag v-else-if="col.key === 'status'" :type="statusTag(row.status)" size="small" effect="plain">
            {{ statusLabel(row.status) }}
          </el-tag>
          <span v-else-if="col.key === 'line_qty'">
            {{ row.line_count ?? (row.lines || []).length }} / {{ row.total_qty ?? '—' }}
          </span>
          <span v-else>{{ col.prop ? row[col.prop as keyof PurchasePlan] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="320" fixed="right">
        <template #default="{ row }">
          <el-button v-if="(row.status === 'draft') && canAudit" link type="primary" size="small" @click="confirmPlan(row)">审核</el-button>
          <el-button
            v-if="row.status === 'confirmed' || row.status === 'released'"
            link
            type="success"
            size="small"
            @click="goPushOrders(row)"
          >
            下推采购单
          </el-button>
          <el-button v-if="(row.status === 'confirmed') && canUnaudit" link type="warning" size="small" @click="reversePlan(row)">反审</el-button>
          <el-button
            v-if="canEdit && row.status === 'draft'"
            link
            type="warning"
            size="small"
            @click="openEdit(row)"
          >
            改来源/交期
          </el-button>
          <el-button v-if="canDelete"
            link
            type="danger"
            size="small"
            :loading="deleting === row.id"
            @click="deletePlan(row)"
          >
            删除
          </el-button>
          <el-button link type="info" size="small" @click="expand = expand === row.id ? null : row.id">
            {{ expand === row.id ? '收起' : '明细' }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <DetailExportBar v-if="expanded" @export="exportDetail">明细 {{ expanded.plan_no }}</DetailExportBar>
    <el-table v-if="expanded" :data="expanded.lines || []" border size="small" max-height="240">
      <el-table-column prop="material_code" label="料号" width="140" />
      <el-table-column prop="material_name" label="品名" min-width="140" />
      <el-table-column prop="qty" label="数量" width="90" />
      <el-table-column label="来源" width="100">
        <template #default="{ row }">{{
          row.supply_source === 'customer_supply' || row.supply_source === 'customer' ? '客供' : '采购'
        }}</template>
      </el-table-column>
      <el-table-column prop="promise_date" label="预计交期" width="120" />
      <el-table-column prop="due_date" label="需求交期" width="120" />
      <el-table-column prop="source_no" label="销售订单" width="140" />
    </el-table>

    <el-dialog v-model="editOpen" title="编辑采购计划行（客供|采购 + 交期）" width="720px" destroy-on-close>
      <el-table :data="editLines" border size="small" max-height="360">
        <el-table-column prop="material_code" label="料号" width="130" />
        <el-table-column prop="qty" label="数量" width="80" />
        <el-table-column label="来源" width="130">
          <template #default="{ row }">
            <el-select v-model="row.supply_source" size="small" style="width: 110px">
              <el-option label="采购" value="purchase" />
              <el-option label="客供" value="customer_supply" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="预计交期" width="150">
          <template #default="{ row }">
            <el-input
              v-model="row.promise_date"
              size="small"
              placeholder="YYYY-MM-DD"
              :disabled="row.supply_source === 'customer_supply' || row.supply_source === 'customer'"
            />
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="120">
          <template #default="{ row }">
            <el-input v-model="row.remark" size="small" />
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="saveLines">保存</el-button>
      </template>
    </el-dialog>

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
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage, ElMessageBox } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import DetailExportBar from '@/components/kgw/DetailExportBar.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { downloadExcel } from '@/utils/exportExcel'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
    deletePurchasePlan,
  fetchPurchasePlans,
  setPurchasePlanStatus,
  updatePurchasePlanLines,
  type PurchasePlan,
  type PurchasePlanLine 
} from '@/api/purchasePlan'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('prd-purchase-plan')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'plan_no', label: '计划号', prop: 'plan_no', width: 150, tooltip: false },
  { key: 'so_nos', label: '销售订单', width: 140, tooltip: false },
  { key: 'status', label: '状态', prop: 'status', width: 90, tooltip: false },
  { key: 'line_qty', label: '行数/数量', width: 110, tooltip: false },
  { key: 'remark', label: '备注', prop: 'remark', width: 140, tooltip: true },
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
  colWidth,
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'planning.purchase-plan',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const { q: seedQ, seedFromRoute, ensureInitialSeed, isSyncingFromInput } = useSyncedSearchQuery({
  clearKeys: ['so_id', 'id'],
  seedFromSoId: true,
})
const focusQ = computed(() => seedQ.value.trim().toLowerCase())
const loading = ref(false)
const saving = ref(false)
const deleting = ref<number | null>(null)
const items = ref<PurchasePlan[]>([])
const expand = ref<number | null>(null)
const editOpen = ref(false)
const editPlanId = ref(0)
const editLines = ref<PurchasePlanLine[]>([])
const expanded = computed(() => items.value.find((x) => x.id === expand.value) || null)
const displayItems = computed(() => {
  const sid = routeSoId.value
  const q = focusQ.value
  let list = items.value
  if (sid) {
    const hit = list.filter((r) => {
      const lines = r.lines || []
      const byLine = lines.some((l) => Number(l.source_so_id || 0) === sid)
      const nos = (r.so_nos || []).map((x) => String(x || '').toLowerCase())
      return byLine || (q ? nos.some((n) => n.includes(q)) : false)
    })
    if (hit.length) list = hit
  }
  if (!q) return list
  return list.filter((r) => {
    const nos = (r.so_nos || []).map((x) => String(x || '').toLowerCase())
    return (
      (r.plan_no || '').toLowerCase().includes(q) ||
      nos.some((n) => n.includes(q))
    )
  })
})

function statusTag(st: string) {
  if (st === 'confirmed' || st === 'released') return 'success'
  if (st === 'void') return 'info'
  return 'warning'
}
function statusLabel(st: string) {
  return ({ draft: '草稿', confirmed: '已确认', released: '已下达', void: '作废' } as Record<string, string>)[st] || st
}

async function load(opts?: { quiet?: boolean }) {
  await ensureInitialSeed()
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    items.value = (await fetchPurchasePlans()).items || []
    focusFromQuery()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function focusFromQuery() {
  const id = Number(route.query.id || 0)
  if (id > 0 && items.value.some((x) => x.id === id)) {
    expand.value = id
  }
}

watch(
  () => [route.query.so_id, route.query.q, route.query.id],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    expand.value = null
    void load()
  },
)

async function confirmPlan(row: PurchasePlan) {
  try {
    await setPurchasePlanStatus(row.id, 'confirmed')
    ElMessage.success(`${row.plan_no} 已审核`)
    await load()
    const lines = row.lines || []
    const allCs =
      lines.length > 0 &&
      lines.every(
        (l) =>
          l.supply_source === 'customer_supply' ||
          l.supply_source === 'customer' ||
          l.supply_source === '客供',
      )
    const soNo =
      seedQ.value || (row.so_nos || [])[0] || String(route.query.q || '')
    if (allCs) {
      await offerNextStep(
        router,
        {
          ...NextStepPresets.afterPurchasePlanConfirmed({ customerSupply: true, q: soNo || undefined }),
          primary: {
            label: '去物料入库',
            run: async () => {
              const csParts = [
                routeSoId.value ? `so_id=${routeSoId.value}` : '',
                soNo ? `q=${encodeURIComponent(soNo)}` : '',
              ].filter(Boolean)
              await router.push(
                csParts.length
                  ? `/warehouse/material-inbounds?${csParts.join('&')}`
                  : '/warehouse/material-inbounds',
              )
            },
          },
        },
      )
    } else {
      await offerNextStep(
        router,
        {
          ...NextStepPresets.afterPurchasePlanConfirmed({ customerSupply: false, q: soNo || undefined }),
          primary: { label: '去采购订单', run: () => goPushOrders(row) },
        },
      )
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  }
}

async function goPushOrders(row: PurchasePlan) {
  const soNo = seedQ.value || (row.so_nos || [])[0] || String(route.query.q || '')
  const parts = [
    routeSoId.value ? `so_id=${routeSoId.value}` : '',
    soNo ? `q=${encodeURIComponent(soNo)}` : '',
    `plan_id=${row.id}`,
    'create=1',
  ].filter(Boolean)
  await router.push(`/purchase/orders?${parts.join('&')}`)
}

async function reversePlan(row: PurchasePlan) {
  try {
    await ElMessageBox.confirm(`反审采购计划 ${row.plan_no}？将回到草稿。`, '反审', { type: 'warning' })
  } catch {
    return
  }
  try {
    await setPurchasePlanStatus(row.id, 'draft')
    ElMessage.success(`${row.plan_no} 已反审`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

async function deletePlan(row: PurchasePlan) {
  const hard = row.status === 'draft' || row.status === 'void'
  const tip = hard
    ? `确认删除采购计划 ${row.plan_no}？删除后不可恢复。`
    : `确认删除采购计划 ${row.plan_no}？将作废该计划（已下推采购单须先作废采购单）。`
  try {
    await ElMessageBox.confirm(tip, '删除采购计划', {
      type: 'warning',
      confirmButtonText: hard ? '删除' : '作废',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  deleting.value = row.id
  try {
    const r = await deletePurchasePlan(row.id)
    ElMessage.success(r.message || '已处理')
    if (expand.value === row.id) expand.value = null
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    deleting.value = null
  }
}

function exportDetail() {
  const row = expanded.value
  const lines = row?.lines || []
  if (!row || !lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `采购计划明细_${row.plan_no}`,
    ['料号', '品名', '数量', '来源', '预计交期', '需求交期', '销售订单'],
    lines.map((l) => [
      l.material_code,
      l.material_name,
      l.qty,
      l.supply_source === 'customer_supply' || l.supply_source === 'customer' ? '客供' : '采购',
      l.promise_date,
      l.due_date,
      l.source_no,
    ]),
  )
}

function openEdit(row: PurchasePlan) {
  editPlanId.value = row.id
  editLines.value = (row.lines || []).map((l) => ({ ...l }))
  editOpen.value = true
}

async function saveLines() {
  saving.value = true
  try {
    await updatePurchasePlanLines(
      editPlanId.value,
      editLines.value.map((l) => ({
        id: l.id,
        supply_source: l.supply_source,
        promise_date: l.promise_date,
        due_date: l.due_date,
        remark: l.remark })),
    )
    ElMessage.success('已保存')
    editOpen.value = false
    await load()
    expand.value = editPlanId.value
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

usePageReload(load)
</script>

<style scoped>
.hint {
  font-size: 12px;
  color: var(--erp-text-muted);
  margin-right: 8px;
}
</style>
