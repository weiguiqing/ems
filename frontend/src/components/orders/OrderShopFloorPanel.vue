<template>
  <div v-loading="loading" class="shop-floor">
    <header class="sf-head">
      <div class="sf-id">
        <strong>本单现场</strong>
        <span class="sf-pn">{{ purchaseNo || '—' }}</span>
        <span v-if="modelCode" class="sf-muted">{{ modelCode }}</span>
        <span v-if="displayMo" class="sf-muted">MO {{ displayMo }}</span>
      </div>
      <div class="sf-actions">
        <el-button type="primary" size="small" @click="onScan">过站扫码</el-button>
        <el-button size="small" @click="emit('open-board')">看板</el-button>
        <el-button size="small" :disabled="!moId" @click="emit('open-mo')">打开 MO</el-button>
      </div>
    </header>

    <div class="sf-pulse" :class="{ 'has-alert': anomalies.length > 0 }">
      <!-- 左脉搏：AOI -->
      <aside class="sf-side is-left">
        <p class="sf-side-title">AOI 脉搏</p>
        <button type="button" class="sf-pulse-num" @click="emit('open-boards', 'T')">
          <span>T面</span>
          <b>{{ num(row.aoi_t_qty) }}</b>
        </button>
        <button type="button" class="sf-pulse-num" @click="emit('open-boards', 'B')">
          <span>B面</span>
          <b>{{ num(row.aoi_b_qty) }}</b>
        </button>
        <div class="sf-wave" aria-hidden="true">
          <i /><i /><i /><i /><i />
        </div>
      </aside>

      <!-- 中：三站 + 中心环 -->
      <section class="sf-track">
        <button
          type="button"
          class="sf-node is-prev"
          :disabled="!prevStep"
          @click="prevStep && onNode(prevStep)"
        >
          <em>已过</em>
          <strong>{{ stepName(prevStep) }}</strong>
          <span v-if="prevStep">{{ num(prevStep.qty) }}</span>
          <span v-else class="dim">—</span>
        </button>

        <div class="sf-rail" aria-hidden="true" />

        <div class="sf-center">
          <button type="button" class="sf-ring-wrap" :title="stuckText || '当前站'" @click="onScan">
            <svg class="sf-ring" viewBox="0 0 120 120" aria-hidden="true">
              <circle class="sf-ring-bg" cx="60" cy="60" r="52" />
              <circle
                class="sf-ring-fg"
                :class="{ alert: anomalies.length > 0 }"
                cx="60"
                cy="60"
                r="52"
                :style="ringStyle"
              />
            </svg>
            <div class="sf-ring-core">
              <span class="sf-ring-lab">{{ centerLabel }}</span>
              <b class="sf-ring-pct">{{ attainPct }}%</b>
              <span class="sf-ring-sub">
                {{ currentPassed ?? 0 }}
                <template v-if="planQty > 0"> / {{ planQty }}</template>
              </span>
            </div>
            <i v-if="anomalies.length" class="sf-alert-dot" :title="anomalies[0].label" />
          </button>
          <p class="sf-center-name">{{ stuckText || '暂无卡点' }}</p>
        </div>

        <div class="sf-rail" aria-hidden="true" />

        <button
          type="button"
          class="sf-node is-next"
          :disabled="!nextStep"
          @click="nextStep && onNode(nextStep)"
        >
          <em>下一站</em>
          <strong>{{ stepName(nextStep) }}</strong>
          <span v-if="nextStep">待过</span>
          <span v-else class="dim">—</span>
        </button>
      </section>

      <!-- 右脉搏：测试/入库 -->
      <aside class="sf-side is-right">
        <p class="sf-side-title">测试脉搏</p>
        <button type="button" class="sf-pulse-num" @click="emit('open-process', 'ict')">
          <span>ICT</span>
          <b>{{ num(row.ict_test_qty) }}</b>
        </button>
        <button type="button" class="sf-pulse-num" @click="emit('open-process', 'ate')">
          <span>ATE</span>
          <b>{{ num(row.ate_test_qty) }}</b>
        </button>
        <div class="sf-pulse-num is-static">
          <span>入库</span>
          <b>{{ inboundQty }}</b>
        </div>
        <div class="sf-wave delay" aria-hidden="true">
          <i /><i /><i /><i /><i />
        </div>
      </aside>
    </div>

    <div v-if="anomalies.length" class="sf-anomalies">
      <span v-for="a in anomalies" :key="a.key" class="sf-chip" :class="a.tone">{{ a.label }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { fetchOrderChain, type ChainStep } from '@/api/processScan'
import type { SrmOrder } from '@/types/order'

const props = defineProps<{
  row: SrmOrder
  soId?: number | null
}>()

const emit = defineEmits<{
  'open-boards': [side: 'T' | 'B']
  'open-process': [station: string]
  'open-scan': [station?: string]
  'open-board': []
  'open-mo': []
}>()

const RING_C = 2 * Math.PI * 52

const loading = ref(false)
const chainSteps = ref<ChainStep[]>([])
const chainMoNo = ref('')

const purchaseNo = computed(() => String(props.row.purchase_no || '').trim())
const modelCode = computed(() => String(props.row.product_goods_no || '').trim())
const moId = computed(() => Number(props.row.mo_id || 0))
const displayMo = computed(() => String(props.row.mo_no || chainMoNo.value || '').trim())
const planQty = computed(() => Number(props.row.mo_qty || props.row.batch_pur_qty || 0))

const inboundQty = computed(
  () =>
    Number(props.row.pending_ship_qty || 0) +
    Number(props.row.awaiting_ship_qty || 0) +
    Number(props.row.shipped_local_qty || 0),
)

/** 只取工位步（排除领料/入库门）以便三站脉搏 */
const stationSteps = computed(() =>
  chainSteps.value.filter((s) => {
    const code = String(s.station || '').trim()
    const lab = String(s.label || '').trim()
    if (!code && (lab === '领料' || lab === '入库')) return false
    return true
  }),
)

const currentIdx = computed(() => {
  const steps = stationSteps.value
  const i = steps.findIndex((s) => s.state === 'current')
  if (i >= 0) return i
  const lastDone = [...steps].map((s, idx) => (s.state === 'done' ? idx : -1)).filter((x) => x >= 0)
  if (lastDone.length) return Math.min(lastDone[lastDone.length - 1] + 1, steps.length - 1)
  return steps.length ? 0 : -1
})

const currentStep = computed(() => {
  const i = currentIdx.value
  return i >= 0 ? stationSteps.value[i] || null : null
})

const prevStep = computed(() => {
  const i = currentIdx.value
  return i > 0 ? stationSteps.value[i - 1] || null : null
})

const nextStep = computed(() => {
  const i = currentIdx.value
  if (i < 0) return null
  return stationSteps.value[i + 1] || null
})

const stuckText = computed(() => {
  const step = currentStep.value
  if (step) return stepName(step)
  return String(props.row.stuck_label || '').trim()
})

const centerLabel = computed(() => {
  if (currentStep.value) return '当前'
  if (stuckText.value) return '卡点'
  return '待机'
})

const currentPassed = computed(() => {
  const step = currentStep.value
  if (step && step.qty != null) return Number(step.qty) || 0
  return null
})

const attainPct = computed(() => {
  const plan = planQty.value
  if (plan <= 0) return 0
  const passed = currentPassed.value
  const base =
    passed != null
      ? passed
      : Math.max(num(props.row.aoi_t_qty), num(props.row.aoi_b_qty), inboundQty.value)
  return Math.max(0, Math.min(100, Math.round((base / plan) * 100)))
})

const ringStyle = computed(() => {
  const pct = attainPct.value / 100
  const offset = RING_C * (1 - pct)
  return {
    strokeDasharray: `${RING_C}`,
    strokeDashoffset: `${offset}`,
  }
})

const anomalies = computed(() => {
  const out: Array<{ key: string; label: string; tone: string }> = []
  const kit = String(props.row.mc_kit_status || '').trim()
  if (kit === 'shortage' || kit === 'unkit') {
    out.push({
      key: 'kit',
      label: props.row.mc_kit_status_label || '缺料',
      tone: 'danger',
    })
  } else if (kit === 'partial') {
    out.push({
      key: 'kit',
      label: props.row.mc_kit_status_label || '部分齐套',
      tone: 'warn',
    })
  }
  for (const [key, st, lab] of [
    ['smt', props.row.pick_smt, props.row.pick_smt_label],
    ['dip', props.row.pick_dip, props.row.pick_dip_label],
    ['assy', props.row.pick_assy, props.row.pick_assy_label],
  ] as const) {
    const s = String(st || '').trim()
    if (s === 'pending' || s === 'to_confirm' || s === 'awaiting') {
      out.push({
        key: `pick-${key}`,
        label: String(lab || `${key.toUpperCase()}待领`).trim(),
        tone: 'warn',
      })
    }
  }
  if (!currentStep.value && props.row.stuck_label) {
    out.push({ key: 'stuck', label: String(props.row.stuck_label), tone: 'warn' })
  }
  return out
})

function num(v: unknown) {
  return Number(v || 0)
}

function stepName(step: ChainStep | null | undefined) {
  if (!step) return '—'
  const code = String(step.station || '').trim()
  let label = String(step.label || '').replace(/^W\d+\s*/i, '').trim()
  if (code && label.toUpperCase() === code.toUpperCase()) label = code
  if (code && label && !label.toUpperCase().includes(code.toUpperCase())) {
    return label
  }
  return label || code || '—'
}

function onNode(step: ChainStep) {
  const st = String(step.station || '').trim()
  if (st) emit('open-scan', st)
  else if (step.path) emit('open-scan', undefined)
}

function onScan() {
  const st = String(currentStep.value?.station || props.row.stuck_station || '').trim()
  emit('open-scan', st || undefined)
}

async function loadChain() {
  const key = purchaseNo.value
  if (!key) {
    chainSteps.value = []
    chainMoNo.value = ''
    return
  }
  loading.value = true
  try {
    const res = await fetchOrderChain(key, modelCode.value || undefined)
    chainSteps.value = res.steps || []
    chainMoNo.value = res.mo_no || ''
  } catch {
    chainSteps.value = []
    chainMoNo.value = ''
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void loadChain()
})
watch(
  () => [purchaseNo.value, modelCode.value, props.row.line_key],
  () => {
    void loadChain()
  },
)
</script>

<style scoped>
.shop-floor {
  --sf-ink: #122033;
  --sf-muted: #5b6b7c;
  --sf-line: rgba(40, 90, 140, 0.14);
  --sf-ok: #1b8f4e;
  --sf-accent: #1f6feb;
  --sf-warn: #c47d0e;
  --sf-ng: #c62828;
  --sf-panel: #ffffff;
  padding: 10px 16px 12px 28px;
  width: 100%;
  box-sizing: border-box;
  background:
    radial-gradient(520px 160px at 50% 0%, rgba(90, 170, 230, 0.16), transparent 70%),
    linear-gradient(180deg, #eaf3fb 0%, #f7fbff 100%);
}
.sf-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}
.sf-id {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  font-size: 13px;
  min-width: 0;
}
.sf-id strong {
  color: var(--sf-ink);
  font-size: 14px;
  letter-spacing: 0.06em;
}
.sf-pn {
  font-weight: 700;
  color: var(--sf-ink);
}
.sf-muted {
  color: var(--sf-muted);
}
.sf-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  flex: 0 0 auto;
}

