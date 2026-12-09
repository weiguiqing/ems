<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">扫码入库</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            必须先选客户。两步：① 扫物料编码（可带数量/批次）→ ② 再扫最小包装码绑定。审核通过后才加库存。
          </p>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button @click="backToList">返回物料入库</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-alert
          v-if="csLockedOwner"
          type="info"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          :title="`客供单货主已锁定 ${csLockedOwner}，请入该客户货主`"
        />
        <el-form label-width="80px" size="small" class="head-form">
          <el-form-item label="客户" required>
            <el-select
              v-model="customerId"
              filterable
              clearable
              :filter-method="filterCustomer"
              placeholder="客户码/名称（如 139）"
              style="width: 280px"
              :disabled="rows.length > 0 || !!csLockedOwner"
              @change="onCustomerChange"
              @visible-change="onCustomerDropdown"
            >
              <el-option
                v-for="c in customerOptions"
                :key="c.id"
                :label="warehouseCustomerLabel(c)"
                :value="c.id"
              />
            </el-select>
            <span class="cell-muted" style="margin-left: 8px">未选客户不能扫码；本单已扫行后不可改客户</span>
          </el-form-item>
          <el-form-item label="单据号" required>
            <el-input v-model="docNo" placeholder="手工填写入库单号" style="width: 220px" maxlength="64" />
          </el-form-item>
          <el-form-item label="接收人" required>
            <el-input v-model="receiver" placeholder="仓管签收人" style="width: 220px" />
          </el-form-item>
          <el-form-item label="默认数量">
            <el-input-number v-model="defaultQty" :min="0.0001" :precision="4" controls-position="right" />
            <span class="cell-muted" style="margin-left: 8px">条码仅料号、无数量时用此默认值</span>
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="batchRemark" placeholder="整批备注（可选）" style="max-width: 480px" />
          </el-form-item>
        </el-form>

        <div class="scan-box" :class="{ locked: !customerId, awaiting: scanPhase === 'pack' }">
          <div class="scan-label">
            {{ scanPhase === 'pack' ? '第②步：扫最小包装码' : '第①步：扫物料编码' }}
          </div>
          <div v-if="pendingRow" class="pending-tip">
            待绑定：{{ pendingRow.material_code }} ×{{ pendingRow.qty }}
            <span v-if="pendingRow.remark"> · {{ pendingRow.remark }}</span>
            — 请扫本袋/本盘最小包装码
          </div>
          <div class="scan-row">
            <el-input
              ref="scanInputRef"
              v-model="scanText"
              size="large"
              clearable
              :disabled="!customerId || scanning"
              :placeholder="scanPlaceholder"
              @keydown.enter.prevent="onScan"
              @paste="onScanPaste"
            />
            <el-button type="primary" size="large" :loading="scanning" :disabled="!customerId" @click="onScan">
              确认
            </el-button>
            <el-button
              v-if="scanPhase === 'pack'"
              size="large"
              :disabled="scanning"
              @click="cancelPendingPack"
            >
              取消本行
            </el-button>
          </div>
          <div class="scan-hint">
            ① 物料：料号 · 料号:数量 · 料号:数量:批次 · 料号|数量。② 再扫最小包装码绑定到该行；未绑定不可扫下一袋，也不可提交。
          </div>
          <div v-if="lastMsg" class="scan-msg" :class="lastOk ? 'ok' : 'err'">{{ lastMsg }}</div>
        </div>

        <div class="batch-toolbar">
          <span class="cell-muted">
            已扫 {{ rows.length }} 行 · 已绑包装 {{ boundCount }} · 合计数量 {{ totalQty }}
          </span>
          <el-button size="small" :disabled="!rows.length" @click="clearRows">清空本单</el-button>
        </div>

        <el-table :data="rows" border size="small" max-height="calc(100vh - 480px)" :row-class-name="rowClassName">
          <el-table-column type="index" width="48" />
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
              <template v-if="col.key === 'material_code'">
                <el-input
                  v-if="!(row.min_pack_no || '').trim()"
                  v-model="row.material_code"
                  size="small"
                  @change="onMaterialCodeEdit(row)"
                />
                <span v-else>{{ row.material_code }}</span>
              </template>
              <el-input-number
                v-else-if="col.key === 'qty'"
                v-model="row.qty"
                :min="0.0001"
                :precision="4"
                controls-position="right"
                style="width: 100%"
                :disabled="!!(row.min_pack_no || '').trim()"
              />
              <template v-else-if="col.key === 'min_pack_no'">
                <span v-if="(row.min_pack_no || '').trim()">{{ row.min_pack_no }}</span>
                <el-tag v-else type="warning" size="small">待绑定</el-tag>
              </template>
              <span v-else>{{ col.prop ? row[col.prop as keyof BatchInboundLine] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column width="56" align="center">
            <template #default="{ $index }">
              <el-button link type="danger" @click="removeRow($index)">删</el-button>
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

        <div class="footer">
          <el-button type="primary" :loading="saving" :disabled="!canSubmit" @click="onSubmit">提交审核</el-button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  batchInbound,
  checkMinPack,
  fetchWarehouseCustomers,
  lookupMaterialProfile,
  resolveInboundScan,
} from '@/api/warehouse'
import { fetchSalesOrder } from '@/api/sales'
import { useAuthStore } from '@/stores/auth'
import { useTabsStore } from '@/stores/tabs'
import { useTableLayout } from '@/composables/useTableLayout'
import FlowBacklink from '@/components/FlowBacklink.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import type { BatchInboundLine, WarehouseCustomer } from '@/types/warehouse'
import { warehouseCustomerLabel, warehouseCustomerMatches } from '@/utils/warehouse'

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'material_code', label: '物料编码', width: 150 },
  { key: 'material_name', label: '品名', prop: 'material_name', width: 120, tooltip: true },
  { key: 'spec', label: '规格', prop: 'spec', width: 120, tooltip: true },
  { key: 'qty', label: '数量', width: 140 },
  { key: 'min_pack_no', label: '最小包装码', width: 160, tooltip: true },
  { key: 'remark', label: '备注/批次', prop: 'remark', width: 120, tooltip: true },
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
  tableKey: 'warehouse.material-inbound-scan',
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
const tabs = useTabsStore()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : 0
})

