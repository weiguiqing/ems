<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">库存明细 · 齐料查询</h2>
          <p class="wh-path-info">
            按客户/机型看齐料与明细；日常结存与货品档案请用「资料 → 仓储资料」
          </p>
          <p class="wh-path-info">{{ shareInfo }}</p>
        </div>
        <div class="wh-toolbar-actions">
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button type="primary" @click="batchInboundOpen = true">批量来料</el-button>
          <el-button type="primary" plain @click="batchIssueOpen = true">按订单发料</el-button>
          <el-button @click="downloadWarehouseTemplate">下载模板</el-button>
          <el-button @click="exportWarehouseInventory">导出库存</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" class="wh-filter" @submit.prevent="onSearch">
          <el-form-item label="客户">
            <el-select
              v-model="customerId"
              clearable
              filterable
              :filter-method="filterCustomer"
              placeholder="客户码/名称"
              style="width: 220px"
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
          </el-form-item>
          <el-form-item>
            <el-input
              v-model="keyword"
              placeholder="机型号 / 料号 / 品名（查询后显示明细）"
              clearable
              style="width: 280px"
              @keyup.enter="onSearch"
              @clear="onClearKeyword"
            />
          </el-form-item>
          <el-form-item v-if="listRevealed && viewMode === 'model'" label="套数">
            <el-input-number v-model="orderQty" :min="0" :step="1" controls-position="right" style="width: 110px" @change="reloadModel" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="onSearch">查询</el-button>
            <el-button v-if="viewMode === 'model' && customerId" @click="backToOpenOrders">返回在制订单</el-button>
            <el-button v-if="listRevealed" @click="clearList">清除</el-button>
          </el-form-item>
        </el-form>

        <el-empty
          v-if="!listRevealed"
          description="请先选择客户查看在制订单齐料，或输入机型号/料号后点「查询」"
          :image-size="72"
          style="padding: 48px 0"
        />

        <template v-else>
        <p v-if="viewMode === 'list' && materialsTotal > pageSize" class="wh-hint">
          共 {{ materialsTotal }} 条，当前第 {{ page }} 页（每页 {{ pageSize }}）。请翻页或缩小关键词。
        </p>

        <div v-if="modelInfo" class="wh-model-banner">
          <span>
            机型 <strong>{{ modelInfo.model_code }}</strong>
            <template v-if="modelInfo.purchase_no">
              · <span class="wh-order-chip">订单 {{ modelInfo.purchase_no }}</span>
            </template>
            <template v-else>
              · <span class="wh-order-missing">未关联订单号</span>
            </template>
            <template v-if="modelInfo.model_name"> · {{ modelInfo.model_name }}</template>
            · {{ modelInfo.customer_name }} · BOM {{ modelInfo.total_lines }} 项
            · 齐套
            <el-tag size="small" :type="statusTagType(modelInfo.material_status)" effect="plain">
              {{ statusLabel(modelInfo.material_status) }}
            </el-tag>
            （齐 {{ modelInfo.ready_count }} / 缺 {{ modelInfo.shortage_count }} / 部分 {{ modelInfo.partial_count }}）
          </span>
        </div>

        <div v-if="candidates.length" class="wh-candidates">
          <span class="wh-candidates-label">在制订单（共 {{ candidates.length }}）：</span>
          <el-button
            v-for="c in candidates"
            :key="(c.purchase_no || '') + '-' + (c.id || 0)"
            size="small"
            :type="isSelectedCandidate(c) ? 'success' : (c.bom_status === 'pending' ? 'info' : 'primary')"
            :plain="!isSelectedCandidate(c)"
            @click="selectCandidate(c)"
          >
            {{ c.purchase_no || '—' }}
            <template v-if="c.bom_status === 'pending'"> · 待确认 BOM</template>
            <template v-else> · 已确认（{{ c.line_count }} 项）</template>
            <template v-if="isSelectedCandidate(c)"> · 当前</template>
          </el-button>
        </div>

        <p class="wh-hint">
          <template v-if="viewMode === 'orders'">
            下表为该客户在制订单；点击一行可展开 BOM 用料与当前库存齐料明细。
          </template>
          <template v-else-if="viewMode === 'model'">
            下表为该订单已确认 BOM 的用料及当前库存；点击料号行可查看单物料明细（无库存账时自动建零库存档案）。
          </template>
          <template v-else>
            输入机型号可按在制订单展开 BOM 用料（同机型不同订单需分开选）；也可按料号/品名查询。
          </template>
        </p>

        <!-- 客户在制订单列表 -->
        <el-table
          v-if="viewMode === 'orders'"
          v-loading="loading"
          :data="openOrders"
          stripe
          border
          size="small"
          class="wh-table-click wh-materials-table"
          height="100%"
          @row-click="onOpenOrderClick"
        >
          <el-table-column
            v-for="col in ordersVisibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="ordersColSizeProps(col.key, col.width)"
            :fixed="ordersColFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <span v-if="col.key === 'order_qty'">{{ fmtWhQty(row.order_qty) }}</span>
              <template v-else-if="col.key === 'bom'">
                <el-tag v-if="row.bom_status === 'imported'" size="small" type="success" effect="plain">
                  已确认 {{ row.line_count }} 项
                </el-tag>
                <el-tag v-else size="small" type="info" effect="plain">待导入</el-tag>
              </template>
              <el-tag
                v-else-if="col.key === 'material_status'"
                size="small"
                :type="statusTagType(row.material_status)"
                effect="plain"
              >
                {{ row.material_status_label || statusLabel(row.material_status) }}
              </el-tag>
              <template v-else-if="col.key === 'customer_kit'">
                <span v-if="row.customer_kit_status === 'na'" class="cell-muted">—</span>
                <el-tag v-else size="small" :type="kitTagType(row.customer_kit_status)" effect="plain">
                  {{ row.customer_kit_status_label }}
                </el-tag>
              </template>
              <span v-else>{{ col.prop ? row[col.prop as keyof WarehouseOpenOrder] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="88" align="center" fixed="right">
            <template #default>
              <el-button link type="primary" size="small">查看 BOM</el-button>
            </template>
          </el-table-column>
        </el-table>

        <!-- 机型 BOM 物料表 -->
        <el-table
          v-else-if="viewMode === 'model'"
          v-loading="loading"
          :data="modelLines"
          stripe
          border
          size="small"
          class="wh-table-click wh-materials-table"
          height="100%"
          @row-click="onModelRowClick"
        >
          <el-table-column
            v-for="col in modelVisibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="modelColSizeProps(col.key, col.width)"
            :fixed="modelColFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <span v-if="col.key === 'position'" class="wh-refdes">{{ row.position || '—' }}</span>
              <span v-else-if="col.key === 'qty_per'">{{ fmtWhQty(row.qty_per) }}</span>
              <span v-else-if="col.key === 'required_qty'">{{ fmtWhQty(row.required_qty) }}</span>
              <span v-else-if="col.key === 'stock_qty'" :class="{ 'qty-negative': row.stock_qty < 0 }">
                {{ fmtWhQty(row.stock_qty) }}
              </span>
              <template v-else-if="col.key === 'available_qty'">
                <strong>{{ fmtWhQty(row.available_qty) }}</strong>
                <span v-if="row.substitute_codes?.length" class="cell-muted"> ·{{ row.substitute_codes.length }}关联</span>
              </template>
              <span v-else-if="col.key === 'shortage_qty'" :class="{ 'qty-negative': row.shortage_qty > 0 }">
                {{ fmtWhQty(row.shortage_qty) }}
              </span>
              <el-tag
                v-else-if="col.key === 'status'"
                size="small"
                :type="statusTagType(row.status)"
                effect="plain"
              >
                {{ statusLabel(row.status) }}
              </el-tag>
              <span v-else>{{ col.prop ? row[col.prop as keyof WarehouseModelMaterialLine] : '' }}</span>
            </template>
          </el-table-column>
        </el-table>

        <!-- 普通库存列表 -->
        <el-table
          v-else
          v-loading="loading"
          :data="materials"
          stripe
          border
          size="small"
          class="wh-table-click wh-materials-table"
          height="100%"
          @row-click="onMaterialRowClick"
        >
          <el-table-column
            v-for="col in listVisibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="listColSizeProps(col.key, col.width)"
            :fixed="listColFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <template v-if="col.key === 'material_code'">
                <span v-if="row.is_substitute_alias" class="cell-muted">[替] </span>{{ row.material_code }}
              </template>
              <span v-else-if="col.key === 'qty'" :class="{ 'qty-negative': row.qty < 0 }">{{ fmtWhQty(row.qty) }}</span>
              <span v-else-if="col.key === 'excel_count_in'">
                {{ fmtWhQty((row.excel_count_qty ?? 0) + (row.excel_in_qty ?? 0)) }}
              </span>
              <template v-else-if="col.key === 'available_qty'">
                <strong>{{ fmtWhQty(row.available_qty) }}</strong>
                <span v-if="row.substitute_codes?.length" class="cell-muted"> ·{{ row.substitute_codes.length }}关联</span>
              </template>
              <span v-else-if="col.key === 'excel_in_qty'">{{ fmtWhQty(row.excel_in_qty) }}</span>
              <span v-else-if="col.key === 'excel_demand_qty'">{{ fmtWhQty(row.excel_demand_qty) }}</span>
              <template v-else-if="col.key === 'last_op'">
                <template v-if="row.last_op_at">
                  {{ row.last_op_type_name || '操作' }} {{ fmtDate(row.last_op_at) }}
                  · {{ compactParty(row) }}
                </template>
                <span v-else class="cell-muted">—</span>
              </template>
              <span v-else-if="col.key === 'excel_synced_at'">{{ fmtDate(row.excel_synced_at) }}</span>
              <span v-else>{{ col.prop ? row[col.prop as keyof WarehouseMaterial] : '' }}</span>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="viewMode === 'list'" style="display: flex; justify-content: flex-end; margin-top: 8px">
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="materialsTotal"
            :page-sizes="[20, 50, 100]"
            layout="total, sizes, prev, pager, next"
            small
            background
            @current-change="onMaterialsPageChange"
            @size-change="onMaterialsPageSizeChange"
          />
        </div>
        </template>
      </div>
    </div>

    <TableLayoutDialog
      v-model="layoutDialogOpen"
      :order="activeLayoutOrder"
      :widths="activeLayoutWidths"
      :visible="activeLayoutVisible"
      :frozen="activeLayoutFrozen"
      :order-labels="activeOrderLabels"
      :default-order="activeDefaultOrder"
      :default-widths="activeDefaultWidths"
      @apply="applyActiveLayout"
    />

    <MaterialDetailDrawer
      v-model="detailOpen"
      :material-id="detailMaterialId"
      :reload-token="detailReloadTick"
      @saved="onDetailSaved"
    />
    <BatchInboundDialog v-model="batchInboundOpen" :default-customer-id="customerId" @saved="onBatchSaved" />
    <BatchIssueDialog v-model="batchIssueOpen" @saved="onBatchSaved" />
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  downloadWarehouseTemplate,
  ensureWarehouseMaterial,
  exportWarehouseInventory,
  fetchMaterials,
  fetchMaterialsByModel,
  fetchOpenOrders,
  fetchWarehouseConfig,
  fetchWarehouseCustomers,
  syncWarehouseShare,
} from '@/api/warehouse'
import BatchInboundDialog from '@/components/warehouse/BatchInboundDialog.vue'
import BatchIssueDialog from '@/components/warehouse/BatchIssueDialog.vue'
import MaterialDetailDrawer from '@/components/warehouse/MaterialDetailDrawer.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { useTableLayout } from '@/composables/useTableLayout'
import type {
  WarehouseBomModelCandidate,
  WarehouseCustomer,
  WarehouseMaterial,
  WarehouseModelMaterialLine,
  WarehouseModelMaterials,
  WarehouseOpenOrder,
} from '@/types/warehouse'
import { fmtDate } from '@/utils/format'
import { fmtWhQty, warehouseCustomerLabel, warehouseCustomerMatches } from '@/utils/warehouse'
const { canOps } = usePagePerms('info-goods')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const ORDERS_COL_DEFS: ColDef[] = [
  { key: 'purchase_no', label: '订单号', prop: 'purchase_no', width: 150, tooltip: true },
  { key: 'model_code', label: '机型', prop: 'model_code', width: 140, tooltip: true },
  { key: 'model_name', label: '品名', prop: 'model_name', width: 140, tooltip: true },
  { key: 'order_qty', label: '订单数量', width: 88, align: 'right' },
  { key: 'bom', label: 'BOM', width: 110, align: 'center' },
  { key: 'material_status', label: '齐料状态', width: 100, align: 'center' },
  { key: 'customer_kit', label: '客户齐套', width: 100, align: 'center' },
]
const MODEL_COL_DEFS: ColDef[] = [
  { key: 'material_code', label: '料号', prop: 'material_code', width: 128, tooltip: true },
  { key: 'material_name', label: '品名', prop: 'material_name', width: 90, tooltip: true },
  { key: 'spec', label: '规格', prop: 'spec', width: 140, tooltip: true },
  { key: 'position', label: '位号', width: 180 },
  { key: 'qty_per', label: '单位用量', width: 72, align: 'right' },
  { key: 'required_qty', label: '需求', width: 64, align: 'right' },
  { key: 'stock_qty', label: '库存', width: 56, align: 'right' },
  { key: 'available_qty', label: '可用', width: 64, align: 'right' },
  { key: 'shortage_qty', label: '缺料', width: 56, align: 'right' },
  { key: 'status', label: '状态', width: 64, align: 'center' },
]
const LIST_COL_DEFS: ColDef[] = [
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 64, tooltip: true },
  { key: 'material_code', label: '料号', prop: 'material_code', width: 128, tooltip: true },
  { key: 'material_name', label: '品名', prop: 'material_name', width: 80, tooltip: true },
  { key: 'spec', label: '规格', prop: 'spec', width: 140, tooltip: true },
  { key: 'qty', label: '库存', width: 56, align: 'right' },
  { key: 'excel_count_in', label: '盘点+来料', width: 72, align: 'right' },
  { key: 'available_qty', label: '可用', width: 64, align: 'right', tooltip: true },
  { key: 'excel_in_qty', label: '来料数', width: 56, align: 'right' },
  { key: 'excel_demand_qty', label: '需求数', width: 56, align: 'right' },
  { key: 'last_op', label: '最近操作', width: 168, tooltip: true },
  { key: 'excel_synced_at', label: '同步时间', width: 136 },
]

