<template>
  <ShipFlowShell
    title="发货单"
    subtitle="出库后生成草稿送货单 → 确认 → 按模板预览打印"
    step="delivery"
    :loading="loading"
    :so-id="routeSoId"
    ready-title="可生成送货单"
    :ready-count="readyShown.length"
    list-title="发货单"
    :list-count="rowsShown.length"
    :stats="deliveryStats"
  >
    <template #toolbar>
      <el-input
        v-model="q"
        clearable
        size="small"
        placeholder="发货单/出库单/订单"
        style="width: 200px"
        @keyup.enter="onSearch"
        @clear="onClearSearch"
      />
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <el-button size="small" @click="onSearch">查询</el-button>
      <el-button size="small" @click="load">刷新</el-button>
    </template>

    <template v-if="readyShown.length" #ready>
      <el-table :data="readyShown" border size="small" max-height="220">
        <el-table-column label="来源" width="90">
          <template #default="{ row }">
            {{ row.source === 'ship_plan' ? '发货计划' : '出库单' }}
          </template>
        </el-table-column>
        <el-table-column label="单号" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.source === 'ship_plan' ? row.ship_plan_no || '—' : row.issue_no || '—' }}
          </template>
        </el-table-column>
        <el-table-column prop="so_no" label="订单" width="140" show-overflow-tooltip />
        <el-table-column label="客户" width="140" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.customer_code || row.customer_name || '—' }}
          </template>
        </el-table-column>
        <el-table-column prop="material_code" label="料号" min-width="110" show-overflow-tooltip />
        <el-table-column prop="qty" label="数量" width="80" align="right" />
        <el-table-column v-if="canOps" label="操作" width="110">
          <template #default="{ row }">
            <el-button link type="primary" @click="onCreate(row)">生成草稿</el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <el-table
      :data="rowsShown"
      border
      stripe
      size="small"
      :height="deliveryTableHeight"
      highlight-current-row
      @row-click="openDoc"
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
          <el-tag v-if="col.key === 'status'" :type="statusTag(row.status)" size="small" effect="plain">
            {{ statusLabel(row.status) }}
          </el-tag>
          <span v-else-if="col.key === 'lines_summary'">
            {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') }}
          </span>
          <span v-else>{{ col.prop ? row[col.prop as keyof DeliveryNote] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="72">
        <template #default="{ row }">
          <el-button link type="primary" @click.stop="openDoc(row)">打开</el-button>
        </template>
      </el-table-column>
    </el-table>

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
      <template v-if="current">
        <el-form label-width="80px" size="small">
          <el-form-item label="发货单号">
            <span>{{ current.delivery_no }}</span>
            <el-tag size="small" style="margin-left: 8px" :type="statusTag(current.status)">
              {{ statusLabel(current.status) }}
            </el-tag>
          </el-form-item>
          <el-form-item label="客户"><span>{{ current.customer_name || '—' }}</span></el-form-item>
          <el-form-item label="销售订单"><span>{{ current.so_no || '—' }}</span></el-form-item>
          <el-form-item label="出库单"><span>{{ current.issue_no || '—' }}</span></el-form-item>
          <el-form-item label="发货日">
            <el-input v-model="form.ship_date" :disabled="!isDraft" placeholder="YYYY-MM-DD" style="width: 180px" />
          </el-form-item>
          <el-form-item label="承运">
            <el-input v-model="form.carrier" :disabled="!isDraft" placeholder="物流公司" />
          </el-form-item>
          <el-form-item label="运单号">
            <el-input v-model="form.tracking_no" :disabled="!isDraft" placeholder="运单号" />
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="form.remark" :disabled="!isDraft" type="textarea" :rows="2" />
          </el-form-item>
        </el-form>
        <div style="margin: 8px 0 6px; font-size: 13px; font-weight: 600">送货明细</div>
        <el-table :data="current.lines || []" border size="small" max-height="280">
          <el-table-column type="index" label="序号" width="52" />
          <el-table-column prop="purchase_no" label="客户订单号" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.purchase_no || current?.so_no || '—' }}</template>
          </el-table-column>
          <el-table-column prop="material_code" label="客户料号" min-width="120" show-overflow-tooltip />
          <el-table-column prop="material_name" label="品名" min-width="140" show-overflow-tooltip />
          <el-table-column prop="unit" label="单位" width="56" />
          <el-table-column label="订单批量" width="80" align="right">
            <template #default="{ row }">{{ row.order_qty ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="本次送货" width="80" align="right">
            <template #default="{ row }">{{ row.delivery_qty ?? row.qty }}</template>
          </el-table-column>
          <el-table-column label="累计送货" width="80" align="right">
            <template #default="{ row }">{{ row.shipped_qty ?? '—' }}</template>
          </el-table-column>
        </el-table>
        <p v-if="isDraft" class="draft-tip">当前为草稿：核对数量后点「确认发货」，再预览打印送货单。</p>
        <div style="margin-top: 16px; display: flex; gap: 8px; flex-wrap: wrap">
          <el-button v-if="isDraft" type="primary" :loading="saving" @click="onSave">保存草稿</el-button>
          <el-button v-if="isDraft && canAudit" type="success" :loading="acting === current.id" @click="onConfirm(current)">
            确认发货
          </el-button>
          <el-button
            v-if="current.status === 'confirmed' && canUnaudit"
            type="warning"
            :loading="acting === `rev-${current.id}`"
            @click="onReverse(current)"
          >
            反审
          </el-button>
          <el-button v-if="isDraft" type="danger" plain :loading="voiding" @click="onVoid">作废</el-button>
          <el-button v-if="canExport" @click="exportDoc">导出</el-button>
          <el-button type="primary" plain :disabled="isDraft" :title="isDraft ? '请先确认发货' : ''" @click="onPrint(current)">
            预览打印
          </el-button>
        </div>
      </template>
    </el-drawer>
    </template>
  </ShipFlowShell>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ShipFlowShell from '@/components/shipping/ShipFlowShell.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { useTableLayout } from '@/composables/useTableLayout'
import {
  approveDelivery,
  reverseDelivery,
  createDeliveryFromIssue,
  createDeliveryFromShipPlan,
  fetchDeliveries,
  fetchDelivery,
  fetchDeliveryReady,
  updateDelivery,
  voidDelivery,
  type DeliveryNote,
  type DeliveryReady,
} from '@/api/shipping'
import { downloadExcel } from '@/utils/exportExcel'
import { offerNextStep } from '@/utils/nextStep'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('ship-delivery')



type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'delivery_no', label: '发货单号', prop: 'delivery_no', width: 150 },
  { key: 'ship_plan_no', label: '发货计划', prop: 'ship_plan_no', width: 140, tooltip: true },
  { key: 'issue_no', label: '出库单', prop: 'issue_no', width: 130 },
  { key: 'so_no', label: '销售订单', prop: 'so_no', width: 130 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120, tooltip: true },
  { key: 'ship_date', label: '发货日', prop: 'ship_date', width: 110 },
  { key: 'carrier', label: '承运', prop: 'carrier', width: 100, tooltip: true },
  { key: 'tracking_no', label: '运单号', prop: 'tracking_no', width: 120, tooltip: true },
  { key: 'status', label: '状态', width: 90 },
  { key: 'lines_summary', label: '行摘要', width: 140, tooltip: true },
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
  tableKey: 'shipping.delivery-note',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const loading = ref(false)
