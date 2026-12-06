<template>
  <ShipFlowShell
    title="批次记录"
    subtitle="发货审核请到销售出库合并确认；本页可查批次、反审与导出"
    step="pack"
    :loading="loading"
    :so-id="routeSoId"
    list-title="批次"
    :list-count="rows.length"
  >
    <template #toolbar>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <el-button size="small" @click="goSalesIssue">去销售出库</el-button>
      <el-button size="small" @click="goDelivery">去发货单</el-button>
      <el-button size="small" type="warning" plain @click="goRecon">去对账</el-button>
      <el-button size="small" :loading="loading" @click="loadRows">刷新</el-button>
    </template>

    <template #default>
        <el-form :inline="true" class="filter" @submit.prevent="onSearch" style="padding: 8px 12px 0">
          <el-form-item>
            <el-input
              ref="keywordInput"
              v-model="keyword"
              placeholder="板码 / 批次号 SH- / 订单号 / 品号"
              clearable
              size="small"
              style="width: 320px"
              @keyup.enter="onSearch"
              @clear="onClearSearch"
            />
          </el-form-item>
          <el-form-item>
            <el-select v-model="status" size="small" style="width: 140px" @change="loadRows">
              <el-option label="全部状态" value="" />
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

        <el-alert
          v-if="barcodeHint"
          :title="barcodeHint"
          :type="lookupDetail?.shipment ? 'success' : 'warning'"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
        />

        <div v-if="pendingLabelsShown.length" style="margin-bottom: 12px">
          <div style="margin-bottom: 6px; font-size: 13px">
            待打产品标签 {{ pendingLabelsShown.length }}
            <el-button link type="primary" size="small" :loading="labelsLoading" @click="loadPendingLabels">刷新</el-button>
          </div>
          <el-table :data="pendingLabelsShown" border size="small" max-height="180">
            <el-table-column prop="slip_no" label="送货单/批次" width="150" />
            <el-table-column prop="purchase_no" label="订单号" width="140" />
            <el-table-column prop="customer_name" label="客户" min-width="120" />
            <el-table-column prop="total_boxes" label="箱数" width="70" />
            <el-table-column prop="total_qty" label="数量" width="80" />
            <el-table-column v-if="canOps" label="操作" width="100">
              <template #default="{ row }">
                <el-button link type="warning" size="small" @click="goLabelIssue(row)">去出库打包</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <el-card v-if="lookupDetail?.shipment" class="detail-card" shadow="never">
          <template #header>
            <div class="detail-head">
              <span>批次 {{ lookupDetail.shipment.shipment_no }}</span>
              <el-tag size="small" :type="statusType(lookupDetail.shipment.approval_status)">
                {{ lookupDetail.shipment.status_label }}
              </el-tag>
            </div>
          </template>
          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="订单号">{{ lookupDetail.shipment.purchase_no || '—' }}</el-descriptions-item>
            <el-descriptions-item label="品号">{{ lookupDetail.shipment.product_goods_no || '—' }}</el-descriptions-item>
            <el-descriptions-item label="客户">{{ lookupDetail.shipment.customer_name || '—' }}</el-descriptions-item>
            <el-descriptions-item label="本批数量">{{ lookupDetail.batch_total }} 片</el-descriptions-item>
            <el-descriptions-item label="出库日期">{{ lookupDetail.shipment.ship_date || '—' }}</el-descriptions-item>
            <el-descriptions-item label="箱数">{{ lookupDetail.shipment.box_count || '—' }}</el-descriptions-item>
            <el-descriptions-item label="登记人">{{ lookupDetail.shipment.operator || '—' }}</el-descriptions-item>
            <el-descriptions-item label="审核人">{{ lookupDetail.shipment.approved_by || '—' }}</el-descriptions-item>
            <el-descriptions-item label="审核时间">{{ lookupDetail.shipment.approved_at || '—' }}</el-descriptions-item>
            <el-descriptions-item v-if="lookupDetail.scan?.barcode" label="当前板码" :span="3">
              {{ lookupDetail.scan.barcode }}
              <span class="muted">（入库 {{ lookupDetail.scan.scanned_at || '—' }} · {{ lookupDetail.scan.operator || '—' }}）</span>
            </el-descriptions-item>
            <el-descriptions-item v-if="lookupDetail.shipment.remark" label="备注" :span="3">
              {{ lookupDetail.shipment.remark }}
            </el-descriptions-item>
          </el-descriptions>
          <div class="detail-actions">
            <el-button type="primary" link @click="openDetail(lookupDetail.shipment!)">查看同批板码</el-button>
            <el-button type="primary" link :loading="exportingId === lookupDetail.shipment.id" @click="onExport(lookupDetail.shipment!)">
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
        </el-card>

        <el-table
          :data="rows"
          border
          stripe
          v-loading="loading"
          :row-class-name="rowClassName"
          empty-text="还没有出库批次记录"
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
          <el-table-column v-if="canOps" label="操作" width="280" align="center" fixed="right">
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
  fetchPendingShipLabels,
  fetchShipmentRecordBarcodes,
  fetchShipmentRecords,
  lookupShipmentRecord,
  reverseApproveShipment,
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
  { key: 'shipment_no', label: '批次号', prop: 'shipment_no', width: 170 },
  { key: 'purchase_no', label: '订单号', prop: 'purchase_no', width: 140, tooltip: true },
  { key: 'product_goods_no', label: '品号', prop: 'product_goods_no', width: 130, tooltip: true },
  { key: 'product_goods_name', label: '品名', prop: 'product_goods_name', width: 120, tooltip: true },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 100, tooltip: true },
  { key: 'qty', label: '数量', prop: 'qty', width: 80, align: 'right' },
  { key: 'ship_date', label: '出库日期', prop: 'ship_date', width: 110 },
  { key: 'status', label: '状态', width: 90, align: 'center' },
  { key: 'operator', label: '登记人', prop: 'operator', width: 100, tooltip: true },
  { key: 'approved_by', label: '审核人', prop: 'approved_by', width: 100, tooltip: true },
  { key: 'created_at', label: '创建时间', prop: 'created_at', width: 170, tooltip: true },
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
const pendingLabels = ref<PendingShipLabelJob[]>([])
const highlightId = ref<number | null>(null)
const barcodeHint = ref('')
const matchedBarcode = ref('')
const lookupDetail = ref<ShipmentRecordLookup | null>(null)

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
  if (!code || code.toUpperCase().startsWith('SH-')) return false
  return !lookupDetail.value?.shipment
})

