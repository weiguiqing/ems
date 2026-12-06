<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">品质智能体</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            汇总采购来料、生产检验、委外来料的待判定。<strong>不自动写合格或不合格</strong>，请在原检验页由品质人员判定。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input
            v-model="q"
            clearable
            placeholder="检验单/来源单/SO"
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
          <el-tag type="warning">采购来料 {{ board.counts.purchase || 0 }}</el-tag>
          <el-tag type="success">生产检验 {{ board.counts.production || 0 }}</el-tag>
          <el-tag>委外来料 {{ board.counts.outsource || 0 }}</el-tag>
          <el-tag type="danger">超 48 小时 {{ board.counts.overdue || 0 }}</el-tag>
        </div>
        <el-empty v-if="!loading && !(board?.items || []).length" description="暂无待检" />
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
              <span v-if="col.key === 'doc_no'">{{ row.doc_no || '未建单' }}</span>
              <template v-else-if="col.key === 'overdue'">
                <el-tag v-if="row.overdue" type="danger" size="small">是</el-tag>
                <span v-else>—</span>
              </template>
              <span v-else>{{ col.prop ? (row as any)[col.prop] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="120" fixed="right">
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
import { fetchQualityAgentBoard, type QualityBoardItem } from '@/api/shopAgents'
import { useTabsStore } from '@/stores/tabs'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
const { canOps } = usePagePerms('qc-dashboard')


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
  { key: 'lane_label', label: '来源', prop: 'lane_label', width: 110 },
  { key: 'doc_no', label: '检验单', prop: 'doc_no', width: 150 },
  { key: 'ref_no', label: '来源单', prop: 'ref_no', width: 150 },
  { key: 'so_no', label: '销售单', prop: 'so_no', width: 130 },
  { key: 'overdue', label: '超期', width: 80, align: 'center' },
  { key: 'agent_message', label: '智能体说明', prop: 'agent_message', width: 240, minWidth: 240, tooltip: true },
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
  tableKey: 'agents.quality',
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
const board = ref<{ items: QualityBoardItem[]; counts: Record<string, number> } | null>(null)

function go(row: QualityBoardItem) {
  const nav = (row.primary_action?.navigate || '').trim()
  if (nav.includes('?') || nav.includes('id=') || nav.includes('so_id=')) {
    tabs.openTab(nav, row.primary_action?.label || '品质检验')
    router.push(nav)
    return
  }
  const base = (nav || '/production/qa').split('?')[0]
  const parts = [
    row.doc_id ? `id=${row.doc_id}` : '',
    row.so_id ? `so_id=${row.so_id}` : '',
    row.doc_no || row.ref_no || row.so_no
      ? `q=${encodeURIComponent(row.doc_no || row.ref_no || row.so_no || '')}`
      : '',
  ].filter(Boolean)
  const path = parts.length ? `${base}?${parts.join('&')}` : base
  tabs.openTab(path, row.primary_action?.label || '品质检验')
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
    board.value = await fetchQualityAgentBoard({ q: q.value || undefined, limit: 40 })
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
