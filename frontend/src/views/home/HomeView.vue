<template>
  <div class="erp-content home">
    <header class="home-strip">
      <div class="home-brand">
        <div class="home-brand-row">
          <h1>景立创 EMS</h1>
          <span class="home-pack-tag">{{ pack.title }}</span>
        </div>
        <p class="home-blurb">
          {{ pack.blurb }} · {{ todayLabel }} · {{ userLabel }}
        </p>
      </div>
      <div class="home-strip-acts">
        <el-button size="small" :loading="loading" @click="refreshAll">刷新</el-button>
        <el-button size="small" plain :loading="kpiLoading" @click="openKpi(false)">本周效果</el-button>
      </div>
    </header>

    <section v-if="visibleKpis.length" class="home-kpi" aria-label="今日态势">
      <button
        v-for="k in visibleKpis"
        :key="k.key"
        type="button"
        class="kpi-cell"
        :class="{ 'is-hot': typeof k.value === 'number' && k.value > 0 }"
        @click="go(k.path, k.label)"
      >
        <span class="kpi-val">{{ k.display }}</span>
        <span class="kpi-label">{{ k.label }}</span>
      </button>
    </section>

    <div class="home-mid">
      <section class="home-feed" aria-label="待办">
        <div class="home-feed-bar">
          <strong>待我处理</strong>
          <span v-if="counts.critical" class="tag crit">紧急 {{ counts.critical }}</span>
          <span v-if="counts.warning" class="tag warn">关注 {{ counts.warning }}</span>
          <span class="muted">点条目直接进业务页</span>
          <el-button v-if="todoError" link type="primary" size="small" :loading="loading" @click="loadTodos">
            重试待办
          </el-button>
        </div>
        <p v-if="todoError" class="todo-err">{{ todoError }}</p>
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
          <div v-if="!loading && !todos.length" class="todo-empty">
            <p>{{ todoError ? '待办暂未能加载' : '今日暂无阻塞待办' }}</p>
            <p class="muted">可从右侧入口进入常用业务，或打开指挥台查看在制。</p>
            <div class="todo-empty-acts">
              <el-button
                v-if="canPage('plan-pmc-schedule')"
                size="small"
                type="primary"
                plain
                @click="go('/planning/pmc-schedule', '生产指挥台')"
              >
                生产指挥台
              </el-button>
              <el-button
                v-if="canPage('prd-order-track')"
                size="small"
                plain
                @click="go('/orders', '订单进度')"
              >
                订单进度
              </el-button>
            </div>
          </div>
        </div>
      </section>

      <aside class="home-side" aria-label="快捷入口">
        <div class="home-side-head">
          <strong>我的入口</strong>
          <span class="muted">按权限显示</span>
        </div>
        <div v-if="pack.shortcuts.length" class="shortcut-grid">
          <button
            v-for="s in pack.shortcuts"
            :key="s.pageKey"
            type="button"
            class="shortcut"
            @click="go(s.path, s.title)"
          >
            <span class="shortcut-title">{{ s.title }}</span>
            <span v-if="s.hint" class="shortcut-hint">{{ s.hint }}</span>
          </button>
        </div>
        <p v-else class="muted side-empty">当前角色未开通业务页入口</p>
      </aside>
    </div>

    <el-dialog v-model="kpiOpen" :title="`本周效果 ${kpiStamp}`" width="560px" destroy-on-close>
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
import { computed, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fetchSmartTodos, fetchKpiWeekly, type SmartTodo, type KpiWeekly } from '@/api/intelligence'
import { fetchPmcKpi } from '@/api/planning'
import { fetchMcWorkbenchKpi } from '@/api/mcWorkbench'
import { fetchRepairTickets } from '@/api/processScan'
import { fetchMyTodos as fetchEngTodos } from '@/api/engineering'
import { useTabsStore } from '@/stores/tabs'
import { useAuthStore } from '@/stores/auth'
import { usePageReload } from '@/composables/usePageReload'
import { isGlobalAdminUser } from '@/menu'
import {
  filterPackByPages,
  filterTodosByPages,
  resolveHomePack,
  type HomeKpiDef,
} from '@/home/rolePacks'

const router = useRouter()
const tabs = useTabsStore()
const auth = useAuthStore()

const loading = ref(false)
const kpiLoading = ref(false)
const todos = ref<SmartTodo[]>([])
const todoError = ref('')
const counts = reactive({ critical: 0, warning: 0, info: 0 })
const kpiValues = reactive<Record<string, number | null>>({})

const kpiOpen = ref(false)
const kpiStamp = ref('')
const kpiRows = ref<{ name: string; value: string }[]>([])
const kpiMarkdown = ref('')

