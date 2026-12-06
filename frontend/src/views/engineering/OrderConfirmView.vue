<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">订单核对</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            财务通过后在此核对订单资料、BOM 明细，并选定过站工序。核对通过时系统留存 BOM/工序快照；之后 PMC 才能跑计划。
            （坐标 / Gerber 导入要求已暂时暂停，不挡核对通过）
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <el-button title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">列设置</el-button>
          <el-button :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-radio-group v-model="listScope" size="small" style="margin-bottom: 10px" @change="onScopeChange">
          <el-radio-button value="pending">待核对</el-radio-button>
          <el-radio-button value="retained">已核对留存</el-radio-button>
        </el-radio-group>

        <el-form :inline="true" @submit.prevent="onSearch">
          <el-form-item>
            <el-input
              v-model="keyword"
              clearable
              placeholder="单号 / 客户 / 料号"
              style="width: 240px"
              @keyup.enter="onSearch"
            />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="onSearch">查询</el-button>
          </el-form-item>
        </el-form>

        <el-table v-loading="loading" :data="rows" stripe border size="small" height="100%">
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <span v-if="col.key === 'line_codes'">{{ lineCodes(row) }}</span>
              <span v-else-if="col.key === 'line_boms'">{{ lineBoms(row) }}</span>
              <span v-else-if="col.key === 'status'">{{ row.status_name || '草稿' }}</span>
              <span v-else-if="col.key === 'confirmed_by'">
                {{ row.so_confirmed_by || row.eng_bom_checked_by || row.eng_confirm_snapshot?.saved_by || '—' }}
              </span>
              <span v-else>{{ col.prop ? row[col.prop as keyof SalesOrder] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="100" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openDetail(row.id)">
                {{
                  listScope === 'retained'
                    ? row.eng_confirm_partial || (row.eng_pending_line_ids || []).length
                      ? '补充核对'
                      : '查看留存'
                    : '去核对'
                }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <TableLayoutDialog
          v-model="layoutDialogOpen"
          :order="layoutOrder"
          :widths="layoutWidths"
          :visible="layoutVisible"
          :frozen="layoutFrozen"
          :order-labels="ORDER_LABELS"
          :default-order="DEFAULT_ORDER"
          :default-widths="DEFAULT_WIDTHS"
          @apply="applyLayout"
        />

        <div style="margin-top: 10px; display: flex; justify-content: flex-end">
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            :page-sizes="[20, 50, 100]"
            layout="total, sizes, prev, pager, next"
            small
            background
            @current-change="onPageChange"
            @size-change="onPageSizeChange"
          />
        </div>
      </div>
    </div>

    <el-dialog v-model="open" :title="dialogTitle" width="94vw" top="3vh" destroy-on-close>
      <div v-loading="detailLoading">
        <div class="so-source-title">一、订单资料</div>
        <el-descriptions v-if="detail" :column="3" border size="small" style="margin-bottom: 12px">
          <el-descriptions-item label="订单号">{{ detail.so_no }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ detail.customer_name }}</el-descriptions-item>
          <el-descriptions-item label="交期">{{ detail.delivery_date || '—' }}</el-descriptions-item>
          <el-descriptions-item label="物料来源">
            <el-select v-model="detail.material_source" placeholder="客供 / 自购" style="width: 160px">
              <el-option v-for="o in MATERIAL_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-descriptions-item>
          <el-descriptions-item label="钢网">
            <el-select v-model="detail.stencil_source" placeholder="客供 / 自购" style="width: 160px">
              <el-option v-for="o in MATERIAL_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-descriptions-item>
          <el-descriptions-item label="波峰治具">
            <el-select v-model="detail.wave_fixture_source" placeholder="客供 / 自购" style="width: 160px">
              <el-option v-for="o in MATERIAL_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-descriptions-item>
          <el-descriptions-item label="测试治具">
            <el-select v-model="detail.test_fixture_source" placeholder="客供 / 自购" style="width: 160px">
              <el-option v-for="o in MATERIAL_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-descriptions-item>
        </el-descriptions>

        <div class="so-source-title">二、核对 BOM / 工序（须查看明细并按机型确认工序）</div>
        <div v-if="phaseTip && listScope !== 'retained'" class="bom-check-tip" style="margin-bottom: 8px">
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
                :class="{ 'bom-viewer': lineProcessCheckedCount(row) > 0, 'flow-ok': lineModelFlowOk(row) }"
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
                :disabled="isBomSelectLocked(row)"
                :title="bomSelectLockTitle(row)"
                :remote-method="searchBoms"
                :loading="bomSearching"
                :placeholder="isBomSelectLocked(row) ? '请先完成有 BOM 机型核对' : '输入BOM编号/成品编码搜索'"
                style="width: 100%"
                @visible-change="(v: boolean) => v && !isBomSelectLocked(row) && searchBoms('')"
                @change="(id: number | null) => onBomPick(row, id)"
              >
                <el-option
                  v-for="b in bomOptionsFor(row)"
                  :key="b.id"
                  :label="bomLabel(b)"
                  :value="b.id"
                />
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

        <div class="bom-check-box">
          <div class="bom-check-tip">
            须对已绑 BOM 的行点「查看明细」（看过后变绿）；看完后勾选下方确认。无 BOM 行可先不绑，有 BOM 行可先核对通过。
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
          点成品编码 → 机型工艺流程图勾选保存 → 自动回到本页显示 OK → 再点核对通过。已绑 BOM 的机型须全部 OK。
        </div>
      </div>
      <template #footer>
        <div v-if="confirmBlockedTip" class="bom-check-tip asset-mini" style="margin-right: auto; text-align: left; color: #b45309">
          {{ confirmBlockedTip }}
        </div>
        <el-button @click="open = false">{{ canShowConfirmBtn ? '取消' : '关闭' }}</el-button>
        <el-button
          v-if="canShowConfirmBtn"
          type="primary"
          :loading="confirming"
          @click="onConfirm"
        >
          {{ canSupplementConfirm ? '补充核对通过' : withoutBomLines.length ? '先核对通过（有BOM行）' : '核对通过' }}
        </el-button>
      </template>
    </el-dialog>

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
        <div
          v-for="o in processStationOptions"
          :key="`draft:${processPanelLineId}:${o.key}`"
          class="line-process-row"
        >
          <el-checkbox
            :model-value="isDraftProcessOn(o.key)"
            :disabled="isBomSelectLocked(processPanelLine)"
            class="line-process-item"
            @update:model-value="(v: boolean | string | number) => setDraftProcess(o.key, !!v)"
          >
            {{ stripProcessPrefix(o.label, o.route_no) }}
          </el-checkbox>
          <div
            v-if="isScanModeStation(o) && isDraftProcessOn(o.key)"
            class="line-scan-mode"
            role="group"
            :aria-label="`${stripProcessPrefix(o.label, o.route_no)}扫码模式`"
          >
            <button
              type="button"
              class="line-scan-mode-btn"
              :class="{ active: draftScanMode(o.key) === 'single' }"
              :disabled="isBomSelectLocked(processPanelLine)"
              @click="setDraftScanMode(o.key, 'single')"
            >
              单码
            </button>
            <button
              type="button"
              class="line-scan-mode-btn"
              :class="{ active: draftScanMode(o.key) === 'bind' }"
              :disabled="isBomSelectLocked(processPanelLine)"
              @click="setDraftScanMode(o.key, 'bind')"
            >
              绑料
            </button>
          </div>
        </div>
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

    <el-drawer v-model="bomDrawerOpen" :title="bomDrawerTitle" size="56%" destroy-on-close>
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
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  confirmEngSalesOrder,
  fetchEngBomDetail,
  fetchEngPendingOrder,
  fetchEngPendingOrders,
  saveEngLineProcesses,
  searchEngBoms,
  type EngBomDetail,
  type EngBomLineViewer,
  type EngBomOption,
  type EngPendingOrder,
} from '@/api/engOrders'
import { SO_SOURCE_OPTIONS, type ProcessOption, type ProcessOptions, type SalesOrder, type SalesOrderLine } from '@/api/sales'
import { useEngBomConfirmGate } from '@/composables/useEngBomConfirmGate'
import { usePageReload } from '@/composables/usePageReload'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { useAuthStore } from '@/stores/auth'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  bucketFromModelFlow,
  lookupModelFlowForMaterial,
} from '@/utils/modelFlowHydrate'

