<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">应收统计 / 收款</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            发货/其他收入 → 勾选收款 → 过账入账户并核销应收
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap">
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button @click="load">刷新</el-button>
          <el-button @click="oiOpen = true">其他收入</el-button>
          <el-button type="primary" :disabled="!selected.length" @click="onReceipt">生成并过账收款</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table :data="summary" border size="small" style="margin-bottom: 16px" max-height="160">
          <el-table-column prop="customer_name" label="客户汇总" />
          <el-table-column prop="open_amount" label="未收" width="120" />
          <el-table-column prop="count" label="笔数" width="80" />
        </el-table>
        <el-table
          v-loading="loading"
          :data="items"
          border
          stripe
          size="small"
          @selection-change="(rows: ArItem[]) => (selected = rows)"
        >
          <el-table-column type="selection" width="42" :selectable="(r: ArItem) => r.open_amount > 0 && r.status !== 'void'" />
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          />
          <el-table-column v-if="canOps" label="操作" width="90" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="canVoidAr(row)"
                link
                type="danger"
                size="small"
                @click="onVoidAr(row)"
              >
                作废
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <h3 style="font-size: 14px; margin: 20px 0 8px">收款单</h3>
        <el-table :data="receipts" border size="small">
          <el-table-column prop="receipt_no" label="收款单号" width="140" />
          <el-table-column prop="customer_name" label="客户" width="140" />
          <el-table-column prop="amount" label="金额" width="100" />
          <el-table-column prop="status" label="状态" width="90" />
          <el-table-column v-if="canOps" label="操作" width="100" fixed="right">
            <template #default="{ row }">
              <el-button v-if="(row.status === 'posted') && canUnaudit" link type="danger" @click="onReverseRc(row)">反审</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-dialog v-model="oiOpen" title="其他费用收入" width="420px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="客户"><el-input v-model="oi.customer_name" /></el-form-item>
        <el-form-item label="金额"><el-input-number v-model="oi.amount" :min="0.01" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="oi.remark" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="oiOpen = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="onOther">保存</el-button>
      </template>
    </el-dialog>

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
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, reactive, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage, ElMessageBox } from 'element-plus'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import {
    createOtherIncome,
  createReceipt,
  fetchAccounts,
  fetchAr,
  fetchReceipts,
  postReceipt,
  reverseReceipt,
  voidAr,
  type ArItem,
  type ReceiptDoc 
} from '@/api/finance'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('fin-order-confirm')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'source_no', label: '来源单号', prop: 'source_no', width: 140 },
  { key: 'source_type', label: '类型', prop: 'source_type', width: 130 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 140 },
  { key: 'amount', label: '金额', prop: 'amount', width: 100 },
  { key: 'open_amount', label: '未收', prop: 'open_amount', width: 100 },
  { key: 'status', label: '状态', prop: 'status', width: 90 },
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
  tableKey: 'finance.ar',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const loading = ref(false)
const saving = ref(false)
const items = ref<ArItem[]>([])
const summary = ref<Array<{ customer_name: string; open_amount: number; count: number }>>([])
const selected = ref<ArItem[]>([])
const receipts = ref<ReceiptDoc[]>([])
const bankId = ref(0)
const oiOpen = ref(false)
const oi = reactive({ customer_name: '', amount: 100, remark: '' })

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const [ar, rc, acc] = await Promise.all([fetchAr(), fetchReceipts(), fetchAccounts()])
    items.value = ar.items || []
    summary.value = ar.summary || []
    receipts.value = rc.items || []
    bankId.value = acc.items?.find((a) => a.code === 'BANK-MAIN')?.id || acc.items?.[0]?.id || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function onReceipt() {
  try {
    const r = await createReceipt({
      account_id: bankId.value,
      ar_ids: selected.value.map((x) => x.id) })
    await postReceipt(r.id)
    ElMessage.success(`收款已过账 ${r.receipt_no}`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReverseRc(row: ReceiptDoc) {
  try {
    await reverseReceipt(row.id)
    ElMessage.success('收款已反审，单据回草稿')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

async function onOther() {
  saving.value = true
  try {
    await createOtherIncome({ ...oi })
    ElMessage.success('已记其他收入应收')
    oiOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

function canVoidAr(row: ArItem) {
  return (row.status || '') !== 'void' && Number(row.settled_amount || 0) <= 0
}

async function onVoidAr(row: ArItem) {
  try {
    await ElMessageBox.confirm(`作废应收 ${row.source_no}？未核销才可作废。`, '作废应收', {
      type: 'warning',
      confirmButtonText: '作废',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await voidAr(row.id)
    ElMessage.success('已作废')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '作废失败')
  }
}

usePageReload(load)
</script>