const pack = computed(() => {
  const base = resolveHomePack(auth.user?.role || '', isGlobalAdminUser(auth.user))
  return filterPackByPages(base, auth.user?.module_pages)
})

const todayLabel = computed(() => {
  const d = new Date()
  const w = ['日', '一', '二', '三', '四', '五', '六'][d.getDay()]
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} 周${w}`
})

const userLabel = computed(() => {
  const u = auth.user
  if (!u) return ''
  const name = (u.display_name || '').trim()
  const account = (u.username || '').trim()
  if (name && account && name !== account) return `${name}（${account}）`
  return name || account
})

type KpiView = HomeKpiDef & { value: number | null; display: string }

const visibleKpis = computed((): KpiView[] =>
  pack.value.kpis.map((k) => {
    const value = kpiValues[k.key] ?? null
    return {
      ...k,
      value,
      display: value == null ? '—' : String(value),
    }
  }),
)

function canPage(pageKey: string) {
  const pages = auth.user?.module_pages
  if (isGlobalAdminUser(auth.user)) return true
  if (!Array.isArray(pages)) return true
  return pages.includes(pageKey)
}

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
  if (path.startsWith('/production/floor') || path.startsWith('/production/stations')) return '工序扫码'
  if (path.startsWith('/shipping/issues')) return '销售出库'
  if (path.startsWith('/shipping/deliveries')) return '发货单'
  if (path.startsWith('/finance/so-recon')) return '财务对账'
  if (path.startsWith('/flow') || path.startsWith('/orders')) return '订单进度'
  if (path.includes('/finished')) return '成品订单'
  if (path.includes('/repair')) return '返修订单'
  if (path.includes('/self-purchase')) return '自购料订单'
  if (path.startsWith('/sales/orders')) return '单板订单'
  if (path.startsWith('/quality/repairs')) return '维修管理'
  if (path.startsWith('/planning/')) return 'PMC'
  return '页面'
}

async function loadTodos(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet && todos.value.length > 0
  if (!quiet) loading.value = true
  todoError.value = ''
  try {
    // 多取再按权限裁剪，避免前 N 条全是本职无关项导致列表被掏空
    const res = await fetchSmartTodos(60, { light: true, timeoutMs: 45000 })
    const filtered = filterTodosByPages(res.items || [], auth.user?.module_pages, {
      isGlobalAdmin: isGlobalAdminUser(auth.user),
      limit: 20,
    })
    todos.value = filtered
    counts.critical = 0
    counts.warning = 0
    counts.info = 0
    for (const t of filtered) {
      if (t.level === 'critical') counts.critical += 1
      else if (t.level === 'warning') counts.warning += 1
      else counts.info += 1
    }
    for (const k of pack.value.kpis) {
      if (k.source === 'todo_critical') kpiValues[k.key] = counts.critical
      if (k.source === 'todo_warning') kpiValues[k.key] = counts.warning
    }
  } catch (e) {
    // 不弹阻塞式超时框：KPI/入口仍可用，待办区给重试
    const raw = e instanceof Error ? e.message : ''
    todoError.value = /超时|timeout|Abort/i.test(raw)
      ? '待办加载较慢，已跳过；可点「重试待办」，不影响其它入口'
      : raw || '待办加载失败'
    if (!todos.value.length) {
      counts.critical = 0
      counts.warning = 0
      counts.info = 0
    }
  } finally {
    if (!quiet) loading.value = false
  }
}

async function loadKpis() {
  const defs = pack.value.kpis
  const needPmc = defs.some((d) => d.source === 'pmc_pool')
  const needMc = defs.some((d) => d.source === 'mc_active' || d.source === 'mc_overdue')
  const needRepair = defs.some((d) => d.source.startsWith('repair_'))
  const needEng = defs.some((d) => d.source === 'eng_pending')

  const tasks: Array<Promise<void>> = []

  if (needPmc) {
    tasks.push(
      fetchPmcKpi()
        .then((r) => {
          for (const d of defs) {
            if (d.source === 'pmc_pool') kpiValues[d.key] = Number(r.pool_count || 0)
          }
        })
        .catch(() => {
          for (const d of defs) if (d.source === 'pmc_pool') kpiValues[d.key] = null
        }),
    )
  }

  if (needMc) {
    tasks.push(
      fetchMcWorkbenchKpi()
        .then((r) => {
          for (const d of defs) {
            if (d.source === 'mc_active') kpiValues[d.key] = Number(r.active_count || 0)
            if (d.source === 'mc_overdue') kpiValues[d.key] = Number(r.overdue_count || 0)
          }
        })
        .catch(() => {
          for (const d of defs) {
            if (d.source === 'mc_active' || d.source === 'mc_overdue') kpiValues[d.key] = null
          }
        }),
    )
  }

  if (needRepair) {
    tasks.push(
      fetchRepairTickets({ with_lifecycle: true, with_counts: true, limit: 1, status: 'open_loop' })
        .then((r) => {
          const c = r.counts || {
            open: 0,
            repairing: 0,
            wait_qa: 0,
            wait_retest: 0,
            closed_ok: 0,
            open_loop: 0,
          }
          for (const d of defs) {
            if (d.source === 'repair_open_loop') kpiValues[d.key] = Number(c.open_loop || 0)
            if (d.source === 'repair_open') kpiValues[d.key] = Number(c.open || 0)
            if (d.source === 'repair_repairing') kpiValues[d.key] = Number(c.repairing || 0)
            if (d.source === 'repair_wait_qa') kpiValues[d.key] = Number(c.wait_qa || 0)
            if (d.source === 'repair_wait_retest') kpiValues[d.key] = Number(c.wait_retest || 0)
          }
        })
        .catch(() => {
          for (const d of defs) if (d.source.startsWith('repair_')) kpiValues[d.key] = null
        }),
    )
  }

  if (needEng) {
    tasks.push(
      fetchEngTodos()
        .then((r) => {
          for (const d of defs) {
            if (d.source === 'eng_pending') kpiValues[d.key] = Number(r.count || 0)
          }
        })
        .catch(() => {
          for (const d of defs) if (d.source === 'eng_pending') kpiValues[d.key] = null
        }),
    )
  }

  await Promise.all(tasks)
}

async function refreshAll() {
  await Promise.all([loadTodos(), loadKpis()])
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

async function boot() {
  await refreshAll()
}

usePageReload(() => refreshAll())
boot()
</script>

<style scoped>
.home {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
}
.home-strip {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 14px;
  background: linear-gradient(90deg, #1e3a5f 0%, #2a4f73 100%);
  color: #fff;
  border-radius: 2px;
}
.home-brand-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.home-brand h1 {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.02em;
}
.home-pack-tag {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.16);
}
.home-blurb {
  margin: 6px 0 0;
  font-size: 12px;
  opacity: 0.88;
}
.home-strip-acts :deep(.el-button) {
  --el-button-text-color: #e8f2ff;
  --el-button-bg-color: rgba(255, 255, 255, 0.1);
  --el-button-border-color: rgba(255, 255, 255, 0.28);
  --el-button-hover-text-color: #fff;
  --el-button-hover-bg-color: rgba(255, 255, 255, 0.18);
  --el-button-hover-border-color: rgba(255, 255, 255, 0.4);
}

.home-kpi {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 8px;
}
@media (max-width: 1100px) {
  .home-kpi {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .home-kpi {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.kpi-cell {
  border: 1px solid var(--erp-border);
  background: #fff;
  border-radius: 2px;
  padding: 12px 10px;
  text-align: left;
  cursor: pointer;
  min-height: 72px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.kpi-cell:hover {
  border-color: #3a6ea5;
}
.kpi-cell.is-hot .kpi-val {
  color: #b45309;
}
.kpi-val {
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: #1f2d3d;
  line-height: 1.1;
}
.kpi-label {
  font-size: 12px;
  color: var(--erp-text-muted);
}

.home-mid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 240px;
  gap: 12px;
  align-items: start;
  min-height: 0;
}
@media (max-width: 900px) {
  .home-mid {
    grid-template-columns: 1fr;
  }
}
.home-feed,
.home-side {
  background: #fff;
  border: 1px solid var(--erp-border);
  border-radius: 2px;
  padding: 12px;
}
.home-feed-bar,
.home-side-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.home-feed-bar strong,
.home-side-head strong {
  font-size: 14px;
}
.muted {
  color: var(--erp-text-muted);
  font-size: 12px;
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
.todo-list {
  min-height: 160px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: calc(100vh - 320px);
  overflow: auto;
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
.todo-err {
  margin: 0 0 8px;
  font-size: 12px;
  color: #b45309;
  line-height: 1.4;
}
.todo-empty {
  padding: 28px 12px;
  text-align: center;
}
.todo-empty p {
  margin: 0 0 6px;
  font-size: 13px;
}
.todo-empty-acts {
  margin-top: 12px;
  display: flex;
  justify-content: center;
  gap: 8px;
  flex-wrap: wrap;
}
.shortcut-grid {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.shortcut {
  text-align: left;
  border: 1px solid var(--erp-border);
  background: #fafafa;
  border-radius: 2px;
  padding: 10px 10px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.shortcut:hover {
  border-color: #3a6ea5;
  background: #f5f9ff;
}
.shortcut-title {
  font-size: 13px;
  font-weight: 600;
  color: #1f2d3d;
}
.shortcut-hint {
  font-size: 11px;
  color: var(--erp-text-muted);
}
.side-empty {
  margin: 8px 0 0;
}
</style>
