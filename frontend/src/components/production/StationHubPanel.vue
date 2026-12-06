<template>
  <div v-loading="loading" class="station-hub-panel" :class="{ embedded }">
    <!-- 全链路展开：整单工序过站流程（站 + 待下一站） -->
    <template v-if="embedded">
      <p class="hub-hint">
        本单过站：已过 / 当前待过 / 未到。点节点进对应工位扫这一站。
        <span v-if="chainMoNo" class="hub-mo">加工单 {{ chainMoNo }}</span>
      </p>
      <div v-if="flowCars.length" class="flow-strip">
        <!-- 箭头与下一节车厢绑成一组，换行时入库仍紧跟涂覆，不会孤零零掉第二行 -->
        <div
          v-for="(car, i) in flowCars"
          :key="car.key"
          class="flow-unit"
        >
          <div
            v-if="i > 0"
            class="flow-link"
            :class="[
              car.waitBefore ? `is-${car.waitBefore.state}` : '',
              { 'has-wait': !!car.waitBefore },
            ]"
          >
            <span
              v-if="car.waitBefore"
              class="flow-wait"
              :class="`is-${car.waitBefore.state}`"
              role="button"
              tabindex="0"
              title="查看：上一道已过、本道未开始"
              @click.stop="openWaitDetail(car.waitBefore, flowCars[i - 1])"
              @keydown.enter.prevent="openWaitDetail(car.waitBefore, flowCars[i - 1])"
            >
              {{ car.waitBefore.label }}
              <em v-if="car.waitBefore.state === 'current'">当前</em>
            </span>
            <span class="flow-rail" aria-hidden="true">
              <i class="flow-rail-line" />
              <i class="flow-rail-head" />
            </span>
          </div>
          <button
            type="button"
            class="flow-node"
            :class="[`kind-${car.kind}`, `is-${car.state}`]"
            :title="car.kind === 'station' ? `${car.code} ${stationNameOnly(car)}` : car.label"
            @click="goNode(car)"
          >
            <span v-if="car.kind === 'station'" class="flow-code">{{ car.code }}</span>
            <span v-else class="flow-code gate">{{ car.label }}</span>
            <span v-if="car.kind === 'station'" class="flow-label">{{ stationNameOnly(car) }}</span>
            <span v-if="showPassQty(car)" class="flow-qty"
              ><i>过板</i><b>{{ car.qty ?? 0 }}</b></span
            >
            <span v-if="car.state === 'current'" class="flow-tag">当前</span>
          </button>
        </div>
      </div>
      <el-empty
        v-else-if="!loading"
        description="暂无工序进度（未下达加工单或未绑定路线）"
        :image-size="48"
      />

      <el-dialog
        v-model="waitDlgOpen"
        :title="waitDlgTitle"
        width="720px"
        destroy-on-close
        append-to-body
      >
        <p class="wait-dlg-hint">
          上一道<strong>{{ waitDlgFrom }}</strong>已过、下一道<strong>{{ waitDlgTo }}</strong>还没开始的待过数据（本单）。
        </p>
        <el-table v-loading="waitDlgLoading" :data="waitDlgRows" border size="small" max-height="360" empty-text="本单暂无卡在这一段的待过">
          <el-table-column prop="mo_no" label="加工单" width="150" show-overflow-tooltip />
          <el-table-column prop="purchase_no" label="订单" width="120" show-overflow-tooltip />
          <el-table-column prop="model_code" label="料号" min-width="120" show-overflow-tooltip />
          <el-table-column prop="wait_qty" label="待过" width="70" align="center" />
          <el-table-column prop="barcode" label="板码" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.barcode || row.hint || '—' }}
            </template>
          </el-table-column>
        </el-table>
        <template #footer>
          <el-button @click="waitDlgOpen = false">关闭</el-button>
          <el-button type="primary" :disabled="!waitDlgStation" @click="goWaitScan">去该站扫码</el-button>
        </template>
      </el-dialog>
    </template>

    <!-- 非嵌入：工位入口卡片 -->
    <template v-else>
      <el-alert
        v-if="stuckHint"
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
        :title="stuckHint"
      >
        <template v-if="stuckPath" #default>
          <div style="margin-top: 6px">
            <el-button type="warning" size="small" @click="goStuck">去卡点工位</el-button>
          </div>
        </template>
      </el-alert>
      <div class="hub-section">主工艺</div>
      <div class="hub-grid">
        <button
          v-for="s in mainStations"
          :key="s.code"
          type="button"
          class="hub-card"
          :class="{ stuck: activeStuckStation === s.code }"
          @click="go(s)"
        >
          <span class="code">{{ s.code }}</span>
          <span class="name">{{ s.name }}</span>
          <span v-if="s.tag" class="tag">{{ s.tag }}</span>
          <span v-if="activeStuckStation === s.code" class="tag warn">当前卡点</span>
        </button>
      </div>
      <div class="hub-section">维修</div>
      <div class="hub-grid">
        <button
          v-for="s in repairStations"
          :key="s.code"
          type="button"
          class="hub-card repair"
          :class="{ stuck: activeStuckStation === s.code }"
          @click="go(s)"
        >
          <span class="code">{{ s.code }}</span>
          <span class="name">{{ s.name }}</span>
          <span v-if="activeStuckStation === s.code" class="tag warn">当前卡点</span>
        </button>
      </div>
      <div class="hub-links">
        <el-button size="small" @click="open('/warehouse/material', '领料')">领料</el-button>
        <el-button size="small" @click="open('/production/fg-receipt', '成品入库')">成品入库</el-button>
        <el-button size="small" @click="open('/orders', '订单进度')">订单进度</el-button>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useTabsStore } from '@/stores/tabs'
