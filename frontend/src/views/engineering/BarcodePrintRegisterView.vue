<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">条码打印登记</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            手工补录条码打印号段；已关闭共享盘同步，避免覆盖现场登记。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <el-button v-if="canAdd" type="primary" @click="openManual()">手工补录</el-button>
          <el-button title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">列设置</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" class="bp-filter" @submit.prevent="onSearch">
          <el-form-item label="关键词">
            <el-input v-model="filters.q" clearable placeholder="订单/料号/机型/条码" style="width: 220px" @keyup.enter="onSearch" />
          </el-form-item>
          <el-form-item label="条码查单">
            <el-input v-model="filters.barcode" clearable placeholder="整段条码" style="width: 300px" @keyup.enter="onSearch" />
          </el-form-item>
          <el-form-item label="客户代码">
            <el-input v-model="filters.machine_code" clearable placeholder="如 A139" style="width: 100px" />
          </el-form-item>
          <el-form-item label="来源">
            <el-select v-model="filters.source_type" clearable placeholder="全部" style="width: 130px">
              <el-option label="景立创条码" value="jlc_print" />
              <el-option label="客供条码" value="customer_supply" />
              <el-option label="手工" value="manual" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="onSearch">查询</el-button>
            <el-button @click="onReset">重置</el-button>
          </el-form-item>
        </el-form>

        <el-alert
          v-if="lookupTip"
          :title="lookupTip"
          type="success"
          show-icon
          :closable="true"
          style="margin-bottom: 10px"
          @close="lookupTip = ''"
        />

        <el-table v-loading="loading" :data="rows" border stripe size="small" height="100%">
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
              <span v-if="col.key === 'source_type'">{{ sourceLabel(row.source_type) }}</span>
              <el-tag
                v-else-if="col.key === 'parse_status'"
                :type="row.parse_status === 'ok' ? 'success' : 'warning'"
                size="small"
              >
                {{ row.parse_status || '—' }}
              </el-tag>
              <span v-else>{{ col.prop ? row[col.prop as keyof BarcodePrintRecord] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button v-if="canEdit" link type="primary" @click="openEdit(row)">修改</el-button>
              <el-button v-if="canDelete" link type="danger" @click="onDelete(row)">删除</el-button>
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

        <div style="margin-top: 10px; display: flex; justify-content: flex-end">
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            :page-sizes="[20, 50, 100]"
            layout="total, sizes, prev, pager, next"
            small
            background
            @current-change="onPageChange"
            @size-change="onPageSizeChange"
          />
        </div>
      </div>
    </div>

    <el-dialog v-model="manualOpen" :title="manual.id ? '修改条码登记' : '手工补录条码区间'" width="520px" destroy-on-close>
      <el-alert
        v-if="rangeConflictMsg"
        :title="rangeConflictMsg"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-alert
        v-else-if="rangeCheckHint"
        :title="rangeCheckHint"
        type="info"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="96px">
        <el-form-item label="客户代码">
          <el-input v-model="manual.machine_code" placeholder="A139" />
        </el-form-item>
        <el-form-item label="订单号" required>
          <el-input v-model="manual.order_no" />
        </el-form-item>
        <el-form-item label="PCBA料号">
          <el-input v-model="manual.pcba_code" />
        </el-form-item>
        <el-form-item label="机型">
          <el-input v-model="manual.model_name" />
        </el-form-item>
        <el-form-item label="数量">
          <el-input-number v-model="manual.qty" :min="0" />
        </el-form-item>
        <el-form-item label="起始序列号" required>
          <el-input v-model="manual.seq_start" placeholder="输入后自动检查是否重复/重叠" @blur="checkRangeNow" />
        </el-form-item>
        <el-form-item label="结束序列号">
          <el-input
            v-model="manual.seq_end"
            placeholder="空则等于起始"
            @blur="checkRangeNow"
          />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="manual.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="manualOpen = false">取消</el-button>
        <el-button
          v-if="canEdit"
          type="primary"
          :loading="saving"
          :disabled="!!rangeConflictMsg"
          @click="onSaveManual"
        >
          保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import {
  checkBarcodePrintRange,
  deleteBarcodePrintRecord,
  fetchBarcodePrintRecords,
  lookupBarcodePrint,
  saveBarcodePrintRecord,
  type BarcodePrintRecord,
} from '@/api/barcodePrint'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('eng-barcode-print')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'machine_code', label: '客户代码', prop: 'machine_code', width: 72 },
  { key: 'source_type', label: '来源', width: 96 },
  { key: 'order_no', label: '订单号', prop: 'order_no', width: 140, tooltip: true },
  { key: 'purchase_no', label: '挂单号', prop: 'purchase_no', width: 120, tooltip: true },
  { key: 'pcba_code', label: 'PCBA料号', prop: 'pcba_code', width: 120, tooltip: true },
  { key: 'model_name', label: '机型', prop: 'model_name', width: 140, tooltip: true },
  { key: 'qty', label: '数量', prop: 'qty', width: 70, align: 'right' },
  { key: 'seq_start', label: '起始序列号', prop: 'seq_start', width: 160, tooltip: true },
  { key: 'seq_end', label: '结束序列号', prop: 'seq_end', width: 160, tooltip: true },
  { key: 'printed_at', label: '打印时间', prop: 'printed_at', width: 110 },
  { key: 'picker', label: '领取人', prop: 'picker', width: 80 },
  { key: 'parse_status', label: '解析', width: 88 },
  { key: 'source_file', label: '来源文件', prop: 'source_file', width: 140, tooltip: true },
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
  tableKey: 'engineering.barcode-print-register',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const loading = ref(false)
const saving = ref(false)
const rows = ref<BarcodePrintRecord[]>([])
const total = ref(0)
const { page, pageSize, applyPageSize, applyCurrentPage } = usePersistedPager({
  key: 'eng.barcode-print',
  defaultPageSize: 50,
})
const lookupTip = ref('')
const filters = reactive({
  q: '',
  barcode: '',
  machine_code: '',
  source_type: '',
})

const manualOpen = ref(false)
const rangeConflictMsg = ref('')
const rangeCheckHint = ref('')
const rangeChecking = ref(false)
let rangeCheckTimer: ReturnType<typeof setTimeout> | null = null
const manual = reactive({
  id: 0,
  machine_code: '',
  order_no: '',
  pcba_code: '',
  model_name: '',
  qty: 0,
  seq_start: '',
  seq_end: '',
  remark: '',
})

function resetManualForm() {
  manual.id = 0
  manual.machine_code = filters.machine_code || ''
  manual.order_no = ''
  manual.pcba_code = ''
  manual.model_name = ''
  manual.qty = 0
  manual.seq_start = ''
  manual.seq_end = ''
  manual.remark = ''
  rangeConflictMsg.value = ''
  rangeCheckHint.value = ''
}

async function checkRangeNow() {
  const start = manual.seq_start.trim()
  if (!start) {
    rangeConflictMsg.value = ''
    rangeCheckHint.value = ''
    return
  }
  rangeChecking.value = true
  try {
    const res = await checkBarcodePrintRange({
      seq_start: start,
      seq_end: manual.seq_end.trim() || start,
      exclude_id: manual.id > 0 ? manual.id : undefined,
    })
    if (res.conflict) {
      rangeConflictMsg.value = res.message || '条码号段已被使用'
      rangeCheckHint.value = ''
    } else {
      rangeConflictMsg.value = ''
      rangeCheckHint.value = res.parseable
        ? '号段可用（未与已有登记重叠）'
        : res.message || ''
    }
  } catch (e) {
    rangeConflictMsg.value = ''
    rangeCheckHint.value = e instanceof Error ? e.message : '号段检查失败'
  } finally {
    rangeChecking.value = false
  }
}

function scheduleRangeCheck() {
  if (rangeCheckTimer) clearTimeout(rangeCheckTimer)
  rangeCheckTimer = setTimeout(() => {
    void checkRangeNow()
  }, 400)
}

watch(
  () => [manual.seq_start, manual.seq_end, manualOpen.value],
  () => {
    if (!manualOpen.value) return
    scheduleRangeCheck()
  },
)

function sourceLabel(v: string) {
  if (v === 'jlc_print') return '景立创'
  if (v === 'customer_supply') return '客供'
  if (v === 'manual') return '手工'
  return v || '—'
}

async function load() {
  loading.value = true
  lookupTip.value = ''
  try {
    if (filters.barcode.trim()) {
      const hit = await lookupBarcodePrint(filters.barcode.trim())
      if (hit.ok) {
        lookupTip.value = `条码 ${hit.barcode} → 订单 ${hit.order_no || hit.purchase_no} · ${hit.machine_code || ''} · 流水 ${hit.seq_from}-${hit.seq_to}`
      } else {
        lookupTip.value = hit.message || '未匹配'
      }
    }
    const data = await fetchBarcodePrintRecords({
      q: filters.q,
      barcode: filters.barcode,
      machine_code: filters.machine_code,
      source_type: filters.source_type,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  void load()
}

function onReset() {
  filters.q = ''
  filters.barcode = ''
  filters.machine_code = ''
  filters.source_type = ''
  page.value = 1
  void load()
}

function onPageChange(p: number) {
  if (!applyCurrentPage(p)) return
  void load()
}

function onPageSizeChange(size: number) {
  if (!applyPageSize(size)) return
  void load()
}

function openManual() {
  resetManualForm()
  manualOpen.value = true
}

function openEdit(row: BarcodePrintRecord) {
  if (!row?.id) return
  manual.id = Number(row.id) || 0
  manual.machine_code = String(row.machine_code || '')
  manual.order_no = String(row.order_no || '')
  manual.pcba_code = String(row.pcba_code || '')
  manual.model_name = String(row.model_name || '')
  manual.qty = Number(row.qty) || 0
  manual.seq_start = String(row.seq_start || '')
  manual.seq_end = String(row.seq_end || '')
  manual.remark = String(row.remark || '')
  manualOpen.value = true
}

async function onSaveManual() {
  if (!manual.order_no.trim() || !manual.seq_start.trim()) {
    ElMessage.warning('请填写订单号和起始序列号')
    return
  }
  await checkRangeNow()
  if (rangeConflictMsg.value) {
    ElMessage.error(rangeConflictMsg.value)
    return
  }
  saving.value = true
  try {
    const body: Record<string, unknown> = {
      machine_code: manual.machine_code,
      order_no: manual.order_no,
      pcba_code: manual.pcba_code,
      model_name: manual.model_name,
      qty: manual.qty,
      seq_start: manual.seq_start,
      seq_end: manual.seq_end,
      remark: manual.remark,
    }
    if (manual.id > 0) body.id = manual.id
    const r = await saveBarcodePrintRecord(body)
    if (r.parse_status !== 'ok') {
      ElMessage.warning(r.parse_message || '已保存但区间解析异常')
    } else {
      ElMessage.success(manual.id > 0 ? '已修改' : '已保存')
    }
    manualOpen.value = false
    await load()
  } catch (e) {
    const msg = e instanceof Error ? e.message : '保存失败'
    ElMessage.error(msg)
    if (/重复|已被使用|重叠/.test(msg)) {
      rangeConflictMsg.value = msg
    }
  } finally {
    saving.value = false
  }
}

async function onDelete(row: BarcodePrintRecord) {
  if (!row?.id) return
  try {
    await ElMessageBox.confirm(
      `删除登记「${row.order_no || row.id}」${row.seq_start ? `（${row.seq_start}${row.seq_end ? ' ~ ' + row.seq_end : ''}）` : ''}？`,
      '删除记录',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteBarcodePrintRecord(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

onMounted(() => {
  void load()
})
</script>

<style scoped>
.bp-filter {
  margin-bottom: 8px;
}
</style>
