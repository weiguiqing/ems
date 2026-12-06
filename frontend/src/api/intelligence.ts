/** 业务对象智能：待办 / 订单报警 / 加工单催办 */
import { apiFetch } from './http'

export type SmartAlert = {
  code: string
  title: string
  level: 'critical' | 'warning' | 'info' | string
  hint?: string
  action_path?: string
  action_label?: string
}

export type SmartTodo = {
  object_type: 'sales_order' | 'production_order' | string
  object_id: number
  object_no: string
  title: string
  level: string
  hint?: string
  code: string
  path: string
  extra?: string
}

export type ObjectIntel = {
  object_type: string
  object_id: number
  object_no: string
  status: string
  summary?: {
    qty?: number
    issued_sets?: number
    fg_qty?: number
    issue_doc_count?: number
    ai_stuck_code?: string
    ai_kit_ratio?: number
    ai_kit_missing_count?: number
    [key: string]: number | string | undefined
  }
  alert_count: number
  top_alert?: SmartAlert | null
  alerts: SmartAlert[]
}

export function fetchSmartTodos(
  limit = 20,
  opts: { light?: boolean; timeoutMs?: number } = {},
) {
  const light = opts.light !== false
  const qs = new URLSearchParams({
    limit: String(limit),
    light: light ? 'true' : 'false',
  })
  return apiFetch<{ items: SmartTodo[]; total: number; counts: Record<string, number> }>(
    `/intelligence/todos?${qs}`,
    { timeoutMs: opts.timeoutMs ?? 45000 },
  )
}

export function fetchSoIntel(soId: number) {
  return apiFetch<ObjectIntel>(`/intelligence/sales-orders/${soId}`)
}

export function fetchSoIntelBatch(ids: number[]) {
  return apiFetch<{ items: Record<string, ObjectIntel> }>('/intelligence/sales-orders/batch', {
    method: 'POST',
    body: JSON.stringify({ ids }),
  })
}

export function fetchMoIntel(moId: number) {
  return apiFetch<ObjectIntel>(`/intelligence/production-orders/${moId}`)
}

export function fetchMoIntelBatch(ids: number[]) {
  return apiFetch<{ items: Record<string, ObjectIntel> }>('/intelligence/production-orders/batch', {
    method: 'POST',
    body: JSON.stringify({ ids }),
  })
}

export type ShortageLine = {
  material_code: string
  material_name?: string
  required_qty: number
  issued_qty: number
  stock_qty: number
  gap_qty: number
}

export function fetchMoShortage(moId: number) {
  return apiFetch<{
    mo_id: number
    mo_no: string
    ai_kit_ratio?: number
    ai_kit_missing_count?: number
    items: ShortageLine[]
  }>(`/intelligence/production-orders/${moId}/shortage`)
}

export type KpiWeekly = {
  generated_at: string
  stamp?: string
  metrics: Record<string, unknown>
  markdown?: string
  persisted_files?: string[]
  targets_ref?: Record<string, string>
  ok?: boolean
}

export function fetchKpiWeekly(persist = false) {
  return apiFetch<KpiWeekly>(`/intelligence/kpi-weekly?persist=${persist ? 'true' : 'false'}`)
}
