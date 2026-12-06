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
        <el-descriptions-item label="钢网">
          <el-select
            v-model="detail.stencil_source"
            placeholder="客供 / 自购"
            style="width: 160px"
            :disabled="readonly"
          >
            <el-option v-for="o in MATERIAL_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-descriptions-item>
        <el-descriptions-item label="波峰治具">
          <el-select
            v-model="detail.wave_fixture_source"
            placeholder="客供 / 自购"
            style="width: 160px"
            :disabled="readonly"
          >
            <el-option v-for="o in MATERIAL_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-descriptions-item>
        <el-descriptions-item label="测试治具">
          <el-select
            v-model="detail.test_fixture_source"
            placeholder="客供 / 自购"
            style="width: 160px"
            :disabled="readonly"
          >
            <el-option v-for="o in MATERIAL_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-descriptions-item>
      </el-descriptions>

      <div class="so-source-title">二、核对 BOM / 工序（须查看明细并按机型确认工序）</div>
      <div v-if="phaseTip && !readonly" class="bom-check-tip" style="margin-bottom: 8px">
        {{ phaseTip }}
      </div>
      <el-table :data="detail?.lines || []" border size="small" style="margin-bottom: 10px">
        <el-table-column label="成品编码" min-width="160">
          <template #default="{ row }">
            <button
              type="button"
              class="mat-code-btn"
              :disabled="isBomSelectLocked(row)"
              :title="isBomSelectLocked(row) ? bomSelectLockTitle(row) : '打开机型工艺流程图（按料号）'"
              @click="goModelProcessFlow(row)"
            >
              {{ row.material_code || '—' }}
            </button>
            <div
              class="asset-mini"
              :class="{ 'bom-viewer': lineProcessCheckedCount(row) > 0, 'flow-ok': !!modelFlowHintByLineId[lineIdKey(row)] }"
            >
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
              :disabled="readonly || isBomSelectLocked(row)"
              :title="bomSelectLockTitle(row)"
              :remote-method="searchBoms"
              :loading="bomSearching"
              :placeholder="isBomSelectLocked(row) ? '请先完成有 BOM 机型核对' : '输入BOM编号/成品编码搜索'"
              style="width: 100%"
              @visible-change="(v: boolean) => v && !isBomSelectLocked(row) && searchBoms('')"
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
          须对已绑 BOM 的行点「查看明细」（看过后变绿）；无 BOM 行可先不绑，有 BOM 行可先核对通过。
          <span class="asset-mini" :style="{ color: bomDetailViewed ? '#059669' : undefined }">
            （已查看 {{ bomViewedCount }}/{{ bomLinesNeedView.length }}）
          </span>
        </div>
        <el-checkbox v-model="bomCheck.bom_detail" :disabled="!bomDetailViewed">
          已绑 BOM 行均已核对正确
          <span v-if="!bomDetailViewed" class="asset-mini">（请先查看已绑 BOM 行明细）</span>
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
        点成品编码 → 机型工艺流程图勾选保存 → 自动回工程核对显示 OK → 再点核对通过。已绑 BOM 的机型须全部 OK。
      </div>
    </div>
    <template #footer>
      <el-button @click="onVisible(false)">{{ readonly ? '关闭' : '取消' }}</el-button>
      <el-button v-if="!readonly" type="primary" :loading="confirming" @click="onConfirm">
        {{ isSupplement ? '补充核对通过' : withoutBomLines.length ? '先核对通过（有BOM行）' : '核对通过' }}
      </el-button>
    </template>
  </el-dialog>

  <!-- 单行工序：独立弹窗 + 行 id 桶，杜绝表格内 popover 串行 -->
  <el-dialog
    v-model="processPanelOpen"
    :title="processPanelTitle"
    width="440px"
    append-to-body
    destroy-on-close
    @closed="onProcessPanelClosed"
  >
    <div v-if="processPanelLine" class="line-process-panel">
      <div class="line-process-title">
        仅本料号 · {{ processPanelLine.material_code || '—' }}
        <span class="asset-mini">（行ID {{ processPanelLineId }}）</span>
      </div>
      <div class="asset-mini" style="margin-bottom: 6px">
        勾选写在本弹窗草稿里，点保存后只改这一行料号，其它料号不会变。
      </div>
      <div
        v-if="isBomSelectLocked(processPanelLine)"
        class="asset-mini"
        style="color: var(--el-color-warning); margin-bottom: 6px"
      >
        {{ bomSelectLockTitle(processPanelLine) }}
      </div>
      <div v-if="!processStationOptions.length" class="asset-mini">暂无可用工序</div>
      <el-checkbox
        v-for="o in processStationOptions"
        :key="`draft:${processPanelLineId}:${o.key}`"
        :model-value="isDraftProcessOn(o.key)"
        :disabled="isBomSelectLocked(processPanelLine)"
        class="line-process-item"
        @update:model-value="(v: boolean | string | number) => setDraftProcess(o.key, !!v)"
      >
        {{ stripProcessPrefix(o.label, o.route_no) }}
      </el-checkbox>
    </div>
    <template #footer>
      <el-button @click="processPanelOpen = false">取消</el-button>
      <el-button
        type="primary"
        :loading="lineProcessSaving"
        :disabled="!processPanelLineId || isBomSelectLocked(processPanelLine)"
        @click="saveProcessPanelLine"
      >
        保存本机型工序
      </el-button>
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
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  confirmEngSalesOrder,
  fetchEngBomDetail,
  fetchEngPendingOrder,
  saveEngLineProcesses,
  searchEngBoms,
  type EngBomDetail,
  type EngBomLineViewer,
  type EngBomOption,
  type EngPendingOrder,
} from '@/api/engOrders'
import { SO_SOURCE_OPTIONS, type ProcessOption, type ProcessOptions, type SalesOrderLine } from '@/api/sales'
import { useEngBomConfirmGate } from '@/composables/useEngBomConfirmGate'
import { useAuthStore } from '@/stores/auth'
import {
  bucketFromModelFlow,
  lookupModelFlowForMaterial,
} from '@/utils/modelFlowHydrate'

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
/** 逐行工序：只用销售行数字 id 做 key，禁止共用桶 */
const lineProcessById = reactive<Record<string, Record<string, boolean>>>({})
const modelFlowHintByLineId = reactive<Record<string, string>>({})
const processPanelOpen = ref(false)
const processPanelLineId = ref(0)
const processPanelDraft = reactive<Record<string, boolean>>({})
const processPanelDraftTick = ref(0)
const lineProcessSaving = ref(false)
const bomOptions = ref<EngBomOption[]>([])
const bomSearching = ref(false)
const auth = useAuthStore()
const router = useRouter()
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
/** 与后端补充核对状态一致（含 planning / partial_shipped 等） */
const ENG_SUPPLEMENT_BLOCK = new Set([
  'draft',
  'pending_finance',
  'pending_eng',
  'void',
  'closed',
  'done',
  '',
])

