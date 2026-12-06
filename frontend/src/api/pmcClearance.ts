import { apiFetch } from './http'

export type PmcClearanceItem = {
  id: number
  so_id?: number | null
  purchase_no: string
  model_code: string
  from_station: string
  from_station_label: string
  to_station: string
  to_station_label: string
  edge_label: string
  order_qty: number
  universe_qty: number
  passed_qty: number
  remain_qty: number
  status: string
  overdue_count: number
  overdue_label: string
  current_round: number
  due_at: string
  remain_hours?: number | null
  alert_level?: string
  released_at?: string
  owner_user: string
  owner_dept: string
  escalation_level: string
  first_seen_at: string
  completed_at: string
  refreshed_at: string
  remark: string
  barcodes?: string[]
  rounds?: Array<{
    id: number
    round_no: number
    due_at: string
    owner_user: string
    set_by: string
    set_at: string
    note: string
    result: string
  }>
}

export function fetchPmcClearanceMeta() {
  return apiFetch<{
    default_days: number
    max_rounds: number
    warn_hours?: number
    sla_note?: string
    overdue_labels: Record<string, string>
  }>('/pmc-clearance/meta')
}

export function fetchPmcClearanceItems(params: {
  status?: string
  overdue_min?: number | null
  station?: string
  owner?: string
  q?: string
  limit?: number
  offset?: number
} = {}) {
  const qs = new URLSearchParams()
  if (params.status) qs.set('status', params.status)
  if (params.overdue_min != null && params.overdue_min > 0) qs.set('overdue_min', String(params.overdue_min))
  if (params.station) qs.set('station', params.station)
  if (params.owner) qs.set('owner', params.owner)
  if (params.q) qs.set('q', params.q)
  if (params.limit) qs.set('limit', String(params.limit))
  if (params.offset) qs.set('offset', String(params.offset))
  const s = qs.toString()
  return apiFetch<{ total: number; items: PmcClearanceItem[] }>(`/pmc-clearance/items${s ? `?${s}` : ''}`)
}

export function fetchPmcClearanceItem(id: number) {
  return apiFetch<PmcClearanceItem>(`/pmc-clearance/items/${id}`)
}

export function reschedulePmcClearance(
  id: number,
  body: { due_at: string; owner_user?: string; note?: string },
) {
  return apiFetch<PmcClearanceItem>(`/pmc-clearance/items/${id}/reschedule`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function refreshPmcClearance(body: { purchase_no?: string; so_id?: number | null } = {}) {
  return apiFetch<{
    orders: number
    opened: number
    updated: number
    closed: number
    overdue_marked: number
  }>('/pmc-clearance/refresh', {
    method: 'POST',
    body: JSON.stringify(body),
    timeoutMs: 180000,
  })
}

export function fetchPmcClearanceArchive(params: { q?: string; limit?: number; offset?: number } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.limit) qs.set('limit', String(params.limit))
  if (params.offset) qs.set('offset', String(params.offset))
  const s = qs.toString()
  return apiFetch<{ total: number; items: PmcClearanceItem[] }>(`/pmc-clearance/archive${s ? `?${s}` : ''}`)
}
