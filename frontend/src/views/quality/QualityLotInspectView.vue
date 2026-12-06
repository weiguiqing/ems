<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div class="toolbar-left">
          <el-date-picker
            v-model="month"
            type="month"
            value-format="YYYY-MM"
            placeholder="年月"
            clearable
            style="width: 140px"
          />
          <el-input v-model="customer" clearable placeholder="客户" style="width: 100px" />
          <el-select v-model="judge" clearable placeholder="判定" style="width: 100px">
            <el-option label="OK" value="OK" />
            <el-option label="NG" value="NG" />
          </el-select>
          <el-input v-model="processName" clearable placeholder="工序" style="width: 100px" />
          <el-input
            v-model="keyword"
            clearable
            placeholder="订单/单板"
            style="width: 140px"
            @keyup.enter="load"
          />
          <el-button type="primary" :loading="loading" @click="onSearch">查询</el-button>
          <el-button title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">列设置</el-button>
        </div>
        <span class="muted">{{ pageTitle }} · 共 {{ total }} 条</span>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" size="small" border height="100%">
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
              <span v-if="col.key === 'inspect_date'">{{ String(row.inspect_date || '').slice(0, 10) }}</span>
              <el-tag
                v-else-if="col.key === 'judge'"
                :type="row.judge === 'NG' ? 'danger' : 'success'"
                size="small"
                effect="plain"
              >
                {{ (row.judge as string) || '—' }}
              </el-tag>
              <span v-else>{{ col.prop ? row[col.prop] : '' }}</span>
            </template>
          </el-table-column>
        </el-table>
        <div class="pager">
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            :page-sizes="[50, 100, 200]"
            layout="total, sizes, prev, pager, next"
            background
            small
            @current-change="onPageChange"
            @size-change="onSizeChange"
          />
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
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fetchQaMonthlyLotInspects } from '@/api/quality'
import { usePageReload } from '@/composables/usePageReload'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { useTabsStore } from '@/stores/tabs'

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'inspect_date', label: '日期', prop: 'inspect_date', width: 110 },
  { key: 'process_name', label: '工序', prop: 'process_name', width: 72 },
  { key: 'customer_code', label: '客户', prop: 'customer_code', width: 72 },
  { key: 'order_no', label: '订单号', prop: 'order_no', width: 140, tooltip: true },
  { key: 'board_code', label: '单板编码', prop: 'board_code', width: 120, tooltip: true },
  { key: 'submit_qty', label: '送检', prop: 'submit_qty', width: 72, align: 'right' },
  { key: 'sample_qty', label: '抽检', prop: 'sample_qty', width: 72, align: 'right' },
  { key: 'judge', label: '判定', width: 64, align: 'center' },
  { key: 'defect_qty', label: '不良数', prop: 'defect_qty', width: 72, align: 'right' },
  { key: 'defect_desc', label: '不良现象', prop: 'defect_desc', width: 160, tooltip: true },
  { key: 'inspector', label: '检验员', prop: 'inspector', width: 88 },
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
  tableKey: 'quality.lot-inspect',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const tabs = useTabsStore()
const loading = ref(false)
const month = ref('')
const customer = ref('')
const judge = ref('')
const processName = ref('')
const keyword = ref('')
const total = ref(0)
const rows = ref<Array<Record<string, unknown>>>([])
const { page, pageSize, applyPageSize, applyCurrentPage } = usePersistedPager({
  key: 'qa.lot-inspect',
  defaultPageSize: 100,
})

const reportType = computed(() => {
  const raw = Number(route.query.report_type || 4)
  return raw === 7 ? 7 : 4
})
const pageTitle = computed(() => (reportType.value === 7 ? 'DIP QA' : 'IPQC批检'))

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const out = await fetchQaMonthlyLotInspects({
      report_type: reportType.value,
      year_month: month.value || undefined,
      customer_code: customer.value || undefined,
      judge: judge.value || undefined,
      process_name: processName.value || undefined,
      keyword: keyword.value || undefined,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    })
    total.value = out.total
    rows.value = out.items
    tabs.openTab(route.fullPath, pageTitle.value)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function onSearch() {
  page.value = 1
  void load()
}

function onPageChange(p: number) {
  if (!applyCurrentPage(p)) return
  void load()
}

function onSizeChange(size: number) {
  if (!applyPageSize(size)) return
  void load()
}

watch(reportType, () => {
  page.value = 1
  void load()
})

usePageReload(load)
</script>

<style scoped>
.toolbar-left {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.erp-page-body {
  min-height: 360px;
  display: flex;
  flex-direction: column;
}
.pager {
  display: flex;
  justify-content: flex-end;
  padding: 8px 0 0;
  flex-shrink: 0;
}
</style>