function makeColMeta(defs: ColDef[]) {
  return Object.fromEntries(defs.map((c) => [c.key, c])) as Record<string, ColDef>
}
function makeDefaults(defs: ColDef[]) {
  return {
    order: defs.map((c) => c.key),
    widths: Object.fromEntries(defs.map((c) => [c.key, c.width])) as Record<string, number>,
    labels: defs.map((c) => ({ key: c.key, label: c.label })),
  }
}

const ordersColMeta = makeColMeta(ORDERS_COL_DEFS)
const modelColMeta = makeColMeta(MODEL_COL_DEFS)
const listColMeta = makeColMeta(LIST_COL_DEFS)
const ordersDefaults = makeDefaults(ORDERS_COL_DEFS)
const modelDefaults = makeDefaults(MODEL_COL_DEFS)
const listDefaults = makeDefaults(LIST_COL_DEFS)

const {
  order: ordersLayoutOrder,
  widths: ordersLayoutWidths,
  visible: ordersLayoutVisible,
  frozen: ordersLayoutFrozen,
  colWidth: ordersColWidth,
  colSizeProps: ordersColSizeProps,
  colFixed: ordersColFixed,
  isColVisible: ordersIsColVisible,
  applyLayout: applyOrdersLayout,
} = useTableLayout({
  tableKey: 'warehouse.stock.orders',
  defaultOrder: [...ordersDefaults.order],
  defaultWidths: { ...ordersDefaults.widths },
  flexKeys: ['purchase_no', 'model_code', 'model_name'],
})
const {
  order: modelLayoutOrder,
  widths: modelLayoutWidths,
  visible: modelLayoutVisible,
  frozen: modelLayoutFrozen,
  colWidth: modelColWidth,
  colSizeProps: modelColSizeProps,
  colFixed: modelColFixed,
  isColVisible: modelIsColVisible,
  applyLayout: applyModelLayout,
} = useTableLayout({
  tableKey: 'warehouse.stock.bom-lines',
  defaultOrder: [...modelDefaults.order],
  defaultWidths: { ...modelDefaults.widths },
  flexKeys: ['material_code', 'material_name', 'spec', 'position'],
})
const {
  order: listLayoutOrder,
  widths: listLayoutWidths,
  visible: listLayoutVisible,
  frozen: listLayoutFrozen,
  colWidth: listColWidth,
  colSizeProps: listColSizeProps,
  colFixed: listColFixed,
  isColVisible: listIsColVisible,
  applyLayout: applyListLayout,
} = useTableLayout({
  tableKey: 'warehouse.stock.inventory',
  defaultOrder: [...listDefaults.order],
  defaultWidths: { ...listDefaults.widths },
  flexKeys: ['customer_name', 'material_code', 'material_name', 'spec', 'last_op'],
})

