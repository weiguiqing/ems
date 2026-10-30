<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div class="toolbar-left">
          <el-select v-model="segment" clearable placeholder="分段" style="width: 110px">
            <el-option label="全部" value="" />
            <el-option label="SMT" value="smt" />
            <el-option label="DIP" value="dip" />
            <el-option label="整机" value="assy" />
          </el-select>
          <el-select v-model="status" style="width: 120px">
            <el-option label="已修好/关单" value="done" />
            <el-option label="待修/维修中" value="active" />
            <el-option label="已关闭" value="closed" />
            <el-option label="维修中" value="repairing" />
            <el-option label="待修" value="open" />
            <el-option label="全部状态" value="" />
          </el-select>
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
          <el-input
            v-model="keyword"
            clearable
            placeholder="料号/现象/位号/措施"
            style="width: 160px"
            @keyup.enter="load"
          />
          <el-button type="primary" :loading="loading" @click="load">查询</el-button>
          <el-button :disabled="!rows.length" @click="onExport">导出 Excel</el-button>
        </div>
        <span class="muted">共 {{ rows.length }} 条 · SMT/DIP/整机维修留档</span>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" size="small" border height="100%">
          <el-table-column type="index" label="序号" width="58" :index="1" />
          <el-table-column prop="status_label" label="状态" width="88" />
          <el-table-column label="分段" width="72">
            <template #default="{ row }">{{ segmentLabel(row.repair_segment) }}</template>
          </el-table-column>
          <el-table-column prop="barcode" label="板码" min-width="150" show-overflow-tooltip />
          <el-table-column prop="purchase_no" label="订单" min-width="130" show-overflow-tooltip />
          <el-table-column prop="model_code" label="料号" width="120" show-overflow-tooltip />
          <el-table-column prop="fail_station_label" label="不良站" width="100" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.fail_station_label || row.fail_station || '—' }}
            </template>
          </el-table-column>
          <el-table-column prop="defect_pairs" label="位号+现象" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.defect_pairs || row.defect_symptom || '—' }}
            </template>
          </el-table-column>
          <el-table-column prop="defect_symptom" label="不良现象" min-width="120" show-overflow-tooltip />
          <el-table-column prop="repair_refdes" label="维修位号" min-width="110" show-overflow-tooltip />
          <el-table-column prop="repair_action" label="怎么修好" min-width="160" show-overflow-tooltip />
          <el-table-column prop="opened_by" label="开单人" width="88" show-overflow-tooltip />
          <el-table-column prop="started_by" label="维修人" width="88" show-overflow-tooltip />
          <el-table-column prop="closed_by" label="关单人" width="88" show-overflow-tooltip />
          <el-table-column prop="opened_at" label="送修时间" width="150" />
          <el-table-column prop="started_at" label="开工时间" width="150" />
          <el-table-column prop="closed_at" label="关单时间" width="150" />
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { fetchRepairTickets, type RepairTicket } from '@/api/processScan'
import { downloadExcel } from '@/utils/exportExcel'
import { usePageReload } from '@/composables/usePageReload'

const loading = ref(false)
const segment = ref('')
const status = ref('done')
const dateRange = ref<[string, string] | null>(null)
const purchaseNo = ref('')
const barcode = ref('')
const keyword = ref('')
const rows = ref<RepairTicket[]>([])

function segmentLabel(seg?: string) {
  const s = String(seg || '').toLowerCase()
  if (s === 'smt') return 'SMT'
  if (s === 'dip') return 'DIP'
  if (s === 'assy') return '整机'
  return '—'
}

async function load() {
  loading.value = true
  try {
    const out = await fetchRepairTickets({
      status: status.value || undefined,
      segment: segment.value || undefined,
      purchase_no: purchaseNo.value.trim() || undefined,
      barcode: barcode.value.trim() || undefined,
      keyword: keyword.value.trim() || undefined,
      date_from: dateRange.value?.[0] || undefined,
      date_to: dateRange.value?.[1] || undefined,
      limit: 1000,
    })
    rows.value = out.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function onExport() {
  if (!rows.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')
  downloadExcel(
    `维修管理_${stamp}`,
    [
      '序号',
      '状态',
      '分段',
      '板码',
      '订单',
      '料号',
      '不良站',
      '位号+现象',
      '不良现象',
      '维修位号',
      '怎么修好',
      '开单人',
      '维修人',
      '关单人',
      '送修时间',
      '开工时间',
      '关单时间',
    ],
    rows.value.map((r, i) => [
      i + 1,
      r.status_label || r.status || '',
      segmentLabel(r.repair_segment),
      r.barcode || '',
      r.purchase_no || '',
      r.model_code || '',
      r.fail_station_label || r.fail_station || '',
      r.defect_pairs || '',
      r.defect_symptom || r.defect_phenomenon || '',
      r.repair_refdes || r.defect_refdes || '',
      r.repair_action || '',
      r.opened_by || '',
      r.started_by || '',
      r.closed_by || '',
      r.opened_at || '',
      r.started_at || '',
      r.closed_at || '',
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
