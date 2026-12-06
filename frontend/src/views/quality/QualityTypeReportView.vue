<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div class="toolbar-left">
          <el-button @click="goBack">返回同步</el-button>
          <strong class="title">{{ report?.name || `类型 ${typeId}` }}</strong>
          <el-tag v-if="report" :type="report.ready ? 'success' : 'info'" size="small">
            {{ report.ready ? '已接入' : '待接入' }}
          </el-tag>
          <el-date-picker
            v-model="month"
            type="month"
            value-format="YYYY-MM"
            placeholder="年月"
            clearable
            style="width: 140px"
          />
          <el-input
            v-model="customer"
            clearable
            placeholder="客户代码"
            style="width: 120px"
            @keyup.enter="load"
          />
          <el-button type="primary" :loading="loading" @click="load">刷新</el-button>
          <el-button v-if="report?.detail_path" link type="primary" @click="goDetail">明细列表</el-button>
        </div>
      </div>

      <div v-loading="loading" class="erp-page-body">
        <p v-if="loadError" class="err">{{ loadError }}</p>
        <p v-else-if="report?.message" class="hint-banner">{{ report.message }}</p>

        <div class="kpi-row">
          <div v-for="(k, idx) in report?.kpi || []" :key="idx" class="kpi">
            <span class="label">{{ k.label }}</span>
            <span class="value">{{ fmtKpi(k) }}</span>
          </div>
        </div>

        <div class="chart-grid">
          <div class="panel chart-panel wide">
            <h3>趋势</h3>
            <div ref="trendRef" class="chart-box" />
          </div>
          <div v-if="hasPareto" class="panel chart-panel">
            <h3>不良 TOP</h3>
            <div ref="paretoRef" class="chart-box" />
          </div>
          <div v-if="hasBars" class="panel chart-panel">
            <h3>对比</h3>
            <div ref="barsRef" class="chart-box" />
          </div>
          <div v-if="hasPie" class="panel chart-panel">
            <h3>分布</h3>
            <div ref="pieRef" class="chart-box" />
          </div>
        </div>

        <div class="panel" style="margin-top: 14px">
          <h3>样例明细</h3>
          <el-table :data="report?.sample_rows || []" size="small" border max-height="360">
            <el-table-column
              v-for="col in report?.sample_columns || []"
              :key="col.key"
              :prop="col.key"
              :label="col.label"
              min-width="100"
              show-overflow-tooltip
            >
              <template #default="{ row }">
                {{ formatCell(row[col.key]) }}
              </template>
            </el-table-column>
          </el-table>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import * as echarts from 'echarts'
import { fetchQaMonthlyTypeSummary, type QaMonthlyTypeSummary } from '@/api/quality'
import { useTabsStore } from '@/stores/tabs'
import { usePageReload } from '@/composables/usePageReload'

const route = useRoute()
const router = useRouter()
const tabs = useTabsStore()

const typeId = computed(() => Number(route.params.typeId || 0))
const loading = ref(false)
const loadError = ref('')
const month = ref('')
const customer = ref('')
const report = ref<QaMonthlyTypeSummary | null>(null)

const trendRef = ref<HTMLDivElement | null>(null)
const paretoRef = ref<HTMLDivElement | null>(null)
const barsRef = ref<HTMLDivElement | null>(null)
const pieRef = ref<HTMLDivElement | null>(null)
let trendChart: echarts.ECharts | null = null
let paretoChart: echarts.ECharts | null = null
let barsChart: echarts.ECharts | null = null
let pieChart: echarts.ECharts | null = null

const hasPareto = computed(() => (report.value?.charts?.pareto || []).length > 0)
const hasBars = computed(() => (report.value?.charts?.bars || []).length > 0)
const hasPie = computed(() => (report.value?.charts?.pie || []).length > 0)

function fmtKpi(k: { value: number | string | null; format?: string }) {
  if (k.value == null || k.value === '') return '—'
  if (k.format === 'rate' && typeof k.value === 'number') {
    return `${(k.value * 100).toFixed(1)}%`
  }
  return String(k.value)
}

function formatCell(v: unknown) {
  if (v == null) return '—'
  if (typeof v === 'string' && /^\d{4}-\d{2}-\d{2}/.test(v)) return v.slice(0, 10)
  return String(v)
}

function pct(v: number | null | undefined) {
  if (v == null || Number.isNaN(v)) return null
  return Math.round(v * 1000) / 10
}

