<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ pageTitle }}</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            请选择客户货主；单据号请手工填写。审核通过后库存才会增加。日常请优先用「扫码入库」。
            客供订单货主锁定为订单客户码。早到料先入该客户货主。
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
          v-if="manualCsBlocked"
          type="warning"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          title="手工入库不能选客供货主"
        >
          <div style="margin-top: 6px">
            本单为客供（货主 {{ manualCsBlocked }}）。请改用扫码入库，货主会锁定为订单客户。
          </div>
        </el-alert>
        <el-alert
          v-else-if="csLockedOwner"
          type="info"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          title="本单为客供：货主锁定为订单客户"
        >
          <div style="margin-top: 6px">
            货主 {{ csLockedOwner }}。导入入库可入该客户货主；手工入库不走客供。
          </div>
        </el-alert>
        <el-form label-width="72px" size="small">
          <el-form-item label="客户" required>
            <el-select
              v-model="customerId"
              filterable
              :filter-method="filterCustomer"
              placeholder="客户码/名称（如 139）"
              style="width: 280px"
              :disabled="!!csLockedOwner"
              @visible-change="onCustomerDropdown"
            >
              <el-option
                v-for="c in customerOptions"
                :key="c.id"
                :label="warehouseCustomerLabel(c)"
                :value="c.id"
              />
            </el-select>
            <span class="cell-muted" style="margin-left: 8px">
              {{ csLockedOwner ? `已锁定 ${csLockedOwner}` : '入库进入该客户独立库存' }}
            </span>
          </el-form-item>
          <el-form-item label="单据号" required>
            <el-input v-model="docNo" placeholder="手工填写，勿用系统自动号" style="width: 220px" maxlength="64" />
          </el-form-item>
          <el-form-item label="接收人" required>
            <el-input v-model="receiver" placeholder="仓管签收人" style="width: 220px" />
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="batchRemark" placeholder="整批备注（可选）" style="max-width: 480px" />
          </el-form-item>
        </el-form>

        <div class="batch-toolbar">
          <el-upload
            :auto-upload="false"
            :show-file-list="false"
            accept=".xlsx,.xlsm"
            :disabled="parsing"
            @change="onFileChange"
          >
            <el-button type="primary" size="small" :loading="parsing">导入 Excel</el-button>
          </el-upload>
          <el-button size="small" link type="primary" :loading="tplLoading" @click="onDownloadTemplate">下载导入模板</el-button>
          <el-button size="small" @click="addRow">手动添加一行</el-button>
          <span class="cell-muted">表头需含「物料编码」「数量」。可含「入库号」「条码号」；品名、规格按料号自动带出；单次最多 10000 行</span>
        </div>

        <div v-if="importInfo" class="import-info">{{ importInfo }}</div>

        <el-table :data="rows" border size="small" height="100%">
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
              <el-input
                v-if="col.key === 'inbound_no'"
                v-model="row.inbound_no"
                placeholder="同单据号"
                @change="syncDocNoFromRows"
              />
              <el-input
                v-else-if="col.key === 'material_code'"
                v-model="row.material_code"
                placeholder="料号"
                @change="onCodeChange(row)"
              />
              <el-input-number
                v-else-if="col.key === 'qty'"
                v-model="row.qty"
                :min="0"
                :precision="4"
                controls-position="right"
                style="width: 100%"
              />
              <el-input v-else-if="col.key === 'material_name'" v-model="row.material_name" placeholder="按料号带出" />
              <el-input v-else-if="col.key === 'spec'" v-model="row.spec" placeholder="按料号带出" />
              <el-input v-else-if="col.key === 'min_pack_no'" v-model="row.min_pack_no" placeholder="条码号" />
              <el-input v-else-if="col.key === 'remark'" v-model="row.remark" placeholder="可选" />
              <span v-else />
            </template>
          </el-table-column>
          <el-table-column width="56" align="center">
            <template #default="{ $index }">
              <el-button link type="danger" @click="rows.splice($index, 1)">删</el-button>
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
          <el-button type="primary" :loading="saving" :disabled="!!manualCsBlocked" @click="onSubmit">提交审核</el-button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { UploadFile } from 'element-plus'
