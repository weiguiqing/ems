/** 预生产计划 */
import { apiFetch } from './http'

export type PreProductionLine = {
  id: number
  so_line_id?: number | null
  material_code: string
  material_name: string
  qty: number
  unit: string
  due_date: string
  bom_model_id?: number | null
  remark: string
}

export type PreProductionPlan = {
  id: number
  plan_no: string
  so_id?: number | null
  so_no: string
  customer_name: string
  status: string
  status_label: string
  inbound_hub_status: string
  inbound_hub_label: string
  remark: string
  created_by: string
  created_at: string
  updated_at: string
  lines?: PreProductionLine[]
  line_count?: number
  total_qty?: number
}

export type PreProductionReadiness = {
  so_id: number
  so_no: string
  so_status: string
  customer_name: string
  ready: boolean
  inbound_hub_status: string
  inbound_hub_label: string
  hub_summary?: Record<string, number>
  message: string
}

export function fetchPreProductionReadiness(soNo: string) {
  return apiFetch<PreProductionReadiness>(`/pre-production/readiness?so_no=${encodeURIComponent(soNo)}`)
}

export function fetchPreProductionPlans(params: { q?: string; so_no?: string; status?: string } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.so_no) qs.set('so_no', params.so_no)
  if (params.status) qs.set('status', params.status)
  const s = qs.toString()
  return apiFetch<{ items: PreProductionPlan[] }>(`/pre-production/plans${s ? `?${s}` : ''}`)
}

export function createPreProductionFromSo(body: { so_id?: number; so_no?: string; remark?: string }) {
  return apiFetch<PreProductionPlan>('/pre-production/plans/from-so', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function setPreProductionStatus(id: number, status: string) {
  return apiFetch<PreProductionPlan>(`/pre-production/plans/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })
}
