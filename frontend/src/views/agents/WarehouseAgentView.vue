<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">仓管智能体</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            待确认发料、待过账出库、待确认发货。智能体<strong>不自动扣账</strong>，请打开对应单据由仓管人工确认。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input
            v-model="q"
            clearable
            placeholder="领料单/加工单/SO"
            style="width: 200px"
            @keyup.enter="onSearch"
            @clear="onClearSearch"
          />
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="pickLayoutOpen = true">
            列设置
          </el-button>
          <el-button type="primary" :loading="loading" @click="onSearch">查询</el-button>
          <el-button :loading="loading" @click="load">刷新</el-button>
          <el-button @click="goMaterial">打开领料页</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <div v-if="board" class="summary">
          <el-tag type="warning">待确认发料 {{ board.counts.pending_confirm || 0 }}</el-tag>
          <el-tag type="warning">汇合/齐套 {{ board.counts.pending_hub || 0 }}</el-tag>
          <el-tag>待出库/发货 {{ board.counts.pending_issue || 0 }}</el-tag>
          <el-tag type="info">待确认发货 {{ board.counts.pending_delivery || 0 }}</el-tag>
          <el-tag type="info">策略：仅催办（C）</el-tag>
        </div>
        <div
          v-if="(board?.cs_items || []).length"
          style="margin: 0 0 8px; display: flex; align-items: center; gap: 8px"
        >
          <h3 style="margin: 0; font-size: 14px">客供 / 汇合 / 齐套催办</h3>
          <el-button size="small" plain @click="csLayoutOpen = true">列设置</el-button>
        </div>
        <el-table
          v-if="(board?.cs_items || []).length"
          v-loading="loading"
          :data="board?.cs_items || []"
          border
          stripe
          size="small"
          style="margin-bottom: 16px"
        >
          <el-table-column
            v-for="col in csVisibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="csColSizeProps(col.key, col.width)"
            :show-overflow-tooltip="col.tooltip"
          />
          <el-table-column v-if="canOps" label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="warning" size="small" @click="goCs(row)">
                {{ row.primary_action?.label || '去处理' }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-if="!loading && !(board?.items || []).length" description="暂无待确认领料草稿" />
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
            v-for="col in pickVisibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="pickColSizeProps(col.key, col.width)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <span v-if="col.key === 'lines_preview'">{{ (row.lines_preview || []).join('；') || '—' }}</span>
              <span v-else>{{ col.prop ? (row as any)[col.prop] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="goMaterial(row)">去确认发料</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div style="margin: 16px 0 8px; display: flex; align-items: center; gap: 8px">
          <h3 style="margin: 0; font-size: 14px">出库 / 发货催办</h3>
          <el-button size="small" plain @click="shipLayoutOpen = true">列设置</el-button>
        </div>
        <el-empty v-if="!loading && !(board?.ship_items || []).length" description="暂无待过账出库或待确认发货" />
        <el-table
          v-else
          v-loading="loading"
          :data="board?.ship_items || []"
          border
          stripe
          size="small"
        >
          <el-table-column
            v-for="col in shipVisibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="shipColSizeProps(col.key, col.width)"
            :show-overflow-tooltip="col.tooltip"
          />
          <el-table-column v-if="canOps" label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="goShip(row)">
                {{ row.primary_action?.label || '打开' }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <TableLayoutDialog
          v-model="pickLayoutOpen"
          :order="pickOrder"
          :widths="pickWidths"
          :visible="pickVisible"
          :order-labels="PICK_LABELS"
          :default-order="PICK_ORDER"
          :default-widths="PICK_WIDTHS"
          @apply="applyPickLayout"
        />
        <TableLayoutDialog
          v-model="csLayoutOpen"
          :order="csOrder"
          :widths="csWidths"
          :visible="csVisible"
          :order-labels="CS_LABELS"
          :default-order="CS_ORDER"
          :default-widths="CS_WIDTHS"
          @apply="applyCsLayout"
        />
        <TableLayoutDialog
          v-model="shipLayoutOpen"
          :order="shipOrder"
          :widths="shipWidths"
          :visible="shipVisible"
          :order-labels="SHIP_LABELS"
          :default-order="SHIP_ORDER"
          :default-widths="SHIP_WIDTHS"
          @apply="applyShipLayout"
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
import { fetchWarehouseAgentBoard, type ShipBoardItem, type WarehouseBoardItem } from '@/api/shopAgents'
import { useTabsStore } from '@/stores/tabs'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
const { canOps } = usePagePerms('stock-inbound')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  minWidth?: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const PICK_COLS: ColDef[] = [
  { key: 'doc_no', label: '领料单', prop: 'doc_no', width: 150 },
  { key: 'mo_no', label: '加工单', prop: 'mo_no', width: 140 },
  { key: 'so_no', label: '销售单', prop: 'so_no', width: 130 },
  { key: 'line_count', label: '行数', prop: 'line_count', width: 70, align: 'right' },
  { key: 'lines_preview', label: '明细摘要', width: 200, minWidth: 200, tooltip: true },
  { key: 'agent_message', label: '智能体说明', prop: 'agent_message', width: 200, minWidth: 200, tooltip: true },
]
const PICK_ORDER = PICK_COLS.map((c) => c.key)
const PICK_WIDTHS = Object.fromEntries(PICK_COLS.map((c) => [c.key, c.width])) as Record<string, number>
const PICK_LABELS = PICK_COLS.map((c) => ({ key: c.key, label: c.label }))
const pickMeta = Object.fromEntries(PICK_COLS.map((c) => [c.key, c])) as Record<string, ColDef>
const {
  order: pickOrder,
  widths: pickWidths,
  visible: pickVisible,
  colWidth: pickColWidth,
  colSizeProps: pickColSizeProps,
  isColVisible: pickIsVisible,
  applyLayout: applyPickLayout,
} = useTableLayout({
  tableKey: 'agents.warehouse.pick',
  defaultOrder: [...PICK_ORDER],
  defaultWidths: { ...PICK_WIDTHS },
  flexKeys: ['doc_no', 'mo_no', 'so_no', 'lines_preview', 'agent_message'],
})
const pickLayoutOpen = ref(false)
const pickVisibleCols = computed(() =>
  pickOrder.value.map((k) => pickMeta[k]).filter((c): c is ColDef => !!c && pickIsVisible(c.key)),
)

const CS_COLS: ColDef[] = [
  { key: 'so_no', label: '销售单', prop: 'so_no', width: 140 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 140, tooltip: true },
  { key: 'agent_message', label: '智能体说明', prop: 'agent_message', width: 220, minWidth: 220, tooltip: true },
]
const CS_ORDER = CS_COLS.map((c) => c.key)
const CS_WIDTHS = Object.fromEntries(CS_COLS.map((c) => [c.key, c.width])) as Record<string, number>
const CS_LABELS = CS_COLS.map((c) => ({ key: c.key, label: c.label }))
const csMeta = Object.fromEntries(CS_COLS.map((c) => [c.key, c])) as Record<string, ColDef>
const {
  order: csOrder,
  widths: csWidths,
  visible: csVisible,
  colWidth: csColWidth,
  colSizeProps: csColSizeProps,
  isColVisible: csIsVisible,
  applyLayout: applyCsLayout,
} = useTableLayout({
  tableKey: 'agents.warehouse.cs',
  defaultOrder: [...CS_ORDER],
  defaultWidths: { ...CS_WIDTHS },
  flexKeys: ['so_no', 'customer_name', 'agent_message'],
})
const csLayoutOpen = ref(false)
const csVisibleCols = computed(() =>
  csOrder.value.map((k) => csMeta[k]).filter((c): c is ColDef => !!c && csIsVisible(c.key)),
)

const SHIP_COLS: ColDef[] = [
  { key: 'doc_no', label: '单号', prop: 'doc_no', width: 150 },
  { key: 'so_no', label: '销售单', prop: 'so_no', width: 140 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 140, tooltip: true },
  { key: 'agent_message', label: '智能体说明', prop: 'agent_message', width: 220, minWidth: 220, tooltip: true },
]
const SHIP_ORDER = SHIP_COLS.map((c) => c.key)
const SHIP_WIDTHS = Object.fromEntries(SHIP_COLS.map((c) => [c.key, c.width])) as Record<string, number>
const SHIP_LABELS = SHIP_COLS.map((c) => ({ key: c.key, label: c.label }))
const shipMeta = Object.fromEntries(SHIP_COLS.map((c) => [c.key, c])) as Record<string, ColDef>
const {
  order: shipOrder,
  widths: shipWidths,
  visible: shipVisible,
  colWidth: shipColWidth,
  colSizeProps: shipColSizeProps,
  isColVisible: shipIsVisible,
  applyLayout: applyShipLayout,
} = useTableLayout({
  tableKey: 'agents.warehouse.ship',
  defaultOrder: [...SHIP_ORDER],
  defaultWidths: { ...SHIP_WIDTHS },
  flexKeys: ['doc_no', 'so_no', 'customer_name', 'agent_message'],
})
const shipLayoutOpen = ref(false)
const shipVisibleCols = computed(() =>
  shipOrder.value.map((k) => shipMeta[k]).filter((c): c is ColDef => !!c && shipIsVisible(c.key)),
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
const board = ref<{
  items: WarehouseBoardItem[]
  cs_items?: ShipBoardItem[]
  ship_items?: ShipBoardItem[]
  counts: Record<string, number>
} | null>(null)

function goCs(row: ShipBoardItem) {
  const nav = (row.primary_action?.navigate || '').trim()
  if (nav) {
    tabs.openTab(nav, row.primary_action?.label || '催办')
    router.push(nav)
    return
  }
  const seed = (row.so_no || '').trim()
  const qPart = seed ? `&q=${encodeURIComponent(seed)}` : ''
  const sid = row.so_id ? `so_id=${row.so_id}` : ''
  let path = '/warehouse/customer-supply'
  if (row.kind === 'material_inbound') {
    path = sid ? `/warehouse/material-inbounds?${sid}${qPart}` : '/warehouse/material-inbounds'
  } else if (row.kind === 'pre_production' || row.kind === 'mc_kitting') {
    path = sid ? `/planning/mc-workbench?${sid}${qPart}` : '/planning/mc-workbench'
  } else if (row.so_id) {
    path = `/warehouse/material-inbounds?so_id=${row.so_id}${qPart}`
  }
  tabs.openTab(path, row.primary_action?.label || '物料入库')
  router.push(path)
}

function goMaterial(row?: WarehouseBoardItem) {
  if (!row) {
    const parts = [
      routeSoId.value ? `so_id=${routeSoId.value}` : '',
      q.value.trim() ? `q=${encodeURIComponent(q.value.trim())}` : '',
    ].filter(Boolean)
    const path = parts.length ? `/warehouse/material?${parts.join('&')}` : '/warehouse/material'
    tabs.openTab(path, '生产领料单')
    router.push(path)
    return
  }
  const base = (row.primary_action?.navigate || '/warehouse/material').split('?')[0]
  const parts = [
    row.doc_id ? `id=${row.doc_id}` : '',
    row.so_id ? `so_id=${row.so_id}` : '',
    row.doc_no || row.mo_no ? `q=${encodeURIComponent(row.doc_no || row.mo_no)}` : '',
  ].filter(Boolean)
  const path = parts.length ? `${base}?${parts.join('&')}` : base
  tabs.openTab(path, '生产领料单')
  router.push(path)
}

function goShip(row: ShipBoardItem) {
  const nav = (row.primary_action?.navigate || '').trim()
  if (nav.includes('?') || nav.includes('id=') || nav.includes('so_id=')) {
    tabs.openTab(nav, row.primary_action?.label || '出库发货')
    router.push(nav)
    return
  }
  const base = (nav || '/shipping/issues').split('?')[0]
  const parts = [
    row.doc_id ? `id=${row.doc_id}` : '',
    row.so_id ? `so_id=${row.so_id}` : '',
    row.so_no || row.doc_no ? `q=${encodeURIComponent(row.so_no || row.doc_no)}` : '',
  ].filter(Boolean)
  const path = parts.length ? `${base}?${parts.join('&')}` : base
  tabs.openTab(path, row.primary_action?.label || '出库发货')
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
    board.value = await fetchWarehouseAgentBoard({ q: q.value || undefined, limit: 40 })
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
