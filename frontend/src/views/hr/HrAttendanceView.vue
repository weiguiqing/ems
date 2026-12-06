<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">考勤管理 · 请假登记</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            登记员工请假类型、日期与原因；可按姓名/工号筛选。打卡明细后续可对接考勤机。
          </p>
        </div>
        <div style="display: flex; gap: 8px">
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button v-if="canExport" :loading="exporting" :disabled="!total" @click="exportDetail">导出明细</el-button>
          <el-button v-if="canAdd" type="primary" @click="openCreate">登记请假</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" @submit.prevent="load">
          <el-form-item>
            <el-input
              v-model="filters.keyword"
              placeholder="工号 / 姓名 / 原因"
              clearable
              style="width: 200px"
              @clear="load"
            />
          </el-form-item>
          <el-form-item label="类型">
            <el-select v-model="filters.leave_type" clearable style="width: 120px" @change="load">
              <el-option v-for="t in leaveTypes" :key="t" :label="t" :value="t" />
            </el-select>
          </el-form-item>
          <el-form-item label="状态">
            <el-select v-model="filters.status" style="width: 110px" @change="load">
              <el-option label="全部" value="all" />
              <el-option label="有效" value="approved" />
              <el-option label="已取消" value="cancelled" />
            </el-select>
          </el-form-item>
          <el-form-item label="区间">
            <el-date-picker
              v-model="dateRange"
              type="daterange"
              value-format="YYYY-MM-DD"
              start-placeholder="开始"
              end-placeholder="结束"
              style="width: 240px"
              @change="load"
            />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="load">查询</el-button>
          </el-form-item>
        </el-form>

        <el-table
          v-loading="loading"
          :data="rows"
          border
          stripe
          size="small"
          height="100%"
        >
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
              <span v-if="col.key === 'days'">{{ Number(row.days).toFixed(1) }}</span>
              <el-tag
                v-else-if="col.key === 'status'"
                :type="row.status === 'approved' ? 'success' : 'info'"
                size="small"
              >
                {{ row.status === 'approved' ? '有效' : '已取消' }}
              </el-tag>
              <span v-else>{{ col.prop ? row[col.prop as keyof HrLeaveRecord] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="120" align="center" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.status === 'approved'"
                link
                type="warning"
                size="small"
                @click="onCancel(row)"
              >
                取消
              </el-button>
              <el-button v-if="canDelete" link type="danger" size="small" @click="onDelete(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="margin-top: 12px; display: flex; justify-content: flex-end">
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="onPageChange"
            @size-change="onPageSizeChange"
          />
        </div>
      </div>
    </div>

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

    <el-dialog v-model="formOpen" title="登记请假" width="520px" destroy-on-close>
      <el-form label-width="96px">
        <el-form-item label="员工" required>
          <el-select
            v-model="form.employee_id"
            filterable
            remote
            clearable
            :remote-method="searchEmployees"
            :loading="empLoading"
            placeholder="输入工号或姓名搜索"
            style="width: 100%"
          >
            <el-option
              v-for="e in employeeOptions"
              :key="e.id"
              :label="`${e.name}（${e.employee_no}）${e.department || ''}`"
              :value="e.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="请假类型" required>
          <el-select v-model="form.leave_type" style="width: 100%">
            <el-option v-for="t in leaveTypes" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="请假日期" required>
          <el-date-picker
            v-model="leaveDates"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始"
            end-placeholder="结束"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="请假原因" required>
          <el-input v-model="form.reason" type="textarea" :rows="3" placeholder="请说明请假原因" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="formOpen = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  cancelHrLeave,
  createHrLeave,
  deleteHrLeave,
  fetchHrEmployeePick,
  fetchHrLeaveMeta,
  fetchHrLeaves,
  type HrEmployeePick,
  type HrLeaveRecord,
} from '@/api/hr'
import { ApiError } from '@/api/http'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { downloadExcel } from '@/utils/exportExcel'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('hr-attendance')



type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'employee_no', label: '工号', prop: 'employee_no', width: 90 },
  { key: 'employee_name', label: '姓名', prop: 'employee_name', width: 90 },
  { key: 'leave_type', label: '类型', prop: 'leave_type', width: 90 },
  { key: 'start_date', label: '开始', prop: 'start_date', width: 110 },
  { key: 'end_date', label: '结束', prop: 'end_date', width: 110 },
  { key: 'days', label: '天数', width: 70, align: 'right' },
  { key: 'reason', label: '请假原因', prop: 'reason', width: 160, tooltip: true },
  { key: 'created_by', label: '登记人', prop: 'created_by', width: 100 },
  { key: 'status', label: '状态', width: 80, align: 'center' },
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
  tableKey: 'hr.attendance',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const loading = ref(false)
const exporting = ref(false)
const saving = ref(false)
const empLoading = ref(false)
const rows = ref<HrLeaveRecord[]>([])
const total = ref(0)
const { page, pageSize, applyPageSize, applyCurrentPage } = usePersistedPager({
  key: 'hr.attendance',
  defaultPageSize: 50,
})