import { fetchFlowOrders } from '@/api/flow'
import { fetchFlowChain } from '@/api/sales'
import {
  fetchOrderChain,
  fetchProcessStations,
  fetchWaitingBoards,
  type ChainStep,
  type ProcessStationOption,
} from '@/api/processScan'

type WaitRow = {
  barcode: string
  purchase_no: string
  model_code: string
  mo_no?: string
  wait_qty?: number
  so_id?: number | null
  hint?: string
}

type FlowWait = {
  label: string
  state: 'done' | 'current' | 'wait' | string
  path?: string
  code?: string
}

type FlowNode = {
  key: string
  kind: 'station' | 'gate'
  code?: string
  label: string
  state: 'done' | 'current' | 'wait' | string
  qty?: number
  path?: string
  /** 箭头上方的「待××」，挂在本车厢之前的连线上 */
  waitBefore?: FlowWait
}

const props = defineProps<{
  soId?: number | null
  q?: string
  /** 料号：一单多机型展开时按料号取对应进度，避免同单共用最新 MO */
  modelCode?: string | null
  /** 同料多行：进扫码台必须带上，禁止串行 */
  lineKey?: string | null
  batchPurQty?: number | null
  stuckStation?: string | null
  stuckLabel?: string | null
  stuckPath?: string | null
  embedded?: boolean
}>()

const router = useRouter()
const tabs = useTabsStore()
const loading = ref(false)
const stuckHint = ref('')
const stuckPath = ref('')
const stuckStation = ref('')
const resolvedSoId = ref(0)
const soEnabledStations = ref<Set<string> | null>(null)
const chainSteps = ref<ChainStep[]>([])
const chainMoNo = ref('')
const waitDlgOpen = ref(false)
const waitDlgLoading = ref(false)
const waitDlgRows = ref<WaitRow[]>([])
const waitDlgStation = ref('')
const waitDlgFrom = ref('')
const waitDlgTo = ref('')
const waitDlgTitle = computed(() => {
  const to = waitDlgTo.value || waitDlgStation.value
  return to ? `站间待过 · ${to}` : '站间待过'
})

