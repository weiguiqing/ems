/** SOP 扫码 API（MVP-1） */
import { apiFetch } from './http'

export type ScanResolve = {
  barcode: string
  barcode_type: 'lot' | 'wo' | 'sn' | 'unknown'
  message?: string
  lot?: Record<string, unknown> | null
  wo?: Record<string, unknown> | null
  sn?: Record<string, unknown> | null
}

export type ScanTrace = {
  barcode: string
  barcode_type: string
  timeline: Array<{
    at: string
    biz_type: string
    title: string
    wo_no?: string
    station_code?: string
    operator?: string
  }>
  lot?: Record<string, unknown> | null
  wo?: Record<string, unknown> | null
  sn?: Record<string, unknown> | null
}

export function scanResolve(code: string) {
  const q = new URLSearchParams({ code })
  return apiFetch<ScanResolve>(`/scan/resolve?${q}`)
}

export function scanTrace(code: string) {
  const q = new URLSearchParams({ code })
  return apiFetch<ScanTrace>(`/scan/trace?${q}`)
}

export function scanCreateLot(body: {
  material_code: string
  qty: number
  arrival_id?: number
  supplier_id?: number
  po_id?: number
}) {
  return apiFetch<{ lot_id: number; lot_no: string; lot_barcode: string; qty_remain: number }>(
    '/scan/warehouse/lots/create',
    { method: 'POST', body: JSON.stringify(body) },
  )
}

export function scanInbound(body: { wh_code?: string; lines: Array<{ lot_barcode: string; qty: number }>; remark?: string }) {
  return apiFetch<{ ok: boolean; inbound_no?: string; message?: string }>('/scan/warehouse/inbound', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function scanPickByWo(params: {
  wo_barcode?: string
  wo_id?: number
  doc_id?: number
  mount_group?: string
}) {
  const q = new URLSearchParams()
  if (params.wo_barcode) q.set('wo_barcode', params.wo_barcode)
  if (params.wo_id) q.set('wo_id', String(params.wo_id))
  if (params.doc_id) q.set('doc_id', String(params.doc_id))
  if (params.mount_group) q.set('mount_group', params.mount_group)
  return apiFetch<{
    pick_id: number
    need_group?: boolean
    groups?: Array<{ doc_id: number; doc_no: string; mount_group: string; mount_group_label: string }>
    doc_no?: string
    source?: string
    mount_group?: string
    mount_group_label?: string
    allow_over_issue?: boolean
    line_wh_name?: string
    wo: Record<string, unknown>
    lines: Array<{
      line_id: number
      material_code: string
      material_name?: string
      spec?: string
      need_qty: number
      picked_qty: number
      expected_material_code: string
      ls_smt_qty?: number
      ls_dip_qty?: number
      ls_assy_qty?: number
    }>
  }>(`/scan/warehouse/picks/by-wo?${q}`)
}

export function scanPickLine(body: { pick_id: number; line_id: number; lot_barcode: string; qty: number }) {
  return apiFetch<{
    ok: boolean
    match_ok: boolean
    message?: string
    line_id?: number
    picked_qty?: number
    need_qty?: number
    over_qty?: number
    lot_remain?: number | null
    allow_over_issue?: boolean
  }>('/scan/warehouse/picks/scan-line', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function scanPickComplete(pickId: number) {
  return apiFetch<{ ok: boolean; message?: string; line_wh_name?: string; status?: string }>(
    `/scan/warehouse/picks/${pickId}/complete`,
    { method: 'POST' },
  )
}

export function scanPickUnpick(pickId: number, lineId = 0) {
  return apiFetch<{
    ok: boolean
    message?: string
    cleared_qty?: number
    restored_lot_qty?: number
    lines?: Array<{ line_id: number; material_code: string; need_qty: number; picked_qty: number }>
  }>(`/scan/warehouse/picks/${pickId}/unpick`, {
    method: 'POST',
    body: JSON.stringify({ line_id: lineId }),
  })
}

export function scanIssue(body: { wo_barcode: string; lot_barcode: string; qty: number }) {
  return apiFetch<{ ok: boolean; message?: string }>('/scan/warehouse/issue', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function scanReturn(body: { wo_barcode: string; lot_barcode: string; qty: number; reason?: string }) {
  return apiFetch<{ ok: boolean; message?: string }>('/scan/warehouse/return', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function scanStationStart(body: { wo_barcode: string; station_code: string; device_id?: string }) {
  return apiFetch<{ ok: boolean; message?: string }>('/scan/production/station/start', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function scanStationFinish(body: {
  wo_barcode: string
  station_code: string
  qty_good: number
  qty_defect?: number
  device_id?: string
}) {
  return apiFetch<{ ok: boolean; message?: string }>('/scan/production/station/finish', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function scanSnPass(body: {
  sn_barcode: string
  station_code: string
  result?: string
  qty_defect?: number
}) {
  return apiFetch<{ ok: boolean; message?: string; next_station?: string }>('/scan/production/sns/pass', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function scanSnBom(sn_barcode: string) {
  const q = new URLSearchParams({ sn_barcode })
  return apiFetch<{
    sn: string
    wo_no?: string
    product_model?: string
    route: string[]
    bom_lines: Array<{ material_code: string; qty: number }>
  }>(`/scan/production/sns/bom?${q}`)
}
