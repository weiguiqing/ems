/** 生产派工 */
import { apiFetch } from './http'

export type DispatchLine = {
  id: number
  plan_line_id?: number | null
  material_code: string
  material_name: string
  qty: number
  unit: string
  due_date: string
  bom_model_id?: number | null
  work_line: string
  work_team: string
  mo_id?: number | null
  mo_no: string
  remark: string
}

export type ProductionDispatch = {
  id: number
  dispatch_no: string
  plan_id?: number | null
  plan_no: string
  so_id?: number | null
  so_no: string
  status: string
  status_label: string
  work_line: string
  work_team: string
  remark: string
  created_by: string
  created_at: string
  updated_at: string
  lines?: DispatchLine[]
  line_count?: number
  total_qty?: number
  mo_count?: number
}

export function fetchDispatches(params: { q?: string; so_no?: string; plan_no?: string; status?: string } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.so_no) qs.set('so_no', params.so_no)
  if (params.plan_no) qs.set('plan_no', params.plan_no)
  if (params.status) qs.set('status', params.status)
  const s = qs.toString()
  return apiFetch<{ items: ProductionDispatch[] }>(`/production/dispatches${s ? `?${s}` : ''}`)
}

export function createDispatchFromPlan(body: {
  plan_id?: number
  plan_no?: string
  work_line?: string
  work_team?: string
  remark?: string
}) {
  return apiFetch<ProductionDispatch>('/production/dispatches/from-plan', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function confirmDispatch(id: number) {
  return apiFetch<ProductionDispatch>(`/production/dispatches/${id}/confirm`, { method: 'POST' })
}

export function reverseDispatch(id: number) {
  return apiFetch<ProductionDispatch>(`/production/dispatches/${id}/reverse`, { method: 'POST' })
}
