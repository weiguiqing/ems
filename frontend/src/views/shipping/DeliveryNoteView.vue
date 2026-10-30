<template>
  <ShipFlowShell
    title="发货单"
    subtitle="出库审核后生成 → 填承运/运单 → 确认发货挂应收"
    step="delivery"
    :loading="loading"
    :so-id="routeSoId"
    ready-title="可发货"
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
        @keyup.enter="load"
      />
      <el-button size="small" @click="load">刷新</el-button>
    </template>

    <template v-if="readyShown.length" #ready>
      <el-table :data="readyShown" border size="small" max-height="200">
        <el-table-column prop="issue_no" label="出库单" width="150" />
        <el-table-column prop="so_no" label="订单" width="140" />
        <el-table-column prop="customer_name" label="客户" width="140" show-overflow-tooltip />
        <el-table-column prop="material_code" label="料号" min-width="120" show-overflow-tooltip />
        <el-table-column prop="qty" label="数量" width="80" align="right" />
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <el-button link type="primary" @click="onCreate(row)">生成发货单</el-button>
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
      <el-table-column prop="delivery_no" label="发货单号" width="150" />
      <el-table-column prop="issue_no" label="出库单" width="140" />
      <el-table-column prop="so_no" label="销售订单" width="140" />
      <el-table-column prop="customer_name" label="客户" width="120" show-overflow-tooltip />
      <el-table-column prop="ship_date" label="发货日" width="110" />
      <el-table-column prop="carrier" label="承运" width="100" show-overflow-tooltip />
      <el-table-column prop="tracking_no" label="运单号" width="120" show-overflow-tooltip />
      <el-table-column prop="status" label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="statusTag(row.status)" size="small" effect="plain">
            {{ statusLabel(row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="行摘要" min-width="140" show-overflow-tooltip>
        <template #default="{ row }">
          {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') }}
        </template>
      </el-table-column>
      <el-table-column label="操作" width="72">
        <template #default="{ row }">
          <el-button link type="primary" @click.stop="openDoc(row)">打开</el-button>
        </template>
      </el-table-column>
    </el-table>

    <template #extra>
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
        <div style="margin: 8px 0 6px; font-size: 13px; font-weight: 600">明细</div>
        <el-table :data="current.lines || []" border size="small" max-height="240">
          <el-table-column prop="material_code" label="料号" width="130" />
          <el-table-column prop="material_name" label="品名" min-width="120" show-overflow-tooltip />
          <el-table-column prop="qty" label="数量" width="80" />
          <el-table-column prop="unit" label="单位" width="60" />
        </el-table>
        <div style="margin-top: 16px; display: flex; gap: 8px; flex-wrap: wrap">
          <el-button v-if="isDraft" type="primary" :loading="saving" @click="onSave">保存单据</el-button>
          <el-button v-if="isDraft" type="success" :loading="acting === current.id" @click="onConfirm(current)">
            审核
          </el-button>
          <el-button v-if="current.status === 'confirmed'" type="warning" :loading="acting === `rev-${current.id}`" @click="onReverse(current)">
            反审
          </el-button>
          <el-button v-if="isDraft" type="danger" plain :loading="voiding" @click="onVoid">作废</el-button>
          <el-button @click="exportDoc">导出</el-button>
          <el-button @click="onPrint(current)">打印预览</el-button>
        </div>
      </template>
    </el-drawer>

    <el-dialog v-model="printOpen" title="发货单打印预览" width="640px" destroy-on-close>
      <pre v-if="printPayload" style="white-space: pre-wrap; font-size: 13px; margin: 0">{{ printText }}</pre>
      <template #footer>
        <el-button type="primary" @click="printOpen = false">关闭</el-button>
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
import ShipFlowShell from '@/components/shipping/ShipFlowShell.vue'
import {
  approveDelivery,
  reverseDelivery,
  createDeliveryFromIssue,
  fetchDeliveries,
  fetchDelivery,
  fetchDeliveryPrint,
  fetchDeliveryReady,
  updateDelivery,
  voidDelivery,
  type DeliveryNote,
} from '@/api/shipping'
import { downloadExcel } from '@/utils/exportExcel'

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
const q = ref(String(route.query.q || ''))
const rows = ref<DeliveryNote[]>([])
const ready = ref<
  Array<{
    issue_id: number
    issue_no: string
    so_no: string
    so_id?: number | null
    customer_name: string
    material_code: string
    qty: number
  }>
>([])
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
    [r.issue_no, r.so_no, r.customer_name, r.material_code].some((x) => String(x || '').toLowerCase().includes(k)),
  )
})
const printOpen = ref(false)
const printPayload = ref<DeliveryNote | null>(null)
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
  current.value ? `发货单 ${current.value.delivery_no}` : '发货单',
)
const deliveryTableHeight = ref(360)
const deliveryStats = computed(() => {
  const draft = rowsShown.value.filter((r) => r.status === 'draft').length
  const confirmed = rowsShown.value.filter((r) => r.status === 'confirmed').length
  return [
    { label: '可发货', value: readyShown.value.length, hot: readyShown.value.length > 0 },
    { label: '草稿', value: draft },
    { label: '已确认', value: confirmed },
  ]
})
function syncDeliveryTableHeight() {
  deliveryTableHeight.value = Math.max(260, window.innerHeight - (readyShown.value.length ? 420 : 320))
}

