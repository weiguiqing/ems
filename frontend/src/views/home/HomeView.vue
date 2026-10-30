<template>
  <div class="erp-content kgw-home">
    <div class="hero">
      <div>
        <h1>景立创 EMS</h1>
        <p>料跟单据走，板跟工序走 — 一单串到底</p>
      </div>
      <div class="hero-actions">
        <el-button link type="primary" size="small" :loading="loading" @click="loadTodos">刷新待办</el-button>
        <el-button link type="primary" size="small" :loading="kpiLoading" @click="openKpi(false)">本周效果</el-button>
      </div>
    </div>

    <div class="flow-grid">
      <button v-for="f in flowCards" :key="f.step" type="button" class="flow-card" @click="onFlowCard(f)">
        <span class="step">{{ f.step }}</span>
        <span class="title">{{ f.title }}</span>
        <span class="desc">{{ f.desc }}</span>
      </button>
    </div>

    <div class="kgw-alert-bar">
      <span class="bell">●</span>
      <span>待办与报警</span>
      <span v-if="counts.critical" class="tag crit">紧急 {{ counts.critical }}</span>
      <span v-if="counts.warning" class="tag warn">关注 {{ counts.warning }}</span>
      <span v-if="!loading && !todos.length" class="muted">暂无待办</span>
    </div>

    <div class="kgw-home-card">
      <div class="kgw-home-head">
        <h3>今日待办</h3>
        <span class="muted">点条目直接处理 — 齐套/发料/卡站/入库</span>
      </div>
      <div v-loading="loading" class="todo-list">
        <button
          v-for="t in todos"
          :key="`${t.object_type}-${t.object_id}-${t.code}`"
          type="button"
          class="todo-row"
          @click="goTodo(t)"
        >
          <span class="lv" :class="t.level">{{ levelText(t.level) }}</span>
          <span class="main">
            <span class="no">{{ t.object_no }}</span>
            <span class="title">{{ t.title }}</span>
            <span v-if="t.hint" class="hint">{{ t.hint }}</span>
          </span>
          <span class="extra">{{ t.extra || typeText(t.object_type) }}</span>
        </button>
        <el-empty v-if="!loading && !todos.length" description="当前没有需要跟进的报警" :image-size="64" />
      </div>
    </div>

    <el-dialog v-model="kpiOpen" :title="`AI 效果周报 ${kpiStamp}`" width="560px" destroy-on-close>
      <el-table :data="kpiRows" border size="small" max-height="360">
        <el-table-column prop="name" label="指标" min-width="160" />
        <el-table-column prop="value" label="本周快照" min-width="200" />
      </el-table>
      <template #footer>
        <el-button @click="downloadKpiMd">下载 Markdown</el-button>
        <el-button type="primary" @click="kpiOpen = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { fetchSmartTodos, fetchKpiWeekly, type SmartTodo, type KpiWeekly } from '@/api/intelligence'
import { useTabsStore } from '@/stores/tabs'
import { usePageReload } from '@/composables/usePageReload'

const router = useRouter()
const tabs = useTabsStore()
const loading = ref(false)
const todos = ref<SmartTodo[]>([])
const counts = reactive({ critical: 0, warning: 0, info: 0 })
const kpiOpen = ref(false)
const kpiLoading = ref(false)
const kpiStamp = ref('')
const kpiRows = ref<{ name: string; value: string }[]>([])
const kpiMarkdown = ref('')

const flowCards = [
  { step: '1', title: '商务', desc: '录单提交 · 客户', path: '/sales/orders/board' },
  { step: '2', title: '财务/工程', desc: '审核 · BOM · 生产工艺', path: '/sales/orders/board' },
  { step: '3', title: '订单进度', desc: '主链进度 · 点单号看流程', path: '/orders' },
  { step: '4', title: 'PMC', desc: '齐套锁帐 · 加工单 · 过站', path: '/orders' },
  { step: '5', title: '仓储', desc: '入库汇合 · 调拨发料', path: '/scan/resolve' },
  { step: '6', title: '生产', desc: '生产统筹 · 成品入库', path: '/production/battlefield' },
]

