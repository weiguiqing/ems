<template>
  <KgwListPage :loading="loading" :total="items.length" :show-search="false" @refresh="load">
    <template #extra-actions>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
    </template>
    <template #filters>
      <el-input
        v-model="soNo"
        clearable
        size="small"
        placeholder="销售单号"
        style="width: 180px"
        @keyup.enter="onSearch"
        @clear="onClearSearch"
      />
      <el-button size="small" :loading="readyLoading" @click="onSearch">检查汇合</el-button>
      <el-button
        size="small"
        type="primary"
        :loading="creating"
        :disabled="!readiness?.ready || !(soNo.trim() || routeSoId || readiness?.so_no)"
        @click="createPlan"
      >
        从订单生成
      </el-button>
      <el-button size="small" type="primary" plain @click="onSearch">查询</el-button>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <div v-if="readiness" class="ready-bar">
      <el-tag :type="readiness.ready ? 'success' : 'warning'" size="small">
        {{ readiness.inbound_hub_label || (readiness.ready ? '可生成' : '未就绪') }}
      </el-tag>
      <span>{{ readiness.so_no }} · {{ readiness.customer_name || '—' }} · {{ readiness.message }}</span>
    </div>

    <el-table v-loading="loading" :data="items" border stripe size="small" max-height="400" highlight-current-row>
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
          <el-tag v-if="col.key === 'status'" :type="statusTag(row.status)" size="small" effect="plain">
            {{ row.status_label }}
          </el-tag>
          <span v-else-if="col.key === 'line_qty'">{{ row.line_count ?? '—' }} / {{ row.total_qty ?? '—' }}</span>
          <span v-else>{{ col.prop ? row[col.prop as keyof PreProductionPlan] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button v-if="row.status === 'draft'" link type="primary" size="small" @click="confirmPlan(row)">
            确认
          </el-button>
          <el-button link type="info" size="small" @click="expand = expand === row.id ? null : row.id">
            {{ expand === row.id ? '收起' : '明细' }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <DetailExportBar v-if="expanded" @export="exportDetail">明细 {{ expanded.plan_no }}</DetailExportBar>
    <el-table v-if="expanded" :data="expanded.lines || []" border size="small" max-height="200">
      <el-table-column prop="material_code" label="料号" width="160" />
      <el-table-column prop="material_name" label="品名" min-width="160" />
      <el-table-column prop="qty" label="数量" width="100" />
      <el-table-column prop="unit" label="单位" width="80" />
      <el-table-column prop="due_date" label="交期" width="120" />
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
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import DetailExportBar from '@/components/kgw/DetailExportBar.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { downloadExcel } from '@/utils/exportExcel'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  createPreProductionFromSo,
  fetchPreProductionPlans,
  fetchPreProductionReadiness,
  setPreProductionStatus,
  type PreProductionPlan,
  type PreProductionReadiness,
} from '@/api/preProduction'

const { canOps } = usePagePerms('plan-mc-workbench')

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
  { key: 'so_no', label: '销售订单', prop: 'so_no', width: 140, tooltip: false },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120, tooltip: true },
  { key: 'status', label: '状态', prop: 'status_label', width: 90, tooltip: false },
  { key: 'inbound_hub', label: '入库汇合', prop: 'inbound_hub_label', width: 110, tooltip: false },
  { key: 'line_qty', label: '行数/数量', width: 110, tooltip: false },
  { key: 'created_by', label: '创建人', prop: 'created_by', width: 100, tooltip: false },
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
  tableKey: 'planning.pre-production-plan',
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
const loading = ref(false)
const readyLoading = ref(false)
const creating = ref(false)
const { q: soNo, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id', 'id'],
    seedFromSoId: true,
  })
const readiness = ref<PreProductionReadiness | null>(null)
const items = ref<PreProductionPlan[]>([])
const expand = ref<number | null>(null)
const expanded = computed(() => items.value.find((x) => x.id === expand.value) || null)

