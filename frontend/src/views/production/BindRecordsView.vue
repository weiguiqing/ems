<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div class="toolbar-left">
          <el-date-picker
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            clearable
            style="width: 240px"
          />
          <el-input v-model="purchaseNo" clearable placeholder="订单号" style="width: 140px" />
          <el-input v-model="barcode" clearable placeholder="板码" style="width: 160px" />
          <el-input v-model="station" clearable placeholder="站码如 W10" style="width: 120px" />
          <el-input
            v-model="keyword"
            clearable
            placeholder="物料序列号/料号/操作人"
            style="width: 180px"
            @keyup.enter="load"
          />
          <el-button type="primary" :loading="loading" @click="load">查询</el-button>
          <el-button :disabled="!rows.length" @click="onExport">导出 Excel</el-button>
        </div>
        <span class="muted">共 {{ rows.length }} 条 · SMT/插件绑料明细</span>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" size="small" border height="100%">
          <el-table-column type="index" label="序号" width="58" :index="1" />
          <el-table-column prop="scanned_at" label="绑定时间" width="160" />
          <el-table-column prop="barcode" label="板码" min-width="150" show-overflow-tooltip />
          <el-table-column prop="material_lot" label="物料序列号" min-width="160" show-overflow-tooltip />
          <el-table-column prop="material_code" label="物料编码" width="120" show-overflow-tooltip />
          <el-table-column prop="purchase_no" label="订单" min-width="130" show-overflow-tooltip />
          <el-table-column prop="mo_no" label="加工单" width="140" show-overflow-tooltip />
          <el-table-column prop="model_code" label="料号" width="120" show-overflow-tooltip />
          <el-table-column prop="station_label" label="工序" width="110" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.station_label || row.station || '—' }}
            </template>
          </el-table-column>
          <el-table-column prop="operator" label="操作人" width="88" show-overflow-tooltip />
          <el-table-column label="操作" width="80" fixed="right" align="center">
            <template #default="{ row }">
              <el-button
                link
                type="danger"
                :loading="deletingId === row.id"
                @click="onDelete(row)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { deleteBindRecord, fetchBindRecords, type BindRecord } from '@/api/processScan'
import { downloadExcel } from '@/utils/exportExcel'
import { usePageReload } from '@/composables/usePageReload'

const loading = ref(false)
const deletingId = ref<number | null>(null)
const dateRange = ref<[string, string] | null>(null)
const purchaseNo = ref('')
const barcode = ref('')
const station = ref('')
const keyword = ref('')
const rows = ref<BindRecord[]>([])

async function load() {
  loading.value = true
  try {
    const out = await fetchBindRecords({
      purchase_no: purchaseNo.value.trim() || undefined,
      barcode: barcode.value.trim() || undefined,
      station: station.value.trim() || undefined,
      keyword: keyword.value.trim() || undefined,
      date_from: dateRange.value?.[0] || undefined,
      date_to: dateRange.value?.[1] || undefined,
      limit: 2000,
    })
    rows.value = out.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function onDelete(row: BindRecord) {
  const id = Number(row.id || 0)
  if (!id) return
  try {
    await ElMessageBox.confirm(
      `删除绑料：板码 ${row.barcode || '—'} / 序列号 ${row.material_lot || '—'}？删除后可重新绑定。`,
      '确认删除',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deletingId.value = id
  try {
    await deleteBindRecord(id)
    ElMessage.success('已删除')
    rows.value = rows.value.filter((r) => r.id !== id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    deletingId.value = null
  }
}

function onExport() {
  if (!rows.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')
  downloadExcel(
    `绑料明细_${stamp}`,
    [
      '序号',
      '绑定时间',
      '板码',
      '物料序列号',
      '物料编码',
      '订单',
      '加工单',
      '料号',
      '工序',
      '站码',
      '操作人',
    ],
    rows.value.map((r, i) => [
      i + 1,
      r.scanned_at || '',
      r.barcode || '',
      r.material_lot || '',
      r.material_code || '',
      r.purchase_no || '',
      r.mo_no || '',
      r.model_code || '',
      r.station_label || '',
      r.station || '',
      r.operator || '',
    ]),
  )
  ElMessage.success(`已导出 ${rows.value.length} 条`)
}

usePageReload(load)
onMounted(load)
</script>

<style scoped>
.toolbar-left {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.erp-page-body {
  min-height: 360px;
}
</style>