function levelText(lv: string) {
  if (lv === 'critical') return '紧急'
  if (lv === 'warning') return '关注'
  return '提示'
}

function typeText(t: string) {
  if (t === 'sales_order') return '销售订单'
  if (t === 'production_order') return '加工单'
  return t
}

function go(path: string, title: string) {
  tabs.openTab(path, title)
  router.push(path)
}

async function onFlowCard(f: { step: string; title: string; path: string }) {
  go(f.path, f.title)
}

function goTodo(t: SmartTodo) {
  const raw = todoPath(t)
  const path = raw.split('?')[0]
  tabs.openTab(path, tabTitle(path))
  router.push(raw)
}

function todoPath(t: SmartTodo) {
  if (t.code === 'so_urge_pick') return `/production/orders?so_id=${t.object_id}`
  if (t.code === 'mo_urge_pick' || t.code === 'mo_need_release') {
    return `/production/orders?mo_id=${t.object_id}&q=${encodeURIComponent(t.object_no)}`
  }
  if (t.code === 'mo_stalled' || t.code === 'mo_station' || t.code === 'so_station') {
    if (t.path) return t.path
    return `/production/orders?mo_id=${t.object_id}&q=${encodeURIComponent(t.object_no)}`
  }
  if (t.code === 'mo_urge_fg') {
    return t.path || `/production/fg-receipt?q=${encodeURIComponent(t.object_no)}`
  }
  if (t.code === 'so_pack') {
    let p = t.path || `/shipping/issues?q=${encodeURIComponent(t.object_no)}`
    if (!p.includes('pack=')) p += (p.includes('?') ? '&' : '?') + 'pack=1'
    return p
  }
  if (t.code === 'so_ship') return t.path || `/shipping/issues?q=${encodeURIComponent(t.object_no)}`
  if (t.code === 'so_delivery') return t.path || `/shipping/deliveries?q=${encodeURIComponent(t.object_no)}`
  if (t.code === 'so_finance') return t.path || `/finance/so-recon?so_no=${encodeURIComponent(t.object_no)}`
  if (t.code === 'so_no_mo') return `/orders?so_id=${t.object_id}&open=flow`
  if (t.path) return t.path
  if (t.object_type === 'sales_order') {
    const cat = String((t as { order_category?: string }).order_category || '').trim()
    const slug =
      cat === 'finished' || cat === 'repair'
        ? cat
        : cat === 'self_purchase'
          ? 'self-purchase'
          : 'board'
    return `/sales/orders/${slug}?highlight=${t.object_id}`
  }
  return '/production/orders'
}

function tabTitle(path: string) {
  if (path.startsWith('/production/orders')) return '加工单'
  if (path.startsWith('/production/fg-receipt')) return '生产入库'
  if (path.startsWith('/warehouse/material')) return '发料'
  if (path.startsWith('/production/floor')) return '订单进度'
  if (path.startsWith('/shipping/issues')) return '销售出库'
  if (path.startsWith('/shipping/deliveries')) return '发货单'
  if (path.startsWith('/finance/so-recon')) return '财务对账'
  if (path.startsWith('/flow') || path.startsWith('/orders')) return '订单进度'
  if (path.includes('/finished')) return '成品订单'
  if (path.includes('/repair')) return '返修订单'
  if (path.includes('/self-purchase')) return '自购料订单'
  if (path.startsWith('/sales/orders')) return '单板订单'
  return '页面'
}