.sf-pulse {
  display: grid;
  grid-template-columns: minmax(110px, 0.85fr) minmax(320px, 2.4fr) minmax(110px, 0.85fr);
  gap: 12px;
  align-items: stretch;
  width: 100%;
}
.sf-side {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--sf-line);
  border-radius: 12px;
  background: var(--sf-panel);
  overflow: hidden;
  min-width: 0;
}
.sf-side-title {
  margin: 0 0 2px;
  font-size: 11px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--sf-muted);
}
.sf-pulse-num {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 0;
  border: 0;
  background: transparent;
  cursor: pointer;
  color: inherit;
  font: inherit;
  text-align: left;
}
.sf-pulse-num.is-static {
  cursor: default;
}
.sf-pulse-num:not(.is-static):hover b {
  color: var(--sf-accent);
}
.sf-pulse-num span {
  color: var(--sf-muted);
  font-size: 12px;
}
.sf-pulse-num b {
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--sf-ink);
  line-height: 1;
}
.sf-wave {
  display: flex;
  align-items: flex-end;
  gap: 3px;
  height: 18px;
  margin-top: auto;
  opacity: 0.55;
}
.sf-wave i {
  display: block;
  width: 3px;
  border-radius: 99px;
  background: var(--sf-accent);
  animation: wave 1.2s ease-in-out infinite;
}
.sf-wave i:nth-child(1) {
  height: 6px;
  animation-delay: 0s;
}
.sf-wave i:nth-child(2) {
  height: 12px;
  animation-delay: 0.1s;
}
.sf-wave i:nth-child(3) {
  height: 16px;
  animation-delay: 0.2s;
}
.sf-wave i:nth-child(4) {
  height: 10px;
  animation-delay: 0.3s;
}
.sf-wave i:nth-child(5) {
  height: 7px;
  animation-delay: 0.4s;
}
.sf-wave.delay i {
  background: var(--sf-ok);
  animation-delay: calc(0.15s * var(--i, 1));
}
.sf-wave.delay i:nth-child(1) {
  --i: 1;
}
.sf-wave.delay i:nth-child(2) {
  --i: 2;
}
.sf-wave.delay i:nth-child(3) {
  --i: 3;
}
.sf-wave.delay i:nth-child(4) {
  --i: 4;
}
.sf-wave.delay i:nth-child(5) {
  --i: 5;
}

