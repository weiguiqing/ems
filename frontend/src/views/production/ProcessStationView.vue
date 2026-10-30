<template>
  <div class="erp-content" :class="{ 'scan-page': flowMode }">
    <div class="erp-page-card" :class="{ 'scan-shell': flowMode }">
      <div v-if="!flowMode" class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ pageTitle }}</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            {{ flowHint }}
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input v-model="q" clearable placeholder="订单号 / 加工单 / 料号 / 批次" style="width: 240px" @keyup.enter="load" />
          <el-select v-model="station" clearable filterable placeholder="工序" style="width: 200px">
            <el-option
              v-for="s in options"
              :key="s.code"
              :label="s.label || `${s.code} · ${s.name}`"
              :value="s.code"
            />
          </el-select>
          <el-button :loading="loading" @click="load">查询</el-button>
          <el-button @click="onExport">导出</el-button>
          <el-button @click="onTrace">追溯</el-button>
          <el-button type="primary" @click="openCreate">录入</el-button>
        </div>
      </div>
      <div class="erp-page-body" :class="{ 'scan-body': flowMode }">
        <template v-if="flowMode && isW40RepairDesk">
          <RepairDeskPanel
            :purchase-no="scanPo || focusQ"
            :so-id="routeSoId || undefined"
            :initial-barcode="routeRepairBarcode"
            :segment="routeRepairSegment"
          />
        </template>
        <template v-else-if="flowMode">
          <div class="scan-desk">
            <header class="scan-hero">
              <div class="scan-hero-main">
                <p class="scan-kicker">工序过站</p>
                <h1 class="scan-title">{{ pageTitle }}</h1>
                <p class="scan-sub">{{ flowHint }}</p>
              </div>
              <div class="scan-hero-side">
                <div class="scan-stat">
                  <strong>{{ waitingShown.length }}</strong>
                  <span>待做</span>
                </div>
                <div class="scan-stat">
                  <strong>{{ recentShown.length }}</strong>
                  <span>已扫</span>
                </div>
                <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
              </div>
            </header>

            <section class="scan-console" :class="{ 'is-fail': scanResult === 'fail' && !isRepair }">
              <div class="scan-console-meta">
                <label class="scan-field">
                  <span>订单</span>
                  <el-input
                    v-model="scanPo"
                    clearable
                    size="large"
                    placeholder="可空，按板码认单"
                  />
                </label>
                <div v-if="isPluginStation" class="scan-field scan-result-field">
                  <span>模式</span>
                  <div class="scan-result-toggle" role="group" aria-label="插件扫码模式">
                    <button
                      type="button"
                      class="scan-result-btn is-pass"
                      :class="{ active: pluginMode === 'normal' }"
                      @click="setPluginMode('normal')"
                    >
                      正常
                    </button>
                    <button
                      type="button"
                      class="scan-result-btn is-fail"
                      :class="{ active: pluginMode === 'bind' }"
                      @click="setPluginMode('bind')"
                    >
                      绑定
                    </button>
                  </div>
                </div>
                <label v-if="needBind" class="scan-field">
                  <span>物料批次</span>
                  <el-input v-model="materialLot" clearable size="large" placeholder="先扫批次" />
                </label>
                <div v-if="!isRepair" class="scan-field scan-result-field">
                  <span>结果</span>
                  <div class="scan-result-toggle" role="group" aria-label="过站结果">
                    <button
                      type="button"
                      class="scan-result-btn is-pass"
                      :class="{ active: scanResult === 'pass' }"
                      @click="scanResult = 'pass'"
                    >
                      合格
                    </button>
                    <button
                      type="button"
                      class="scan-result-btn is-fail"
                      :class="{ active: scanResult === 'fail' }"
                      @click="scanResult = 'fail'"
                    >
                      不良→维修
                    </button>
                  </div>
                </div>
              </div>
              <label class="scan-field scan-code-field">
                <span>板码</span>
                <el-input
                  ref="barcodeInputRef"
                  v-model="barcode"
                  size="large"
                  class="scan-code-input"
                  :disabled="pluginBindPending"
                  :placeholder="pluginBindPlaceholder"
                  @keyup.enter="onScan"
                />
              </label>
              <div v-if="pluginBindActive" class="plugin-bind-panel">
                <div class="plugin-bind-head">
                  <strong v-if="pendingBarcode">板码 {{ pendingBarcode }}</strong>
                  <strong v-else>绑定物料</strong>
                  <span class="muted">一物料一手输关键字 · 扫码须包含对应关键字 · 序列号全局唯一</span>
                  <el-button v-if="pendingBarcode" link type="danger" @click="cancelPluginBind">
                    取消板码
                  </el-button>
                </div>
                <div class="plugin-bind-count">
                  <span>物料数</span>
                  <el-input-number
                    v-model="pluginBindCount"
                    :min="1"
                    :max="100"
                    size="small"
                    @change="syncPluginSlots"
                  />
                  <el-button size="small" @click="addPluginSlot">+ 物料</el-button>
                </div>
                <div
                  v-for="(slot, idx) in pluginSlots"
                  :key="idx"
                  class="plugin-bind-slot is-pair"
                >
                  <span>物料 {{ idx + 1 }}</span>
                  <el-input
                    v-model="slot.rule"
                    size="large"
                    clearable
                    placeholder="手输本物料关键字"
                    @keyup.enter="focusPluginLot(idx)"
                  />
                  <el-input
                    :ref="(el) => setPluginLotRef(el, idx)"
                    v-model="slot.lot"
                    size="large"
                    clearable
                    :disabled="!pendingBarcode"
                    :placeholder="
                      pendingBarcode
                        ? slot.rule.trim()
                          ? `扫序列号（须含 ${slot.rule.trim()}）`
                          : '先手输关键字再扫'
                        : '先扫板码'
                    "
                    @keyup.enter="onPluginLotEnter(idx)"
                  />
                </div>
                <div class="plugin-bind-actions">
                  <el-button
                    type="primary"
                    :loading="scanning"
                    :disabled="!pendingBarcode"
                    @click="submitPluginBind"
                  >
                    绑定并过站
                  </el-button>
                </div>
              </div>
              <p class="scan-console-tip">
                {{
                  pluginBindPending
                    ? '先手输各物料关键字，再扫对应序列号'
                    : pluginBindActive
                      ? '先设物料数并手输各关键字，再扫板码'
                      : '焦点保持在板码框 · 连续扫不用点鼠标'
                }}
              </p>
            </section>

            <div
              v-if="matBanner && !matBanner.pickOk"
              class="scan-banner is-warn"
            >
              <span>本单尚未领料（{{ matBanner.issued }}/{{ matBanner.qty }} 套），过站可能被卡</span>
              <el-button type="warning" plain @click="router.push(matBanner.pickPath)">去领料</el-button>
            </div>
            <div v-if="lastNextHint" class="scan-banner is-info">
              <span>{{ lastNextHint }}</span>
              <el-button v-if="lastNextPath" type="primary" link @click="router.push(lastNextPath)">
                {{ lastNextReadyFg ? '去成品入库' : '去下一站' }}
              </el-button>
            </div>

            <div class="scan-panels">
              <section class="scan-panel">
                <div class="scan-panel-head">
                  <h3>待做</h3>
                  <span v-if="focusQ" class="muted">{{ focusQ }}</span>
                  <span v-else class="muted">点一行带入订单/板码</span>
                </div>
                <el-table
                  :data="waitingShown"
                  border
                  size="small"
                  max-height="320"
                  highlight-current-row
                  class="scan-table"
                  :empty-text="focusQ ? '这一单不在待做里，可直接扫板码' : '暂无待做（缺料 / 上站未过 / 未勾本工序）'"
                  @row-click="pickWaiting"
                >
                  <el-table-column prop="mo_no" label="加工单" width="140" />
                  <el-table-column prop="purchase_no" label="订单" min-width="140" show-overflow-tooltip />
                  <el-table-column prop="model_code" label="料号" width="130" show-overflow-tooltip />
                  <el-table-column prop="wait_qty" label="待过" width="64" align="right" />
                  <el-table-column prop="barcode" label="板码" min-width="160" show-overflow-tooltip>
                    <template #default="{ row }">
                      {{ row.barcode || (row.wait_qty ? row.hint || '扫实物板码' : '') }}
                    </template>
                  </el-table-column>
                </el-table>
              </section>
              <section class="scan-panel">
                <div class="scan-panel-head">
                  <h3>已扫</h3>
                  <span class="muted">
                    {{
                      focusModel
                        ? `料号 ${focusModel}${focusMoNo ? ' · ' + focusMoNo : ''}`
                        : '点左侧待做行可按料号过滤；未选则显示本单全部'
                    }}
                  </span>
                </div>
                <el-table
                  :data="recentShown"
                  border
                  size="small"
                  max-height="320"
                  class="scan-table"
                  empty-text="还没有扫码"
                  :row-class-name="recentRowClass"
                  @row-click="onRecentRowClick"
                >
                  <el-table-column type="index" label="序号" width="56" align="center" />
                  <el-table-column prop="scanned_at" label="时间" width="160" />
                  <el-table-column label="结果" width="110">
                    <template #default="{ row }">
                      <span :class="row.result === 'fail' ? 'scan-tag is-fail' : 'scan-tag is-pass'">
                        {{ row.result_label || (row.result === 'fail' ? '不良→维修' : '合格') }}
                      </span>
                      <span v-if="row.result === 'fail' && row.repair_status !== 'closed'" class="scan-go-repair">
                        点进维修
                      </span>
                    </template>
                  </el-table-column>
                  <el-table-column prop="purchase_no" label="订单" min-width="130" show-overflow-tooltip />
                  <el-table-column prop="model_code" label="料号" width="120" show-overflow-tooltip />
                  <el-table-column prop="barcode" label="板码" min-width="150" show-overflow-tooltip />
                  <el-table-column prop="operator" label="操作人" width="88" />
                </el-table>
              </section>
            </div>
          </div>
        </template>
        <template v-else>
        <el-table v-if="traceItems.length" :data="traceItems" border size="small" style="margin-bottom: 12px">
          <el-table-column prop="mo_no" label="加工单" width="160" />
          <el-table-column prop="so_no" label="订单" width="120" />
          <el-table-column prop="material_code" label="料号" width="140" />
          <el-table-column prop="qty" label="加工数" width="80" />
          <el-table-column prop="issued_sets" label="已领套数" width="90" />
          <el-table-column label="各工序最近结果" min-width="280">
            <template #default="{ row }">
              <span v-for="st in row.latest" :key="st.station">
                <template v-if="st.result">{{ st.station_name }}{{ st.result === 'pass' ? '合格' : '不合格' }}；</template>
              </span>
            </template>
          </el-table-column>
        </el-table>
        <el-table
          v-loading="loading"
          :data="board"
          border
          stripe
          size="small"
          max-height="calc(100vh - 280px)"
          :empty-text="station ? '这一道暂时没有待做的单' : '没有在制加工单'"
        >
          <el-table-column prop="mo_no" label="加工单" width="160" />
          <el-table-column prop="so_no" label="订单" width="140" />
          <el-table-column prop="material_code" label="料号" width="140" />
          <el-table-column prop="material_name" label="品名" min-width="140" show-overflow-tooltip />
          <el-table-column prop="qty" label="加工数" width="80" />
          <el-table-column prop="issued_sets" label="已领" width="70" />
          <el-table-column prop="fg_qty" label="已入" width="70" />
          <el-table-column prop="status_name" label="状态" width="80" />
          <el-table-column label="卡在" width="110">
            <template #default="{ row }">{{ row.stuck || '—' }}</template>
          </el-table-column>
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.next_station || row.stuck === '领料'"
                link
                type="primary"
                @click="openCreate(row)"
              >{{ row.action }}</el-button>
              <span v-else style="color: var(--erp-text-muted)">{{ row.action }}</span>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="rows.length" style="margin-top: 16px; color: var(--erp-text-muted); font-size: 13px">已录入明细</div>
        <el-table v-if="rows.length" :data="rows" border size="small" style="margin-top: 8px" max-height="280">
          <el-table-column prop="created_at" label="时间" width="170" />
          <el-table-column prop="so_no" label="订单" width="120" />
          <el-table-column prop="mo_no" label="加工单" width="160" />
          <el-table-column prop="material_code" label="料号" width="140" />
          <el-table-column prop="station_name" label="工序" width="90" />
          <el-table-column prop="result_name" label="结果" width="80" />
          <el-table-column prop="qty" label="数量" width="70" />
          <el-table-column prop="fail_qty" label="不合格" width="80" />
          <el-table-column prop="lot_no" label="批次" width="120" />
          <el-table-column prop="fixture_no" label="夹具/针床" width="120" />
          <el-table-column prop="operator" label="操作人" width="90" />
          <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
        </el-table>
        </template>
      </div>
    </div>

    <el-dialog v-model="open" title="录入工序" width="480px">
      <el-form label-width="90px">
        <el-form-item label="加工单号"><el-input v-model="form.mo_no" /></el-form-item>
        <el-form-item label="工序">
          <el-select v-model="form.station" filterable style="width: 100%">
            <el-option
              v-for="s in options"
              :key="s.code"
              :label="s.label || `${s.code} · ${s.name}`"
              :value="s.code"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="结果">
          <el-radio-group v-model="form.result">
            <el-radio label="pass">合格</el-radio>
            <el-radio label="fail">不合格</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="数量"><el-input-number v-model="form.qty" :min="0.0001" /></el-form-item>
        <el-form-item v-if="form.result === 'fail'" label="不合格数">
          <el-input-number v-model="form.fail_qty" :min="0" />
        </el-form-item>
        <el-form-item label="批次"><el-input v-model="form.lot_no" /></el-form-item>
        <el-form-item label="夹具/针床"><el-input v-model="form.fixture_no" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createStation,
  fetchMoFusion,
  fetchMos,
  fetchStationBoard,
  fetchStationOptions,
  fetchStations,
  traceStations,
  type StationBoardRow,
  type StationRecord,
} from '@/api/production'
import { downloadExcel } from '@/utils/exportExcel'
import {
  fetchRecentScans,
  fetchWaitingBoards,
  submitProcessScan,
  type ProcessScanResult,
  type ProcessStation,
} from '@/api/processScan'
import { preloadScanVoice, speakScanMessage } from '@/utils/scanVoice'
import FlowBacklink from '@/components/FlowBacklink.vue'
import RepairDeskPanel from '@/components/production/RepairDeskPanel.vue'

