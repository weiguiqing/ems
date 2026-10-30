/** 采购计划 */
import { apiFetch } from './http'

export type PurchasePlanLine = {
  id: number
  material_code: string
  material_name: string
  qty: number
  unit: string
  due_date: string
  supply_source: string
  promise_date: string
  source_type: string
  source_no: string
  source_so_id?: number | null
  remark: string
}

export type PurchasePlan = {
  id: number
  plan_no: string
  kind: string
  status: string
  status_label?: string
  remark: string
  created_by: string
  lines?: PurchasePlanLine[]
  line_count?: number
  total_qty?: number
  so_nos?: string[]
}

export function fetchPurchasePlans() {
  return apiFetch<{ items: PurchasePlan[] }>('/planning/purchase-plans')
}

export function setPurchasePlanStatus(id: number, status: string) {
  return apiFetch<PurchasePlan>(`/planning/purchase-plans/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })
}

export function deletePurchasePlan(id: number) {
  return apiFetch<{ action: string; plan_no: string; message: string }>(
    `/planning/purchase-plans/${id}`,
    { method: 'DELETE' },
  )
}

export function updatePurchasePlanLines(
  id: number,
  lines: Array<{
    id: number
    supply_source?: string
    promise_date?: string
    due_date?: string
    remark?: string
  }>,
) {
  return apiFetch<PurchasePlan>(`/planning/purchase-plans/${id}/lines`, {
    method: 'PUT',
    body: JSON.stringify({ lines }),
  })
}
