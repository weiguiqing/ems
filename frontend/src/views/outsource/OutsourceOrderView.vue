<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div style="display: flex; align-items: center; gap: 8px; min-width: 0">
          <h2 style="margin: 0; font-size: 15px; white-space: nowrap">委外单</h2>
        </div>
        <div style="display: flex; gap: 6px; flex-wrap: wrap; align-items: center">
          <el-input
            v-model="q"
            clearable
            size="small"
            placeholder="单号/供应商"
            style="width: 160px"
            @keyup.enter="onSearch"
            @clear="onClearSearch"
          />
          <el-button size="small" type="primary" plain @click="layoutDialogOpen = true">列设置</el-button>
          <el-button size="small" @click="onSearch">查询</el-button>
          <el-button v-if="canAdd" size="small" type="primary" @click="openEdit()">新建</el-button>
          <el-button size="small" @click="openFromPlan">从计划下推</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
        <el-table
          v-loading="loading"
          :data="displayRows"
          border
          stripe
          size="small"
          height="100%"
          highlight-current-row
          :row-class-name="rowClassName"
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
              <span v-if="col.key === 'lines'">{{ (row.lines || []).map((l: WwLine) => `${l.material_code}×${l.qty}`).join('；') || '—' }}</span>
              <span v-else>{{ col.prop ? row[col.prop as keyof OutsourceOrder] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="360" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="canAudit && row.status === 'draft'"
                link
                type="success"
                @click="onStatus(row, 'confirmed')"
              >
                确认
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' || row.status === 'shipped' || row.status === 'partial'"
                link
                type="primary"
                :loading="acting === `ship-${row.id}`"
                @click="onShip(row)"
              >
                发料
              </el-button>
              <el-button
                v-if="(row.status === 'shipped' || row.status === 'partial') && canUnaudit"
                link
                type="danger"
                :loading="acting === `unship-${row.id}`"
                @click="onReverseShip(row)"
              >
                反审发料
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' || row.status === 'shipped' || row.status === 'partial'"
                link
                @click="openBarcode(row)"
              >
                条码
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' || row.status === 'shipped' || row.status === 'partial'"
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
      </div>
    </div>

    <el-dialog v-model="open" title="新建委外单" width="720px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="委外厂"><el-input v-model="form.supplier_name" /></el-form-item>
        <el-form-item label="工序"><el-input v-model="form.process" placeholder="如：镀金/贴片" /></el-form-item>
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

    <el-dialog v-model="bcOpen" title="登记委外条码" width="420px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="委外单">{{ bcRow?.ww_no }}</el-form-item>
        <el-form-item label="条码" required><el-input v-model="barcode" /></el-form-item>
        <el-form-item label="数量"><el-input-number v-model="bcQty" :min="0.001" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="bcOpen = false">取消</el-button>
        <el-button v-if="canAdd" type="primary" :loading="saving" @click="onBarcode">登记</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="planOpen" title="从委外计划下推" width="420px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="计划ID"><el-input-number v-model="planId" :min="1" /></el-form-item>
        <el-form-item label="委外厂"><el-input v-model="planSupplier" /></el-form-item>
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
import { ElMessage, ElMessageBox } from 'element-plus'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import {
    confirmShip,
  createInspectFromWw,
  createOutsourceOrder,
  createShipFromWw,
  createWwFromPlan,
  fetchOutsourceOrders,
  fetchShips,
  registerBarcode,
  reverseShip,
  setOutsourceOrderStatus,
  type OutsourceOrder,
  type WwLine 
} from '@/api/outsource'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('prd-outsource-order')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'ww_no', label: '委外单号', prop: 'ww_no', width: 150 },
  { key: 'supplier_name', label: '委外厂', prop: 'supplier_name', width: 140 },
  { key: 'process', label: '工序', prop: 'process', width: 100 },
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
  tableKey: 'outsource.order',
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
const focusId = ref(Number(route.query.id || 0) || 0)
const rows = ref<OutsourceOrder[]>([])
const open = ref(false)
const bcOpen = ref(false)
const planOpen = ref(false)
const planId = ref(Number(route.query.plan_id || 0) || 1)
const planSupplier = ref('')
const autoFromPlan = ref(false)
const routePlanId = computed(() => Number(route.query.plan_id || 0) || 0)
const displayRows = computed(() => {
  const pid = routePlanId.value
  if (!(pid > 0)) return rows.value
  const hit = rows.value.filter((r) => Number((r as { source_plan_id?: number }).source_plan_id || 0) === pid)
  return hit.length ? hit : rows.value
})
const bcRow = ref<OutsourceOrder | null>(null)
const barcode = ref('')
const bcQty = ref(1)
const form = reactive({
  supplier_name: '',
  process: '',
  remark: '',
  lines: [{ material_code: '', material_name: '', qty: 1, unit_price: 0 }] })

function rowClassName({ row }: { row: OutsourceOrder }) {
  return focusId.value > 0 && row.id === focusId.value ? 'is-focus-ww' : ''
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
    const pid = routePlanId.value
    const apiQ = pid > 0 ? undefined : q.value || undefined
    rows.value = (await fetchOutsourceOrders({ q: apiQ })).items || []
    focusFromQuery()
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
    focusId.value = existing.id
    const next = { ...route.query, id: String(existing.id) }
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

function focusFromQuery() {
  const id = Number(route.query.id || 0)
  focusId.value = id > 0 ? id : 0
  if (!(id > 0)) return
  const hit = rows.value.find((r) => r.id === id)
  if (hit?.ww_no && !q.value.trim()) {
    q.value = hit.ww_no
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
    focusId.value = Number(route.query.id || 0) || 0
    void load()
  },
)

function openEdit() {
  form.supplier_name = ''
  form.process = ''
  form.remark = ''
  form.lines = [{ material_code: '', material_name: '', qty: 1, unit_price: 0 }]
  open.value = true
}

async function onSave() {
  saving.value = true
  try {
    await createOutsourceOrder({ ...form, lines: form.lines })
    ElMessage.success('已建委外单')
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onStatus(row: OutsourceOrder, status: string) {
  try {
    await setOutsourceOrderStatus(row.id, status)
    ElMessage.success(`已 → ${status}`)
    await load()
    if (status === 'confirmed') {
      await offerNextStep(router, {
        message: '委外单已确认。下一步：发料扣库存。',
        primary: { label: '去发料', run: () => onShip(row) },
        type: 'success',
      })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onShip(row: OutsourceOrder) {
  acting.value = `ship-${row.id}`
  try {
    const ship = await createShipFromWw(row.id)
    await confirmShip(ship.id)
    ElMessage.success(`已发料 ${ship.ship_no}（扣内部库存）`)
    await load()
    await offerNextStep(
      router,
      {
        ...NextStepPresets.afterOutsourceShipped({ q: row.ww_no }),
        primary: { label: '去委外送检', run: () => onInspect(row) },
        secondary: { label: '登记条码', run: () => openBarcode(row) },
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '发料失败')
  } finally {
    acting.value = ''
  }
}

async function onReverseShip(row: OutsourceOrder) {
  acting.value = `unship-${row.id}`
  try {
    const ships = (await fetchShips()).items || []
    const hit = ships
      .filter((s) => s.ww_id === row.id && s.status === 'confirmed')
      .sort((a, b) => b.id - a.id)[0]
    if (!hit) {
      ElMessage.warning('没有可反审的已确认发料单')
      return
    }
    await reverseShip(hit.id)
    ElMessage.success(`已反审发料 ${hit.ship_no}（库存已回）`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审发料失败')
  } finally {
    acting.value = ''
  }
}

function openBarcode(row: OutsourceOrder) {
  bcRow.value = row
  barcode.value = ''
  bcQty.value = 1
  bcOpen.value = true
}

async function onBarcode() {
  if (!bcRow.value) return
  saving.value = true
  try {
    await registerBarcode({
      ww_id: bcRow.value.id,
      barcode: barcode.value,
      qty: bcQty.value,
      material_code: bcRow.value.lines?.[0]?.material_code })
    ElMessage.success('条码已登记')
    bcOpen.value = false
    if (bcRow.value) {
      const ww = bcRow.value
      await offerNextStep(router, {
        message: '条码已登记。下一步：建送检。',
        primary: { label: '去送检', run: () => onInspect(ww) },
        type: 'success',
      })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '登记失败')
  } finally {
    saving.value = false
  }
}

async function onInspect(row: OutsourceOrder) {
  acting.value = `insp-${row.id}`
  try {
    const insp = await createInspectFromWw(row.id)
    ElMessage.success(`已建送检 ${insp.inspect_no}`)
    const qq = encodeURIComponent(insp.inspect_no || row.ww_no || '')
    const parts = [
      insp.id ? `id=${insp.id}` : '',
      qq ? `q=${qq}` : '',
      routeSoId.value ? `so_id=${routeSoId.value}` : '',
    ].filter(Boolean)
    await router.push(parts.length ? `/outsource/inspect?${parts.join('&')}` : '/outsource/inspect')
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
    const ww = await createWwFromPlan(planId.value, { supplier_name: planSupplier.value })
    ElMessage.success(`已下推 ${ww.ww_no}`)
    planOpen.value = false
    await router.replace({
      query: { ...route.query, id: String(ww.id), q: ww.ww_no || String(route.query.q || '') },
    })
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下推失败')
  } finally {
    saving.value = false
  }
}

usePageReload(load)
</script>

<style scoped>
:deep(tr.is-focus-ww > td.el-table__cell) {
  background: #eff6ff !important;
}
</style>
