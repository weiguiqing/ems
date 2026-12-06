<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">借样还入 / 转销售</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            借出中可还入回库，或转销售生成销售订单
          </p>
        </div>
        <div style="display: flex; gap: 8px">
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button @click="load">刷新</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" border stripe size="small">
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
              <span>{{ col.prop ? row[col.prop as keyof SampleLoan] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="240" fixed="right">
            <template #default="{ row }">
              <el-button v-if="canAudit && row.status === 'lent'" link type="success" @click="onReturn(row)">还入</el-button>
              <el-button
                v-if="(row.status === 'returned' && !row.converted_so_id) && canUnaudit"
                link
                type="danger"
                @click="onReverseReturn(row)"
              >
                反审还入
              </el-button>
              <el-button
                v-if="row.status === 'lent' || row.status === 'returned'"
                link
                type="primary"
                @click="onConvert(row)"
              >
                转销售
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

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
import { computed, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage } from 'element-plus'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import {
    convertSampleLoan,
  fetchSampleLoans,
  returnSampleLoan,
  reverseSampleLoanReturn,
  type SampleLoan,
} from '@/api/aftersales'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('sales-order-board')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'loan_no', label: '借样单号', prop: 'loan_no', width: 140 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120 },
  { key: 'product_code', label: '料号', prop: 'product_code', width: 120 },
  { key: 'qty', label: '数量', prop: 'qty', width: 80 },
  { key: 'status', label: '状态', prop: 'status', width: 100 },
  { key: 'converted_so_id', label: '转SO', prop: 'converted_so_id', width: 90 },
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
  tableKey: 'aftersales.sample-loan',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const loading = ref(false)
const rows = ref<SampleLoan[]>([])

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    rows.value = (await fetchSampleLoans()).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function onReturn(row: SampleLoan) {
  try {
    await returnSampleLoan(row.id, true)
    ElMessage.success('已还入回库')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReverseReturn(row: SampleLoan) {
  try {
    await reverseSampleLoanReturn(row.id)
    ElMessage.success('还入已反审，回借出中')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

async function onConvert(row: SampleLoan) {
  try {
    const r = await convertSampleLoan(row.id, 0)
    ElMessage.success(`已转销售 ${r.sales_order.so_no}`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

usePageReload(load)
</script>