/** 兜底顺序（工艺表）；正常运行时以 /process-scan/stations（plant_station）为准 */
const FALLBACK_MAIN: Array<{ code: string; name: string; tag?: string }> = [
  { code: 'smt_load', name: 'SMT上板' },
  { code: 'spi', name: 'SPI检测' },
  { code: 'smt_bind', name: 'SMT绑料过站', tag: '绑料' },
  { code: 'smt', name: 'AOI检验' },
  { code: 'prep', name: '成型确认' },
  { code: 'dip_load', name: 'DIP上板' },
  { code: 'plugin', name: 'DIP插件' },
  { code: 'plugin_bind', name: 'DIP插件绑料', tag: '绑料' },
  { code: 'pre_oven', name: 'DIP-炉前AOI' },
  { code: 'post_oven', name: 'DIP-炉后AOI' },
  { code: 'ict', name: 'ICT测试' },
  { code: 'post_solder', name: '后焊' },
  { code: 'post_solder_bind', name: '后焊绑料', tag: '绑料' },
  { code: 'burn', name: '软件烧录' },
  // ate：人工过站只从订单进度 ATE 旁「扫」进入，工位台不提供
  { code: 'coating_load', name: '涂覆上板' },
  { code: 'coating_pre', name: '涂覆前点胶' },
  { code: 'coating_post', name: '涂覆后点胶' },
  { code: 'coating', name: '涂覆QC检验' },
  { code: 'qa', name: 'QA' },
  { code: 'packing', name: '包装' },
  { code: 'pallet_pack', name: '栈板包装' },
  { code: 'assy', name: '组装绑' },
  { code: 'assy_fct', name: '组装ATE测试' },
  { code: 'assy_aging', name: '组装老化' },
  { code: 'assy_pack', name: '整机包装' },
  { code: 'assy_pallet', name: '组装栈板包装' },
]

const catalogStations = ref<Array<{ code: string; name: string; tag?: string }>>([...FALLBACK_MAIN])

const ALL_MAIN = computed(() => catalogStations.value)

const mainStations = computed(() => {
  const all = ALL_MAIN.value
  const on = soEnabledStations.value
  if (!on || on.size === 0) return all
  const filtered = all.filter(
    (s) => on.has(s.code) || on.has(s.code.toUpperCase()) || on.has(s.code.toLowerCase()),
  )
  return filtered.length ? filtered : all
})

const repairStations = [
  { code: 'repair', name: '返工维修' },
  { code: 'repair_qa', name: '维修QA' },
]

async function loadStationCatalog() {
  try {
    const items = await fetchProcessStations()
    if (!items.length) return
    const byId = new Map(items.map((x: ProcessStationOption) => [x.id, x.label]))
    const ordered = FALLBACK_MAIN.map((s) => ({
      ...s,
      name: byId.get(s.code) || s.name,
    }))
    // API 有而兜底没有的站（未来新增）追加到包装前
    const known = new Set(ordered.map((s) => s.code))
    const extras = items
      .filter((x) => !known.has(x.id) && !['repair', 'repair_qa'].includes(x.id))
      .map((x) => ({ code: x.id, name: x.label }))
    const packIdx = ordered.findIndex((s) => s.code === 'packing')
    if (extras.length && packIdx >= 0) ordered.splice(packIdx, 0, ...extras)
    else if (extras.length) ordered.push(...extras)
    catalogStations.value = ordered.filter((s) => s.code !== 'ate')
  } catch {
    /* 保持兜底 */
  }
}

const ctxSoId = computed(() => {
  const n = Number(props.soId || resolvedSoId.value || 0)
  return n > 0 ? n : 0
})
const ctxQ = computed(() => String(props.q || '').trim())

const activeStuckStation = computed(() => {
  const fromLoad = String(stuckStation.value || '').toUpperCase()
  if (fromLoad) return fromLoad
  return String(props.stuckStation || '').toUpperCase()
})

function stationShortName(step: ChainStep): string {
  const code = String(step.station || '').toUpperCase()
  let name = String(step.label || '').trim()
  name = name.replace(/^W\d+\s*/i, '').trim()
  if (!name || name.toUpperCase() === code) {
    const hit = ALL_MAIN.value.find((s) => s.code === code) || repairStations.find((s) => s.code === code)
    name = hit?.name || code || step.label
  }
  return name
}

/** 工位方块内已有 code，标题只留站名 */
function stationNameOnly(node: FlowNode): string {
  const code = String(node.code || '').toUpperCase()
  let name = String(node.label || '').trim()
  if (code) name = name.replace(new RegExp(`^${code}\\s*`, 'i'), '').trim()
  return name || node.label
}

/** 工位与入库显示过板数；领料不显示 */
function showPassQty(car: FlowNode): boolean {
  if (car.kind === 'station') return true
  return car.label === '入库'
}

