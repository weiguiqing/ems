/** 组织架构：部门 / 岗位 / 角色 */
import { apiFetch } from './http'

export type OrgDepartment = {
  id: number
  code: string
  name: string
  parent_id?: number | null
  manager: string
  sort_order: number
  is_active: boolean
  remark: string
}

export type OrgPosition = {
  id: number
  code: string
  name: string
  department_id?: number | null
  department_name?: string
  sort_order: number
  is_active: boolean
  remark: string
}

export type OrgRole = {
  id: number
  code: string
  name: string
  page_keys: string[]
  page_actions?: Record<string, string[]>
  is_system: boolean
  sort_order: number
  is_active: boolean
  remark: string
}

export function fetchDepartments(params: { q?: string; active_only?: boolean } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.active_only) qs.set('active_only', 'true')
  const s = qs.toString()
  return apiFetch<{ items: OrgDepartment[] }>(`/org/departments${s ? `?${s}` : ''}`)
}

export function createDepartment(body: {
  code: string
  name: string
  parent_id?: number | null
  manager?: string
  sort_order?: number
  remark?: string
}) {
  return apiFetch<OrgDepartment>('/org/departments', { method: 'POST', body: JSON.stringify(body) })
}

export function patchDepartment(
  id: number,
  body: Partial<{
    name: string
    parent_id: number | null
    clear_parent: boolean
    manager: string
    sort_order: number
    is_active: boolean
    remark: string
  }>,
) {
  return apiFetch<OrgDepartment>(`/org/departments/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}

export function deleteDepartment(id: number) {
  return apiFetch<{ ok: boolean }>(`/org/departments/${id}`, { method: 'DELETE' })
}

export function fetchPositions(params: { q?: string; department_id?: number; active_only?: boolean } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.department_id) qs.set('department_id', String(params.department_id))
  if (params.active_only) qs.set('active_only', 'true')
  const s = qs.toString()
  return apiFetch<{ items: OrgPosition[] }>(`/org/positions${s ? `?${s}` : ''}`)
}

export function createPosition(body: {
  code: string
  name: string
  department_id?: number | null
  sort_order?: number
  remark?: string
}) {
  return apiFetch<OrgPosition>('/org/positions', { method: 'POST', body: JSON.stringify(body) })
}

export function patchPosition(
  id: number,
  body: Partial<{
    name: string
    department_id: number | null
    clear_department: boolean
    sort_order: number
    is_active: boolean
    remark: string
  }>,
) {
  return apiFetch<OrgPosition>(`/org/positions/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}

export function deletePosition(id: number) {
  return apiFetch<{ ok: boolean }>(`/org/positions/${id}`, { method: 'DELETE' })
}

export function fetchRoles(params: { q?: string; active_only?: boolean } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.active_only) qs.set('active_only', 'true')
  const s = qs.toString()
  return apiFetch<{ items: OrgRole[] }>(`/org/roles${s ? `?${s}` : ''}`)
}

export function createRole(body: {
  code: string
  name: string
  page_keys?: string[]
  page_actions?: Record<string, string[]>
  sort_order?: number
  remark?: string
}) {
  return apiFetch<OrgRole>('/org/roles', { method: 'POST', body: JSON.stringify(body) })
}

export function patchRole(
  id: number,
  body: Partial<{
    name: string
    page_keys: string[]
    page_actions: Record<string, string[]>
    sort_order: number
    is_active: boolean
    remark: string
  }>,
) {
  return apiFetch<OrgRole>(`/org/roles/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}

export function deleteRole(id: number) {
  return apiFetch<{ ok: boolean }>(`/org/roles/${id}`, { method: 'DELETE' })
}

export type PageActionRegistry = {
  pages: Record<
    string,
    {
      buttons: { code: string; title: string; action: string }[]
      hints: string[]
    }
  >
}

export function fetchPageActionRegistry() {
  return apiFetch<PageActionRegistry>('/org/page-action-registry')
}

export type AccountPermUser = {
  id: number
  username: string
  display_name: string
  role: string
  department: string
  is_active: boolean
  mode: string
  pages: string[]
  actions: Record<string, string[]>
}

export function fetchAccountPerms() {
  return apiFetch<{
    catalog: { key: string; group: string; title: string }[]
    actions: { key: string; title: string }[]
    users: AccountPermUser[]
  }>('/org/account-perms')
}

export function patchAccountPerms(userId: number, actions: Record<string, string[]>) {
  return apiFetch<AccountPermUser>(`/org/account-perms/${userId}`, {
    method: 'PATCH',
    body: JSON.stringify({ actions }),
  })
}

export function resetAccountPerms(userId: number) {
  return apiFetch<AccountPermUser>(`/org/account-perms/${userId}/reset`, { method: 'POST' })
}
