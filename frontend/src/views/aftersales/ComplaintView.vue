<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">投诉单</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">可关联销售订单 / 发货单</p>
        </div>
        <div style="display: flex; gap: 8px">
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button @click="load">刷新</el-button>
          <el-button v-if="canAdd" type="primary" @click="open = true">新建</el-button>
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
              <span>{{ col.prop ? row[col.prop as keyof Complaint] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status === 'open'" link type="success" @click="onClose(row)">关闭</el-button>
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

    <el-dialog v-model="open" title="新建投诉单" width="520px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="标题" required><el-input v-model="form.title" /></el-form-item>
        <el-form-item label="客户"><el-input v-model="form.customer_name" /></el-form-item>
        <el-form-item label="销售订单ID"><el-input-number v-model="form.so_id" :min="0" /></el-form-item>
        <el-form-item label="发货单ID"><el-input-number v-model="form.delivery_id" :min="0" /></el-form-item>
        <el-form-item label="内容"><el-input v-model="form.content" type="textarea" :rows="3" /></el-form-item>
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
import { ElMessage } from 'element-plus'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { createComplaint, fetchComplaints, setComplaintStatus, type Complaint } from '@/api/aftersales'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('qc-complaints')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'complaint_no', label: '单号', prop: 'complaint_no', width: 140 },
  { key: 'title', label: '标题', prop: 'title', width: 160 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120 },
  { key: 'so_no', label: '销售订单', prop: 'so_no', width: 130 },
  { key: 'delivery_no', label: '发货单', prop: 'delivery_no', width: 130 },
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
  tableKey: 'aftersales.complaint',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const loading = ref(false)
const saving = ref(false)
const open = ref(false)
const rows = ref<Complaint[]>([])
const form = reactive({ title: '', customer_name: '', so_id: undefined as number | undefined, delivery_id: undefined as number | undefined, content: '' })

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    rows.value = (await fetchComplaints()).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function onSave() {
  saving.value = true
  try {
    await createComplaint({
      title: form.title,
      customer_name: form.customer_name,
      so_id: form.so_id || undefined,
      delivery_id: form.delivery_id || undefined,
      content: form.content })
    ElMessage.success('已建投诉单')
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

async function onClose(row: Complaint) {
  try {
    await setComplaintStatus(row.id, 'closed')
    ElMessage.success('已关闭')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

usePageReload(load)
</script>
