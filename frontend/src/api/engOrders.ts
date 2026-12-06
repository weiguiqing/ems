import { apiFetch } from './http'
import type { ProcessOptions, SalesOrder, SalesOrderLine } from './sales'

export type EngBomOption = {
  id: number
  purchase_no?: string
  model_code?: string
  model_name?: string
  bom_kind?: string
}

export type EngLineAssets = {
  bom_model_id?: number | null
  bom_line_count?: number
  placement_asset_status?: string
  placement_line_count?: number
  placement_audit_message?: string
  placement_file_id?: number | null
  gerber_asset_status?: string
  gerber_file_count?: number
  gerber_audit_message?: string
  gerber_package_id?: number | null
  assets_ready?: boolean
}

export type EngBomLineViewer = {
  by: string
  /** YYYY-MM-DD HH:mm */
  at?: string
}

export type EngBomCheck = {
  bom_detail: boolean
  placement: boolean
  gerber: boolean
  /** 订单行 id → 核对人与时间 */
  line_viewers?: Record<string, EngBomLineViewer | string>
}

export type EngPendingOrder = SalesOrder & {
  process_options?: ProcessOptions
  eng_bom_checked?: boolean
  eng_bom_check?: EngBomCheck
  /** 后端开关：是否强制坐标/Gerber 已导入才能核对通过 */
  require_placement_gerber?: boolean
  /** 按销售行独立工序勾选；可含 *_scan_mode = single|bind */
  line_process_steps?: Record<string, Record<string, boolean | string>>
  lines?: Array<SalesOrderLine & { eng_assets?: EngLineAssets }>
}

export type EngBomDetail = {
  id: number
  purchase_no?: string
  model_code?: string
  model_name?: string
  line_count?: number
  lines?: Array<{
    id?: number
    seq?: string
    material_code?: string
    material_name?: string
    spec?: string
    qty?: number
    unit?: string
    remark?: string
  }>
  eng_assets?: EngLineAssets
}

export function fetchEngPendingOrders(
  params: { q?: string; scope?: 'pending' | 'retained'; page?: number; page_size?: number } = {},
) {
  const u = new URLSearchParams()
  if (params.q) u.set('q', params.q)
  u.set('scope', params.scope || 'pending')
  u.set('page', String(params.page ?? 1))
  u.set('page_size', String(params.page_size ?? 50))
  return apiFetch<{ items: SalesOrder[]; total: number; page: number; page_size: number; scope?: string }>(
    `/engineering/pending-sales-orders?${u}`,
  )
}

export function fetchEngPendingOrder(soId: number) {
  return apiFetch<EngPendingOrder>(`/engineering/pending-sales-orders/${soId}`)
}

export function searchEngBoms(params: { q?: string; bom_kind?: string; limit?: number } = {}) {
  const u = new URLSearchParams()
  if (params.q) u.set('q', params.q)
  if (params.bom_kind) u.set('bom_kind', params.bom_kind)
  u.set('limit', String(params.limit ?? 80))
  return apiFetch<{ items: EngBomOption[]; total: number }>(`/engineering/boms-search?${u}`)
}

export function fetchEngBomDetail(bomId: number) {
  return apiFetch<EngBomDetail>(`/engineering/boms/${bomId}`)
}

export function confirmEngSalesOrder(
  soId: number,
  body: {
    process_steps: Record<string, boolean>
    /** 按销售行独立工序，互不影响；可含 *_scan_mode */
    line_process_steps?: Record<string, Record<string, boolean | string>>
    line_boms: Array<{ line_id: number; bom_model_id: number }>
    material_source: string
    stencil_source?: string
    wave_fixture_source?: string
    test_fixture_source?: string
    bom_check: EngBomCheck
  },
) {
  return apiFetch<SalesOrder>(`/engineering/pending-sales-orders/${soId}/confirm`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

/** 按料号单独保存工序（已核/执行中可纠偏；只改提交的行） */
export function saveEngLineProcesses(
  soId: number,
  line_process_steps: Record<string, Record<string, boolean | string>>,
) {
  return apiFetch<
    SalesOrder & { line_process_steps?: Record<string, Record<string, boolean | string>> }
  >(`/engineering/pending-sales-orders/${soId}/line-processes`, {
    method: 'POST',
    body: JSON.stringify({ line_process_steps }),
  })
}