const isSupplement = computed(() => {
  const d = detail.value as {
    status?: string
    eng_confirm_partial?: boolean
    eng_pending_line_ids?: number[]
    eng_confirmed_line_ids?: number[]
  } | null
  if (!d) return false
  if (ENG_SUPPLEMENT_BLOCK.has((d.status || '').trim())) return false
  if (d.eng_confirm_partial) return true
  if ((d.eng_pending_line_ids || []).length > 0) return true
  const confirmed = new Set((d.eng_confirmed_line_ids || []).map((x) => Number(x) || 0))
  if (!confirmed.size) return false
  return withBomLines.value.some((l) => {
    const id = Number((l as { id?: number }).id || 0)
    return id > 0 && !confirmed.has(id)
  })
})
const readonly = computed(() => {
  const st = (detail.value?.status || '').trim()
  if (st === 'pending_eng') return false
  if (isSupplement.value) return false
  return true
})
const dialogTitle = computed(() => {
  const no = detail.value?.so_no || (props.soId ? `#${props.soId}` : '')
  if (isSupplement.value) return `补充核对 · ${no}`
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

function lineIdKey(row: EngLine | null | undefined) {
  const id = Number(row?.id || 0)
  return Number.isFinite(id) && id > 0 ? String(id) : ''
}

/** BOM 查看记录与后端约定用纯数字行 id */
function bomViewerKey(row: EngLine) {
  return lineIdKey(row) || `T${String(row.material_code || '').trim()}`
}

function normalizeBomViewerStoreKey(raw: string) {
  const s = String(raw || '').trim()
  if (!s) return ''
  if (/^L\d+$/i.test(s)) return s.slice(1)
  if (/^\d+$/.test(s)) return s
  return s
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
  return !!String(bomDetailViewers[bomViewerKey(row)]?.by || '').trim()
}

function bomLineViewer(row: EngLine) {
  return String(bomDetailViewers[bomViewerKey(row)]?.by || '').trim()
}

function bomLineViewedAt(row: EngLine) {
  return String(bomDetailViewers[bomViewerKey(row)]?.at || '').trim()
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
      const key = normalizeBomViewerStoreKey(k)
      if (nv && key) bomDetailViewers[key] = nv
    }
  }
}

