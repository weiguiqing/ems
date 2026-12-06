import { apiFetch } from './http'

export type ShipPlanLine = {
  id: number
  plan_id: number
  sort_order: number
  line_key: string
  purchase_no: string
  customer_id: string
  customer_name: string
  model_code: string
  model_name: string
  unit: string
  category: string
  plan_qty: number
  shipped_qty: number
  remain_qty: number
  achieve_rate?: number
  achieve_rate_text?: string
  pending_snapshot: number
  remark: string
}

export type ShipPlan = {
  id: number
  plan_no: string
  status: string
  plan_date: string
  customer_id: string
  customer_name: string
  category: string
  remark: string
  created_by: string
  confirmed_by: string
  confirmed_at: string
  created_at: string
  updated_at: string
  line_count: number
  total_plan_qty: number
  total_shipped_qty: number
  total_remain_qty: number
  /** 达成率 % = 已发 / 计划 */
  achieve_rate?: number
  achieve_rate_text?: string
  lines: ShipPlanLine[]
}

export type ShipPlanReadyRow = {
  line_key: string
  so_id?: number
  so_no?: string
  customer_id: string
  customer_name: string
  purchase_no: string
  model_code: string
  model_name: string
  order_qty: number
  mo_qty?: number
  mo_count?: number
  mo_nos?: string[]
  pending_qty?: number
  reserved_qty: number
  available_qty: number
  category: string
  unit?: string
}

export function fetchShipPlans(params: { status?: string; customer_id?: string; q?: string } = {}) {
  const qs = new URLSearchParams()
  if (params.status) qs.set('status', params.status)
  if (params.customer_id) qs.set('customer_id', params.customer_id)
  if (params.q) qs.set('q', params.q)
  const s = qs.toString()
  return apiFetch<{ items: ShipPlan[] }>(`/ship-plans${s ? `?${s}` : ''}`)
}

export function fetchShipPlan(id: number) {
  return apiFetch<ShipPlan>(`/ship-plans/${id}`)
}

export function fetchShipPlanReady(params: { customer_id?: string; category?: string; q?: string } = {}) {
  const qs = new URLSearchParams()
  if (params.customer_id) qs.set('customer_id', params.customer_id)
  if (params.category) qs.set('category', params.category)
  if (params.q) qs.set('q', params.q)
  const s = qs.toString()
  return apiFetch<{ items: ShipPlanReadyRow[] }>(`/ship-plans/ready${s ? `?${s}` : ''}`)
}

export function createShipPlan(body: {
  plan_date: string
  lines: Array<{ line_key: string; plan_qty?: number; remark?: string }>
  customer_id?: string
  customer_name?: string
  category?: string
  remark?: string
}) {
  return apiFetch<ShipPlan>('/ship-plans', { method: 'POST', body: JSON.stringify(body) })
}

export function setShipPlanStatus(id: number, status: string) {
  return apiFetch<ShipPlan>(`/ship-plans/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })
}

export function deleteShipPlan(id: number) {
  return apiFetch<{ ok: boolean }>(`/ship-plans/${id}`, { method: 'DELETE' })
}

export type ShipBoardRow = ShipPlanReadyRow & {
  day_qty?: Record<string, number>
  day_meta?: Record<
    string,
    { plan_id?: number; line_id?: number; status?: string; shipped_qty?: number }
  >
  day_qty_sum?: number
  planned_in_range?: number
}

export type ShipBoard = {
  from_date: string
  days: number
  day_columns: string[]
  rows: ShipBoardRow[]
}

export function fetchShipBoard(params: {
  from_date?: string
  days?: number
  category?: string
  q?: string
  limit?: number
} = {}) {
  const qs = new URLSearchParams()
  if (params.from_date) qs.set('from_date', params.from_date)
  if (params.days != null) qs.set('days', String(params.days))
  if (params.category) qs.set('category', params.category)
  if (params.q) qs.set('q', params.q)
  if (params.limit != null) qs.set('limit', String(params.limit))
  const s = qs.toString()
  return apiFetch<ShipBoard>(`/ship-plans/board${s ? `?${s}` : ''}`)
}

export function setShipDayQty(body: {
  line_key: string
  plan_date: string
  qty: number
  remark?: string
}) {
  return apiFetch<{
    ok: boolean
    plan_id?: number
    plan_no?: string
    plan_date: string
    qty: number
    line_key: string
    day_qty: number
  }>('/ship-plans/day-qty', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function confirmShipDay(plan_date: string) {
  return apiFetch<{
    ok: boolean
    plan_date: string
    confirmed_count: number
    plan_nos: string[]
  }>('/ship-plans/confirm-day', {
    method: 'POST',
    body: JSON.stringify({ plan_date }),
  })
}
