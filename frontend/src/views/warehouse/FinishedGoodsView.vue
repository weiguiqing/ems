<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ pageTitle }}</h2>
          <p class="wh-path-info">
            仅显示库存数 &gt; 0 的订单（库存数=已封箱待发数量；只看库存）。
            <template v-if="routeShipPlanId"> 当前计划 ID {{ routeShipPlanId }}。</template>
          </p>
        </div>
        <div style="display: flex; gap: 8px; align-items: center">
          <el-button v-if="routeShipPlanId" size="small" @click="clearShipPlanFilter">清除计划过滤</el-button>
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button :loading="loading" @click="loadRows">刷新</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" class="wh-filter" @submit.prevent="loadRows">
          <el-form-item label="客户">
            <el-select
              v-model="customerId"
              clearable
              filterable
              :filter-method="filterCustomer"
              placeholder="客户名称（可搜索）"
              style="width: 260px"
              @change="loadRows"
              @visible-change="onCustomerDropdown"
            >
              <el-option
                v-for="c in customerOptions"
                :key="c.id"
                :label="warehouseCustomerLabel(c)"
                :value="c.id"
              />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-input
              v-model="keyword"
              placeholder="订单号 / 机型 / 品名"
              clearable
              style="width: 220px"
              @keyup.enter="loadRows"
              @clear="loadRows"
            />
          </el-form-item>
          <el-form-item>
            <el-checkbox v-model="includeCompleted" @change="loadRows">含已结案</el-checkbox>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="loading" @click="loadRows">查询</el-button>
          </el-form-item>
        </el-form>

        <el-table
          v-loading="loading"
          :data="rows"
          border
          stripe
          size="small"
          empty-text="暂无库存订单（仅显示库存数>0）"
          row-key="line_key"
        >
          <el-table-column type="index" label="序号" width="52" :index="1" fixed />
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
              <span v-if="col.key === 'order_qty'">{{ fmtNum(row.order_qty) }}</span>
              <span v-else-if="col.key === 'receive_qty'">{{ fmtNum(row.receive_qty) }}</span>
              <span
                v-else-if="col.key === 'inbound_qty'"
                :title="`本系统：库存数 ${row.pending_qty} + 已出库 ${row.shipped_qty}（不含旧站迁移）`"
              >
                {{ row.inbound_qty }}
              </span>
              <span v-else-if="col.key === 'balance_qty'" :class="{ 'fg-balance-neg': row.balance_qty < 0 }">
                {{ fmtNum(row.balance_qty) }}
              </span>
              <span v-else-if="col.key === 'pending_qty'">{{ row.pending_qty }}</span>
              <span v-else-if="col.key === 'plan_qty'">{{ fmtNum(row.plan_qty || 0) }}</span>
              <span v-else-if="col.key === 'packed_qty'">{{ row.packed_qty ?? row.inbound_qty ?? 0 }}</span>
              <span v-else-if="col.key === 'box_count'">{{ row.box_count ?? 0 }}</span>
              <span v-else-if="col.key === 'sealed_box_count'">{{ row.sealed_box_count ?? 0 }}</span>
              <span
                v-else-if="col.key === 'box_nos'"
                :title="row.sealed_box_nos || row.box_nos || ''"
              >
                {{ row.box_nos || '—' }}
              </span>
              <span
                v-else-if="col.key === 'plan_todo_qty'"
                :class="{ 'fg-balance-neg': Number(row.plan_todo_qty || 0) > 0 }"
              >
                {{ fmtNum(row.plan_todo_qty || 0) }}
              </span>
              <span v-else-if="col.key === 'order_unpack_qty'">{{ fmtNum(row.order_unpack_qty || 0) }}</span>
              <span v-else>{{ col.prop ? row[col.prop as keyof FinishedGoodsRow] : '' }}</span>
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
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { fetchFinishedGoods, fetchWarehouseCustomers } from '@/api/warehouse'
import type { FinishedGoodsRow, WarehouseCustomer } from '@/types/warehouse'
import { warehouseCustomerLabel } from '@/utils/warehouse'

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 100, tooltip: true },
  { key: 'purchase_no', label: '订单号', prop: 'purchase_no', width: 140, tooltip: true },
  { key: 'model_code', label: '机型', prop: 'model_code', width: 130, tooltip: true },
  { key: 'model_name', label: '品名', prop: 'model_name', width: 120, tooltip: true },
  { key: 'order_qty', label: '订单数量', width: 90, align: 'right' },
  { key: 'receive_qty', label: '客户收货数', width: 100, align: 'right' },
  { key: 'inbound_qty', label: '已包装数', width: 88, align: 'right' },
  { key: 'box_count', label: '箱数', width: 64, align: 'right' },
  { key: 'sealed_box_count', label: '已封箱', width: 72, align: 'right' },
  { key: 'box_nos', label: '箱号', prop: 'box_nos', width: 200, tooltip: true },
  { key: 'balance_qty', label: '订单结存数', width: 100, align: 'right' },
  { key: 'pending_qty', label: '库存数', width: 72, align: 'right' },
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
  tableKey: 'warehouse.finished-goods',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const router = useRouter()