function statusTag(st: string) {
  if (st === 'confirmed' || st === 'released') return 'success'
  if (st === 'void') return 'info'
  return 'warning'
}

let offeredCreateFromReady = false

async function maybeOfferCreateFromReady() {
  if (offeredCreateFromReady) return
  if (Number(route.query.id || 0) > 0) return
  if (!readiness.value?.ready) return
  if (items.value.some((p) => p.status !== 'void')) return
  offeredCreateFromReady = true
  try {
    await ElMessageBox.confirm('物料汇合已就绪。是否生成预生产计划？', '生成预生产', {
      type: 'info',
      confirmButtonText: '生成',
      cancelButtonText: '稍后',
    })
    await createPlan()
  } catch {
    /* 稍后 */
  }
}

async function checkReady() {
  if (!soNo.value.trim()) {
    ElMessage.warning('请输入销售单号')
    return
  }
  readyLoading.value = true
  try {
    readiness.value = await fetchPreProductionReadiness(soNo.value.trim())
    await maybeOfferCreateFromReady()
  } catch (e) {
    readiness.value = null
    ElMessage.error(e instanceof Error ? e.message : '检查失败')
  } finally {
    readyLoading.value = false
  }
}

async function onSearch() {
  await syncRouteFromInput()
  await load()
  if (soNo.value.trim()) await checkReady()
}

async function onClearSearch() {
  soNo.value = ''
  readiness.value = null
  await syncRouteFromInput()
  await load()
}

async function load(opts?: { quiet?: boolean }) {
  await ensureInitialSeed()
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const res = await fetchPreProductionPlans({ so_no: soNo.value.trim() || undefined })
    items.value = res.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function createPlan() {
  const soId = routeSoId.value
  const no = soNo.value.trim() || String(readiness.value?.so_no || '').trim()
  if (!(soId || no)) {
    ElMessage.warning('请先输入销售单号（或从订单流程带 so_id 打开本页）再生成预生产计划')
    readiness.value = null
    return
  }
  creating.value = true
  try {
    const plan = await createPreProductionFromSo({
      so_no: no,
      so_id: soId,
    })
    ElMessage.success(`已生成 ${plan.plan_no}`)
    expand.value = plan.id
    await load()
    await checkReady()
    await offerNextStep(
      router,
      NextStepPresets.afterPreProdCreated({ onConfirm: () => confirmPlan(plan) }),
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '生成失败')
  } finally {
    creating.value = false
  }
}

async function confirmPlan(row: PreProductionPlan) {
  try {
    await setPreProductionStatus(row.id, 'confirmed')
    ElMessage.success(`${row.plan_no} 已确认`)
    await load()
    await offerNextStep(
      router,
      NextStepPresets.afterPreProdConfirmed({
        so_id: row.so_id || routeSoId.value || readiness.value?.so_id || null,
        q: row.so_no || soNo.value.trim(),
      }),
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '确认失败')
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
    `预生产计划明细_${row.plan_no}`,
    ['料号', '品名', '数量', '单位', '交期'],
    lines.map((l) => [l.material_code, l.material_name, l.qty, l.unit, l.due_date]),
  )
}

function focusPlanFromQuery() {
  const id = Number(route.query.id || 0)
  if (id > 0) expand.value = id
}

async function bootstrapFromRoute() {
  await load()
  focusPlanFromQuery()
  if (soNo.value.trim()) await checkReady()
}

watch(
  () => soNo.value.trim(),
  (v) => {
    if (!v) {
      readiness.value = null
      offeredCreateFromReady = false
    }
  },
)

watch(
  () => [route.query.so_id, route.query.q, route.query.id],
  async () => {
    offeredCreateFromReady = false
    if (isSyncingFromInput()) return
    await seedFromRoute()
    await load()
    focusPlanFromQuery()
    if (soNo.value.trim()) await checkReady()
  },
)

usePageReload(load)
onMounted(() => {
  void bootstrapFromRoute()
})
</script>

<style scoped>
.ready-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin: 8px 10px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
</style>
