<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">订单智能体中心</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            主智能体编排：销售确认后指定当前责任岗。PMC 可连续推进计划主链；领料/发料/过账等卡点交给对应岗位（不自动扣账）。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input v-model="q" clearable placeholder="单号/客户" style="width: 180px" @keyup.enter="load" />
          <el-select v-model="owner" clearable placeholder="责任岗" style="width: 140px" @change="load">
            <el-option label="全部" value="" />
            <el-option label="销售" value="sales" />
            <el-option label="工程" value="engineering" />
            <el-option label="PMC" value="pmc" />
            <el-option label="采购" value="purchase" />
            <el-option label="生产" value="production" />
            <el-option label="仓管" value="warehouse" />
            <el-option label="品质" value="quality" />
            <el-option label="财务（人工）" value="finance" />
            <el-option label="人工" value="human" />
          </el-select>
          <el-button type="primary" :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <div v-if="board" class="summary">
          <el-tag>销售 {{ board.counts.sales || 0 }}</el-tag>
          <el-tag type="warning">PMC {{ board.counts.pmc || 0 }}</el-tag>
          <el-tag>采购 {{ board.counts.purchase || 0 }}</el-tag>
          <el-tag type="success">生产 {{ board.counts.production || 0 }}</el-tag>
          <el-tag type="info">仓管 {{ board.counts.warehouse || 0 }}</el-tag>
          <el-tag type="danger">品质 {{ board.counts.quality || 0 }}</el-tag>
          <el-tag>财务（人工） {{ board.counts.finance || 0 }}</el-tag>
          <el-tag type="danger">人工 {{ board.counts.human || 0 }}</el-tag>
          <el-tag>本页 {{ board.total }}</el-tag>
        </div>

        <el-table
          v-loading="loading"
          :data="board?.items || []"
          border
          stripe
          size="small"
          max-height="calc(100vh - 260px)"
        >
          <el-table-column prop="so_no" label="销售单号" width="140" show-overflow-tooltip />
          <el-table-column prop="customer_name" label="客户" width="120" show-overflow-tooltip />
          <el-table-column prop="status_name" label="状态" width="90" />
          <el-table-column label="当前责任" width="120">
            <template #default="{ row }">
              <el-tag :type="ownerTag(row.current_owner_agent)" size="small" effect="plain">
                {{ row.current_owner_label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="stop_reason" label="停因 / 待办" min-width="200" show-overflow-tooltip />
          <el-table-column prop="suggested_action" label="建议动作" width="160" show-overflow-tooltip />
          <el-table-column label="操作" width="300" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.navigate"
                link
                type="warning"
                size="small"
                @click="goNav(row)"
              >
                {{ row.suggested_action || '去处理' }}
              </el-button>
              <el-button
                v-if="row.can_dispatch_pmc"
                link
                type="primary"
                size="small"
                :loading="acting === row.so_id"
                @click="onDispatchPmc(row)"
              >
                交给PMC推进
              </el-button>
              <el-button
                v-if="row.current_owner_agent === 'purchase'"
                link
                type="primary"
                size="small"
                @click="goPurchase(row)"
              >
                采购智能体
              </el-button>
              <el-button
                v-if="row.current_owner_agent === 'production'"
                link
                type="success"
                size="small"
                @click="goProd(row)"
              >
                生产智能体
              </el-button>
              <el-button
                v-if="row.current_owner_agent === 'quality'"
                link
                type="danger"
                size="small"
                @click="goQuality(row)"
              >
                品质智能体
              </el-button>
              <el-button
                v-if="row.current_owner_agent === 'warehouse'"
                link
                type="warning"
                size="small"
                @click="goWh(row)"
              >
                仓管智能体
              </el-button>
              <el-button
                v-if="row.current_owner_agent === 'engineering'"
                link
                type="warning"
                size="small"
                @click="goNav(row)"
              >
                去核对工序
              </el-button>
              <el-button link type="primary" size="small" @click="goFlow(row.so_id)">打开进度</el-button>
              <el-button
                v-if="row.current_owner_agent === 'pmc'"
                link
                size="small"
                @click="goPmc(row)"
              >
                PMC台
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
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  dispatchPmc,
  fetchOrchestratorBoard,
  type OrchestratorBoard,
  type OrchestratorItem } from '@/api/orchestrator'
import { useTabsStore } from '@/stores/tabs'
import FlowBacklink from '@/components/FlowBacklink.vue'

const route = useRoute()
const router = useRouter()
const tabs = useTabsStore()
const loading = ref(false)
const acting = ref<number | null>(null)
const q = ref(String(route.query.q || ''))
const owner = ref(String(route.query.owner || ''))
const board = ref<OrchestratorBoard | null>(null)
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : 0
})

