<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="rows.length"
    search-placeholder="成品编码/资料包名/客户码"
    @refresh="load"
    @search="load"
  >
    <template #extra-actions>
      <el-button size="small" type="primary" @click="$router.push('/engineering/gerber-import')">Gerber导入</el-button>
      <el-button size="small" @click="load">查询</el-button>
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
            v-if="col.key === 'asset_status'"
            :type="statusType(row.asset_status || row.status)"
            size="small"
            effect="plain"
          >
            {{ statusLabel(row.asset_status || row.status) }}
          </el-tag>
          <span v-else>{{ col.prop ? row[col.prop as keyof GerberRow] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="260" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="goImport(row)">重新导入</el-button>
          <el-button link type="primary" size="small" :disabled="!row.id" @click="openFiles(row)">文件</el-button>
          <el-button link type="primary" size="small" :disabled="!row.id" @click="onExport(row)">导出</el-button>
          <el-button link type="warning" size="small" :disabled="!row.id" @click="onReaudit(row)">复审</el-button>
          <el-button link type="danger" size="small" :disabled="!row.id" @click="onDelete(row)">清除</el-button>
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

  <el-drawer v-model="filesOpen" :title="`Gerber 文件 · ${filesTitle}`" size="50%">
    <el-table v-loading="filesLoading" :data="files" border stripe size="small" height="100%">
      <el-table-column prop="name" label="文件名" min-width="200" show-overflow-tooltip />
      <el-table-column prop="ext" label="扩展名" width="80" />
      <el-table-column prop="kind" label="类型" width="100" show-overflow-tooltip />
      <el-table-column prop="size" label="大小" width="90" align="right" />
      <el-table-column label="有效" width="70" align="center">
        <template #default="{ row }">
          <el-tag :type="row.valid === false ? 'danger' : 'success'" size="small" effect="plain">
            {{ row.valid === false ? '否' : '是' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="message" label="说明" min-width="120" show-overflow-tooltip />
    </el-table>
  </el-drawer>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import {
  deleteGerber,
  exportGerber,
  fetchGerberFiles,
  fetchGerbers,
  reauditGerber,
  triggerDownload,
  type GerberFile,
  type GerberRow,
} from '@/api/engineeringAssets'

const { canOps } = usePagePerms('eng-gerber')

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
  { key: 'model_name', label: '成品名称', prop: 'model_name', width: 140, tooltip: true },
  { key: 'internal_code', label: '客户码', prop: 'internal_code', width: 90, tooltip: true },
  { key: 'asset_status', label: '资料状态', width: 100, align: 'center' },
  { key: 'file_count', label: '文件数', prop: 'file_count', width: 80, align: 'right' },
  { key: 'package_name', label: '资料包', prop: 'package_name', width: 120, tooltip: true },
  { key: 'source', label: '来源', prop: 'source', width: 80, tooltip: true },
  { key: 'audit_status', label: '审核', prop: 'audit_status', width: 90, tooltip: true },
  { key: 'audit_message', label: '审核说明', prop: 'audit_message', width: 140, tooltip: true },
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
  tableKey: 'engineering.gerber-catalog',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const router = useRouter()
const loading = ref(false)
const q = ref('')
const rows = ref<GerberRow[]>([])

const filesOpen = ref(false)
const filesLoading = ref(false)
const files = ref<GerberFile[]>([])
const filesTitle = ref('')

function statusLabel(s?: string) {
  if (s === 'imported' || s === 'ready') return '已导入'
  if (s === 'failed') return '失败'
  return '待导入'
}
function statusType(s?: string) {
  if (s === 'imported' || s === 'ready') return 'success'
  if (s === 'failed') return 'danger'
  return 'info'
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    rows.value = await fetchGerbers({ keyword: q.value.trim() })
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function goImport(row: GerberRow) {
  router.push({
    path: '/engineering/gerber-import',
    query: {
      model_code: row.model_code || '',
      internal_code: row.internal_code || '',
      bom_model_id: row.bom_model_id ? String(row.bom_model_id) : '',
    },
  })
}

async function openFiles(row: GerberRow) {
  if (!row.id) return
  filesTitle.value = row.model_code
  filesOpen.value = true
  filesLoading.value = true
  try {
    files.value = await fetchGerberFiles(row.id)
  } catch (e: any) {
    ElMessage.error(e?.message || '加载文件失败')
  } finally {
    filesLoading.value = false
  }
}

async function onExport(row: GerberRow) {
  if (!row.id) return
  try {
    const { blob, filename } = await exportGerber(row.id)
    triggerDownload(blob, filename)
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败')
  }
}

async function onReaudit(row: GerberRow) {
  if (!row.id) return
  try {
    const res = await reauditGerber(row.id)
    ElMessage.success(res.audit_message || `复审完成：${res.audit_status}`)
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '复审失败')
  }
}

async function onDelete(row: GerberRow) {
  if (!row.id) return
  try {
    await ElMessageBox.confirm(`清除 ${row.model_code} 的 Gerber 资料？`, '清除 Gerber', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteGerber(row.id)
    ElMessage.success('已清除')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '清除失败')
  }
}

usePageReload(load)
load()
</script>
