<template>
  <KgwListPage :loading="loading" :total="displayItems.length" :show-search="false" @refresh="load">
    <template #extra-actions>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
    </template>
    <template #filters>
      <el-button size="small" type="primary" plain @click="load">刷新</el-button>
    </template>
    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <el-table v-loading="loading" :data="displayItems" border stripe size="small" max-height="420" highlight-current-row>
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
          <span v-if="col.key === 'line_count'">{{ (row.lines || []).length }}</span>
          <span v-else>{{ col.prop ? row[col.prop as keyof OutPlan] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="220" fixed="right">
        <template #default="{ row }">
          <el-button v-if="row.status === 'draft'" link type="primary" size="small" @click="confirmPlan(row)">
            确认
          </el-button>
          <el-button
            v-if="row.status === 'confirmed' || row.status === 'released'"
            link
            type="success"
            size="small"
            @click="goPushOrders(row)"
          >
            下推委外单
          </el-button>
          <el-button link type="info" size="small" @click="expand = expand === row.id ? null : row.id">
            {{ expand === row.id ? '收起' : '明细' }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <DetailExportBar v-if="expanded" @export="exportDetail">明细 {{ expanded.plan_no }}</DetailExportBar>
    <el-table v-if="expanded" :data="expanded.lines || []" border size="small" max-height="220">
      <el-table-column prop="material_code" label="料号" width="160" />
      <el-table-column prop="material_name" label="品名" min-width="160" />
      <el-table-column prop="qty" label="数量" width="100" />
      <el-table-column prop="process" label="工序" width="120" />
      <el-table-column prop="due_date" label="交期" width="120" />
      <el-table-column prop="source_no" label="销售订单" width="140" />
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
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import DetailExportBar from '@/components/kgw/DetailExportBar.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { downloadExcel } from '@/utils/exportExcel'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import { apiFetch } from '@/api/http'
const { canOps } = usePagePerms('plan-outsource')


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
  { key: 'status', label: '状态', prop: 'status', width: 100, tooltip: false },
  { key: 'line_count', label: '行数', width: 80, tooltip: false },
  { key: 'remark', label: '备注', prop: 'remark', width: 160, tooltip: true },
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
  tableKey: 'planning.outsource-plan',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

type OutPlan = {
  id: number
  plan_no: string
  status: string
  remark: string
  lines?: Array<Record<string, unknown>>
}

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
const items = ref<OutPlan[]>([])
const expand = ref<number | null>(null)
const expanded = computed(() => items.value.find((x) => x.id === expand.value) || null)
const displayItems = computed(() => {
  const sid = routeSoId.value
  const q = focusQ.value
  let list = items.value
  if (sid) {
    const hit = list.filter((r) => {
      const lines = r.lines || []
      return lines.some(
        (l) =>
          Number((l as { source_so_id?: number }).source_so_id || 0) === sid ||
          (q && String(l.source_no || '').toLowerCase().includes(q)),
      )
    })
    if (hit.length) list = hit
  }
  if (!q) return list
  return list.filter((r) => {
    const lines = r.lines || []
    const hitLine = lines.some((l) => String(l.source_no || '').toLowerCase().includes(q))
    return (r.plan_no || '').toLowerCase().includes(q) || hitLine
  })
})

async function load(opts?: { quiet?: boolean }) {
  await ensureInitialSeed()
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    items.value = (await apiFetch<{ items: OutPlan[] }>('/planning/outsource-plans')).items || []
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

async function goPushOrders(row: OutPlan) {
  const soNo =
    seedQ.value ||
    String((row.lines || []).find((l) => l.source_no)?.source_no || '') ||
    String(route.query.q || '')
  const parts = [
    routeSoId.value ? `so_id=${routeSoId.value}` : '',
    soNo ? `q=${encodeURIComponent(soNo)}` : '',
    `plan_id=${row.id}`,
    'create=1',
  ].filter(Boolean)
  await router.push(`/outsource/orders?${parts.join('&')}`)
}

async function confirmPlan(row: OutPlan) {
  try {
    await apiFetch(`/planning/outsource-plans/${row.id}/status`, {
      method: 'POST',
      body: JSON.stringify({ status: 'confirmed' }) })
    ElMessage.success(`${row.plan_no} 已确认`)
    await load()
    const soNo =
      seedQ.value ||
      String((row.lines || []).find((l) => l.source_no)?.source_no || '') ||
      String(route.query.q || '')
    await offerNextStep(
      router,
      {
        ...NextStepPresets.afterOutsourcePlanConfirmed({ q: soNo || undefined }),
        primary: { label: '去委外订单', run: () => goPushOrders(row) },
      },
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
    `委外计划明细_${row.plan_no}`,
    ['料号', '品名', '数量', '工序', '交期', '销售订单'],
    lines.map((l) => [
      String(l.material_code ?? ''),
      String(l.material_name ?? ''),
      Number(l.qty ?? 0),
      String(l.process ?? ''),
      String(l.due_date ?? ''),
      String(l.source_no ?? ''),
    ]),
  )
}

usePageReload(load)
</script>
