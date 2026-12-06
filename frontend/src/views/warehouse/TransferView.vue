<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ isOut ? '库存出库' : '库存调拨' }}</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            {{ isOut ? '从指定归属扣减库存' : '在库存归属之间调拨（customer_id / stock_owner）' }}
          </p>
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
                {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') }}
              </span>
              <span v-else>{{ col.prop ? row[col.prop as keyof Transfer] : '' }}</span>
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

    <el-dialog v-model="open" :title="isOut ? '新建库存出库' : '新建调拨'" width="640px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="来源归属"><el-input v-model="form.from_owner" /></el-form-item>
        <el-form-item v-if="!isOut" label="目标归属"><el-input v-model="form.to_owner" /></el-form-item>
        <el-table :data="form.lines" border size="small">
          <el-table-column label="料号" min-width="120">
            <template #default="{ row }"><el-input v-model="row.material_code" size="small" /></template>
          </el-table-column>
          <el-table-column label="数量" width="120">
            <template #default="{ row }"><el-input-number v-model="row.qty" :min="0" size="small" /></template>
          </el-table-column>
        </el-table>
        <el-button style="margin-top: 8px" @click="form.lines.push({ material_code: '', qty: 1 })">加一行</el-button>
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
import { computed, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { createTransfer, fetchTransfers, postTransfer, reverseTransfer, type Transfer } from '@/api/warehouseAux'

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
  { key: 'doc_no', label: '单号', prop: 'doc_no', width: 150 },
  { key: 'kind', label: '类型', prop: 'kind', width: 90 },
  { key: 'from_owner', label: '来源', prop: 'from_owner', width: 110 },
  { key: 'to_owner', label: '目标', prop: 'to_owner', width: 110 },
  { key: 'status', label: '状态', prop: 'status', width: 90 },
  { key: 'lines_summary', label: '行摘要', width: 160, tooltip: true },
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
  tableKey: 'warehouse.transfer',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  flexKeys: ['doc_no', 'lines_summary'],
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const isOut = computed(() => route.meta.transferKind === 'out')
const loading = ref(false)
const saving = ref(false)
const open = ref(false)
const rows = ref<Transfer[]>([])
const form = reactive({
  from_owner: 'internal',
  to_owner: 'customer-A',
  lines: [{ material_code: '', qty: 1 }] })

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    rows.value = (await fetchTransfers(isOut.value ? 'out' : 'transfer')).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function openEdit() {
  form.from_owner = 'internal'
  form.to_owner = 'customer-A'
  form.lines = [{ material_code: '', qty: 1 }]
  open.value = true
}

async function onSave() {
  saving.value = true
  try {
    await createTransfer({
      kind: isOut.value ? 'out' : 'transfer',
      from_owner: form.from_owner,
      to_owner: isOut.value ? '' : form.to_owner,
      lines: form.lines })
    ElMessage.success('已建单')
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

async function onPost(row: Transfer) {
  try {
    await postTransfer(row.id)
    ElMessage.success('已过账')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReverse(row: Transfer) {
  try {
    await ElMessageBox.confirm(`反审 ${row.doc_no}？将回滚结存。`, '反审', {
      type: 'warning',
      confirmButtonText: '确认反审',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await reverseTransfer(row.id)
    ElMessage.success('已反审，单据回草稿')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

usePageReload(load)
watch(isOut, load)
</script>
