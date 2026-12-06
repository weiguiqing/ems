/** 排产计划 */
import { apiFetch } from './http'
import type { SalesOrder, SalesOrderLine } from '@/api/sales'

export type ProductionPlanLine = {
  id: number
  material_code: string
  material_name: string
  qty: number
  unit: string
  due_date: string
  bom_model_id?: number | null
  source_type: string
  source_no: string
  source_so_id?: number | null
  remark: string
  /** 本行已下推数量（未作废加工单） */
  pushed_qty?: number
  /** 本行剩余可下达数量 */
  remain_qty?: number
  /** 关联销售订单（与销售列表同结构） */
  so?: SalesOrder | null
  so_line?: SalesOrderLine | null
}

export type ProductionPlan = {
  id: number
  plan_no: string
  kind: string
  mrp_run_id?: number | null
  status: string
  status_label: string
  remark: string
  created_by: string
  created_at: string
  updated_at: string
  lines?: ProductionPlanLine[]
  line_count?: number
  total_qty?: number
  so_nos?: string[]
  /** 已下推且未作废的加工单数 */
  mo_count?: number
  /** 计划合计已下推数量 */
  pushed_qty?: number
  /** 计划合计剩余可下达数量 */
  remain_qty?: number
}

export function fetchProductionPlans(params: { so_no?: string } = {}) {
  const qs = new URLSearchParams()
  if (params.so_no) qs.set('so_no', params.so_no)
  const s = qs.toString()
  return apiFetch<{ items: ProductionPlan[] }>(`/planning/production-plans${s ? `?${s}` : ''}`)
}

export function fetchProductionPlan(id: number) {
  return apiFetch<ProductionPlan>(`/planning/production-plans/${id}`)
}

export function createProductionFromPre(body: { pre_plan_id?: number; pre_plan_no?: string; remark?: string }) {
  return apiFetch<ProductionPlan>('/planning/production-plans/from-pre', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export type ProductionFromSoLine = {
  so_line_id?: number
  material_code: string
  material_name?: string
  unit?: string
  due_date?: string
  bom_model_id?: number | null
  order_qty: number
  planned_qty: number
  remain_qty: number
  qty: number
}

export type ProductionFromSoPreview = {
  so_id: number
  so_no: string
  customer_name?: string
  status?: string
  remain_total: number
  items: ProductionFromSoLine[]
  hint?: string
  /** 入库/齐套软闸提示（不阻断生成） */
  warnings?: string[]
  soft_gate?: boolean
}

export function previewProductionFromSo(params: { so_id?: number; so_no?: string }) {
  const qs = new URLSearchParams()
  if (params.so_id) qs.set('so_id', String(params.so_id))
  if (params.so_no) qs.set('so_no', params.so_no)
  const s = qs.toString()
  return apiFetch<ProductionFromSoPreview>(`/planning/production-plans/from-so/preview${s ? `?${s}` : ''}`)
}

export function createProductionFromSo(body: {
  so_id?: number
  so_no?: string
  remark?: string
  lines?: Array<{ material_code: string; qty: number }>
}) {
  return apiFetch<ProductionPlan>('/planning/production-plans/from-so', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function setProductionPlanStatus(id: number, status: string) {
  return apiFetch<ProductionPlan>(`/planning/production-plans/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })
}
