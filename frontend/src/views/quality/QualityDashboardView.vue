<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div class="toolbar-left">
          <el-date-picker
            v-model="month"
            type="month"
            value-format="YYYY-MM"
            placeholder="年月（空=按月趋势）"
            clearable
            style="width: 170px"
          />
          <el-input
            v-model="customer"
            clearable
            placeholder="客户代码"
            style="width: 120px"
            @keyup.enter="load"
          />
          <el-button type="primary" :loading="loading" @click="load">刷新</el-button>
        </div>
        <el-button link type="primary" @click="goSync">同步状态</el-button>
      </div>

      <div v-loading="loading" class="erp-page-body">
        <div class="kpi-row">
          <button type="button" class="kpi" @click="goLot">
            <span class="label">IPQC 批次数</span>
            <span class="value">{{ kpi.ipqc_lots }}</span>
          </button>
          <button type="button" class="kpi" @click="goLot">
            <span class="label">IPQC OK 率</span>
            <span class="value">{{ fmtRate(kpi.ipqc_ok_rate) }}</span>
            <span class="sub">OK {{ kpi.ipqc_ok }} · NG {{ kpi.ipqc_ng }}</span>
          </button>
          <button type="button" class="kpi" @click="goRepair">
            <span class="label">维修管理</span>
            <span class="value">{{ kpi.repair_count }}</span>
          </button>
          <button type="button" class="kpi" @click="goLot">
            <span class="label">QA 良率</span>
            <span class="value">{{ fmtRate(kpi.qa_yield) }}</span>
            <span class="sub">批次数 {{ kpi.qa_lots }}</span>
          </button>
          <button type="button" class="kpi" @click="goEvents">
            <span class="label">异常 / 巡检</span>
            <span class="value">{{ (kpi.event_count || 0) + (kpi.patrol_count || 0) }}</span>
            <span class="sub">异常 {{ kpi.event_count }} · 巡检 {{ kpi.patrol_count }}</span>
          </button>
        </div>
        <p v-if="loadError" class="err">{{ loadError }} · 请打开「月报同步」点立即同步，或 Ctrl+F5 强刷</p>
        <p v-else-if="!loading && !hasData" class="hint-banner">
          暂无汇总数据。请到
          <el-button link type="primary" @click="goSync">月报同步</el-button>
          执行一次同步。
        </p>

        <div class="chart-grid">
          <div class="panel chart-panel wide">
            <h3>合格率 / 维修量趋势</h3>
            <div ref="trendRef" class="chart-box" />
          </div>
          <div class="panel chart-panel">
            <h3>不良 TOP 帕累托</h3>
            <div ref="paretoRef" class="chart-box" />
          </div>
          <div class="panel chart-panel">
            <h3>工序 OK 率对比</h3>
            <div ref="processRef" class="chart-box" />
          </div>
          <div class="panel chart-panel">
            <h3>维修责任归属</h3>
            <div ref="respRef" class="chart-box" />
          </div>
        </div>

        <div class="grid-2" style="margin-top: 14px">
          <div class="panel">
            <h3>责任明细</h3>
            <el-table :data="summary?.repair_by_responsibility || []" size="small" border max-height="280">
              <el-table-column prop="name" label="责任" min-width="120" />
              <el-table-column prop="value" label="数量" width="88" align="right" />
            </el-table>
          </div>
          <div class="panel">
            <h3>风险：IPQC NG 批次</h3>
            <el-table
              :data="summary?.risk_ng_lots || []"
              size="small"
              border
              max-height="280"
              @row-click="goLot"
            >
              <el-table-column prop="inspect_date" label="日期" width="110">
                <template #default="{ row }">{{ (row.inspect_date || '').slice(0, 10) }}</template>
              </el-table-column>
              <el-table-column prop="customer_code" label="客户" width="72" />
              <el-table-column prop="board_code" label="单板" min-width="110" show-overflow-tooltip />
              <el-table-column prop="process_name" label="工序" width="72" />
              <el-table-column prop="defect_desc" label="不良" min-width="140" show-overflow-tooltip />
            </el-table>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import * as echarts from 'echarts'
import {
  fetchQaMonthlyDashboard,
  type QaMonthlyDashboardSummary,
} from '@/api/quality'
import { useTabsStore } from '@/stores/tabs'
import { usePageReload } from '@/composables/usePageReload'

