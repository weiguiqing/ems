<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">生产智能体</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            下达加工单、按 BOM 生成领料草稿、催入库。确认发料由仓管完成，本岗不扣库存。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input
            v-model="q"
            clearable
            placeholder="加工单/料号/SO"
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
          <el-tag type="warning">待下达 {{ board.counts.release || 0 }}</el-tag>
          <el-tag>待建领料 {{ board.counts.create_issue || 0 }}</el-tag>
          <el-tag type="info">催确认发料 {{ board.counts.urge_pick || 0 }}</el-tag>
          <el-tag type="warning">卡在工序 {{ board.counts.urge_station || 0 }}</el-tag>
          <el-tag>催入库 {{ board.counts.urge_fg || 0 }}</el-tag>
        </div>
        <el-table v-loading="loading" :data="board?.items || []" border stripe size="small" height="100%">
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :min-width="col.minWidth"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <span v-if="col.key === 'agent_message'">{{ row.agent_message }}</span>
              <span v-else>{{ col.prop ? (row as any)[col.prop] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="220" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.primary_action?.executable"
                link
                type="primary"
                size="small"
                :loading="acting === row.mo_id"
                @click="onAct(row)"
              >
                {{ row.primary_action.label }}
              </el-button>
              <el-button
                v-else-if="row.primary_action?.code === 'urge_warehouse'"
                link
                type="warning"
                size="small"
                @click="goWh(row)"
              >
                {{ row.primary_action.label || '去确认发料' }}
              </el-button>
              <el-button
                v-else-if="row.primary_action?.code === 'go_station'"
                link
                type="warning"
                size="small"
                @click="goNav(row)"
              >
                {{ row.primary_action.label || '去过站' }}
              </el-button>
              <el-button
                v-else-if="row.primary_action?.code === 'urge_fg'"
                link
                type="primary"
                size="small"
                @click="goFg(row)"
              >
                去成品入库
              </el-button>
              <el-button link size="small" @click="goMo(row)">加工单</el-button>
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
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  fetchProductionAgentBoard,
  productionAgentAct,
  type ProductionBoardItem } from '@/api/shopAgents'
import { useTabsStore } from '@/stores/tabs'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
const { canOps } = usePagePerms('prd-process')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  minWidth?: number
  tooltip?: boolean
}
const COL_DEFS: ColDef[] = [
  { key: 'mo_no', label: '加工单', prop: 'mo_no', width: 140 },
  { key: 'so_no', label: '销售单', prop: 'so_no', width: 130 },
  { key: 'material_code', label: '成品料号', prop: 'material_code', width: 130, tooltip: true },
  { key: 'status', label: '状态', prop: 'status', width: 90 },
  { key: 'agent_message', label: '智能体判断', prop: 'agent_message', width: 220, minWidth: 220, tooltip: true },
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
  tableKey: 'agents.production',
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
const acting = ref<number | null>(null)
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id'],
    seedFromSoId: true,
  })
const board = ref<{ items: ProductionBoardItem[]; counts: Record<string, number> } | null>(null)

function goWh(row?: ProductionBoardItem) {
  const nav = (row?.primary_action?.navigate || '').trim()
  if (nav) {
    tabs.openTab(nav, row?.primary_action?.label || '确认发料')
    router.push(nav)
    return
  }
  const parts = [
    row?.draft_issue_id ? `id=${row.draft_issue_id}` : '',
    row?.so_id ? `so_id=${row.so_id}` : '',
    row?.draft_issue_no || row?.mo_no
      ? `q=${encodeURIComponent(row.draft_issue_no || row.mo_no || '')}`
      : '',
  ].filter(Boolean)
  if (parts.length) {
    const path = `/warehouse/material?${parts.join('&')}`
    tabs.openTab(path, '确认发料')
    router.push(path)
    return
  }
  const whParts = [
    row?.so_id ? `so_id=${row.so_id}` : '',
    row?.mo_no || q.value
      ? `q=${encodeURIComponent(row?.mo_no || q.value)}`
      : '',
  ].filter(Boolean)
  const whPath = whParts.length ? `/agents/warehouse?${whParts.join('&')}` : '/agents/warehouse'
  tabs.openTab(whPath, '仓管智能体')
  router.push(whPath)
}
function goNav(row: ProductionBoardItem) {
  const nav = (row.primary_action?.navigate || '').trim()
  if (nav) {
    const title = row.primary_action?.label || '过站'
    tabs.openTab(nav, title)
    router.push(nav)
    return
  }
  goFg(row)
}
function goFg(row: ProductionBoardItem) {
  const nav = (row.primary_action?.navigate || '').trim()
  if (nav && row.primary_action?.code === 'urge_fg') {
    tabs.openTab(nav, '生产入库单')
    router.push(nav)
    return
  }
  const parts = [
    row.mo_no ? `q=${encodeURIComponent(row.mo_no)}` : '',
    row.so_id ? `so_id=${row.so_id}` : '',
    row.so_id ? 'create=1' : '',
  ].filter(Boolean)
  const path = parts.length ? `/production/fg-receipt?${parts.join('&')}` : '/production/fg-receipt'
  tabs.openTab(path, '生产入库单')
  router.push(path)
}
function goMo(row: ProductionBoardItem) {
  const parts = [
    row.mo_id ? `id=${row.mo_id}` : '',
    row.mo_no ? `q=${encodeURIComponent(row.mo_no)}` : '',
    row.so_id ? `so_id=${row.so_id}` : '',
  ].filter(Boolean)
  const path = parts.length ? `/production/orders?${parts.join('&')}` : '/production/orders'
  tabs.openTab(path, '生产加工单')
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
    board.value = await fetchProductionAgentBoard({ q: q.value || undefined, limit: 40 })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function onAct(row: ProductionBoardItem) {
  const act = row.primary_action?.code || ''
  try {
    await ElMessageBox.confirm(`生产智能体将对 ${row.mo_no} 执行：${row.primary_action?.label}`, '确认', {
      type: 'warning' })
  } catch {
    return
  }
  acting.value = row.mo_id
  try {
    const r = await productionAgentAct(row.mo_id, act)
    ElMessage.success(r.message + (r.current_owner_label ? `；现责任：${r.current_owner_label}` : ''))
    await load()
    if (act === 'create_issue_draft' && (r.doc_id || r.doc_no)) {
      try {
        await ElMessageBox.confirm('领料草稿已建。下一步：仓管确认发料。', '下一步', {
          type: 'success',
          confirmButtonText: '去确认发料',
          cancelButtonText: '稍后',
        })
        const parts = [
          r.doc_id ? `id=${r.doc_id}` : '',
          row.so_id ? `so_id=${row.so_id}` : '',
          r.doc_no || row.mo_no
            ? `q=${encodeURIComponent(r.doc_no || row.mo_no || '')}`
            : '',
        ].filter(Boolean)
        const path = parts.length ? `/warehouse/material?${parts.join('&')}` : '/warehouse/material'
        tabs.openTab(path, '确认发料')
        router.push(path)
      } catch {
        /* 稍后 */
      }
    } else if (act === 'release_mo') {
      try {
        await ElMessageBox.confirm('加工单已下达。下一步：按 BOM 建领料草稿，或打开加工单。', '下一步', {
          type: 'success',
          confirmButtonText: '看加工单',
          cancelButtonText: '稍后',
        })
        goMo(row)
      } catch {
        /* 稍后 */
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '执行失败')
  } finally {
    acting.value = null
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