/** 火车厢只含工位/领料/入库；「待××」挂在箭头上方 */
const flowCars = computed((): FlowNode[] => {
  const steps = chainSteps.value
  if (!steps.length) return []
  const cars: FlowNode[] = []
  for (let i = 0; i < steps.length; i++) {
    const step = steps[i]
    const code = String(step.station || '').toUpperCase()
    const isGate = !code || step.label === '领料' || step.label === '入库'

    if (isGate) {
      cars.push({
        key: `gate-${i}-${step.label}`,
        kind: 'gate',
        label: step.label,
        state: step.state,
        qty: step.qty,
        path: step.path,
      })
      continue
    }

    const hasPrev = cars.length > 0
    let waitBefore: FlowWait | undefined
    if (hasPrev) {
      const waitState =
        step.state === 'current' ? 'current' : step.state === 'done' ? 'done' : 'wait'
      waitBefore = {
        label: `待${stationShortName(step)}`,
        state: waitState,
        path: step.path,
        code,
      }
    }

    let stationState: string
    if (step.state === 'done') stationState = 'done'
    else if (step.state === 'current' && !waitBefore) stationState = 'current'
    else stationState = 'wait'

    cars.push({
      key: `st-${i}-${code}`,
      kind: 'station',
      code,
      label: `${code} ${stationShortName(step)}`,
      state: stationState,
      qty: step.qty,
      path: step.path,
      waitBefore,
    })
  }
  return cars
})

function withCtx(path: string) {
  const [base, qs = ''] = path.split('?')
  const params = new URLSearchParams(qs)
  if (ctxSoId.value && !params.has('so_id')) params.set('so_id', String(ctxSoId.value))
  if (ctxQ.value && !params.has('q')) {
    params.set('q', ctxQ.value)
    if (!params.has('purchase_no')) params.set('purchase_no', ctxQ.value)
  }
  const model = String(props.modelCode || '').trim()
  if (model && !params.has('model')) params.set('model', model)
  const lk = String(props.lineKey || '').trim()
  if (lk && !params.has('line_key')) params.set('line_key', lk)
  const qtyN = Number(props.batchPurQty || 0)
  if (qtyN > 0) {
    if (!params.has('qty')) params.set('qty', String(qtyN))
    if (!params.has('batch_pur_qty')) params.set('batch_pur_qty', String(qtyN))
  }
  const s = params.toString()
  return s ? `${base}?${s}` : base
}

function go(s: { code: string; name: string }) {
  const code = String(s.code || '').trim().toLowerCase()
  // 成型：订单行人工确认，不进扫码台
  if (code === 'prep' || code === 'w01') {
    open('/orders', '订单进度')
    return
  }
  // ATE 人工过站只从订单进度旁「扫」进
  if (code === 'ate' || code === 'w16') {
    open('/orders', '订单进度')
    return
  }
  const path = withCtx(`/production/stations?station=${encodeURIComponent(s.code)}`)
  tabs.openTab(path, s.name)
  router.push(path)
}

function open(path: string, title: string) {
  const full = withCtx(path)
  tabs.openTab(full, title)
  router.push(full)
}

/** 工位：固定进工序扫码页（本单 q + so_id + station），扫完回写本单该站过板数 */
function goStation(code: string, title: string, fallbackPath?: string) {
  const raw = String(code || '').trim()
  const st = raw.toUpperCase()
  const low = raw.toLowerCase()
  if (low === 'prep' || st === 'W01') {
    open('/orders', '订单进度')
    return
  }
  if (st && /^W\d+/i.test(st)) {
    go({ code: st, name: title || st })
    return
  }
  if (low && /^[a-z_]+$/.test(low)) {
    go({ code: low, name: title || low })
    return
  }
  const path = (fallbackPath || '').trim()
  if (path) {
    // 成型 / ATE 深链改去订单进度（ATE 仅进度旁「扫」）
    if (
      /[?&]station=prep\b/i.test(path) ||
      /[?&]station=W01\b/i.test(path) ||
      /[?&]station=ate\b/i.test(path) ||
      /[?&]station=W16\b/i.test(path)
    ) {
      open('/orders', '订单进度')
      return
    }
    open(path, title)
    return
  }
}

function goNode(node: FlowNode) {
  if (node.kind === 'station' && node.code) {
    goStation(node.code, node.label, node.path)
    return
  }
  // 领料 / 入库：走后端给的卡点页（领料单或成品入库）
  const path = (node.path || '').trim()
  if (path) {
    open(path, node.label)
    return
  }
  if (node.label === '领料') open('/production/orders', '领料')
  else if (node.label === '入库') open('/production/fg-receipt', '成品入库')
}

