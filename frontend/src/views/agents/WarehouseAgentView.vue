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
          <el-input v-model="q" clearable placeholder="领料单/加工单/SO" style="width: 200px" @keyup.enter="load" />
          <el-button type="primary" :loading="loading" @click="load">刷新</el-button>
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
        <h3
          v-if="(board?.cs_items || []).length"
          style="margin: 0 0 8px; font-size: 14px"
        >
          客供 / 汇合 / 齐套催办
        </h3>
        <el-table
          v-if="(board?.cs_items || []).length"
          v-loading="loading"
          :data="board?.cs_items || []"
          border
          stripe
          size="small"
          style="margin-bottom: 16px"
        >
          <el-table-column prop="so_no" label="销售单" width="140" />
          <el-table-column prop="customer_name" label="客户" width="140" show-overflow-tooltip />
          <el-table-column prop="agent_message" label="智能体说明" min-width="220" show-overflow-tooltip />
          <el-table-column label="操作" width="140" fixed="right">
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
          max-height="calc(100vh - 260px)"
        >
          <el-table-column prop="doc_no" label="领料单" width="150" />
          <el-table-column prop="mo_no" label="加工单" width="140" />
          <el-table-column prop="so_no" label="销售单" width="130" />
          <el-table-column prop="line_count" label="行数" width="70" align="right" />
          <el-table-column label="明细摘要" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">{{ (row.lines_preview || []).join('；') || '—' }}</template>
          </el-table-column>
          <el-table-column prop="agent_message" label="智能体说明" min-width="200" show-overflow-tooltip />
          <el-table-column label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="goMaterial(row)">去确认发料</el-button>
            </template>
          </el-table-column>
        </el-table>
        <h3 style="margin: 16px 0 8px; font-size: 14px">出库 / 发货催办</h3>
        <el-empty v-if="!loading && !(board?.ship_items || []).length" description="暂无待过账出库或待确认发货" />
        <el-table
          v-else
          v-loading="loading"
          :data="board?.ship_items || []"
          border
          stripe
          size="small"
        >
          <el-table-column prop="doc_no" label="单号" width="150" />
          <el-table-column prop="so_no" label="销售单" width="140" />
          <el-table-column prop="customer_name" label="客户" width="140" show-overflow-tooltip />
          <el-table-column prop="agent_message" label="智能体说明" min-width="220" show-overflow-tooltip />
          <el-table-column label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="goShip(row)">
                {{ row.primary_action?.label || '打开' }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { syncAgentBoardQ } from '@/composables/useAgentBoardQuery'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fetchWarehouseAgentBoard, type ShipBoardItem, type WarehouseBoardItem } from '@/api/shopAgents'
import { useTabsStore } from '@/stores/tabs'
import FlowBacklink from '@/components/FlowBacklink.vue'

const route = useRoute()
const router = useRouter()
const tabs = useTabsStore()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : 0
})
const loading = ref(false)
const q = ref(String(route.query.q || ''))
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
  } else if (row.kind === 'pre_production') {
    path = sid ? `/planning/pre-production?${sid}${qPart}` : '/planning/pre-production'
  } else if (row.kind === 'mc_kitting') {
    path = sid ? `/orders?${sid}&open=kit${qPart}` : '/orders?open=kit'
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

async function load() {
  loading.value = true
  try {
    await syncAgentBoardQ(route, q)
    board.value = await fetchWarehouseAgentBoard({ q: q.value || undefined, limit: 40 })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

watch(
  () => [route.query.q, route.query.so_id],
  () => {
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