const { canOps } = usePagePerms('eng-order-confirm')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'so_no', label: '订单号', prop: 'so_no', width: 150, tooltip: true },
  { key: 'order_category_name', label: '类别', prop: 'order_category_name', width: 100 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 140, tooltip: true },
  { key: 'line_codes', label: '成品/料号', width: 160, tooltip: true },
  { key: 'line_boms', label: 'BOM', width: 180, tooltip: true },
  { key: 'delivery_date', label: '交期', prop: 'delivery_date', width: 110 },
  { key: 'status', label: '状态', width: 88 },
  { key: 'confirmed_by', label: '核对人', width: 100, tooltip: true },
]
const colMeta = Object.fromEntries(COL_DEFS.map((c) => [c.key, c])) as Record<string, ColDef>
const DEFAULT_ORDER = COL_DEFS.map((c) => c.key)
const DEFAULT_WIDTHS = Object.fromEntries(COL_DEFS.map((c) => [c.key, c.width])) as Record<string, number>
const ORDER_LABELS = COL_DEFS.map((c) => ({ key: c.key, label: c.label }))

const {
  order: layoutOrder,
  widths: layoutWidths,
  visible: layoutVisible,
  frozen: layoutFrozen,
  colWidth,
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'engineering.order-confirm',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)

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