const q = ref('')
const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
/** 刚扫成功后的非阻断下一步提示（批量扫不弹窗抢焦点） */
const lastNextHint = ref('')
const lastNextPath = ref('')
const lastNextReadyFg = ref(false)
const station = ref('')
const loading = ref(false)
const saving = ref(false)
const open = ref(false)
const options = ref<Array<{ code: string; name: string; label?: string; type?: string }>>([])
const board = ref<StationBoardRow[]>([])
const rows = ref<StationRecord[]>([])
const traceItems = ref<Array<{
  mo_no: string
  so_no: string
  material_code: string
  qty: number
  issued_sets: number
  latest: Array<{ station: string; station_name: string; result: string }>
}>>([])
const form = reactive({
  mo_no: '',
  station: 'W01',
  result: 'pass',
  qty: 1,
  fail_qty: 0,
  lot_no: '',
  fixture_no: '',
  remark: '',
})

const FLOW_NAMES: Record<string, string> = {
  // MRS W 站（现场主入口）
  W01: 'SMT上板',
  W04: 'SMT绑料',
  W07: 'AOI检验',
  W10: 'DIP插件扫码',
  W14: '执锡QC检验',
  W13: 'ICT测试',
  W15: '软件烧录',
  W16: 'ATE测试',
  W17: '涂覆',
  W21: '组装投入',
  W24: '整机初测',
  W26: 'QA检验',
  W40: '返工维修',
  W41: '维修QA',
  // 旧站兼容
  prep: '预加工',
  smt: 'SMT-AOI',
  plugin: '插件',
  pre_oven: '炉前AOI',
  post_solder: '后焊',
  ict: 'ICT',
  burn: '烧录',
  ate: 'ATE',
  coating: '三防',
  assy: '组装',
  assy_fct: '整机测试',
}
const SCAN_STATIONS = new Set([
  'W01',
  'W04',
  'W07',
  'W10',
  'W14',
  'W13',
  'W15',
  'W16',
  'W17',
  'W21',
  'W24',
  'W26',
  'W40',
  'W41',
  'prep',
  'smt',
  'plugin',
  'pre_oven',
  'post_solder',
  'ict',
  'burn',
  'ate',
  'coating',
  'assy',
  'assy_fct',
])

