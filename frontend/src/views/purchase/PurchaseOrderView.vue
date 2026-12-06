<template>
  <div class="erp-content erp-content--flush">
    <KgwListPage :loading="loading" :total="displayRows.length" :show-search="false" @refresh="load">
      <template #actions>
        <span class="po-title">采购单</span>
        <el-button v-if="canAdd" size="small" type="primary" @click="openEdit()">新建</el-button>
        <el-button size="small" @click="openFromPlan">从计划下推</el-button>
        <el-button size="small" type="primary" plain @click="layoutDialogOpen = true">列设置</el-button>
      </template>
      <template #filters>
        <el-input
          v-model="q"
          clearable
          size="small"
          placeholder="单号/供应商"
          style="width: 180px"
          @keyup.enter="onSearch"
          @clear="onClearSearch"
        />
        <el-button size="small" type="primary" plain @click="onSearch">查询</el-button>
        <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
      </template>
      <el-table v-loading="loading" :data="displayRows" border stripe size="small" height="100%">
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
            <el-tag v-if="col.key === 'status'" :type="docAuditTagType(row.status)" size="small" effect="plain">{{ docAuditLabel(row.status) }}</el-tag>
            <span v-else-if="col.key === 'lines'">{{ (row.lines || []).map((l: PoLine) => `${l.material_code}×${l.qty}`).join('；') || '—' }}</span>
            <span v-else>{{ col.prop ? row[col.prop as keyof PurchaseOrder] : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canOps" label="操作" width="380" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDoc(row)">打开</el-button>
            <el-button v-if="(row.status === 'draft') && canAudit" link type="success" @click="onApprove(row)">审核</el-button>
            <el-button v-if="(row.status === 'confirmed') && canUnaudit" link type="warning" @click="onReverse(row)">反审</el-button>
            <el-button
              v-if="row.status === 'confirmed' || row.status === 'partial'"
              link
              type="primary"
              @click="openArrival(row)"
            >
              到货条码
            </el-button>
            <el-button
              v-if="row.status === 'confirmed' || row.status === 'partial'"
              link
              type="warning"
              :loading="acting === `insp-${row.id}`"
              @click="onInspect(row)"
            >
              送检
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
    </KgwListPage>

    <el-dialog v-model="open" title="新建采购单" width="720px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="供应商"><el-input v-model="form.supplier_name" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" /></el-form-item>
        <el-table :data="form.lines" border size="small">
          <el-table-column label="料号" min-width="120">
            <template #default="{ row }"><el-input v-model="row.material_code" size="small" /></template>
          </el-table-column>
          <el-table-column label="品名" min-width="120">
            <template #default="{ row }"><el-input v-model="row.material_name" size="small" /></template>
          </el-table-column>
          <el-table-column label="数量" width="110">
            <template #default="{ row }"><el-input-number v-model="row.qty" :min="0" size="small" controls-position="right" /></template>
          </el-table-column>
          <el-table-column label="单价" width="110">
            <template #default="{ row }"><el-input-number v-model="row.unit_price" :min="0" size="small" controls-position="right" /></template>
          </el-table-column>
        </el-table>
        <el-button style="margin-top: 8px" @click="form.lines.push({ material_code: '', material_name: '', qty: 1, unit_price: 0 })">加一行</el-button>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="arrivalOpen" title="登记到货条码" width="480px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="采购单">{{ arrivalPo?.po_no }}</el-form-item>
        <el-form-item label="采购行">
          <el-select v-model="arrival.po_line_id" style="width: 100%">
            <el-option
              v-for="l in arrivalPo?.lines || []"
              :key="l.id"
              :label="`${l.material_code} ×${l.qty}`"
              :value="l.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="条码" required><el-input v-model="arrival.barcode" /></el-form-item>
        <el-form-item label="数量"><el-input-number v-model="arrival.qty" :min="0.001" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="arrivalOpen = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="onArrival">登记</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="drawerOpen" :title="drawerTitle" size="520px" destroy-on-close>
      <template v-if="current">
        <el-descriptions :column="1" size="small" border>
          <el-descriptions-item label="采购单号">{{ current.po_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="docAuditTagType(current.status)" size="small">{{ docAuditLabel(current.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="供应商">{{ current.supplier_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="来源计划">{{ current.source_plan_no || '—' }}</el-descriptions-item>
        </el-descriptions>
        <div style="margin: 12px 0 6px; font-size: 13px; font-weight: 600">明细</div>
        <el-table :data="current.lines || []" border size="small" max-height="280">
          <el-table-column prop="material_code" label="料号" width="130" />
          <el-table-column prop="material_name" label="品名" min-width="120" show-overflow-tooltip />
          <el-table-column prop="qty" label="数量" width="80" />
          <el-table-column prop="unit_price" label="单价" width="90" />
        </el-table>
        <div style="margin-top: 16px; display: flex; gap: 8px; flex-wrap: wrap">
          <el-button v-if="canExport" @click="exportDoc">导出</el-button>
          <el-button v-if="(current.status === 'draft') && canAudit" type="success" @click="onApprove(current)">审核</el-button>
          <el-button v-if="(current.status === 'confirmed') && canUnaudit" type="warning" @click="onReverse(current)">反审</el-button>
        </div>
      </template>
    </el-drawer>

    <el-dialog v-model="planOpen" title="从采购计划下推" width="420px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="计划ID"><el-input-number v-model="planId" :min="1" /></el-form-item>
        <el-form-item label="供应商"><el-input v-model="planSupplier" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="planOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onFromPlan">下推</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute, useRouter } from 'vue-router'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { docAuditLabel, docAuditTagType } from '@/utils/docAudit'
import { downloadExcel } from '@/utils/exportExcel'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
    approvePurchaseOrder,
  createInspectFromPo,
  createPoFromPlan,
  createPurchaseOrder,
  fetchPurchaseOrders,
  registerArrival,
  reversePurchaseOrder,
  type PoLine,
  type PurchaseOrder 
} from '@/api/purchase'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('prd-purchase-order')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'po_no', label: '采购单号', prop: 'po_no', width: 150 },
  { key: 'supplier_name', label: '供应商', prop: 'supplier_name', width: 140 },
  { key: 'source_plan_no', label: '来源计划', prop: 'source_plan_no', width: 140 },
  { key: 'status', label: '状态', prop: 'status', width: 90 },
  { key: 'lines', label: '行摘要', width: 180 },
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
  tableKey: 'purchase.order',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const router = useRouter()
const route = useRoute()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const loading = ref(false)
const saving = ref(false)
const acting = ref('')
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id', 'id'],
    seedFromSoId: true,
  })
const rows = ref<PurchaseOrder[]>([])
const open = ref(false)
const arrivalOpen = ref(false)
const planOpen = ref(false)
const planId = ref(Number(route.query.plan_id || 0) || 1)
const planSupplier = ref('')
const arrivalPo = ref<PurchaseOrder | null>(null)
const drawerOpen = ref(false)
const current = ref<PurchaseOrder | null>(null)
const autoFromPlan = ref(false)
const drawerTitle = computed(() => (current.value ? `采购单 ${current.value.po_no}` : '采购单'))
const routePlanId = computed(() => Number(route.query.plan_id || 0) || 0)
const displayRows = computed(() => {
  const pid = routePlanId.value
  if (!(pid > 0)) return rows.value
  const hit = rows.value.filter((r) => Number((r as { source_plan_id?: number }).source_plan_id || 0) === pid)
  return hit.length ? hit : rows.value
})
const arrival = reactive({ po_line_id: undefined as number | undefined, barcode: '', qty: 1 })
const form = reactive({
  supplier_name: '',
  remark: '',
  lines: [{ material_code: '', material_name: '', qty: 1, unit_price: 0 }] })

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
  const quiet = !!opts?.quiet && rows.value.length > 0
  if (!quiet) loading.value = true
  try {
    const pid = routePlanId.value
    // so_id/q=soNo 无法匹配 po_no：有 plan_id 时不带 q 拉全表，再在 displayRows 里按计划收窄
    const apiQ = pid > 0 ? undefined : q.value || undefined
    rows.value = (await fetchPurchaseOrders({ q: apiQ })).items || []
    const id = Number(route.query.id || 0)
    if (id > 0 && current.value?.id !== id) {
      const hit = rows.value.find((r) => r.id === id)
      if (hit) openDoc(hit)
    }
    await maybeBootstrapFromPlan()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function maybeBootstrapFromPlan() {
  const want = String(route.query.create || '') === '1'
  const pid = routePlanId.value
  if (!want || !(pid > 0) || autoFromPlan.value) return
  const existing = rows.value.find(
    (r) => Number((r as { source_plan_id?: number }).source_plan_id || 0) === pid,
  )
  if (existing) {
    autoFromPlan.value = true
    openDoc(existing)
    const next = { ...route.query }
    delete next.create
    await router.replace({ query: next })
    return
  }
  autoFromPlan.value = true
  planId.value = pid
  await onFromPlan()
  const next = { ...route.query }
  delete next.create
  await router.replace({ query: next })
}

function openEdit() {
  form.supplier_name = ''
  form.remark = ''
  form.lines = [{ material_code: '', material_name: '', qty: 1, unit_price: 0 }]
  open.value = true
}

async function onSave() {
  saving.value = true
  try {
    await createPurchaseOrder({ ...form, lines: form.lines })
    ElMessage.success('已建采购单')
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

function openDoc(row: PurchaseOrder) {
  current.value = { ...row, lines: (row.lines || []).map((l) => ({ ...l })) }
  drawerOpen.value = true
  if (route.query.id !== String(row.id)) {
    void router.replace({ query: { ...route.query, id: String(row.id) } })
  }
}

watch(
  () => [route.query.so_id, route.query.q, route.query.id, route.query.create, route.query.plan_id],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    const pid = Number(route.query.plan_id || 0)
    if (pid > 0) planId.value = pid
    if (String(route.query.create || '') === '1') autoFromPlan.value = false
    void load()
  },
)

function exportDoc() {
  const doc = current.value
  const lines = doc?.lines || []
  if (!doc || !lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `采购单_${doc.po_no}`,
    ['料号', '品名', '数量', '单价'],
    lines.map((l) => [l.material_code, l.material_name, l.qty, l.unit_price]),
  )
}

async function onApprove(row: PurchaseOrder) {
  try {
    const doc = await approvePurchaseOrder(row.id)
    ElMessage.success('已审核')
    if (current.value?.id === row.id) current.value = doc
    await load()
    await offerNextStep(
      router,
      {
        ...NextStepPresets.afterPurchaseOrderApproved({ q: doc.po_no, id: doc.id }),
        primary: { label: '去登记到货', run: () => openArrival(doc) },
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  }
}

async function onReverse(row: PurchaseOrder) {
  try {
    await ElMessageBox.confirm(`反审采购单 ${row.po_no}？`, '反审', { type: 'warning' })
  } catch {
    return
  }
  try {
    const doc = await reversePurchaseOrder(row.id)
    ElMessage.success('已反审')
    if (current.value?.id === row.id) current.value = doc
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

function openArrival(row: PurchaseOrder) {
  arrivalPo.value = row
  arrival.po_line_id = row.lines?.[0]?.id
  arrival.barcode = ''
  arrival.qty = 1
  arrivalOpen.value = true
}

async function onArrival() {
  if (!arrivalPo.value) return
  saving.value = true
  try {
    await registerArrival({
      po_id: arrivalPo.value.id,
      po_line_id: arrival.po_line_id,
      barcode: arrival.barcode,
      qty: arrival.qty })
    ElMessage.success('到货已登记')
    arrivalOpen.value = false
    await load()
    if (arrivalPo.value) {
      const po = arrivalPo.value
      await offerNextStep(
        router,
        {
          ...NextStepPresets.afterPurchaseArrival({ q: po.po_no }),
          primary: { label: '去采购送检', run: () => onInspect(po) },
        },
      )
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '登记失败')
  } finally {
    saving.value = false
  }
}

async function onInspect(row: PurchaseOrder) {
  acting.value = `insp-${row.id}`
  try {
    const insp = await createInspectFromPo(row.id)
    ElMessage.success(`已建送检 ${insp.inspect_no}`)
    const qq = encodeURIComponent(insp.inspect_no || row.po_no || '')
    const parts = [
      insp.id ? `id=${insp.id}` : '',
      qq ? `q=${qq}` : '',
      routeSoId.value ? `so_id=${routeSoId.value}` : '',
    ].filter(Boolean)
    await router.push(parts.length ? `/purchase/inspect?${parts.join('&')}` : '/purchase/inspect')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '送检失败')
  } finally {
    acting.value = ''
  }
}

function openFromPlan() {
  planOpen.value = true
}

async function onFromPlan() {
  saving.value = true
  try {
    const po = await createPoFromPlan(planId.value, { supplier_name: planSupplier.value })
    ElMessage.success(`已下推 ${po.po_no}`)
    planOpen.value = false
    await load()
    await offerNextStep(router, {
      message: '采购单已下推。下一步：审核后跟到货送检。',
      primary: { label: '去审核', run: () => onApprove(po) },
      type: 'success',
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下推失败')
  } finally {
    saving.value = false
  }
}

usePageReload(load)
</script>

<style scoped>
.po-title {
  font-size: 14px;
  font-weight: 600;
  margin-right: 8px;
  white-space: nowrap;
}
</style>

<style scoped>
.po-title {
  font-size: 14px;
  font-weight: 600;
  margin-right: 8px;
  white-space: nowrap;
}
</style>