const layoutDialogOpen = ref(false)
const viewMode = ref<'list' | 'model' | 'orders'>('list')
const ordersVisibleCols = computed(() =>
  ordersLayoutOrder.value
    .map((k) => ordersColMeta[k])
    .filter((c): c is ColDef => !!c && ordersIsColVisible(c.key)),
)
const modelVisibleCols = computed(() =>
  modelLayoutOrder.value
    .map((k) => modelColMeta[k])
    .filter((c): c is ColDef => !!c && modelIsColVisible(c.key)),
)
const listVisibleCols = computed(() =>
  listLayoutOrder.value
    .map((k) => listColMeta[k])
    .filter((c): c is ColDef => !!c && listIsColVisible(c.key)),
)

const activeLayoutOrder = computed(() => {
  if (viewMode.value === 'orders') return ordersLayoutOrder.value
  if (viewMode.value === 'model') return modelLayoutOrder.value
  return listLayoutOrder.value
})
const activeLayoutWidths = computed(() => {
  if (viewMode.value === 'orders') return ordersLayoutWidths
  if (viewMode.value === 'model') return modelLayoutWidths
  return listLayoutWidths
})
const activeLayoutVisible = computed(() => {
  if (viewMode.value === 'orders') return ordersLayoutVisible
  if (viewMode.value === 'model') return modelLayoutVisible
  return listLayoutVisible
})
const activeLayoutFrozen = computed(() => {
  if (viewMode.value === 'orders') return ordersLayoutFrozen
  if (viewMode.value === 'model') return modelLayoutFrozen
  return listLayoutFrozen
})
const activeOrderLabels = computed(() => {
  if (viewMode.value === 'orders') return ordersDefaults.labels
  if (viewMode.value === 'model') return modelDefaults.labels
  return listDefaults.labels
})
const activeDefaultOrder = computed(() => {
  if (viewMode.value === 'orders') return ordersDefaults.order
  if (viewMode.value === 'model') return modelDefaults.order
  return listDefaults.order
})
const activeDefaultWidths = computed(() => {
  if (viewMode.value === 'orders') return ordersDefaults.widths
  if (viewMode.value === 'model') return modelDefaults.widths
  return listDefaults.widths
})
function applyActiveLayout(next: Parameters<typeof applyOrdersLayout>[0]) {
  if (viewMode.value === 'orders') applyOrdersLayout(next)
  else if (viewMode.value === 'model') applyModelLayout(next)
  else applyListLayout(next)
}