const acting = ref<number | string>('')
const saving = ref(false)
const voiding = ref(false)
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id', 'create'],
    seedFromSoId: true,
  })
const rows = ref<DeliveryNote[]>([])
const ready = ref<DeliveryReady[]>([])
let offeredCreateFromReady = false
const rowsShown = computed(() => {
  const sid = routeSoId.value
  const k = q.value.trim().toLowerCase()
  let list = rows.value
  if (sid) {
    const hit = list.filter((r) => Number(r.so_id || 0) === sid)
    if (hit.length) list = hit
  }
  if (!k) return list
  return list.filter((r) =>
    [r.delivery_no, r.issue_no, r.so_no, r.customer_name, r.tracking_no].some((x) =>
      String(x || '').toLowerCase().includes(k),
    ),
  )
})
const readyShown = computed(() => {
  const sid = routeSoId.value
  const k = q.value.trim().toLowerCase()
  let list = ready.value
  if (sid) {
    const hit = list.filter(
      (r) => Number(r.so_id || 0) === sid || (k && (r.so_no || '').toLowerCase().includes(k)),
    )
    if (hit.length) list = hit
  }
  if (!k) return list
  return list.filter((r) =>
    [r.issue_no, r.ship_plan_no, r.so_no, r.customer_name, r.customer_code, r.material_code].some((x) =>
      String(x || '').toLowerCase().includes(k),
    ),
  )
})
const drawerOpen = ref(false)
const current = ref<DeliveryNote | null>(null)
const form = reactive({
  ship_date: '',
  carrier: '',
  tracking_no: '',
  remark: '',
})