const router = useRouter()
const tabs = useTabsStore()
const loading = ref(false)
const month = ref('')
const customer = ref('')
const summary = ref<QaMonthlyDashboardSummary | null>(null)
const loadError = ref('')

const trendRef = ref<HTMLDivElement | null>(null)
const paretoRef = ref<HTMLDivElement | null>(null)
const processRef = ref<HTMLDivElement | null>(null)
const respRef = ref<HTMLDivElement | null>(null)

let trendChart: echarts.ECharts | null = null
let paretoChart: echarts.ECharts | null = null
let processChart: echarts.ECharts | null = null
let respChart: echarts.ECharts | null = null

const kpi = computed(
  () =>
    summary.value?.kpi || {
      ipqc_lots: 0,
      ipqc_ok: 0,
      ipqc_ng: 0,
      ipqc_ok_rate: null,
      repair_count: 0,
      qa_lots: 0,
      qa_yield: null,
      event_count: 0,
      patrol_count: 0,
    },
)

const hasData = computed(() => {
  const k = kpi.value
  return (
    (k.ipqc_lots || 0) +
      (k.repair_count || 0) +
      (k.qa_lots || 0) +
      (k.event_count || 0) +
      (k.patrol_count || 0) >
    0
  )
})

function fmtRate(v: number | null | undefined) {
  if (v == null || Number.isNaN(v)) return '—'
  return `${(v * 100).toFixed(1)}%`
}

function ensureCharts() {
  if (trendRef.value && !trendChart) trendChart = echarts.init(trendRef.value)
  if (paretoRef.value && !paretoChart) paretoChart = echarts.init(paretoRef.value)
  if (processRef.value && !processChart) processChart = echarts.init(processRef.value)
  if (respRef.value && !respChart) respChart = echarts.init(respRef.value)
}

function pct(v: number | null | undefined) {
  if (v == null || Number.isNaN(v)) return null
  return Math.round(v * 1000) / 10
}

function renderCharts() {
  ensureCharts()
  const charts = summary.value?.charts
  if (!charts) {
    trendChart?.clear()
    paretoChart?.clear()
    processChart?.clear()
    respChart?.clear()
    return
  }

  const t = charts.trend
  trendChart?.setOption(
    {
      color: ['#2563eb', '#059669', '#d97706'],
      tooltip: { trigger: 'axis' },
      legend: { data: ['IPQC OK率%', 'QA良率%', '维修量'], top: 0 },
      grid: { left: 48, right: 48, top: 36, bottom: 28 },
      xAxis: {
        type: 'category',
        data: t.labels,
        axisLabel: { hideOverlap: true, fontSize: 11 },
      },
      yAxis: [
        { type: 'value', name: '%', min: 0, max: 100, axisLabel: { formatter: '{value}' } },
        { type: 'value', name: '件', min: 0, splitLine: { show: false } },
      ],
      series: [
        {
          name: 'IPQC OK率%',
          type: 'line',
          smooth: true,
          connectNulls: false,
          data: t.ipqc_ok_rate.map(pct),
        },
        {
          name: 'QA良率%',
          type: 'line',
          smooth: true,
          connectNulls: false,
          data: t.qa_yield.map(pct),
        },
        {
          name: '维修量',
          type: 'bar',
          yAxisIndex: 1,
          barMaxWidth: 28,
          data: t.repair_count,
        },
      ],
    },
    true,
  )

  const top = charts.defect_top || []
  paretoChart?.setOption(
    {
      color: ['#dc2626', '#64748b'],
      tooltip: { trigger: 'axis' },
      legend: { data: ['不良数', '累计%'], top: 0 },
      grid: { left: 48, right: 48, top: 36, bottom: 64 },
      xAxis: {
        type: 'category',
        data: top.map((x) => x.name),
        axisLabel: { rotate: 28, fontSize: 10, width: 72, overflow: 'truncate' },
      },
      yAxis: [
        { type: 'value', name: '数量' },
        { type: 'value', name: '%', min: 0, max: 100, splitLine: { show: false } },
      ],
      series: [
        {
          name: '不良数',
          type: 'bar',
          barMaxWidth: 36,
          data: top.map((x) => x.value),
        },
        {
          name: '累计%',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          data: top.map((x) => Math.round(x.cum_rate * 1000) / 10),
        },
      ],
    },
    true,
  )

  const proc = charts.process_compare || []
  processChart?.setOption(
    {
      color: ['#2563eb', '#f59e0b'],
      tooltip: { trigger: 'axis' },
      legend: { data: ['OK率%', 'NG批'], top: 0 },
      grid: { left: 48, right: 48, top: 36, bottom: 28 },
      xAxis: {
        type: 'category',
        data: proc.map((x) => x.name),
        axisLabel: { fontSize: 11 },
      },
      yAxis: [
        { type: 'value', name: '%', min: 0, max: 100 },
        { type: 'value', name: '批', min: 0, splitLine: { show: false } },
      ],
      series: [
        {
          name: 'OK率%',
          type: 'bar',
          barMaxWidth: 36,
          data: proc.map((x) => pct(x.ok_rate)),
        },
        {
          name: 'NG批',
          type: 'line',
          yAxisIndex: 1,
          data: proc.map((x) => x.ng),
        },
      ],
    },
    true,
  )

  const resp = charts.responsibility || []
  respChart?.setOption(
    {
      color: ['#2563eb', '#059669', '#d97706', '#dc2626', '#7c3aed', '#0891b2', '#64748b'],
      tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
      legend: { type: 'scroll', bottom: 0 },
      series: [
        {
          type: 'pie',
          radius: ['36%', '62%'],
          center: ['50%', '46%'],
          avoidLabelOverlap: true,
          itemStyle: { borderRadius: 4, borderColor: '#fff', borderWidth: 1 },
          label: { formatter: '{b}\n{d}%', fontSize: 11 },
          data: resp.map((x) => ({ name: x.name, value: x.value })),
        },
      ],
    },
    true,
  )
}