function compactParty(row: WarehouseMaterial) {
  const giver = row.last_op_giver || '—'
  const receiver = row.last_op_receiver || '—'
  return `${giver}→${receiver}`
}

function statusLabel(status: string) {
  if (status === 'ready') return '齐'
  if (status === 'partial') return '部分'
  if (status === 'shortage') return '缺'
  if (status === 'unbound') return '未绑 BOM'
  return status || '—'
}

function statusTagType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'ready') return 'success'
  if (status === 'partial') return 'warning'
  if (status === 'shortage') return 'danger'
  return 'info'
}

function kitTagType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'ready') return 'success'
  if (status === 'partial') return 'warning'
  if (status === 'unkit') return 'danger'
  return 'info'
}

const customerId = ref('')
const keyword = ref('')
const orderQty = ref(1)
const shareInfo = ref('')
const loading = ref(false)
const syncing = ref(false)
const listRevealed = ref(false)
const detailOpen = ref(false)
const detailMaterialId = ref<number | null>(null)
const detailReloadTick = ref(0)
const batchInboundOpen = ref(false)
const batchIssueOpen = ref(false)

const customers = ref<WarehouseCustomer[]>([])
const customerOptions = ref<WarehouseCustomer[]>([])
const materials = ref<WarehouseMaterial[]>([])