const BIND_STATIONS = new Set(['W04', 'W09', 'W30', 'W31'])
const REPAIR_STATIONS = new Set(['W40', 'W41'])
const PLUGIN_STATIONS = new Set(['W10', 'PLUGIN'])
const PLUGIN_MODE_KEY = 'ems.pluginScanMode'

function isScanStation(code: string) {
  if (!code) return false
  if (SCAN_STATIONS.has(code)) return true
  return /^W\d{1,3}$/i.test(code)
}

function isBindStation(code: string) {
  return BIND_STATIONS.has(code) || BIND_STATIONS.has(code.toUpperCase())
}

function isRepairStation(code: string) {
  return REPAIR_STATIONS.has(code) || REPAIR_STATIONS.has(code.toUpperCase())
}

function isPluginStationCode(code: string) {
  const u = (code || '').trim().toUpperCase()
  return PLUGIN_STATIONS.has(u) || u === 'PLUGIN'
}

const barcode = ref('')
const scanPo = ref('')
/** 待做行点选的料号/加工单：已扫列表按此过滤，避免一单多机型共用同一个「已扫」数 */
const focusModel = ref('')
const focusMoNo = ref('')
const materialLot = ref('')
const scanResult = ref<'pass' | 'fail'>('pass')
const scanning = ref(false)
const barcodeInputRef = ref<{ focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null>(null)
const focusTimers: number[] = []

/** 插件站：正常过站 / 绑定（每物料各自手输关键字，不自动恢复） */
const pluginMode = ref<'normal' | 'bind'>('normal')
const pendingBarcode = ref('')
const pluginBindCount = ref(1)
const pluginSlots = ref<{ rule: string; lot: string }[]>([{ rule: '', lot: '' }])
const pluginLotRefs: Array<{ focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null> = []

function emptyPluginSlot() {
  return { rule: '', lot: '' }
}

function clearFocusTimers() {
  while (focusTimers.length) window.clearTimeout(focusTimers.pop())
}

function focusBarcodeOnce() {
  const inst = barcodeInputRef.value
  inst?.focus?.()
  const native = inst?.input || (inst?.$el?.querySelector?.('input') as HTMLInputElement | null | undefined)
  native?.focus()
}

function focusBarcode() {
  clearFocusTimers()
  void nextTick(() => {
    focusBarcodeOnce()
    for (const ms of [30, 120, 280]) focusTimers.push(window.setTimeout(focusBarcodeOnce, ms))
  })
}
const waiting = ref<Array<{ barcode: string; purchase_no: string; model_code: string; mo_no?: string; wait_qty?: number }>>([])
const recent = ref<
  Array<{
    barcode: string
    purchase_no: string
    model_code: string
    operator: string
    scanned_at: string
    result?: string
    result_label?: string
    repair_id?: number | null
  }>
>([])
const matBanner = ref<{
  issued: number
  qty: number
  locked: boolean
  pickOk: boolean
  pickLabel: string
  pickPath: string
} | null>(null)

async function loadMatBanner() {
  const key = (focusQ.value || scanPo.value || '').trim()
  if (!key) {
    matBanner.value = null
    return
  }
  try {
    const list = await fetchMos({ q: key, page_size: 8 })
    const mos = (list.items || []).filter(
      (m) => m?.id && !['void', 'closed', 'fg_done'].includes(String(m.status || '')),
    )
    if (!mos.length) {
      matBanner.value = null
      return
    }
    // 同销售单多加工单：找第一张「领料卡点未满足」的；线边已够/已领齐不算未领
    let chosen = mos[0]
    let fusion = await fetchMoFusion(chosen.id)
    let pickOk =
      fusion.material.pick_ok === true ||
      (fusion.material.pick_ok == null && Number(fusion.material.issued_sets || 0) > 0)
    if (pickOk) {
      for (const mo of mos.slice(1, 5)) {
        const fus = await fetchMoFusion(mo.id)
        const ok =
          fus.material.pick_ok === true ||
          (fus.material.pick_ok == null && Number(fus.material.issued_sets || 0) > 0)
        if (!ok) {
          chosen = mo
          fusion = fus
          pickOk = false
          break
        }
      }
    }
    const issued = Number(fusion.material.issued_sets || 0)
    const pickLabel = String(fusion.material.pick_label || (pickOk ? '已领' : '领料'))
    const parts = [`mo_id=${chosen.id}`]
    if (chosen.source_so_id) parts.push(`so_id=${chosen.source_so_id}`)
    if (chosen.mo_no) parts.push(`q=${encodeURIComponent(chosen.mo_no)}`)
    const ordersPath = `/production/orders?${parts.join('&')}`
    const draftMat = (fusion.material.docs || []).find(
      (d) => d.kind === 'issue' && (d.status === 'draft' || d.status === 'confirmed'),
    )
    const pickParts = draftMat?.id
      ? [
          `id=${draftMat.id}`,
          chosen.source_so_id ? `so_id=${chosen.source_so_id}` : '',
          chosen.mo_no ? `q=${encodeURIComponent(chosen.mo_no)}` : '',
        ].filter(Boolean)
      : []
    matBanner.value = {
      issued,
      qty: Number(fusion.material.qty || chosen.qty || 0),
      locked: Boolean(fusion.material.lock),
      pickOk,
      pickLabel,
      pickPath:
        !pickOk && pickParts.length
          ? `/warehouse/material?${pickParts.join('&')}`
          : ordersPath,
    }
  } catch {
    matBanner.value = null
  }
}

const flowMode = computed(() => !!FLOW_NAMES[station.value] || isScanStation(station.value))
const needBind = computed(() => isBindStation(station.value))
const isRepair = computed(() => isRepairStation(station.value))
const isPluginStation = computed(() => isPluginStationCode(station.value))
const pluginBindActive = computed(() => isPluginStation.value && pluginMode.value === 'bind')
const pluginBindPending = computed(() => pluginBindActive.value && !!pendingBarcode.value.trim())
const pluginBindPlaceholder = computed(() => {
  if (pluginBindPending.value) return `已锁定 ${pendingBarcode.value}`
  if (pluginBindActive.value) return '手输各关键字后扫板码'
  if (needBind.value) return '再扫板码，回车过站'
  return '扫板码，回车过站'
})
/** W40：专用返工维修台（待修列表 + 扫码开工 + 留档） */
const isW40RepairDesk = computed(() => station.value.toUpperCase() === 'W40')
const routeRepairBarcode = computed(() => String(route.query.barcode || '').trim())
/** 可选：smt / dip / assy，来自三个维修菜单或 ?segment= */
const routeRepairSegment = computed(() => String(route.query.segment || '').trim().toLowerCase())
const focusQ = computed(() => String(route.query.q || '').trim())

async function setPluginMode(mode: 'normal' | 'bind') {
  if (mode === 'normal') {
    pluginMode.value = 'normal'
    try {
      localStorage.setItem(PLUGIN_MODE_KEY, 'normal')
    } catch {
      /* ignore */
    }
    cancelPluginBind()
    return
  }
  pluginMode.value = 'bind'
  syncPluginSlots()
  try {
    localStorage.setItem(PLUGIN_MODE_KEY, 'bind')
  } catch {
    /* ignore */
  }
  ElMessage.info('请为每个物料手输关键字，再扫板码与序列号')
  focusBarcode()
}

function cancelPluginBind() {
  pendingBarcode.value = ''
  pluginSlots.value = Array.from({ length: Math.max(1, pluginBindCount.value) }, () => emptyPluginSlot())
  focusBarcode()
}

/** 校验单条：该物料自己的关键字须出现在序列号中 + 本批不重复 */
function validatePluginLot(idx: number): string | null {
  const slot = pluginSlots.value[idx]
  const rule = (slot?.rule || '').trim()
  const s = (slot?.lot || '').trim()
  if (!rule) return `物料 ${idx + 1} 请先手输关键字`
  if (/\s/.test(rule)) return `物料 ${idx + 1} 关键字不能含空格`
  if (!s) return `物料 ${idx + 1} 请扫序列号`
  if (!s.includes(rule)) return `物料 ${idx + 1} 序列号未包含「${rule}」，不能过站`
  const dupIdx = pluginSlots.value.findIndex((x, i) => i !== idx && (x.lot || '').trim() === s)
  if (dupIdx >= 0) return `与物料 ${dupIdx + 1} 序列号重复`
  return null
}

function syncPluginSlots() {
  const n = Math.max(1, Math.min(100, Number(pluginBindCount.value) || 1))
  pluginBindCount.value = n
  const cur = pluginSlots.value
  if (cur.length === n) return
  if (cur.length < n) {
    pluginSlots.value = [
      ...cur,
      ...Array.from({ length: n - cur.length }, () => emptyPluginSlot()),
    ]
  } else {
    pluginSlots.value = cur.slice(0, n)
  }
}

function addPluginSlot() {
  if (pluginSlots.value.length >= 100) return
  pluginBindCount.value = pluginSlots.value.length + 1
  pluginSlots.value.push(emptyPluginSlot())
}

function setPluginLotRef(el: unknown, idx: number) {
  pluginLotRefs[idx] = (el as { focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null) || null
}

function focusPluginLot(idx: number) {
  void nextTick(() => {
    const inst = pluginLotRefs[idx]
    inst?.focus?.()
    const native = inst?.input || (inst?.$el?.querySelector?.('input') as HTMLInputElement | null | undefined)
    native?.focus?.()
    native?.select?.()
  })
}

function onPluginLotEnter(idx: number) {
  const err = validatePluginLot(idx)
  if (err) {
    ElMessage.warning(err)
    focusPluginLot(idx)
    return
  }
  if (idx < pluginSlots.value.length - 1) {
    focusPluginLot(idx + 1)
    return
  }
  void submitPluginBind()
}
const waitingShown = computed(() => {
  const k = focusQ.value.toLowerCase()
  if (!k) return waiting.value
  return waiting.value.filter((r) =>
    [r.purchase_no, r.mo_no, r.model_code, r.barcode].some((x) => String(x || '').toLowerCase().includes(k)),
  )
})

function pickWaiting(row: {
  purchase_no?: string
  mo_no?: string
  model_code?: string
  barcode?: string
  so_id?: number | null
}) {
  const po = (row.purchase_no || '').trim()
  if (po) scanPo.value = po
  focusModel.value = String(row.model_code || '').trim()
  focusMoNo.value = String(row.mo_no || '').trim()
  if ((row.barcode || '').trim()) barcode.value = row.barcode!.trim()
  if (row.so_id && !routeSoId.value) {
    void router.replace({
      query: { ...route.query, so_id: String(row.so_id), ...(po ? { q: po } : {}) },
    })
  }
  focusBarcode()
  ElMessage.info(
    (row.barcode || '').trim()
      ? `已带入板码，回车过站`
      : `已选 ${row.mo_no || po || '本单'}${focusModel.value ? ' · ' + focusModel.value : ''}，扫实物板码后回车过站`,
  )
}
const recentShown = computed(() => {
  const k = (focusQ.value || scanPo.value || '').trim().toLowerCase()
  const model = focusModel.value.trim().toLowerCase()
  let rows = recent.value
  if (k) {
    rows = rows.filter((r) => String(r.purchase_no || '').toLowerCase().includes(k))
  }
  // 点了待做某一料号：只显示该机型已扫，不再整单混在一起
  if (model) {
    rows = rows.filter((r) => String(r.model_code || '').toLowerCase() === model)
  }
  return rows
})

function recentRowClass({ row }: { row: { result?: string; repair_status?: string } }) {
  if (row?.result !== 'fail') return ''
  if (row.repair_status === 'closed') return 'is-fail-row'
  return 'is-fail-row is-clickable'
}

/** 不良站 → 对应维修菜单 */
function repairDeskPath(failStation?: string, opts?: { q?: string; barcode?: string }) {
  const st = String(failStation || station.value || '')
    .trim()
    .toUpperCase()
  let seg = 'dip'
  const n = st.startsWith('W') && /^\d+$/.test(st.slice(1)) ? Number(st.slice(1)) : NaN
  if (['SMT', 'PREP'].includes(st) || (!Number.isNaN(n) && (n <= 7 || [30, 31, 34, 35].includes(n)))) {
    seg = 'smt'
  } else if (
    ['PLUGIN', 'PRE_OVEN', 'POST_SOLDER', 'ICT'].includes(st) ||
    (!Number.isNaN(n) && (n <= 14 || [36, 38, 39, 42, 44].includes(n)))
  ) {
    seg = 'dip'
  } else if (st && st !== 'W40' && st !== 'W41') {
    seg = 'assy'
  }
  const params = new URLSearchParams()
  if (opts?.q) params.set('q', opts.q)
  if (opts?.barcode) params.set('barcode', opts.barcode)
  const qs = params.toString()
  return `/production/repairs/${seg}${qs ? `?${qs}` : ''}`
}

function onRecentRowClick(row: {
  result?: string
  repair_status?: string
  barcode?: string
  purchase_no?: string
  repair_id?: number | null
}) {
  if (row?.result !== 'fail') return
  if (row.repair_status === 'closed') {
    ElMessage.info('该维修单已关闭')
    return
  }
  const code = (row.barcode || '').trim()
  const po = (row.purchase_no || scanPo.value || focusQ.value || '').trim()
  void router.push(repairDeskPath(station.value, { q: po, barcode: code }))
}
const pageTitle = computed(() => {
  const st = station.value
  if (FLOW_NAMES[st]) return FLOW_NAMES[st]
  const hit = options.value.find((s) => s.code === st || String(s.code).toUpperCase() === st.toUpperCase())
  return hit?.name || st || '工序'
})
const flowHint = computed(() => {
  if (isW40RepairDesk.value)
    return '返工维修台：看全部待修板，扫码认板开始修；修好必填不良现象、位号、怎么修好，再去维修QA。'
  if (isRepair.value) return '维修QA：扫板码关维修单后回原站重测。'
  if (needBind.value) return '绑料站：先扫物料批次，再扫板码过站。'
  if (pluginBindActive.value)
    return '绑定模式：每个物料各自手输关键字，扫入序列号须包含对应关键字，且全局唯一。'
  if (isPluginStation.value)
    return '插件扫码：默认正常过站；切「绑定」为每个物料手输关键字后再扫码绑定。'
  if (isScanStation(station.value)) return '扫板码就过这一站。不合格可选「不良→维修」。须按工艺顺序过站。'
  return '在制加工单。点右边按钮记当前卡住的工序。'
})

async function load() {
  loading.value = true
  try {
    const [boardRes, recRes] = await Promise.all([
      fetchStationBoard(q.value, station.value),
      fetchStations(q.value, station.value),
    ])
    board.value = boardRes.items || []
    rows.value = recRes.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '查询失败')
  } finally {
    loading.value = false
  }
}

function openCreate(row?: StationBoardRow) {
  if (row?.stuck === '领料') {
    const query: Record<string, string> = {}
    if (row.mo_no) query.q = row.mo_no
    if (routeSoId.value) query.so_id = String(routeSoId.value)
    router.push({ path: '/warehouse/material', query })
    return
  }
  if (row) {
    form.mo_no = row.mo_no
    form.station = row.next_station || 'W01'
    form.qty = row.qty || 1
    form.result = 'pass'
    form.fail_qty = 0
    form.lot_no = ''
    form.fixture_no = ''
    form.remark = ''
  } else {
    form.mo_no = q.value
    if (station.value) form.station = station.value
  }
  open.value = true
}

async function onSave() {
  saving.value = true
  try {
    await createStation({ ...form })
    ElMessage.success('已录入')
    open.value = false
    q.value = form.mo_no
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '录入失败')
  } finally {
    saving.value = false
  }
}

function onExport() {
  if (!board.value.length && !rows.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  if (board.value.length) {
    downloadExcel(
      '工序在制',
      ['加工单', '订单', '料号', '品名', '加工数', '已领', '已入', '状态', '卡在'],
      board.value.map((r) => [
        r.mo_no,
        r.so_no,
        r.material_code,
        r.material_name,
        r.qty,
        r.issued_sets,
        r.fg_qty,
        r.status_name,
        r.stuck || r.action,
      ]),
    )
    return
  }
  downloadExcel(
    '工序记录',
    ['时间', '订单', '加工单', '料号', '工序', '结果', '数量', '不合格', '批次', '夹具', '操作人', '备注'],
    rows.value.map((r) => [
      r.created_at,
      r.so_no,
      r.mo_no,
      r.material_code,
      r.station_name,
      r.result_name,
      r.qty,
      r.fail_qty,
      r.lot_no,
      r.fixture_no,
      r.operator,
      r.remark,
    ]),
  )
}

async function onTrace() {
  if (!q.value.trim()) {
    ElMessage.warning('请输入订单号、加工单号或料号')
    return
  }
  try {
    traceItems.value = (await traceStations(q.value.trim())).items || []
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '追溯失败')
  }
}

async function loadFlow() {
  if (!flowMode.value) {
    waiting.value = []
    recent.value = []
    matBanner.value = null
    return
  }
  try {
    waiting.value = (await fetchWaitingBoards(station.value)).items || []
    recent.value = isScanStation(station.value)
      ? (await fetchRecentScans(station.value)).items || []
      : []
    await loadMatBanner()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载板码失败')
  }
}

function withSoPath(path: string) {
  const sid = routeSoId.value
  if (!(sid > 0) || !path || path.includes('so_id=')) return path
  return path + (path.includes('?') ? '&' : '?') + `so_id=${sid}`
}

function noteNextAfterScan(res: ProcessScanResult) {
  const path = withSoPath((res.next_path || '').trim())
  lastNextPath.value = path
  lastNextReadyFg.value = !!res.ready_for_fg
  if (res.ready_for_fg) {
    lastNextHint.value = '末站已过，可生成成品入库'
    return
  }
  if (res.repair_id) {
    lastNextHint.value = res.message || '已送维修'
    return
  }
  const nxt = (res.next_station || '').trim().toUpperCase()
  if (nxt && nxt !== station.value.toUpperCase()) {
    const name = FLOW_NAMES[nxt] || nxt
    lastNextHint.value = `下一站 ${nxt} · ${name}（可继续扫本站）`
    return
  }
  if (path) {
    lastNextHint.value = res.message || '可继续'
    return
  }
  lastNextHint.value = ''
}

/** 批量扫不打断；仅维修/成品入库等例外才确认跳转 */
async function guideAfterScan(res: ProcessScanResult) {
  noteNextAfterScan(res)
  const path = withSoPath((res.next_path || '').trim())
  if (!path) return
  const st = station.value.toUpperCase()
  if (st === 'W40') {
    try {
      await ElMessageBox.confirm('已进维修。下一步：过维修 QA。', '下一步', {
        type: 'success',
        confirmButtonText: '去维修QA',
        cancelButtonText: '继续扫',
      })
      await router.push(path)
    } catch {
      /* 继续扫 */
    }
    return
  }
  if (st === 'W41') {
    try {
      await ElMessageBox.confirm(
        `维修QA完成。回${res.fail_station_label || res.fail_station || '原站'}重测？`,
        '下一步',
        { type: 'success', confirmButtonText: '去原站重测', cancelButtonText: '继续扫' },
      )
      await router.push(path)
    } catch {
      /* 继续扫 */
    }
    return
  }
  if (res.repair_id) {
    try {
      await ElMessageBox.confirm(res.message || '已送维修', '下一步', {
        type: 'warning',
        confirmButtonText: '去维修台',
        cancelButtonText: '稍后',
      })
      const po = (res.purchase_no || scanPo.value || focusQ.value || '').trim()
      const desk = repairDeskPath(station.value, {
        q: po,
        barcode: (res.barcode || '').trim() || undefined,
      })
      await router.push(desk || path)
    } catch {
      /* 稍后 */
    }
    return
  }
  if (res.ready_for_fg) {
    try {
      await ElMessageBox.confirm('末站已过，可生成成品入库。', '下一步', {
        type: 'success',
        confirmButtonText: '去成品入库',
        cancelButtonText: '继续扫',
      })
      await router.push(path)
    } catch {
      /* 继续扫 */
    }
  }
}

async function runProcessScan(
  code: string,
  lots: string[] = [],
  rules: string[] = [],
) {
  const wantFail = !isRepair.value && scanResult.value === 'fail'
  const res = await submitProcessScan({
    station: station.value as ProcessStation,
    barcode: code,
    purchase_no: scanPo.value.trim(),
    material_lot: lots.length ? '' : materialLot.value.trim(),
    material_lots: lots.length ? lots : undefined,
    material_lot_rules: lots.length ? rules : undefined,
    result: isRepair.value ? 'pass' : scanResult.value,
  })
  if (res.status === 'ok') {
    const msg = res.message || '已扫'
    ElMessage.success(msg)
    speakScanMessage(wantFail ? '不通过' : '通过', wantFail ? 'err' : 'ok')
    if (needBind.value) materialLot.value = ''
    if (scanResult.value === 'fail') scanResult.value = 'pass'
    pendingBarcode.value = ''
    // 成功后清空序列号，保留各物料关键字便于连扫
    pluginSlots.value = pluginSlots.value.map((s) => ({ rule: s.rule, lot: '' }))
    await guideAfterScan(res)
  } else if (res.status === 'already_scanned') {
    const msg = res.message || '已扫过'
    ElMessage.warning(msg)
    speakScanMessage('已扫过', 'warn')
  } else {
    const msg = res.message || '不能过站'
    ElMessage.error(msg)
    speakScanMessage('不通过', 'err')
    if (/领料|未领|没领/.test(msg)) {
      try {
        await ElMessageBox.confirm(msg + '\n\n去领料？', '不能过站', {
          type: 'warning',
          confirmButtonText: '去领料',
          cancelButtonText: '继续扫',
        })
        const path =
          matBanner.value?.pickPath ||
          (scanPo.value.trim()
            ? `/warehouse/material?q=${encodeURIComponent(scanPo.value.trim())}`
            : '/warehouse/material')
        await router.push(path)
      } catch {
        /* 继续扫 */
      }
    }
  }
  await loadFlow()
}

async function submitPluginBind() {
  if (scanning.value) return
  const code = pendingBarcode.value.trim()
  if (!code) {
    ElMessage.warning('请先扫板码')
    focusBarcode()
    return
  }
  for (let i = 0; i < pluginSlots.value.length; i++) {
    const err = validatePluginLot(i)
    if (err) {
      ElMessage.warning(err)
      focusPluginLot(i)
      return
    }
  }
  const lots = pluginSlots.value.map((s) => (s.lot || '').trim())
  const rules = pluginSlots.value.map((s) => (s.rule || '').trim())
  scanning.value = true
  try {
    await runProcessScan(code, lots, rules)
  } catch (e) {
    const msg = e instanceof Error ? e.message : '扫码失败'
    ElMessage.error(msg)
    speakScanMessage('不通过', 'err')
  } finally {
    scanning.value = false
    if (pendingBarcode.value.trim()) focusPluginLot(0)
    else focusBarcode()
  }
}

async function onScan() {
  if (scanning.value) return
  if (pluginBindPending.value) {
    focusPluginLot(0)
    return
  }
  const code = barcode.value.trim()
  if (!code) {
    focusBarcode()
    return
  }
  if (!isScanStation(station.value)) return
  if (needBind.value && !materialLot.value.trim()) {
    ElMessage.warning('绑料站请先扫物料批次')
    return
  }
  // 插件绑定模式：先锁板码，再按各物料关键字扫序列号
  if (pluginBindActive.value) {
    const missRule = pluginSlots.value.findIndex((s) => !(s.rule || '').trim())
    if (missRule >= 0) {
      ElMessage.warning(`请先手输物料 ${missRule + 1} 的关键字`)
      return
    }
    pendingBarcode.value = code
    barcode.value = ''
    syncPluginSlots()
    ElMessage.success(`板码已锁定，请按各关键字扫 ${pluginBindCount.value} 个物料序列号`)
    focusPluginLot(0)
    return
  }
  scanning.value = true
  barcode.value = ''
  try {
    await runProcessScan(code)
  } catch (e) {
    const msg = e instanceof Error ? e.message : '扫码失败'
    ElMessage.error(msg)
    speakScanMessage('不通过', 'err')
  } finally {
    scanning.value = false
    focusBarcode()
    if (barcode.value.trim()) void onScan()
  }
}

onMounted(async () => {
  preloadScanVoice()
  const from = route.query.q
  if (typeof from === 'string' && from) {
    q.value = from
    scanPo.value = from
  }
  const st = route.query.station
  if (typeof st === 'string') station.value = st
  const bc = route.query.barcode
  if (typeof bc === 'string' && bc.trim()) barcode.value = bc.trim()
  try {
    options.value = (await fetchStationOptions()).items || []
  } catch {
    options.value = []
  }
  await load()
  await loadFlow()
  focusBarcode()
})

onBeforeUnmount(() => clearFocusTimers())

watch(scanPo, () => {
  if (!focusQ.value) void loadMatBanner()
})

watch(
  () => [route.query.station, route.query.barcode] as const,
  ([st, bc]) => {
    if (typeof st === 'string' && st) station.value = st
    if (typeof bc === 'string' && bc.trim()) {
      barcode.value = bc.trim()
      focusBarcode()
    }
  },
)

watch(
  () => [route.query.q, route.query.so_id],
  async ([qv]) => {
    if (qv != null && String(qv)) {
      q.value = String(qv)
      scanPo.value = String(qv)
    } else if (routeSoId.value && !String(route.query.q || '').trim()) {
      try {
        const { fetchSalesOrder } = await import('@/api/sales')
        const so = await fetchSalesOrder(routeSoId.value)
        const no = (so.external_po_no || so.so_no || '').trim()
        if (no) {
          q.value = no
          scanPo.value = no
        }
      } catch {
        /* ignore */
      }
    }
    await load()
    await loadFlow()
    await loadMatBanner()
  },
)

watch(
  () => String(route.query.station || ''),
  async (st) => {
    if (st === station.value) return
    station.value = st
    await load()
    await loadFlow()
    focusBarcode()
  },
)
</script>

<style scoped>
.scan-page {
  --scan-ink: #13233a;
  --scan-muted: #5b6b7c;
  --scan-line: #d7e0ea;
  --scan-panel: #f4f7fb;
  --scan-accent: #0f766e;
  --scan-warn: #b45309;
  --scan-fail: #b91c1c;
  --scan-font: "Segoe UI Variable", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}

.scan-shell {
  overflow: hidden;
  border: 0;
  background:
    radial-gradient(1200px 420px at 8% -10%, rgba(15, 118, 110, 0.14), transparent 55%),
    radial-gradient(900px 380px at 100% 0%, rgba(37, 99, 235, 0.08), transparent 50%),
    linear-gradient(180deg, #eef3f8 0%, #f8fafc 42%, #ffffff 100%);
}

.scan-body {
  padding: 0 !important;
}

.scan-desk {
  padding: 20px 22px 28px;
  font-family: var(--scan-font);
  animation: scan-in 0.35s ease-out;
}

@keyframes scan-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

.scan-hero {
  display: flex;
  justify-content: space-between;
  gap: 20px;
  align-items: flex-end;
  margin-bottom: 18px;
  flex-wrap: wrap;
}

.scan-kicker {
  margin: 0 0 6px;
  font-size: 12px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--scan-accent);
  font-weight: 600;
}

.scan-title {
  margin: 0;
  font-size: clamp(28px, 3.2vw, 40px);
  line-height: 1.1;
  letter-spacing: -0.02em;
  color: var(--scan-ink);
  font-weight: 700;
}

.scan-sub {
  margin: 8px 0 0;
  max-width: 42rem;
  color: var(--scan-muted);
  font-size: 14px;
  line-height: 1.45;
}

.scan-hero-side {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.scan-stat {
  min-width: 76px;
  padding: 10px 14px;
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid var(--scan-line);
  border-radius: 10px;
  text-align: center;
}

.scan-stat strong {
  display: block;
  font-size: 24px;
  line-height: 1;
  color: var(--scan-ink);
  font-variant-numeric: tabular-nums;
  transition: transform 0.2s ease;
}

.scan-stat span {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  color: var(--scan-muted);
}

.scan-console {
  position: relative;
  padding: 18px 18px 14px;
  border: 1px solid var(--scan-line);
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.88);
  box-shadow: 0 1px 0 rgba(19, 35, 58, 0.04);
  margin-bottom: 14px;
}

.scan-console.is-fail {
  border-color: rgba(185, 28, 28, 0.35);
  background: linear-gradient(180deg, rgba(254, 242, 242, 0.95), rgba(255, 255, 255, 0.92));
}

.scan-console-meta {
  display: grid;
  grid-template-columns: minmax(180px, 1.1fr) minmax(160px, 0.9fr) auto;
  gap: 12px;
  margin-bottom: 12px;
  align-items: end;
}

@media (max-width: 900px) {
  .scan-console-meta {
    grid-template-columns: 1fr;
  }
}

.scan-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
}