function resizeCharts() {
  trendChart?.resize()
  paretoChart?.resize()
  processChart?.resize()
  respChart?.resize()
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  loadError.value = ''
  try {
    summary.value = await fetchQaMonthlyDashboard({
      year_month: month.value || undefined,
      customer_code: customer.value || undefined,
    })
    await nextTick()
    renderCharts()
  } catch (e) {
    summary.value = null
    loadError.value = e instanceof Error ? e.message : '加载失败'
    ElMessage.error(loadError.value)
  } finally {
    if (!quiet) loading.value = false
  }
}

function goSync() {
  tabs.openTab('/quality/sync', '月报同步')
  void router.push('/quality/sync')
}
function goLot() {
  tabs.openTab('/quality/lot-inspect', 'IPQC批检')
  void router.push('/quality/lot-inspect')
}
function goRepair() {
  tabs.openTab('/quality/repairs', '维修管理')
  void router.push('/quality/repairs')
}
function goEvents() {
  tabs.openTab('/quality/sync', '月报同步')
  void router.push('/quality/sync')
}

watch([month, customer], () => {
  void load()
})

usePageReload(load)
onMounted(() => {
  void load()
  window.addEventListener('resize', resizeCharts)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', resizeCharts)
  trendChart?.dispose()
  paretoChart?.dispose()
  processChart?.dispose()
  respChart?.dispose()
  trendChart = null
  paretoChart = null
  processChart = null
  respChart = null
})
</script>

<style scoped>
/* 全局 .erp-page-body 为 overflow:hidden（给表格内滚），看板图表+表格超出一屏时需整页可滚 */
.erp-page-body {
  overflow: auto;
}
.toolbar-left {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.kpi-row {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 10px;
  margin-bottom: 16px;
}
.kpi {
  text-align: left;
  border: 1px solid var(--el-border-color);
  background: var(--el-bg-color);
  border-radius: 8px;
  padding: 12px 14px;
  cursor: pointer;
}
.kpi .label {
  display: block;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.kpi .value {
  display: block;
  margin-top: 6px;
  font-size: 22px;
  font-weight: 600;
}
.kpi .sub {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.chart-grid {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 14px;
}
.chart-panel.wide {
  grid-column: 1 / -1;
}
.chart-box {
  width: 100%;
  height: 280px;
}
@media (max-width: 960px) {
  .chart-grid {
    grid-template-columns: 1fr;
  }
  .chart-panel.wide {
    grid-column: auto;
  }
}
.grid-2 {
  display: grid;
  grid-template-columns: 1fr 1.4fr;
  gap: 14px;
}
@media (max-width: 960px) {
  .grid-2 {
    grid-template-columns: 1fr;
  }
}
.panel h3 {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 600;
}
.err {
  color: var(--el-color-danger);
  margin: 0 0 12px;
  font-size: 13px;
}
.hint-banner {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
</style>
