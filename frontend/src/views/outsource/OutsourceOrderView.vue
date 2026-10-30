<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">委外单</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            手工建单或从委外计划下推 → 确认 → 发料扣库存 → 条码 → 送检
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
        <el-table
          v-loading="loading"
          :data="displayRows"
          border
          stripe
          size="small"
          max-height="calc(100vh - 260px)"
          highlight-current-row
          :row-class-name="rowClassName"
        >
          <el-table-column prop="ww_no" label="委外单号" width="150" />
          <el-table-column prop="supplier_name" label="委外厂" width="140" />
          <el-table-column prop="process" label="工序" width="100" />
          <el-table-column prop="source_plan_no" label="来源计划" width="140" />
          <el-table-column prop="status" label="状态" width="90" />
          <el-table-column label="行摘要" min-width="180">
            <template #default="{ row }">
              {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') || '—' }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="360" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status === 'draft'" link type="success" @click="onStatus(row, 'confirmed')">确认</el-button>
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
        <el-button type="primary" :loading="saving" @click="onSave">保存</el-button>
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
        <el-button type="primary" :loading="saving" @click="onBarcode">登记</el-button>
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
import { computed, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import {
  confirmShip,
  createInspectFromWw,
  createOutsourceOrder,
  createShipFromWw,
  createWwFromPlan,
  fetchOutsourceOrders,
  registerBarcode,
  setOutsourceOrderStatus,
  type OutsourceOrder } from '@/api/outsource'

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

async function load() {
  loading.value = true
  try {
    const pid = routePlanId.value
    const apiQ = pid > 0 ? undefined : q.value || undefined
    rows.value = (await fetchOutsourceOrders({ q: apiQ })).items || []
    focusFromQuery()
    await maybeBootstrapFromPlan()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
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
  () => {
    if (route.query.q != null) q.value = String(route.query.q || '')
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
      try {
        await ElMessageBox.confirm('委外单已确认。下一步：发料扣库存。', '下一步', {
          type: 'success',
          confirmButtonText: '去发料',
          cancelButtonText: '稍后',
        })
        await onShip(row)
      } catch {
        /* 稍后 */
      }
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
    try {
      await ElMessageBox.confirm('发料完成。下一步：登记条码或建送检。', '下一步', {
        type: 'success',
        confirmButtonText: '去送检',
        cancelButtonText: '登记条码',
        distinguishCancelAndClose: true,
      })
      await onInspect(row)
    } catch (e) {
      if (e === 'cancel') openBarcode(row)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '发料失败')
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
      try {
        await ElMessageBox.confirm('条码已登记。下一步：建送检。', '下一步', {
          type: 'success',
          confirmButtonText: '去送检',
          cancelButtonText: '稍后',
        })
        await onInspect(bcRow.value)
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