const isDraft = computed(() => current.value?.status === 'draft')
const drawerTitle = computed(() =>
  current.value ? `送货单 ${current.value.delivery_no}` : '发货单',
)
const deliveryTableHeight = ref(360)
const deliveryStats = computed(() => {
  const draft = rowsShown.value.filter((r) => r.status === 'draft').length
  const confirmed = rowsShown.value.filter((r) => r.status === 'confirmed').length
  return [
    { label: '可生成', value: readyShown.value.length, hot: readyShown.value.length > 0 },
    { label: '草稿', value: draft },
    { label: '已确认', value: confirmed },
  ]
})
function syncDeliveryTableHeight() {
  deliveryTableHeight.value = Math.max(260, window.innerHeight - (readyShown.value.length ? 420 : 320))
}

function statusLabel(st: string) {
  if (st === 'draft') return '草稿'
  if (st === 'confirmed') return '已确认'
  if (st === 'void') return '已作废'
  return st || '—'
}

function statusTag(st: string) {
  if (st === 'draft') return 'warning'
  if (st === 'confirmed') return 'success'
  if (st === 'void') return 'info'
  return 'info'
}

function fillForm(doc: DeliveryNote) {
  form.ship_date = doc.ship_date || ''
  form.carrier = doc.carrier || ''
  form.tracking_no = doc.tracking_no || ''
  form.remark = doc.remark || ''
}

async function maybeOfferCreateFromReady() {
  if (offeredCreateFromReady || !routeSoId.value) return
  if (Number(route.query.id || 0) > 0) return
  const sid = routeSoId.value
  const wantCreate = String(route.query.create || '') === '1'
  const hasDeli = rows.value.some(
    (r) => r.status !== 'void' && (Number(r.so_id || 0) === sid || (q.value && r.so_no === q.value)),
  )
  if (hasDeli) return
  const readyForSo = readyShown.value
  if (!readyForSo.length) return
  offeredCreateFromReady = true
  if (wantCreate) {
    await onCreate(readyForSo[0])
    const next = { ...route.query }
    delete next.create
    await router.replace({ query: next })
    return
  }
  try {
    await ElMessageBox.confirm(
      '本单出库已过账且尚无发货单。是否生成发货单？',
      '生成发货',
      { type: 'info', confirmButtonText: '生成', cancelButtonText: '稍后' },
    )
    await onCreate(readyForSo[0])
  } catch {
    /* 稍后 */
  }
}

async function onSearch() {
  await syncRouteFromInput()
  await load()
}

async function onClearSearch() {
  q.value = ''
  await syncRouteFromInput()
  await load()
}

