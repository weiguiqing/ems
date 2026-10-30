<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">条码打印登记</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            同步资材「景立创条码 / 客供条码」打印记录，供查询补录，并给 ICT/AOI 按条码挂订单。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <el-button type="primary" :loading="syncing" @click="onSync()">同步共享盘</el-button>
          <el-button :loading="syncing" @click="onSync('A061,A139')">同步 A061+A139</el-button>
          <el-button @click="openManual()">手工补录</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" class="bp-filter" @submit.prevent="onSearch">
          <el-form-item label="关键词">
            <el-input v-model="filters.q" clearable placeholder="订单/料号/机型/条码" style="width: 220px" @keyup.enter="onSearch" />
          </el-form-item>
          <el-form-item label="条码查单">
            <el-input v-model="filters.barcode" clearable placeholder="整段条码" style="width: 220px" @keyup.enter="onSearch" />
          </el-form-item>
          <el-form-item label="机种">
            <el-input v-model="filters.machine_code" clearable placeholder="如 A139" style="width: 100px" />
          </el-form-item>
          <el-form-item label="来源">
            <el-select v-model="filters.source_type" clearable placeholder="全部" style="width: 130px">
              <el-option label="景立创条码" value="jlc_print" />
              <el-option label="客供条码" value="customer_supply" />
              <el-option label="手工" value="manual" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="onSearch">查询</el-button>
            <el-button @click="onReset">重置</el-button>
          </el-form-item>
        </el-form>

        <el-alert
          v-if="lookupTip"
          :title="lookupTip"
          type="success"
          show-icon
          :closable="true"
          style="margin-bottom: 10px"
          @close="lookupTip = ''"
        />

        <el-table v-loading="loading" :data="rows" border stripe size="small" height="calc(100vh - 280px)">
          <el-table-column prop="machine_code" label="机种" width="72" />
          <el-table-column label="来源" width="96">
            <template #default="{ row }">{{ sourceLabel(row.source_type) }}</template>
          </el-table-column>
          <el-table-column prop="order_no" label="订单号" min-width="140" show-overflow-tooltip />
          <el-table-column prop="purchase_no" label="挂单号" min-width="120" show-overflow-tooltip />
          <el-table-column prop="pcba_code" label="PCBA料号" min-width="120" show-overflow-tooltip />
          <el-table-column prop="model_name" label="机型" min-width="140" show-overflow-tooltip />
          <el-table-column prop="qty" label="数量" width="70" align="right" />
          <el-table-column prop="seq_start" label="起始序列号" min-width="160" show-overflow-tooltip />
          <el-table-column prop="seq_end" label="结束序列号" min-width="160" show-overflow-tooltip />
          <el-table-column prop="printed_at" label="打印时间" width="110" />
          <el-table-column prop="picker" label="领取人" width="80" />
          <el-table-column label="解析" width="88">
            <template #default="{ row }">
              <el-tag :type="row.parse_status === 'ok' ? 'success' : 'warning'" size="small">
                {{ row.parse_status || '—' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="source_file" label="来源文件" min-width="140" show-overflow-tooltip />
          <el-table-column label="操作" width="88" fixed="right">
            <template #default="{ row }">
              <el-button link type="danger" @click="onDelete(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="margin-top: 10px; display: flex; justify-content: flex-end">
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="pageSize"
            :total="total"
            :page-sizes="[20, 50, 100]"
            layout="total, sizes, prev, pager, next"
            small
            background
            @current-change="load"
            @size-change="onPageSizeChange"
          />
        </div>
      </div>
    </div>

    <el-dialog v-model="manualOpen" title="手工补录条码区间" width="520px" destroy-on-close>
      <el-form label-width="96px">
        <el-form-item label="机种">
          <el-input v-model="manual.machine_code" placeholder="A139" />
        </el-form-item>
        <el-form-item label="订单号" required>
          <el-input v-model="manual.order_no" />
        </el-form-item>
        <el-form-item label="PCBA料号">
          <el-input v-model="manual.pcba_code" />
        </el-form-item>
        <el-form-item label="机型">
          <el-input v-model="manual.model_name" />
        </el-form-item>
        <el-form-item label="数量">
          <el-input-number v-model="manual.qty" :min="0" />
        </el-form-item>
        <el-form-item label="起始序列号" required>
          <el-input v-model="manual.seq_start" />
        </el-form-item>
        <el-form-item label="结束序列号">
          <el-input v-model="manual.seq_end" placeholder="空则等于起始" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="manual.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="manualOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onSaveManual">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  deleteBarcodePrintRecord,
  fetchBarcodePrintRecords,
  lookupBarcodePrint,
  saveBarcodePrintRecord,
  syncBarcodePrint,
  type BarcodePrintRecord,
} from '@/api/barcodePrint'

const loading = ref(false)
const syncing = ref(false)
const saving = ref(false)
const rows = ref<BarcodePrintRecord[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const lookupTip = ref('')
const filters = reactive({
  q: '',
  barcode: '',
  machine_code: '',
  source_type: '',
})

const manualOpen = ref(false)
const manual = reactive({
  machine_code: '',
  order_no: '',
  pcba_code: '',
  model_name: '',
  qty: 0,
  seq_start: '',
  seq_end: '',
  remark: '',
})

function sourceLabel(v: string) {
  if (v === 'jlc_print') return '景立创'
  if (v === 'customer_supply') return '客供'
  if (v === 'manual') return '手工'
  return v || '—'
}

async function load() {
  loading.value = true
  lookupTip.value = ''
  try {
    if (filters.barcode.trim()) {
      const hit = await lookupBarcodePrint(filters.barcode.trim())
      if (hit.ok) {
        lookupTip.value = `条码 ${hit.barcode} → 订单 ${hit.order_no || hit.purchase_no} · ${hit.machine_code || ''} · 流水 ${hit.seq_from}-${hit.seq_to}`
      } else {
        lookupTip.value = hit.message || '未匹配'
      }
    }
    const data = await fetchBarcodePrintRecords({
      q: filters.q,
      barcode: filters.barcode,
      machine_code: filters.machine_code,
      source_type: filters.source_type,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  void load()
}

function onReset() {
  filters.q = ''
  filters.barcode = ''
  filters.machine_code = ''
  filters.source_type = ''
  page.value = 1
  void load()
}

function onPageSizeChange() {
  page.value = 1
  void load()
}

async function onSync(machines = '') {
  syncing.value = true
  try {
    const r = await syncBarcodePrint(machines)
    if (r.ok === false) {
      ElMessage.error(r.message || '同步失败')
    } else {
      ElMessage.success(r.message || '同步完成')
    }
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '同步失败')
  } finally {
    syncing.value = false
  }
}

function openManual() {
  manual.machine_code = filters.machine_code || ''
  manual.order_no = ''
  manual.pcba_code = ''
  manual.model_name = ''
  manual.qty = 0
  manual.seq_start = ''
  manual.seq_end = ''
  manual.remark = ''
  manualOpen.value = true
}

async function onSaveManual() {
  if (!manual.order_no.trim() || !manual.seq_start.trim()) {
    ElMessage.warning('请填写订单号和起始序列号')
    return
  }
  saving.value = true
  try {
    const r = await saveBarcodePrintRecord({ ...manual })
    if (r.parse_status !== 'ok') {
      ElMessage.warning(r.parse_message || '已保存但区间解析异常')
    } else {
      ElMessage.success('已保存')
    }
    manualOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onDelete(row: BarcodePrintRecord) {
  if (!row?.id) return
  try {
    await ElMessageBox.confirm(
      `删除登记「${row.order_no || row.id}」${row.seq_start ? `（${row.seq_start}${row.seq_end ? ' ~ ' + row.seq_end : ''}）` : ''}？\n同步共享盘后可能再次导入。`,
      '删除记录',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteBarcodePrintRecord(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

onMounted(() => {
  void load()
})
</script>

<style scoped>
.bp-filter {
  margin-bottom: 8px;
}
</style>