const customers = ref<WarehouseCustomer[]>([])
const customerOptions = ref<WarehouseCustomer[]>([])
const customerId = ref('')
const csLockedOwner = ref('')
const docNo = ref('')

function filterCustomer(query: string) {
  const q = (query || '').trim()
  customerOptions.value = q
    ? customers.value.filter((c) => warehouseCustomerMatches(c, q))
    : customers.value.slice()
}

function onCustomerDropdown(open: boolean) {
  if (open) customerOptions.value = customers.value.slice()
}

function setCustomers(list: WarehouseCustomer[]) {
  customers.value = list
  customerOptions.value = list.slice()
}
const receiver = ref('')
const batchRemark = ref('')
const defaultQty = ref(1)
const scanText = ref('')
const scanning = ref(false)
const saving = ref(false)
const lastMsg = ref('')
const lastOk = ref(true)
const rows = ref<BatchInboundLine[]>([])
const scanInputRef = ref<{ focus?: () => void } | null>(null)

/** material = 扫物料；pack = 已扫物料、待绑最小包装码 */
const scanPhase = ref<'material' | 'pack'>('material')

const pendingRow = computed(() => rows.value.find((r) => !(r.min_pack_no || '').trim()) || null)
const boundCount = computed(() => rows.value.filter((r) => (r.min_pack_no || '').trim()).length)
const totalQty = computed(() => rows.value.reduce((s, r) => s + (Number(r.qty) || 0), 0))
const canSubmit = computed(
  () => rows.value.length > 0 && rows.value.every((r) => (r.min_pack_no || '').trim() && Number(r.qty) > 0),
)

const scanPlaceholder = computed(() => {
  if (!customerId.value) return '请先选择客户'
  if (scanPhase.value === 'pack') return '对准最小包装码扫描，回车 / 点确认'
  return '扫物料编码（可带 :数量:批次），回车 / 点确认'
})

function syncPhase() {
  scanPhase.value = pendingRow.value ? 'pack' : 'material'
}

function focusScan() {
  void nextTick(() => {
    const el = scanInputRef.value as { focus?: () => void; $el?: HTMLElement } | null
    if (el?.focus) el.focus()
    else {
      const input = document.querySelector('.scan-box input') as HTMLInputElement | null
      input?.focus()
    }
  })
}

