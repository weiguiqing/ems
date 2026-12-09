<template>
  <ShipFlowShell
    title="批次记录"
    subtitle="查板码 / JL-箱号 / 订单 / 料号；先看包装箱，点行看箱内条码"
    step="pack"
    :loading="loading"
    :so-id="routeSoId"
    list-title="包装箱"
    :list-count="packBoxes.length"
  >
    <template #toolbar>
      <el-button size="small" type="primary" plain title="调整出库批次列显隐/顺序/宽度" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <el-button size="small" @click="goSalesIssue">去销售出库</el-button>
      <el-button size="small" @click="goDelivery">去发货单</el-button>
      <el-button size="small" type="warning" plain @click="goRecon">去对账</el-button>
      <el-button size="small" :loading="loading" @click="loadRows">刷新</el-button>
    </template>

    <template #default>
      <el-form :inline="true" class="filter" @submit.prevent="onSearch">
        <el-form-item>
          <el-input
            ref="keywordInput"
            v-model="keyword"
            placeholder="板码 / 箱号 JL- / 批次 SH- / 订单号 / 料号"
            clearable
            size="small"
            style="width: 360px"
            @keyup.enter="onSearch"
            @clear="onClearSearch"
          />
        </el-form-item>
        <el-form-item>
          <el-select v-model="status" size="small" style="width: 130px" @change="loadRows">
            <el-option label="全部出库状态" value="" />
            <el-option label="待审核" value="pending" />
            <el-option label="已出库" value="approved" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" size="small" :loading="loading || lookupBusy" @click="onSearch">查询</el-button>
          <el-button
            type="danger"
            plain
            size="small"
            :loading="deletingScan"
            :disabled="!canDeleteScan"
            @click="onDeleteScan"
          >
            删除该板码
          </el-button>
        </el-form-item>
      </el-form>

      <div v-if="summaryBits.length" class="summary-strip">
        <span v-for="(b, i) in summaryBits" :key="i" class="summary-bit" :class="{ warn: b.warn }">
          {{ b.text }}
        </span>
      </div>

      <el-alert
        v-if="barcodeHint"
        :title="barcodeHint"
        :type="lookupDetail?.shipment ? 'success' : 'info'"
        show-icon
        :closable="true"
        class="hint-alert"
        @close="barcodeHint = ''"
      />

      <div v-if="pendingLabelsShown.length" class="pending-block">
        <div class="sec-label">
          待打产品标签 {{ pendingLabelsShown.length }}
          <el-button link type="primary" size="small" :loading="labelsLoading" @click="loadPendingLabels">刷新</el-button>
        </div>
        <el-table :data="pendingLabelsShown" border size="small" max-height="160" class="fit-table">
          <el-table-column prop="slip_no" label="送货单/批次" min-width="140" show-overflow-tooltip />
          <el-table-column prop="purchase_no" label="订单号" min-width="120" show-overflow-tooltip />
          <el-table-column prop="customer_name" label="客户" min-width="100" show-overflow-tooltip />
          <el-table-column prop="total_boxes" label="箱数" width="64" align="right" />
          <el-table-column prop="total_qty" label="数量" width="72" align="right" />
          <el-table-column v-if="canOps" label="操作" width="100" align="center" fixed="right">
            <template #default="{ row }">
              <el-button link type="warning" size="small" @click="goLabelIssue(row)">去出库打包</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="sec-label">
        包装箱
        <span class="sec-count">{{ packBoxes.length }}</span>
        <span class="sec-tip">点行或「明细」查看箱内条码</span>
      </div>
      <el-table
        :data="packBoxes"
        border
        stripe
        size="small"
        v-loading="packLoading"
        class="fit-table pack-table"
        :row-class-name="packRowClassName"
        empty-text="输入订单号 / 料号 / 箱号查询包装箱"
        max-height="420"
        @row-click="onPackRowClick"
      >
        <el-table-column prop="box_no" label="箱号" min-width="168" show-overflow-tooltip>
          <template #default="{ row }">
            <el-button link type="primary" @click.stop="openBoxLookup(row.box_no)">{{ row.box_no }}</el-button>
          </template>
        </el-table-column>
        <el-table-column prop="purchase_no" label="订单号" min-width="120" show-overflow-tooltip />
        <el-table-column prop="goods_no" label="料号" min-width="110" show-overflow-tooltip />
        <el-table-column prop="goods_name" label="品名" min-width="100" show-overflow-tooltip />
        <el-table-column label="数量" width="88" align="right">
          <template #default="{ row }">
            {{ row.qty }}{{ row.qty_target ? ` / ${row.qty_target}` : '' }}
          </template>
        </el-table-column>
        <el-table-column label="状态" width="88" align="center">
          <template #default="{ row }">
            <el-tag size="small" :type="packStatusType(row.status)">{{ packStatusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="72" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click.stop="openBoxLookup(row.box_no)">明细</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="ship-sec">
        <button type="button" class="sec-label ship-toggle" @click="shipExpanded = !shipExpanded">
          出库批次
          <span class="sec-count">{{ rows.length }}</span>
          <span class="sec-tip">{{ shipExpanded ? '收起' : '展开' }}</span>
        </button>
        <el-table
          v-show="shipExpanded"
          :data="rows"
          border
          stripe
          size="small"
          v-loading="loading"
          class="fit-table"
          :row-class-name="rowClassName"
          empty-text="暂无出库批次（已包装未出库请看上方包装箱）"
          max-height="360"
        >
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
              <el-tag v-if="col.key === 'status'" size="small" :type="statusType(row.approval_status)">
                {{ row.status_label }}
              </el-tag>
              <span v-else>{{ col.prop ? row[col.prop as keyof ShipmentRecordRow] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="220" align="center" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openDetail(row)">同批板码</el-button>
              <el-button link type="primary" size="small" :loading="exportingId === row.id" @click="onExport(row)">
                导出
              </el-button>
              <el-button
                v-if="row.approval_status === 'pending'"
                link
                type="warning"
                size="small"
                @click="goSalesIssueApprove"
              >
                去审核
              </el-button>
              <el-button
                v-if="canApproveShip && row.approval_status === 'approved'"
                link
                type="danger"
                size="small"
                :loading="approvingId === row.id"
                @click="onReverseApprove(row)"
              >
                反审
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </template>

    <template #extra>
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

      <el-drawer v-model="boxDrawerOpen" :title="boxDrawerTitle" size="640px" destroy-on-close>
        <div v-loading="lookupBusy" class="box-drawer">
          <template v-if="lookupDetail?.box">
            <div class="box-meta-row">
              <el-tag size="small" type="info">
                {{ lookupDetail.box.pack_status_label || lookupDetail.box.status_label || '包装' }}
              </el-tag>
              <span v-if="lookupDetail.box.shipment_no" class="muted">
                出库批次 {{ lookupDetail.box.shipment_no }}
              </span>
            </div>
            <el-descriptions :column="2" border size="small" class="box-desc">
              <el-descriptions-item label="箱号">{{ lookupDetail.box.box_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="订单号">{{ lookupDetail.box.purchase_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="料号">{{ lookupDetail.box.goods_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="品名">{{ lookupDetail.box.goods_name || '—' }}</el-descriptions-item>
              <el-descriptions-item label="客户">
                {{ lookupDetail.box.customer_code || lookupDetail.box.customer_name || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="箱内数量">
                {{ lookupDetail.box.barcode_count ?? lookupDetail.box.qty ?? lookupDetail.batch_total ?? 0 }}
                <span v-if="lookupDetail.box.qty_target"> / {{ lookupDetail.box.qty_target }}</span>
              </el-descriptions-item>
              <el-descriptions-item
                v-if="lookupDetail.box.matched_barcode || lookupDetail.scan?.barcode"
                label="命中板码"
                :span="2"
              >
                {{ lookupDetail.box.matched_barcode || lookupDetail.scan?.barcode }}
              </el-descriptions-item>
            </el-descriptions>

            <div class="drawer-sec-title">箱内条码 {{ lookupBoxBarcodes.length }}</div>
            <el-table :data="lookupBoxBarcodes" border size="small" max-height="52vh" empty-text="本箱暂无条码">
              <el-table-column type="index" label="#" width="48" />
              <el-table-column prop="barcode" label="板码" min-width="180" show-overflow-tooltip />
              <el-table-column prop="operator" label="操作人" width="90" show-overflow-tooltip />
              <el-table-column prop="scanned_at" label="时间" width="150" show-overflow-tooltip />
            </el-table>

            <div v-if="lookupDetail.shipment" class="drawer-ship-actions">
              <el-button type="primary" link @click="openDetail(lookupDetail.shipment!)">查看同批板码</el-button>
              <el-button
                type="primary"
                link
                :loading="exportingId === lookupDetail.shipment.id"
                @click="onExport(lookupDetail.shipment!)"
              >
                导出板码 Excel
              </el-button>
              <el-button
                v-if="lookupDetail.shipment.approval_status === 'pending'"
                type="warning"
                link
                @click="goSalesIssueApprove"
              >
                去销售出库审核
              </el-button>
              <el-button
                v-if="canApproveShip && lookupDetail.shipment.approval_status === 'approved'"
                type="danger"
                link
                :loading="approvingId === lookupDetail.shipment.id"
                @click="onReverseApprove(lookupDetail.shipment!)"
              >
                反审确认
              </el-button>
            </div>
          </template>
          <template v-else-if="lookupDetail?.shipment">
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item label="批次号">{{ lookupDetail.shipment.shipment_no }}</el-descriptions-item>
              <el-descriptions-item label="状态">
                <el-tag size="small" :type="statusType(lookupDetail.shipment.approval_status)">
                  {{ lookupDetail.shipment.status_label }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="订单号">{{ lookupDetail.shipment.purchase_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="品号">{{ lookupDetail.shipment.product_goods_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="客户">{{ lookupDetail.shipment.customer_name || '—' }}</el-descriptions-item>
              <el-descriptions-item label="本批数量">{{ lookupDetail.batch_total }} 片</el-descriptions-item>
            </el-descriptions>
            <div class="drawer-ship-actions">
              <el-button type="primary" link @click="openDetail(lookupDetail.shipment!)">查看同批板码</el-button>
            </div>
          </template>
          <p v-else class="muted">未找到包装箱明细</p>
        </div>
      </el-drawer>

      <el-drawer v-model="drawerOpen" :title="drawerTitle" size="720px" destroy-on-close>
        <div v-loading="drawerLoading">
          <p v-if="drawerShipment" class="drawer-meta">
            {{ drawerShipment.purchase_no }} · {{ drawerShipment.product_goods_no }} · 共 {{ drawerTotal }} 片
          </p>
          <el-table :data="drawerBarcodes" border stripe max-height="70vh" size="small">
            <el-table-column type="index" label="#" width="50" />
            <el-table-column prop="barcode" label="板码" min-width="180" show-overflow-tooltip />
            <el-table-column prop="operator" label="入库人" width="90" show-overflow-tooltip />
            <el-table-column prop="scanned_at" label="入库时间" width="150" show-overflow-tooltip />
            <el-table-column prop="shipped_at" label="出库时间" width="150" show-overflow-tooltip />
          </el-table>
        </div>
      </el-drawer>
    </template>
  </ShipFlowShell>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { fetchSalesIssues } from '@/api/shipping'
import {
  deleteInboundScan,
  exportShipmentRecordBlob,
  fetchPackBoxRecords,
  fetchPendingShipLabels,
  fetchShipmentRecordBarcodes,
  fetchShipmentRecords,
  lookupShipmentRecord,
  reverseApproveShipment,
  type PackBoxInfo,
  type PendingShipLabelJob,
  type ShipmentRecordLookup,
  type ShipmentRecordRow,
} from '@/api/packing'
import { isShipApprover } from '@/auth/access'
import ShipFlowShell from '@/components/shipping/ShipFlowShell.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { useAuthStore } from '@/stores/auth'
const { canOps } = usePagePerms('ship-delivery')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'shipment_no', label: '批次号', prop: 'shipment_no', width: 160 },
  { key: 'purchase_no', label: '订单号', prop: 'purchase_no', width: 130, tooltip: true },
  { key: 'product_goods_no', label: '品号', prop: 'product_goods_no', width: 120, tooltip: true },
  { key: 'product_goods_name', label: '品名', prop: 'product_goods_name', width: 110, tooltip: true },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 90, tooltip: true },
  { key: 'qty', label: '数量', prop: 'qty', width: 72, align: 'right' },
  { key: 'ship_date', label: '出库日期', prop: 'ship_date', width: 100 },
  { key: 'status', label: '状态', width: 80, align: 'center' },
  { key: 'operator', label: '登记人', prop: 'operator', width: 90, tooltip: true },
  { key: 'approved_by', label: '审核人', prop: 'approved_by', width: 90, tooltip: true },
  { key: 'created_at', label: '创建时间', prop: 'created_at', width: 150, tooltip: true },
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
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'warehouse.shipment-records',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const canApproveShip = computed(() => isShipApprover(auth.user))
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const loading = ref(false)
const packLoading = ref(false)
const labelsLoading = ref(false)
const lookupBusy = ref(false)
const deletingScan = ref(false)
const exportingId = ref<number | null>(null)
const approvingId = ref<number | null>(null)
const { q: keyword, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id'],
    seedFromSoId: true,
  })
const status = ref(String(route.query.status || ''))
const rows = ref<ShipmentRecordRow[]>([])
const packBoxes = ref<PackBoxInfo[]>([])
const pendingLabels = ref<PendingShipLabelJob[]>([])
const highlightId = ref<number | null>(null)
const selectedBoxNo = ref('')
const barcodeHint = ref('')
const matchedBarcode = ref('')
const lookupDetail = ref<ShipmentRecordLookup | null>(null)
const shipExpanded = ref(false)
const boxDrawerOpen = ref(false)

const summaryBits = computed(() => {
  const bits: Array<{ text: string; warn?: boolean }> = []
  if (packBoxes.value.length) bits.push({ text: `包装箱 ${packBoxes.value.length}` })
  if (rows.value.length) bits.push({ text: `出库批次 ${rows.value.length}` })
  else if (keyword.value.trim() && packBoxes.value.length) {
    bits.push({ text: '尚未出库', warn: true })
  }
  if (matchedBarcode.value) bits.push({ text: `命中板码 ${matchedBarcode.value}` })
  return bits
})

const boxDrawerTitle = computed(() => {
  const no = lookupDetail.value?.box?.box_no || selectedBoxNo.value
  if (no) return `包装箱 ${no}`
  if (lookupDetail.value?.shipment?.shipment_no) return `批次 ${lookupDetail.value.shipment.shipment_no}`
  return '明细'
})

const pendingLabelsShown = computed(() => {
  const k = keyword.value.trim().toLowerCase()
  let list = pendingLabels.value
  if (k) {
    const hit = list.filter(
      (r) =>
        (r.purchase_no || '').toLowerCase().includes(k) ||
        (r.slip_no || '').toLowerCase().includes(k) ||
        (r.customer_name || '').toLowerCase().includes(k),
    )
    if (hit.length) list = hit
  }
  return list
})

async function loadPendingLabels() {
  labelsLoading.value = true
  try {
    pendingLabels.value = (await fetchPendingShipLabels(100)).items || []
  } catch {
    pendingLabels.value = []
  } finally {
    labelsLoading.value = false
  }
}

async function goLabelIssue(row: PendingShipLabelJob) {
  const q = (row.purchase_no || keyword.value || String(route.query.q || '')).trim()
  const query: Record<string, string> = { pack: '1' }
  if (q) query.q = q
  if (routeSoId.value) query.so_id = String(routeSoId.value)
  await router.push({ path: '/shipping/issues', query })
}

const drawerOpen = ref(false)
const drawerLoading = ref(false)
const drawerTitle = ref('')
const drawerShipment = ref<ShipmentRecordRow | null>(null)
const drawerBarcodes = ref<ShipmentRecordLookup['batch_barcodes']>([])
const drawerTotal = ref(0)

const canDeleteScan = computed(() => {
  const code = matchedBarcode.value.trim() || keyword.value.trim()
  if (!code || code.toUpperCase().startsWith('SH-') || code.toUpperCase().startsWith('JL-')) return false
  return !lookupDetail.value?.shipment && !lookupDetail.value?.box
})

const lookupBoxBarcodes = computed(() => {
  const box = lookupDetail.value?.box
  if (box?.barcodes?.length) return box.barcodes
  if (lookupDetail.value?.lookup_type === 'box_no') return lookupDetail.value.batch_barcodes || []
  return box ? lookupDetail.value?.batch_barcodes || [] : []
})

function statusType(st?: string) {
  const v = (st || '').trim()
  if (v === 'pending') return 'warning'
  return 'success'
}

function packStatusLabel(st?: string) {
  const v = (st || '').trim()
  if (v === 'open') return '装箱中'
  if (v === 'sealed') return '已封箱'
  if (v === 'awaiting') return '待出库'
  if (v === 'shipped') return '已出库'
  return v || '—'
}

function packStatusType(st?: string) {
  const v = (st || '').trim()
  if (v === 'open') return 'warning'
  if (v === 'sealed' || v === 'awaiting') return 'success'
  if (v === 'shipped') return 'info'
  return ''
}

function handoffKeyword() {
  const fromLookup = (lookupDetail.value?.shipment?.purchase_no || lookupDetail.value?.box?.purchase_no || '').trim()
  const fromKw = keyword.value.trim()
  if (fromLookup) return fromLookup
  if (fromKw && !fromKw.toUpperCase().startsWith('SH-') && fromKw.length < 40) return fromKw
  return fromKw
}

async function goSalesIssue() {
  const q = handoffKeyword()
  if (q) {
    try {
      const { items } = await fetchSalesIssues({ q })
      const hit = (items || []).find((x) => x.status !== 'void')
      if (hit) {
        await router.push({
          path: '/shipping/issues',
          query: {
            id: String(hit.id),
            q,
            pack: '1',
            ...(hit.so_id ? { so_id: String(hit.so_id) } : {}),
          },
        })
        return
      }
    } catch {
      /* fall through */
    }
  }
  const soId = Number(route.query.so_id || 0)
  await router.push({
    path: '/shipping/issues',
    query: {
      pack: '1',
      ...(q ? { q } : {}),
      ...(soId > 0 ? { so_id: String(soId) } : {}),
    },
  })
}

function goSalesIssueApprove() {
  void router.push({ path: '/shipping/issues', query: { pending_approve: '1' } })
}

async function goDelivery() {
  const q = handoffKeyword()
  const soId = Number(route.query.so_id || 0)
  if (q) {
    try {
      const { fetchDeliveries } = await import('@/api/shipping')
      const { items } = await fetchDeliveries()
      const hit = (items || []).find(
        (x) =>
          x.status !== 'void' &&
          (`${x.delivery_no} ${x.issue_no} ${x.so_no || ''}`.toLowerCase().includes(q.toLowerCase()) ||
            (soId > 0 && Number(x.so_id || 0) === soId)),
      )
      if (hit) {
        await router.push({
          path: '/shipping/deliveries',
          query: {
            id: String(hit.id),
            q: hit.delivery_no || q,
            ...(hit.so_id || soId > 0 ? { so_id: String(hit.so_id || soId) } : {}),
          },
        })
        return
      }
    } catch {
      /* fall through */
    }
  }
  await router.push({
    path: '/shipping/deliveries',
    query: {
      ...(q ? { q } : {}),
      ...(soId > 0 ? { so_id: String(soId) } : {}),
    },
  })
}

function goRecon() {
  const soNo = handoffKeyword()
  const soId = Number(route.query.so_id || 0)
  const parts = [
    soNo && !soNo.toUpperCase().startsWith('SH-') ? `so_no=${encodeURIComponent(soNo)}` : '',
    soId > 0 ? `so_id=${soId}` : '',
  ].filter(Boolean)
  void router.push(parts.length ? `/finance/so-recon?${parts.join('&')}` : '/finance/so-recon')
}

function rowClassName({ row }: { row: ShipmentRecordRow }) {
  return highlightId.value && row.id === highlightId.value ? 'hit-row' : ''
}

function packRowClassName({ row }: { row: PackBoxInfo }) {
  return selectedBoxNo.value && row.box_no === selectedBoxNo.value ? 'hit-row' : ''
}

function onPackRowClick(row: PackBoxInfo) {
  void openBoxLookup(row.box_no)
}

function applyLookupResult(data: ShipmentRecordLookup, q: string) {
  lookupDetail.value = data
  const up = q.toUpperCase()
  matchedBarcode.value =
    data.scan?.barcode ||
    data.box?.matched_barcode ||
    (up.startsWith('JL-') || up.startsWith('BX-') || up.startsWith('SH-') ? '' : q)
  barcodeHint.value =
    data.message ||
    (data.box
      ? `箱号 ${data.box.box_no} · 订单 ${data.box.purchase_no || '—'} · 料号 ${data.box.goods_no || '—'}`
      : data.shipment
        ? `板码 ${matchedBarcode.value} 在批次 ${data.shipment.shipment_no}`
        : matchedBarcode.value
          ? `板码 ${matchedBarcode.value} 已入库，尚未出库`
          : '')
  if (data.shipment) {
    highlightId.value = data.shipment.id
    shipExpanded.value = true
  }
  if (data.box?.box_no) {
    selectedBoxNo.value = data.box.box_no
    boxDrawerOpen.value = true
  } else if (data.shipment) {
    boxDrawerOpen.value = true
  }
}

async function loadPackBoxes() {
  const kw = keyword.value.trim()
  if (!kw) {
    packBoxes.value = []
    return
  }
  packLoading.value = true
  try {
    const data = await fetchPackBoxRecords({ keyword: kw, limit: 300 })
    packBoxes.value = data.items || []
    if (!barcodeHint.value && data.barcode_hint) {
      barcodeHint.value = data.barcode_hint
    }
    if (!matchedBarcode.value && data.matched_barcode) {
      matchedBarcode.value = data.matched_barcode
    }
  } catch {
    packBoxes.value = []
  } finally {
    packLoading.value = false
  }
}

async function loadRows() {
  await ensureInitialSeed()
  loading.value = true
  try {
    const data = await fetchShipmentRecords({
      keyword: keyword.value.trim(),
      status: status.value,
      limit: 300,
    })
    rows.value = data.items || []
    highlightId.value = data.highlight_id ?? null
    if (!lookupDetail.value) {
      barcodeHint.value = data.barcode_hint || ''
      matchedBarcode.value = data.matched_barcode || ''
    }
    void loadPendingLabels()
    await loadPackBoxes()
    if (!lookupDetail.value && !rows.value.length && packBoxes.value.length) {
      barcodeHint.value = `命中 ${packBoxes.value.length} 个包装箱（尚未出库也可查）`
      shipExpanded.value = false
    } else if (rows.value.length) {
      shipExpanded.value = true
    }
  } catch (e) {
    rows.value = []
    ElMessage.error(e instanceof Error ? e.message : '加载批次记录失败')
  } finally {
    loading.value = false
  }
}

async function onClearSearch() {
  keyword.value = ''
  lookupDetail.value = null
  matchedBarcode.value = ''
  barcodeHint.value = ''
  packBoxes.value = []
  selectedBoxNo.value = ''
  boxDrawerOpen.value = false
  shipExpanded.value = false
  await syncRouteFromInput()
  await loadRows()
}

async function openBoxLookup(boxNo: string) {
  const no = (boxNo || '').trim()
  if (!no) return
  selectedBoxNo.value = no
  boxDrawerOpen.value = true
  lookupBusy.value = true
  try {
    const data = await lookupShipmentRecord(no)
    applyLookupResult(data, no)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '查箱失败')
  } finally {
    lookupBusy.value = false
  }
}

async function onSearch() {
  await syncRouteFromInput()
  const q = keyword.value.trim()
  const up = q.toUpperCase()
  lookupDetail.value = null
  selectedBoxNo.value = ''
  boxDrawerOpen.value = false
  const looksExact =
    !!q &&
    (up.startsWith('SH-') ||
      up.startsWith('JL-') ||
      up.startsWith('BX-') ||
      q.length >= 12)
  if (looksExact) {
    lookupBusy.value = true
    try {
      const data = await lookupShipmentRecord(q)
      applyLookupResult(data, q)
    } catch (e) {
      /* 料号/订单走包装箱列表，不打断 */
      if (up.startsWith('JL-') || up.startsWith('BX-') || up.startsWith('SH-')) {
        barcodeHint.value = e instanceof Error ? e.message : '未找到'
      }
    } finally {
      lookupBusy.value = false
    }
  }
  await loadRows()
}

async function openDetail(row: ShipmentRecordRow) {
  drawerOpen.value = true
  drawerTitle.value = `批次 ${row.shipment_no} · 同批板码`
  drawerShipment.value = row
  drawerLoading.value = true
  drawerBarcodes.value = []
  drawerTotal.value = 0
  try {
    const data = await fetchShipmentRecordBarcodes(row.id)
    drawerShipment.value = data.shipment
    drawerBarcodes.value = data.items || []
    drawerTotal.value = data.total || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载板码失败')
  } finally {
    drawerLoading.value = false
  }
}

async function onExport(row: ShipmentRecordRow) {
  exportingId.value = row.id
  try {
    const { blob, filename } = await exportShipmentRecordBlob(row.id)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    exportingId.value = null
  }
}

async function onReverseApprove(row: ShipmentRecordRow) {
  try {
    await ElMessageBox.confirm(
      `反审批次 ${row.shipment_no} 后回到待审核，不再计入已发货。`,
      '反审发货确认',
      { type: 'warning', confirmButtonText: '反审', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  approvingId.value = row.id
  try {
    const res = await reverseApproveShipment({ shipment_id: row.id })
    ElMessage.success(res.message || '已反审')
    await loadRows()
    if (lookupDetail.value?.shipment?.id === row.id) {
      lookupDetail.value = await lookupShipmentRecord(
        lookupDetail.value.scan?.barcode || row.shipment_no,
      )
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    approvingId.value = null
  }
}

async function onDeleteScan() {
  const code = matchedBarcode.value.trim() || keyword.value.trim()
  if (!code) {
    ElMessage.warning('请先在搜索框填入或扫入要删的板码')
    return
  }
  try {
    await ElMessageBox.confirm(
      `删除板码 ${code} 的入库记录？仅适用于尚未出库的板码。产线过站记录不动。`,
      '删除该板码',
      { type: 'warning', confirmButtonText: '删除入库', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deletingScan.value = true
  try {
    const data = await deleteInboundScan(code)
    ElMessage.success(`已删除 ${data.barcode}`)
    keyword.value = ''
    lookupDetail.value = null
    matchedBarcode.value = ''
    barcodeHint.value = ''
    selectedBoxNo.value = ''
    boxDrawerOpen.value = false
    await loadRows()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    deletingScan.value = false
  }
}

async function syncFromRoute() {
  if (isSyncingFromInput()) return
  await seedFromRoute()
  if (keyword.value.trim()) {
    await onSearch()
    return
  }
  await loadRows()
}

watch(
  () => [route.query.q, route.query.so_id, route.query.status],
  () => {
    const st = String(route.query.status || '')
    if (st !== status.value) status.value = st
    void syncFromRoute()
  },
)

onMounted(() => {
  const st = String(route.query.status || '')
  if (st) status.value = st
  void syncFromRoute()
})
</script>

<style scoped>
.filter {
  margin-bottom: 8px;
  padding: 4px 4px 0;
}
.summary-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.summary-bit {
  font-size: 12px;
  color: var(--erp-text-muted, #6b7280);
  background: #f3f4f6;
  padding: 2px 8px;
  border-radius: 4px;
}
.summary-bit.warn {
  color: #b45309;
  background: #fff7ed;
}
.hint-alert {
  margin-bottom: 10px;
}
.pending-block {
  margin-bottom: 12px;
}
.sec-label {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 4px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--erp-text, #1f2937);
}
.sec-count {
  font-weight: 500;
  color: var(--erp-text-muted, #6b7280);
}
.sec-tip {
  font-weight: 400;
  font-size: 12px;
  color: var(--erp-text-muted, #6b7280);
}
.ship-sec {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--erp-border, #e5e7eb);
}
.ship-toggle {
  border: 0;
  background: transparent;
  padding: 0;
  cursor: pointer;
  width: 100%;
  text-align: left;
}
.ship-toggle:hover .sec-tip {
  color: var(--el-color-primary);
}
.fit-table {
  width: 100%;
}
.fit-table :deep(.el-table__body-wrapper),
.fit-table :deep(.el-scrollbar__bar.is-horizontal) {
  max-height: none;
}
.pack-table {
  cursor: pointer;
}
.muted {
  color: var(--erp-text-muted, #6b7280);
  font-size: 12px;
}
.box-drawer {
  min-height: 120px;
}
.box-meta-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.box-desc {
  margin-bottom: 12px;
}
.drawer-sec-title {
  margin: 4px 0 8px;
  font-size: 13px;
  font-weight: 600;
}
.drawer-ship-actions {
  margin-top: 14px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
}
.drawer-meta {
  margin: 0 0 12px;
  color: var(--erp-text-muted, #6b7280);
  font-size: 13px;
}
:deep(.hit-row) {
  --el-table-tr-bg-color: #eff6ff;
}
</style>
