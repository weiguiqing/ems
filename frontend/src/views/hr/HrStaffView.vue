<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">在职人员</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            查看每位员工的职位、部门、班组、线体；列表可直接选择或输入。忘记密码可重置为 888888。
            <template v-if="meta">
              · 在职 {{ meta.active_count }} / 共 {{ meta.total_count }}
              <template v-if="meta.dorm_count != null"> · 住宿 {{ meta.dorm_count }}</template>
            </template>
          </p>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
          <el-button :loading="exporting" :disabled="!total" @click="exportDetail">导出明细</el-button>
          <el-button v-if="can('hr-staff', 'add')" type="primary" @click="openCreate">新增入职</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" @submit.prevent="load">
          <el-form-item>
            <el-input
              v-model="filters.keyword"
              placeholder="工号 / 姓名 / 账号"
              clearable
              style="width: 220px"
              @clear="load"
            />
          </el-form-item>
          <el-form-item label="部门">
            <el-select v-model="filters.department" clearable style="width: 160px" @change="load">
              <el-option v-for="d in departments" :key="d" :label="d" :value="d" />
            </el-select>
          </el-form-item>
          <el-form-item label="班组">
            <el-select v-model="filters.work_team" clearable style="width: 140px" @change="load">
              <el-option v-for="t in workTeams" :key="t" :label="t" :value="t" />
            </el-select>
          </el-form-item>
          <el-form-item label="线体">
            <el-select v-model="filters.work_line" clearable style="width: 160px" @change="load">
              <el-option v-for="l in workLines" :key="l" :label="l" :value="l" />
            </el-select>
          </el-form-item>
          <el-form-item label="系统角色">
            <el-select v-model="filters.account_role" clearable style="width: 140px" @change="load">
              <el-option v-for="r in accountRoles" :key="r.code" :label="r.name" :value="r.code" />
            </el-select>
          </el-form-item>
          <el-form-item label="状态">
            <el-select v-model="filters.active" style="width: 110px" @change="load">
              <el-option label="全部" value="all" />
              <el-option label="在职" value="active" />
              <el-option label="离职" value="inactive" />
            </el-select>
          </el-form-item>
          <el-form-item label="宿舍">
            <el-select v-model="filters.dorm" style="width: 110px" @change="load">
              <el-option label="全部" value="all" />
              <el-option label="住宿" value="yes" />
              <el-option label="不住宿" value="no" />
            </el-select>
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
          max-height="calc(100vh - 300px)"
        >
          <el-table-column prop="employee_no" label="工号" width="100" fixed />
          <el-table-column prop="name" label="姓名" width="90" fixed />
          <el-table-column label="系统账号" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.account_username || '—' }}</template>
          </el-table-column>
          <el-table-column label="系统角色" width="168">
            <template #default="{ row }">
              <el-select
                :model-value="row.account_role || ''"
                :disabled="!!row.account_locked || roleSavingKey === roleKey(row)"
                size="small"
                clearable
                placeholder="开通账号"
                style="width: 148px"
                @change="(v: string) => onRoleChange(row, v)"
              >
                <el-option v-for="r in accountRoles" :key="r.code" :label="r.name" :value="r.code" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="职位" width="150">
            <template #default="{ row }">
              <el-select
                v-if="!row.account_only && row.id"
                :model-value="row.position || ''"
                filterable
                allow-create
                default-first-option
                clearable
                size="small"
                placeholder="选择或输入"
                style="width: 132px"
                @change="(v: string) => onOrgFieldChange(row, 'position', v)"
              >
                <el-option v-for="p in positions" :key="p" :label="p" :value="p" />
              </el-select>
              <span v-else>{{ row.position || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="部门" width="150">
            <template #default="{ row }">
              <el-select
                v-if="!row.account_only && row.id"
                :model-value="row.department || ''"
                filterable
                allow-create
                default-first-option
                clearable
                size="small"
                placeholder="选择或输入"
                style="width: 132px"
                @change="(v: string) => onOrgFieldChange(row, 'department', v)"
              >
                <el-option v-for="d in departments" :key="d" :label="d" :value="d" />
              </el-select>
              <span v-else>{{ row.department || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="班组" width="140">
            <template #default="{ row }">
              <el-select
                v-if="!row.account_only && row.id"
                :model-value="row.work_team || ''"
                filterable
                allow-create
                default-first-option
                clearable
                size="small"
                placeholder="选择或输入"
                style="width: 122px"
                @change="(v: string) => onOrgFieldChange(row, 'work_team', v)"
              >
                <el-option v-for="t in workTeams" :key="t" :label="t" :value="t" />
              </el-select>
              <span v-else>{{ row.work_team || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="线体" min-width="160">
            <template #default="{ row }">
              <el-select
                v-if="!row.account_only && row.id"
                :model-value="row.work_line || ''"
                filterable
                allow-create
                default-first-option
                clearable
                size="small"
                placeholder="选择或输入"
                style="width: 148px"
                @change="(v: string) => onOrgFieldChange(row, 'work_line', v)"
              >
                <el-option v-for="l in workLines" :key="l" :label="l" :value="l" />
              </el-select>
              <span v-else>{{ row.work_line || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="gender" label="性别" width="56" align="center" />
          <el-table-column prop="phone" label="电话" width="118" />
          <el-table-column prop="hire_date" label="入职" width="104" />
          <el-table-column label="评审" width="64" align="center">
            <template #default="{ row }">{{ row.hire_grade || '—' }}</template>
          </el-table-column>
          <el-table-column label="宿舍" width="100" show-overflow-tooltip>
            <template #default="{ row }">
              <template v-if="row.lives_in_dorm">{{ row.dorm_room || '住宿' }}</template>
              <template v-else>—</template>
            </template>
          </el-table-column>
          <el-table-column prop="leave_date" label="离职日" width="104" />
          <el-table-column prop="leave_reason" label="离职原因" min-width="120" show-overflow-tooltip />
          <el-table-column label="状态" width="70" align="center" fixed="right">
            <template #default="{ row }">
              <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
                {{ row.is_active ? '在职' : '离职' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="220" fixed="right" align="center">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openEdit(row)">
                {{ can('hr-staff', 'edit') ? '编辑' : '查看' }}
              </el-button>
              <el-button
                v-if="can('hr-staff', 'edit') && row.account_id && !row.account_locked"
                link
                type="warning"
                size="small"
                @click="onResetPassword(row)"
              >
                重置密码
              </el-button>
              <el-button
                v-if="can('hr-staff', 'edit') && row.is_active && !row.account_only"
                link
                type="warning"
                size="small"
                @click="openResign(row)"
              >
                离职
              </el-button>
              <el-button
                v-else-if="can('hr-staff', 'edit') && !row.account_only"
                link
                type="success"
                size="small"
                @click="onRehire(row)"
              >
                复职
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="margin-top: 12px; display: flex; justify-content: flex-end">
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="pageSize"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="load"
            @size-change="load"
          />
        </div>
      </div>
    </div>

    <el-drawer
      v-model="formOpen"
      :title="form.account_only ? '系统账号角色' : editingId ? '编辑员工' : '新增入职'"
      size="520px"
      destroy-on-close
    >
      <el-form label-width="96px" @submit.prevent>
        <el-form-item v-if="!form.account_only" label="系统账号">
          <el-input
            v-model="form.account_username"
            :disabled="!!form.account_id"
            :placeholder="form.employee_no ? `默认 ${form.employee_no}` : '默认用工号'"
          />
        </el-form-item>
        <el-form-item v-if="form.account_id && form.account_only" label="系统账号">
          <el-input :model-value="form.account_username" disabled />
        </el-form-item>
        <el-form-item v-if="!form.account_locked" label="系统角色">
          <el-select
            v-model="form.account_role"
            clearable
            placeholder="选择即开通账号"
            style="width: 100%"
          >
            <el-option v-for="r in accountRoles" :key="r.code" :label="r.name" :value="r.code" />
          </el-select>
          <div style="margin-top: 4px; color: var(--erp-text-muted); font-size: 12px">
            未开通时选角色即用工号开户，初始密码 888888，首次登录须改密。
          </div>
        </el-form-item>
        <el-form-item v-else-if="form.account_id" label="系统角色">
          <el-select v-model="form.account_role" disabled style="width: 100%">
            <el-option v-for="r in accountRoles" :key="r.code" :label="r.name" :value="r.code" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="!form.account_only" label="工号" required>
          <el-input v-model="form.employee_no" :disabled="!!editingId" placeholder="如 JL001" />
        </el-form-item>
        <el-form-item v-if="form.account_only" label="姓名">
          <el-input v-model="form.name" disabled />
        </el-form-item>
        <template v-if="!form.account_only">
        <el-form-item label="一寸照">
          <div class="hr-id-photo" title="点击导入一寸照" @click="onPickPhoto">
            <img v-if="photoPreview" :src="photoPreview" alt="一寸照" />
            <div v-else class="hr-id-photo-empty">
              <span>一寸照</span>
              <span>点击导入</span>
            </div>
          </div>
          <input
            ref="photoInput"
            type="file"
            accept="image/jpeg,image/png,image/webp,image/bmp"
            hidden
            @change="onPhotoChosen"
          />
        </el-form-item>
        <el-form-item label="姓名" required>
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item label="性别">
          <el-select v-model="form.gender" clearable style="width: 100%">
            <el-option label="男" value="男" />
            <el-option label="女" value="女" />
          </el-select>
        </el-form-item>
        <el-form-item label="部门">
          <el-select
            v-model="form.department"
            filterable
            allow-create
            default-first-option
            clearable
            style="width: 100%"
            placeholder="下拉选择，或直接输入后回车"
          >
            <el-option v-for="d in departments" :key="d" :label="d" :value="d" />
          </el-select>
        </el-form-item>
        <el-form-item label="职位">
          <el-select
            v-model="form.position"
            filterable
            allow-create
            default-first-option
            clearable
            style="width: 100%"
            placeholder="下拉选择，或直接输入后回车"
          >
            <el-option v-for="p in positions" :key="p" :label="p" :value="p" />
          </el-select>
        </el-form-item>
        <el-form-item label="班组">
          <el-select
            v-model="form.work_team"
            filterable
            allow-create
            default-first-option
            clearable
            style="width: 100%"
            placeholder="下拉选择，或直接输入后回车"
          >
            <el-option v-for="t in workTeams" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="线体">
          <el-select
            v-model="form.work_line"
            filterable
            allow-create
            default-first-option
            clearable
            style="width: 100%"
            placeholder="下拉选择，或直接输入后回车"
          >
            <el-option v-for="l in workLines" :key="l" :label="l" :value="l" />
          </el-select>
        </el-form-item>
        <el-form-item label="电话">
          <el-input v-model="form.phone" />
        </el-form-item>
        <el-form-item label="身份证">
          <el-input v-model="form.id_card" />
        </el-form-item>
        <el-form-item label="入职日期">
          <el-date-picker
            v-model="form.hire_date"
            type="date"
            value-format="YYYY-MM-DD"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="入职评审">
          <el-select v-model="form.hire_grade" clearable style="width: 100%" placeholder="A / B / C / D">
            <el-option v-for="g in hireGrades" :key="g" :label="g" :value="g" />
          </el-select>
        </el-form-item>
        <el-form-item label="学历">
          <el-input v-model="form.education" />
        </el-form-item>
        <el-form-item label="住址">
          <el-input v-model="form.address" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="住宿舍">
          <el-switch v-model="form.lives_in_dorm" />
        </el-form-item>
        <el-form-item v-if="form.lives_in_dorm" label="宿舍号">
          <el-input v-model="form.dorm_room" placeholder="如 3栋-201" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" />
        </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="formOpen = false">取消</el-button>
        <el-button
          v-if="form.account_id && !form.account_locked"
          :loading="saving"
          @click="onResetPassword({ id: editingId || 0, account_id: form.account_id, account_locked: form.account_locked })"
        >
          重置密码
        </el-button>
        <el-button v-if="can('hr-staff', 'edit')" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-drawer>

    <el-dialog v-model="resignOpen" title="办理离职" width="460px" destroy-on-close>
      <p style="margin: 0 0 12px; color: var(--erp-text-muted)">
        {{ resignRow?.name }}（{{ resignRow?.employee_no }}）
      </p>
      <el-form label-width="88px">
        <el-form-item label="离职日期" required>
          <el-date-picker
            v-model="resignForm.leave_date"
            type="date"
            value-format="YYYY-MM-DD"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="离职原因" required>
          <el-select
            v-model="resignForm.leave_reason"
            filterable
            allow-create
            default-first-option
            style="width: 100%"
            placeholder="选择或输入原因"
          >
            <el-option v-for="r in leaveReasonPresets" :key="r" :label="r" :value="r" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="resignOpen = false">取消</el-button>
        <el-button type="warning" :loading="saving" @click="onResign">确认离职</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createHrEmployee,
  fetchHrEmployees,
  fetchHrMeta,
  rehireHrEmployee,
  resignHrEmployee,
  resetHrAccountPassword,
  updateHrAccountRole,
  updateHrEmployee,
  uploadHrEmployeePhoto,
  fetchHrEmployeePhotoUrl,
  type HrEmployee,
  type HrMeta,
} from '@/api/hr'
import { ApiError } from '@/api/http'
import { usePerms } from '@/composables/usePerms'
import { downloadExcel } from '@/utils/exportExcel'

const { can } = usePerms()

const loading = ref(false)
const exporting = ref(false)
const saving = ref(false)
const roleSavingKey = ref('')
const accountRoles = ref<{ code: string; name: string }[]>([])
const rows = ref<HrEmployee[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(100)
const meta = ref<HrMeta | null>(null)
const departments = ref<string[]>([])
const positions = ref<string[]>([])
const workTeams = ref<string[]>([])
const workLines = ref<string[]>([])
const hireGrades = ref(['A', 'B', 'C', 'D'])
const leaveReasonPresets = ref([
  '个人发展',
  '家庭原因',
  '薪资待遇',
  '工作环境',
  '合同到期',
  '试用不合格',
  '违纪辞退',
  '其他',
])

const filters = reactive({
  keyword: '',
  department: '',
  work_team: '',
  work_line: '',
  account_role: '',
  active: 'active' as 'all' | 'active' | 'inactive',
  dorm: 'all' as 'all' | 'yes' | 'no',
})

const formOpen = ref(false)
const editingId = ref<number | null>(null)
const form = reactive({
  employee_no: '',
  name: '',
  gender: '' as string,
  department: '' as string,
  position: '',
  work_team: '' as string,
  work_line: '' as string,
  phone: '',
  id_card: '',
  hire_date: '' as string,
  hire_grade: '' as string,
  education: '',
  address: '',
  lives_in_dorm: false,
  dorm_room: '',
  remark: '',
  account_id: 0 as number,
  account_username: '',
  account_role: '',
  account_locked: false,
  account_only: false,
})

const resignOpen = ref(false)
const resignRow = ref<HrEmployee | null>(null)
const resignForm = reactive({
  leave_date: '',
  leave_reason: '',
})
const photoInput = ref<HTMLInputElement | null>(null)
const photoPreview = ref('')
const pendingPhoto = ref<File | null>(null)

function revokePhotoPreview() {
  if (photoPreview.value.startsWith('blob:')) URL.revokeObjectURL(photoPreview.value)
  photoPreview.value = ''
}

function today() {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function resetForm() {
  form.employee_no = ''
  form.name = ''
  form.gender = ''
  form.department = ''
  form.position = ''
  form.work_team = ''
  form.work_line = ''
  form.phone = ''
  form.id_card = ''
  form.hire_date = today()
  form.hire_grade = ''
  form.education = ''
  form.address = ''
  form.lives_in_dorm = false
  form.dorm_room = ''
  form.remark = ''
  form.account_id = 0
  form.account_username = ''
  form.account_role = ''
  form.account_locked = false
  form.account_only = false
  pendingPhoto.value = null
  revokePhotoPreview()
}

async function loadMeta() {
  try {
    meta.value = await fetchHrMeta()
    departments.value = meta.value.departments || []
    positions.value = meta.value.positions || []
    workTeams.value = meta.value.work_teams || []
    workLines.value = meta.value.work_lines || []
    accountRoles.value = meta.value.account_roles || []
    if (meta.value.hire_grades?.length) hireGrades.value = meta.value.hire_grades
    if (meta.value.leave_reason_presets?.length) {
      leaveReasonPresets.value = meta.value.leave_reason_presets
    }
  } catch {
    meta.value = null
  }
}

async function load() {
  loading.value = true
  try {
    const data = await fetchHrEmployees({
      keyword: filters.keyword,
      department: filters.department,
      work_team: filters.work_team,
      work_line: filters.work_line,
      account_role: filters.account_role,
      active: filters.active,
      dorm: filters.dorm,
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

function roleName(code?: string | null) {
  const c = (code || '').trim()
  if (!c) return ''
  return accountRoles.value.find((r) => r.code === c)?.name || c
}

async function fetchAllEmployees() {
  const pageSize = 200
  const items: HrEmployee[] = []
  let pageNo = 1
  let totalCount = 0
  do {
    const data = await fetchHrEmployees({
      keyword: filters.keyword,
      department: filters.department,
      work_team: filters.work_team,
      work_line: filters.work_line,
      account_role: filters.account_role,
      active: filters.active,
      dorm: filters.dorm,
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
    const items = await fetchAllEmployees()
    if (!items.length) {
      ElMessage.warning('没有明细可导出')
      return
    }
    downloadExcel(
      `在职人员明细_${today()}`,
      ['工号', '姓名', '系统账号', '系统角色', '职位', '部门', '班组', '线体', '性别', '电话', '入职', '评审', '宿舍', '离职日', '离职原因', '状态'],
      items.map((r) => [
        r.employee_no,
        r.name,
        r.account_username || '',
        r.account_role_name || roleName(r.account_role),
        r.position || '',
        r.department || '',
        r.work_team || '',
        r.work_line || '',
        r.gender || '',
        r.phone || '',
        r.hire_date || '',
        r.hire_grade || '',
        r.lives_in_dorm ? r.dorm_room || '住宿' : '',
        r.leave_date || '',
        r.leave_reason || '',
        r.is_active ? '在职' : '离职',
      ]),
      '人员明细',
    )
    ElMessage.success(`已导出 ${items.length} 行`)
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '导出失败')
  } finally {
    exporting.value = false
  }
}

function openCreate() {
  editingId.value = null
  resetForm()
  formOpen.value = true
}

async function loadPhoto(id: number, hasPhoto?: boolean) {
  if (!id || hasPhoto === false) {
    revokePhotoPreview()
    return
  }
  const url = await fetchHrEmployeePhotoUrl(id)
  revokePhotoPreview()
  photoPreview.value = url || ''
}

function onPickPhoto() {
  photoInput.value?.click()
}

async function onPhotoChosen(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!file.type.startsWith('image/')) {
    ElMessage.warning('请选择图片文件')
    return
  }
  if (editingId.value) {
    try {
      await uploadHrEmployeePhoto(editingId.value, file)
      await loadPhoto(editingId.value)
      ElMessage.success('一寸照已导入')
    } catch (e) {
      ElMessage.error(e instanceof ApiError ? e.message : '导入失败')
    }
    return
  }
  pendingPhoto.value = file
  revokePhotoPreview()
  photoPreview.value = URL.createObjectURL(file)
}

function openEdit(row: HrEmployee) {
  editingId.value = row.account_only ? null : row.id
  pendingPhoto.value = null
  revokePhotoPreview()
  form.employee_no = row.employee_no
  form.name = row.name
  form.gender = row.gender || ''
  form.department = row.department || ''
  form.position = row.position || ''
  form.work_team = row.work_team || ''
  form.work_line = row.work_line || ''
  form.phone = row.phone || ''
  form.id_card = row.id_card || ''
  form.hire_date = row.hire_date || ''
  form.hire_grade = row.hire_grade || ''
  form.education = row.education || ''
  form.address = row.address || ''
  form.lives_in_dorm = !!row.lives_in_dorm
  form.dorm_room = row.dorm_room || ''
  form.remark = row.remark || ''
  form.account_id = row.account_id || 0
  form.account_username = row.account_username || ''
  form.account_role = row.account_role || ''
  form.account_locked = !!row.account_locked
  form.account_only = !!row.account_only
  formOpen.value = true
  if (!row.account_only && row.id) void loadPhoto(row.id, row.has_photo)
}

async function onOrgFieldChange(row: HrEmployee, field: 'position' | 'department' | 'work_team' | 'work_line', value: string) {
  if (!row.id || row.account_only) return
  const next = (value || '').trim()
  if (next === (row[field] || '').trim()) return
  try {
    const updated = await updateHrEmployee(row.id, { [field]: next || null })
    const idx = rows.value.findIndex((r) => r.id === row.id)
    if (idx >= 0) rows.value[idx] = { ...rows.value[idx], ...updated }
    if (next && field === 'position' && !positions.value.includes(next)) positions.value.push(next)
    if (next && field === 'department' && !departments.value.includes(next)) departments.value.push(next)
    if (next && field === 'work_team' && !workTeams.value.includes(next)) workTeams.value.push(next)
    if (next && field === 'work_line' && !workLines.value.includes(next)) workLines.value.push(next)
    ElMessage.success('已保存')
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '保存失败')
  }
}

async function onResetPassword(row: Pick<HrEmployee, 'id' | 'account_id' | 'account_locked'>) {
  if (row.account_locked) return
  if (!row.account_id && !row.id) return
  try {
    await ElMessageBox.confirm('重置后密码为 888888，对方下次登录必须改密。', '重置登录密码', {
      type: 'warning',
      confirmButtonText: '重置',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  saving.value = true
  try {
    const updated = await resetHrAccountPassword({
      ...(row.id ? { employee_id: row.id } : {}),
      ...(row.account_id ? { user_id: row.account_id } : {}),
    })
    const pwd = updated.account_initial_password || '888888'
    ElMessage.success(`已重置，账号 ${updated.account_username || ''} 密码 ${pwd}，首次登录须改密`)
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '重置失败')
  } finally {
    saving.value = false
  }
}

function roleKey(row: HrEmployee) {
  if (row.account_id) return `u-${row.account_id}`
  if (row.id) return `e-${row.id}`
  return row.employee_no || ''
}

function accountSavedMessage(updated: HrEmployee, fallback: string) {
  if (updated.account_created && updated.account_username) {
    const pwd = updated.account_initial_password || '888888'
    return `已开通账号 ${updated.account_username}，初始密码 ${pwd}，首次登录须改密`
  }
  return fallback
}

async function onRoleChange(row: HrEmployee, role: string) {
  if (row.account_locked) return
  if (!role) return
  if (role === (row.account_role || '')) return
  if (!row.account_id && !row.id) return
  roleSavingKey.value = roleKey(row)
  try {
    const updated = await updateHrAccountRole({
      ...(row.account_id ? { user_id: row.account_id } : {}),
      ...(row.id ? { employee_id: row.id } : {}),
      role,
    })
    const idx = rows.value.findIndex(
      (r) => (row.id && r.id === row.id) || (row.account_id && r.account_id === row.account_id),
    )
    if (idx >= 0) {
      rows.value[idx] = {
        ...rows.value[idx],
        ...updated,
        id: rows.value[idx].id || updated.id,
        account_only: rows.value[idx].account_only,
      }
    }
    ElMessage.success(accountSavedMessage(updated, '系统角色已更新'))
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '改角色失败')
  } finally {
    roleSavingKey.value = ''
  }
}

async function onSave() {
  if (form.account_only) {
    if (!form.account_id) return
    saving.value = true
    try {
      await updateHrAccountRole({ user_id: form.account_id, role: form.account_role })
      ElMessage.success('系统角色已更新')
      formOpen.value = false
      await load()
    } catch (e) {
      ElMessage.error(e instanceof ApiError ? e.message : '保存失败')
    } finally {
      saving.value = false
    }
    return
  }
  if (!form.employee_no.trim() || !form.name.trim()) {
    ElMessage.warning('请填写工号和姓名')
    return
  }
  saving.value = true
  try {
    const payload = {
      employee_no: form.employee_no.trim(),
      name: form.name.trim(),
      gender: form.gender || null,
      department: form.department || null,
      position: form.position || null,
      work_team: form.work_team || null,
      work_line: form.work_line || null,
      phone: form.phone || null,
      id_card: form.id_card || null,
      hire_date: form.hire_date || null,
      hire_grade: form.hire_grade || null,
      education: form.education || null,
      address: form.address || null,
      lives_in_dorm: form.lives_in_dorm,
      dorm_room: form.lives_in_dorm ? form.dorm_room || null : null,
      remark: form.remark || null,
    }
    if (editingId.value) {
      await updateHrEmployee(editingId.value, payload)
      if (form.account_role && !form.account_locked) {
        const acc = await updateHrAccountRole({
          employee_id: editingId.value,
          ...(form.account_id ? { user_id: form.account_id } : {}),
          username: form.account_username.trim() || undefined,
          role: form.account_role,
        })
        ElMessage.success(accountSavedMessage(acc, '已保存'))
      } else {
        ElMessage.success('已保存')
      }
    } else {
      const created = await createHrEmployee(payload)
      if (pendingPhoto.value) {
        await uploadHrEmployeePhoto(created.id, pendingPhoto.value)
        pendingPhoto.value = null
      }
      if (form.account_role) {
        const acc = await updateHrAccountRole({
          employee_id: created.id,
          username: form.account_username.trim() || created.employee_no,
          role: form.account_role,
        })
        ElMessage.success(accountSavedMessage(acc, '已办理入职'))
      } else {
        ElMessage.success('已办理入职')
      }
    }
    formOpen.value = false
    await loadMeta()
    await load()
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

function openResign(row: HrEmployee) {
  resignRow.value = row
  resignForm.leave_date = today()
  resignForm.leave_reason = ''
  resignOpen.value = true
}

async function onResign() {
  if (!resignRow.value) return
  if (!resignForm.leave_reason.trim()) {
    ElMessage.warning('请填写离职原因')
    return
  }
  saving.value = true
  try {
    await resignHrEmployee(resignRow.value.id, {
      leave_date: resignForm.leave_date || today(),
      leave_reason: resignForm.leave_reason.trim(),
    })
    ElMessage.success('已办理离职')
    resignOpen.value = false
    await loadMeta()
    await load()
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '离职失败')
  } finally {
    saving.value = false
  }
}

async function onRehire(row: HrEmployee) {
  try {
    await ElMessageBox.confirm(`确认将「${row.name}」复职为在职？`, '复职确认', {
      type: 'warning',
      confirmButtonText: '复职',
    })
  } catch {
    return
  }
  try {
    await rehireHrEmployee(row.id, { hire_date: today(), clear_leave: true })
    ElMessage.success('已复职')
    await loadMeta()
    await load()
  } catch (e) {
    ElMessage.error(e instanceof ApiError ? e.message : '复职失败')
  }
}

onMounted(async () => {
  await loadMeta()
  await load()
})

onBeforeUnmount(() => {
  revokePhotoPreview()
})
</script>

<style scoped>
.hr-id-photo {
  width: 105px;
  height: 147px;
  border: 1px solid var(--erp-border, #dcdfe6);
  background: #f5f7fa;
  cursor: pointer;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 2px;
}
.hr-id-photo:hover {
  border-color: var(--el-color-primary);
}
.hr-id-photo img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.hr-id-photo-empty {
  display: flex;
  flex-direction: column;
  gap: 4px;
  align-items: center;
  color: var(--erp-text-muted);
  font-size: 12px;
  line-height: 1.3;
  text-align: center;
  padding: 8px;
  user-select: none;
}
</style>
