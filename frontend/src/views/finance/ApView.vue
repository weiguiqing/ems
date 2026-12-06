<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">应付统计 / 付款申请</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            采购/委外/其他费用 → 勾选申请 → 审批 → 付款过账扣账户
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap">
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button @click="load">刷新</el-button>
          <el-button v-if="canAdd" @click="oeOpen = true">其他费用</el-button>
          <el-button v-if="canAdd" type="primary" :disabled="!selected.length" @click="onRequest">生成付款申请</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table :data="summary" border size="small" style="margin-bottom: 16px" max-height="160">
          <el-table-column prop="supplier_name" label="供应商汇总" />
          <el-table-column prop="open_amount" label="未付" width="120" />
          <el-table-column prop="count" label="笔数" width="80" />
        </el-table>
        <el-table
          v-loading="loading"
          :data="items"
          border
          stripe
          size="small"
          @selection-change="(rows: ApItem[]) => (selected = rows)"
        >
          <el-table-column type="selection" width="42" :selectable="(r: ApItem) => r.open_amount > 0 && r.status !== 'void'" />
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
                v-if="canVoidAp(row)"
                link
                type="danger"
                size="small"
                @click="onVoidAp(row)"
              >
                作废
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <h3 style="font-size: 14px; margin: 20px 0 8px">付款申请</h3>
        <el-table :data="requests" border size="small">
          <el-table-column prop="request_no" label="申请单号" width="140" />
          <el-table-column prop="supplier_name" label="供应商" width="140" />
          <el-table-column prop="amount" label="金额" width="100" />
          <el-table-column prop="status" label="状态" width="100" />
          <el-table-column v-if="canOps" label="操作" width="400" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="canAudit && row.status === 'submitted'"
                link
                type="success"
                @click="onApprove(row, true)"
              >
                审批通过
              </el-button>
              <el-button
                v-if="canAudit && row.status === 'submitted'"
                link
                type="danger"
                @click="onApprove(row, false)"
              >
                驳回
              </el-button>
              <el-button v-if="row.status === 'approved'" link type="primary" @click="onPay(row)">生成并过账付款</el-button>
              <el-button v-if="(row.status === 'approved') && canUnaudit" link type="warning" @click="onReverseRequest(row)">反审申请</el-button>
              <el-button
                v-if="(row.status === 'paid' && row.payment_id) && canUnaudit"
                link
                type="danger"
                @click="onReversePay(row)"
              >
                反审付款
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-dialog v-model="oeOpen" title="其他费用支出" width="420px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="供应商"><el-input v-model="oe.supplier_name" /></el-form-item>
        <el-form-item label="金额"><el-input-number v-model="oe.amount" :min="0.01" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="oe.remark" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="oeOpen = false">取消</el-button>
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
    approvePaymentRequest,
  createOtherExpense,
  createPaymentFromRequest,
  createPaymentRequest,
  fetchAccounts,
  fetchAp,
  fetchPaymentRequests,
  postPayment,
  reversePayment,
  reversePaymentRequest,
  voidAp,
  type ApItem,
  type PaymentRequest 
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
  { key: 'supplier_name', label: '供应商', prop: 'supplier_name', width: 140 },
  { key: 'amount', label: '金额', prop: 'amount', width: 100 },
  { key: 'open_amount', label: '未付', prop: 'open_amount', width: 100 },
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
  tableKey: 'finance.ap',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const loading = ref(false)
const saving = ref(false)
const items = ref<ApItem[]>([])
const summary = ref<Array<{ supplier_name: string; open_amount: number; count: number }>>([])
const selected = ref<ApItem[]>([])
const requests = ref<PaymentRequest[]>([])
const bankId = ref(0)
const oeOpen = ref(false)
const oe = reactive({ supplier_name: '', amount: 100, remark: '' })

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const [ap, pr, acc] = await Promise.all([fetchAp(), fetchPaymentRequests(), fetchAccounts()])
    items.value = ap.items || []
    summary.value = ap.summary || []
    requests.value = pr.items || []
    bankId.value = acc.items?.find((a) => a.code === 'BANK-MAIN')?.id || acc.items?.[0]?.id || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function onRequest() {
  try {
    const r = await createPaymentRequest(selected.value.map((x) => x.id))
    ElMessage.success(`已提交申请 ${r.request_no}`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onApprove(row: PaymentRequest, approve: boolean) {
  try {
    await approvePaymentRequest(row.id, approve)
    ElMessage.success(approve ? '已审批' : '已驳回')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onPay(row: PaymentRequest) {
  try {
    // 反审后保留 payment_id：直接重过账，避免再生成付款单
    if (row.payment_id) {
      const pay = await postPayment(row.payment_id)
      ElMessage.success(`付款已过账 ${pay.payment_no}`)
    } else {
      const pay = await createPaymentFromRequest(row.id, bankId.value)
      await postPayment(pay.id)
      ElMessage.success(`付款已过账 ${pay.payment_no}`)
    }
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReversePay(row: PaymentRequest) {
  if (!row.payment_id) return
  try {
    await reversePayment(row.payment_id)
    ElMessage.success('付款已反审，申请回已审批')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

async function onReverseRequest(row: PaymentRequest) {
  try {
    await ElMessageBox.confirm(`反审付款申请 ${row.request_no}？将回待审批。`, '反审申请', {
      type: 'warning',
      confirmButtonText: '反审',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await reversePaymentRequest(row.id)
    ElMessage.success('申请已反审，回待审批')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

async function onOther() {
  saving.value = true
  try {
    await createOtherExpense({ ...oe })
    ElMessage.success('已记其他费用应付')
    oeOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

function canVoidAp(row: ApItem) {
  return (row.status || '') !== 'void' && Number(row.settled_amount || 0) <= 0
}

async function onVoidAp(row: ApItem) {
  try {
    await ElMessageBox.confirm(`作废应付 ${row.source_no}？未核销才可作废。`, '作废应付', {
      type: 'warning',
      confirmButtonText: '作废',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await voidAp(row.id)
    ElMessage.success('已作废')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '作废失败')
  }
}

usePageReload(load)
</script>