const engLines = computed(() => (detail.value?.lines || []) as EngLine[])
const requireBomFlag = computed(() => detail.value?.require_bom !== false)

const bomLinesNeedView = computed(() => engLines.value.filter((l) => !!l.bom_model_id))

const bomViewedCount = computed(
  () => bomLinesNeedView.value.filter((l) => isBomLineViewed(l)).length,
)

/** 已绑定 BOM 的每一行都已点开查看过 */
const bomDetailViewed = computed(() => {
  const lines = bomLinesNeedView.value
  return lines.length > 0 && lines.every((l) => isBomLineViewed(l))
})

const {
  withBomPhaseDone,
  withBomLines,
  withoutBomLines,
  isBomSelectLocked,
  bomSelectLockTitle,
  phaseTip,
} = useEngBomConfirmGate({
  lines: engLines,
  requireBom: requireBomFlag,
  isViewed: (row) => isBomLineViewed(row as EngLine),
  processCount: (row) => lineProcessCheckedCount(row as EngLine),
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

const lineProcessTick = ref(0)

const processStationOptions = computed(() => processStationList(processOptions.value))

const processPanelLine = computed(() => {
  const id = processPanelLineId.value
  if (!(id > 0)) return null
  return ((detail.value?.lines || []) as EngLine[]).find((l) => Number(l.id) === id) || null
})

const processPanelTitle = computed(() => {
  const code = processPanelLine.value?.material_code || ''
  return code ? `本料号工序 · ${code}` : '本料号工序'
})

function clearProcessPanelDraft() {
  Object.keys(processPanelDraft).forEach((k) => delete processPanelDraft[k])
  processPanelDraftTick.value += 1
}

function loadProcessPanelDraft(lineId: number) {
  clearProcessPanelDraft()
  const src = lineProcessById[String(lineId)] || {}
  for (const o of processStationOptions.value) {
    processPanelDraft[o.key] = !!src[o.key]
  }
  processPanelDraftTick.value += 1
}

async function goModelProcessFlow(row: EngLine) {
  const mc = String(row.material_code || '').trim()
  if (!mc) {
    ElMessage.warning('该行无成品编码')
    return
  }
  if (!router.hasRoute('engineering-process-flows')) {
    ElMessage.error('页面版本过旧，请按 Ctrl+F5 强制刷新后再试')
    return
  }
  const ic = String(detail.value?.customer_code || '').trim().toUpperCase()
  const query: Record<string, string> = {
    model_code: mc,
    from: 'eng-confirm',
  }
  if (ic) query.internal_code = ic
  const sid = Number(detail.value?.id || props.soId || 0)
  if (sid > 0) query.so_id = String(sid)
  // 关闭核对弹窗再跳，避免遮罩挡工程页
  emit('update:modelValue', false)
  try {
    await router.push({ name: 'engineering-process-flows', query })
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e || '')
    if (/No match found/i.test(msg)) {
      ElMessage.error('页面版本过旧，请按 Ctrl+F5 强制刷新后再试')
      return
    }
    ElMessage.error('无法打开机型工艺流程图，请从左侧菜单进入或强制刷新')
  }
}

function openProcessPanel(row: EngLine) {
  goModelProcessFlow(row)
}

function onProcessPanelClosed() {
  processPanelLineId.value = 0
  clearProcessPanelDraft()
}

function isDraftProcessOn(processKey: string) {
  void processPanelDraftTick.value
  return !!processPanelDraft[processKey]
}

function setDraftProcess(processKey: string, on: boolean) {
  processPanelDraft[processKey] = on
  processPanelDraftTick.value += 1
}

function isLineIdProcessOn(lineId: number, processKey: string) {
  void lineProcessTick.value
  if (!(lineId > 0)) return false
  return !!lineProcessById[String(lineId)]?.[processKey]
}

function lineProcessCheckedCount(row: EngLine) {
  void lineProcessTick.value
  const key = lineIdKey(row)
  if (!key) return 0
  if (modelFlowHintByLineId[key]) return Math.max(1, Object.keys(lineProcessById[key] || {}).length)
  const bucket = lineProcessById[key] || {}
  return processStationOptions.value.filter((o) => !!bucket[o.key]).length
}

function lineProcessHint(row: EngLine) {
  void lineProcessTick.value
  const key = lineIdKey(row)
  if (!key) return '点编码 → 机型工艺流程图'
  const flowHint = modelFlowHintByLineId[key]
  if (flowHint) return `OK · ${flowHint}`
  const bucket = lineProcessById[key] || {}
  const labels = processStationOptions.value.filter((o) => !!bucket[o.key]).map((o) => o.label)
  if (!labels.length) return '点编码 → 机型工艺流程图'
  return labels.join(' → ')
}

function clearLineProcessMarks() {
  Object.keys(lineProcessById).forEach((k) => delete lineProcessById[k])
  Object.keys(modelFlowHintByLineId).forEach((k) => delete modelFlowHintByLineId[k])
  lineProcessTick.value += 1
}

async function hydrateLineProcessesFromModelFlows(d: EngPendingOrder) {
  const ic = String(d.customer_code || '').trim().toUpperCase()
  const rows = (d.lines || []) as EngLine[]
  await Promise.all(
    rows.map(async (row) => {
      const key = lineIdKey(row)
      const mc = String(row.material_code || '').trim()
      if (!key || !mc) return
      const flow = await lookupModelFlowForMaterial(ic, mc)
      if (!flow) return
      lineProcessById[key] = { ...(lineProcessById[key] || {}), ...bucketFromModelFlow(flow) }
      modelFlowHintByLineId[key] =
        String(flow.route_display || '').trim() || `${(flow.steps || []).length} 道工序已配置`
    }),
  )
  lineProcessTick.value += 1
  syncOrderProcessStepsFromLines()
}

function syncOrderProcessStepsFromLines() {
  const opts = processStationOptions.value
  for (const o of opts) processSteps[o.key] = false
  for (const row of (detail.value?.lines || []) as EngLine[]) {
    const key = lineIdKey(row)
    if (!key) continue
    const bucket = lineProcessById[key] || {}
    for (const o of opts) {
      if (bucket[o.key]) processSteps[o.key] = true
    }
  }
}

function setLineIdProcess(lineId: number, processKey: string, on: boolean) {
  if (!(lineId > 0)) {
    ElMessage.warning('行标识无效，请刷新后重试')
    return
  }
  const key = String(lineId)
  lineProcessById[key] = { ...(lineProcessById[key] || {}), [processKey]: on }
  lineProcessTick.value += 1
  syncOrderProcessStepsFromLines()
}

function initLineProcesses(d: EngPendingOrder) {
  clearLineProcessMarks()
  const opts = processStationOptions.value
  const savedLines = d.line_process_steps || {}
  const orderSaved = d.process_steps || {}
  const rows = (d.lines || []) as EngLine[]
  const multi = rows.length > 1
  // 可编辑多机型：强制每行空白起步，禁止用并集预勾
  const forceBlank = multi && !readonly.value

  for (const row of rows) {
    const key = lineIdKey(row)
    if (!key) continue
    const bucket: Record<string, boolean> = {}
    if (forceBlank) {
      for (const o of opts) bucket[o.key] = false
      lineProcessById[key] = bucket
      continue
    }
    const fromLine = (row as { process_steps?: Record<string, boolean> }).process_steps
    const fromSnap = savedLines[key]
    const src =
      fromSnap && typeof fromSnap === 'object'
        ? fromSnap
        : fromLine && typeof fromLine === 'object'
          ? fromLine
          : null
    if (src) {
      for (const o of opts) bucket[o.key] = src[o.key] === true
      lineProcessById[key] = bucket
      continue
    }
    if (!multi) {
      for (const o of opts) {
        bucket[o.key] =
          orderSaved[o.key] === true || (orderSaved[o.key] == null && o.default_on === true)
      }
      lineProcessById[key] = bucket
      continue
    }
    for (const o of opts) bucket[o.key] = false
    lineProcessById[key] = bucket
  }
  lineProcessTick.value += 1
  syncOrderProcessStepsFromLines()
}

function buildLineProcessStepsPayload() {
  const out: Record<string, Record<string, boolean>> = {}
  const opts = processStationOptions.value
  for (const row of (detail.value?.lines || []) as EngLine[]) {
    const key = lineIdKey(row)
    if (!key) continue
    const bucket = lineProcessById[key] || {}
    const steps: Record<string, boolean> = {}
    for (const o of opts) steps[o.key] = !!bucket[o.key]
    out[key] = steps
  }
  return out
}

function buildDraftProcessPayload(lineId: number) {
  const key = String(lineId)
  if (!key || key === '0') return null
  const opts = processStationOptions.value
  const steps: Record<string, boolean> = {}
  let any = false
  for (const o of opts) {
    const on = !!processPanelDraft[o.key]
    steps[o.key] = on
    if (on) any = true
  }
  if (!any) return null
  return { key, steps }
}

async function saveProcessPanelLine() {
  const soId = detail.value?.id || props.soId
  const lid = processPanelLineId.value
  if (!soId || !lid) return
  const built = buildDraftProcessPayload(lid)
  if (!built) {
    ElMessage.warning('本料号请至少勾选一道工序')
    return
  }
  lineProcessSaving.value = true
  try {
    lineProcessById[built.key] = { ...built.steps }
    lineProcessTick.value += 1
    syncOrderProcessStepsFromLines()
    await saveEngLineProcesses(soId, { [built.key]: built.steps })
    ElMessage.success(
      `已保存料号 ${processPanelLine.value?.material_code || built.key} 工序（其它料号未改）`,
    )
    processPanelOpen.value = false
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存工序失败')
  } finally {
    lineProcessSaving.value = false
  }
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
    // 来源空值默认客供（与录单 DEFAULT_SO_SOURCE 一致）
    if (!(d.material_source || '').trim()) d.material_source = '客供'
    if (!(d.stencil_source || '').trim()) d.stencil_source = '客供'
    if (!(d.wave_fixture_source || '').trim()) d.wave_fixture_source = '客供'
    if (!(d.test_fixture_source || '').trim()) d.test_fixture_source = '客供'
    detail.value = d
    if (d.process_options) processOptions.value = d.process_options
    initLineProcesses(d)
    await hydrateLineProcessesFromModelFlows(d)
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
    delete bomDetailViewers[bomViewerKey(row)]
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
  delete bomDetailViewers[bomViewerKey(row)]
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
    bomDetailViewers[bomViewerKey(row)] = { by: currentViewerName(), at: formatViewerAt() }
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

function readyLinesHaveProcess() {
  const lines = withBomLines.value as EngLine[]
  return lines.length > 0 && lines.every((l) => lineProcessCheckedCount(l) > 0)
}

async function onConfirm() {
  if (!detail.value?.id || readonly.value) return
  const lines = (detail.value.lines || []) as EngLine[]
  const needBom = detail.value.require_bom !== false
  const bomLines = withBomLines.value
  // 强制 BOM：必须至少选定一行；未强制时允许 0 行通过，但若已选则仍须看完明细/工序
  if (needBom && !bomLines.length) {
    ElMessage.warning('请先至少为一行选定 BOM')
    return
  }
  if (bomLines.length) {
    if (!withBomPhaseDone.value) {
      ElMessage.warning(phaseTip.value || '请先完成有 BOM 机型：查看明细并勾选工序')
      return
    }
    if (!bomDetailViewed.value || !bomCheck.bom_detail) {
      ElMessage.warning('请查看已绑 BOM 行明细并勾选「已绑 BOM 行均已核对正确」')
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
    if (!readyLinesHaveProcess() || !hasPassStation()) {
      ElMessage.warning('请为每个已绑 BOM 的机型点成品编码配置机型工艺流程图（保存后显示 OK）')
      return
    }
  }
  if (!(detail.value.material_source || '').trim()) detail.value.material_source = '客供'
  if (!(detail.value.stencil_source || '').trim()) detail.value.stencil_source = '客供'
  if (!(detail.value.wave_fixture_source || '').trim()) detail.value.wave_fixture_source = '客供'
  if (!(detail.value.test_fixture_source || '').trim()) detail.value.test_fixture_source = '客供'
  confirming.value = true
  try {
    syncOrderProcessStepsFromLines()
    const res = await confirmEngSalesOrder(detail.value.id, {
      process_steps: { ...processSteps },
      line_process_steps: buildLineProcessStepsPayload(),
      line_boms: lines
        .filter((l) => l.id && l.bom_model_id)
        .map((l) => ({ line_id: Number(l.id), bom_model_id: Number(l.bom_model_id) })),
      material_source: detail.value.material_source || '客供',
      stencil_source: detail.value.stencil_source || '客供',
      wave_fixture_source: detail.value.wave_fixture_source || '客供',
      test_fixture_source: detail.value.test_fixture_source || '客供',
      bom_check: {
        bom_detail: bomCheck.bom_detail,
        placement: REQUIRE_PLACEMENT_GERBER.value ? bomCheck.placement : true,
        gerber: REQUIRE_PLACEMENT_GERBER.value ? bomCheck.gerber : true,
        line_viewers: { ...bomDetailViewers },
      },
    })
    const pendingN = (res as { eng_pending_line_ids?: number[] })?.eng_pending_line_ids?.length || 0
    ElMessage.success(
      pendingN > 0
        ? `已核对通过 ${withBomLines.value.length} 行（仍有 ${pendingN} 行待补 BOM）`
        : '订单核对通过，BOM/工序快照已留存',
    )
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
.flow-ok {
  color: var(--el-color-success);
  font-weight: 700;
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
