<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="rows.length"
    search-placeholder="成品编码/源文件/客户码"
    @refresh="load"
    @search="load"
  >
    <template #extra-actions>
      <el-button size="small" type="primary" @click="$router.push('/engineering/placement-import')">坐标导入</el-button>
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
          <span v-else>{{ col.prop ? row[col.prop as keyof PlacementRow] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="220" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="goImport(row)">重新导入</el-button>
          <el-button link type="primary" size="small" :disabled="!row.id" @click="openLines(row)">明细</el-button>
          <el-button link type="primary" size="small" :disabled="!row.id" @click="onExport(row)">导出</el-button>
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

  <el-drawer v-model="linesOpen" :title="`坐标明细 · ${linesTitle}`" size="55%">
    <el-input
      v-model="lineKeyword"
      size="small"
      clearable
      placeholder="位号/料号过滤"
      style="margin-bottom: 8px"
      @keyup.enter="loadLines"
    />
    <el-table v-loading="linesLoading" :data="lines" border stripe size="small" height="calc(100% - 40px)">
      <el-table-column prop="refdes" label="位号" width="100" />
      <el-table-column prop="material_hint" label="料号提示" min-width="120" show-overflow-tooltip />
      <el-table-column prop="footprint" label="封装" width="110" show-overflow-tooltip />
      <el-table-column prop="layer" label="面别" width="70" />
      <el-table-column prop="mid_x" label="X" width="90" />
      <el-table-column prop="mid_y" label="Y" width="90" />
      <el-table-column prop="rotation" label="角度" width="70" />
      <el-table-column label="跳过" width="60" align="center">
        <template #default="{ row }">{{ row.skip ? '是' : '' }}</template>
      </el-table-column>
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
  deletePlacement,
  exportPlacement,
  fetchPlacementLines,
  fetchPlacements,
  triggerDownload,
  type PlacementLine,
  type PlacementRow,
} from '@/api/engineeringAssets'

const { canOps } = usePagePerms('eng-placement')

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
  { key: 'line_count', label: '坐标点数', prop: 'line_count', width: 90, align: 'right' },
  { key: 'file_format', label: '格式', prop: 'file_format', width: 90, tooltip: true },
  { key: 'source_file', label: '源文件', prop: 'source_file', width: 140, tooltip: true },
  { key: 'source', label: '来源', prop: 'source', width: 80, tooltip: true },
  { key: 'audit_status', label: '审核', prop: 'audit_status', width: 90, tooltip: true },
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
  tableKey: 'engineering.placement-catalog',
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
const rows = ref<PlacementRow[]>([])

const linesOpen = ref(false)
const linesLoading = ref(false)
const lines = ref<PlacementLine[]>([])
const lineKeyword = ref('')
const linesFileId = ref(0)
const linesTitle = ref('')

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
    rows.value = await fetchPlacements({ keyword: q.value.trim() })
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function goImport(row: PlacementRow) {
  router.push({
    path: '/engineering/placement-import',
    query: {
      model_code: row.model_code || '',
      internal_code: row.internal_code || '',
      bom_model_id: row.bom_model_id ? String(row.bom_model_id) : '',
    },
  })
}

async function openLines(row: PlacementRow) {
  if (!row.id) return
  linesFileId.value = row.id
  linesTitle.value = row.model_code
  lineKeyword.value = ''
  linesOpen.value = true
  await loadLines()
}

async function loadLines() {
  if (!linesFileId.value) return
  linesLoading.value = true
  try {
    lines.value = await fetchPlacementLines(linesFileId.value, lineKeyword.value.trim())
  } catch (e: any) {
    ElMessage.error(e?.message || '加载明细失败')
  } finally {
    linesLoading.value = false
  }
}

async function onExport(row: PlacementRow) {
  if (!row.id) return
  try {
    const { blob, filename } = await exportPlacement(row.id)
    triggerDownload(blob, filename)
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败')
  }
}

async function onDelete(row: PlacementRow) {
  if (!row.id) return
  try {
    await ElMessageBox.confirm(`清除 ${row.model_code} 的贴片坐标？`, '清除坐标', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deletePlacement(row.id)
    ElMessage.success('已清除')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '清除失败')
  }
}

usePageReload(load)
load()
</script>