async function syncQFromRoute() {
  const qq = String(route.query.q || '').trim()
  if (qq) {
    if (qq !== q.value) q.value = qq
    return
  }
  const sid = Number(route.query.so_id || 0)
  if (!(sid > 0)) return
  try {
    const { fetchSalesOrder } = await import('@/api/sales')
    const so = await fetchSalesOrder(sid)
    const no = (so.external_po_no || so.so_no || '').trim()
    if (no && no !== q.value) q.value = no
  } catch {
    /* ignore */
  }
}

function ownerTag(code: string) {
  if (code === 'pmc') return 'warning'
  if (code === 'sales' || code === 'engineering') return ''
  if (code === 'production') return 'success'
  if (code === 'warehouse') return 'info'
  if (code === 'human' || code === 'finance') return 'danger'
  return 'info'
}

function goNav(row: OrchestratorItem) {
  const nav = (row.navigate || '').trim()
  if (!nav) {
    goFlow(row.so_id)
    return
  }
  const title = row.suggested_action || '去处理'
  if (nav.includes('?') || nav.includes('so_id=') || nav.includes('id=')) {
    tabs.openTab(nav, title)
    router.push(nav)
    return
  }
  const parts = [
    row.so_id ? `so_id=${row.so_id}` : '',
    row.so_no ? `q=${encodeURIComponent(row.so_no)}` : '',
  ].filter(Boolean)
  const path = parts.length ? `${nav.split('?')[0]}?${parts.join('&')}` : nav
  tabs.openTab(path, title)
  router.push(path)
}

function goFlow(soId: number) {
  const path = `/orders?so_id=${soId}&open=flow`
  tabs.openTab(path, '流程')
  router.push(path)
}

function agentPath(base: string, row?: OrchestratorItem) {
  if (!row) return base
  const parts = [
    row.so_id ? `so_id=${row.so_id}` : '',
    row.so_no ? `q=${encodeURIComponent(row.so_no)}` : '',
  ].filter(Boolean)
  return parts.length ? `${base}?${parts.join('&')}` : base
}
function goPmc(row?: OrchestratorItem) {
  const path = agentPath('/pmc/agent', row)
  tabs.openTab(path, 'PMC智能体')
  router.push(path)
}
function goPurchase(row?: OrchestratorItem) {
  const path = agentPath('/agents/purchase', row)
  tabs.openTab(path, '采购智能体')
  router.push(path)
}
function goProd(row?: OrchestratorItem) {
  const path = agentPath('/agents/production', row)
  tabs.openTab(path, '生产智能体')
  router.push(path)
}
function goWh(row?: OrchestratorItem) {
  const path = agentPath('/agents/warehouse', row)
  tabs.openTab(path, '仓管智能体')
  router.push(path)
}
function goQuality(row?: OrchestratorItem) {
  const path = agentPath('/agents/quality', row)
  tabs.openTab(path, '品质智能体')
  router.push(path)
}

async function load() {
  loading.value = true
  try {
    await syncQFromRoute()
    board.value = await fetchOrchestratorBoard({
      q: q.value || undefined,
      owner: owner.value || undefined,
      limit: 40 })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function onDispatchPmc(row: OrchestratorItem) {
  try {
    await ElMessageBox.confirm(
      `主智能体将把 ${row.so_no} 交给 PMC 连续推进计划主链，直到人工卡点。`,
      '交给 PMC',
      { type: 'warning', confirmButtonText: '开始', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  acting.value = row.so_id
  try {
    const r = await dispatchPmc(row.so_id)
    const done = (r.steps || []).map((s) => s.label).join(' → ')
    ElMessage.success(
      `${r.so_no || ''} ${done ? `已执行：${done}；` : ''}停因：${r.stop_reason}；现责任：${r.current_owner_label || '—'}`,
    )
    await load()
    const fresh = (board.value?.items || []).find((x) => x.so_id === row.so_id)
    const nav = (r.navigate || fresh?.navigate || '').trim()
    if (r.stopped !== 'error' && nav) {
      try {
        await ElMessageBox.confirm(
          `停在：${r.stop_reason || '人工卡点'}。下一步：${r.next_action_label || fresh?.suggested_action || '去处理'}`,
          '人工卡点',
          {
            type: 'success',
            confirmButtonText: r.next_action_label || fresh?.suggested_action || '去处理',
            cancelButtonText: '稍后',
          },
        )
        tabs.openTab(nav, r.next_action_label || fresh?.suggested_action || '去处理')
        router.push(nav)
      } catch {
        /* 稍后 */
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '调度失败')
  } finally {
    acting.value = null
  }
}

watch(
  () => [route.query.q, route.query.so_id, route.query.owner],
  ([qv, , ov]) => {
    let changed = false
    if (qv != null && String(qv) !== q.value) {
      q.value = String(qv)
      changed = true
    }
    if (ov != null && String(ov) !== owner.value) {
      owner.value = String(ov)
      changed = true
    }
    // so_id-only 深链：始终走 syncQFromRoute
    if (changed || Number(route.query.so_id || 0) > 0) void load()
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