/** 点「待××」：弹出上一道已过、本道未开始的本单待过明细 */
async function openWaitDetail(w: FlowWait, prev?: FlowNode) {
  const st = String(w.code || '').trim().toUpperCase()
  if (!st) return
  waitDlgStation.value = st
  waitDlgFrom.value =
    prev?.kind === 'station'
      ? `${prev.code || ''} ${stationNameOnly(prev)}`.trim()
      : prev?.label || '上一道'
  waitDlgTo.value = w.label.replace(/^待/, '') || st
  waitDlgOpen.value = true
  waitDlgRows.value = []
  waitDlgLoading.value = true
  try {
    const res = await fetchWaitingBoards(st)
    const items = res.items || []
    const pn = ctxQ.value.toLowerCase()
    const mo = chainMoNo.value.toLowerCase()
    const sid = ctxSoId.value
    waitDlgRows.value = items.filter((r) => {
      if (sid && r.so_id && Number(r.so_id) === sid) return true
      if (mo && String(r.mo_no || '').toLowerCase() === mo) return true
      if (!pn) return true
      const hit = [r.purchase_no, r.mo_no, r.model_code]
        .map((x) => String(x || '').toLowerCase())
        .some((x) => x && (x.includes(pn) || pn.includes(x)))
      return hit
    })
  } catch {
    waitDlgRows.value = []
  } finally {
    waitDlgLoading.value = false
  }
}

function goWaitScan() {
  const st = waitDlgStation.value
  if (!st) return
  waitDlgOpen.value = false
  goStation(st, waitDlgTo.value || st)
}

function goStuck() {
  const path = stuckPath.value || String(props.stuckPath || '')
  if (!path) return
  const title = activeStuckStation.value
    ? mainStations.value.concat(repairStations).find((s) => s.code === activeStuckStation.value)?.name ||
      '卡点工位'
    : '卡点工位'
  tabs.openTab(path, title)
  router.push(path)
}

async function resolveSoId(): Promise<number> {
  const direct = Number(props.soId || 0)
  if (direct > 0) return direct
  if (resolvedSoId.value > 0) return resolvedSoId.value
  const pn = ctxQ.value
  if (!pn) return 0
  try {
    const res = await fetchFlowOrders({ q: pn, page_size: 20 })
    const items = res.items || []
    const hit =
      items.find((x) => x.so_no === pn) ||
      items.find((x) => pn.includes(x.so_no) || x.so_no.includes(pn))
    const id = hit?.id || 0
    if (id > 0) resolvedSoId.value = id
    return id
  } catch {
    return 0
  }
}

async function loadChainFlow() {
  chainSteps.value = []
  chainMoNo.value = ''
  const key = ctxQ.value
  if (!key) return
  try {
    const res = await fetchOrderChain(key, props.modelCode || undefined)
    chainSteps.value = res.steps || []
    chainMoNo.value = res.mo_no || ''
  } catch {
    chainSteps.value = []
  }
}

function addStationCode(on: Set<string>, raw: string) {
  const key = String(raw || '').trim()
  if (!key) return
  // 本厂工序码 + 历史 W 键
  if (/^W\d+$/i.test(key)) on.add(key.toUpperCase())
  else on.add(key.toLowerCase())
}

function addFromStepMap(on: Set<string>, steps: Record<string, unknown> | null | undefined) {
  if (!steps || typeof steps !== 'object') return
  for (const [k, v] of Object.entries(steps)) {
    if (v) addStationCode(on, k)
  }
}

/**
 * 工位台展示只认「本料号」工序，禁止整单 steps / 多料号并集。
 * - 有 modelCode：只用该行 process_steps
 * - 无 modelCode：不按整单 JSON 过滤（返回 null → 展示全部工位入口），避免脏整单把涂覆等站滤掉
 * 扫码卡控仍走加工单/料号路线，这里只影响入口显隐。
 */
function collectMaterialEnabledStations(
  eng: {
    lines?: Array<{ material_code?: string; process_steps?: Record<string, unknown> }>
  } | null
  | undefined,
  modelCode?: string,
): Set<string> | null {
  const want = String(modelCode || '').trim().toUpperCase()
  if (!want) return null
  const lines = Array.isArray(eng?.lines) ? eng.lines : []
  const ln = lines.find((x) => String(x?.material_code || '').trim().toUpperCase() === want)
  if (!ln) return null
  const on = new Set<string>()
  addFromStepMap(on, ln.process_steps)
  return on.size ? on : null
}

