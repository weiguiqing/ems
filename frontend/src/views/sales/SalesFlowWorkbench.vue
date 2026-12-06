<template>
  <div class="erp-content flow-mod">
    <div class="erp-page-card flow-mod-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">流程</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            一单一条主链。点左侧订单看当前停在哪一步、该谁做；岗位动作在本页推进或跳到对应模块。
          </p>
        </div>
        <el-button :loading="listLoading || panelLoading" @click="refreshAll">刷新</el-button>
      </div>

      <div class="flow-mod-body">
        <aside class="flow-mod-list">
          <el-input
            v-model="keyword"
            clearable
            size="small"
            placeholder="单号 / 客户 / 料号"
            @keyup.enter="onSearch"
          />
          <el-select v-model="status" clearable size="small" placeholder="状态" style="width: 100%" @change="onSearch">
            <el-option label="草稿" value="draft" />
            <el-option label="已确认" value="confirmed" />
            <el-option label="计划中" value="planning" />
            <el-option label="执行中" value="executing" />
            <el-option label="部分出货" value="partial_shipped" />
          </el-select>
          <el-button type="primary" size="small" @click="onSearch">查询</el-button>
          <el-table
            v-loading="listLoading"
            :data="rows"
            stripe
            border
            size="small"
            height="100%"
            highlight-current-row
            @row-click="(row: FlowOrderRow) => selectSo(row.id)"
          >
            <el-table-column prop="so_no" label="订单号" min-width="120" show-overflow-tooltip />
            <el-table-column prop="customer_name" label="客户" min-width="90" show-overflow-tooltip />
            <el-table-column prop="next_step_label" label="当前步骤" min-width="130" show-overflow-tooltip />
          </el-table>
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            layout="total, prev, next"
            small
            @current-change="onPageChange"
          />
        </aside>
        <section class="flow-mod-detail">
          <SoFlowPanel v-if="soId" ref="panelRef" :so-id="soId" @need-bom="goBindBom" />
          <p v-else class="flow-mod-empty">在左侧选一张订单，查看并推进该单流程。</p>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fetchFlowOrders, type FlowOrderRow } from '@/api/flow'
import { salesOrdersBindPath } from '@/api/sales'
import SoFlowPanel from '@/components/sales/SoFlowPanel.vue'
import { useEmsDataSync } from '@/composables/useEmsDataSync'
import { usePersistedPager } from '@/composables/usePersistedPager'

const route = useRoute()
const router = useRouter()

const keyword = ref('')
const status = ref('')
const { page, pageSize, applyCurrentPage } = usePersistedPager({ key: 'sales.flow', defaultPageSize: 50 })
const total = ref(0)
const rows = ref<FlowOrderRow[]>([])
const listLoading = ref(false)
const soId = ref<number | undefined>()
const panelLoading = ref(false)
const panelRef = ref<{ load: () => Promise<void> } | null>(null)

async function loadList() {
  listLoading.value = true
  try {
    const res = await fetchFlowOrders({
      q: keyword.value,
      status: status.value,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = res.items || []
    total.value = res.total || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载流程列表失败')
  } finally {
    listLoading.value = false
  }
}

function onSearch() {
  page.value = 1
  void loadList()
}

function onPageChange(p: number) {
  if (!applyCurrentPage(p)) return
  void loadList()
}

function selectSo(id: number) {
  soId.value = id
  router.replace({ path: '/flow', query: { ...route.query, so_id: String(id) } })
}

async function applyRouteSo() {
  const n = Number(route.query.so_id || 0)
  if (Number.isFinite(n) && n > 0) {
    soId.value = n
    await nextTick()
    await reloadPanel(false)
  } else {
    soId.value = undefined
  }
}

async function reloadPanel(showBtnLoading: boolean) {
  if (!panelRef.value?.load) return
  if (showBtnLoading) panelLoading.value = true
  try {
    await panelRef.value.load()
  } finally {
    if (showBtnLoading) panelLoading.value = false
  }
}

async function refreshAll() {
  await loadList()
  await reloadPanel(true)
}

function goBindBom() {
  if (!soId.value) return
  router.push(salesOrdersBindPath(soId.value))
}

watch(
  () => route.query.so_id,
  () => {
    void applyRouteSo()
  },
)

useEmsDataSync(
  (detail) => {
    const force = !!detail.force || detail.source === 'tab-refresh'
    if (!force) return
    if (soId.value) void reloadPanel(false)
    void loadList()
  },
  (d) => !d.soId || !soId.value || d.soId === soId.value,
)

onMounted(async () => {
  await loadList()
  await applyRouteSo()
})

// keep-alive 切回保留界面，不自动重拉；需更新时点页签「刷新」
</script>

<style scoped>
.flow-mod-card {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}
.flow-mod-body {
  display: grid;
  grid-template-columns: minmax(280px, 360px) 1fr;
  gap: 12px;
  flex: 1;
  min-height: 0;
  padding: 0 12px 12px;
}
.flow-mod-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 420px;
}
.flow-mod-detail {
  min-width: 0;
  overflow: auto;
}
.flow-mod-empty {
  color: var(--erp-text-muted);
  padding: 24px 8px;
}
</style>
