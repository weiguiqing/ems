import { apiFetch } from '@/api/http'

export interface HrEmployee {
  id: number
  employee_no: string
  name: string
  gender?: string | null
  id_card?: string | null
  id_card_masked?: string | null
  age?: number | null
  age_band?: string | null
  phone?: string | null
  address?: string | null
  hire_date?: string | null
  tenure_years?: number | null
  tenure_band?: string | null
  department?: string | null
  position?: string | null
  work_team?: string | null
  work_line?: string | null
  education?: string | null
  remark?: string | null
  hire_grade?: string | null
  leave_date?: string | null
  leave_reason?: string | null
  lives_in_dorm: boolean
  dorm_room?: string | null
  source?: string
  status_locked?: boolean
  is_active: boolean
  synced_at?: string | null
  account_id?: number | null
  account_username?: string | null
  account_role?: string | null
  account_role_name?: string | null
  account_locked?: boolean
  /** 产线/包装扫码专户：普通人事不可改，管理员可改 */
  account_scan_locked?: boolean
  account_only?: boolean
  account_created?: boolean
  account_initial_password?: string | null
  has_photo?: boolean
}

export interface HrEmployeesPage {
  total: number
  items: HrEmployee[]
}

export interface HrMeta {
  roster_path: string
  accessible: boolean
  active_count: number
  total_count: number
  dorm_count?: number
  last_synced_at?: string | null
  departments: string[]
  positions?: string[]
  work_teams?: string[]
  work_lines?: string[]
  hire_grades?: string[]
  leave_types?: string[]
  leave_reason_presets?: string[]
  account_roles?: { code: string; name: string }[]
}

export interface HrSyncResult {
  path: string
  parsed: number
  created: number
  updated: number
  inactivated: number
  active_count: number
  dorm_count?: number
  dorm_matched?: number
  dorm_total?: number
  dorm_cleared?: number
  dorm_unmatched?: string[]
  synced_at: string
}

export interface HrEmployeePayload {
  employee_no?: string
  name?: string
  gender?: string | null
  id_card?: string | null
  phone?: string | null
  address?: string | null
  hire_date?: string | null
  department?: string | null
  position?: string | null
  work_team?: string | null
  work_line?: string | null
  education?: string | null
  remark?: string | null
  hire_grade?: string | null
  lives_in_dorm?: boolean
  dorm_room?: string | null
}

export interface HrLeaveRecord {
  id: number
  employee_id: number
  employee_no: string
  employee_name: string
  leave_type: string
  start_date: string
  end_date: string
  days: number
  reason?: string | null
  status: string
  created_by?: string | null
  created_at?: string | null
}

export interface HrLeavesPage {
  total: number
  items: HrLeaveRecord[]
}

export function fetchHrMeta() {
  return apiFetch<HrMeta>('/hr/employees/meta')
}

export interface HrEmployeePick {
  id: number
  employee_no: string
  name: string
  department?: string | null
}

export interface HrEmployeePickPage {
  total: number
  items: HrEmployeePick[]
}

export interface HrLeaveMeta {
  leave_types: string[]
  leave_reason_presets?: string[]
}

export function fetchHrLeaveMeta() {
  return apiFetch<HrLeaveMeta>('/hr/leaves/meta')
}

export function fetchHrEmployeePick(params: { keyword?: string; page?: number; page_size?: number }) {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v != null && v !== '') q.set(k, String(v))
  })
  return apiFetch<HrEmployeePickPage>(`/hr/employees/pick?${q}`)
}

export function fetchHrEmployees(params: {
  keyword?: string
  department?: string
  work_team?: string
  work_line?: string
  account_role?: string
  active?: 'all' | 'active' | 'inactive'
  dorm?: 'all' | 'yes' | 'no'
  page?: number
  page_size?: number
}) {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v != null && v !== '') q.set(k, String(v))
  })
  return apiFetch<HrEmployeesPage>(`/hr/employees?${q}`)
}

export function syncHrEmployees() {
  return apiFetch<HrSyncResult>('/hr/employees/sync', { method: 'POST' })
}

export function updateHrAccountRole(body: {
  user_id?: number
  employee_id?: number
  username?: string
  role: string
}) {
  return apiFetch<HrEmployee>('/hr/account-role', { method: 'POST', body: JSON.stringify(body) })
}

export function resetHrAccountPassword(body: { user_id?: number; employee_id?: number }) {
  return apiFetch<HrEmployee>('/hr/account-reset-password', { method: 'POST', body: JSON.stringify(body) })
}

export function createHrEmployee(body: HrEmployeePayload & { employee_no: string; name: string }) {
  return apiFetch<HrEmployee>('/hr/employees', { method: 'POST', body: JSON.stringify(body) })
}

export function updateHrEmployee(id: number, body: HrEmployeePayload) {
  return apiFetch<HrEmployee>(`/hr/employees/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}

export function uploadHrEmployeePhoto(id: number, file: File) {
  const fd = new FormData()
  fd.append('file', file)
  return apiFetch<HrEmployee>(`/hr/employees/${id}/photo`, { method: 'POST', body: fd, timeoutMs: 60000 })
}

export async function fetchHrEmployeePhotoUrl(id: number): Promise<string | null> {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(`/api/hr/employees/${id}/photo?t=${Date.now()}`, {
    headers: token ? { 'X-Auth-Token': token } : {},
    cache: 'no-store',
  })
  if (res.status === 404) return null
  if (!res.ok) return null
  const blob = await res.blob()
  if (!blob.size || !blob.type.startsWith('image/')) return null
  return URL.createObjectURL(blob)
}

export function resignHrEmployee(id: number, body: { leave_date?: string; leave_reason: string }) {
  return apiFetch<HrEmployee>(`/hr/employees/${id}/resign`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function rehireHrEmployee(
  id: number,
  body: { hire_date?: string; hire_grade?: string; clear_leave?: boolean } = {},
) {
  return apiFetch<HrEmployee>(`/hr/employees/${id}/rehire`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function fetchHrLeaves(params: {
  keyword?: string
  leave_type?: string
  status?: 'all' | 'approved' | 'cancelled'
  date_from?: string
  date_to?: string
  page?: number
  page_size?: number
}) {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v != null && v !== '') q.set(k, String(v))
  })
  return apiFetch<HrLeavesPage>(`/hr/leaves?${q}`)
}

export function createHrLeave(body: {
  employee_id: number
  leave_type: string
  start_date: string
  end_date?: string
  days?: number
  reason: string
}) {
  return apiFetch<HrLeaveRecord>('/hr/leaves', { method: 'POST', body: JSON.stringify(body) })
}

export function cancelHrLeave(id: number) {
  return apiFetch<HrLeaveRecord>(`/hr/leaves/${id}/cancel`, { method: 'POST' })
}

export function deleteHrLeave(id: number) {
  return apiFetch<{ ok: boolean }>(`/hr/leaves/${id}`, { method: 'DELETE' })
}
