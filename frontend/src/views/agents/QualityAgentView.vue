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
          <el-input v-model="q" clearable placeholder="检验单/来源单/SO" style="width: 200px" @keyup.enter="load" />
          <el-button type="primary" :loading="loading" @click="load">刷新</el-button>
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
          max-height="calc(100vh - 260px)"
        >
          <el-table-column prop="lane_label" label="来源" width="110" />
          <el-table-column prop="doc_no" label="检验单" width="150">
            <template #default="{ row }">{{ row.doc_no || '未建单' }}</template>
          </el-table-column>
          <el-table-column prop="ref_no" label="来源单" width="150" />
          <el-table-column prop="so_no" label="销售单" width="130" />
          <el-table-column label="超期" width="80" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.overdue" type="danger" size="small">是</el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="agent_message" label="智能体说明" min-width="240" show-overflow-tooltip />
          <el-table-column label="操作" width="120" fixed="right">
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
import { fetchQualityAgentBoard, type QualityBoardItem } from '@/api/shopAgents'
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

async function load() {
  loading.value = true
  try {
    await syncAgentBoardQ(route, q)
    board.value = await fetchQualityAgentBoard({ q: q.value || undefined, limit: 40 })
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