function backToList() {
  const soId = Number(route.query.so_id || 0)
  const parts = [
    soId > 0 ? `so_id=${soId}` : '',
    route.query.q ? `q=${encodeURIComponent(String(route.query.q))}` : '',
  ].filter(Boolean)
  const path = parts.length ? `/warehouse/material-inbounds?${parts.join('&')}` : '/warehouse/material-inbounds'
  tabs.openTab(path, '物料入库')
  router.push(path)
}

function onCustomerChange() {
  lastMsg.value = customerId.value ? '客户已锁定，请先扫物料编码' : '请先选择客户'
  lastOk.value = !!customerId.value
  focusScan()
}

function clearRows() {
  rows.value = []
  scanPhase.value = 'material'
  lastMsg.value = '已清空，请先扫物料编码'
  lastOk.value = true
  focusScan()
}

function removeRow(index: number) {
  rows.value.splice(index, 1)
  syncPhase()
  lastMsg.value = scanPhase.value === 'pack' ? '请扫最小包装码完成本行' : '可继续扫物料编码'
  lastOk.value = true
  focusScan()
}

function cancelPendingPack() {
  const idx = rows.value.findIndex((r) => !(r.min_pack_no || '').trim())
  if (idx >= 0) rows.value.splice(idx, 1)
  syncPhase()
  lastMsg.value = '已取消待绑定行，请重新扫物料编码'
  lastOk.value = true
  focusScan()
}

function rowClassName({ row }: { row: BatchInboundLine }) {
  return (row.min_pack_no || '').trim() ? '' : 'row-pending-pack'
}

/** 料号:数量 或 料号:数量:批次 — 仅在扫物料阶段自动确认 */
const COMPLETE_COLON_BARCODE = /^[A-Za-z0-9._\-/]+\s*:\s*\d+(?:\.\d+)?(?:\s*:\s*[A-Za-z0-9._\-/]+)?\s*$/
let autoScanTimer: ReturnType<typeof setTimeout> | undefined

function scheduleAutoScan() {
  if (autoScanTimer) clearTimeout(autoScanTimer)
  autoScanTimer = setTimeout(() => {
    const text = scanText.value.trim()
    if (!customerId.value || scanning.value || !text) return
    if (scanPhase.value === 'material' && COMPLETE_COLON_BARCODE.test(text)) void onScan()
    else if (scanPhase.value === 'pack' && text.length >= 4) void onScan()
  }, 280)
}

function onScanPaste() {
  void nextTick(() => scheduleAutoScan())
}

watch(scanText, (v) => {
  const text = (v || '').trim()
  if (!text) return
  if (scanPhase.value === 'material' && COMPLETE_COLON_BARCODE.test(text)) scheduleAutoScan()
  else if (scanPhase.value === 'pack' && text.length >= 6) scheduleAutoScan()
})

async function bindMinPack(packRaw: string) {
  const pack = packRaw.trim()
  const pending = pendingRow.value
  if (!pending) {
    lastOk.value = false
    lastMsg.value = '没有待绑定行，请先扫物料编码'
    ElMessage.warning(lastMsg.value)
    return
  }
  if (COMPLETE_COLON_BARCODE.test(pack)) {
    lastOk.value = false
    lastMsg.value = '当前应扫最小包装码，不是物料编码。请扫包装上的唯一条码'
    ElMessage.error(lastMsg.value)
    return
  }
  if (pack.includes(':') && /:\d+/.test(pack)) {
    lastOk.value = false
    lastMsg.value = '当前应扫最小包装码。若要扫下一袋物料，请先完成本行绑定或点「取消本行」'
    ElMessage.error(lastMsg.value)
    return
  }
  const localDup = rows.value.some((r) => (r.min_pack_no || '').trim() === pack)
  if (localDup) {
    lastOk.value = false
    lastMsg.value = `本单已绑定该最小包装码：${pack}`
    ElMessage.error(lastMsg.value)
    return
  }
  await checkMinPack({ min_pack_no: pack, receipt_no: docNo.value.trim() || undefined })
  pending.min_pack_no = pack
  syncPhase()
  lastOk.value = true
  lastMsg.value = `已绑定最小包装码 ${pack} → ${pending.material_code} ×${pending.qty}。可扫下一袋物料`
}

