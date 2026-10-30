import { apiFetch } from '@/api/http'

export type ProcessStation =
  | 'plugin'
  | 'post_solder'
  | 'coating'
  | 'prep'
  | 'burn'
  | 'assy'
  | 'assy_fct'
  | 'smt'
  | 'pre_oven'
  | 'ict'
  | 'ate'
  | 'W01'
  | 'W07'
  | 'W10'
  | 'W13'
  | 'W14'
  | 'W15'
  | 'W16'
  | 'W17'
  | 'W21'
  | 'W24'
  | 'W26'
  | (string & {})

export interface ProcessScanResult {
  status: 'ok' | 'blocked' | 'already_scanned'
  message: string
  station?: string
  station_label?: string
  barcode?: string
  purchase_no?: string | null
  model_code?: string | null
  scanned_at?: string | null
  operator?: string | null
  id?: number
  mo_no?: string
  next_station?: string
  next_path?: string
  fail_station?: string
  fail_station_label?: string
  ready_for_fg?: boolean
  repair_id?: number
  repair_path?: string
  repair_status?: string
  aoi_result?: string
  ict_result?: string
  pre_oven_aoi_result?: string
  pre_oven_confirm_required?: boolean
  pre_oven_fail_reason?: string
  pre_oven_fail_items?: PreOvenFailItem[]
}

export interface PreOvenFailItem {
  ref: string
  part_type?: string
  part_type_zh?: string
  defect?: string
  defect_zh?: string
  label: string
}

export interface SmtScanResult {
  status: 'ok' | 'blocked' | 'already_scanned' | 'already_aoi'
  message: string
  barcode?: string
  purchase_no?: string | null
  model_code?: string | null
  scanned_at?: string | null
  operator?: string | null
  id?: number
  aoi_result?: string
  is_new?: boolean
}

export interface ProcessScanList {
  purchase_no: string
  station: string
  total: number
  items: Array<{
    id: number
    barcode: string
    station: string
    station_label: string
    model_code?: string | null
    operator?: string | null
    scanned_at?: string | null
  }>
}

