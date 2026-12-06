<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ warehouseName }}</h2>
          <p class="fg-sub">
            仓码 {{ warehouseCode }} · 对应「{{ categoryLabel }}」成品结存（订单数 − 已送货 + 退货口径）
          </p>
        </div>
        <div class="fg-actions">
          <el-input
            v-model="q"
            clearable
            size="small"
            placeholder="单号/客户/料号"
            style="width: 220px"
            @keyup.enter="load"
          />
          <el-button size="small" type="primary" :loading="loading" @click="onSearch">查询</el-button>
          <el-button size="small" :loading="loading" @click="load">刷新</el-button>
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button size="small" @click="goOrders">打开{{ categoryLabel }}</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-table
          v-loading="loading"
          :data="flatRows"
          border
          stripe
          size="small"
          height="100%"
          empty-text="暂无自购料成品结存"
        >
          <el-table-column type="index" label="序号" width="56" :index="(i: number) => (page - 1) * pageSize + i + 1" />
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
              <span v-if="col.key === 'so_no'">{{ row.so.so_no }}</span>
              <span v-else-if="col.key === 'customer_name'">{{ row.so.customer_name }}</span>
              <span v-else-if="col.key === 'material_code'">{{ row.line.material_code }}</span>
              <span v-else-if="col.key === 'material_name'">{{ row.line.material_name }}</span>
              <span v-else-if="col.key === 'spec'">{{ row.line.spec }}</span>
              <span v-else-if="col.key === 'unit'">{{ row.line.unit }}</span>
              <span v-else-if="col.key === 'qty'">{{ num(row.line.qty) }}</span>
              <span v-else-if="col.key === 'shipped_qty'">{{ num(row.line.shipped_qty) }}</span>
              <span v-else-if="col.key === 'return_qty'">{{ num(row.line.return_qty) }}</span>
              <span v-else-if="col.key === 'stock'" :class="{ 'is-neg': stockOf(row.line) < 0 }">
                {{ stockOf(row.line) }}
              </span>
              <span v-else-if="col.key === 'status'">{{ row.so.status_name || row.so.status || '—' }}</span>
              <span v-else />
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

        <div class="fg-pager">
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            :page-sizes="[20, 50, 100, 200]"
            layout="total, sizes, prev, pager, next"
            small
            background
            @current-change="onPageChange"
            @size-change="onPageSizeChange"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { fetchSalesOrders, type SalesOrder, type SalesOrderLine } from '@/api/sales'

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'so_no', label: '订单号', width: 150, tooltip: true },
  { key: 'customer_name', label: '客户', width: 120, tooltip: true },
  { key: 'material_code', label: '货品编号', width: 120, tooltip: true },
  { key: 'material_name', label: '货品名称', width: 130, tooltip: true },
  { key: 'spec', label: '规格', width: 120, tooltip: true },
  { key: 'unit', label: '单位', width: 64 },
  { key: 'qty', label: '订单数量', width: 90, align: 'right' },
  { key: 'shipped_qty', label: '已送货', width: 90, align: 'right' },
  { key: 'return_qty', label: '退货数', width: 80, align: 'right' },
  { key: 'stock', label: '仓结存', width: 90, align: 'right' },
  { key: 'status', label: '状态', width: 90 },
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
  tableKey: 'warehouse.fg-category',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const router = useRouter()

const CATEGORY_LABELS: Record<string, string> = {
  board: '单板订单',
  finished: '成品订单',
  repair: '返修订单',
  self_purchase: '自购料订单' }

const orderCategory = computed(() => {
  const c = String(route.meta.orderCategory || 'self_purchase').trim()
  return CATEGORY_LABELS[c] ? c : 'self_purchase'
})
const categoryLabel = computed(() => CATEGORY_LABELS[orderCategory.value] || '自购料订单')
const warehouseCode = computed(() => String(route.meta.warehouseCode || 'FG_SELF'))
const warehouseName = computed(() => String(route.meta.warehouseName || route.meta.title || '整机成品仓'))

type FlatRow = { _key: string; so: SalesOrder; line: SalesOrderLine }

const loading = ref(false)
const q = ref('')
const { page, pageSize, applyPageSize, applyCurrentPage } = usePersistedPager({
  key: `warehouse.fg.${warehouseCode.value || 'FG'}`,
  defaultPageSize: 50,
})
const total = ref(0)
const rows = ref<SalesOrder[]>([])

const flatRows = computed<FlatRow[]>(() => {
  const out: FlatRow[] = []
  for (const so of rows.value) {
    const lines = so.lines?.length ? so.lines : [{} as SalesOrderLine]
    lines.forEach((line, i) => {
      out.push({ _key: `${so.id}-${line.id || i}`, so, line })
    })
  }
  return out
})

function num(v: unknown) {
  const n = Number(v || 0)
  return Number.isFinite(n) ? n : 0
}

function stockOf(line: SalesOrderLine) {
  const qty = num(line.qty)
  const shipped = num(line.shipped_qty)
  const ret = num(line.return_qty)
  return Math.round((qty - shipped + ret) * 10000) / 10000
}

function goOrders() {
  router.push(`/sales/orders/${orderCategory.value === 'self_purchase' ? 'self-purchase' : orderCategory.value}`)
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const res = await fetchSalesOrders({
      q: q.value || undefined,
      order_category: orderCategory.value,
      page: page.value,
      page_size: pageSize.value })
    rows.value = res.items || []
    total.value = res.total ?? rows.value.length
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

function onPageSizeChange(size: number) {
  if (!applyPageSize(size)) return
  void load()
}

watch(orderCategory, () => {
  page.value = 1
  void load()
})

usePageReload(load)
</script>

<style scoped>
.fg-sub {
  margin: 4px 0 0;
  color: var(--erp-text-muted);
  font-size: 13px;
}
.fg-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.fg-pager {
  margin-top: 12px;
  display: flex;
  justify-content: flex-end;
}
.is-neg {
  color: var(--el-color-danger);
  font-weight: 600;
}
</style>