function filterCustomer(query: string) {
  const q = (query || '').trim()
  customerOptions.value = q
    ? customers.value.filter((c) => warehouseCustomerMatches(c, q))
    : customers.value.slice()
}

function onCustomerDropdown(open: boolean) {
  if (open) customerOptions.value = customers.value.slice()
}
const materialsTotal = ref(0)
const { page, pageSize, applyPageSize, applyCurrentPage } = usePersistedPager({
  key: 'warehouse.materials',
  defaultPageSize: 50,
})
const openOrders = ref<WarehouseOpenOrder[]>([])
const modelInfo = ref<WarehouseModelMaterials | null>(null)
const modelLines = ref<WarehouseModelMaterialLine[]>([])
const candidates = ref<WarehouseBomModelCandidate[]>([])
const selectedBomModelId = ref<number | null>(null)
let searchSeq = 0

function clearList() {
  listRevealed.value = false
  keyword.value = ''
  materials.value = []
  materialsTotal.value = 0
  page.value = 1
  openOrders.value = []
  modelInfo.value = null
  modelLines.value = []
  candidates.value = []
  selectedBomModelId.value = null
  viewMode.value = 'list'
  loading.value = false
}

async function loadConfig() {
  const cfg = await fetchWarehouseConfig()
  shareInfo.value = cfg.share_accessible
    ? `共享盘已连接：${cfg.share_resolved}`
    : `共享盘未挂载（配置路径：${cfg.share_path}），请先在 Mac 上挂载后再导入`
}