async function loadStuck() {
  stuckHint.value = ''
  stuckPath.value = ''
  stuckStation.value = String(props.stuckStation || '').toUpperCase()
  soEnabledStations.value = null
  loading.value = true
  try {
    if (props.embedded) {
      await loadChainFlow()
      return
    }
    const sid = await resolveSoId()
    if (!sid) return
    const chain = await fetchFlowChain(sid)
    const eng = chain.eng_process
    // 只按本料号过滤；无料号上下文时不套用整单 steps（曾导致勾了涂覆仍「无站点」）
    const on = collectMaterialEnabledStations(eng, props.modelCode)
    if (on && on.size) soEnabledStations.value = on

    const act = (chain.next_actions || []).find((a) => {
      const code = String(a?.code || '')
      const lab = String(a?.label || '')
      if (code === 'hint_mo_pick') return false
      if (/催领料|确认领料发料|生产入库/.test(lab)) return false
      return true
    })
    if (!act) return
    const nav = (act.navigate || '').trim()
    const code = act.code || ''
    const lab = act.label || props.stuckLabel || '本单有待办'
    if (/催领料|确认领料发料|生产入库/.test(lab)) return
    stuckHint.value = lab
    stuckPath.value = withCtx(nav || '/orders')
    if (code === 'hint_station' || nav.includes('/production/stations')) {
      const m = nav.match(/[?&]station=([^&]+)/i)
      stuckStation.value = m ? decodeURIComponent(m[1]).toUpperCase() : stuckStation.value
    }
  } catch {
    /* 无流程链时忽略 */
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void loadStationCatalog()
  void loadStuck()
})
watch(
  () => [props.soId, props.q, props.modelCode, props.stuckStation, props.stuckPath, props.embedded],
  () => {
    resolvedSoId.value = 0
    void loadStuck()
  },
)
</script>

