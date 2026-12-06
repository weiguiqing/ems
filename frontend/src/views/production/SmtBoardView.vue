<template>
  <div ref="rootRef" class="smt-board" :class="{ 'is-fullscreen': isFullscreen }">
    <header class="board-header">
      <div class="brand">
        <button v-if="!isFullscreen" type="button" class="back-btn" @click="goBack">‹</button>
        <div class="brand-text">
          <h1>SMT 车间看板</h1>
          <p class="sub">{{ data?.date || day }} · {{ data?.shift_label || shiftLabel }}</p>
        </div>
      </div>

      <div class="header-actions">
        <div v-if="!isFullscreen" class="admin-bar">
          <el-date-picker
            v-model="day"
            type="date"
            value-format="YYYY-MM-DD"
            :clearable="false"
            size="small"
            style="width: 138px"
            @change="reload"
          />
          <el-radio-group v-model="shift" size="small" @change="onShiftManual">
            <el-radio-button value="day">白班</el-radio-button>
            <el-radio-button value="night">夜班</el-radio-button>
          </el-radio-group>
          <el-button size="small" :loading="loading && !quiet" @click="reload">刷新</el-button>
        </div>
        <button type="button" class="ghost-btn" @click="toggleFullscreen">
          {{ isFullscreen ? '退出全屏' : '全屏' }}
        </button>
        <div class="live-clock">
          <span class="live-badge" :class="{ syncing: quiet }">
            <i class="live-dot" />
            LIVE
          </span>
          <time class="clock">{{ clockText }}</time>
        </div>
      </div>
    </header>

    <div v-loading="loading && !quiet" class="board-body">
      <!-- 左：趋势图 -->
      <aside class="col-left">
        <section class="chart-panel">
          <header class="panel-title">数量趋势</header>
          <div ref="qtyChartRef" class="chart" />
        </section>
        <section class="chart-panel">
          <header class="panel-title">生产趋势</header>
          <div ref="prodChartRef" class="chart" />
        </section>
        <section class="chart-panel">
          <header class="panel-title">效率趋势</header>
          <div ref="effChartRef" class="chart" />
        </section>
      </aside>

      <!-- 中：当前班次 6 线 -->
      <section class="col-center">
        <header class="center-head">
          <div class="center-title">
            <h2>实时线体状态</h2>
            <span class="shift-tag" :class="shift">{{ shiftLabel }}</span>
          </div>
          <span>{{ runningCount }} 线在制 · 共 {{ stageLines.length }} 线</span>
        </header>
        <div class="line-grid">
          <article
            v-for="line in stageLines"
            :key="line.line_no"
            class="line-card"
            :class="[lineVisual(line), { bump: bumped[line.line_no] }]"
          >
            <header class="line-head">
              <div class="line-title">
                <span class="pulse" :class="lineVisual(line)" />
                <strong>{{ line.display_name }}</strong>
                <em>{{ lineStatusText(line) }}</em>
              </div>
              <div class="line-nums">
                <span>产量 <b>{{ line.output }}</b></span>
                <span class="ng">NG <b>{{ line.ng }}</b></span>
                <span :class="{ alert: isYieldAlert(line) }">
                  良率 <b>{{ fmtRate(line.yield_rate) }}</b>
                </span>
              </div>
            </header>
            <div class="line-meta">
              <span>机型 {{ line.top_model || '—' }}</span>
              <span>订单 {{ line.top_purchase_no || '—' }}</span>
              <span v-if="planOf(line) > 0">计划 {{ planOf(line) }} · 达成 {{ fmtAttain(line) }}</span>
            </div>
            <ul v-if="line.orders?.length" class="order-list">
              <li v-for="(o, idx) in line.orders.slice(0, 3)" :key="o.mo_no || idx">
                <div class="order-row">
                  <span class="o-model">{{ o.model_code || o.model_name || '—' }}</span>
                  <span class="o-qty">{{ o.qty }}</span>
                  <span class="o-wo">{{ o.purchase_no || o.mo_no }}</span>
                </div>
                <div class="mini-bar">
                  <div class="mini-fill" :style="{ width: orderBarWidth(line, o.qty) }" />
                </div>
              </li>
            </ul>
            <div v-else class="no-order">暂无在制工单</div>
          </article>
          <p v-if="!stageLines.length" class="empty">暂无线体数据</p>
        </div>
      </section>

      <!-- 右：KPI + 预警 + 排行 -->
      <aside class="col-right">
        <section class="kpi-panel" :class="{ tick: kpiTick }">
          <div class="kpi-tile">
            <span>总产量</span>
            <strong>{{ kpi.output }}</strong>
          </div>
          <div class="kpi-tile ok">
            <span>良品</span>
            <strong>{{ kpi.pass }}</strong>
          </div>
          <div class="kpi-tile ng">
            <span>不良</span>
            <strong>{{ kpi.ng }}</strong>
          </div>
          <div class="kpi-tile" :class="{ alert: yieldAlertPlant }">
            <span>直通率</span>
            <strong>{{ fmtRate(kpi.yield_rate) }}</strong>
          </div>
          <div class="kpi-tile">
            <span>在制订单</span>
            <strong>{{ kpi.active_orders }}</strong>
          </div>
        </section>

        <section class="alert-panel">
          <header class="panel-title warn">预警信息</header>
          <ul class="alert-list">
            <li v-for="a in alertItems" :key="a.key">
              <i class="alert-dot" />
              <span>{{ a.text }}</span>
            </li>
            <li v-if="!alertItems.length" class="quiet">本班无良率破线预警</li>
          </ul>
        </section>

        <section class="rank-panel">
          <header class="panel-title">质量排行</header>
          <div ref="rankChartRef" class="chart rank-chart" />
        </section>
      </aside>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { fetchSmtBoard, type SmtBoardData, type SmtBoardLine } from '@/api/production'