async function loadCustomers() {
  customers.value = await fetchWarehouseCustomers()
  customerOptions.value = customers.value.slice()
}

async function loadOpenOrders() {
  if (!customerId.value) {
    clearList()
    return
  }
  const seq = ++searchSeq
  listRevealed.value = true
  loading.value = true
  viewMode.value = 'orders'
  materials.value = []
  modelInfo.value = null
  modelLines.value = []
  candidates.value = []
  selectedBomModelId.value = null
  try {
    const rows = await fetchOpenOrders(customerId.value)
    if (seq !== searchSeq) return
    openOrders.value = rows
    if (!rows.length) {
      ElMessage.info('该客户暂无在制订单')
    }
  } catch (e) {
    if (seq !== searchSeq) return
    openOrders.value = []
    ElMessage.error(e instanceof Error ? e.message : '加载在制订单失败')
  } finally {
    if (seq === searchSeq) loading.value = false
  }
}

async function loadMaterials() {
  if (!listRevealed.value) return
  const seq = ++searchSeq
  loading.value = true
  viewMode.value = 'list'
  modelInfo.value = null
  modelLines.value = []
  candidates.value = []
  openOrders.value = []
  selectedBomModelId.value = null
  try {
    const res = await fetchMaterials(customerId.value, keyword.value.trim(), {
      page: page.value,
      page_size: pageSize.value,
    })
    if (seq !== searchSeq) return
    materials.value = res.items || []
    materialsTotal.value = Number(res.total || 0)
  } catch (e) {
    if (seq !== searchSeq) return
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (seq === searchSeq) loading.value = false
  }
}

function onMaterialsPageChange(p: number) {
  if (!applyCurrentPage(p)) return
  void loadMaterials()
}

function onMaterialsPageSizeChange(size: number) {
  if (!applyPageSize(size)) return
  void loadMaterials()
}

