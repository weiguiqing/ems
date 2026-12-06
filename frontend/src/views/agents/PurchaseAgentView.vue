<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">采购智能体</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            跟催下推、确认与到货。<strong>不改价、不关单、不自动入库</strong>。计划下推仍由 PMC 执行。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input
            v-model="q"
            clearable
            placeholder="采购单/计划/供应商"
            style="width: 200px"
            @keyup.enter="onSearch"
            @clear="onClearSearch"
          />
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button type="primary" :loading="loading" @click="onSearch">查询</el-button>
          <el-button :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <div v-if="board" class="summary">
          <el-tag type="warning">待下推 {{ board.counts.urge_push || 0 }}</el-tag>
          <el-tag>待确认 {{ board.counts.urge_confirm || 0 }}</el-tag>
          <el-tag type="danger">待到货 {{ board.counts.urge_arrival || 0 }}</el-tag>
          <el-tag type="info">待送检 {{ board.counts.urge_inspect || 0 }}</el-tag>
          <el-tag>待入库过账 {{ board.counts.urge_post || 0 }}</el-tag>
        </div>
        <el-empty v-if="!loading && !(board?.items || []).length" description="暂无采购跟催" />
        <el-table
          v-else
          v-loading="loading"
          :data="board?.items || []"
          border
          stripe
          size="small"
          height="100%"
        >
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :min-width="col.minWidth"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <span v-if="col.key === 'po_no'">{{ row.po_no || '—' }}</span>
              <span v-else>{{ col.prop ? (row as any)[col.prop] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="go(row)">
                {{ row.primary_action?.label || '打开' }}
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
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fetchPurchaseAgentBoard, type PurchaseBoardItem } from '@/api/shopAgents'
import { useTabsStore } from '@/stores/tabs'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
const { canOps } = usePagePerms('prd-purchase-order')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  minWidth?: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}
const COL_DEFS: ColDef[] = [
  { key: 'po_no', label: '采购单', prop: 'po_no', width: 140 },
  { key: 'plan_no', label: '采购计划', prop: 'plan_no', width: 140 },
  { key: 'supplier_name', label: '供应商', prop: 'supplier_name', width: 140, tooltip: true },
  { key: 'so_no', label: '来源单', prop: 'so_no', width: 130, tooltip: true },
  { key: 'due_date', label: '交期', prop: 'due_date', width: 110 },
  { key: 'open_qty', label: '未到', prop: 'open_qty', width: 80, align: 'right' },
  { key: 'agent_message', label: '智能体说明', prop: 'agent_message', width: 220, minWidth: 220, tooltip: true },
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
  tableKey: 'agents.purchase',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const router = useRouter()
const tabs = useTabsStore()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : 0
})
const loading = ref(false)
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id'],
    seedFromSoId: true,
  })
const board = ref<{ items: PurchaseBoardItem[]; counts: Record<string, number> } | null>(null)

function go(row: PurchaseBoardItem) {
  const nav = (row.primary_action?.navigate || '').trim()
  if (nav.includes('?') || nav.includes('so_id=') || nav.includes('id=')) {
    tabs.openTab(nav, row.primary_action?.label || '采购')
    router.push(nav)
    return
  }
  const parts = [
    row.po_id ? `id=${row.po_id}` : '',
    row.plan_id && !row.po_id ? `plan_id=${row.plan_id}` : '',
    row.plan_id && !row.po_id ? 'create=1' : '',
    row.so_id ? `so_id=${row.so_id}` : '',
    row.po_no || row.so_no || row.plan_no
      ? `q=${encodeURIComponent(row.po_no || row.so_no || row.plan_no || '')}`
      : '',
  ].filter(Boolean)
  const base =
    row.plan_id && !row.po_id
      ? '/purchase/orders'
      : (nav || '/purchase/orders').split('?')[0]
  const path = parts.length ? `${base}?${parts.join('&')}` : base
  tabs.openTab(path, row.primary_action?.label || '采购')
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
    board.value = await fetchPurchaseAgentBoard({ q: q.value || undefined, limit: 40 })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

watch(
  () => [route.query.q, route.query.so_id],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    void load()
  },
)

usePageReload(load)
</script>

<style scoped>
.summary {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
</style>
