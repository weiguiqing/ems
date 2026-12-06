<template>
  <div class="pack-page" :class="{ embedded }">
    <div v-if="!embedded" class="pack-head">
      <div>
        <h2 class="pack-title">{{ pageTitle }}</h2>
        <p class="pack-sub">{{ pageSub }}</p>
      </div>
      <div class="pack-head-actions">
        <el-button v-if="orderCategory !== 'finished'" size="small" @click="goFg('board')">PCBA半成品仓</el-button>
        <el-button v-if="orderCategory !== 'board'" size="small" @click="goFg('finished')">整机成品仓</el-button>
        <el-button size="small" @click="goRecords">批次记录</el-button>
      </div>
    </div>
    <p v-else class="pack-sub embed-sub">{{ embedHint }}</p>

    <el-tabs v-model="tab" class="pack-tabs" :class="{ 'pack-tabs--force': !!forceTab }">
      <el-tab-pane label="扫码装箱" name="scan">
        <div class="pack-grid">
          <section class="pack-card">
            <div class="sec-title sec-title-row">
              <span>1. 扫码认订单</span>
              <el-button v-if="orderLocked" link type="primary" @click="onChangeOrder">换单</el-button>
            </div>
            <el-input
              ref="orderScanRef"
              v-model="orderScanCode"
              size="large"
              clearable
              autocomplete="off"
              :placeholder="orderLocked ? '已认单，扫板请用右侧板码框；换单请点「换单」' : orderScanPlaceholder"
              :disabled="orderLocked"
              @keydown.enter="guardScanIme"
              @keyup.enter="onOrderScanEnter"
            />
            <p class="hint" style="margin-top: 6px">
              {{
                orderLocked
                  ? '本单已锁定。扫板只走第 2 步「板码」；满箱自动开下一箱。要换订单点「换单」。'
                  : '先扫订单号 / 工单号 / 料号（或板码）认单；也可下面手搜点选。认单后与扫板分开，不会串框。'
              }}
            </p>
            <el-autocomplete
              v-model="orderKeyword"
              :fetch-suggestions="queryOrders"
              value-key="label"
              clearable
              :placeholder="orderSearchPlaceholder"
              style="width: 100%; margin-top: 8px"
              :disabled="orderLocked"
              @select="onPickOrder"
            >
              <template #default="{ item }">
                <div class="ord-opt">
                  <strong>{{ item.purchase_no }}</strong>
                  <span>{{ item.workorder_no || item.product_goods_no }}</span>
                </div>
                <div class="ord-opt-sub">
                  {{ [item.workorder_no ? `工单 ${item.workorder_no}` : '', item.product_goods_no, item.product_goods_name || item.customer_name].filter(Boolean).join(' · ') }}
                </div>
              </template>
            </el-autocomplete>
            <div v-if="orderCandidates.length > 1" class="ord-cands">
              <p class="hint" style="margin: 8px 0 4px">扫到多条，请点选：</p>
              <button
                v-for="c in orderCandidates"
                :key="c.line_key"
                type="button"
                class="ord-cand"
                @click="onPickOrder({ ...c, label: `${c.purchase_no} ${c.workorder_no || c.product_goods_no || ''}`.trim() })"
              >
                <strong>{{ c.purchase_no }}</strong>
                <span>{{ c.workorder_no ? `工单 ${c.workorder_no}` : c.product_goods_no || '' }}</span>
                <em>{{ c.product_goods_name || c.customer_name || '' }}</em>
              </button>
            </div>
            <el-descriptions v-if="order" :column="1" size="small" border class="ord-desc">
              <el-descriptions-item label="订单">{{ order.purchase_no }}</el-descriptions-item>
              <el-descriptions-item label="工单">{{ order.workorder_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="机型">{{ order.product_goods_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="品名">{{ order.product_goods_name || '—' }}</el-descriptions-item>
              <el-descriptions-item label="已入箱">
                {{ pendingQty }} 片（已发 {{ shippedQty }}）
              </el-descriptions-item>
            </el-descriptions>
            <el-empty v-else description="扫板码/订单号/工单号认单，或手搜点选" :image-size="64" />
          </section>

          <section class="pack-card">
            <div class="sec-title">2. 开箱 / 扫板</div>
            <div class="open-row">
              <span>每箱数量</span>
              <el-input-number
                v-model="qtyTarget"
                :min="Math.max(1, Number(currentBox?.qty || 0) || 1)"
                :max="9999"
                controls-position="right"
              />
              <el-button
                v-if="!currentBox"
                type="primary"
                :disabled="!lineKey"
                :loading="opening"
                @click="onOpenBox"
              >
                确认数量，开始扫码
              </el-button>
              <el-button
                v-else
                type="primary"
                plain
                :loading="settingTarget"
                @click="onApplyQtyTarget"
              >
                改每箱数
              </el-button>
              <el-button
                v-if="currentBox && Number(currentBox.qty || 0) < 1"
                type="danger"
                plain
                :loading="cancellingBox"
                @click="onCancelEmptyBox"
              >
                作废空箱
              </el-button>
            </div>
            <div class="open-row station-row">
              <span>打印工位</span>
              <strong class="station-id">{{ stationIdDisplay || '未登录' }}</strong>
              <span class="hint" style="margin: 0">
                只填账号数字（如 {{ stationIdDisplay || '61251' }}），不要填「姓名 (账号)」；助手改工位必须一模一样
              </span>
            </div>
            <p v-if="!currentBox" class="hint">
              认单后填每箱数量，点「确认数量，开始扫码」。扫满自动封箱出标签，并自动开下一箱继续扫。
            </p>
            <p v-else class="hint">扫板请用本框；满箱自动封箱并开下一箱。可改每箱数；空箱可作废后重开。</p>
            <template v-if="currentBox">
              <div class="box-hero">
                <div class="box-no">{{ currentBox.box_no }}</div>
                <div class="box-prog">{{ currentBox.qty }} / {{ currentBox.qty_target }}</div>
                <el-progress
                  :percentage="boxPct"
                  :stroke-width="14"
                  :status="boxPct >= 100 ? 'success' : undefined"
                />
              </div>
              <div class="row-gap">
                <el-button
                  type="warning"
                  :disabled="currentBox.qty < 1 || sealing"
                  :loading="sealing"
                  @click="onSeal"
                >
                  本箱装完、封箱
                </el-button>
              </div>
            </template>

            <el-form class="scan-form" label-width="64px" @submit.prevent="onSubmit">
              <el-form-item label="板码">
                <el-input
                  ref="barcodeRef"
                  v-model="barcode"
                  size="large"
                  autocomplete="off"
                  autocorrect="off"
                  spellcheck="false"
                  enterkeyhint="done"
                  :disabled="!currentBox"
                  :placeholder="currentBox ? '扫板码自动确认（也可回车）' : '请先开箱'"
                  @keydown.enter="guardScanIme"
                  @keyup.enter="onPackEnter"
                />
              </el-form-item>
              <el-form-item>
                <el-button type="primary" :disabled="!currentBox" :loading="submitting" @click="onSubmit">
                  确认扫码
                </el-button>
                <span class="hint" style="margin-left: 8px">扫枪停顿后自动确认；无回车后缀也能用</span>
              </el-form-item>
            </el-form>

            <div v-if="lastSealedNo" class="sealed-tip">
              已封箱 <strong>{{ lastSealedNo }}</strong>
              <el-button link type="primary" @click="printBox(lastSealedNo)">打印箱号二维码</el-button>
              <el-button link @click="openTrace(lastSealedNo)">查看本箱明细</el-button>
            </div>
          </section>

          <section class="pack-card">
            <div class="sec-title">本单入箱记录</div>
            <div v-if="!boxRecords.length" class="hint">还没有入箱。扫满或点「本箱装完」后出现。</div>
            <div v-for="b in boxRecords" :key="b.id" class="box-row">
              <div>
                <strong>{{ b.box_no }}</strong>
                · {{ b.qty }}片 · {{ statusText(b.status) }}
              </div>
              <div class="box-row-actions">
                <el-button
                  v-if="canResumePackBox(b) && currentBox?.id !== b.id"
                  link
                  type="primary"
                  @click="onResume(b)"
                >
                  继续
                </el-button>
                <el-button
                  v-if="b.status && b.status !== 'open'"
                  link
                  type="primary"
                  @click="printBox(b.box_no)"
                >
                  打印二维码
                </el-button>
                <el-button v-if="b.status && b.status !== 'open'" link @click="openTrace(b.box_no)">
                  明细
                </el-button>
              </div>
            </div>
            <div class="sec-title" style="margin-top: 16px">最近扫码</div>
            <ul class="recent">
              <li v-if="!recent.length" class="hint">暂无</li>
              <li v-for="r in recent" :key="r.id">{{ r.barcode }}</li>
            </ul>
          </section>
        </div>
      </el-tab-pane>

      <el-tab-pane label="箱号查询" name="lookup">
        <section class="pack-card lookup-card">
          <div class="open-row">
            <el-input
              v-model="lookupQ"
              clearable
              :placeholder="lookupPlaceholder"
              style="max-width: 420px"
              @keyup.enter="onLookup"
            />
            <el-button type="primary" :loading="lookupBusy" @click="onLookup">查询</el-button>
            <el-button v-if="lookupDetail?.box_no" @click="printBox(lookupDetail.box_no)">打印二维码</el-button>
          </div>
          <template v-if="lookupDetail">
            <el-descriptions :column="2" size="small" border style="margin-top: 12px">
              <el-descriptions-item label="箱号">{{ lookupDetail.box_no }}</el-descriptions-item>
              <el-descriptions-item label="状态">
                {{ lookupDetail.status_label || lookupDetail.pack_status_label || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="订单">{{ lookupDetail.purchase_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="机型">{{ lookupDetail.goods_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="品名" :span="2">
                {{ lookupDetail.goods_name || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="数量">
                {{ lookupDetail.qty }}{{ lookupDetail.qty_target ? ` / ${lookupDetail.qty_target}` : '' }}
              </el-descriptions-item>
              <el-descriptions-item label="客户">{{ lookupDetail.customer_name || '—' }}</el-descriptions-item>
            </el-descriptions>
            <el-table
              :data="lookupDetail.barcodes || []"
              border
              size="small"
              style="margin-top: 12px"
              max-height="420"
            >
              <el-table-column type="index" width="50" label="#" />
              <el-table-column prop="barcode" label="编码" min-width="200" />
              <el-table-column prop="scanned_at" label="扫码时间" width="170" />
              <el-table-column prop="operator" label="操作员" width="120" />
            </el-table>
          </template>
          <el-empty v-else :description="lookupEmptyHint" :image-size="72" />
        </section>
      </el-tab-pane>
    </el-tabs>

  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { ElInput } from 'element-plus'
import {
  canResumePackBox,
  fetchBoxTrace,
  fetchPackBoxCurrent,
  fetchPackingOrder,
  fetchPendingScans,
  onBoxLabelPrinted,
  cancelEmptyPackBox,
  openBoxLabelPrint,
  printBoxLabelDirect,
  getLabelStationId,
  clearLabelStationOverride,
  openPackBox,
  resumePackBox,
  sealPackBox,
  searchPackingOrders,
  setPackBoxQtyTarget,
  submitScan,
  type PackBoxInfo,
  type PackingSearchOrder,
} from '@/api/packing'
import type { ScanRecord } from '@/types/order'
import { useAuthStore } from '@/stores/auth'
import { speakScanMessage, preloadScanVoice } from '@/utils/scanVoice'

const props = withDefaults(
  defineProps<{
    /** 嵌在 PCBA半成品仓 / 整机成品仓页时隐藏外层标题 */
    embedded?: boolean
    /** 初始页签 */
    initialTab?: 'scan' | 'lookup'
    /** 入库页强制只显示某一页签（隐藏页签头） */
    forceTab?: '' | 'scan' | 'lookup'
    /** board=PCBA / finished=成品；空=不限 */
    orderCategory?: string
  }>(),
  { embedded: false, initialTab: 'scan', forceTab: '', orderCategory: '' },
)

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

const tab = ref<'scan' | 'lookup'>(
  (props.forceTab as 'scan' | 'lookup') || props.initialTab || 'scan',
)
const orderCategory = computed(() => {
  const fromProp = String(props.orderCategory || '').trim().toLowerCase()
  if (fromProp) return fromProp
  const fromMeta = String(route.meta.orderCategory || '').trim().toLowerCase()
  if (fromMeta) return fromMeta
  return String(route.query.category || '').trim().toLowerCase()
})
const forceTab = computed(() => (props.forceTab || '') as '' | 'scan' | 'lookup')
const pageTitle = computed(() => {
  if (orderCategory.value === 'finished') return '整机包装'
  if (orderCategory.value === 'board') return 'PCBA包装'
  return String(route.meta.title || '包装扫码')
})
const pageSub = computed(() => {
  if (orderCategory.value === 'finished') {
    return '整机/成品订单：设一箱数量 → 扫板 → 满箱自动生成 JL- 箱号；可用箱号反查编码/订单/机型'
  }
  if (orderCategory.value === 'board') {
    return 'PCBA订单：设一箱数量 → 扫板 → 满箱自动生成 JL- 箱号；可用箱号反查编码/订单/机型'
  }
  return '设一箱数量 → 扫板 → 满箱自动生成 JL- 箱号二维码；可用箱号反查编码/订单/机型'
})
const orderSearchPlaceholder = computed(() => {
  if (orderCategory.value === 'finished') return '成品订单号 / 料号 / 品名'
  if (orderCategory.value === 'board') return 'PCBA订单号 / 料号 / 品名'
  return '订单号 / 料号 / 品名'
})
const lookupPlaceholder = computed(() => {
  if (orderCategory.value === 'finished') return '扫/输整机箱号 JL-… 或板码'
  if (orderCategory.value === 'board') return '扫/输PCBA箱号 JL-… 或板码'
  return '扫/输箱号 JL-… 或板码'
})
const lookupEmptyHint = computed(() => {
  if (orderCategory.value === 'finished') return '仅查整机/成品订单箱；PCBA箱请到PCBA包装'
  if (orderCategory.value === 'board') return '仅查PCBA订单箱；整机箱请到整机包装'
  return '扫箱号或板码查询本箱明细'
})
const embedHint = computed(() => {
  if (forceTab.value === 'lookup') {
    if (orderCategory.value === 'finished') return '整机成品仓 · 箱号查询（仅成品订单）'
    if (orderCategory.value === 'board') return 'PCBA半成品仓 · 箱号查询（仅PCBA订单）'
    return '箱号查询：扫箱号或板码反查编码/订单/机型'
  }
  if (orderCategory.value === 'finished') {
    return '整机包装：设一箱数量 → 扫板 → 满箱生成 JL- 箱号；「箱号查询」仅查整机箱'
  }
  if (orderCategory.value === 'board') {
    return 'PCBA包装：设一箱数量 → 扫板 → 满箱生成 JL- 箱号；「箱号查询」仅查PCBA箱'
  }
  return '设一箱数量 → 扫板 → 满箱自动生成 JL- 箱号二维码；「箱号查询」可反查编码/订单/机型'
})
const orderKeyword = ref('')
const orderScanCode = ref('')
const orderScanRef = ref<InstanceType<typeof ElInput>>()
const orderCandidates = ref<PackingSearchOrder[]>([])
const orderResolving = ref(false)
const lineKey = ref('')
const orderScanPlaceholder = computed(() => {
  if (orderCategory.value === 'finished') return '扫成品板码 / 订单号 / 工单号，回车认单'
  if (orderCategory.value === 'board') return '扫PCBA板码 / 订单号 / 工单号，回车认单'
  return '扫板码 / 订单号 / 工单号 / 料号，回车认单'
})
const order = ref<{
  purchase_no: string
  workorder_no?: string
  product_goods_no?: string
  product_goods_name?: string
  customer_name?: string
} | null>(null)
/** 认单成功后锁定第 1 步，扫板只走第 2 步，避免串框把工单冲掉 */
const orderLocked = computed(() => !!lineKey.value && !!order.value)
const pendingQty = ref(0)
const shippedQty = ref(0)
const qtyTarget = ref(60)
const currentBox = ref<PackBoxInfo | null>(null)
const boxRecords = ref<PackBoxInfo[]>([])
const recent = ref<ScanRecord[]>([])
const barcode = ref('')
/** 打印分流用工位 = 登录账号（清掉旧的本机随机覆盖） */
clearLabelStationOverride()
const stationIdDisplay = computed(() => getLabelStationId() || auth.user?.username || '')
const barcodeRef = ref<InstanceType<typeof ElInput>>()
const opening = ref(false)
const settingTarget = ref(false)
const cancellingBox = ref(false)
const sealing = ref(false)
const submitting = ref(false)
const lastSealedNo = ref('')
const lookupQ = ref('')
const lookupBusy = ref(false)
const lookupDetail = ref<Awaited<ReturnType<typeof fetchBoxTrace>> | null>(null)
let focusTimer: number | undefined
let stopPrintedWatch: (() => void) | undefined
/** 忽略过期的箱子状态拉取，避免满箱打印回调把「下一箱」冲成空（看起来像闪退） */
let boxStateSeq = 0
/** 同一板码短时防双提交（扫枪回车 + 停顿自动确认可能连打） */
let lastPackSubmitCode = ''
let lastPackSubmitAt = 0

const boxPct = computed(() => {
  const b = currentBox.value
  if (!b?.qty_target) return 0
  return Math.min(100, Math.round((Number(b.qty || 0) / Number(b.qty_target)) * 100))
})

function packUiBusy() {
  return submitting.value || opening.value || sealing.value || settingTarget.value || cancellingBox.value
}

function statusText(st?: string) {
  const s = (st || '').trim()
  if (s === 'open') return '开箱中'
  if (s === 'sealed') return '已封箱'
  if (s === 'awaiting') return '待发'
  if (s === 'shipped') return '已发'
  return s || '—'
}

function scheduleFocus() {
  window.clearTimeout(focusTimer)
  focusTimer = window.setTimeout(() => {
    // 未开箱时板码框是 disabled，强行 focus 会落到认单框 → 扫板把订单冲掉
    if (!currentBox.value) return
    barcodeRef.value?.focus?.()
  }, 80)
}

function scheduleOrderFocus() {
  window.clearTimeout(focusTimer)
  focusTimer = window.setTimeout(() => {
    orderScanRef.value?.focus?.()
  }, 80)
}

function orderOptionLabel(r: PackingSearchOrder) {
  return `${r.purchase_no} ${r.workorder_no || r.product_goods_no || ''}`.trim()
}

async function queryOrders(q: string, cb: (rows: Array<PackingSearchOrder & { label: string }>) => void) {
  try {
    const rows = await searchPackingOrders(q || '', 20, orderCategory.value || undefined)
    cb(
      rows.map((r) => ({
        ...r,
        label: orderOptionLabel(r),
      })),
    )
  } catch {
    cb([])
  }
}

function rememberQtyTarget(lk: string, qty: number) {
  const key = (lk || '').trim()
  const n = Math.max(1, Number(qty) || 0)
  if (!key || n < 1) return
  try {
    sessionStorage.setItem(`ems_pack_qty_${key}`, String(n))
  } catch {
    /* ignore */
  }
}

function recallQtyTarget(lk: string, fallback = 60) {
  const key = (lk || '').trim()
  if (!key) return fallback
  try {
    const n = Number(sessionStorage.getItem(`ems_pack_qty_${key}`) || 0)
    if (n >= 1 && n <= 9999) return n
  } catch {
    /* ignore */
  }
  return fallback
}

function pickOrderFromRows(code: string, rows: PackingSearchOrder[]): PackingSearchOrder | PackingSearchOrder[] | null {
  const c = code.trim().toUpperCase()
  if (!c || !rows.length) return null
  const byPo = rows.filter((r) => String(r.purchase_no || '').trim().toUpperCase() === c)
  if (byPo.length === 1) return byPo[0]
  if (byPo.length > 1) return byPo
  const byWo = rows.filter((r) => String(r.workorder_no || '').trim().toUpperCase() === c)
  if (byWo.length === 1) return byWo[0]
  if (byWo.length > 1) return byWo
  const byGoods = rows.filter((r) => String(r.product_goods_no || '').trim().toUpperCase() === c)
  if (byGoods.length === 1) return byGoods[0]
  if (byGoods.length > 1) return byGoods
  // 板码反查通常只回 1 行；多行时让现场点选
  if (rows.length === 1) return rows[0]
  return rows
}

function onOrderScanEnter(ev: KeyboardEvent) {
  if (ev.isComposing || ev.key === 'Process') return
  clearOrderScanTimer()
  void resolveOrderByScan()
}

let orderScanTimer: ReturnType<typeof setTimeout> | undefined
function clearOrderScanTimer() {
  if (orderScanTimer) {
    clearTimeout(orderScanTimer)
    orderScanTimer = undefined
  }
}

watch(orderScanCode, (v) => {
  clearOrderScanTimer()
  const text = (v || '').trim()
  if (!text || orderResolving.value || orderLocked.value) return
  // 过短不自动认：避免扫板码前几个字符就误认单；短订单号请回车
  if (text.length < 6) return
  orderScanTimer = setTimeout(() => {
    if (orderResolving.value || orderLocked.value) return
    if ((orderScanCode.value || '').trim() !== text) return
    void resolveOrderByScan(text)
  }, 450)
})

let orderResolveSeq = 0
async function resolveOrderByScan(forced?: string) {
  if (orderResolving.value || orderLocked.value) return
  const code = (forced ?? orderScanCode.value).trim()
  if (!code) return
  const seq = ++orderResolveSeq
  orderResolving.value = true
  orderCandidates.value = []
  try {
    const rows = await searchPackingOrders(code, 20, orderCategory.value || undefined)
    if (seq !== orderResolveSeq || orderLocked.value) return
    const hit = pickOrderFromRows(code, rows)
    if (!hit) {
      ElMessage.error(`未找到订单：${code}`)
      speakScanMessage('未找到订单', 'err')
      return
    }
    if (Array.isArray(hit)) {
      orderCandidates.value = hit
      orderKeyword.value = code
      ElMessage.warning(`扫到 ${hit.length} 条，请点选确认`)
      speakScanMessage('请点选订单', 'warn')
      return
    }
    await onPickOrder({
      ...hit,
      label: orderOptionLabel(hit),
    })
    if (seq !== orderResolveSeq) return
    orderScanCode.value = ''
    const wo = (hit.workorder_no || '').trim()
    ElMessage.success(wo ? `已认单 ${hit.purchase_no}（工单 ${wo}）` : `已认单 ${hit.purchase_no}`)
    speakScanMessage('认单成功', 'ok')
  } catch (e) {
    if (seq !== orderResolveSeq) return
    ElMessage.error(e instanceof Error ? e.message : '认单失败')
  } finally {
    if (seq === orderResolveSeq) orderResolving.value = false
  }
}

async function onPickOrder(item: PackingSearchOrder & { label: string }) {
  if (orderLocked.value && item.line_key !== lineKey.value) {
    ElMessage.warning('请先点「换单」再选其他订单')
    return
  }
  lineKey.value = item.line_key
  orderKeyword.value = item.label || orderOptionLabel(item)
  orderCandidates.value = []
  orderScanCode.value = ''
  // 本单记忆每箱数；换单不串用上一单
  qtyTarget.value = recallQtyTarget(item.line_key, 60)
  currentBox.value = null
  await loadOrder()
}

async function onChangeOrder() {
  if (currentBox.value && Number(currentBox.value.qty || 0) > 0) {
    ElMessage.warning('本箱已有板码，请先封箱或作废空箱后再换单')
    return
  }
  if (currentBox.value?.id && Number(currentBox.value.qty || 0) < 1) {
    try {
      await cancelEmptyPackBox(currentBox.value.id)
    } catch {
      /* 作废失败仍允许换单 */
    }
  }
  clearOrderScanTimer()
  clearPackAutoTimer()
  orderResolveSeq += 1
  orderResolving.value = false
  lineKey.value = ''
  order.value = null
  currentBox.value = null
  orderKeyword.value = ''
  orderScanCode.value = ''
  orderCandidates.value = []
  boxRecords.value = []
  recent.value = []
  pendingQty.value = 0
  barcode.value = ''
  lastSealedNo.value = ''
  scheduleOrderFocus()
}

async function loadOrder() {
  if (!lineKey.value) return
  try {
    const o = await fetchPackingOrder(lineKey.value)
    order.value = {
      purchase_no: o.purchase_no,
      workorder_no: o.workorder_no || '',
      product_goods_no: o.product_goods_no,
      product_goods_name: o.product_goods_name,
      customer_name: o.customer_name,
    }
    pendingQty.value = Number(o.pending_ship_qty || 0)
    shippedQty.value = Number(o.shipped_local_qty || 0)
    await loadBoxState({ fromOrderPick: true })
    await loadRecent()
    // 认单后进第 2 步设数量开箱，不抢焦点到板码/认单
    if (currentBox.value) scheduleFocus()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载订单失败')
  }
}

async function loadBoxState(opts?: { fromOrderPick?: boolean }) {
  if (!lineKey.value) return
  const seq = ++boxStateSeq
  const lk = lineKey.value
  try {
    const st = await fetchPackBoxCurrent(lk)
    if (seq !== boxStateSeq || lineKey.value !== lk) return
    boxRecords.value = st.records || st.sealed_boxes || []
    const box = st.box
    // 选订单：空的开箱中箱子直接作废，避免一选单就带出旧「每箱=2」
    if (opts?.fromOrderPick && box?.id && Number(box.qty || 0) < 1) {
      try {
        await cancelEmptyPackBox(box.id)
      } catch {
        /* 作废失败仍继续，下面按无箱处理 */
      }
      if (seq !== boxStateSeq || lineKey.value !== lk) return
      currentBox.value = null
      return
    }
    // 满箱开下一箱中：并发空响应不得冲掉「非本封箱号」的新开箱
    if (!box && opening.value && currentBox.value) {
      const showing = String(currentBox.value.box_no || '')
      if (showing && showing !== String(lastSealedNo.value || '')) return
    }
    currentBox.value = box
    // 仅「已有板的开箱中」才同步每箱数；选单后手填不受干扰
    if (box && Number(box.qty || 0) > 0) {
      const t = Number(box.qty_target || 0)
      if (t > 0) qtyTarget.value = t
    }
  } catch {
    if (seq !== boxStateSeq || lineKey.value !== lk) return
    if (opening.value && currentBox.value) {
      const showing = String(currentBox.value.box_no || '')
      if (showing && showing !== String(lastSealedNo.value || '')) return
    }
    currentBox.value = null
    boxRecords.value = []
  }
}

async function loadRecent() {
  if (!lineKey.value) return
  try {
    recent.value = await fetchPendingScans(lineKey.value)
  } catch {
    recent.value = []
  }
}

async function onOpenBox() {
  if (!lineKey.value || opening.value) return
  opening.value = true
  const target = Math.max(1, Number(qtyTarget.value) || 60)
  qtyTarget.value = target
  rememberQtyTarget(lineKey.value, target)
  try {
    currentBox.value = await openPackBox(lineKey.value, target)
    lastSealedNo.value = ''
    const filled = Number(currentBox.value.qty || 0)
    ElMessage.success(
      filled > 0
        ? `已接续开箱 ${currentBox.value.box_no}（${filled}/${currentBox.value.qty_target}）`
        : `已开箱 ${currentBox.value.box_no}，每箱 ${currentBox.value.qty_target} 片`,
    )
    await loadBoxState()
    scheduleFocus()
  } catch (e) {
    const msg = e instanceof Error ? e.message : '开箱失败'
    // 兼容旧后端「已有未封箱」文案：拉当前箱续扫
    if (msg.includes('已有未封箱')) {
      await loadBoxState()
      if (currentBox.value) {
        ElMessage.success(`已接续开箱 ${currentBox.value.box_no}`)
        scheduleFocus()
        return
      }
    }
    ElMessage.error(msg)
  } finally {
    opening.value = false
  }
}

async function onApplyQtyTarget() {
  const box = currentBox.value
  if (!box?.id || settingTarget.value) return
  const next = Math.max(1, Number(qtyTarget.value) || 0)
  const filled = Number(box.qty || 0)
  if (next < filled) {
    ElMessage.warning(`已装 ${filled} 片，每箱不能小于已装数`)
    qtyTarget.value = Math.max(filled, Number(box.qty_target || 1))
    return
  }
  settingTarget.value = true
  try {
    currentBox.value = await setPackBoxQtyTarget(box.id, next)
    qtyTarget.value = Number(currentBox.value.qty_target || next)
    if (lineKey.value) rememberQtyTarget(lineKey.value, qtyTarget.value)
    ElMessage.success(`每箱数量已改为 ${qtyTarget.value}`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '改数量失败')
  } finally {
    settingTarget.value = false
  }
}

async function onCancelEmptyBox() {
  const box = currentBox.value
  if (!box?.id || cancellingBox.value) return
  if (Number(box.qty || 0) > 0) {
    ElMessage.warning('箱内已有板，不能作废')
    return
  }
  cancellingBox.value = true
  try {
    await cancelEmptyPackBox(box.id)
    currentBox.value = null
    ElMessage.success('空箱已作废，请重新设每箱数量后再开箱')
    await loadBoxState()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '作废失败')
  } finally {
    cancellingBox.value = false
  }
}

async function afterSealed(boxNo: string, prevTarget: number) {
  lastSealedNo.value = boxNo
  boxStateSeq += 1
  // 打印后台跑，不阻塞扫码页（避免等助手/打印导致「请求超时」）
  void printBoxLabelDirect(boxNo).catch(() => {
    /* 打印失败不挡开下一箱；可点「打印箱号二维码」补打 */
  })
  const keep = Math.max(1, Number(qtyTarget.value) || Number(prevTarget) || 60)
  qtyTarget.value = keep
  if (lineKey.value) rememberQtyTarget(lineKey.value, keep)
  // 同一订单自动开下一箱；先拿到下一箱再替换，避免整段空白闪退
  if (!lineKey.value || !order.value) {
    currentBox.value = null
    ElMessage.success(`已封箱 ${boxNo}，正在出标签`)
    return
  }
  const sealedId = currentBox.value?.id
  opening.value = true
  try {
    await loadBoxState()
    const existing = currentBox.value
    if (
      existing &&
      existing.status === 'open' &&
      existing.id !== sealedId &&
      String(existing.box_no || '') !== boxNo
    ) {
      ElMessage.success(`已封箱 ${boxNo}，继续扫当前开箱`)
      speakScanMessage('继续扫码', 'ok')
      scheduleFocus()
      await loadRecent()
      return
    }
    const next = await openPackBox(lineKey.value, keep)
    currentBox.value = next
    boxStateSeq += 1
    await loadBoxState()
    if (!currentBox.value || String(currentBox.value.box_no || '') === boxNo) {
      currentBox.value = next
    }
    ElMessage.success(`已封箱 ${boxNo}，已开下一箱（每箱 ${keep}），继续扫板`)
    speakScanMessage('继续扫码', 'ok')
    scheduleFocus()
    await loadRecent()
  } catch (e) {
    currentBox.value = null
    await loadBoxState()
    ElMessage.success(`已封箱 ${boxNo}，正在出标签`)
    ElMessage.error(e instanceof Error ? e.message : '自动开下一箱失败，请点「确认数量，开始扫码」')
  } finally {
    opening.value = false
  }
}

async function onSeal() {
  const box = currentBox.value
  if (!box || sealing.value) return
  sealing.value = true
  const prev = Number(box.qty_target || qtyTarget.value) || 60
  try {
    const sealed = await sealPackBox(box.id)
    ElMessage.success(`已封箱 ${sealed.box_no}（${sealed.qty}片）`)
    speakScanMessage('本箱已满', 'ok')
    await afterSealed(sealed.box_no, prev)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '封箱失败')
  } finally {
    sealing.value = false
  }
}

async function onResume(row: PackBoxInfo) {
  try {
    currentBox.value = await resumePackBox(row.id)
    lastSealedNo.value = ''
    await loadBoxState()
    ElMessage.success(`继续 ${currentBox.value.box_no}`)
    scheduleFocus()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '无法继续')
  }
}

function guardScanIme(ev: KeyboardEvent) {
  if (ev.isComposing || ev.key === 'Process') ev.preventDefault()
}

function onPackEnter(ev: KeyboardEvent) {
  if (ev.isComposing || ev.key === 'Process') return
  clearPackAutoTimer()
  void onSubmit()
}

/** 扫枪键盘楔入：多数机型按字符连打，末尾不一定带回车；停顿后自动确认 */
let packAutoTimer: ReturnType<typeof setTimeout> | undefined
function clearPackAutoTimer() {
  if (packAutoTimer) {
    clearTimeout(packAutoTimer)
    packAutoTimer = undefined
  }
}

watch(barcode, (v) => {
  clearPackAutoTimer()
  const text = (v || '').trim()
  if (!text || !currentBox.value || !lineKey.value || packUiBusy()) return
  // 板码一般 ≥6；过短不触发，避免手输一个字符就提交
  if (text.length < 6) return
  // 略加长停顿：扫枪中间停顿别切半截码；有回车仍走 onPackEnter 立即确认
  packAutoTimer = setTimeout(() => {
    if (packUiBusy()) return
    if ((barcode.value || '').trim() !== text) return
    void onSubmit()
  }, 420)
})

async function onSubmit() {
  if (submitting.value || opening.value || sealing.value) return
  clearPackAutoTimer()
  if (!currentBox.value || !lineKey.value) {
    ElMessage.warning('请先开箱')
    return
  }
  const code = barcode.value.trim()
  if (!code) {
    scheduleFocus()
    return
  }
  const now = Date.now()
  if (code === lastPackSubmitCode && now - lastPackSubmitAt < 1500) {
    barcode.value = ''
    scheduleFocus()
    return
  }
  const operator = (auth.user?.display_name || auth.user?.username || '').trim()
  if (!operator) {
    ElMessage.warning('未登录')
    return
  }
  submitting.value = true
  try {
    const res = await submitScan(lineKey.value, code, operator)
    lastPackSubmitCode = code
    lastPackSubmitAt = Date.now()
    // 后端可能按镭雕纠正到其它行，前端同步锁定行
    if (res.line_key && res.line_key !== lineKey.value) {
      lineKey.value = res.line_key
      if (order.value) {
        order.value = {
          ...order.value,
          purchase_no: res.purchase_no || order.value.purchase_no,
          product_goods_no: res.product_goods_no || order.value.product_goods_no,
        }
      }
    }
    pendingQty.value = res.pending_ship_qty
    shippedQty.value = res.shipped_local_qty
    if (res.box_qty != null && currentBox.value) {
      currentBox.value = {
        ...currentBox.value,
        qty: Number(res.box_qty),
        qty_target: Number(res.box_qty_target || currentBox.value.qty_target || 0),
        box_no: res.box_no || currentBox.value.box_no,
      }
    }
    ElMessage.success(res.message || '扫码成功')
    speakScanMessage(res.box_sealed ? '本箱已满' : '通过', 'ok')
    barcode.value = ''
    if (res.box_sealed && res.box_no) {
      await afterSealed(res.box_no, Number(res.box_qty_target || qtyTarget.value) || 60)
    } else {
      await loadBoxState()
      await loadRecent()
    }
  } catch (e) {
    const msg = e instanceof Error ? e.message : '扫码失败'
    ElMessage.error(msg)
    speakScanMessage(msg, 'err')
    barcode.value = ''
  } finally {
    submitting.value = false
    scheduleFocus()
  }
}

function printBox(boxNo: string) {
  openBoxLabelPrint(boxNo)
}

function openTrace(boxNo: string) {
  window.open(`/static/box_trace.html?no=${encodeURIComponent(boxNo)}`, '_blank')
}

async function onLookup() {
  const q = lookupQ.value.trim()
  if (!q) return
  lookupBusy.value = true
  lookupDetail.value = null
  try {
    const cat = orderCategory.value || undefined
    const up = q.toUpperCase()
    if (up.startsWith('JL-') || up.startsWith('BX-')) {
      lookupDetail.value = await fetchBoxTrace(q, cat)
    } else {
      const qs = new URLSearchParams({ barcode: q })
      if (cat) qs.set('category', cat)
      const res = await fetch(`/api/packing/box-by-barcode?${qs.toString()}`)
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        const d = data.detail
        throw new Error(typeof d === 'string' ? d : d?.[0]?.msg || '未找到')
      }
      lookupDetail.value = data
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '查询失败')
  } finally {
    lookupBusy.value = false
  }
}

function goFg(category: string) {
  router.push(`/warehouse/finished-goods?category=${category}`)
}
function goRecords() {
  router.push('/warehouse/pack-boxes')
}

watch(
  () => route.query.line_key,
  (v) => {
    const lk = String(v || '').trim()
    if (lk) {
      lineKey.value = lk
      void loadOrder()
    }
  },
  { immediate: true },
)

watch(
  () => route.query.tab,
  (v) => {
    if (forceTab.value) return
    if (String(v || '') === 'lookup') tab.value = 'lookup'
  },
  { immediate: true },
)

watch(
  () => props.forceTab,
  (v) => {
    if (v === 'scan' || v === 'lookup') tab.value = v
  },
  { immediate: true },
)

watch(
  () => props.initialTab,
  (v) => {
    if (forceTab.value) return
    if (v === 'scan' || v === 'lookup') tab.value = v
  },
)

onMounted(() => {
  preloadScanVoice()
  stopPrintedWatch = onBoxLabelPrinted(() => {
    // 满箱开下一箱/扫码进行中不刷箱子，避免打印回执把界面冲空
    if (packUiBusy()) return
    void loadBoxState()
  })
  nextTick(scheduleFocus)
})
onBeforeUnmount(() => {
  window.clearTimeout(focusTimer)
  clearPackAutoTimer()
  clearOrderScanTimer()
  boxStateSeq += 1
  stopPrintedWatch?.()
})
</script>

<style scoped>
.pack-page {
  padding: 12px 16px 24px;
}
.pack-page.embedded {
  padding: 0 0 12px;
}
.embed-sub {
  margin: 0 0 10px;
}
.pack-tabs--force :deep(.el-tabs__header) {
  display: none;
}
.pack-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
  margin-bottom: 8px;
}
.pack-title {
  margin: 0;
  font-size: 20px;
}
.pack-sub {
  margin: 4px 0 0;
  color: var(--erp-text-muted, #64748b);
  font-size: 13px;
}
.pack-head-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.pack-grid {
  display: grid;
  grid-template-columns: 1.1fr 1.2fr 1fr;
  gap: 12px;
}
@media (max-width: 1100px) {
  .pack-grid {
    grid-template-columns: 1fr;
  }
}
.pack-card {
  border: 1px solid var(--erp-border, #e5e7eb);
  border-radius: 10px;
  padding: 12px 14px;
  background: #fff;
  min-height: 120px;
}
.lookup-card {
  max-width: 960px;
}
.sec-title {
  font-weight: 600;
  margin-bottom: 10px;
}
.sec-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.ord-opt {
  display: flex;
  gap: 10px;
  justify-content: space-between;
}
.ord-opt-sub {
  font-size: 12px;
  color: #64748b;
}
.ord-desc {
  margin-top: 12px;
}
.box-hero {
  margin-bottom: 12px;
}
.box-no {
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.02em;
}
.box-prog {
  font-size: 28px;
  font-weight: 800;
  margin: 4px 0 8px;
}
.open-row,
.row-gap {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 10px;
}
.hint {
  color: #64748b;
  font-size: 13px;
  margin: 0 0 8px;
}
.station-id {
  font-size: 15px;
  min-width: 80px;
}
.ord-cands {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 8px;
}
.ord-cand {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  text-align: left;
  padding: 8px 10px;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  background: #f8fafc;
  cursor: pointer;
  font: inherit;
}
.ord-cand:hover {
  border-color: #3b82f6;
  background: #eff6ff;
}
.ord-cand em {
  flex-basis: 100%;
  font-style: normal;
  color: #64748b;
  font-size: 12px;
}
.scan-form {
  margin-top: 8px;
}
.sealed-tip {
  margin-top: 8px;
  padding: 8px 10px;
  background: #f0fdf4;
  border-radius: 8px;
  font-size: 13px;
}
.box-row {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 0;
  border-bottom: 1px solid #f1f5f9;
  font-size: 13px;
}
.box-row-actions {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}
.recent {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  max-height: 220px;
  overflow: auto;
}
</style>