import { ElMessage, ElMessageBox } from 'element-plus'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import { applyMaterialProfile, batchInbound, downloadInboundTemplate, fetchWarehouseCustomers, parseInboundExcel } from '@/api/warehouse'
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
  { key: 'inbound_no', label: '入库号', width: 140 },
  { key: 'material_code', label: '物料编码', width: 140 },
  { key: 'qty', label: '数量', width: 140 },
  { key: 'material_name', label: '品名', width: 120 },
  { key: 'spec', label: '规格', width: 120 },
  { key: 'min_pack_no', label: '条码号', width: 140 },
  { key: 'remark', label: '备注', width: 120 },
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
  tableKey: 'warehouse.material-inbound-entry',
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
const customerId = ref(String(route.params.ownerCode || '').trim().toUpperCase())
const csLockedOwner = ref('')
const manualCsBlocked = ref('')
const CS_OWNER_WORDS = new Set(['客供', 'customer', 'customer_supply', 'cust', 'cus'])
const manual = computed(() => route.path.endsWith('/manual'))
const pageTitle = computed(() => {
  const code = customerId.value || '物料'
  return `${code} ${manual.value ? '手动入库' : '导入入库'}`
})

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

const saving = ref(false)
const parsing = ref(false)
const tplLoading = ref(false)
const docNo = ref('')
const batchRemark = ref('')
const receiver = ref('')
const importInfo = ref('')
const rows = ref<BatchInboundLine[]>([])

function emptyRow(): BatchInboundLine {
  return { material_code: '', qty: 0, remark: '', material_name: '', spec: '', inbound_no: '', min_pack_no: '' }
}

function addRow() {
  rows.value.push(emptyRow())
}

function onCodeChange(row: BatchInboundLine) {
  void applyMaterialProfile(row, customerId.value)
}

function syncDocNoFromRows() {
  const nos = [...new Set(rows.value.map((r) => (r.inbound_no || '').trim()).filter(Boolean))]
  if (nos.length === 1 && !docNo.value.trim()) {
    docNo.value = nos[0]
  }
}

function formatCreatedHint(createdCount: number, createdCodes: string[]) {
  if (!createdCount) return ''
  const sample = createdCodes.slice(0, 5).join('、')
  const more = createdCodes.length > 5 ? ` 等 ${createdCount} 个` : ''
  return `，其中新建料号 ${createdCount} 条${sample ? `（${sample}${more}）` : ''}`
}

function backToList() {
  const soId = Number(route.query.so_id || 0)
  const parts = [soId > 0 ? `so_id=${soId}` : '', route.query.q ? `q=${encodeURIComponent(String(route.query.q))}` : ''].filter(Boolean)
  const path = parts.length ? `/warehouse/material-inbounds?${parts.join('&')}` : '/warehouse/material-inbounds'
  tabs.openTab(path, '物料入库')
  router.push(path)
}

async function onDownloadTemplate() {
  tplLoading.value = true
  try {
    await downloadInboundTemplate()
    ElMessage.success('模板已开始下载')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下载失败')
  } finally {
    tplLoading.value = false
  }
}

async function onFileChange(uploadFile: UploadFile) {
  const raw = uploadFile.raw
  if (!raw) return
  parsing.value = true
  importInfo.value = ''
  try {
    const res = await parseInboundExcel(raw)
    // 品名/规格已由后端 parse-excel 批量带出，勿再逐行并发查档案（会打挂网关）
    rows.value = res.items.map((item) => ({
      material_code: item.material_code,
      qty: item.qty,
      remark: item.remark || '',
      material_name: item.material_name || '',
      spec: item.spec || '',
      inbound_no: item.inbound_no || '',
      min_pack_no: item.min_pack_no || '',
    }))
    syncDocNoFromRows()
    const errCount = res.errors?.length || 0
    importInfo.value = `已从 Excel 解析 ${res.parsed_count} 行${res.header_row ? `（表头在第 ${res.header_row} 行）` : ''}${errCount ? `，${errCount} 行数量无效已跳过` : ''}`
    ElMessage.success(`已导入 ${res.parsed_count} 行`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '解析失败')
  } finally {
    parsing.value = false
  }
}