const route = useRoute()
const router = useRouter()
const loading = ref(false)
const keyword = ref('')
const listScope = ref<'pending' | 'retained'>('pending')
const visibleCols = computed(() =>
  layoutOrder.value
    .map((k) => colMeta[k])
    .filter((c): c is ColDef => {
      if (!c || !isColVisible(c.key)) return false
      if (c.key === 'confirmed_by' && listScope.value !== 'retained') return false
      return true
    }),
)
const { page, pageSize, applyPageSize, applyCurrentPage } = usePersistedPager({
  key: 'eng.order-confirm',
  defaultPageSize: 50,
})
const total = ref(0)
const rows = ref<SalesOrder[]>([])
const open = ref(false)
const detailLoading = ref(false)
const confirming = ref(false)
const detail = ref<EngPendingOrder | null>(null)
const processOptions = ref<ProcessOptions>({ stations: [], normal: [], special: [] })
const processSteps = reactive<Record<string, boolean>>({})
/** 逐行工序：只用销售行数字 id；可含 *_scan_mode = single|bind */
type LineProcessBucket = Record<string, boolean | string>
const lineProcessById = reactive<Record<string, LineProcessBucket>>({})
/** 行 → 机型工艺流程图已配置文案（OK） */
const modelFlowHintByLineId = reactive<Record<string, string>>({})
const processPanelOpen = ref(false)
const processPanelLineId = ref(0)
/** 弹窗内独立草稿，避免切换料号时 checkbox 回写串改其它行 */
const processPanelDraft = reactive<LineProcessBucket>({})
const processPanelDraftTick = ref(0)
/** 组装 / 插件 / 后焊：工程强制单码或绑料 */
const SCAN_MODE_STATION_KEYS = new Set(['assy', 'plugin', 'post_solder'])
function scanModeKey(processKey: string) {
  return `${processKey}_scan_mode`
}
function isScanModeStation(o: { key?: string; route_no?: string | null }) {
  const k = String(o?.key || '').trim()
  const rn = String(o?.route_no || '').trim().toLowerCase()
  return SCAN_MODE_STATION_KEYS.has(k) || SCAN_MODE_STATION_KEYS.has(rn)
}
const lineProcessSaving = ref(false)
const bomOptions = ref<EngBomOption[]>([])
const bomSearching = ref(false)
const auth = useAuthStore()
const bomCheck = reactive({ bom_detail: false, placement: false, gerber: false })
const bomDetailViewers = reactive<Record<string, EngBomLineViewer>>({})
const bomDrawerOpen = ref(false)
const bomDetailLoading = ref(false)
const bomDetail = ref<EngBomDetail | null>(null)
let bomSearchSeq = 0

/** 以后端为准；缺省 false=暂停强制坐标/Gerber */
const REQUIRE_PLACEMENT_GERBER = computed(() => detail.value?.require_placement_gerber === true)

const dialogTitle = computed(() => (detail.value ? `订单核对 ${detail.value.so_no || ''}` : '订单核对'))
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
    return (
      bomOk &&
      a?.placement_asset_status === 'imported' &&
      a?.gerber_asset_status === 'imported'
    )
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

/** 工程核对：采购对外显示为自购 */
const MATERIAL_SOURCE_OPTIONS = [
  { value: '客供', label: '客供' },
  { value: '采购', label: '自购' },
  { value: '部分采购', label: '部分采购' },
] as const

