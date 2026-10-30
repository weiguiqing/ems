<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">采购单</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            手工建单或从采购计划下推 → 确认 → 登记到货条码 → 送检
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap">
          <el-input v-model="q" clearable placeholder="单号/供应商" style="width: 160px" @keyup.enter="load" />
          <el-button @click="load">查询</el-button>
          <el-button type="primary" @click="openEdit()">新建</el-button>
          <el-button @click="openFromPlan">从计划下推</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
        <el-table v-loading="loading" :data="displayRows" border stripe size="small" max-height="calc(100vh - 260px)">
          <el-table-column prop="po_no" label="采购单号" width="150" />
          <el-table-column prop="supplier_name" label="供应商" width="140" />
          <el-table-column prop="source_plan_no" label="来源计划" width="140" />
          <el-table-column prop="status" label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="docAuditTagType(row.status)" size="small" effect="plain">{{ docAuditLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="行摘要" min-width="180">
            <template #default="{ row }">
              {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') || '—' }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="380" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openDoc(row)">打开</el-button>
              <el-button v-if="row.status === 'draft'" link type="success" @click="onApprove(row)">审核</el-button>
              <el-button v-if="row.status === 'confirmed'" link type="warning" @click="onReverse(row)">反审</el-button>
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
      </div>
    </div>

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
        <el-button type="primary" :loading="saving" @click="onSave">保存</el-button>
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
        <el-button type="primary" :loading="saving" @click="onArrival">登记</el-button>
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
          <el-button @click="exportDoc">导出</el-button>
          <el-button v-if="current.status === 'draft'" type="success" @click="onApprove(current)">审核</el-button>
          <el-button v-if="current.status === 'confirmed'" type="warning" @click="onReverse(current)">反审</el-button>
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
import { computed, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import FlowBacklink from '@/components/FlowBacklink.vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { docAuditLabel, docAuditTagType } from '@/utils/docAudit'
import { downloadExcel } from '@/utils/exportExcel'
import {
  approvePurchaseOrder,
  createInspectFromPo,
  createPoFromPlan,
  createPurchaseOrder,
  fetchPurchaseOrders,
  registerArrival,
  reversePurchaseOrder,
  type PurchaseOrder } from '@/api/purchase'

const router = useRouter()
const route = useRoute()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const loading = ref(false)
const saving = ref(false)
const acting = ref('')
const q = ref(String(route.query.q || ''))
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

async function load(opts?: { quiet?: boolean }) {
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
  () => {
    if (route.query.q != null) q.value = String(route.query.q || '')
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
    try {
      await ElMessageBox.confirm('采购单已审核。下一步：到货后建送检。', '下一步', {
        type: 'success',
        confirmButtonText: '去送检',
        cancelButtonText: '登记到货',
        distinguishCancelAndClose: true,
      })
      await onInspect(doc)
    } catch (e) {
      if (e === 'cancel') openArrival(doc)
    }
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
      try {
        await ElMessageBox.confirm('到货已登记。下一步：建送检判定。', '下一步', {
          type: 'success',
          confirmButtonText: '去送检',
          cancelButtonText: '稍后',
        })
        await onInspect(arrivalPo.value)
      } catch {
        /* 稍后 */
      }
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
    try {
      await ElMessageBox.confirm('采购单已下推。下一步：审核后跟到货送检。', '下一步', {
        type: 'success',
        confirmButtonText: '去审核',
        cancelButtonText: '稍后',
      })
      await onApprove(po)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下推失败')
  } finally {
    saving.value = false
  }
}

usePageReload(load)
</script>
