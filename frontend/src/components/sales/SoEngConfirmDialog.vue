<template>
  <el-dialog
    :model-value="modelValue"
    :title="dialogTitle"
    width="94vw"
    top="3vh"
    destroy-on-close
    append-to-body
    @update:model-value="onVisible"
  >
    <div v-loading="detailLoading">
      <div class="so-source-title">一、订单资料</div>
      <el-descriptions v-if="detail" :column="3" border size="small" style="margin-bottom: 12px">
        <el-descriptions-item label="订单号">{{ detail.so_no }}</el-descriptions-item>
        <el-descriptions-item label="客户">{{ detail.customer_name }}</el-descriptions-item>
        <el-descriptions-item label="交期">{{ detail.delivery_date || '—' }}</el-descriptions-item>
        <el-descriptions-item label="物料来源">
          <el-select
            v-model="detail.material_source"
            placeholder="客供 / 自购"
            style="width: 160px"
            :disabled="readonly"
          >
            <el-option v-for="o in MATERIAL_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-descriptions-item>
        <el-descriptions-item label="钢网">{{ sourceLabel(detail.stencil_source) }}</el-descriptions-item>
        <el-descriptions-item label="治具">
          波峰 {{ sourceLabel(detail.wave_fixture_source) }} / 测试 {{ sourceLabel(detail.test_fixture_source) }}
        </el-descriptions-item>
      </el-descriptions>

      <div class="so-source-title">二、核对 BOM / 工序（须查看明细并按机型确认工序）</div>
      <el-table :data="detail?.lines || []" border size="small" style="margin-bottom: 10px">
        <el-table-column label="成品编码" min-width="140">
          <template #default="{ row }">
            <el-popover
              placement="bottom-start"
              :width="320"
              trigger="click"
              popper-class="line-process-popper"
            >
              <template #reference>
                <button type="button" class="mat-code-btn" :title="'点击确认本机型工序'">
                  {{ row.material_code || '—' }}
                </button>
              </template>
              <div class="line-process-panel" @click.stop>
                <div class="line-process-title">
                  本机型过站工序
                  <span class="asset-mini">（点成品编码打开）</span>
                </div>
                <div v-if="readonly" class="asset-mini" style="color: var(--el-color-warning); margin-bottom: 6px">
                  本单已核对留存，工序仅可查看，不能再勾选。请打开状态为「待核对」的订单。
                </div>
                <div v-if="!processesForLine(row).length" class="asset-mini">暂无可用工序</div>
                <el-checkbox
                  v-for="o in processesForLine(row)"
                  :key="o.key"
                  :model-value="!!ensureLineProcessBucket(lineViewKey(row))[o.key]"
                  :disabled="readonly"
                  class="line-process-item"
                  @update:model-value="(v: boolean | string | number) => setLineProcess(row, o.key, !!v)"
                >
                  {{ stripProcessPrefix(o.label, o.route_no) }}
                </el-checkbox>
              </div>
            </el-popover>
            <div class="asset-mini" :class="{ 'bom-viewer': lineProcessCheckedCount(row) > 0 }">
              {{ lineProcessHint(row) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="material_name" label="名称" min-width="140" show-overflow-tooltip />
        <el-table-column prop="qty" label="数量" width="72" />
        <el-table-column label="BOM编号" min-width="220">
          <template #default="{ row }">
            <el-select
              v-model="row.bom_model_id"
              filterable
              remote
              clearable
              :disabled="readonly"
              :remote-method="searchBoms"
              :loading="bomSearching"
              placeholder="输入BOM编号/成品编码搜索"
              style="width: 100%"
              @visible-change="(v: boolean) => v && searchBoms('')"
              @change="(id: number | null) => onBomPick(row, id)"
            >
              <el-option v-for="b in bomOptionsFor(row)" :key="b.id" :label="bomLabel(b)" :value="b.id" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="BOM明细" width="110">
          <template #default="{ row }">
            <el-button
              link
              size="small"
              :type="isBomLineViewed(row) ? 'success' : 'primary'"
              :class="{ 'bom-viewed': isBomLineViewed(row) }"
              :disabled="!row.bom_model_id"
              @click="openBomDetail(row)"
            >
              {{ isBomLineViewed(row) ? '已查看' : '查看明细' }}
            </el-button>
            <div class="asset-mini">{{ assetBomHint(row) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="核对人" width="100" show-overflow-tooltip>
          <template #default="{ row }">
            <span :class="{ 'bom-viewer': isBomLineViewed(row) }">{{ bomLineViewer(row) || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="核对时间" width="140" show-overflow-tooltip>
          <template #default="{ row }">
            <span :class="{ 'bom-viewer': isBomLineViewed(row) }">{{ bomLineViewedAt(row) || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="坐标" min-width="120">
          <template #default="{ row }">
            <span :class="assetClass(row.eng_assets?.placement_asset_status)">
              {{ assetLabel(row.eng_assets?.placement_asset_status, '坐标') }}
            </span>
            <div v-if="row.eng_assets?.placement_line_count" class="asset-mini">
              {{ row.eng_assets.placement_line_count }} 点
            </div>
          </template>
        </el-table-column>
        <el-table-column label="Gerber" min-width="120">
          <template #default="{ row }">
            <span :class="assetClass(row.eng_assets?.gerber_asset_status)">
              {{ assetLabel(row.eng_assets?.gerber_asset_status, 'Gerber') }}
            </span>
            <div v-if="row.eng_assets?.gerber_file_count" class="asset-mini">
              {{ row.eng_assets.gerber_file_count }} 文件
            </div>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="!readonly" class="bom-check-box">
        <div class="bom-check-tip">
          须逐行点「查看明细」（看过后变绿）；全部看完后勾选下方确认，再点右下角「核对通过」。
          <span class="asset-mini" :style="{ color: bomDetailViewed ? '#059669' : undefined }">
            （已查看 {{ bomViewedCount }}/{{ bomLinesNeedView.length }}）
          </span>
        </div>
        <el-checkbox v-model="bomCheck.bom_detail" :disabled="!bomDetailViewed">
          BOM 明细已核对正确
          <span v-if="!bomDetailViewed" class="asset-mini">（请先逐行查看全部明细）</span>
        </el-checkbox>
        <template v-if="REQUIRE_PLACEMENT_GERBER">
          <el-checkbox v-model="bomCheck.placement" :disabled="!assetsReady">
            坐标文件齐全且正确
            <span v-if="!assetsReady" class="asset-mini">（资料未就绪不可勾）</span>
          </el-checkbox>
          <el-checkbox v-model="bomCheck.gerber" :disabled="!assetsReady">
            Gerber（gb）文件齐全且正确
            <span v-if="!assetsReady" class="asset-mini">（资料未就绪不可勾）</span>
          </el-checkbox>
        </template>
        <div v-else class="bom-check-tip asset-mini">
          坐标 / Gerber 导入要求已暂时暂停（后端已关闭卡控），可不导入即核对通过。
        </div>
      </div>

      <div class="bom-check-tip asset-mini" style="margin-bottom: 8px">
        过站工序请点击各行「成品编码」下拉勾选（顺序与名称按工艺表）；全部机型至少勾一道后才能核对通过。
      </div>
    </div>
    <template #footer>
      <el-button @click="onVisible(false)">{{ readonly ? '关闭' : '取消' }}</el-button>
      <el-button v-if="!readonly" type="primary" :loading="confirming" @click="onConfirm">核对通过</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="bomDrawerOpen" :title="bomDrawerTitle" size="56%" destroy-on-close append-to-body>
    <div v-loading="bomDetailLoading">
      <el-descriptions v-if="bomDetail" :column="2" border size="small" style="margin-bottom: 12px">
        <el-descriptions-item label="BOM编号">{{ bomDetail.purchase_no || '—' }}</el-descriptions-item>
        <el-descriptions-item label="成品">{{ bomDetail.model_code || '—' }}</el-descriptions-item>
        <el-descriptions-item label="名称">{{ bomDetail.model_name || '—' }}</el-descriptions-item>
        <el-descriptions-item label="明细行数">{{ bomDetail.lines?.length || bomDetail.line_count || 0 }}</el-descriptions-item>
        <el-descriptions-item label="坐标">
          <span :class="assetClass(bomDetail.eng_assets?.placement_asset_status)">
            {{ assetLabel(bomDetail.eng_assets?.placement_asset_status, '坐标') }}
          </span>
        </el-descriptions-item>
        <el-descriptions-item label="Gerber">
          <span :class="assetClass(bomDetail.eng_assets?.gerber_asset_status)">
            {{ assetLabel(bomDetail.eng_assets?.gerber_asset_status, 'Gerber') }}
          </span>
        </el-descriptions-item>
      </el-descriptions>
      <el-table :data="bomDetail?.lines || []" border size="small" max-height="520">
        <el-table-column prop="seq" label="序号" width="64" />
        <el-table-column prop="material_code" label="料号" min-width="120" show-overflow-tooltip />
        <el-table-column prop="material_name" label="名称" min-width="140" show-overflow-tooltip />
        <el-table-column prop="spec" label="规格" min-width="140" show-overflow-tooltip />
        <el-table-column prop="qty" label="用量" width="80" />
        <el-table-column prop="unit" label="单位" width="64" />
        <el-table-column prop="remark" label="备注" min-width="100" show-overflow-tooltip />
      </el-table>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  confirmEngSalesOrder,
  fetchEngBomDetail,
  fetchEngPendingOrder,
  searchEngBoms,
  type EngBomDetail,
  type EngBomLineViewer,
  type EngBomOption,
  type EngPendingOrder,
} from '@/api/engOrders'
import { SO_SOURCE_OPTIONS, type ProcessOption, type ProcessOptions, type SalesOrderLine } from '@/api/sales'
import { useAuthStore } from '@/stores/auth'

type EngLine = SalesOrderLine & {
  eng_assets?: {
    bom_line_count?: number
    placement_asset_status?: string
    placement_line_count?: number
    gerber_asset_status?: string
    gerber_file_count?: number
    assets_ready?: boolean
  }
}

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    soId: number
  }>(),
  { modelValue: false, soId: 0 },
)

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'confirmed'): void
}>()

const detailLoading = ref(false)
const confirming = ref(false)
const detail = ref<EngPendingOrder | null>(null)
const processOptions = ref<ProcessOptions>({ stations: [], normal: [], special: [] })
const processSteps = reactive<Record<string, boolean>>({})
/** 逐行工序勾选：lineKey → { processKey: bool } */
const lineProcessSteps = reactive<Record<string, Record<string, boolean>>>({})
const bomOptions = ref<EngBomOption[]>([])
const bomSearching = ref(false)
const auth = useAuthStore()
const bomCheck = reactive({ bom_detail: false, placement: false, gerber: false })
/** 逐行强制查看：key = 订单行 id → {by, at} */
const bomDetailViewers = reactive<Record<string, EngBomLineViewer>>({})
const bomDrawerOpen = ref(false)

const bomDetailLoading = ref(false)
const bomDetail = ref<EngBomDetail | null>(null)
let bomSearchSeq = 0

const MATERIAL_SOURCE_OPTIONS = [
  { value: '客供', label: '客供' },
  { value: '采购', label: '自购' },
  { value: '部分采购', label: '部分采购' },
] as const

const REQUIRE_PLACEMENT_GERBER = computed(() => detail.value?.require_placement_gerber === true)
const readonly = computed(() => (detail.value?.status || '').trim() !== 'pending_eng')
const dialogTitle = computed(() => {
  const no = detail.value?.so_no || (props.soId ? `#${props.soId}` : '')
  return readonly.value ? `订单核对留存 · ${no}` : `订单核对 · ${no}`
})
const bomDrawerTitle = computed(() =>
  bomDetail.value ? `BOM明细 ${bomDetail.value.purchase_no || bomDetail.value.model_code || ''}` : 'BOM明细',
)

const assetsReady = computed(() => {
  const lines = (detail.value?.lines || []) as EngLine[]
  if (!lines.length) return false
  return lines.every((l) => {
    const a = l.eng_assets
    const bomOk = !!l.bom_model_id && (a?.bom_line_count || 0) > 0
    if (!REQUIRE_PLACEMENT_GERBER.value) return bomOk
    return bomOk && a?.placement_asset_status === 'imported' && a?.gerber_asset_status === 'imported'
  })
})

function lineViewKey(row: EngLine) {
  return String(row.id ?? `${row.material_code || ''}|${row.bom_model_id || ''}`)
}

function currentViewerName() {
  return (auth.user?.display_name || auth.user?.username || '').trim() || '未知账号'
}

function formatViewerAt(d = new Date()) {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

function normalizeViewerEntry(v: EngBomLineViewer | string | undefined | null): EngBomLineViewer | null {
  if (v && typeof v === 'object') {
    const by = String(v.by || '').trim()
    if (!by) return null
    return { by, at: String(v.at || '').trim().slice(0, 16) }
  }
  const s = String(v || '').trim()
  return s ? { by: s, at: '' } : null
}

function isBomLineViewed(row: EngLine) {
  return !!String(bomDetailViewers[lineViewKey(row)]?.by || '').trim()
}

function bomLineViewer(row: EngLine) {
  return String(bomDetailViewers[lineViewKey(row)]?.by || '').trim()
}

function bomLineViewedAt(row: EngLine) {
  return String(bomDetailViewers[lineViewKey(row)]?.at || '').trim()
}

function clearBomViewedMarks() {
  Object.keys(bomDetailViewers).forEach((k) => delete bomDetailViewers[k])
}

function hydrateBomViewersFromDetail(d: EngPendingOrder) {
  clearBomViewedMarks()
  const saved = d.eng_bom_check?.line_viewers
  if (saved && typeof saved === 'object') {
    for (const [k, v] of Object.entries(saved)) {
      const nv = normalizeViewerEntry(v)
      if (nv) bomDetailViewers[String(k)] = nv
    }
  }
}

const bomLinesNeedView = computed(() =>
  ((detail.value?.lines || []) as EngLine[]).filter((l) => !!l.bom_model_id),
)

const bomViewedCount = computed(
  () => bomLinesNeedView.value.filter((l) => isBomLineViewed(l)).length,
)

/** 已绑定 BOM 的每一行都已点开查看过 */
const bomDetailViewed = computed(() => {
  const lines = bomLinesNeedView.value
  return lines.length > 0 && lines.every((l) => isBomLineViewed(l))
})

function processStationList(opts: ProcessOptions): ProcessOption[] {
  if (opts.stations?.length) return opts.stations
  return [...(opts.normal || []), ...(opts.special || [])]
}

/** 去掉 W01- / W033- 等前缀，只留工序名 */
function stripProcessPrefix(label: string, routeNo?: string | null) {
  let s = String(label || '').trim()
  s = s.replace(/^W0?\d{1,3}[-:：.\s]+/i, '')
  const rn = String(routeNo || '').trim()
  if (rn) {
    const esc = rn.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    s = s.replace(new RegExp(`^${esc}[-:：.\\s]*`, 'i'), '')
  }
  return s.trim() || String(label || '').trim()
}

function ensureLineProcessBucket(lineKey: string) {
  if (!lineProcessSteps[lineKey]) lineProcessSteps[lineKey] = reactive({})
  return lineProcessSteps[lineKey]
}

/** 与原先整单「过站工序」一致：全部小工序，不按大工序过滤 */
function processesForLine(_row?: EngLine): ProcessOption[] {
  return processStationList(processOptions.value)
}

function lineProcessCheckedCount(row: EngLine) {
  const bucket = lineProcessSteps[lineViewKey(row)] || {}
  return processesForLine(row).filter((o) => !!bucket[o.key]).length
}

function lineProcessHint(row: EngLine) {
  const n = lineProcessCheckedCount(row)
  if (!n) return '点击编码勾选工序'
  return `已选 ${n} 道工序`
}

function clearLineProcessMarks() {
  Object.keys(lineProcessSteps).forEach((k) => delete lineProcessSteps[k])
}

function syncOrderProcessStepsFromLines() {
  const opts = processStationList(processOptions.value)
  for (const o of opts) processSteps[o.key] = false
  const lines = (detail.value?.lines || []) as EngLine[]
  for (const row of lines) {
    const bucket = lineProcessSteps[lineViewKey(row)] || {}
    for (const o of processesForLine(row)) {
      if (bucket[o.key]) processSteps[o.key] = true
    }
  }
}

function setLineProcess(row: EngLine, processKey: string, on: boolean) {
  ensureLineProcessBucket(lineViewKey(row))[processKey] = on
  syncOrderProcessStepsFromLines()
}

function initLineProcesses(d: EngPendingOrder) {
  clearLineProcessMarks()
  const saved = d.process_steps || {}
  const opts = processesForLine()
  for (const row of (d.lines || []) as EngLine[]) {
    const bucket = ensureLineProcessBucket(lineViewKey(row))
    for (const o of opts) {
      bucket[o.key] = saved[o.key] === true || (saved[o.key] == null && o.default_on === true)
    }
  }
  syncOrderProcessStepsFromLines()
}

function sourceLabel(v?: string) {
  return (
    MATERIAL_SOURCE_OPTIONS.find((o) => o.value === v)?.label ||
    SO_SOURCE_OPTIONS.find((o) => o.value === v)?.label ||
    v ||
    '—'
  )
}

function assetLabel(status?: string, kind = '') {
  if (status === 'imported') return `${kind}齐全`
  if (status === 'failed') return `${kind}审核失败`
  return `${kind}未齐`
}

function assetClass(status?: string) {
  if (status === 'imported') return 'asset-ok'
  if (status === 'failed') return 'asset-bad'
  return 'asset-warn'
}

function assetBomHint(row: EngLine) {
  const n = row.eng_assets?.bom_line_count
  if (!row.bom_model_id) return '未选定'
  if (!n) return '无明细'
  return `${n} 行`
}

function bomLabel(b: EngBomOption) {
  return [b.purchase_no, b.model_code, b.model_name].filter(Boolean).join(' / ')
}

function bomOptionsFor(row: SalesOrderLine): EngBomOption[] {
  const list = [...bomOptions.value]
  if (row.bom_model_id && !list.some((b) => b.id === row.bom_model_id)) {
    list.unshift({
      id: row.bom_model_id,
      purchase_no: row.bom_no || '',
      model_code: row.material_code || '',
      model_name: row.material_name || '',
    })
  }
  return list
}

function onVisible(v: boolean) {
  emit('update:modelValue', v)
}

async function loadDetail() {
  const id = Number(props.soId || 0)
  if (!(id > 0)) return
  detailLoading.value = true
  detail.value = null
  clearBomViewedMarks()
  clearLineProcessMarks()
  bomCheck.bom_detail = false
  bomCheck.placement = false
  bomCheck.gerber = false
  try {
    const d = await fetchEngPendingOrder(id)
    detail.value = d
    if (d.process_options) processOptions.value = d.process_options
    initLineProcesses(d)
    hydrateBomViewersFromDetail(d)
    if (d.eng_bom_check) {
      bomCheck.bom_detail = !!d.eng_bom_check.bom_detail
      bomCheck.placement = !!d.eng_bom_check.placement
      bomCheck.gerber = !!d.eng_bom_check.gerber
    }
    void searchBoms('')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载订单失败')
    onVisible(false)
  } finally {
    detailLoading.value = false
  }
}

async function refreshLineAssets(row: EngLine) {
  if (!row.bom_model_id) {
    row.eng_assets = {
      bom_line_count: 0,
      placement_asset_status: 'pending',
      gerber_asset_status: 'pending',
      assets_ready: false,
    }
    bomCheck.bom_detail = false
    bomCheck.placement = false
    bomCheck.gerber = false
    delete bomDetailViewers[lineViewKey(row)]
    return
  }
  try {
    const d = await fetchEngBomDetail(Number(row.bom_model_id))
    row.eng_assets = d.eng_assets || row.eng_assets
    if (d.purchase_no) row.bom_no = d.purchase_no
  } catch {
    /* ignore */
  }
}

async function onBomPick(row: EngLine, id: number | null) {
  const b = bomOptions.value.find((x) => x.id === id)
  row.bom_no = b?.purchase_no || row.bom_no || ''
  delete bomDetailViewers[lineViewKey(row)]
  bomCheck.bom_detail = false
  bomCheck.placement = false
  bomCheck.gerber = false
  await refreshLineAssets(row)
}

async function searchBoms(keyword: string) {
  const q = (keyword || '').trim()
  const seq = ++bomSearchSeq
  bomSearching.value = true
  try {
    const res = await searchEngBoms({ q, limit: q ? 300 : 80 })
    if (seq !== bomSearchSeq) return
    bomOptions.value = res.items || []
  } catch {
    if (seq !== bomSearchSeq) return
    bomOptions.value = []
  } finally {
    if (seq === bomSearchSeq) bomSearching.value = false
  }
}

async function openBomDetail(row: EngLine) {
  if (!row.bom_model_id) return
  bomDrawerOpen.value = true
  bomDetailLoading.value = true
  bomDetail.value = null
  try {
    const d = await fetchEngBomDetail(Number(row.bom_model_id))
    bomDetail.value = d
    row.eng_assets = d.eng_assets || row.eng_assets
    bomDetailViewers[lineViewKey(row)] = { by: currentViewerName(), at: formatViewerAt() }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载 BOM 明细失败')
    bomDrawerOpen.value = false
  } finally {
    bomDetailLoading.value = false
  }
}

function hasPassStation() {
  syncOrderProcessStepsFromLines()
  return processStationList(processOptions.value).some((o) => o.route_no && !!processSteps[o.key])
}

function allLinesHaveProcess() {
  const lines = (detail.value?.lines || []) as EngLine[]
  return lines.length > 0 && lines.every((l) => lineProcessCheckedCount(l) > 0)
}

async function onConfirm() {
  if (!detail.value?.id || readonly.value) return
  const lines = (detail.value.lines || []) as EngLine[]
  if (lines.some((l) => !l.bom_model_id)) {
    ElMessage.warning('请先为每行选定 BOM')
    return
  }
  if (!bomDetailViewed.value || !bomCheck.bom_detail) {
    ElMessage.warning('请逐行查看全部 BOM 明细并勾选「BOM 明细已核对正确」')
    return
  }
  if (REQUIRE_PLACEMENT_GERBER.value) {
    if (!assetsReady.value) {
      ElMessage.warning('坐标或 Gerber 未齐全，请先在工程资料导入/审核完成后再核对')
      return
    }
    if (!bomCheck.placement || !bomCheck.gerber) {
      ElMessage.warning('请勾选确认：坐标文件、Gerber 文件齐全且正确')
      return
    }
  }
  syncOrderProcessStepsFromLines()
  if (!allLinesHaveProcess() || !hasPassStation()) {
    ElMessage.warning('请点击各成品编码，为每个机型至少勾选一道过站工序')
    return
  }
  if (!(detail.value.material_source || '').trim()) {
    ElMessage.warning('请核对物料来源：客供 / 自购 / 部分采购')
    return
  }
  confirming.value = true
  try {
    await confirmEngSalesOrder(detail.value.id, {
      process_steps: { ...processSteps },
      line_boms: lines
        .filter((l) => l.id && l.bom_model_id)
        .map((l) => ({ line_id: Number(l.id), bom_model_id: Number(l.bom_model_id) })),
      material_source: detail.value.material_source || '',
      bom_check: {
        bom_detail: bomCheck.bom_detail,
        placement: REQUIRE_PLACEMENT_GERBER.value ? bomCheck.placement : true,
        gerber: REQUIRE_PLACEMENT_GERBER.value ? bomCheck.gerber : true,
        line_viewers: { ...bomDetailViewers },
      },
    })
    ElMessage.success('订单核对通过，BOM/工序快照已留存')
    onVisible(false)
    emit('confirmed')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '核对失败')
  } finally {
    confirming.value = false
  }
}

watch(
  () => [props.modelValue, props.soId] as const,
  ([open, id]) => {
    if (open && Number(id) > 0) void loadDetail()
  },
)

watch(bomDetailViewed, (ok) => {
  if (!ok) bomCheck.bom_detail = false
})
</script>

<style scoped>
.so-source-title {
  font-weight: 600;
  font-size: 13px;
  margin: 4px 0 8px;
}
.so-process-group {
  margin-top: 6px;
}
.so-process-group-title {
  font-size: 12px;
  color: var(--erp-text-muted);
  margin-bottom: 4px;
}
.so-process-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  margin-bottom: 8px;
}
.bom-check-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0 0 14px;
  padding: 10px 12px;
  background: var(--erp-fill-color-light, #f5f7fa);
  border-radius: 6px;
}
.bom-check-tip {
  font-size: 12px;
  color: var(--erp-text-muted);
  margin-bottom: 2px;
}
.asset-mini {
  font-size: 11px;
  color: var(--erp-text-muted);
  line-height: 1.3;
}
.asset-ok {
  color: var(--el-color-success);
  font-weight: 600;
}
.asset-warn {
  color: var(--el-color-warning);
}
.asset-bad {
  color: var(--el-color-danger);
  font-weight: 600;
}
.bom-viewed {
  font-weight: 600;
}
.bom-viewer {
  color: var(--el-color-success);
  font-weight: 600;
}
.mat-code-btn {
  border: none;
  background: none;
  padding: 0;
  margin: 0;
  color: var(--el-color-primary);
  cursor: pointer;
  font: inherit;
  font-weight: 600;
  text-align: left;
  text-decoration: underline;
  text-underline-offset: 2px;
}
.mat-code-btn:hover {
  color: var(--el-color-primary-light-3);
}
.line-process-panel {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 320px;
  overflow: auto;
}
.line-process-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 4px;
}
.line-process-item {
  margin-right: 0;
  height: auto;
  white-space: normal;
}
</style>