import { usePageReload } from '@/composables/usePageReload'

const YIELD_TARGET_DEFAULT = 98
const POLL_MS = 30000

/** 白班 08:00–20:00，其余夜班 */
function detectShift(): 'day' | 'night' {
  const h = new Date().getHours()
  return h >= 8 && h < 20 ? 'day' : 'night'
}

const router = useRouter()
const rootRef = ref<HTMLElement | null>(null)
const qtyChartRef = ref<HTMLElement | null>(null)
const prodChartRef = ref<HTMLElement | null>(null)
const effChartRef = ref<HTMLElement | null>(null)
const rankChartRef = ref<HTMLElement | null>(null)

const day = ref(new Date().toISOString().slice(0, 10))
const shift = ref<'day' | 'night'>(detectShift())
const shiftPinned = ref(false)
const loading = ref(false)
const quiet = ref(false)
const data = ref<SmtBoardData | null>(null)
const isFullscreen = ref(false)
const clockText = ref('')
const kpiTick = ref(false)
const bumped = reactive<Record<string, boolean>>({})

let qtyChart: echarts.ECharts | null = null
let prodChart: echarts.ECharts | null = null
let effChart: echarts.ECharts | null = null
let rankChart: echarts.ECharts | null = null
let pollTimer: number | undefined
let clockTimer: number | undefined
let kpiTickTimer: number | undefined
let prevAutoShift: 'day' | 'night' = detectShift()
const bumpTimers = new Map<string, number>()
let prevKpiSig = ''
const prevLineOutput = new Map<string, number>()

const kpi = computed(
  () =>
    data.value?.kpi || {
      output: 0,
      pass: 0,
      ng: 0,
      yield_rate: null,
      active_orders: 0,
      running_lines: 0,
      day_output: 0,
      night_output: 0,
    }
)

const yieldTarget = computed(() => Number(data.value?.yield_target ?? YIELD_TARGET_DEFAULT))
const stageLines = computed<SmtBoardLine[]>(() => data.value?.lines || [])
const runningCount = computed(() => stageLines.value.filter((l) => l.status === 'running').length)

const yieldAlertPlant = computed(() => {
  const y = kpi.value.yield_rate
  return y != null && Number(y) < yieldTarget.value && (kpi.value.output || 0) > 0
})