async function onMaterialCodeEdit(row: BatchInboundLine) {
  const code = (row.material_code || '').trim()
  if (!code) return
  try {
    const hit = await lookupMaterialProfile(code, customerId.value)
    if (!hit) {
      ElMessage.warning(`料号 ${code} 在档案/BOM 中未找到品名规格`)
      return
    }
    if (hit.material_code) row.material_code = hit.material_code
    row.material_name = hit.material_name
    row.spec = hit.spec
    if (hit.match_hint) ElMessage.warning(hit.match_hint)
    else ElMessage.success(`已带出 ${row.material_code} 的品名规格`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '带出失败')
  }
}

async function addMaterialLine(barcode: string) {
  if (pendingRow.value) {
    lastOk.value = false
    lastMsg.value = '请先绑定上一行的最小包装码，或点「取消本行」'
    ElMessage.warning(lastMsg.value)
    return
  }
  const owner = customerId.value.trim()
  const hit = await resolveInboundScan({
    customer_id: owner,
    barcode,
    default_qty: defaultQty.value,
    receipt_no: docNo.value.trim() || undefined,
  })
  const lotHint = (hit.lot_no || '').trim() ? ` 批次${hit.lot_no}` : ''
  const hint = (hit.match_hint || '').trim()
  // 每袋一行：物料扫入后不写包装码，等第②步绑定
  rows.value.unshift({
    material_code: hit.material_code,
    qty: hit.qty,
    material_name: hit.material_name || '',
    spec: hit.spec || '',
    min_pack_no: '',
    inbound_no: docNo.value.trim(),
    remark: hit.remark || (hit.lot_no ? `批次:${hit.lot_no}` : ''),
  })
  syncPhase()
  lastOk.value = true
  if (hint) {
    lastMsg.value = `${hint}。已加入 ${hit.material_code} ×${hit.qty}${lotHint} — 请扫最小包装码绑定`
    ElMessage.warning(hint)
  } else {
    lastMsg.value = `已加入 ${hit.material_code} ×${hit.qty}${lotHint}${hit.known_material ? '' : '（新品号，可改料号回车带出）'} — 请扫最小包装码绑定`
  }
}

async function onScan() {
  const owner = customerId.value.trim()
  if (!owner) {
    ElMessage.warning('请先选择客户')
    return
  }
  const code = scanText.value.trim()
  if (!code) return
  if (scanning.value) return
  if (autoScanTimer) {
    clearTimeout(autoScanTimer)
    autoScanTimer = undefined
  }
  scanning.value = true
  try {
    if (scanPhase.value === 'pack') {
      await bindMinPack(code)
    } else {
      await addMaterialLine(code)
    }
    scanText.value = ''
  } catch (e) {
    lastOk.value = false
    lastMsg.value = e instanceof Error ? e.message : '扫码失败'
    ElMessage.error(lastMsg.value)
    scanText.value = ''
  } finally {
    scanning.value = false
    focusScan()
  }
}

async function onSubmit() {
  const owner = customerId.value.trim()
  if (!owner) {
    ElMessage.error('请选择客户')
    return
  }
  const receiptNo = docNo.value.trim()
  if (!receiptNo) {
    ElMessage.error('请填写单据号')
    return
  }
  if (!receiver.value.trim()) {
    ElMessage.error('请填写接收人')
    return
  }
  if (pendingRow.value) {
    ElMessage.error('还有行未绑定最小包装码，请先绑定或删除该行')
    return
  }
  const items = rows.value
    .map((r) => ({
      material_code: (r.material_code || '').trim(),
      qty: Number(r.qty),
      remark: (r.remark || '').trim(),
      material_name: (r.material_name || '').trim(),
      spec: (r.spec || '').trim(),
      inbound_no: receiptNo,
      min_pack_no: (r.min_pack_no || '').trim(),
    }))
    .filter((r) => r.material_code && r.qty > 0 && r.min_pack_no)
  if (!items.length) {
    ElMessage.error('请先完成「扫物料 + 绑最小包装码」至少一行')
    return
  }
  if (items.length !== rows.value.length) {
    ElMessage.error('每一行都必须绑定最小包装码')
    return
  }
  saving.value = true
  try {
    const res = await batchInbound(owner, items, {
      ref_no: receiptNo,
      remark: batchRemark.value.trim(),
      giver: '',
      receiver: receiver.value.trim(),
      so_id: routeSoId.value || undefined,
    })
    const errs = res.errors || []
    if (errs.length) {
      const detail = errs
        .slice(0, 15)
        .map((e) => `${e.material_code || '—'}：${e.error}`)
        .join('\n')
      await ElMessageBox.alert(`成功 ${res.success_count} 行，失败 ${errs.length} 行：\n${detail}`, '部分失败', {
        type: 'warning',
      })
    } else {
      ElMessage.success(`已提交 ${res.success_count} 行到客户 ${owner}，单据 ${res.ref_no} 待审核`)
      rows.value = []
      docNo.value = ''
      batchRemark.value = ''
      scanPhase.value = 'material'
      lastMsg.value = '提交成功，可继续选客户扫码'
      lastOk.value = true
      const step = await offerNextStep(
        router,
        {
          ...NextStepPresets.afterMaterialInboundSubmitted({
            q: res.ref_no || String(route.query.q || '') || undefined,
          }),
          primary: { label: '去入库审核', run: () => backToList() },
          laterText: '继续扫码',
        },
      )
      if (step === 'primary') return
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '提交失败')
  } finally {
    saving.value = false
    focusScan()
  }
}