.scan-field > span {
  font-size: 12px;
  font-weight: 600;
  color: var(--scan-muted);
  letter-spacing: 0.04em;
}

.scan-code-field {
  margin-top: 2px;
}

.scan-code-input :deep(.el-input__wrapper) {
  min-height: 56px;
  padding: 4px 16px;
  border-radius: 12px;
  box-shadow: 0 0 0 1px var(--scan-line) inset;
  font-size: 20px;
  letter-spacing: 0.02em;
  transition: box-shadow 0.2s ease, background 0.2s ease;
}

.scan-code-input :deep(.el-input__wrapper.is-focus) {
  box-shadow:
    0 0 0 2px rgba(15, 118, 110, 0.35) inset,
    0 0 0 4px rgba(15, 118, 110, 0.1);
  animation: scan-focus 1.6s ease-in-out infinite;
}

@keyframes scan-focus {
  0%,
  100% {
    box-shadow:
      0 0 0 2px rgba(15, 118, 110, 0.35) inset,
      0 0 0 4px rgba(15, 118, 110, 0.08);
  }
  50% {
    box-shadow:
      0 0 0 2px rgba(15, 118, 110, 0.5) inset,
      0 0 0 6px rgba(15, 118, 110, 0.12);
  }
}

.scan-result-toggle {
  display: inline-flex;
  border: 1px solid var(--scan-line);
  border-radius: 10px;
  overflow: hidden;
  background: #fff;
}