const shiftLabel = computed(() => (shift.value === 'day' ? '白班' : '夜班'))

const planMap = computed(() => {
  const map = new Map<string, number>()
  for (const p of data.value?.charts?.plan_vs_actual || []) {
    map.set(p.line, Number(p.plan) || 0)
  }
  return map
})

function fmtRate(v: number | null | undefined) {
  if (v == null || Number.isNaN(Number(v))) return '—'
  return `${Number(v).toFixed(1)}%`
}

function planOf(line: SmtBoardLine) {
  if (line.plan != null && Number(line.plan) > 0) return Number(line.plan)
  return planMap.value.get(line.display_name) || 0
}

function fmtAttain(line: SmtBoardLine) {
  if (line.attain_rate != null) return `${Number(line.attain_rate).toFixed(0)}%`
  const plan = planOf(line)
  if (plan <= 0) return ''
  return `${Math.round((line.output / plan) * 100)}%`
}

function isYieldAlert(line: SmtBoardLine) {
  if (line.yield_alert) return true
  return (
    line.yield_rate != null &&
    Number(line.yield_rate) < yieldTarget.value &&
    (line.output || 0) > 0
  )
}

function lineVisual(line: SmtBoardLine) {
  if (isYieldAlert(line)) return 'alarm'
  if (line.status === 'running') return 'running'
  if (line.status === 'assigned') return 'assigned'
  return 'idle'
}

function lineStatusText(line: SmtBoardLine) {
  if (isYieldAlert(line) && line.status === 'running') return '良率告警'
  return line.status_label || '空闲'
}

function orderBarWidth(line: SmtBoardLine, qty: number) {
  const max = Math.max(1, ...((line.orders || []).map((o) => Number(o.qty) || 0)))
  return `${Math.max(8, Math.round((Number(qty) / max) * 100))}%`
}

const alertItems = computed(() => {
  const fromLines = stageLines.value
    .filter((l) => isYieldAlert(l) || l.ng > 0)
    .sort((a, b) => b.ng - a.ng)
    .slice(0, 8)
    .map((l) => ({
      key: `line-${l.line_no}`,
      text: `${l.display_name} 良率 ${fmtRate(l.yield_rate)} · 不良 ${l.ng}`,
    }))
  const fromRank = (data.value?.charts?.anomaly_rank || []).slice(0, 6).map((r) => ({
    key: `rank-${r.rank}-${r.name}`,
    text: r.label || `${r.name} 不良 ${r.ng}`,
  }))
  const seen = new Set<string>()
  const out: Array<{ key: string; text: string }> = []
  for (const item of [...fromLines, ...fromRank]) {
    if (seen.has(item.text)) continue
    seen.add(item.text)
    out.push(item)
    if (out.length >= 8) break
  }
  return out
})

const axisStyle = {
  axisLabel: { color: '#7a8fa8', fontSize: 10 },
  axisLine: { lineStyle: { color: 'rgba(120, 160, 200, 0.22)' } },
  axisTick: { show: false },
  splitLine: { lineStyle: { color: 'rgba(120, 160, 200, 0.08)' } },
}

function ensureCharts() {
  if (qtyChartRef.value && !qtyChart) qtyChart = echarts.init(qtyChartRef.value)
  if (prodChartRef.value && !prodChart) prodChart = echarts.init(prodChartRef.value)
  if (effChartRef.value && !effChart) effChart = echarts.init(effChartRef.value)
  if (rankChartRef.value && !rankChart) rankChart = echarts.init(rankChartRef.value)
}

function flashKpi() {
  kpiTick.value = false
  void nextTick(() => {
    kpiTick.value = true
    if (kpiTickTimer) window.clearTimeout(kpiTickTimer)
    kpiTickTimer = window.setTimeout(() => {
      kpiTick.value = false
    }, 520)
  })
}

function bumpLine(key: string) {
  bumped[key] = false
  void nextTick(() => {
    bumped[key] = true
    const prev = bumpTimers.get(key)
    if (prev) window.clearTimeout(prev)
    bumpTimers.set(
      key,
      window.setTimeout(() => {
        bumped[key] = false
        bumpTimers.delete(key)
      }, 650)
    )
  })
}