const printText = computed(() => {
  const p = printPayload.value
  if (!p) return ''
  const lines = (p.lines || []).map((l) => `  ${l.material_code} ${l.material_name} ×${l.qty}`).join('\n')
  const packs = (p.pack_barcodes || []).map((b) => `  ${b.barcode} 箱=${b.box_no || '-'} ×${b.qty}`).join('\n')
  return [
    `发货单：${p.delivery_no}`,
    `客户：${p.customer_name}`,
    `销售订单：${p.so_no || '-'}`,
    `出库单：${p.issue_no}`,
    `发货日：${p.ship_date || '-'}`,
    `承运/运单：${p.carrier || '-'} / ${p.tracking_no || '-'}`,
    `备注：${p.remark || '-'}`,
    `状态：${p.status}`,
    '',
    '明细：',
    lines || '  （无）',
    '',
    '打包条码：',
    packs || '  （无）',
  ].join('\n')
})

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

async function load() {
  loading.value = true
  try {
    const [list, wait] = await Promise.all([fetchDeliveries(), fetchDeliveryReady()])
    rows.value = list.items || []
    ready.value = wait.items || []
    syncDeliveryTableHeight()
    await maybeOfferCreateFromReady()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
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

async function onCreate(row: { issue_id: number }) {
  try {
    const d = await createDeliveryFromIssue(row.issue_id)
    ElMessage.success(`已建发货单 ${d.delivery_no}（草稿），请填写并保存`)
    await load()
    await openDoc(d)
    try {
      await ElMessageBox.confirm('发货单已生成。下一步：确认发货→应收。', '下一步', {
        type: 'success',
        confirmButtonText: '确认发货',
        cancelButtonText: '稍后填写',
      })
      await onConfirm(d)
    } catch {
      /* 稍后填写 */
    }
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
    ElMessage.success('发货已审核（应收 stub 已挂）')
    current.value = doc
    fillForm(doc)
    await load()
    try {
      await ElMessageBox.confirm('发货已确认。下一步：财务对账关账。', '下一步', {
        type: 'success',
        confirmButtonText: '去对账',
        cancelButtonText: '稍后',
      })
      onRecon(doc)
    } catch {
      /* 稍后 */
    }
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

async function onPrint(row: DeliveryNote) {
  try {
    printPayload.value = await fetchDeliveryPrint(row.id)
    printOpen.value = true
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载打印失败')
  }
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
  ([qv]) => {
    if (qv != null) q.value = String(qv)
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
