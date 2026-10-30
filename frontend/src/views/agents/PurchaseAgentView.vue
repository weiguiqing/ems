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
          <el-input v-model="q" clearable placeholder="采购单/计划/供应商" style="width: 200px" @keyup.enter="load" />
          <el-button type="primary" :loading="loading" @click="load">刷新</el-button>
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
          max-height="calc(100vh - 260px)"
        >
          <el-table-column prop="po_no" label="采购单" width="140">
            <template #default="{ row }">{{ row.po_no || '—' }}</template>
          </el-table-column>
          <el-table-column prop="plan_no" label="采购计划" width="140" />
          <el-table-column prop="supplier_name" label="供应商" width="140" show-overflow-tooltip />
          <el-table-column prop="so_no" label="来源单" width="130" show-overflow-tooltip />
          <el-table-column prop="due_date" label="交期" width="110" />
          <el-table-column prop="open_qty" label="未到" width="80" align="right" />
          <el-table-column prop="agent_message" label="智能体说明" min-width="220" show-overflow-tooltip />
          <el-table-column label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="go(row)">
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
import { fetchPurchaseAgentBoard, type PurchaseBoardItem } from '@/api/shopAgents'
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

async function load() {
  loading.value = true
  try {
    await syncAgentBoardQ(route, q)
    board.value = await fetchPurchaseAgentBoard({ q: q.value || undefined, limit: 40 })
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
