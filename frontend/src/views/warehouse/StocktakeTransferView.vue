<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">库存盘点</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">实盘过账调账（盘盈入库 / 盘亏出库）</p>
        </div>
        <div style="display: flex; gap: 8px">
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button @click="load">刷新</el-button>
          <el-button v-if="canAdd" type="primary" @click="openEdit">新建</el-button>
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
              <span v-if="col.key === 'lines_summary'">
                {{
                  (row.lines || [])
                    .map((l) => `${l.material_code} 账${l.book_qty}/实${l.count_qty}`)
                    .join('；')
                }}
              </span>
              <span v-else>{{ col.prop ? row[col.prop as keyof Stocktake] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button v-if="canAudit && row.status === 'draft'" link type="success" @click="onPost(row)">过账</el-button>
              <el-button v-if="(row.status === 'posted') && canUnaudit" link type="danger" @click="onReverse(row)">反审</el-button>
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

    <el-dialog v-model="open" title="新建盘点" width="640px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="归属"><el-input v-model="form.stock_owner" /></el-form-item>
        <el-table :data="form.lines" border size="small">
          <el-table-column label="料号" min-width="120">
            <template #default="{ row }"><el-input v-model="row.material_code" size="small" /></template>
          </el-table-column>
          <el-table-column label="账面(过账时重算)" width="140">
            <template #default="{ row }">
              <el-input-number v-model="row.book_qty" size="small" disabled />
            </template>
          </el-table-column>
          <el-table-column label="实盘" width="110">
            <template #default="{ row }"><el-input-number v-model="row.count_qty" size="small" /></template>
          </el-table-column>
        </el-table>
        <p class="hint">账面在过账时按当时库存重算；陌生料号不能过账建档。请先确认实盘数。</p>
        <el-button style="margin-top: 8px" @click="form.lines.push({ material_code: '', book_qty: 0, count_qty: 0 })">
          加一行
        </el-button>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, reactive, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage, ElMessageBox } from 'element-plus'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { createStocktake, fetchStocktakes, postStocktake, reverseStocktake, type Stocktake } from '@/api/warehouseAux'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('stock-stocktake')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'stocktake_no', label: '盘点单号', prop: 'stocktake_no', width: 150 },
  { key: 'stock_owner', label: '归属', prop: 'stock_owner', width: 100 },
  { key: 'status', label: '状态', prop: 'status', width: 90 },
  { key: 'lines_summary', label: '行摘要', width: 200, tooltip: true },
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
  tableKey: 'warehouse.stocktake-transfer',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  flexKeys: ['stocktake_no', 'lines_summary'],
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const loading = ref(false)
const saving = ref(false)
const open = ref(false)
const rows = ref<Stocktake[]>([])
const form = reactive({
  stock_owner: 'internal',
  lines: [{ material_code: '', book_qty: 0, count_qty: 0 }] })

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    rows.value = (await fetchStocktakes()).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function openEdit() {
  form.stock_owner = 'internal'
  form.lines = [{ material_code: '', book_qty: 0, count_qty: 0 }]
  open.value = true
}

async function onSave() {
  saving.value = true
  try {
    await createStocktake({ ...form, lines: form.lines })
    ElMessage.success('已建盘点单')
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

async function onPost(row: Stocktake) {
  const lines = row.lines || []
  const summary =
    lines
      .map((l) => {
        const book = Number(l.book_qty || 0)
        const count = Number(l.count_qty || 0)
        const diff = Math.round((count - book) * 10000) / 10000
        return `${l.material_code} 账${book}/实${count}/差${diff}`
      })
      .join('\n') || '（无明细）'
  try {
    await ElMessageBox.confirm(
      `确认过账盘点单 ${row.stocktake_no}？\n过账将按「实时账面」重算差额（下表账面仅供参考）：\n${summary}\n\n陌生料号将被拒绝，不会新建库存。`,
      '盘点过账确认',
      { type: 'warning', confirmButtonText: '确认过账', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await postStocktake(row.id)
    ElMessage.success('盘点已过账')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReverse(row: Stocktake) {
  try {
    await ElMessageBox.confirm(`反审盘点单 ${row.stocktake_no}？将回滚结存差额。`, '反审盘点', {
      type: 'warning',
      confirmButtonText: '确认反审',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await reverseStocktake(row.id)
    ElMessage.success('已反审，单据回草稿')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

usePageReload(load)
</script>

<style scoped>
.hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--erp-text-muted, #64748b);
}
</style>