const loading = ref(false)
const rows = ref<FinishedGoodsRow[]>([])
const customers = ref<WarehouseCustomer[]>([])
const customerOptions = ref<WarehouseCustomer[]>([])
const customerId = ref('')
const keyword = ref('')
const includeCompleted = ref(false)

const routeCategory = computed(() => {
  const c = String(route.query.category || '').trim().toLowerCase()
  if (c === 'board' || c === 'pcba') return 'board'
  if (c === 'finished' || c === 'fg') return 'finished'
  return ''
})
const routeShipPlanId = computed(() => {
  const n = Number(route.query.ship_plan_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const pageTitle = computed(() => {
  const planBit = routeShipPlanId.value ? ' · 按发货计划' : ' · 有库存'
  if (routeCategory.value === 'board') return `PCBA半成品仓${planBit}`
  if (routeCategory.value === 'finished') return `整机成品仓${planBit}`
  return `仓库管理 · 成品库存${planBit}`
})

function fmtNum(v: number) {
  if (v == null || Number.isNaN(Number(v))) return '—'
  const n = Number(v)
  return Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/\.?0+$/, '')
}

async function loadCustomers() {
  try {
    customers.value = await fetchWarehouseCustomers()
  } catch {
    customers.value = []
  }
  customerOptions.value = customers.value.slice()
}

function filterCustomer(query: string) {
  const q = (query || '').trim().toLowerCase()
  if (!q) {
    customerOptions.value = customers.value.slice()
    return
  }
  customerOptions.value = customers.value.filter((c) => {
    const name = String(c.name || '').toLowerCase()
    const code = String(c.code || c.id || '').toLowerCase()
    return name.includes(q) || code.includes(q)
  })
}

function onCustomerDropdown(open: boolean) {
  if (open) customerOptions.value = customers.value.slice()
}

async function loadRows() {
  loading.value = true
  try {
    // 仓模块固定：只放库存数 > 0 的订单
    rows.value = await fetchFinishedGoods({
      customerId: customerId.value,
      keyword: keyword.value.trim(),
      includeCompleted: includeCompleted.value,
      onlyWithInbound: true,
      category: routeCategory.value || undefined,
      shipPlanId: routeShipPlanId.value || undefined,
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
    rows.value = []
  } finally {
    loading.value = false
  }
}

function clearShipPlanFilter() {
  const q = { ...route.query } as Record<string, string>
  delete q.ship_plan_id
  delete q.only_with_inbound
  delete q.pack_today
  delete q.plan_date
  void router.replace({ path: route.path, query: q })
}

onMounted(async () => {
  await loadCustomers()
  await loadRows()
})
watch(
  () => [route.query.category, route.query.ship_plan_id],
  () => {
    void loadRows()
  },
)
</script>

<style scoped>
.wh-path-info {
  margin: 4px 0 0;
  color: var(--erp-text-muted);
  font-size: 13px;
}
.wh-filter {
  margin-bottom: 12px;
}
.fg-balance-neg {
  color: var(--el-color-danger);
  font-weight: 600;
}
.cust-code {
  float: right;
  margin-left: 12px;
  color: var(--erp-text-muted, #909399);
  font-size: 12px;
}
</style>
