<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="rows.length"
    search-placeholder="成品编码/名称/BOM编号/PCBA订单号/客户"
    @refresh="load"
    @search="load"
  >
    <template #extra-actions>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <el-select v-model="kindFilter" clearable placeholder="全部类型" style="width: 120px" @change="load">
        <el-option label="单板" value="board" />
        <el-option label="组装" value="assembly" />
      </el-select>
      <el-button size="small" type="success" :loading="syncing" @click="onSync">同步</el-button>
      <el-button size="small" @click="load">查询</el-button>
    </template>

    <el-table
      v-loading="loading"
      :data="rows"
      border
      stripe
      size="small"
      height="100%"
      highlight-current-row
      class="bom-list-table"
      @row-dblclick="openDetail"
    >
      <el-table-column type="index" label="#" width="48" />
      <el-table-column
        v-for="col in visibleCols"
        :key="col.key"
        :prop="col.prop"
        v-bind="colSizeProps(col.key, col.width)"
        :fixed="colFixed(col.key)"
        :align="col.align || 'left'"
        :show-overflow-tooltip="col.tooltip"
        :column-key="col.key === 'bom_kind' ? 'bom_kind' : undefined"
        :filters="col.key === 'bom_kind' ? KIND_FILTERS : undefined"
        :filter-method="col.key === 'bom_kind' ? filterKind : undefined"
        :filter-placement="col.key === 'bom_kind' ? 'bottom-end' : undefined"
        :class-name="col.key === 'bom_kind' ? 'bom-kind-col' : undefined"
        :label-class-name="col.key === 'bom_kind' ? 'bom-kind-col' : undefined"
      >
        <template #header>
          <span v-if="col.key === 'bom_kind'" class="bom-kind-header">类型</span>
          <span v-else>{{ col.label }}</span>
        </template>
        <template #default="{ row }">
          <span v-if="col.key === 'bom_kind'">{{ row.bom_kind === 'assembly' ? '组装' : '单板' }}</span>
          <span v-else-if="col.key === 'pcba_order_nos'">{{ row.pcba_order_nos || row.so_nos || '—' }}</span>
          <el-tag
            v-else-if="col.key === 'is_active'"
            :type="row.is_active ? 'success' : 'info'"
            size="small"
            effect="plain"
          >
            {{ row.is_active ? '启用' : '停用' }}
          </el-tag>
          <span v-else>{{ col.prop ? row[col.prop as keyof BomRow] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="180" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDetail(row)">明细</el-button>
          <el-button v-if="canEdit" link type="primary" size="small" @click="openEdit(row)">修改</el-button>
          <el-button v-if="canDelete" link type="danger" size="small" @click="onDelete(row)">删除</el-button>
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
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import { usePagePerms } from '@/composables/usePagePerms'
import { useRouter } from 'vue-router'

import { ElMessage, ElMessageBox } from 'element-plus'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { apiFetch } from '@/api/http'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('info-bom')

type BomRow = {
  id: number
  model_code?: string
  model_name?: string
  model_spec?: string
  version?: string
  purchase_no?: string
  so_nos?: string
  pcba_order_nos?: string
  customer_name?: string
  line_count?: number
  is_active?: boolean
  bom_kind?: string
}

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'model_code', label: '成品编码', prop: 'model_code', width: 150, tooltip: true },
  { key: 'bom_kind', label: '类型', prop: 'bom_kind', width: 108, align: 'center' },
  { key: 'model_name', label: '成品名称', prop: 'model_name', width: 150, tooltip: true },
  { key: 'model_spec', label: '规格', prop: 'model_spec', width: 150, tooltip: true },
  { key: 'purchase_no', label: 'BOM编号', prop: 'purchase_no', width: 130, tooltip: true },
  { key: 'pcba_order_nos', label: 'PCBA订单号', width: 160, tooltip: true },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120, tooltip: true },
  { key: 'line_count', label: '明细行数', prop: 'line_count', width: 90, align: 'right' },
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
  tableKey: 'master.boms',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const router = useRouter()
const loading = ref(false)
const syncing = ref(false)
const q = ref('')
const kindFilter = ref('')
const rows = ref<BomRow[]>([])

const KIND_FILTERS = [
  { text: '单板', value: 'board' },
  { text: '组装', value: 'assembly' },
]

function filterKind(value: string, row: BomRow) {
  const kind = (row.bom_kind || 'board').trim() || 'board'
  return kind === value
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const qs = new URLSearchParams()
    if (q.value) qs.set('q', q.value)
    if (kindFilter.value) qs.set('bom_kind', kindFilter.value)
    qs.set('active_only', 'false')
    qs.set('limit', '300')
    const res = await apiFetch<{ items: BomRow[] }>(`/planning/boms?${qs}`)
    rows.value = res.items || []
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function onSync() {
  if (syncing.value) return
  syncing.value = true
  try {
    const started = await apiFetch<{
      ok?: boolean
      job_id?: string
      status?: string
      message?: string
      async?: boolean
      boms?: { fetched?: number; created?: number; updated?: number; detail_lines?: number }
    }>('/planning/boms/sync', {
      method: 'POST',
      timeoutMs: 30000,
    })
    const jobId = (started.job_id || '').trim()
    if (!jobId || started.status === 'done') {
      ElMessage.success(started.message || '同步完成')
      await load()
      return
    }
    ElMessage.info(started.message || '已启动后台同步…')
    const deadline = Date.now() + 15 * 60 * 1000
    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 2000))
      const job = await apiFetch<{
        status?: string
        message?: string
        error?: string
        boms?: { fetched?: number; created?: number; updated?: number; detail_lines?: number }
      }>(`/planning/boms/sync/jobs/${encodeURIComponent(jobId)}`, { timeoutMs: 15000 })
      const st = String(job.status || '')
      if (st === 'done') {
        ElMessage.success(job.message || '同步完成')
        await load()
        return
      }
      if (st === 'failed') {
        throw new Error(job.error || job.message || '同步失败')
      }
    }
    throw new Error('同步超时，请稍后刷新列表查看结果')
  } catch (e: any) {
    ElMessage.error(e?.message || '同步失败')
  } finally {
    syncing.value = false
  }
}

function openDetail(row: BomRow) {
  router.push(`/master/boms/${row.id}`)
}

function openEdit(row: BomRow) {
  router.push({ path: `/master/boms/${row.id}`, query: { edit: '1' } })
}

async function onDelete(row: BomRow) {
  try {
    await ElMessageBox.confirm(
      `确认删除 BOM「${row.model_code || row.id}」？删除后不可恢复。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await apiFetch(`/planning/boms/${row.id}`, { method: 'DELETE' })
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败')
  }
}

usePageReload(load)
</script>

<style scoped>
/* 类型列带筛选图标时，与其它表头垂直居中对齐 */
.bom-list-table :deep(thead th.el-table__cell) {
  vertical-align: middle;
}
.bom-list-table :deep(thead th.bom-kind-col > .cell) {
  display: flex !important;
  align-items: center;
  justify-content: center;
  gap: 2px;
  height: 100%;
  line-height: 23px;
  padding-top: 0;
  padding-bottom: 0;
}
.bom-list-table :deep(thead th.bom-kind-col .bom-kind-header) {
  line-height: 23px;
}
.bom-list-table :deep(thead th.bom-kind-col .el-table__column-filter-trigger) {
  display: inline-flex;
  align-items: center;
  line-height: 1;
  margin-top: 0;
  vertical-align: middle;
}
</style>