function sourceLabel(v?: string) {
  return (
    MATERIAL_SOURCE_OPTIONS.find((o) => o.value === v)?.label ||
    SO_SOURCE_OPTIONS.find((o) => o.value === v)?.label ||
    v ||
    '—'
  )
}

function lineCodes(row: SalesOrder) {
  return (row.lines || []).map((l) => l.material_code || l.material_name || '').filter(Boolean).join(' / ') || '—'
}

function lineBoms(row: SalesOrder) {
  const lines = row.lines || []
  if (!lines.length) return '—'
  return lines.map((l) => l.bom_no || '未选定').join(' / ')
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
    if (isScanModeStation(o) && src[o.key]) {
      const mk = scanModeKey(o.key)
      const mode = String(src[mk] || '').trim().toLowerCase()
      processPanelDraft[mk] = mode === 'bind' ? 'bind' : 'single'
    }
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
  if (detail.value?.id) query.so_id = String(detail.value.id)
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
  // 兼容旧入口：改跳转机型工艺流程图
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

function draftScanMode(processKey: string): 'single' | 'bind' {
  void processPanelDraftTick.value
  const mode = String(processPanelDraft[scanModeKey(processKey)] || '').trim().toLowerCase()
  return mode === 'bind' ? 'bind' : 'single'
}

function setDraftScanMode(processKey: string, mode: 'single' | 'bind') {
  processPanelDraft[scanModeKey(processKey)] = mode
  processPanelDraftTick.value += 1
}

function setDraftProcess(processKey: string, on: boolean) {
  processPanelDraft[processKey] = on
  const mk = scanModeKey(processKey)
  if (SCAN_MODE_STATION_KEYS.has(processKey)) {
    if (on) {
      if (!processPanelDraft[mk]) processPanelDraft[mk] = 'single'
    } else {
      delete processPanelDraft[mk]
    }
  }
  processPanelDraftTick.value += 1
}

function isLineIdProcessOn(lineId: number, processKey: string) {
  void lineProcessTick.value
  if (!(lineId > 0)) return false
  return !!lineProcessById[String(lineId)]?.[processKey]
}

function lineModelFlowOk(row: EngLine) {
  void lineProcessTick.value
  const key = lineIdKey(row)
  return !!(key && modelFlowHintByLineId[key])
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
  const labels = processStationOptions.value
    .filter((o) => !!bucket[o.key])
    .map((o) => {
      const name = stripProcessPrefix(o.label, o.route_no) || o.label
      if (!isScanModeStation(o)) return name
      const mode = String(bucket[scanModeKey(o.key)] || '').trim().toLowerCase()
      return mode === 'bind' ? `${name}(绑料)` : `${name}(单码)`
    })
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
      const bucket = bucketFromModelFlow(flow) as LineProcessBucket
      lineProcessById[key] = { ...(lineProcessById[key] || {}), ...bucket }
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
  const st = String(d.status || '').trim()
  const forceBlank =
    multi &&
    (st === 'pending_eng' ||
      !!(d as { eng_confirm_partial?: boolean }).eng_confirm_partial ||
      ((d as { eng_pending_line_ids?: number[] }).eng_pending_line_ids || []).length > 0)

  for (const row of rows) {
    const key = lineIdKey(row)
    if (!key) continue
    const bucket: Record<string, boolean> = {}
    if (forceBlank) {
      for (const o of opts) bucket[o.key] = false
      lineProcessById[key] = bucket
      continue
    }
    // 只认细站勾选：行上 process_steps / 快照 line_process_steps，不再用大工序展开
    const fromLine = (row as { process_steps?: LineProcessBucket }).process_steps
    const fromSnap = savedLines[key] as LineProcessBucket | undefined
    const src =
      fromSnap && typeof fromSnap === 'object'
        ? fromSnap
        : fromLine && typeof fromLine === 'object'
          ? fromLine
          : null
    if (src) {
      for (const o of opts) {
        bucket[o.key] = src[o.key] === true
        if (isScanModeStation(o) && bucket[o.key]) {
          const mk = scanModeKey(o.key)
          const mode = String(src[mk] || '').trim().toLowerCase()
          bucket[mk] = mode === 'bind' ? 'bind' : 'single'
        }
      }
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
  const out: Record<string, LineProcessBucket> = {}
  const opts = processStationOptions.value
  for (const row of (detail.value?.lines || []) as EngLine[]) {
    const key = lineIdKey(row)
    if (!key) continue
    const bucket = lineProcessById[key] || {}
    const steps: LineProcessBucket = {}
    for (const o of opts) {
      const on = !!bucket[o.key]
      steps[o.key] = on
      if (on && isScanModeStation(o)) {
        const mode = String(bucket[scanModeKey(o.key)] || '').trim().toLowerCase()
        steps[scanModeKey(o.key)] = mode === 'bind' ? 'bind' : 'single'
      }
    }
    out[key] = steps
  }
  return out
}

function buildDraftProcessPayload(lineId: number) {
  const key = String(lineId)
  if (!key || key === '0') return null
  const opts = processStationOptions.value
  const steps: LineProcessBucket = {}
  let any = false
  for (const o of opts) {
    const on = !!processPanelDraft[o.key]
    steps[o.key] = on
    if (on) any = true
    if (on && isScanModeStation(o)) {
      const mode = String(processPanelDraft[scanModeKey(o.key)] || '').trim().toLowerCase()
      steps[scanModeKey(o.key)] = mode === 'bind' ? 'bind' : 'single'
    }
  }
  if (!any) return null
  return { key, steps }
}

async function saveProcessPanelLine() {
  const soId = detail.value?.id
  const lid = processPanelLineId.value
  if (!soId || !lid) return
  const built = buildDraftProcessPayload(lid)
  if (!built) {
    ElMessage.warning('本料号请至少勾选一道工序')
    return
  }
  lineProcessSaving.value = true
  try {
    // 先只写入当前行内存桶，再调接口；接口返回后仍只覆盖本行，杜绝串改
    lineProcessById[built.key] = { ...built.steps }
    lineProcessTick.value += 1
    syncOrderProcessStepsFromLines()
    await saveEngLineProcesses(soId, { [built.key]: built.steps })
    ElMessage.success(`已保存料号 ${processPanelLine.value?.material_code || built.key} 工序（其它料号未改）`)
    processPanelOpen.value = false
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存工序失败')
  } finally {
    lineProcessSaving.value = false
  }
}

function bomLabel(b: EngBomOption) {
  const no = b.purchase_no || ''
  const code = b.model_code || ''
  const name = b.model_name || ''
  return [no, code, name].filter(Boolean).join(' / ')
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

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const res = await fetchEngPendingOrders({
      q: keyword.value,
      scope: listScope.value,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = res.items || []
    total.value = res.total || 0
    if (listScope.value === 'pending' && !(res.total || 0) && !keyword.value.trim()) {
      listScope.value = 'retained'
      const r2 = await fetchEngPendingOrders({
        scope: 'retained',
        page: 1,
        page_size: pageSize.value,
      })
      page.value = 1
      rows.value = r2.items || []
      total.value = r2.total || 0
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载待核对订单失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function onScopeChange() {
  page.value = 1
  void load()
}

function onSearch() {
  page.value = 1
  void load()
}

function onPageChange(p: number) {
  if (!applyCurrentPage(p)) return
  void load()
}

function onPageSizeChange(size: number) {
  if (!applyPageSize(size)) return
  void load()
}

async function openDetail(id: number) {
  open.value = true
  detailLoading.value = true
  detail.value = null
  clearBomViewedMarks()
  clearLineProcessMarks()
  bomCheck.bom_detail = false
  bomCheck.placement = false
  bomCheck.gerber = false
  try {
    const d = await fetchEngPendingOrder(id)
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
    const nextQuery: Record<string, string> = {}
    for (const [k, v] of Object.entries(route.query)) {
      if (v == null) continue
      nextQuery[k] = Array.isArray(v) ? String(v[0] ?? '') : String(v)
    }
    nextQuery.so_id = String(id)
    const flowSaved = nextQuery.flow_saved === '1'
    if (flowSaved) delete nextQuery.flow_saved
    const qChanged =
      String(route.query.so_id || '') !== String(id) || flowSaved || route.query.flow_saved != null
    if (qChanged) {
      await router.replace({ path: '/engineering/order-confirm', query: nextQuery })
    }
    if (flowSaved) {
      ElMessage.success('工艺已保存，请确认后点「核对通过」')
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载订单失败')
    open.value = false
  } finally {
    detailLoading.value = false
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

/** 待工程核对：以单据状态为准（不依赖列表 tab，避免留存页打开待核单看不到「核对通过」） */
const canPrimaryConfirm = computed(() => {
  const st = String(detail.value?.status || '').trim()
  return st === 'pending_eng'
})

/**
 * 补充核对：与后端 routers/engineering 一致。
 * 首次部分核后 PMC 可能已推到 planning/executing/partial_shipped；
 * 旧白名单只认 confirmed/executing，导致「部分发货」等单只剩关闭、误以为提交坏了。
 */
const ENG_SUPPLEMENT_BLOCK = new Set([
  'draft',
  'pending_finance',
  'pending_eng',
  'void',
  'closed',
  'done',
  '',
])

const canSupplementConfirm = computed(() => {
  const d = detail.value as {
    status?: string
    eng_confirm_partial?: boolean
    eng_pending_line_ids?: number[]
    eng_confirmed_line_ids?: number[]
  } | null
  if (!d) return false
  const st = (d.status || '').trim()
  if (ENG_SUPPLEMENT_BLOCK.has(st)) return false
  if (d.eng_confirm_partial) return true
  if ((d.eng_pending_line_ids || []).length > 0) return true
  // 兜底：已有确认快照行，但当前已绑 BOM 行未全部进快照（行 id 变更/重绑常见）
  const confirmed = new Set((d.eng_confirmed_line_ids || []).map((x) => Number(x) || 0))
  if (!confirmed.size) return false
  return withBomLines.value.some((l) => {
    const id = Number((l as EngLine).id || 0)
    return id > 0 && !confirmed.has(id)
  })
})

const canShowConfirmBtn = computed(() => canPrimaryConfirm.value || canSupplementConfirm.value)

/** 已核留存且无待补行：只读；待核单即使在留存 tab 打开也可编辑提交 */
const confirmReadonly = computed(() => !canShowConfirmBtn.value)

const confirmBlockedTip = computed(() => {
  if (canShowConfirmBtn.value) return ''
  const st = String(detail.value?.status || '').trim()
  const label =
    (
      {
        pending_finance: '待财务审核',
        pending_eng: '待工程核对',
        confirmed: '已确认',
        planning: '计划中',
        executing: '执行中',
        partial_shipped: '部分发货',
        done: '已完成',
        closed: '已关闭',
        void: '已作废',
      } as Record<string, string>
    )[st] || st || '未知'
  return `当前状态「${label}」，且没有待补核的 BOM 行，只能查看，不能再点核对通过。`
})

async function onConfirm() {
  if (!detail.value?.id) return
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
    const soId = detail.value.id
    const soNo = detail.value.so_no
    ElMessage.success(
      pendingN > 0
        ? `已核对通过 ${withBomLines.value.length} 行（仍有 ${pendingN} 行待补 BOM，可稍后补充核对）`
        : '订单核对通过，BOM/工序快照已留存',
    )
    open.value = false
    await load()
    await offerNextStep(router, NextStepPresets.afterEngConfirm({ so_id: soId, q: soNo }))
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '核对失败')
  } finally {
    confirming.value = false
  }
}

watch(
  () => [route.query.so_id, route.query.flow_saved] as const,
  ([sid, saved]) => {
    const id = Number(sid)
    if (!id) return
    // 从流程图保存回来：同单也强制重载，刷新 OK
    if (saved === '1' || !open.value || detail.value?.id !== id) void openDetail(id)
  },
)

watch(bomDetailViewed, (ok) => {
  if (!ok) bomCheck.bom_detail = false
})

onMounted(() => {
  void load()
  const id = Number(route.query.so_id)
  if (id) void openDetail(id)
})

usePageReload(load)
</script>

<style scoped>
.so-source-title {
  font-weight: 600;
  font-size: 13px;
  margin: 4px 0 8px;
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
.line-process-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}
.line-scan-mode {
  display: inline-flex;
  gap: 4px;
}
.line-scan-mode-btn {
  border: 1px solid var(--el-border-color);
  background: var(--el-fill-color-blank);
  color: var(--el-text-color-regular);
  border-radius: 4px;
  padding: 2px 8px;
  font-size: 12px;
  line-height: 1.4;
  cursor: pointer;
}
.line-scan-mode-btn.active {
  border-color: var(--el-color-primary);
  color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}
.line-scan-mode-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
