import { apiFetch } from './http'

export type FlowOrderRow = {
  id: number
  so_no: string
  customer_name: string
  order_category_name?: string
  status: string
  status_name?: string
  delivery_date?: string
  next_step_label?: string
  pmc_hint?: string
}

export function flowModulePath(soId?: number | null) {
  return soId ? `/orders?so_id=${soId}&open=flow` : '/orders?open=flow'
}

export function fetchFlowOrders(params: { q?: string; status?: string; page?: number; page_size?: number } = {}) {
  const u = new URLSearchParams()
  if (params.q) u.set('q', params.q)
  if (params.status) u.set('status', params.status)
  u.set('page', String(params.page ?? 1))
  u.set('page_size', String(params.page_size ?? 50))
  return apiFetch<{ items: FlowOrderRow[]; total: number; page: number; page_size: number }>(`/flow/orders?${u}`)
}