function statusType(st?: string) {
  const v = (st || '').trim()
  if (v === 'pending') return 'warning'
  return 'success'
}

function handoffKeyword() {
  const fromLookup = (lookupDetail.value?.shipment?.purchase_no || '').trim()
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
    barcodeHint.value = data.barcode_hint || ''
    matchedBarcode.value = data.matched_barcode || ''
    if (data.barcode_hint && !lookupDetail.value) {
      lookupDetail.value = null
    }
    void loadPendingLabels()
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
  await syncRouteFromInput()
  await loadRows()
}

async function onSearch() {
  await syncRouteFromInput()
  const q = keyword.value.trim()
  lookupDetail.value = null
  if (q && !q.toUpperCase().startsWith('SH-') && q.length >= 5) {
    lookupBusy.value = true
    try {
      lookupDetail.value = await lookupShipmentRecord(q)
      matchedBarcode.value = lookupDetail.value.scan?.barcode || q
      barcodeHint.value =
        lookupDetail.value.message ||
        (lookupDetail.value.shipment
          ? `板码 ${matchedBarcode.value} 在批次 ${lookupDetail.value.shipment.shipment_no}`
          : `板码 ${matchedBarcode.value} 已入库，尚未出库`)
      if (lookupDetail.value.shipment) {
        highlightId.value = lookupDetail.value.shipment.id
      }
    } catch {
      /* 按列表关键词继续查 */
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
.hint {
  margin: 4px 0 0;
  color: var(--erp-text-muted);
  font-size: 13px;
}
.filter {
  margin-bottom: 12px;
}
.muted {
  color: var(--erp-text-muted);
  font-size: 12px;
}
.detail-card {
  margin-bottom: 12px;
}
.detail-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
}
.detail-actions {
  margin-top: 12px;
}
.drawer-meta {
  margin: 0 0 12px;
  color: var(--erp-text-muted);
  font-size: 13px;
}
:deep(.hit-row) {
  --el-table-tr-bg-color: #f0f9eb;
}
</style>