.sf-track {
  display: grid;
  grid-template-columns: minmax(88px, 1fr) 28px minmax(140px, 1.3fr) 28px minmax(88px, 1fr);
  align-items: center;
  gap: 0;
  padding: 8px 10px;
  border: 1px solid var(--sf-line);
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.92);
  min-width: 0;
}
.sf-node {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 10px 12px;
  border: 1px solid var(--sf-line);
  border-radius: 10px;
  background: #f8fbff;
  cursor: pointer;
  color: inherit;
  font: inherit;
  min-width: 0;
  text-align: left;
}
.sf-node:disabled {
  cursor: default;
  opacity: 0.55;
}
.sf-node:not(:disabled):hover {
  border-color: rgba(31, 111, 235, 0.4);
}
.sf-node em {
  font-style: normal;
  font-size: 11px;
  color: var(--sf-muted);
  letter-spacing: 0.06em;
}
.sf-node strong {
  font-size: 14px;
  color: var(--sf-ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
}
.sf-node span {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--sf-muted);
}
.sf-node .dim {
  color: #94a3b8;
}
.sf-node.is-prev {
  border-color: rgba(27, 143, 78, 0.25);
  background: #eefaf2;
}
.sf-node.is-next {
  border-color: rgba(31, 111, 235, 0.22);
  background: #eef4ff;
}
.sf-rail {
  height: 2px;
  background: linear-gradient(90deg, rgba(27, 143, 78, 0.35), rgba(31, 111, 235, 0.45));
  border-radius: 99px;
  position: relative;
}
.sf-rail::after {
  content: '';
  position: absolute;
  right: -2px;
  top: 50%;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--sf-accent);
  transform: translateY(-50%);
  box-shadow: 0 0 0 0 rgba(31, 111, 235, 0.35);
  animation: beat 1.8s ease-out infinite;
}