async function load(opts?: { quiet?: boolean }) {
  await ensureInitialSeed()
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const [list, wait] = await Promise.all([fetchDeliveries(), fetchDeliveryReady()])
    rows.value = list.items || []
    ready.value = wait.items || []
    syncDeliveryTableHeight()
    await maybeOfferCreateFromReady()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function openDoc(row: DeliveryNote) {
  try {
    const doc = await fetchDelivery(row.id)
    current.value = doc
    fillForm(doc)
    drawerOpen.value = true
    if (route.query.id !== String(row.id)) {
      router.replace({ query: { ...route.query, id: String(row.id) } })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '打开失败')
  }
}

async function onCreate(row: DeliveryReady) {
  try {
    let d: DeliveryNote
    if (row.source === 'ship_plan' || row.ship_plan_id) {
      const pid = Number(row.ship_plan_id || 0)
      if (pid <= 0) throw new Error('缺少发货计划')
      d = await createDeliveryFromShipPlan(pid)
    } else {
      const iid = Number(row.issue_id || 0)
      if (iid <= 0) throw new Error('缺少出库单')
      d = await createDeliveryFromIssue(iid)
    }
    ElMessage.success(`已生成送货单草稿 ${d.delivery_no}`)
    await load()
    await openDoc(d)
    await offerNextStep(router, {
      message: '草稿已生成。核对后确认，再预览打印。',
      primary: { label: '确认发货', run: () => onConfirm(d) },
      laterText: '稍后核对',
      type: 'success',
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onSave() {
  if (!current.value || !isDraft.value) return
  saving.value = true
  try {
    const doc = await updateDelivery(current.value.id, {
      ship_date: form.ship_date.trim(),
      carrier: form.carrier.trim(),
      tracking_no: form.tracking_no.trim(),
      remark: form.remark.trim(),
    })
    current.value = doc
    fillForm(doc)
    ElMessage.success(`发货单 ${doc.delivery_no} 已保存`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

function onRecon(row: DeliveryNote) {
  const parts = [
    row.so_no ? `so_no=${encodeURIComponent(row.so_no)}` : '',
    row.so_id || routeSoId.value ? `so_id=${row.so_id || routeSoId.value}` : '',
  ].filter(Boolean)
  void router.push(parts.length ? `/finance/so-recon?${parts.join('&')}` : '/finance/so-recon')
}

async function onConfirm(row: DeliveryNote) {
  if (row.status === 'draft' && current.value?.id === row.id) {
    try {
      await updateDelivery(row.id, {
        ship_date: form.ship_date.trim(),
        carrier: form.carrier.trim(),
        tracking_no: form.tracking_no.trim(),
        remark: form.remark.trim(),
      })
    } catch {
      /* 确认前尽量先保存；失败仍可继续确认 */
    }
  }
  acting.value = row.id
  try {
    const doc = await approveDelivery(row.id)
    ElMessage.success('发货已确认，可预览打印送货单')
    current.value = doc
    fillForm(doc)
    await load()
    await offerNextStep(router, {
      message: '已确认。可预览打印送货单，或去财务对账。',
      primary: { label: '预览打印', run: () => onPrint(doc) },
      secondary: { label: '去财务对账', run: () => onRecon(doc) },
      laterText: '稍后',
      type: 'success',
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    acting.value = ''
  }
}

async function onVoid() {
  if (!current.value || !isDraft.value) return
  try {
    await ElMessageBox.confirm(`作废发货单 ${current.value.delivery_no}？作废后可从同一出库单重新生成。`, '作废', {
      type: 'warning',
    })
  } catch {
    return
  }
  voiding.value = true
  try {
    await voidDelivery(current.value.id)
    ElMessage.success('已作废')
    drawerOpen.value = false
    current.value = null
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '作废失败')
  } finally {
    voiding.value = false
  }
}

function exportDoc() {
  const doc = current.value
  const lines = doc?.lines || []
  if (!doc || !lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `发货单_${doc.delivery_no}`,
    ['料号', '品名', '数量', '单位'],
    lines.map((l) => [l.material_code, l.material_name, l.qty, l.unit]),
  )
}

async function onReverse(row: DeliveryNote) {
  try {
    await ElMessageBox.confirm(`反审发货单 ${row.delivery_no}？将回退确认状态。`, '反审', { type: 'warning' })
  } catch {
    return
  }
  acting.value = `rev-${row.id}`
  try {
    const doc = await reverseDelivery(row.id)
    ElMessage.success('已反审')
    if (current.value?.id === row.id) {
      current.value = doc
      fillForm(doc)
    }
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    acting.value = ''
  }
}

function onPrint(row: DeliveryNote) {
  if ((row.status || '') !== 'confirmed') {
    ElMessage.warning('请先确认发货单，再预览打印')
    return
  }
  const url = `/static/ship_print.html?delivery_id=${encodeURIComponent(String(row.id))}`
  window.open(url, '_blank', 'noopener,noreferrer')
}

watch(
  () => route.query.id,
  async (id) => {
    const n = Number(id || 0)
    if (n > 0 && current.value?.id !== n) {
      try {
        const doc = await fetchDelivery(n)
        current.value = doc
        fillForm(doc)
        drawerOpen.value = true
      } catch {
        /* ignore deep-link miss */
      }
    }
  },
  { immediate: true },
)

watch(
  () => [route.query.q, route.query.so_id, route.query.create],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    offeredCreateFromReady = false
    void load()
  },
)

onMounted(() => {
  syncDeliveryTableHeight()
  window.addEventListener('resize', syncDeliveryTableHeight)
})
onUnmounted(() => window.removeEventListener('resize', syncDeliveryTableHeight))
watch(readyShown, () => syncDeliveryTableHeight())
usePageReload(load)
</script>

<style scoped>
.draft-tip {
  margin: 10px 0 0;
  font-size: 12px;
  color: #b45309;
}
</style>