function pickCustomerForSo(so: { customer_code?: string; customer_name?: string }) {
  const code = (so.customer_code || '').trim().toUpperCase()
  const name = (so.customer_name || '').trim()
  if (code) {
    const byCode = customers.value.find((c) => c.id.toUpperCase() === code)
    if (byCode) return byCode.id
  }
  if (name) {
    const byName = customers.value.find(
      (c) => c.name === name || c.name.includes(name) || name.includes(c.name),
    )
    if (byName) return byName.id
  }
  return ''
}

async function bootstrapCustomerFromRoute() {
  const sid = Number(route.query.so_id || 0)
  csLockedOwner.value = ''
  if (!(sid > 0)) return
  try {
    const so = await fetchSalesOrder(sid)
    const src = String((so as { material_source?: string }).material_source || '').trim()
    const isCs = ['客供', 'customer', 'customer_supply', 'cust'].includes(src)
    const code = (so.customer_code || '').trim().toUpperCase()
    if (isCs && code) {
      csLockedOwner.value = code
      customerId.value = code
      if (!customers.value.some((c) => c.id.toUpperCase() === code)) {
        setCustomers([{ id: code, name: `${so.customer_name || code}（订单客户）` }, ...customers.value])
      }
      lastMsg.value = `客供单货主已锁定 ${code}，请先扫物料编码`
      lastOk.value = true
      return
    }
    if (customerId.value) return
    const hit = pickCustomerForSo(so)
    if (hit) {
      customerId.value = hit
      lastMsg.value = '已按销售订单锁定客户，请先扫物料编码'
      lastOk.value = true
    }
  } catch {
    /* 仍可人工选 */
  }
}

onMounted(async () => {
  receiver.value = auth.user?.display_name || auth.user?.username || ''
  try {
    setCustomers(await fetchWarehouseCustomers())
  } catch {
    /* ignore */
  }
  await bootstrapCustomerFromRoute()
  focusScan()
})

watch(
  () => [route.query.so_id, route.query.q],
  () => {
    void bootstrapCustomerFromRoute().then(() => focusScan())
  },
)
</script>

<style scoped>
.head-form {
  margin-bottom: 8px;
}
.scan-box {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 12px 14px;
  margin-bottom: 12px;
}
.scan-box.locked {
  opacity: 0.85;
}
.scan-box.awaiting {
  border-color: #f59e0b;
  background: #fffbeb;
}
.scan-label {
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  margin-bottom: 6px;
}
.pending-tip {
  margin-bottom: 8px;
  font-size: 13px;
  color: #b45309;
  font-weight: 600;
}
.scan-row {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.scan-row .el-input {
  flex: 1;
  min-width: 220px;
}
.scan-hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.scan-msg {
  margin-top: 8px;
  font-size: 13px;
}
.scan-msg.ok {
  color: #16a34a;
}
.scan-msg.err {
  color: #dc2626;
}
.batch-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.cell-muted {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.footer {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
:deep(.row-pending-pack) {
  background: #fffbeb !important;
}
</style>