async function loadTodos(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet && todos.value.length > 0
  if (!quiet) loading.value = true
  try {
    const res = await fetchSmartTodos(40)
    todos.value = res.items || []
    counts.critical = res.counts?.critical || 0
    counts.warning = res.counts?.warning || 0
    counts.info = res.counts?.info || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '待办加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function fillKpi(report: KpiWeekly) {
  const m = (report.metrics || {}) as Record<string, unknown>
  kpiStamp.value = String(report.stamp || '')
  kpiMarkdown.value = report.markdown || ''
  kpiRows.value = [
    { name: '待办条数', value: String(m.todo_total ?? '—') },
    { name: '待办紧急/关注', value: JSON.stringify(m.todo_by_level ?? {}) },
    { name: '交期已过未闭环销售单', value: `${m.overdue_open_so_count ?? '—'}（均逾期 ${m.overdue_avg_days ?? '—'} 天）` },
    { name: '活跃加工单抽样', value: String(m.active_mo_sampled ?? '—') },
    { name: '齐套率可见比例', value: `${m.kit_ratio_visible_pct ?? '—'}%` },
    { name: '缺料项>0 的加工单', value: String(m.kit_missing_mo_count ?? '—') },
    { name: '工序卡点告警数', value: String(m.station_stuck_alert_count ?? '—') },
  ]
}

async function openKpi(persist: boolean) {
  kpiLoading.value = true
  try {
    const report = await fetchKpiWeekly(persist)
    fillKpi(report)
    kpiOpen.value = true
    if (persist) ElMessage.success('周报已生成并落盘')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '周报加载失败')
  } finally {
    kpiLoading.value = false
  }
}

function downloadKpiMd() {
  if (!kpiMarkdown.value) {
    ElMessage.warning('暂无周报内容')
    return
  }
  const blob = new Blob([kpiMarkdown.value], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `kpi_weekly_${kpiStamp.value || 'latest'}.md`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

usePageReload(loadTodos)
</script>

<style scoped>
.kgw-home {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.hero {
  background: linear-gradient(135deg, #1e3a5f 0%, #2f5f8f 55%, #3a7ca5 100%);
  color: #fff;
  border-radius: 2px;
  padding: 20px 22px;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}
.hero h1 {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.02em;
}
.hero p {
  margin: 8px 0 0;
  font-size: 14px;
  opacity: 0.9;
}
.hero-actions :deep(.el-button) {
  color: #dff0ff;
}
.flow-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 960px) {
  .flow-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.flow-card {
  border: 1px solid var(--erp-border);
  background: #fff;
  border-radius: 2px;
  padding: 16px 14px;
  text-align: left;
  cursor: pointer;
  min-height: 110px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.flow-card:hover {
  border-color: #3a6ea5;
  box-shadow: 0 2px 8px rgba(58, 110, 165, 0.12);
}
.flow-card .step {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #e8f1fa;
  color: #2f5f8f;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.flow-card .title {
  font-size: 16px;
  font-weight: 700;
  color: #1f2d3d;
}
.flow-card .desc {
  font-size: 12px;
  color: var(--erp-text-muted);
  line-height: 1.4;
}
.kgw-alert-bar {
  background: #fff;
  border: 1px solid var(--erp-border);
  border-radius: 2px;
  padding: 10px 16px;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.bell {
  color: #c45656;
  font-size: 10px;
}
.muted {
  color: var(--erp-text-muted);
  font-size: 13px;
}
.tag {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 2px;
}
.tag.crit {
  background: #fef0f0;
  color: #c45656;
}
.tag.warn {
  background: #fdf6ec;
  color: #b88230;
}
.kgw-home-card {
  background: #fff;
  border: 1px solid var(--erp-border);
  border-radius: 2px;
  padding: 12px 16px 16px;
}
.kgw-home-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 12px;
}
.kgw-home-head h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}
.todo-list {
  min-height: 120px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.todo-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  text-align: left;
  width: 100%;
  border: 1px solid var(--erp-border);
  background: #fafafa;
  padding: 10px 12px;
  cursor: pointer;
  border-radius: 2px;
}
.todo-row:hover {
  border-color: #409eff;
  background: #f5f9ff;
}
.lv {
  flex: 0 0 auto;
  font-size: 12px;
  padding: 2px 6px;
  border-radius: 2px;
  margin-top: 2px;
}
.lv.critical {
  background: #fef0f0;
  color: #c45656;
}
.lv.warning {
  background: #fdf6ec;
  color: #b88230;
}
.lv.info {
  background: #f4f4f5;
  color: #909399;
}
.main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.no {
  font-weight: 600;
  font-size: 13px;
}
.title {
  font-size: 13px;
}
.hint {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.extra {
  flex: 0 0 auto;
  font-size: 12px;
  color: var(--erp-text-muted);
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