function renderCharts() {
  const c = report.value?.charts
  if (!c) return
  if (trendRef.value) {
    trendChart = trendChart || echarts.init(trendRef.value)
    const series = (c.trend.series || []).map((s) => ({
      name: s.name,
      type: s.type === 'bar' ? 'bar' : 'line',
      smooth: s.type !== 'bar',
      barMaxWidth: 28,
      data: s.as_percent ? s.data.map((x) => pct(x as number | null)) : s.data,
    }))
    trendChart.setOption(
      {
        color: ['#2563eb', '#059669', '#d97706'],
        tooltip: { trigger: 'axis' },
        legend: { top: 0 },
        grid: { left: 48, right: 24, top: 36, bottom: 28 },
        xAxis: { type: 'category', data: c.trend.labels, axisLabel: { hideOverlap: true } },
        yAxis: { type: 'value' },
        series,
      },
      true,
    )
  }
  if (hasPareto.value && paretoRef.value) {
    paretoChart = paretoChart || echarts.init(paretoRef.value)
    const top = c.pareto || []
    paretoChart.setOption(
      {
        color: ['#dc2626', '#64748b'],
        tooltip: { trigger: 'axis' },
        grid: { left: 48, right: 48, top: 28, bottom: 64 },
        xAxis: {
          type: 'category',
          data: top.map((x) => x.name),
          axisLabel: { rotate: 28, fontSize: 10, width: 72, overflow: 'truncate' },
        },
        yAxis: [
          { type: 'value' },
          { type: 'value', min: 0, max: 100, splitLine: { show: false } },
        ],
        series: [
          { name: '数量', type: 'bar', data: top.map((x) => x.value), barMaxWidth: 32 },
          {
            name: '累计%',
            type: 'line',
            yAxisIndex: 1,
            data: top.map((x) => Math.round(x.cum_rate * 1000) / 10),
          },
        ],
      },
      true,
    )
  }
  if (hasBars.value && barsRef.value) {
    barsChart = barsChart || echarts.init(barsRef.value)
    const bars = c.bars || []
    barsChart.setOption(
      {
        color: ['#2563eb', '#f59e0b'],
        tooltip: { trigger: 'axis' },
        grid: { left: 48, right: 48, top: 28, bottom: 28 },
        xAxis: { type: 'category', data: bars.map((x) => x.name) },
        yAxis: [
          { type: 'value', name: '数量' },
          { type: 'value', name: '%', min: 0, max: 100, splitLine: { show: false } },
        ],
        series: [
          { name: '数量', type: 'bar', data: bars.map((x) => x.value), barMaxWidth: 36 },
          {
            name: '比率%',
            type: 'line',
            yAxisIndex: 1,
            data: bars.map((x) => pct(x.rate ?? null)),
          },
        ],
      },
      true,
    )
  }
  if (hasPie.value && pieRef.value) {
    pieChart = pieChart || echarts.init(pieRef.value)
    pieChart.setOption(
      {
        tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
        legend: { type: 'scroll', bottom: 0 },
        series: [
          {
            type: 'pie',
            radius: ['36%', '62%'],
            center: ['50%', '46%'],
            data: (c.pie || []).map((x) => ({ name: x.name, value: x.value })),
          },
        ],
      },
      true,
    )
  }
}

function resize() {
  trendChart?.resize()
  paretoChart?.resize()
  barsChart?.resize()
  pieChart?.resize()
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!typeId.value || typeId.value < 1 || typeId.value > 9) {
    loadError.value = '无效报表类型'
    return
  }
  if (!quiet) loading.value = true
  loadError.value = ''
  try {
    report.value = await fetchQaMonthlyTypeSummary(typeId.value, {
      year_month: month.value || undefined,
      customer_code: customer.value || undefined,
    })
    tabs.openTab(route.fullPath, report.value.name)
    await nextTick()
    renderCharts()
  } catch (e) {
    report.value = null
    loadError.value = e instanceof Error ? e.message : '加载失败'
    ElMessage.error(loadError.value)
  } finally {
    if (!quiet) loading.value = false
  }
}

function goBack() {
  tabs.openTab('/quality/sync', '月报同步')
  void router.push('/quality/sync')
}
function goDetail() {
  const p = report.value?.detail_path || '/quality/sync'
  tabs.openTab(p, '明细')
  void router.push(p)
}

watch([typeId, month, customer], () => {
  void load()
})

usePageReload(load)
onMounted(() => {
  void load()
  window.addEventListener('resize', resize)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', resize)
  trendChart?.dispose()
  paretoChart?.dispose()
  barsChart?.dispose()
  pieChart?.dispose()
})
</script>

<style scoped>
.toolbar-left {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.title {
  font-size: 15px;
}
.kpi-row {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
.kpi {
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
  padding: 12px 14px;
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
.panel h3 {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 600;
}
.err {
  color: var(--el-color-danger);
  margin: 0 0 12px;
}
.hint-banner {
  margin: 0 0 12px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
</style>
