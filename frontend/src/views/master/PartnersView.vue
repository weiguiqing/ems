<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="rows.length"
    search-placeholder="编码/名称"
    :show-add="canAdd"
    @add="openEdit()"
    @refresh="load"
    @search="load"
  >
    <template #extra-actions>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
    </template>
        <el-table
          v-loading="loading"
          :data="rows"
          border
          stripe
          size="small"
          height="100%"
          highlight-current-row
          @row-dblclick="(row) => openDetail(row)"
        >
          <el-table-column type="index" label="#" width="48" />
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
              <el-tag
                v-if="col.key === 'is_active'"
                :type="row.is_active ? 'success' : 'info'"
                size="small"
                effect="plain"
              >
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
              <span v-else>{{ col.prop ? row[col.prop as keyof Partner] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="180" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openDetail(row)">详情</el-button>
              <el-button v-if="canEdit" link type="primary" size="small" @click="openEdit(row)">修改</el-button>
              <el-button v-if="canDelete" link type="danger" size="small" @click="onRemove(row)">删除</el-button>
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

    <el-drawer v-model="detailOpen" :title="kind === 'supplier' ? '供应商详情' : '客户详情'" size="520px" destroy-on-close>
      <template v-if="detail">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="编码">{{ detail.code }}</el-descriptions-item>
          <el-descriptions-item label="名称">{{ detail.name }}</el-descriptions-item>
          <el-descriptions-item label="简称">{{ detail.short_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="联系人">{{ detail.contact || '—' }}</el-descriptions-item>
          <el-descriptions-item label="电话">{{ detail.phone || '—' }}</el-descriptions-item>
          <el-descriptions-item label="地址">{{ detail.address || '—' }}</el-descriptions-item>
          <el-descriptions-item label="税号">{{ detail.tax_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="备注">{{ detail.remark || '—' }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="detail.is_active ? 'success' : 'info'" size="small">
              {{ detail.is_active ? '启用' : '停用' }}
            </el-tag>
          </el-descriptions-item>
        </el-descriptions>
        <div style="margin-top: 20px; display: flex; gap: 8px">
          <el-button v-if="canEdit" type="primary" @click="openEdit(detail); detailOpen = false">编辑</el-button>
          <el-button v-if="canDelete" type="danger" plain @click="onRemove(detail)">删除</el-button>
        </div>
      </template>
    </el-drawer>

    <el-dialog v-model="open" :title="form.id ? '编辑' : '新建'" width="520px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="编码" required>
          <el-input v-model="form.code" />
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item label="简称">
          <el-input v-model="form.short_name" />
        </el-form-item>
        <el-form-item label="联系人">
          <el-input v-model="form.contact" />
        </el-form-item>
        <el-form-item label="电话">
          <el-input v-model="form.phone" />
        </el-form-item>
        <el-form-item label="地址">
          <el-input v-model="form.address" />
        </el-form-item>
        <el-form-item label="税号">
          <el-input v-model="form.tax_no" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.is_active" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import { usePagePerms } from '@/composables/usePagePerms'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import {
  deleteCustomer,
  deleteSupplier,
  fetchCustomer,
  fetchCustomers,
  fetchSupplier,
  fetchSuppliers,
  saveCustomer,
  saveSupplier,
  type Partner } from '@/api/master'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('info-customer')

const route = useRoute()
const kind = computed(() => (route.meta.partnerKind === 'supplier' ? 'supplier' : 'customer'))
const pageTitle = computed(() => (kind.value === 'supplier' ? '供应商' : '客户资料'))
const pageHint = computed(() =>
  kind.value === 'supplier'
    ? '维护供应商基础信息（编码、联系人、税号等）'
    : 'ERP 主数据 · 无预置外部客户，请自行维护',
)

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'code', label: '编码', prop: 'code', width: 120 },
  { key: 'name', label: '名称', prop: 'name', width: 140, tooltip: true },
  { key: 'short_name', label: '简称', prop: 'short_name', width: 100 },
  { key: 'contact', label: '联系人', prop: 'contact', width: 100 },
  { key: 'phone', label: '电话', prop: 'phone', width: 120 },
  { key: 'address', label: '地址', prop: 'address', width: 160, tooltip: true },
  { key: 'is_active', label: '状态', width: 70, align: 'center' },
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
  tableKey: 'master.partners',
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
const detailOpen = ref(false)
const q = ref('')
const rows = ref<Partner[]>([])
const detail = ref<Partner | null>(null)
const form = reactive({
  id: 0,
  code: '',
  name: '',
  short_name: '',
  contact: '',
  phone: '',
  address: '',
  tax_no: '',
  remark: '',
  is_active: true })

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const res =
      kind.value === 'supplier'
        ? await fetchSuppliers({ q: q.value, active_only: false })
        : await fetchCustomers({ q: q.value, active_only: false })
    rows.value = res.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function openDetail(row: Partner) {
  try {
    detail.value =
      kind.value === 'supplier' ? await fetchSupplier(row.id) : await fetchCustomer(row.id)
    detailOpen.value = true
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载详情失败')
  }
}

function openEdit(row?: Partner) {
  form.id = row?.id || 0
  form.code = row?.code || ''
  form.name = row?.name || ''
  form.short_name = row?.short_name || ''
  form.contact = row?.contact || ''
  form.phone = row?.phone || ''
  form.address = row?.address || ''
  form.tax_no = row?.tax_no || ''
  form.remark = row?.remark || ''
  form.is_active = row?.is_active ?? true
  open.value = true
}

async function onSave() {
  if (!form.code.trim() || !form.name.trim()) {
    ElMessage.warning('请填写编码和名称')
    return
  }
  saving.value = true
  try {
    const payload = {
      id: form.id || undefined,
      code: form.code.trim(),
      name: form.name.trim(),
      short_name: form.short_name,
      contact: form.contact,
      phone: form.phone,
      address: form.address,
      tax_no: form.tax_no,
      remark: form.remark,
      is_active: form.is_active }
    if (kind.value === 'supplier') await saveSupplier(payload)
    else await saveCustomer(payload)
    ElMessage.success('已保存')
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onRemove(row: Partner | null) {
  if (!row?.id) return
  const label = kind.value === 'supplier' ? '供应商' : '客户'
  try {
    await ElMessageBox.confirm(
      `确认删除${label}「${row.code} ${row.name}」？删除后不可恢复。`,
      `删除${label}`,
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
    if (kind.value === 'supplier') await deleteSupplier(row.id)
    else await deleteCustomer(row.id)
    ElMessage.success('已删除')
    detailOpen.value = false
    await load()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

usePageReload(load)
watch(kind, () => {
  q.value = ''
  detailOpen.value = false
  load()
})
</script>