async function loadByModel(bomModelId?: number | null, purchaseNo?: string, modelCode?: string) {
  if (!listRevealed.value) return
  const code = (modelCode || keyword.value.trim() || modelInfo.value?.model_code || '').trim()
  if (!code && !bomModelId) {
    if (customerId.value) {
      await loadOpenOrders()
    } else {
      await loadMaterials()
    }
    return
  }
  const seq = ++searchSeq
  loading.value = true
  try {
    const res = await fetchMaterialsByModel({
      modelCode: code || undefined,
      orderQty: orderQty.value || 1,
      customerId: customerId.value || undefined,
      bomModelId: bomModelId ?? selectedBomModelId.value,
      purchaseNo: purchaseNo || undefined,
    })
    if (seq !== searchSeq) return
    if (res.matched) {
      viewMode.value = 'model'
      modelInfo.value = res
      modelLines.value = res.lines || []
      candidates.value = res.candidates || []
      selectedBomModelId.value = res.bom_model_id ?? bomModelId ?? null
      materials.value = []
      openOrders.value = []
      if (!modelLines.value.length) {
        ElMessage.warning('该订单 BOM 暂无物料行')
      }
      return
    }
    if (res.candidates?.length) {
      viewMode.value = 'list'
      materials.value = []
      openOrders.value = []
      modelInfo.value = null
      modelLines.value = []
      candidates.value = res.candidates
      ElMessage.info(res.message || '请选择在制订单')
      return
    }
    // 未命中 → 回退料号/品名搜索
    candidates.value = []
    modelInfo.value = null
    modelLines.value = []
    selectedBomModelId.value = null
    openOrders.value = []
    viewMode.value = 'list'
    materials.value = (await fetchMaterials(customerId.value, code, { page: 1, page_size: pageSize.value })).items
    materialsTotal.value = materials.value.length
    if (seq !== searchSeq) return
    if (!materials.value.length) {
      ElMessage.warning(res.message || `未找到机型或物料「${code}」`)
    }
  } catch (e) {
    if (seq !== searchSeq) return
    try {
      materials.value = (await fetchMaterials(customerId.value, code, { page: 1, page_size: pageSize.value })).items
      materialsTotal.value = materials.value.length
      viewMode.value = 'list'
      openOrders.value = []
      if (!materials.value.length) {
        ElMessage.error(e instanceof Error ? e.message : '机型查询失败')
      }
    } catch (e2) {
      ElMessage.error(e2 instanceof Error ? e2.message : '查询失败')
    }
  } finally {
    if (seq === searchSeq) loading.value = false
  }
}

async function onSearch() {
  const kw = keyword.value.trim()
  page.value = 1
  if (!kw) {
    if (customerId.value) {
      await loadOpenOrders()
      return
    }
    ElMessage.warning('请先选择客户，或输入机型号/料号/品名后再查询')
    return
  }
  listRevealed.value = true
  selectedBomModelId.value = null
  await loadByModel()
}

function onCustomerChange() {
  keyword.value = ''
  if (!customerId.value) {
    clearList()
    return
  }
  loadOpenOrders()
}

function backToOpenOrders() {
  keyword.value = ''
  loadOpenOrders()
}

async function reloadModel() {
  if (!listRevealed.value || viewMode.value !== 'model') return
  await loadByModel(
    selectedBomModelId.value,
    modelInfo.value?.purchase_no || undefined,
    modelInfo.value?.model_code || undefined,
  )
}

function selectCandidate(c: WarehouseBomModelCandidate) {
  if (!c.id || c.bom_status === 'pending') {
    ElMessage.warning(
      `订单 ${c.purchase_no || ''} 尚未确认 BOM，请先到「工程管理 → 工程资料」按该订单导入后再查询用料`,
    )
    return
  }
  selectedBomModelId.value = c.id
  if (c.order_qty && c.order_qty > 0) {
    orderQty.value = c.order_qty
  }
  loadByModel(c.id, c.purchase_no, c.model_code)
}

function onOpenOrderClick(row: WarehouseOpenOrder) {
  if (!row.bom_model_id || row.bom_status !== 'imported') {
    ElMessage.warning(
      `订单 ${row.purchase_no || ''} 尚未确认 BOM，请先到「工程管理 → 工程资料」按该订单导入后再查看用料`,
    )
    return
  }
  selectedBomModelId.value = row.bom_model_id
  if (row.order_qty && row.order_qty > 0) {
    orderQty.value = row.order_qty
  }
  listRevealed.value = true
  loadByModel(row.bom_model_id, row.purchase_no, row.model_code)
}

function isSelectedCandidate(c: WarehouseBomModelCandidate) {
  if (selectedBomModelId.value && c.id) {
    return Number(c.id) === Number(selectedBomModelId.value)
  }
  const pn = (modelInfo.value?.purchase_no || '').trim()
  return !!pn && pn === (c.purchase_no || '').trim()
}

function onClearKeyword() {
  if (customerId.value) {
    loadOpenOrders()
    return
  }
  clearList()
}

function onMaterialRowClick(row: WarehouseMaterial) {
  detailMaterialId.value = row.id
  detailOpen.value = true
}