function noteDataMotion(next: SmtBoardData) {
  const sig = `${next.kpi?.output ?? 0}|${next.kpi?.ng ?? 0}|${next.kpi?.yield_rate ?? ''}|${next.kpi?.running_lines ?? 0}`
  if (prevKpiSig && prevKpiSig !== sig) flashKpi()
  prevKpiSig = sig
  for (const line of next.lines || []) {
    const key = String(line.line_no)
    const out = Number(line.output) || 0
    const prev = prevLineOutput.get(key)
    if (prev != null && prev !== out) bumpLine(key)
    prevLineOutput.set(key, out)
  }
}

function renderCharts() {
  ensureCharts()
  const models = data.value?.charts?.model_defect || []
  const planAct = data.value?.charts?.plan_vs_actual || []
  const trend = data.value?.charts?.efficiency_trend || []
  const defects = data.value?.charts?.defect_dist || []
  const target = yieldTarget.value

  qtyChart?.setOption(
    {
      backgroundColor: 'transparent',
      animationDuration: 500,
      grid: { left: 36, right: 28, top: 28, bottom: 28 },
      legend: {
        top: 2,
        right: 4,
        textStyle: { color: '#8aa0b8', fontSize: 10 },
        itemWidth: 10,
        itemHeight: 8,
      },
      tooltip: {
        trigger: 'axis',
        backgroundColor: 'rgba(12, 20, 32, 0.95)',
        borderColor: 'rgba(120, 160, 200, 0.25)',
        textStyle: { color: '#e8eef6', fontSize: 12 },
      },
      xAxis: {
        type: 'category',
        data: models.map((m) => m.model),
        ...axisStyle,
        axisLabel: {
          ...axisStyle.axisLabel,
          interval: 0,
          formatter: (v: string) => (v.length > 6 ? `${v.slice(0, 6)}…` : v),
        },
      },
      yAxis: [{ type: 'value', ...axisStyle }, { type: 'value', ...axisStyle, splitLine: { show: false } }],
      series: [
        {
          name: '良品',
          type: 'bar',
          data: models.map((m) => m.pass),
          barWidth: 10,
          itemStyle: { color: '#3d9bff', borderRadius: [2, 2, 0, 0] },
        },
        {
          name: '不良',
          type: 'line',
          yAxisIndex: 1,
          data: models.map((m) => m.ng),
          smooth: true,
          symbol: 'circle',
          symbolSize: 5,
          lineStyle: { width: 2, color: '#e0a106' },
          itemStyle: { color: '#e0a106' },
        },
      ],
    },
    { notMerge: true }
  )

  prodChart?.setOption(
    {
      backgroundColor: 'transparent',
      animationDuration: 500,
      grid: { left: 36, right: 16, top: 28, bottom: 28 },
      legend: {
        top: 2,
        right: 4,
        textStyle: { color: '#8aa0b8', fontSize: 10 },
        itemWidth: 10,
        itemHeight: 8,
      },
      tooltip: {
        trigger: 'axis',
        backgroundColor: 'rgba(12, 20, 32, 0.95)',
        borderColor: 'rgba(120, 160, 200, 0.25)',
        textStyle: { color: '#e8eef6', fontSize: 12 },
      },
      xAxis: {
        type: 'category',
        data: planAct.map((p) => p.line),
        ...axisStyle,
      },
      yAxis: { type: 'value', ...axisStyle },
      series: [
        {
          name: '计划',
          type: 'bar',
          data: planAct.map((p) => p.plan),
          barWidth: 10,
          itemStyle: { color: '#3d9bff', borderRadius: [2, 2, 0, 0] },
        },
        {
          name: '实际',
          type: 'line',
          data: planAct.map((p) => p.actual),
          smooth: true,
          symbol: 'circle',
          symbolSize: 5,
          lineStyle: { width: 2, color: '#ff8a3d' },
          itemStyle: { color: '#ff8a3d' },
        },
      ],
    },
    { notMerge: true }
  )

  effChart?.setOption(
    {
      backgroundColor: 'transparent',
      animationDuration: 500,
      grid: { left: 36, right: 12, top: 20, bottom: 28 },
      tooltip: {
        trigger: 'axis',
        backgroundColor: 'rgba(12, 20, 32, 0.95)',
        borderColor: 'rgba(120, 160, 200, 0.25)',
        textStyle: { color: '#e8eef6', fontSize: 12 },
      },
      xAxis: {
        type: 'category',
        data: trend.map((t) => t.hour),
        ...axisStyle,
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: 100,
        ...axisStyle,
        axisLabel: { ...axisStyle.axisLabel, formatter: '{value}' },
      },
      series: [
        {
          name: '良率',
          type: 'line',
          data: trend.map((t) => t.yield_rate),
          smooth: true,
          showSymbol: false,
          lineStyle: { width: 2, color: '#3d9bff' },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: 'rgba(61, 155, 255, 0.28)' },
              { offset: 1, color: 'rgba(61, 155, 255, 0.02)' },
            ]),
          },
        },
        {
          name: '目标',
          type: 'line',
          data: trend.map((t) => t.target ?? target),
          symbol: 'none',
          lineStyle: { type: 'dashed', color: '#e05454', width: 1.5 },
        },
      ],
    },
    { notMerge: true }
  )

  const rankRows = (defects.length ? defects : (data.value?.charts?.anomaly_rank || []).map((r) => ({
    name: r.name,
    value: r.ng,
  }))).slice(0, 8)
  const names = rankRows.map((r) => r.name).reverse()
  const values = rankRows.map((r) => Number(r.value) || 0).reverse()

  rankChart?.setOption(
    {
      backgroundColor: 'transparent',
      animationDuration: 500,
      grid: { left: 72, right: 28, top: 8, bottom: 8 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: 'rgba(12, 20, 32, 0.95)',
        borderColor: 'rgba(120, 160, 200, 0.25)',
        textStyle: { color: '#e8eef6', fontSize: 12 },
      },
      xAxis: {
        type: 'value',
        ...axisStyle,
        splitLine: { show: false },
      },
      yAxis: {
        type: 'category',
        data: names,
        axisLabel: {
          color: '#9eb3c9',
          fontSize: 11,
          formatter: (v: string) => (v.length > 8 ? `${v.slice(0, 8)}…` : v),
        },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      series: [
        {
          type: 'bar',
          data: values,
          barWidth: 12,
          itemStyle: {
            borderRadius: [0, 4, 4, 0],
            color: new echarts.graphic.LinearGradient(0, 0, 1, 0, [
              { offset: 0, color: '#c47d0e' },
              { offset: 1, color: '#e05454' },
            ]),
          },
          label: {
            show: true,
            position: 'right',
            color: '#ffc48a',
            fontSize: 11,
          },
        },
      ],
    },
    { notMerge: true }
  )
}