async function onSubmit() {
  if (manual.value && manualCsBlocked.value) {
    ElMessage.error(`手工入库不能选客供货主 ${manualCsBlocked.value}，请改用扫码入库`)
    return
  }
  const owner = customerId.value.trim()
  if (manual.value && CS_OWNER_WORDS.has(owner.toLowerCase())) {
    ElMessage.error('手工入库不能选择客供货主，请改用扫码入库')
    return
  }
  if (!owner) {
    ElMessage.error('请选择客户')
    return
  }
  let receiptNo = docNo.value.trim()
  const lineNos = [...new Set(rows.value.map((r) => (r.inbound_no || '').trim()).filter(Boolean))]
  if (!receiptNo && lineNos.length === 1) {
    receiptNo = lineNos[0]
    docNo.value = receiptNo
  }
  if (!receiptNo) {
    ElMessage.error('请填写单据号或在表内填写入库号')
    return
  }
  if (lineNos.length > 1 && lineNos.some((n) => n !== receiptNo)) {
    ElMessage.error('表内入库号不一致，请统一为同一单据号')
    return
  }
  if (!receiver.value.trim()) {
    ElMessage.error('请填写接收人')
    return
  }
  const items = rows.value
    .map((r) => ({
      material_code: r.material_code.trim(),
      qty: Number(r.qty),
      remark: r.remark?.trim() || '',
      material_name: r.material_name?.trim() || '',
      spec: r.spec?.trim() || '',
      inbound_no: r.inbound_no?.trim() || receiptNo,
      min_pack_no: r.min_pack_no?.trim() || '',
    }))
    .filter((r) => r.material_code && r.qty > 0)
  if (!items.length) {
    ElMessage.error('请先导入 Excel 或填写至少一行有效来料')
    return
  }
  if (items.length > 10000) {
    ElMessage.error('单次最多提交 10000 行，请拆分后导入')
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
      entry: manual.value ? 'manual' : 'import',
    })
    const errs = res.errors || []
    const createdCount = res.created_count || 0
    const createdCodes = res.created_codes || []
    const createdHint = formatCreatedHint(createdCount, createdCodes)
    if (errs.length) {
      const detail = errs
        .slice(0, 20)
        .map((e) => `第${e.row ?? '?'}行 ${e.material_code || '—'}：${e.error}`)
        .join('\n')
      const more = errs.length > 20 ? `\n…另有 ${errs.length - 20} 条` : ''
      await ElMessageBox.alert(
        `成功 ${res.success_count} 条${createdHint}，单据号 ${res.ref_no}\n失败 ${errs.length} 条：\n\n${detail}${more}`,
        '部分来料失败',
        { confirmButtonText: '知道了', type: 'warning' },
      )
      const failedCodes = new Set(errs.map((e) => (e.material_code || '').trim()).filter(Boolean))
      rows.value = rows.value.filter((r) => failedCodes.has(r.material_code.trim()))
      return
    }
    ElMessage.success(`已提交 ${res.success_count} 行到 ${owner}，单据 ${res.ref_no} 待审核`)
    rows.value = manual.value ? [emptyRow()] : []
    importInfo.value = ''
    batchRemark.value = ''
    docNo.value = ''
    await offerNextStep(
      router,
      {
        ...NextStepPresets.afterMaterialInboundSubmitted({
          q: res.ref_no || String(route.query.q || '') || undefined,
        }),
        primary: { label: '去入库审核', run: () => backToList() },
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '入账失败')
  } finally {
    saving.value = false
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
  manualCsBlocked.value = ''
  if (!(sid > 0)) return
  try {
    const so = await fetchSalesOrder(sid)
    const src = String((so as { material_source?: string }).material_source || '').trim()
    const isCs = ['客供', 'customer', 'customer_supply', 'cust'].includes(src)
    const code = (so.customer_code || '').trim().toUpperCase()
    if (isCs && code && manual.value) {
      manualCsBlocked.value = code
      if (customerId.value.toUpperCase() === code) customerId.value = ''
      return
    }
    if (isCs && code) {
      csLockedOwner.value = code
      customerId.value = code
      // 下拉里没有该码时也强制写入，提交靠后端校验
      if (!customers.value.some((c) => c.id.toUpperCase() === code)) {
        setCustomers([{ id: code, name: `${so.customer_name || code}（订单客户）` }, ...customers.value])
      }
      return
    }
    const hit = pickCustomerForSo(so)
    if (hit) customerId.value = hit
  } catch {
    /* 仍可人工选 */
  }
}

onMounted(async () => {
  receiver.value = auth.user?.display_name || auth.user?.username || ''
  try {
    setCustomers(await fetchWarehouseCustomers())
    await bootstrapCustomerFromRoute()
    if (!customerId.value && customers.value.length) {
      customerId.value = customers.value[0].id
    }
  } catch {
    /* 下拉失败仍可手工填码场景：保持空并提示提交时校验 */
  }
  if (manual.value) rows.value = [emptyRow()]
})

watch(
  () => route.query.so_id,
  () => {
    void bootstrapCustomerFromRoute()
  },
)
</script>

<style scoped>
.batch-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.import-info {
  font-size: 12px;
  color: #16a34a;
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
</style>