.sf-center {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  min-width: 0;
}
.sf-ring-wrap {
  position: relative;
  width: 118px;
  height: 118px;
  border: 0;
  padding: 0;
  background: transparent;
  cursor: pointer;
}
.sf-ring {
  width: 118px;
  height: 118px;
  transform: rotate(-90deg);
}
.sf-ring-bg {
  fill: none;
  stroke: rgba(15, 23, 42, 0.08);
  stroke-width: 8;
}
.sf-ring-fg {
  fill: none;
  stroke: var(--sf-accent);
  stroke-width: 8;
  stroke-linecap: round;
  transition: stroke-dashoffset 0.6s ease;
  filter: drop-shadow(0 0 4px rgba(31, 111, 235, 0.25));
  animation: ring-breathe 2.4s ease-in-out infinite;
}
.sf-ring-fg.alert {
  stroke: var(--sf-ng);
  filter: drop-shadow(0 0 4px rgba(198, 40, 40, 0.28));
}
.sf-ring-core {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}
.sf-ring-lab {
  font-size: 11px;
  letter-spacing: 0.14em;
  color: var(--sf-muted);
}
.sf-ring-pct {
  font-size: 26px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--sf-ink);
  line-height: 1.05;
}
.sf-ring-sub {
  font-size: 12px;
  color: var(--sf-muted);
  font-variant-numeric: tabular-nums;
}
.sf-center-name {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  color: var(--sf-warn);
  text-align: center;
  max-width: 160px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sf-alert-dot {
  position: absolute;
  top: 10px;
  right: 12px;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--sf-ng);
  box-shadow: 0 0 0 0 rgba(198, 40, 40, 0.45);
  animation: beat 1.4s ease-out infinite;
}
.sf-pulse.has-alert .sf-track {
  border-color: rgba(198, 40, 40, 0.22);
}

.sf-anomalies {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.sf-chip {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid transparent;
}
.sf-chip.warn {
  color: #8a5a08;
  background: #fff6e8;
  border-color: rgba(196, 125, 14, 0.28);
}
.sf-chip.danger {
  color: #a31919;
  background: #fdecec;
  border-color: rgba(198, 40, 40, 0.28);
}

@keyframes wave {
  0%,
  100% {
    transform: scaleY(0.55);
    opacity: 0.45;
  }
  50% {
    transform: scaleY(1);
    opacity: 0.9;
  }
}
@keyframes beat {
  0% {
    box-shadow: 0 0 0 0 rgba(31, 111, 235, 0.35);
  }
  70% {
    box-shadow: 0 0 0 8px rgba(31, 111, 235, 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(31, 111, 235, 0);
  }
}
@keyframes ring-breathe {
  0%,
  100% {
    opacity: 0.88;
  }
  50% {
    opacity: 1;
  }
}

@media (prefers-reduced-motion: reduce) {
  .sf-wave i,
  .sf-rail::after,
  .sf-alert-dot,
  .sf-ring-fg {
    animation: none !important;
  }
}

@media (max-width: 1100px) {
  .sf-pulse {
    grid-template-columns: 1fr;
  }
  .sf-track {
    grid-template-columns: 1fr 20px 1.2fr 20px 1fr;
  }
  .sf-side {
    flex-direction: row;
    flex-wrap: wrap;
    align-items: center;
  }
  .sf-side-title {
    width: 100%;
  }
  .sf-wave {
    display: none;
  }
}
</style>
