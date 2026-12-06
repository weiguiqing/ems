import { apiFetch } from './http'

export type McShortageLine = {
  material_code: string
  material_name: string
  need_qty: number
  available_qty: number
  shortage_qty: number
  stock_location_label?: string
  process?: string
  fg_code?: string
}

export type McShortageEvent = {
  at: string
  by: string
  action: string
  note: string
}

export type McShortageNotice = {
  id: number
  status: string
  status_label: string
  so_id?: number | null
  so_line_id?: number | null
  so_no: string
  external_po_no: string
  customer_code: string
  customer_name: string
  material_code: string
  material_name: string
  order_qty: number
  due_date: string
  overdue?: boolean
  warehouse_ready?: boolean
  mo_id?: number | null
  mo_no: string
  plan_id?: number | null
  plan_no: string
  task_id?: number | null
  shortage_count: number
  shortage_summary: string
  shortage_lines?: McShortageLine[]
  events?: McShortageEvent[]
  kit_status: string
  kit_status_label: string
  lock_no: string
  released_by: string
  released_at: string
  follow_by: string
  follow_at: string
  follow_note: string
  closed_by: string
  closed_at: string
  close_reason: string
  created_at: string
  updated_at: string
}

export type McWorkbenchKpi = {
  open_count: number
  following_count: number
  closed_count: number
  active_count: number
  overdue_count: number
  warehouse_ready_count?: number
}

export function fetchMcWorkbenchMeta() {
  return apiFetch<{ close_reasons: string[] }>('/mc-workbench/meta')
}

export function fetchMcWorkbenchKpi() {
  return apiFetch<McWorkbenchKpi>('/mc-workbench/kpi')
}

export function fetchMcShortageNotices(params: {
  status?: string
  q?: string
  overdue_only?: boolean
  warehouse_ready_only?: boolean
  limit?: number
} = {}) {
  const qs = new URLSearchParams()
  if (params.status) qs.set('status', params.status)
  if (params.q) qs.set('q', params.q)
  if (params.overdue_only) qs.set('overdue_only', 'true')
  if (params.warehouse_ready_only) qs.set('warehouse_ready_only', 'true')
  if (params.limit) qs.set('limit', String(params.limit))
  const s = qs.toString()
  return apiFetch<{ items: McShortageNotice[]; total: number }>(`/mc-workbench/notices${s ? `?${s}` : ''}`)
}

export function fetchMcShortageNoticeDetail(id: number) {
  return apiFetch<McShortageNotice>(`/mc-workbench/notices/${id}`)
}

export function patchMcShortageNotice(
  id: number,
  body: { status: string; note?: string; close_reason?: string },
) {
  return apiFetch<McShortageNotice>(`/mc-workbench/notices/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  })
}