export async function submitProcessScan(payload: {
  station: ProcessStation
  barcode: string
  purchase_no?: string
  model_code?: string
  operator?: string
  material_lot?: string
  material_code?: string
  /** 插件绑定模式：多物料序列号 */
  material_lots?: string[]
  /** 与 material_lots 一一对应的手输校验关键字 */
  material_lot_rules?: string[]
  result?: 'pass' | 'fail' | string
}) {
  return apiFetch<ProcessScanResult>('/process-scan/scan', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export type BindRecord = {
  id: number
  barcode: string
  station: string
  station_label: string
  material_lot: string
  material_code: string
  purchase_no: string
  mo_no: string
  model_code: string
  operator: string
  scanned_at: string
}

export async function fetchBindRecords(
  opts: {
    barcode?: string
    station?: string
    purchase_no?: string
    material_lot?: string
    material_code?: string
    keyword?: string
    date_from?: string
    date_to?: string
    limit?: number
  } = {},
) {
  const p = new URLSearchParams()
  if (opts.barcode) p.set('barcode', opts.barcode)
  if (opts.station) p.set('station', opts.station)
  if (opts.purchase_no) p.set('purchase_no', opts.purchase_no)
  if (opts.material_lot) p.set('material_lot', opts.material_lot)
  if (opts.material_code) p.set('material_code', opts.material_code)
  if (opts.keyword) p.set('keyword', opts.keyword)
  if (opts.date_from) p.set('date_from', opts.date_from)
  if (opts.date_to) p.set('date_to', opts.date_to)
  if (opts.limit) p.set('limit', String(opts.limit))
  const qs = p.toString() ? `?${p.toString()}` : ''
  return apiFetch<{ items: BindRecord[] }>(`/process-scan/binds${qs}`)
}

export async function deleteBindRecord(id: number) {
  return apiFetch<{ status: string; message: string; item?: BindRecord }>(`/process-scan/binds/${id}`, {
    method: 'DELETE',
  })
}

export async function fetchWipBoard(opts: { q?: string; station?: string; purchase_no?: string; limit?: number } = {}) {
  const p = new URLSearchParams()
  if (opts.q) p.set('q', opts.q)
  if (opts.station) p.set('station', opts.station)
  if (opts.purchase_no) p.set('purchase_no', opts.purchase_no)
  if (opts.limit) p.set('limit', String(opts.limit))
  const qs = p.toString() ? `?${p.toString()}` : ''
  return apiFetch<{
    items: Array<{
      barcode: string
      purchase_no: string
      model_code: string
      station: string
      station_label: string
      state: string
      operator: string
      scanned_at: string
      repair_id?: number | null
      fail_station?: string
    }>
    summary: Array<{ station: string; station_label: string; qty: number }>
    mo_issued: Array<{
      mo_no: string
      so_no: string
      material_code: string
      qty: number
      issued_sets: number
      fg_qty: number
    }>
    total: number
  }>(`/process-scan/wip${qs}`)
}

export type RepairTicket = {
  id: number
  barcode: string
  fail_station: string
  fail_station_label: string
  /** smt / dip / assy */
  repair_segment?: string
  purchase_no: string
  model_code: string
  status: string
  status_label?: string
  remark: string
  defect_symptom?: string
  repair_refdes?: string
  repair_action?: string
  opened_by: string
  started_by?: string
  closed_by: string
  opened_at: string
  started_at?: string
  closed_at: string
  has_repair_log?: boolean
  /** aoi = SMT-AOI FAIL 尚未开维修单 */
  source?: string
  aoi_id?: number
  /** AOI 解析：现象 / 位号 / 配对 */
  defect_phenomenon?: string
  defect_refdes?: string
  defect_pairs?: string
  defect_images?: string[]
  defect_image_hint?: string
}

export type RepairSegment = 'smt' | 'dip' | 'assy'

export async function fetchRepairTickets(
  opts: {
    status?: string
    barcode?: string
    purchase_no?: string
    so_id?: number
    /** smt / dip / assy（整机） */
    segment?: RepairSegment | string
    keyword?: string
    date_from?: string
    date_to?: string
    limit?: number
  } = {},
) {
  const p = new URLSearchParams()
  if (opts.status) p.set('status', opts.status)
  if (opts.barcode) p.set('barcode', opts.barcode)
  if (opts.purchase_no) p.set('purchase_no', opts.purchase_no)
  if (opts.so_id) p.set('so_id', String(opts.so_id))
  if (opts.segment) p.set('segment', String(opts.segment))
  if (opts.keyword) p.set('keyword', opts.keyword)
  if (opts.date_from) p.set('date_from', opts.date_from)
  if (opts.date_to) p.set('date_to', opts.date_to)
  if (opts.limit) p.set('limit', String(opts.limit))
  const qs = p.toString() ? `?${p.toString()}` : ''
  return apiFetch<{ items: RepairTicket[] }>(`/process-scan/repairs${qs}`)
}

export async function startRepairTicket(payload: {
  barcode?: string
  ticket_id?: number
  /** 本维修台分段，后端拒跨段开工 */
  segment?: RepairSegment | string
}) {
  return apiFetch<{ status: string; message: string; ticket: RepairTicket }>('/process-scan/repairs/start', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function completeRepairWork(payload: {
  barcode?: string
  ticket_id?: number
  defect_symptom: string
  repair_refdes: string
  repair_action: string
}) {
  return apiFetch<{
    status: string
    message: string
    ticket: RepairTicket
    next_path?: string
  }>('/process-scan/repairs/complete', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 设备不良清单点编码：开维修单并留档 */
export async function recordRepairFromDevice(payload: {
  barcode: string
  fail_station?: string
  purchase_no?: string
  model_code?: string
  remark?: string
  defect_symptom: string
  repair_refdes: string
  repair_action: string
}) {
  return apiFetch<{
    status: string
    message: string
    ticket: RepairTicket
    next_path?: string
  }>('/process-scan/repairs/record', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function closeRepairTicket(payload: { barcode?: string; ticket_id?: number; clear_fail_scan?: boolean }) {
  return apiFetch<{
    status: string
    id: number
    barcode: string
    message: string
    fail_station?: string
    fail_station_label?: string
    retest_path?: string
  }>('/process-scan/repairs/close', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 后焊产线：炉前 AOI 真不良复判（独立于 /scan 热路径） */
export async function confirmPreOvenAoiLine(payload: {
  barcode: string
  action: 'pass' | 'fail'
  purchase_no?: string
  model_code?: string
  remark?: string
}) {
  return apiFetch<{
    status: string
    action: string
    barcode: string
    message: string
    gate_ok?: boolean
    fail_reason?: string
    already_confirmed?: boolean
  }>('/process-scan/pre-oven-aoi/line-confirm', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function submitSmtScan(payload: {
  barcode: string
  result: 'PASS' | 'FAIL' | string
  purchase_no?: string
  model_code?: string
  operator?: string
}) {
  return apiFetch<SmtScanResult>('/process-scan/smt', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 补全历史缺机型扫码，刷新后订单列表数量可回显 */
export async function backfillProcessScanModels(limit = 50000) {
  const q = new URLSearchParams({ limit: String(limit) })
  return apiFetch<{
    status: string
    laser_scanned: number
    laser_fixed: number
    order_scanned: number
    order_filled: number
    order_skipped_multi_model: number
  }>(`/process-scan/backfill-model?${q}`, { method: 'POST' })
}

export async function fetchProcessScans(
  purchaseNo: string,
  opts: { station?: ProcessStation | ''; keyword?: string; limit?: number } = {},
) {
  const q = new URLSearchParams()
  if (opts.station) q.set('station', opts.station)
  if (opts.keyword) q.set('keyword', opts.keyword)
  if (opts.limit) q.set('limit', String(opts.limit))
  return apiFetch<ProcessScanList>(
    `/process-scan/orders/${encodeURIComponent(purchaseNo)}?${q}`,
  )
}

export type ChainStep = {
  label: string
  station: string
  qty: number
  state: 'current' | 'done' | 'wait' | string
  path: string
}

export function fetchOrderChain(q: string, modelCode?: string) {
  const p = new URLSearchParams()
  p.set('q', q)
  if (modelCode?.trim()) p.set('model_code', modelCode.trim())
  return apiFetch<{ purchase_no: string; mo_no: string; steps: ChainStep[] }>(
    `/process-scan/chain?${p.toString()}`,
  )
}

export function fetchRecentScans(station: string) {
  return apiFetch<{
    items: Array<{
      barcode: string
      purchase_no: string
      model_code: string
      operator: string
      scanned_at: string
      result?: 'pass' | 'fail' | string
      result_label?: string
      repair_id?: number | null
      repair_status?: string
    }>
  }>(`/process-scan/recent?station=${encodeURIComponent(station)}`)
}

export function fetchWaitingBoards(station: string) {
  return apiFetch<{
    items: Array<{
      barcode: string
      purchase_no: string
      model_code: string
      mo_no?: string
      wait_qty?: number
      so_id?: number | null
      hint?: string
    }>
  }>(`/process-scan/waiting?station=${encodeURIComponent(station)}`)
}
