import { apiFetch } from './http'

export type McKittingStockLocation = {
  code: string
  label: string
  qty: number
}

export type McKittingComponent = {
  material_code: string
  material_name: string
  spec?: string
  qty_per: number
  required_qty: number
  issued_qty?: number
  available_qty: number
  shortage_qty: number
  unit?: string
  process?: string
  stock_owners?: string[]
  /** 本次可用量来自哪些仓（主仓 / SMT·DIP·组装线边） */
  stock_locations?: McKittingStockLocation[]
  stock_location_label?: string
}

export type McKittingItem = {
  so_id: number
  so_no: string
  so_status: string
  customer_name: string
  customer_code?: string
  external_po_no?: string
  line_id: number
  material_code: string
  material_name: string
  qty: number
  unit?: string
  due_date?: string
  bom_model_id?: number | null
  kitting_status: string
  kitting_status_label: string
  component_count: number
  shortage_count: number
  purchase_shortage_qty: number
  outsource_shortage_qty: number
  stock_owners?: string[]
  owner_positive_rows?: number
  owner_stock_hint?: string
  components: McKittingComponent[]
  computed?: boolean
  material_lock_status?: string
  material_lock_status_label?: string
  material_lock_no?: string
  material_lock_id?: number | null
}

export type McKittingOwnerHint = {
  customer_code: string
  owners: string[]
  positive_rows: number
  by_owner?: Record<string, number>
  hint: string
}

export type McKittingResult = {
  mode?: 'preview' | 'run'
  run_at: string
  order_count?: number
  line_count?: number
  ready_count?: number
  shortage_count: number
  items: McKittingItem[]
  owner_hints?: McKittingOwnerHint[]
  status_labels?: Record<string, string>
  truncated?: boolean
  order_cap?: number
  filtered?: boolean
  cached?: boolean
  stock_version?: string
  hint?: string
  /** 已锁帐：齐套为锁帐前快照，非实时重算 */
  frozen?: boolean
  lock_no?: string
  mc_kit_status?: string
  mc_kit_status_label?: string
}

export function fetchMcKittingPreview(params: { q?: string; so_id?: number } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.so_id) qs.set('so_id', String(params.so_id))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiFetch<McKittingResult>(`/planning/mc-kitting/preview${suffix}`, {
    timeoutMs: 15000,
  })
}

export function runMcKitting(
  body: { so_ids?: number[]; so_line_ids?: number[]; q?: string } = {},
) {
  return apiFetch<McKittingResult>('/planning/mc-kitting/run', {
    method: 'POST',
    body: JSON.stringify(body),
    timeoutMs: 120000,
  })
}

export function lockMcKittingSo(
  soId: number,
  kitSnapshot?: McKittingResult | null,
  linePriority?: number[],
) {
  return apiFetch<{
    lock_id: number
    lock_no: string
    so_id: number
    so_no: string
    status: string
    status_label: string
    partial?: boolean
    short_count?: number
    line_count: number
    total_qty: number
    mc_kit_status?: string
    mc_kit_status_label?: string
    shortage_count?: number
    line_priority?: number[]
    so_line_ids?: number[]
    kit_result?: McKittingResult | null
    production_plan?: {
      plan_id: number
      plan_no: string
      line_count: number
      so_id: number
      so_no: string
      so_line_ids?: number[]
      material_codes?: string[]
    } | null
  }>('/planning/mc-kitting/lock', {
    method: 'POST',
    body: JSON.stringify({
      so_id: soId,
      ...(kitSnapshot ? { kit_snapshot: kitSnapshot } : {}),
      ...(linePriority?.length
        ? { line_priority: linePriority, so_line_ids: linePriority }
        : {}),
    }),
    timeoutMs: 120000,
  })
}

export function fetchLockedMcKitting(soId: number, soLineIds?: number[]) {
  const qs =
    soLineIds && soLineIds.length
      ? `?so_line_ids=${soLineIds.map((x) => Number(x) || 0).filter((x) => x > 0).join(',')}`
      : ''
  return apiFetch<McKittingResult | null>(`/planning/mc-kitting/locked/${soId}${qs}`, {
    timeoutMs: 30000,
  })
}

export function unlockMcKittingSo(soId: number, soLineIds?: number[]) {
  const lineIds = (soLineIds || []).map((x) => Number(x) || 0).filter((x) => x > 0)
  return apiFetch<{
    lock_id: number
    lock_no: string
    so_id: number
    so_no: string
    status: string
    status_label: string
    restored_lines: number
    so_line_ids?: number[]
  }>('/planning/mc-kitting/unlock', {
    method: 'POST',
    body: JSON.stringify({
      so_id: soId,
      ...(lineIds.length ? { so_line_ids: lineIds } : {}),
    }),
    timeoutMs: 120000,
  })
}

export type ScheduleRow = {
  id: number
  line_type: string
  sort_order: number
  line_name?: string | null
  line_key?: string | null
  internal_code?: string | null
  customer_id?: string | null
  purchase_no?: string | null
  model_code?: string | null
  model_name?: string | null
  process?: string | null
  order_qty: number
  due_date?: string | null
  material_status: string
  daily_plan?: string | null
  schedule_status: string
  remark?: string | null
  updated_by?: string | null
  updated_at?: string
  tooling_status_label?: string
}

export type ScheduleMeta = {
  material_statuses: Record<string, string>
  schedule_statuses: Record<string, string>
  tooling_statuses: Record<string, string>
}

export function fetchScheduleMeta() {
  return apiFetch<ScheduleMeta>('/scheduling/meta')
}

export function fetchSchedules(line_type: 'smt' | 'dip' = 'smt') {
  return apiFetch<ScheduleRow[]>(`/scheduling?line_type=${line_type}`)
}

export function createSchedule(body: Partial<ScheduleRow> & { line_type: string }) {
  return apiFetch<ScheduleRow>('/scheduling', { method: 'POST', body: JSON.stringify(body) })
}

export function updateSchedule(id: number, body: Partial<ScheduleRow> & { line_type: string }) {
  return apiFetch<ScheduleRow>(`/scheduling/${id}`, { method: 'PUT', body: JSON.stringify(body) })
}

export function deleteSchedule(id: number) {
  return apiFetch<{ message: string }>(`/scheduling/${id}`, { method: 'DELETE' })
}

export function refreshScheduleKitting(line_type: 'smt' | 'dip') {
  return apiFetch<{ message: string }>(`/scheduling/refresh-kitting?line_type=${line_type}`, {
    method: 'POST',
  })
}