.scan-result-btn {
  border: 0;
  background: transparent;
  padding: 10px 16px;
  font-size: 14px;
  font-weight: 600;
  color: var(--scan-muted);
  cursor: pointer;
  font-family: inherit;
  transition: background 0.15s ease, color 0.15s ease;
}

.scan-result-btn.active.is-pass {
  background: var(--scan-accent);
  color: #fff;
}

.scan-result-btn.active.is-fail {
  background: var(--scan-fail);
  color: #fff;
}

.plugin-prefix-row {
  display: flex;
  gap: 8px;
  align-items: center;
}

.plugin-prefix-row .el-input {
  flex: 1;
}

.plugin-bind-panel {
  margin-top: 12px;
  padding: 12px 14px;
  border: 1px dashed var(--scan-line);
  border-radius: 12px;
  background: rgba(245, 248, 252, 0.9);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.plugin-bind-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.plugin-bind-head .muted {
  color: var(--scan-muted);
  font-size: 13px;
}

.plugin-bind-count {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--scan-muted);
}

.plugin-bind-slot {
  display: grid;
  grid-template-columns: 64px 1fr;
  gap: 8px;
  align-items: center;
}

.plugin-bind-slot.is-pair {
  grid-template-columns: 64px minmax(120px, 0.9fr) minmax(160px, 1.2fr);
}