async function load(opts?: { quiet?: boolean }) {
  quiet.value = !!opts?.quiet
  if (!quiet.value) loading.value = true
  try {
    const next = await fetchSmtBoard({ date: day.value, shift: shift.value })
    noteDataMotion(next)
    data.value = next
    await nextTick()
    renderCharts()
  } finally {
    loading.value = false
    quiet.value = false
  }
}

function reload() {
  void load()
}

function onShiftManual() {
  shiftPinned.value = true
  void load()
}

function applyAutoShift(next: 'day' | 'night') {
  if (shift.value === next) return
  shift.value = next
  void load({ quiet: true })
}

function goBack() {
  if (window.history.length > 1) router.back()
  else router.push('/')
}

function tickClock() {
  const now = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  clockText.value = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`

  const auto = detectShift()
  if (auto !== prevAutoShift) {
    // 跨班点：强制跟随当前班
    prevAutoShift = auto
    shiftPinned.value = false
    applyAutoShift(auto)
    return
  }
  prevAutoShift = auto
  if (!shiftPinned.value && shift.value !== auto) {
    applyAutoShift(auto)
  }
}

async function toggleFullscreen() {
  const el = rootRef.value
  if (!el) return
  if (!document.fullscreenElement) {
    await el.requestFullscreen?.()
    isFullscreen.value = true
  } else {
    await document.exitFullscreen?.()
    isFullscreen.value = false
  }
}

function onFsChange() {
  isFullscreen.value = !!document.fullscreenElement
  nextTick(() => {
    qtyChart?.resize()
    prodChart?.resize()
    effChart?.resize()
    rankChart?.resize()
  })
}

function onResize() {
  qtyChart?.resize()
  prodChart?.resize()
  effChart?.resize()
  rankChart?.resize()
}

usePageReload(load)

onMounted(() => {
  tickClock()
  clockTimer = window.setInterval(tickClock, 1000)
  pollTimer = window.setInterval(() => void load({ quiet: true }), POLL_MS)
  document.addEventListener('fullscreenchange', onFsChange)
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  if (pollTimer) window.clearInterval(pollTimer)
  if (clockTimer) window.clearInterval(clockTimer)
  if (kpiTickTimer) window.clearTimeout(kpiTickTimer)
  for (const t of bumpTimers.values()) window.clearTimeout(t)
  bumpTimers.clear()
  document.removeEventListener('fullscreenchange', onFsChange)
  window.removeEventListener('resize', onResize)
  qtyChart?.dispose()
  prodChart?.dispose()
  effChart?.dispose()
  rankChart?.dispose()
})
</script>

<style scoped>
@import url('https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');

.smt-board {
  --bg0: #071018;
  --bg1: #0c1826;
  --panel: #122033;
  --panel-border: rgba(90, 140, 190, 0.18);
  --text: #e8eef6;
  --muted: #8aa0b8;
  --ok: #2ecc71;
  --warn: #e0a106;
  --ng: #e05454;
  --accent: #3d9bff;
  --idle: #6a7d92;
  --num: 'Barlow Condensed', 'DIN Alternate', 'Arial Narrow', sans-serif;
  --sans: 'IBM Plex Sans', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  height: 100%;
  max-height: var(--ems-content-h);
  padding: 8px 12px 10px;
  color: var(--text);
  font-family: var(--sans);
  background: radial-gradient(120% 80% at 50% -10%, #143048 0%, var(--bg0) 45%, var(--bg1) 100%);
  box-sizing: border-box;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.smt-board.is-fullscreen {
  height: 100vh;
  max-height: 100vh;
  padding: 10px 14px 12px;
}

.board-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex: 0 0 auto;
}
.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.back-btn {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: 1px solid var(--panel-border);
  background: rgba(18, 32, 51, 0.9);
  color: var(--text);
  font-size: 20px;
  line-height: 1;
  cursor: pointer;
}
.brand-text h1 {
  margin: 0;
  font-family: var(--num);
  font-size: 26px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #f2f7fc;
}
.brand-text .sub {
  margin: 2px 0 0;
  color: var(--muted);
  font-size: 12px;
}
.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.admin-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.ghost-btn {
  border: 1px solid var(--panel-border);
  background: rgba(18, 32, 51, 0.9);
  color: var(--text);
  border-radius: 6px;
  padding: 6px 10px;
  font-size: 12px;
  cursor: pointer;
}
.live-clock {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 1px;
}
.live-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: #2ecc71;
}
.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--ok);
  animation: breathe 1.8s ease-out infinite;
}
.live-badge.syncing {
  color: var(--accent);
}
.live-badge.syncing .live-dot {
  background: var(--accent);
}
.clock {
  font-family: var(--num);
  font-size: 24px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: #f2f7fc;
}

.board-body {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(220px, 0.85fr) minmax(0, 1.55fr) minmax(220px, 0.85fr);
  gap: 8px;
}

.col-left,
.col-right {
  min-width: 0;
  min-height: 0;
  display: grid;
  gap: 8px;
}
.col-left {
  grid-template-rows: repeat(3, minmax(0, 1fr));
}
.col-right {
  grid-template-rows: auto minmax(120px, 0.85fr) minmax(0, 1.1fr);
}

.chart-panel,
.alert-panel,
.rank-panel,
.kpi-panel {
  border: 1px solid var(--panel-border);
  border-radius: 8px;
  background: rgba(18, 32, 51, 0.88);
  min-height: 0;
  overflow: hidden;
}
.chart-panel,
.rank-panel {
  display: flex;
  flex-direction: column;
  padding: 6px 8px 4px;
}
.panel-title {
  flex: 0 0 auto;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.1em;
  color: #b7c9dc;
  padding: 2px 2px 4px;
}
.panel-title.warn {
  color: #ffb45c;
}
.chart {
  flex: 1 1 auto;
  min-height: 0;
}

.col-center {
  min-width: 0;
  min-height: 0;
  border: 1px solid var(--panel-border);
  border-radius: 8px;
  background: rgba(18, 32, 51, 0.72);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.center-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 8px 12px 4px;
  flex: 0 0 auto;
  gap: 8px;
}
.center-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.center-head h2 {
  margin: 0;
  font-size: 14px;
  letter-spacing: 0.1em;
}
.center-head > span {
  color: var(--muted);
  font-size: 12px;
}
.shift-tag {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.1em;
  padding: 2px 8px;
  border-radius: 4px;
}
.shift-tag.day {
  color: #7ec8ff;
  background: rgba(61, 155, 255, 0.12);
  border: 1px solid rgba(61, 155, 255, 0.28);
}
.shift-tag.night {
  color: #ffc48a;
  background: rgba(224, 161, 6, 0.12);
  border: 1px solid rgba(224, 161, 6, 0.28);
}
.line-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  grid-template-rows: repeat(3, minmax(0, 1fr));
  gap: 6px;
  padding: 4px 8px 8px;
  overflow: hidden;
}
.line-card {
  border: 1px solid var(--panel-border);
  border-radius: 8px;
  background: rgba(10, 18, 28, 0.72);
  padding: 8px 10px;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.line-card.running {
  border-color: rgba(46, 204, 113, 0.4);
  box-shadow: inset 3px 0 0 var(--ok);
}
.line-card.alarm {
  border-color: rgba(224, 84, 84, 0.5);
  box-shadow: inset 3px 0 0 var(--ng);
  animation: card-pulse 2.2s ease-in-out infinite;
}
.line-card.assigned {
  box-shadow: inset 3px 0 0 var(--warn);
}
.line-card.idle {
  opacity: 0.78;
}
.line-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.line-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.line-title strong {
  font-family: var(--num);
  font-size: 20px;
  letter-spacing: 0.04em;
}
.line-title em {
  font-style: normal;
  font-size: 11px;
  color: var(--muted);
}
.line-nums {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
  color: var(--muted);
}
.line-nums b {
  font-family: var(--num);
  font-size: 18px;
  color: #f2f7fc;
  margin-left: 2px;
}
.line-nums .ng b,
.ng {
  color: var(--ng);
}
.line-nums .alert b,
.alert {
  color: var(--ng);
}
.line-card.bump .line-nums b {
  animation: num-bump 0.65s ease;
}
.line-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-top: 4px;
  font-size: 12px;
  color: var(--muted);
}
.order-list {
  list-style: none;
  margin: 6px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.order-row {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) auto minmax(0, 1fr);
  gap: 8px;
  align-items: baseline;
  font-size: 12px;
}
.o-model {
  color: #d5e4f5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.o-qty {
  font-family: var(--num);
  color: #9fd0ff;
}
.o-wo {
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: right;
}
.mini-bar {
  height: 4px;
  border-radius: 99px;
  background: rgba(120, 160, 200, 0.12);
  overflow: hidden;
  margin-top: 2px;
}
.mini-fill {
  height: 100%;
  border-radius: 99px;
  background: linear-gradient(90deg, #3d9bff, #2ecc71);
}
.no-order,
.empty,
.quiet {
  color: var(--muted);
  font-size: 12px;
  margin: 6px 0 0;
}

.kpi-panel {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  padding: 8px;
}
.kpi-panel.tick .kpi-tile strong {
  animation: num-bump 0.52s ease;
}
.kpi-tile {
  border: 1px solid var(--panel-border);
  border-radius: 6px;
  background: rgba(8, 14, 22, 0.55);
  padding: 8px 10px;
  min-width: 0;
}
.kpi-tile:first-child {
  grid-column: 1 / -1;
}
.kpi-tile span {
  display: block;
  color: var(--muted);
  font-size: 11px;
  letter-spacing: 0.08em;
}
.kpi-tile strong {
  display: block;
  margin-top: 2px;
  font-family: var(--num);
  font-size: 28px;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  color: #f2f7fc;
}
.kpi-tile.ok strong {
  color: #7dffb0;
}
.kpi-tile.ng strong {
  color: #ff9a9a;
}
.kpi-tile.alert strong {
  color: #ff9a9a;
}

.alert-panel {
  display: flex;
  flex-direction: column;
  padding: 8px 10px;
}
.alert-list {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow: auto;
  flex: 1 1 auto;
  min-height: 0;
}
.alert-list li {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 0;
  border-bottom: 1px solid rgba(120, 160, 200, 0.08);
  font-size: 12px;
  color: #ffd2a8;
  line-height: 1.35;
}
.alert-dot {
  width: 6px;
  height: 6px;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--warn);
  flex: 0 0 auto;
  animation: breathe-red 1.6s ease-out infinite;
}

.pulse {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--idle);
  flex: 0 0 auto;
}
.pulse.running {
  background: var(--ok);
  animation: breathe 1.8s ease-out infinite;
}
.pulse.alarm {
  background: var(--ng);
  animation: breathe-red 1.4s ease-out infinite;
}
.pulse.assigned {
  background: var(--warn);
}

@keyframes breathe {
  0% {
    box-shadow: 0 0 0 0 rgba(46, 204, 113, 0.45);
  }
  70% {
    box-shadow: 0 0 0 8px rgba(46, 204, 113, 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(46, 204, 113, 0);
  }
}
@keyframes breathe-red {
  0% {
    box-shadow: 0 0 0 0 rgba(224, 84, 84, 0.45);
  }
  70% {
    box-shadow: 0 0 0 8px rgba(224, 84, 84, 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(224, 84, 84, 0);
  }
}
@keyframes card-pulse {
  0%,
  100% {
    box-shadow: inset 3px 0 0 var(--ng), 0 0 0 0 rgba(224, 84, 84, 0);
  }
  50% {
    box-shadow: inset 3px 0 0 var(--ng), 0 0 0 1px rgba(224, 84, 84, 0.28);
  }
}
@keyframes num-bump {
  0%,
  100% {
    transform: scale(1);
  }
  35% {
    transform: scale(1.08);
    color: var(--accent);
  }
}

@media (prefers-reduced-motion: reduce) {
  .live-dot,
  .pulse.running,
  .pulse.alarm,
  .alert-dot,
  .line-card.alarm,
  .kpi-panel.tick .kpi-tile strong,
  .line-card.bump .line-nums b {
    animation: none !important;
  }
}

@media (max-width: 1280px) {
  .board-body {
    grid-template-columns: 1fr;
    overflow: auto;
  }
  .col-left {
    grid-template-rows: repeat(3, 180px);
  }
  .line-grid {
    grid-template-columns: 1fr;
    grid-template-rows: none;
    overflow: auto;
  }
  .smt-board {
    height: auto;
    max-height: none;
    overflow: auto;
  }
}

:deep(.el-loading-mask) {
  background-color: rgba(7, 16, 24, 0.65);
}
:deep(.el-radio-button__inner),
:deep(.el-input__wrapper),
:deep(.el-button) {
  background: rgba(18, 32, 51, 0.95) !important;
  color: var(--text) !important;
  border-color: var(--panel-border) !important;
  box-shadow: none !important;
}
:deep(.el-radio-button__original-radio:checked + .el-radio-button__inner) {
  background: rgba(61, 155, 255, 0.22) !important;
  border-color: rgba(61, 155, 255, 0.45) !important;
  color: #d7ebff !important;
}
</style>
