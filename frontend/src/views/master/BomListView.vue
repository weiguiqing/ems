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
      <el-select v-model="kindFilter" clearable placeholder="全部类型" style="width: 120px" @change="load">
        <el-option label="单板" value="board" />
        <el-option label="组装" value="assembly" />
      </el-select>
      <el-button size="small" type="primary" @click="$router.push('/engineering/docs')">BOM导入</el-button>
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
      <el-table-column prop="model_code" label="成品编码" width="150" show-overflow-tooltip />
      <el-table-column
        prop="bom_kind"
        width="108"
        align="center"
        column-key="bom_kind"
        :filters="KIND_FILTERS"
        :filter-method="filterKind"
        filter-placement="bottom-end"
        class-name="bom-kind-col"
        label-class-name="bom-kind-col"
      >
        <template #header>
          <span class="bom-kind-header">类型</span>
        </template>
        <template #default="{ row }">{{ row.bom_kind === 'assembly' ? '组装' : '单板' }}</template>
      </el-table-column>
      <el-table-column prop="model_name" label="成品名称" min-width="150" show-overflow-tooltip />
      <el-table-column prop="model_spec" label="规格" min-width="150" show-overflow-tooltip />
      <el-table-column prop="version" label="版本" width="80" show-overflow-tooltip />
      <el-table-column prop="purchase_no" label="BOM编号" width="130" show-overflow-tooltip />
      <el-table-column label="PCBA订单号" width="160" show-overflow-tooltip>
        <template #default="{ row }">{{ row.pcba_order_nos || row.so_nos || '—' }}</template>
      </el-table-column>
      <el-table-column prop="customer_name" label="客户" width="120" show-overflow-tooltip />
      <el-table-column prop="line_count" label="明细行数" width="90" align="right" />
      <el-table-column label="状态" width="70" align="center">
        <template #default="{ row }">
          <el-tag :type="row.is_active ? 'success' : 'info'" size="small" effect="plain">
            {{ row.is_active ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="180" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDetail(row)">明细</el-button>
          <el-button link type="primary" size="small" @click="openEdit(row)">修改</el-button>
          <el-button link type="danger" size="small" @click="onDelete(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
  </KgwListPage>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import { apiFetch } from '@/api/http'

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

const router = useRouter()
const loading = ref(false)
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

async function load() {
  loading.value = true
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
    loading.value = false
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
