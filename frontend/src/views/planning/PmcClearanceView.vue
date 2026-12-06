<template>
  <div class="erp-content erp-content--flush cl-page">
    <div class="cl-card">
      <div class="cl-toolbar">
        <div class="cl-title">
          <h2>订单清尾</h2>
          <span class="cl-sub">
            {{
              meta?.sla_note ||
              `差额板码清到下一工序 · 第一次从下达起算不超过 ${meta?.default_days || 5} 天 · 剩余≤${meta?.warn_hours || 24}h 告警 · 最多 ${meta?.max_rounds || 3} 轮`
            }}
          </span>
        </div>
        <div class="cl-actions">
          <el-input
            v-model="keyword"
            size="small"
            clearable
            placeholder="单号 / 料号"
            style="width: 180px"
            @keyup.enter="reload"
          />
          <el-select v-model="statusFilter" size="small" style="width: 120px" @change="reload">
            <el-option label="进行中" value="open" />
            <el-option label="已完成" value="done" />
            <el-option label="全部" value="all" />
          </el-select>
          <el-select v-model="overdueFilter" size="small" style="width: 130px" @change="reload">
            <el-option label="全部超期" :value="0" />
            <el-option label="一次及以上" :value="1" />
            <el-option label="二次及以上" :value="2" />
            <el-option label="三次" :value="3" />
          </el-select>
          <el-button size="small" :loading="loading" @click="reload">刷新列表</el-button>
          <el-button size="small" type="primary" :loading="refreshing" @click="onRefresh">重算差额</el-button>
          <el-button size="small" :disabled="!items.length" @click="exportList">导出</el-button>
        </div>
      </div>

      <div class="cl-body" v-loading="loading">
        <el-table
          :data="items"
          size="small"
          border
          stripe
          height="100%"
          row-key="id"
          empty-text="暂无清尾项（点「重算差额」扫描在产单）"
          :row-class-name="rowClass"
          @expand-change="onExpand"
        >
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="expand-wrap" v-loading="detailLoadingId === row.id">
                <div class="expand-block">
                  <div class="expand-head">
                    <span>剩余板码（{{ (detailMap[row.id]?.barcodes || []).length }}）</span>
                    <el-button
                      size="small"
                      link
                      type="primary"
                      :disabled="!(detailMap[row.id]?.barcodes || []).length"
                      @click="copyBarcodes(row.id)"
                    >
                      复制编码
                    </el-button>
                    <el-button
                      size="small"
                      link
                      type="primary"
                      :disabled="!(detailMap[row.id]?.barcodes || []).length"
                      @click="exportBarcodes(row)"
                    >
                      导出板码
                    </el-button>
                  </div>
                  <el-table
                    v-if="(detailMap[row.id]?.barcodes || []).length"
                    :data="(detailMap[row.id]?.barcodes || []).map((b) => ({ barcode: b }))"
                    size="small"
                    border
                    max-height="260"
                  >
                    <el-table-column prop="barcode" label="板码" min-width="220" show-overflow-tooltip />
                  </el-table>
                  <div v-else class="muted">暂无差额板码（贴码区间可能未登记）</div>
                </div>
                <div class="expand-block">
                  <div class="expand-head"><span>清尾轮次</span></div>
                  <el-table
                    :data="detailMap[row.id]?.rounds || []"
                    size="small"
                    border
                    empty-text="无轮次"
                  >
                    <el-table-column prop="round_no" label="轮次" width="70" />
                    <el-table-column prop="due_at" label="截止" width="160" />
                    <el-table-column prop="owner_user" label="责任人" width="100" />
                    <el-table-column prop="set_by" label="设定人" width="100" />
                    <el-table-column prop="result" label="结果" width="90" />
                    <el-table-column prop="note" label="备注" min-width="140" show-overflow-tooltip />
                  </el-table>
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="purchase_no" label="订单" width="140" show-overflow-tooltip />
          <el-table-column prop="model_code" label="料号" width="120" show-overflow-tooltip />
          <el-table-column prop="edge_label" label="工序" width="140" show-overflow-tooltip />
          <el-table-column prop="order_qty" label="订单数" width="80" align="right" />
          <el-table-column prop="passed_qty" label="已交" width="70" align="right" />
          <el-table-column prop="remain_qty" label="剩余" width="70" align="right">
            <template #default="{ row }">
              <strong :class="{ danger: row.remain_qty > 0 }">{{ row.remain_qty }}</strong>
            </template>
          </el-table-column>
          <el-table-column prop="released_at" label="下达" width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.released_at || '—' }}</template>
          </el-table-column>
          <el-table-column prop="due_at" label="到期日" width="150" show-overflow-tooltip />
          <el-table-column label="剩余小时" width="100" align="right">
            <template #default="{ row }">
              <span v-if="row.status !== 'open' || row.remain_hours == null" class="muted">—</span>
              <strong v-else-if="row.alert_level === 'overdue'" class="danger">
                超 {{ Math.abs(Number(row.remain_hours)).toFixed(1) }}h
              </strong>
              <strong v-else-if="row.alert_level === 'warn'" class="warn">
                {{ Number(row.remain_hours).toFixed(1) }}h
              </strong>
              <span v-else>{{ Number(row.remain_hours).toFixed(1) }}h</span>
            </template>
          </el-table-column>
          <el-table-column prop="owner_user" label="责任人" width="100" show-overflow-tooltip />
          <el-table-column prop="current_round" label="轮次" width="60" align="center" />
          <el-table-column prop="overdue_label" label="超期" width="90">
            <template #default="{ row }">
              <el-tag v-if="row.overdue_count >= 3" type="danger" size="small">三次超期</el-tag>
              <el-tag v-else-if="row.overdue_count === 2" type="warning" size="small">二次超期</el-tag>
              <el-tag v-else-if="row.overdue_count === 1" type="info" size="small">一次超期</el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="80">
            <template #default="{ row }">
              {{ row.status === 'open' ? '进行中' : row.status === 'done' ? '已完成' : row.status }}
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.status === 'open'"
                size="small"
                link
                type="primary"
                :disabled="row.current_round >= (meta?.max_rounds || 3)"
                @click="openReschedule(row)"
              >
                设清尾
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-dialog v-model="dlgVisible" title="设二次/三次清尾" width="420px" destroy-on-close>
      <el-form label-width="88px" size="small">
        <el-form-item label="订单">{{ dlgRow?.purchase_no }} / {{ dlgRow?.model_code }}</el-form-item>
        <el-form-item label="工序">{{ dlgRow?.edge_label }}</el-form-item>
        <el-form-item label="当前轮次">第 {{ dlgRow?.current_round }} 轮 → 第 {{ (dlgRow?.current_round || 1) + 1 }} 轮</el-form-item>
        <el-form-item label="新截止日" required>
          <el-date-picker
            v-model="dlgDue"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="选择日期"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="责任人">
          <el-input v-model="dlgOwner" placeholder="账号或姓名" clearable />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="dlgNote" type="textarea" :rows="2" placeholder="开会决议说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="dlgSaving" @click="submitReschedule">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  fetchPmcClearanceArchive,
  fetchPmcClearanceItem,
  fetchPmcClearanceItems,
  fetchPmcClearanceMeta,
  refreshPmcClearance,
  reschedulePmcClearance,
  type PmcClearanceItem,
} from '@/api/pmcClearance'