.plugin-bind-slot > span {
  font-size: 13px;
  font-weight: 600;
  color: var(--scan-muted);
}

@media (max-width: 900px) {
  .plugin-bind-slot.is-pair {
    grid-template-columns: 64px 1fr;
  }
  .plugin-bind-slot.is-pair > span {
    grid-column: 1 / -1;
  }
}

.plugin-bind-actions {
  display: flex;
  justify-content: flex-end;
}

.scan-console-tip {
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--scan-muted);
}

.scan-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-radius: 10px;
  margin-bottom: 12px;
  font-size: 13px;
}

.scan-banner.is-warn {
  background: #fff7ed;
  color: var(--scan-warn);
  border: 1px solid #fed7aa;
}

.scan-banner.is-info {
  background: #f0fdfa;
  color: var(--scan-ink);
  border: 1px solid #99f6e4;
}

.scan-panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}

@media (max-width: 1100px) {
  .scan-panels {
    grid-template-columns: 1fr;
  }
}

.scan-panel {
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--scan-line);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.78);
}

.scan-panel-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 10px;
}

.scan-panel-head h3 {
  margin: 0;
  font-size: 15px;
  color: var(--scan-ink);
  font-weight: 700;
}

.scan-table {
  cursor: pointer;
  --el-table-header-bg-color: var(--scan-panel);
}

.scan-tag {
  font-size: 12px;
  font-weight: 600;
}
.scan-tag.is-pass {
  color: #166534;
}
.scan-tag.is-fail {
  color: var(--scan-fail);
}
.scan-go-repair {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: var(--scan-fail);
  opacity: 0.85;
}
.scan-table :deep(.is-fail-row) td {
  background: rgba(185, 28, 28, 0.06);
}
.scan-table :deep(.is-fail-row.is-clickable) {
  cursor: pointer;
}
.scan-table :deep(.is-fail-row.is-clickable:hover) td {
  background: rgba(185, 28, 28, 0.12);
}

.muted {
  color: var(--scan-muted);
  font-size: 12px;
}
</style>
