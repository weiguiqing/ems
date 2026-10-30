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
          height="calc(100vh - 220px)"
          empty-text="暂无自购料成品结存"
        >
          <el-table-column type="index" label="序号" width="56" :index="(i: number) => (page - 1) * pageSize + i + 1" />
          <el-table-column prop="so.so_no" label="PCBA订单号" width="150" show-overflow-tooltip />
          <el-table-column prop="so.customer_name" label="客户" min-width="120" show-overflow-tooltip />
          <el-table-column prop="line.material_code" label="货品编号" min-width="120" show-overflow-tooltip />
          <el-table-column prop="line.material_name" label="货品名称" min-width="130" show-overflow-tooltip />
          <el-table-column prop="line.spec" label="规格" min-width="120" show-overflow-tooltip />
          <el-table-column prop="line.unit" label="单位" width="64" />
          <el-table-column label="订单数量" width="90" align="right">
            <template #default="{ row }">{{ num(row.line.qty) }}</template>
          </el-table-column>
          <el-table-column label="已送货" width="90" align="right">
            <template #default="{ row }">{{ num(row.line.shipped_qty) }}</template>
          </el-table-column>
          <el-table-column label="退货数" width="80" align="right">
            <template #default="{ row }">{{ num(row.line.return_qty) }}</template>
          </el-table-column>
          <el-table-column label="仓结存" width="90" align="right">
            <template #default="{ row }">
              <span :class="{ 'is-neg': stockOf(row.line) < 0 }">{{ stockOf(row.line) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">{{ row.so.status_name || row.so.status || '—' }}</template>
          </el-table-column>
        </el-table>

        <div class="fg-pager">
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="pageSize"
            :total="total"
            :page-sizes="[20, 50, 100, 200]"
            layout="total, sizes, prev, pager, next"
            small
            background
            @current-change="load"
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
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fetchSalesOrders, type SalesOrder, type SalesOrderLine } from '@/api/sales'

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
const warehouseName = computed(() => String(route.meta.warehouseName || route.meta.title || '自购成品仓'))

type FlatRow = { _key: string; so: SalesOrder; line: SalesOrderLine }

const loading = ref(false)
const q = ref('')
const page = ref(1)
const pageSize = ref(50)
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

async function load() {
  loading.value = true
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
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  void load()
}

function onPageSizeChange() {
  page.value = 1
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