const { canOps } = usePagePerms('plan-pmc-clearance')

const route = useRoute()
const meta = ref<{
  default_days: number
  max_rounds: number
  warn_hours?: number
  sla_note?: string
} | null>(null)
const items = ref<PmcClearanceItem[]>([])
const loading = ref(false)
const refreshing = ref(false)
const keyword = ref('')
const statusFilter = ref('open')
const overdueFilter = ref(0)
const detailMap = ref<Record<number, PmcClearanceItem>>({})
const detailLoadingId = ref(0)

const dlgVisible = ref(false)
const dlgRow = ref<PmcClearanceItem | null>(null)
const dlgDue = ref('')
const dlgOwner = ref('')
const dlgNote = ref('')
const dlgSaving = ref(false)

function rowClass({ row }: { row: PmcClearanceItem }) {
  if (row.overdue_count >= 3 || row.alert_level === 'overdue') return 'row-l3'
  if (row.overdue_count >= 2) return 'row-l2'
  if (row.overdue_count >= 1 || row.alert_level === 'warn') return 'row-l1'
  return ''
}

async function reload() {
  loading.value = true
  try {
    const params = {
      status: statusFilter.value,
      overdue_min: overdueFilter.value > 0 ? overdueFilter.value : null,
      q: keyword.value.trim() || undefined,
      limit: 500,
    }
    const res =
      statusFilter.value === 'done'
        ? await fetchPmcClearanceArchive({ q: params.q, limit: params.limit })
        : await fetchPmcClearanceItems(params)
    items.value = res.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function onRefresh() {
  refreshing.value = true
  try {
    const res = await refreshPmcClearance({})
    ElMessage.success(
      `已扫描 ${res.orders} 单：新开 ${res.opened}，更新 ${res.updated}，闭环 ${res.closed}，超期标记 ${res.overdue_marked}`,
    )
    await reload()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '重算失败')
  } finally {
    refreshing.value = false
  }
}

async function onExpand(row: PmcClearanceItem, expanded: PmcClearanceItem[]) {
  const open = expanded.some((r) => r.id === row.id)
  if (!open || detailMap.value[row.id]?.barcodes) return
  detailLoadingId.value = row.id
  try {
    detailMap.value[row.id] = await fetchPmcClearanceItem(row.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载明细失败')
  } finally {
    detailLoadingId.value = 0
  }
}

function openReschedule(row: PmcClearanceItem) {
  dlgRow.value = row
  const d = new Date()
  d.setDate(d.getDate() + (meta.value?.default_days || 5))
  dlgDue.value = d.toISOString().slice(0, 10)
  dlgOwner.value = row.owner_user || ''
  dlgNote.value = ''
  dlgVisible.value = true
}

async function submitReschedule() {
  if (!dlgRow.value || !dlgDue.value) {
    ElMessage.warning('请选择截止日')
    return
  }
  dlgSaving.value = true
  try {
    const detail = await reschedulePmcClearance(dlgRow.value.id, {
      due_at: dlgDue.value,
      owner_user: dlgOwner.value,
      note: dlgNote.value,
    })
    detailMap.value[detail.id] = detail
    ElMessage.success(`已设第 ${detail.current_round} 轮清尾`)
    dlgVisible.value = false
    await reload()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '设定失败')
  } finally {
    dlgSaving.value = false
  }
}

async function copyBarcodes(id: number) {
  const list = detailMap.value[id]?.barcodes || []
  if (!list.length) return
  try {
    await navigator.clipboard.writeText(list.join('\n'))
    ElMessage.success(`已复制 ${list.length} 条`)
  } catch {
    ElMessage.error('复制失败')
  }
}

function exportBarcodes(row: PmcClearanceItem) {
  const list = detailMap.value[row.id]?.barcodes || []
  if (!list.length) return
  const blob = new Blob([['barcode', ...list].join('\n')], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `清尾板码_${row.purchase_no}_${row.from_station}.csv`
  a.click()
  URL.revokeObjectURL(a.href)
}

function exportList() {
  const header = [
    '订单',
    '料号',
    '工序',
    '订单数',
    '已交',
    '剩余',
    '下达',
    '到期日',
    '剩余小时',
    '责任人',
    '轮次',
    '超期',
    '状态',
  ]
  const lines = items.value.map((r) =>
    [
      r.purchase_no,
      r.model_code,
      r.edge_label,
      r.order_qty,
      r.passed_qty,
      r.remain_qty,
      r.released_at || '',
      r.due_at,
      r.remain_hours ?? '',
      r.owner_user,
      r.current_round,
      r.overdue_label || '',
      r.status,
    ].join(','),
  )
  const blob = new Blob([[header.join(','), ...lines].join('\n')], {
    type: 'text/csv;charset=utf-8',
  })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `订单清尾_${new Date().toISOString().slice(0, 10)}.csv`
  a.click()
  URL.revokeObjectURL(a.href)
}

onMounted(async () => {
  try {
    meta.value = await fetchPmcClearanceMeta()
  } catch {
    /* ignore */
  }
  const focusId = Number(route.query.id || 0)
  await reload()
  if (focusId > 0) {
    const hit = items.value.find((x) => x.id === focusId)
    if (hit) await onExpand(hit, [hit])
  }
})
</script>

<style scoped>
.cl-page {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: #f3f5f8;
  overflow: hidden;
}
.cl-card {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #fff;
  overflow: hidden;
}
.cl-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 16px;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid #e8ebf0;
}
.cl-title h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
}
.cl-sub {
  display: block;
  margin-top: 2px;
  color: #6b7280;
  font-size: 12px;
}
.cl-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.cl-body {
  flex: 1;
  min-height: 0;
  padding: 0 12px 12px;
}
.expand-wrap {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 16px;
  padding: 8px 12px 16px;
}
.expand-block {
  min-width: 0;
}
.expand-head {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 6px;
  font-weight: 600;
}
.muted {
  color: #9ca3af;
  font-size: 12px;
}
.danger {
  color: #dc2626;
}
.warn {
  color: #d97706;
}
:deep(.row-l1) > td {
  background: #f8fafc !important;
}
:deep(.row-l2) > td {
  background: #fff7ed !important;
}
:deep(.row-l3) > td {
  background: #fef2f2 !important;
}
@media (max-width: 960px) {
  .expand-wrap {
    grid-template-columns: 1fr;
  }
}
</style>