async function onModelRowClick(row: WarehouseModelMaterialLine) {
  let mid = row.material_id
  if (!mid) {
    const cid = (modelInfo.value?.customer_id || customerId.value || '').trim()
    if (!cid) {
      ElMessage.warning('请先选择客户后再打开明细')
      return
    }
    const code = (row.material_code || '').trim()
    if (!code) {
      ElMessage.warning('料号为空，无法建档')
      return
    }
    try {
      const mat = await ensureWarehouseMaterial({
        customer_id: cid,
        material_code: code,
        material_name: row.material_name || undefined,
        spec: row.spec || undefined,
        unit: row.unit || 'PCS',
      })
      mid = mat.id
      row.material_id = mat.id
      ElMessage.success(`已为 ${code} 建立零库存档案`)
    } catch (e) {
      ElMessage.error(e instanceof Error ? e.message : '建档失败')
      return
    }
  }
  detailMaterialId.value = mid
  detailOpen.value = true
}

async function onSyncShare() {
  syncing.value = true
  try {
    const res = await syncWarehouseShare()
    const ok = (res.files || []).filter((f) => f.status === 'success').length
    ElMessage.success(res.message || `已同步 ${ok} 个客户`)
    if (listRevealed.value) {
      if (viewMode.value === 'model') {
        await reloadModel()
      } else if (viewMode.value === 'orders') {
        await loadOpenOrders()
      } else {
        await loadMaterials()
      }
    }
    if (detailOpen.value && detailMaterialId.value) {
      detailReloadTick.value += 1
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '同步失败')
  } finally {
    syncing.value = false
  }
}

function onDetailSaved() {
  if (!listRevealed.value) return
  if (viewMode.value === 'model') reloadModel()
  else if (viewMode.value === 'orders') loadOpenOrders()
  else loadMaterials()
}

function onBatchSaved() {
  if (listRevealed.value) {
    if (viewMode.value === 'model') reloadModel()
    else if (viewMode.value === 'orders') loadOpenOrders()
    else loadMaterials()
  }
  if (detailOpen.value && detailMaterialId.value) {
    detailReloadTick.value += 1
  }
}

onMounted(() => {
  loadConfig().catch(() => {
    shareInfo.value = '共享盘状态暂时不可用'
  })
  loadCustomers().catch((e) => {
    ElMessage.error(e instanceof Error ? e.message : '客户列表加载失败')
  })
})
</script>

<style scoped>
.wh-path-info {
  margin: 4px 0 0;
  color: var(--erp-text-muted);
  font-size: 12px;
  max-width: 520px;
}
.wh-toolbar-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.wh-filter {
  margin-bottom: 4px;
}
.wh-filter :deep(.el-form-item) {
  margin-bottom: 8px;
}
.wh-hint {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--erp-text-muted);
}
.wh-model-banner {
  margin: 0 0 8px;
  padding: 8px 12px;
  background: #f0f7ff;
  border: 1px solid #d6e8ff;
  border-radius: 6px;
  font-size: 13px;
  color: #334155;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.wh-order-chip {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 4px;
  background: #dbeafe;
  color: #1d4ed8;
  font-weight: 700;
}
.wh-order-missing {
  color: #b45309;
  font-weight: 600;
}
.wh-candidates {
  margin: 0 0 8px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.wh-candidates-label {
  font-size: 13px;
  color: var(--erp-text-muted);
}
.cell-muted {
  color: var(--erp-text-muted);
  font-size: 11px;
}
.wh-refdes {
  display: block;
  white-space: normal;
  word-break: break-word;
  line-height: 1.4;
  font-size: 12px;
}
:deep(.wh-materials-table .wh-refdes) {
  padding: 2px 0;
}
.qty-negative {
  color: #dc2626;
  font-weight: 600;
}
:deep(.wh-table-click .el-table__row) {
  cursor: pointer;
}
:deep(.wh-materials-table.el-table--small .el-table__cell) {
  padding: 2px 0;
}
:deep(.wh-materials-table.el-table--small .cell) {
  padding: 0 3px;
  line-height: 1.25;
  font-size: 12px;
}
:deep(.wh-materials-table .el-table__header .cell) {
  padding: 0 3px;
}
</style>