function onPageChange(p: number) {
  if (!applyCurrentPage(p)) return
  void load()
}

function onPageSizeChange(size: number) {
  if (!applyPageSize(size)) return
  void load()
}
const leaveTypes = ref(['事假', '病假', '年假', '婚假', '产假', '丧假', '调休', '其他'])
const employeeOptions = ref<HrEmployeePick[]>([])
const dateRange = ref<[string, string] | null>(null)
const leaveDates = ref<[string, string] | null>(null)

const filters = reactive({
  keyword: '',
  leave_type: '',
  status: 'approved' as 'all' | 'approved' | 'cancelled',
})

const formOpen = ref(false)
const form = reactive({
  employee_id: null as number | null,
  leave_type: '事假',
  reason: '',
})

watch(leaveDates, (v) => {
  if (!v) return
})

async function loadMeta() {
  try {
    const meta = await fetchHrLeaveMeta()
    if (meta.leave_types?.length) leaveTypes.value = meta.leave_types
  } catch {
    /* ignore */
  }
}

async function searchEmployees(kw: string) {
  empLoading.value = true
  try {
    const data = await fetchHrEmployeePick({
      keyword: kw,
      page: 1,
      page_size: 30,
    })
    employeeOptions.value = data.items
  } catch {
    employeeOptions.value = []
  } finally {
    empLoading.value = false
  }
}

async function load() {
  loading.value = true
  try {
    const data = await fetchHrLeaves({
      keyword: filters.keyword,
      leave_type: filters.leave_type,
      status: filters.status,
      date_from: dateRange.value?.[0] || '',
      date_to: dateRange.value?.[1] || '',
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = data.items
    total.value = data.total
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function todayStamp() {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

async function fetchAllLeaves() {
  const pageSize = 200
  const items: HrLeaveRecord[] = []
  let pageNo = 1
  let totalCount = 0
  do {
    const data = await fetchHrLeaves({
      keyword: filters.keyword,
      leave_type: filters.leave_type,
      status: filters.status,
      date_from: dateRange.value?.[0] || '',
      date_to: dateRange.value?.[1] || '',
      page: pageNo,
      page_size: pageSize,
    })
    items.push(...(data.items || []))
    totalCount = data.total || items.length
    pageNo += 1
    if (!(data.items || []).length) break
  } while (items.length < totalCount && pageNo <= 50)
  return items
}

async function exportDetail() {
  exporting.value = true
  try {
    const items = await fetchAllLeaves()
    if (!items.length) {
      ElMessage.warning('没有明细可导出')
      return
    }
    downloadExcel(
      `请假明细_${todayStamp()}`,
      ['工号', '姓名', '类型', '开始', '结束', '天数', '请假原因', '登记人', '状态'],
      items.map((r) => [
        r.employee_no,
        r.employee_name,
        r.leave_type,
        r.start_date,
        r.end_date,
        Number(r.days),
        r.reason || '',
        r.created_by || '',
        r.status === 'approved' ? '有效' : '已取消',
      ]),
      '请假明细',
    )
    ElMessage.success(`已导出 ${items.length} 行`)
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '导出失败')
  } finally {
    exporting.value = false
  }
}

function openCreate() {
  form.employee_id = null
  form.leave_type = '事假'
  form.reason = ''
  leaveDates.value = null
  formOpen.value = true
  void searchEmployees('')
}

async function onSave() {
  if (!form.employee_id) {
    ElMessage.warning('请选择员工')
    return
  }
  if (!leaveDates.value?.[0]) {
    ElMessage.warning('请选择请假日期')
    return
  }
  if (!form.reason.trim()) {
    ElMessage.warning('请填写请假原因')
    return
  }
  saving.value = true
  try {
    await createHrLeave({
      employee_id: form.employee_id,
      leave_type: form.leave_type,
      start_date: leaveDates.value[0],
      end_date: leaveDates.value[1] || leaveDates.value[0],
      reason: form.reason.trim(),
    })
    ElMessage.success('已登记请假')
    formOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onCancel(row: HrLeaveRecord) {
  try {
    await ElMessageBox.confirm(`取消 ${row.employee_name} 的请假记录？`, '确认', { type: 'warning' })
    await cancelHrLeave(row.id)
    ElMessage.success('已取消')
    await load()
  } catch (e) {
    if (e instanceof ApiError) ElMessage.error(e.message)
  }
}

async function onDelete(row: HrLeaveRecord) {
  try {
    await ElMessageBox.confirm(`删除 ${row.employee_name} 的请假记录？不可恢复。`, '确认删除', {
      type: 'warning',
    })
    await deleteHrLeave(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    if (e instanceof ApiError) ElMessage.error(e.message)
  }
}

onMounted(async () => {
  await loadMeta()
  await load()
})
</script>
