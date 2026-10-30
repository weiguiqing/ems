<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div class="toolbar-left">
          <el-date-picker
            v-model="month"
            type="month"
            value-format="YYYY-MM"
            placeholder="年月"
            clearable
            style="width: 140px"
          />
          <el-input v-model="customer" clearable placeholder="客户" style="width: 100px" />
          <el-select v-model="judge" clearable placeholder="判定" style="width: 100px">
            <el-option label="OK" value="OK" />
            <el-option label="NG" value="NG" />
          </el-select>
          <el-input v-model="processName" clearable placeholder="工序" style="width: 100px" />
          <el-input
            v-model="keyword"
            clearable
            placeholder="订单/单板"
            style="width: 140px"
            @keyup.enter="load"
          />
          <el-button type="primary" :loading="loading" @click="load">查询</el-button>
        </div>
        <span class="muted">共 {{ total }} 条</span>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" size="small" border height="100%">
          <el-table-column prop="inspect_date" label="日期" width="110">
            <template #default="{ row }">{{ (row.inspect_date || '').slice(0, 10) }}</template>
          </el-table-column>
          <el-table-column prop="process_name" label="工序" width="72" />
          <el-table-column prop="customer_code" label="客户" width="72" />
          <el-table-column prop="order_no" label="订单号" width="140" show-overflow-tooltip />
          <el-table-column prop="board_code" label="单板编码" width="120" show-overflow-tooltip />
          <el-table-column prop="submit_qty" label="送检" width="72" align="right" />
          <el-table-column prop="sample_qty" label="抽检" width="72" align="right" />
          <el-table-column prop="judge" label="判定" width="64" align="center">
            <template #default="{ row }">
              <el-tag :type="row.judge === 'NG' ? 'danger' : 'success'" size="small" effect="plain">
                {{ row.judge || '—' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="defect_qty" label="不良数" width="72" align="right" />
          <el-table-column prop="defect_desc" label="不良现象" min-width="160" show-overflow-tooltip />
          <el-table-column prop="inspector" label="检验员" width="88" />
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { fetchQaMonthlyLotInspects } from '@/api/quality'
import { usePageReload } from '@/composables/usePageReload'

const loading = ref(false)
const month = ref('')
const customer = ref('')
const judge = ref('')
const processName = ref('')
const keyword = ref('')
const total = ref(0)
const rows = ref<Array<Record<string, unknown>>>([])

async function load() {
  loading.value = true
  try {
    const out = await fetchQaMonthlyLotInspects({
      year_month: month.value || undefined,
      customer_code: customer.value || undefined,
      judge: judge.value || undefined,
      process_name: processName.value || undefined,
      keyword: keyword.value || undefined,
      limit: 100,
    })
    total.value = out.total
    rows.value = out.items
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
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