<style scoped>
.station-hub-panel.embedded {
  padding: 8px 12px 14px 28px;
}
.hub-hint {
  margin: 0 0 4px;
  font-size: 13px;
  color: var(--erp-text-muted);
}
.hub-mo {
  margin-left: 8px;
  color: var(--erp-text);
  font-weight: 600;
}
.wait-dlg-hint {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--erp-text-muted);
  line-height: 1.5;
}
.wait-dlg-hint strong {
  color: var(--erp-text);
  font-weight: 600;
}
.flow-strip {
  --car-w: 112px;
  --car-h: 92px;
  --link-w: 92px;
  display: flex;
  flex-direction: row;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px 0;
  width: 100%;
  padding: 84px 0 8px;
}
.flow-unit {
  display: inline-flex;
  flex-direction: row;
  align-items: center;
  flex: 0 0 auto;
}
.flow-link {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  position: relative;
  width: var(--link-w);
  padding: 0 6px;
  flex: 0 0 auto;
  align-self: center;
}
.flow-wait {
  position: absolute;
  bottom: calc(100% + 4px);
  left: 50%;
  transform: translateX(-50%);
  box-sizing: border-box;
  width: 72px;
  height: 72px;
  min-width: 72px;
  min-height: 72px;
  white-space: normal;
  word-break: break-all;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  font-size: 11px;
  line-height: 1.25;
  color: #64748b;
  cursor: pointer;
  padding: 4px 5px;
  border: 1px dashed #cbd5e1;
  border-radius: 4px;
  background: #fff;
  z-index: 2;
}
.flow-wait:hover {
  color: var(--erp-primary, #1a6fb5);
  border-color: var(--erp-primary, #1a6fb5);
  background: #f0f7fc;
}
.flow-wait.is-done {
  color: #389e0d;
  border-color: #95de64;
  background: #f6ffed;
}
.flow-wait.is-current {
  color: #ad6800;
  font-weight: 700;
  border-color: #d48806;
  border-style: solid;
  background: #fffbe6;
}
.flow-wait.is-current em {
  display: block;
  font-style: normal;
  margin-top: 2px;
  font-size: 10px;
}
.flow-wait.is-wait {
  color: #94a3b8;
}
.flow-rail {
  display: flex;
  align-items: center;
  width: 100%;
  height: 12px;
  user-select: none;
}
.flow-rail-line {
  display: block;
  flex: 1 1 auto;
  height: 0;
  border-top: 2px solid #334155;
}
.flow-rail-head {
  display: block;
  flex: 0 0 auto;
  width: 0;
  height: 0;
  border-style: solid;
  border-width: 5px 0 5px 7px;
  border-color: transparent transparent transparent #334155;
  margin-left: -1px;
}
.flow-link.is-current .flow-rail-line {
  border-top-color: #d48806;
}
.flow-link.is-current .flow-rail-head {
  border-color: transparent transparent transparent #d48806;
}
.flow-link.is-done .flow-rail-line {
  border-top-color: #52c41a;
}
.flow-link.is-done .flow-rail-head {
  border-color: transparent transparent transparent #52c41a;
}
.flow-node {
  box-sizing: border-box;
  width: var(--car-w);
  height: var(--car-h);
  border: 1.5px solid #334155;
  background: #fff;
  border-radius: 4px;
  padding: 8px 8px 6px;
  text-align: center;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  gap: 2px;
  color: #1e293b;
  line-height: 1.25;
  flex: 0 0 auto;
  transition: border-color 0.12s, box-shadow 0.12s;
}
.flow-node:hover {
  border-color: var(--erp-primary, #1a6fb5);
  box-shadow: 0 1px 4px rgba(26, 111, 181, 0.18);
}
.flow-node.kind-gate {
  justify-content: center;
  background: #f8fafc;
}
.flow-node.is-done {
  border-color: #52c41a;
  background: #f6ffed;
  color: #237804;
}
.flow-node.is-current {
  border-color: #d48806;
  border-width: 2px;
  background: #fffbe6;
  color: #ad6800;
  box-shadow: 0 0 0 2px rgba(212, 136, 6, 0.2);
}
.flow-node.is-wait {
  border-color: #94a3b8;
  color: #64748b;
  background: #fff;
}
.flow-code {
  flex: 0 0 auto;
  font-weight: 700;
  font-size: 15px;
  letter-spacing: 0.04em;
  line-height: 1.2;
}
.flow-code.gate {
  font-size: 15px;
  letter-spacing: 0;
}
.flow-label {
  flex: 1 1 auto;
  width: 100%;
  font-size: 12px;
  font-weight: 500;
  overflow: hidden;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  word-break: break-all;
  max-height: 2.5em;
}
.flow-qty {
  flex: 0 0 auto;
  margin-top: auto;
  font-size: 12px;
  color: #64748b;
  font-variant-numeric: tabular-nums;
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
}
.flow-qty i {
  font-style: normal;
  font-weight: 500;
  font-size: 11px;
  opacity: 0.85;
}
.flow-qty b {
  font-weight: 700;
  font-size: 14px;
  color: inherit;
}
.flow-node.is-done .flow-qty {
  color: #389e0d;
}
.flow-node.is-current .flow-qty {
  color: #d48806;
}
.flow-tag {
  position: absolute;
  /* reserved: 当前 already shown via node style; keep class for layout */
  display: none;
}
.flow-node.is-current {
  position: relative;
}
.flow-node.is-current .flow-tag {
  display: block;
  position: absolute;
  top: -9px;
  right: -6px;
  font-size: 10px;
  font-weight: 700;
  color: #fff;
  background: #d48806;
  padding: 1px 5px;
  border-radius: 2px;
  line-height: 1.4;
}
.hub-section {
  font-size: 13px;
  color: var(--erp-text-muted);
  margin: 8px 0 10px;
}
.hub-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 10px;
  margin-bottom: 16px;
}
.hub-card {
  border: 1px solid var(--erp-border);
  background: #fff;
  border-radius: 2px;
  padding: 14px 12px;
  text-align: left;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.hub-card:hover {
  border-color: var(--erp-primary, #1a6fb5);
}
.hub-card.stuck {
  border-color: #d48806;
  background: #fffbe6;
}
.hub-card.repair {
  background: #fafafa;
}
.hub-card .code {
  font-weight: 600;
  font-size: 14px;
}
.hub-card .name {
  font-size: 13px;
  color: var(--erp-text);
}
.hub-card .tag {
  font-size: 11px;
  color: var(--erp-text-muted);
}
.hub-card .tag.warn {
  color: #d48806;
  font-weight: 600;
}
.hub-links {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 4px;
}
</style>
