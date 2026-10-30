<template>
  <ShipFlowShell
    title="销售出库"
    subtitle="入库过账后下推 → 审核扣成品仓 → 打包条码 → 生成发货单"
    step="issue"
    :loading="loading"
    :so-id="routeSoId"
    ready-title="可出库"
    :ready-count="ready.length"
    list-title="出库单"
    :list-count="rowsShown.length"
    :stats="issueStats"
  >
    <template #toolbar>
      <el-input v-model="q" clearable size="small" placeholder="单号/客户" style="width: 160px" @keyup.enter="load" />
      <el-button size="small" @click="load">查询</el-button>
      <el-button size="small" type="primary" @click="openFromSo">从销售订单下推</el-button>
      <el-button size="small" @click="openManual">手工建单</el-button>
      <el-button size="small" @click="goPackBoxes">批次记录</el-button>
    </template>

    <template v-if="ready.length" #ready>
      <el-table :data="ready" border size="small" max-height="200">
        <el-table-column prop="receipt_no" label="入库单" width="150" />
        <el-table-column prop="mo_no" label="加工单" width="140" />
        <el-table-column prop="so_no" label="订单" width="140" />
        <el-table-column prop="material_code" label="料号" min-width="120" show-overflow-tooltip />
        <el-table-column prop="qty" label="可出" width="80" align="right" />
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <el-button link type="primary" @click="onFromFg(row)">生成出库单</el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <el-table
      :data="rowsShown"
      border
      stripe
      size="small"
      :height="issueTableHeight"
      highlight-current-row
      @row-click="openDoc"
    >
      <el-table-column prop="issue_no" label="出库单号" width="150" />
      <el-table-column prop="so_no" label="销售订单" width="140" />
      <el-table-column prop="customer_name" label="客户" width="140" show-overflow-tooltip />
      <el-table-column prop="status" label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="docAuditTagType(row.status)" size="small" effect="plain">
            {{ docAuditLabel(row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="行摘要" min-width="180" show-overflow-tooltip>
        <template #default="{ row }">
          {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') || '—' }}
        </template>
      </el-table-column>
      <el-table-column label="操作" width="72">
        <template #default="{ row }">
          <el-button link type="primary" @click.stop="openDoc(row)">打开</el-button>
        </template>
      </el-table-column>
    </el-table>

    <template #extra>

    <el-dialog v-model="soOpen" title="从销售订单下推出库" width="420px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="销售订单ID"><el-input-number v-model="soId" :min="1" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="soOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onFromSo">下推</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="manualOpen" title="手工销售出库" width="720px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="客户"><el-input v-model="form.customer_name" /></el-form-item>
        <el-form-item label="销售单号"><el-input v-model="form.so_no" placeholder="可选" /></el-form-item>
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
        <el-button @click="manualOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onManual">保存</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="drawerOpen" :title="drawerTitle" size="720px" destroy-on-close>
      <template v-if="current">
        <el-descriptions :column="1" size="small" border>
          <el-descriptions-item label="出库单号">{{ current.issue_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="docAuditTagType(current.status)" size="small">{{ docAuditLabel(current.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="销售订单">{{ current.so_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ current.customer_name || '—' }}</el-descriptions-item>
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
          <el-button v-if="current.status === 'draft'" type="success" :loading="acting === `post-${current.id}`" @click="onApprove(current)">
            审核
          </el-button>
          <el-button v-if="current.status === 'posted'" @click="openPack(current)">打包条码</el-button>
          <el-button
            v-if="current.status === 'posted'"
            type="primary"
            :loading="acting === `del-${current.id}`"
            @click="onDelivery(current)"
          >
            生成发货单
          </el-button>
          <el-button v-if="current.status === 'posted'" type="danger" plain @click="goAftersalesReturn(current)">
            售后退货
          </el-button>
          <el-button v-if="current.status === 'posted'" type="warning" :loading="acting === `rev-${current.id}`" @click="onReverse(current)">
            反审
          </el-button>
        </div>
      </template>
    </el-drawer>

    <el-dialog v-model="packOpen" title="登记打包条码" width="480px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="出库单">{{ packRow?.issue_no }}</el-form-item>
        <el-form-item label="条码" required><el-input v-model="pack.barcode" /></el-form-item>
        <el-form-item label="箱号"><el-input v-model="pack.box_no" /></el-form-item>
        <el-form-item label="数量"><el-input-number v-model="pack.qty" :min="0.001" /></el-form-item>
      </el-form>
      <p style="font-size: 12px; color: var(--erp-text-muted); margin: 0 8px 8px">
        可在此登记箱唛条码；合箱业务走销售出库单本页即可。
      </p>
      <template #footer>
        <el-button @click="packOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onPack">登记</el-button>
      </template>
    </el-dialog>
    </template>
  </ShipFlowShell>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { docAuditLabel, docAuditTagType } from '@/utils/docAudit'
import { downloadExcel } from '@/utils/exportExcel'
import ShipFlowShell from '@/components/shipping/ShipFlowShell.vue'
import {
  createDeliveryFromIssue,
  createIssueFromFg,
  createIssueFromSo,
  fetchIssueReady,
  createSalesIssue,
  fetchSalesIssues,
  fetchSalesIssue,
  fetchPackBarcodes,
  approveSalesIssue,
  reverseSalesIssue,
  registerPackBarcode,
  voidSalesIssue,
  type SalesIssue } from '@/api/shipping'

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
const rows = ref<SalesIssue[]>([])
const readyAll = ref<
  Array<{
    fg_id: number
    receipt_no: string
    mo_no: string
    so_id?: number | null
    so_no: string
    material_code: string
    qty: number
  }>
>([])
const ready = computed(() => {
  let list = readyAll.value
  if (routeSoId.value) {
    const byId = list.filter((r) => Number(r.so_id || 0) === routeSoId.value)
    if (byId.length || list.some((r) => r.so_id != null && Number(r.so_id) > 0)) {
      list = byId
    } else if (q.value.trim()) {
      const sk = q.value.trim().toLowerCase()
      list = list.filter((r) => String(r.so_no || '').toLowerCase().includes(sk))
    }
  }
  const k = q.value.trim().toLowerCase()
  if (!k || routeSoId.value) return list
  return list.filter((r) =>
    [r.receipt_no, r.mo_no, r.so_no, r.material_code].some((x) => String(x || '').toLowerCase().includes(k)),
  )
})
const soOpen = ref(false)
const soId = ref(routeSoId.value || 1)
let offeredCreateFromSo = false
const rowsShown = computed(() => {
  const sid = routeSoId.value
  const k = q.value.trim().toLowerCase()
  let list = rows.value
  if (sid) {
    const hit = list.filter((r) => Number(r.so_id || 0) === sid)
    if (hit.length) list = hit
  }
  if (!k || sid) return list
  return list.filter((r) =>
    [r.issue_no, r.so_no, r.customer_name].some((x) => String(x || '').toLowerCase().includes(k)),
  )
})
const manualOpen = ref(false)
const packOpen = ref(false)
const packRow = ref<SalesIssue | null>(null)
const pack = reactive({ barcode: '', box_no: '', qty: 1 })
const drawerOpen = ref(false)
const current = ref<SalesIssue | null>(null)
const drawerTitle = computed(() => (current.value ? `销售出库 ${current.value.issue_no}` : '销售出库'))
const issueTableHeight = ref(360)
const issueStats = computed(() => {
  const draft = rowsShown.value.filter((r) => r.status === 'draft').length
  const posted = rowsShown.value.filter((r) => r.status === 'posted').length
  return [
    { label: '可出库', value: ready.value.length, hot: ready.value.length > 0 },
    { label: '草稿', value: draft },
    { label: '已出库', value: posted },
  ]
})
function syncIssueTableHeight() {
  issueTableHeight.value = Math.max(260, window.innerHeight - (ready.value.length ? 420 : 320))
}
const form = reactive({
  customer_name: '',
  so_no: '',
  lines: [{ material_code: '', material_name: '', qty: 1, unit_price: 0 }] })

async function load() {
  loading.value = true
  try {
    const [list, wait] = await Promise.all([fetchSalesIssues({ q: q.value || undefined }), fetchIssueReady()])
    rows.value = list.items || []
    readyAll.value = wait.items || []
    syncIssueTableHeight()
    if (routeSoId.value) soId.value = routeSoId.value
    await maybeOfferCreateFromSo()
    await maybeFocusSoIssue()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function maybeFocusSoIssue() {
  if (Number(route.query.id || 0) > 0) return
  if (!routeSoId.value) return
  const hit =
    rowsShown.value.find((r) => r.status === 'posted') ||
    rowsShown.value.find((r) => r.status !== 'void')
  if (!hit) return
  if (current.value?.id === hit.id) {
    await maybeOpenPack(current.value)
    return
  }
  await openDoc(hit)
}

async function maybeOfferCreateFromSo() {
  if (offeredCreateFromSo || !routeSoId.value) return
  if (Number(route.query.id || 0) > 0) return
  const sid = routeSoId.value
  const wantCreate = String(route.query.create || '') === '1'
  const hasIssue = rows.value.some(
    (r) => r.status !== 'void' && (Number(r.so_id || 0) === sid || (q.value && r.so_no === q.value)),
  )
  if (hasIssue) return
  const readyForSo = ready.value.length > 0
  if (!readyForSo) return
  offeredCreateFromSo = true
  if (wantCreate) {
    soId.value = sid
    await onFromSo()
    const next = { ...route.query }
    delete next.create
    await router.replace({ query: next })
    return
  }
  try {
    await ElMessageBox.confirm(
      '本单成品已入库且尚无出库单。是否按销售订单下推销售出库？',
      '下推出库',
      { type: 'info', confirmButtonText: '下推', cancelButtonText: '稍后' },
    )
    soId.value = sid
    await onFromSo()
  } catch {
    /* 稍后 */
  }
}

function openFromSo() {
  if (routeSoId.value) soId.value = routeSoId.value
  soOpen.value = true
}

async function onFromFg(row: { fg_id: number }) {
  try {
    const iss = await createIssueFromFg(row.fg_id)
    ElMessage.success(`已建出库单 ${iss.issue_no}，请过账`)
    await load()
    try {
      await ElMessageBox.confirm('出库单已生成。下一步：审核出库扣成品库存。', '下一步', {
        type: 'success',
        confirmButtonText: '去审核',
        cancelButtonText: '稍后',
      })
      await openDoc(iss)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onFromSo() {
  saving.value = true
  try {
    const iss = await createIssueFromSo(soId.value)
    ElMessage.success(`已下推 ${iss.issue_no}`)
    soOpen.value = false
    await load()
    try {
      await ElMessageBox.confirm('出库单已生成。下一步：审核出库。', '下一步', {
        type: 'success',
        confirmButtonText: '打开出库单',
        cancelButtonText: '稍后',
      })
      await openDoc(iss)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下推失败')
  } finally {
    saving.value = false
  }
}

function openManual() {
  form.customer_name = ''
  form.so_no = ''
  form.lines = [{ material_code: '', material_name: '', qty: 1, unit_price: 0 }]
  manualOpen.value = true
}

async function onManual() {
  saving.value = true
  try {
    await createSalesIssue({ ...form, lines: form.lines })
    ElMessage.success('已建出库单')
    manualOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

const packOpenedFor = ref(0)
async function maybeOpenPack(doc: SalesIssue) {
  if (doc.status !== 'posted') return
  const wantPack = String(route.query.pack || '') === '1'
  if (!wantPack && packOpenedFor.value === doc.id) return
  let hasPack = (doc.pack_barcodes || []).length > 0
  if (!hasPack) {
    try {
      const res = await fetchPackBarcodes(doc.id)
      hasPack = (res.items || []).length > 0
    } catch {
      /* ignore */
    }
  }
  if (!(wantPack || !hasPack)) return
  packOpenedFor.value = doc.id
  openPack(doc)
}

async function openDoc(row: SalesIssue) {
  try {
    current.value = await fetchSalesIssue(row.id)
    drawerOpen.value = true
    if (route.query.id !== String(row.id)) {
      await router.replace({ query: { ...route.query, id: String(row.id) } })
    }
    await maybeOpenPack(current.value)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '打开失败')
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
    `销售出库_${doc.issue_no}`,
    ['料号', '品名', '数量', '单价'],
    lines.map((l) => [l.material_code, l.material_name, l.qty, l.unit_price]),
  )
}

async function onApprove(row: SalesIssue) {
  acting.value = `post-${row.id}`
  try {
    const doc = await approveSalesIssue(row.id)
    ElMessage.success('已审核出库')
    if (current.value?.id === row.id) current.value = doc
    await load()
    // 出库过账 → 先登记打包条码 → 再生成发货单
    try {
      await ElMessageBox.confirm('出库已过账。下一步：登记打包条码。', '下一步', {
        type: 'success',
        confirmButtonText: '去打包',
        cancelButtonText: '跳过，去发货',
        distinguishCancelAndClose: true,
      })
      openPack(doc)
    } catch (e) {
      if (e === 'cancel') {
        try {
          await ElMessageBox.confirm('未登记打包条码。下一步：生成发货单。', '下一步', {
            type: 'success',
            confirmButtonText: '去发货',
            cancelButtonText: '稍后',
          })
          await onDelivery(doc)
        } catch {
          /* 稍后 */
        }
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  } finally {
    acting.value = ''
  }
}

async function onReverse(row: SalesIssue) {
  try {
    await ElMessageBox.confirm(`反审出库单 ${row.issue_no}？将回退库存过账。`, '反审', { type: 'warning' })
  } catch {
    return
  }
  acting.value = `rev-${row.id}`
  try {
    const doc = await reverseSalesIssue(row.id)
    ElMessage.success('已反审')
    if (current.value?.id === row.id) current.value = doc
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    acting.value = ''
  }
}

async function onVoid(row: SalesIssue) {
  try {
    await voidSalesIssue(row.id)
    ElMessage.success('已作废')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

function openPack(row: SalesIssue) {
  packRow.value = row
  pack.barcode = ''
  pack.box_no = ''
  pack.qty = 1
  packOpen.value = true
}

async function onPack() {
  if (!packRow.value) return
  const row = packRow.value
  saving.value = true
  try {
    await registerPackBarcode({
      issue_id: row.id,
      barcode: pack.barcode,
      box_no: pack.box_no,
      qty: pack.qty,
      material_code: row.lines?.[0]?.material_code })
    ElMessage.success('打包条码已登记')
    packOpen.value = false
    await load()
    if (row.status === 'posted') {
      try {
        await ElMessageBox.confirm('打包条码已登记。下一步：生成发货单。', '下一步', {
          type: 'success',
          confirmButtonText: '去发货',
          cancelButtonText: '稍后',
        })
        await onDelivery(row)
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

function goAftersalesReturn(row: SalesIssue) {
  const sid = row.so_id || routeSoId.value
  const parts = [
    `issue_id=${row.id}`,
    'create=1',
    sid ? `so_id=${sid}` : '',
    row.issue_no ? `q=${encodeURIComponent(row.issue_no)}` : '',
  ].filter(Boolean)
  void router.push(`/aftersales/returns?${parts.join('&')}`)
}

function goPackBoxes() {
  const qq = (current.value?.issue_no || current.value?.so_no || q.value || '').trim()
  const parts = [
    qq ? `q=${encodeURIComponent(qq)}` : '',
    routeSoId.value || current.value?.so_id
      ? `so_id=${routeSoId.value || current.value?.so_id}`
      : '',
  ].filter(Boolean)
  void router.push(parts.length ? `/warehouse/pack-boxes?${parts.join('&')}` : '/warehouse/pack-boxes')
}

async function onDelivery(row: SalesIssue) {
  acting.value = `del-${row.id}`
  try {
    const d = await createDeliveryFromIssue(row.id)
    ElMessage.success(`已建发货单 ${d.delivery_no}`)
    const qq = encodeURIComponent(d.delivery_no || row.issue_no || row.so_no || q.value || '')
    const sid = row.so_id || d.so_id || routeSoId.value
    const parts = [
      d.id ? `id=${d.id}` : '',
      qq ? `q=${qq}` : '',
      sid ? `so_id=${sid}` : '',
    ].filter(Boolean)
    await router.push(parts.length ? `/shipping/deliveries?${parts.join('&')}` : '/shipping/deliveries')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    acting.value = ''
  }
}

watch(
  () => [route.query.q, route.query.so_id, route.query.create],
  ([qv, sid]) => {
    if (qv != null) q.value = String(qv)
    const n = Number(sid || 0)
    if (n > 0) {
      soId.value = n
      offeredCreateFromSo = false
    }
    if (String(route.query.create || '') === '1') offeredCreateFromSo = false
    void load()
  },
)

watch(
  () => [route.query.id, route.query.pack, route.query.so_id],
  async ([id]) => {
    const n = Number(id || 0)
    if (n > 0) {
      try {
        if (current.value?.id !== n) {
          current.value = await fetchSalesIssue(n)
          drawerOpen.value = true
        }
        if (current.value) await maybeOpenPack(current.value)
      } catch {
        /* ignore deep-link miss */
      }
      return
    }
    if (routeSoId.value && rows.value.length) await maybeFocusSoIssue()
  },
  { immediate: true },
)

onMounted(() => {
  syncIssueTableHeight()
  window.addEventListener('resize', syncIssueTableHeight)
})
onUnmounted(() => window.removeEventListener('resize', syncIssueTableHeight))
watch(ready, () => syncIssueTableHeight())
usePageReload(load)
</script>
