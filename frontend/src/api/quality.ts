import { apiFetch, ApiError } from '@/api/http'

export interface AoiLookup {
  barcode: string
  result?: string | null
  machine?: string | null
  source_file?: string | null
  tested_at?: string | null
  purchase_no?: string | null
  model_code?: string | null
  product_name?: string | null
  side?: string | null
  synced_at?: string | null
  storage: string
  can_override: boolean
  is_qc_override: boolean
  gate_ok: boolean
  gate_message?: string
}

export interface AoiOverrideResult {
  id: number
  barcode: string
  previous_result?: string | null
  aoi_result: string
  storage: string
  operator: string
  reason: string
  gate_ok: boolean
  gate_message?: string
  created_at?: string
}

export interface AoiOverrideRow {
  id: number
  barcode: string
  prev_result: string
  new_result: string
  prev_machine?: string | null
  prev_source_file?: string | null
  prev_tested_at?: string | null
  purchase_no?: string | null
  model_code?: string | null
  reason: string
  remark?: string | null
  operator: string
  operator_role?: string | null
  storage: string
  created_at?: string | null
}

export interface AoiFailRow {
  barcode: string
  result?: string | null
  machine?: string | null
  source_file?: string | null
  tested_at?: string | null
  synced_at?: string | null
  purchase_no?: string | null
  model_code?: string | null
  product_name?: string | null
  side?: string | null
  defect_summary?: string | null
  defect_detail?: string | null
  storage: string
  can_override: boolean
}

export interface AoiFailsPage {
  total: number
  hot_total?: number
  archive_total?: number
  items: AoiFailRow[]
  limit: number
  offset: number
}

export function listAoiFails(params: {
  keyword?: string
  purchase_no?: string
  model_code?: string
  limit?: number
  offset?: number
} = {}) {
  const q = new URLSearchParams()
  if (params.keyword) q.set('keyword', params.keyword)
  if (params.purchase_no) q.set('purchase_no', params.purchase_no)
  if (params.model_code) q.set('model_code', params.model_code)
  if (params.limit != null) q.set('limit', String(params.limit))
  if (params.offset != null) q.set('offset', String(params.offset))
  const qs = q.toString()
  return apiFetch<AoiFailsPage>(`/quality/aoi/fails${qs ? `?${qs}` : ''}`)
}

export function lookupAoi(barcode: string) {
  const q = new URLSearchParams({ barcode })
  return apiFetch<AoiLookup>(`/quality/aoi/lookup?${q}`)
}

export function overrideAoiPass(payload: {
  barcode: string
  reason: string
  remark?: string
  confirm_password: string
}) {
  return apiFetch<AoiOverrideResult>('/quality/aoi/override-pass', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function listAoiOverrides(params: { barcode?: string; limit?: number; offset?: number } = {}) {
  const q = new URLSearchParams()
  if (params.barcode) q.set('barcode', params.barcode)
  if (params.limit != null) q.set('limit', String(params.limit))
  if (params.offset != null) q.set('offset', String(params.offset))
  const qs = q.toString()
  return apiFetch<{ total: number; items: AoiOverrideRow[] }>(
    `/quality/aoi/overrides${qs ? `?${qs}` : ''}`,
  )
}

export interface ProcessDefectDashboard {
  kpi: {
    inspect_total: number
    defect_batch_total: number
    detail_qty: number
    defect_rate: number | null
    model_count: number
    phenomenon_count: number
    row_count: number
  }
  pareto: { name: string; qty: number; share: number; cum_share: number }[]
  trend: { date: string; inspect_qty: number; defect_qty: number; detail_qty: number; rate: number | null }[]
  by_customer: { name: string; qty: number }[]
  by_station: { name: string; qty: number }[]
  model_summary: {
    model_code: string
    inspect_qty: number
    defect_qty: number
    detail_qty: number
    rate: number | null
    top_phenomenon: string
  }[]
  heatmap: { models: string[]; phenomena: string[]; data: number[][] }
}

export interface ProcessDefectMeta {
  year_months: string[]
  customers: string[]
  stations: string[]
}

export function fetchProcessDefectMeta() {
  return apiFetch<ProcessDefectMeta>('/quality/process-defects/meta')
}

export function fetchProcessDefectDashboard(params: {
  year_month?: string
  customer?: string
  station?: string
  model_code?: string
} = {}) {
  const q = new URLSearchParams()
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.customer) q.set('customer', params.customer)
  if (params.station) q.set('station', params.station)
  if (params.model_code) q.set('model_code', params.model_code)
  const qs = q.toString()
  return apiFetch<ProcessDefectDashboard>(`/quality/process-defects/dashboard${qs ? `?${qs}` : ''}`)
}

export function fetchProcessDefectBatches(limit = 20) {
  return apiFetch<{ items: {
    id: number
    filename: string
    operator: string
    row_count: number
    replaced_rows: number
    customers?: string | null
    year_months?: string | null
    imported_at?: string | null
  }[] }>(`/quality/process-defects/batches?limit=${limit}`)
}

export function fetchProcessDefectDetails(params: {
  year_month?: string
  customer?: string
  station?: string
  model_code?: string
  phenomenon?: string
  limit?: number
  offset?: number
} = {}) {
  const q = new URLSearchParams()
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.customer) q.set('customer', params.customer)
  if (params.station) q.set('station', params.station)
  if (params.model_code) q.set('model_code', params.model_code)
  if (params.phenomenon) q.set('phenomenon', params.phenomenon)
  if (params.limit != null) q.set('limit', String(params.limit))
  if (params.offset != null) q.set('offset', String(params.offset))
  const qs = q.toString()
  return apiFetch<{ total: number; items: Record<string, unknown>[] }>(
    `/quality/process-defects/details${qs ? `?${qs}` : ''}`,
  )
}

export async function importProcessDefectExcel(file: File) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch('/api/quality/process-defects/import', {
    method: 'POST',
    headers: token ? { 'X-Auth-Token': token } : {},
    body: fd,
  })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') msg = body.detail
    } catch {
      /* ignore */
    }
    throw new ApiError(msg || '导入失败', res.status)
  }
  return res.json() as Promise<{
    batch_id: number
    filename: string
    row_count: number
    replaced_rows: number
    customers?: string
    year_months?: string
    imported_at?: string
  }>
}

export interface ComplaintDashboard {
  kpi: {
    complaint_count: number
    qty_total: number
    model_count: number
    phenomenon_count: number
    image_count: number
    with_action_count: number
    action_rate: number | null
  }
  pareto: { name: string; qty: number; share: number; cum_share: number }[]
  trend: { date: string; qty: number }[]
  by_customer: { name: string; qty: number }[]
  by_station: { name: string; qty: number }[]
  by_dept: { name: string; qty: number }[]
  model_summary: { model_code: string; qty: number; top_phenomenon: string }[]
  heatmap: { models: string[]; phenomena: string[]; data: number[][] }
}

export interface ComplaintMeta {
  year_months: string[]
  customers: string[]
  stations: string[]
  depts: string[]
}

export function fetchComplaintMeta() {
  return apiFetch<ComplaintMeta>('/quality/complaints/meta')
}

export function fetchComplaintDashboard(params: {
  year_month?: string
  customer?: string
  station?: string
  dept?: string
  model_code?: string
} = {}) {
  const q = new URLSearchParams()
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.customer) q.set('customer', params.customer)
  if (params.station) q.set('station', params.station)
  if (params.dept) q.set('dept', params.dept)
  if (params.model_code) q.set('model_code', params.model_code)
  const qs = q.toString()
  return apiFetch<ComplaintDashboard>(`/quality/complaints/dashboard${qs ? `?${qs}` : ''}`)
}

export function fetchComplaintBatches(limit = 20) {
  return apiFetch<{ items: {
    id: number
    filename: string
    operator: string
    customer: string
    row_count: number
    image_count: number
    replaced_rows: number
    year_months?: string | null
    imported_at?: string | null
  }[] }>(`/quality/complaints/batches?limit=${limit}`)
}

export function fetchComplaintDetails(params: {
  year_month?: string
  customer?: string
  station?: string
  dept?: string
  model_code?: string
  phenomenon?: string
  limit?: number
  offset?: number
} = {}) {
  const q = new URLSearchParams()
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.customer) q.set('customer', params.customer)
  if (params.station) q.set('station', params.station)
  if (params.dept) q.set('dept', params.dept)
  if (params.model_code) q.set('model_code', params.model_code)
  if (params.phenomenon) q.set('phenomenon', params.phenomenon)
  if (params.limit != null) q.set('limit', String(params.limit))
  if (params.offset != null) q.set('offset', String(params.offset))
  const qs = q.toString()
  return apiFetch<{
    total: number
    items: {
      id: number
      customer: string
      complaint_date: string | null
      model_code: string
      barcode: string | null
      pcba_code: string | null
      station: string
      ref_des: string | null
      phenomenon: string
      phenomenon_norm: string
      category: string | null
      qty: number
      dept: string | null
      analysis: string | null
      action: string | null
      images: { id: number; url: string; sort_no: number }[]
    }[]
    limit: number
    offset: number
  }>(`/quality/complaints/details${qs ? `?${qs}` : ''}`)
}

export interface BarcodeTraceScanRow {
  id: number
  barcode: string
  purchase_no: string
  line_key: string
  status: string
  status_label: string
  code_type?: string | null
  operator?: string | null
  scanned_at?: string | null
  shipped_at?: string | null
  shipment_id?: number | null
  shipment_no?: string | null
  box_id?: number | null
  box_no?: string | null
  box_status?: string | null
  box_status_label?: string | null
  box_qty?: number | null
  box_qty_target?: number | null
  box_barcodes?: string[]
  source: string
}

export interface BarcodeTraceLegacyRow {
  id: number
  barcode: string
  barcode_norm: string
  order_no: string
  product_code: string
  product_name: string
  package_no: string
  package_status: string
  package_at?: string | null
  line_key?: string | null
  match_status: string
  synced_to_scans: boolean
  remote_id?: number | null
  updated_at?: string | null
}

export interface BarcodeTraceProcessRow {
  id: number
  barcode: string
  station: string
  station_label: string
  purchase_no?: string | null
  model_code?: string | null
  customer_id?: string | null
  operator?: string | null
  scanned_at?: string | null
  ori_result?: string | null
  manual_result?: string | null
  final_result?: string | null
  result_label?: string | null
  source?: string | null
  from_legacy?: boolean
}

export interface BarcodeTraceChecklistItem {
  key: string
  label: string
  passed: boolean
  status_text: string
  at?: string | null
  operator?: string | null
  detail?: string | null
  source?: string | null
}

export interface BarcodeTraceLegacyInfo {
  has_packing: boolean
  has_process: boolean
  has_synced_to_local?: boolean
  has_any: boolean
  summary: string
}

export interface BarcodeTraceResult {
  barcode: string
  barcode_norm: string
  resolved_barcode?: string
  found: boolean
  match_mode?: 'exact' | 'fuzzy' | 'none' | string
  checklist?: BarcodeTraceChecklistItem[]
  legacy?: BarcodeTraceLegacyInfo
  local_inbound: BarcodeTraceScanRow[]
  legacy_packing: BarcodeTraceLegacyRow[]
  legacy_in_local_scans: BarcodeTraceScanRow[]
  process_scans?: BarcodeTraceProcessRow[]
  ict?: {
    barcode: string
    result?: string | null
    machine_id?: string | null
    model_code?: string | null
    purchase_no?: string | null
    tested_at?: string | null
    source_file?: string | null
  } | null
  aoi?: {
    barcode: string
    result?: string | null
    machine?: string | null
    model_code?: string | null
    purchase_no?: string | null
    side?: string | null
    tested_at?: string | null
    source_file?: string | null
  } | null
  pack_box?: {
    id: number
    box_no: string
    purchase_no?: string
    goods_no?: string
    goods_name?: string
    qty: number
    qty_target: number
    status: string
    status_label: string
    barcodes: string[]
  } | null
  summary: string
}

export function fetchBarcodeTrace(barcode: string) {
  const q = new URLSearchParams({ barcode: barcode.trim() })
  return apiFetch<BarcodeTraceResult>(`/quality/barcode-trace?${q}`)
}

export interface ProductionDayTarget {
  barcode: string
  purchase_no: string
  model_code: string
  work_line: string
  production_day: string
  first_pass_at?: string | null
  first_station?: string
  first_station_label?: string
  first_operator?: string
  day_source?: string
  day_source_label?: string
  order_source?: string
  can_list_peers?: boolean
}

export interface ProductionDayPeer {
  barcode: string
  purchase_no: string
  model_code: string
  production_day: string
  first_pass_at?: string | null
  first_station?: string
  first_station_label?: string
  first_operator?: string
}

export interface ProductionDayTraceResult {
  found: boolean
  barcode: string
  query_barcode: string
  scope: 'order' | 'line' | string
  scope_label: string
  summary: string
  target: ProductionDayTarget
  can_list_peers?: boolean
  peers_note?: string
  total: number
  items: ProductionDayPeer[]
  /** 本板全部过站实绩（含包装入箱若有） */
  process_scans?: BarcodeTraceProcessRow[]
  process_scan_count?: number
}

export function fetchProductionDayTrace(barcode: string, scope: 'order' | 'line' = 'order') {
  const q = new URLSearchParams({ barcode: barcode.trim(), scope })
  return apiFetch<ProductionDayTraceResult>(`/quality/barcode-trace/production-day?${q}`)
}

export async function exportProductionDayTraceBlob(
  barcode: string,
  scope: 'order' | 'line' = 'order',
) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const q = new URLSearchParams({ barcode: barcode.trim(), scope })
  const res = await fetch(`/api/quality/barcode-trace/production-day/export?${q}`, {
    headers: token ? { 'X-Auth-Token': token } : {},
  })
  if (!res.ok) {
    let msg = '导出失败'
    try {
      const j = await res.json()
      msg = j.detail || j.message || msg
    } catch {
      /* ignore */
    }
    throw new Error(typeof msg === 'string' ? msg : '导出失败')
  }
  const disposition = res.headers.get('Content-Disposition') || ''
  const star = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  const plain = disposition.match(/filename="?([^";]+)"?/i)
  const filename = star
    ? decodeURIComponent(star[1])
    : plain
      ? decodeURIComponent(plain[1])
      : `板码追溯_${barcode}_${Date.now()}.xlsx`
  const blob = await res.blob()
  return { blob, filename }
}

export interface BatchTraceOption {
  purchase_no: string
  model_code: string
  scan_rows: number
  plugin_barcodes: number
  label: string
}

export interface BatchTraceStation {
  station: string
  label: string
  passed: number
  missing: number
  universe: number
  note?: string
}

export interface BatchTraceSummary {
  purchase_no: string
  model_code: string
  plugin_universe: number
  stations: BatchTraceStation[]
  summary: string
}

export interface BatchTraceBarcodeItem {
  barcode: string
  station: string
  station_label: string
  scope: string
  at?: string | null
  operator?: string | null
}

export function fetchBatchTraceOptions(keyword: string, limit = 40) {
  const q = new URLSearchParams({ keyword, limit: String(limit) })
  return apiFetch<{ keyword: string; options: BatchTraceOption[]; summary: string }>(
    `/quality/barcode-trace/options?${q}`,
  )
}

export function fetchBatchTraceSummary(purchaseNo: string, modelCode = '') {
  const q = new URLSearchParams({ purchase_no: purchaseNo })
  if (modelCode) q.set('model_code', modelCode)
  return apiFetch<BatchTraceSummary>(`/quality/barcode-trace/batch-summary?${q}`)
}

export function fetchBatchTraceBarcodes(params: {
  purchase_no: string
  model_code?: string
  station: string
  scope: 'passed' | 'missing'
  page?: number
  page_size?: number
}) {
  const q = new URLSearchParams({
    purchase_no: params.purchase_no,
    station: params.station,
    scope: params.scope,
    page: String(params.page ?? 1),
    page_size: String(params.page_size ?? 50),
  })
  if (params.model_code) q.set('model_code', params.model_code)
  return apiFetch<{
    purchase_no: string
    model_code: string
    station: string
    station_label: string
    scope: string
    page: number
    page_size: number
    total: number
    items: BatchTraceBarcodeItem[]
    note?: string
  }>(`/quality/barcode-trace/batch-barcodes?${q}`)
}

/** 图片 URL（带 access_token，供 <img>/<el-image> 使用） */
export function complaintImageSrc(imageId: number) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const q = token ? `?access_token=${encodeURIComponent(token)}` : ''
  return `/api/quality/complaints/images/${imageId}${q}`
}

export async function importComplaintExcel(file: File) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch('/api/quality/complaints/import', {
    method: 'POST',
    headers: token ? { 'X-Auth-Token': token } : {},
    body: fd,
  })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') msg = body.detail
    } catch {
      /* ignore */
    }
    throw new ApiError(msg || '导入失败', res.status)
  }
  return res.json() as Promise<{
    batch_id: number
    filename: string
    customer: string
    row_count: number
    image_count: number
    replaced_rows: number
    year_months?: string
    imported_at?: string
  }>
}

export interface PreOvenAoiFailRow {
  barcode: string
  result?: string | null
  fail_reason?: string
  fail_kind?: string
  fail_kind_label?: string
  purchase_no?: string | null
  model_code?: string | null
  product_name?: string | null
  side?: string | null
  machine?: string | null
  tested_at?: string | null
  source_file?: string | null
}

export interface PreOvenAoiOverrideResult {
  id: number
  barcode: string
  previous_result?: string | null
  pre_oven_aoi_result: string
  operator: string
  reason: string
  gate_ok: boolean
  gate_message?: string
  created_at?: string
}

export async function fetchPreOvenAoiFails(params: {
  keyword?: string
  purchase_no?: string
  model_code?: string
  limit?: number
  offset?: number
} = {}) {
  const q = new URLSearchParams()
  if (params.keyword) q.set('keyword', params.keyword)
  if (params.purchase_no) q.set('purchase_no', params.purchase_no)
  if (params.model_code) q.set('model_code', params.model_code)
  if (params.limit != null) q.set('limit', String(params.limit))
  if (params.offset != null) q.set('offset', String(params.offset))
  const qs = q.toString()
  return apiFetch<{ total: number; items: PreOvenAoiFailRow[] }>(
    `/quality/pre-oven-aoi/fails${qs ? `?${qs}` : ''}`,
  )
}

export async function overridePreOvenAoiPass(payload: {
  barcode: string
  reason: string
  remark?: string
  confirm_password: string
}) {
  return apiFetch<PreOvenAoiOverrideResult>('/quality/pre-oven-aoi/override-pass', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function fetchPreOvenAoiQcRecords(params: {
  barcode?: string
  limit?: number
  offset?: number
} = {}) {
  const q = new URLSearchParams()
  if (params.barcode) q.set('barcode', params.barcode)
  if (params.limit != null) q.set('limit', String(params.limit))
  if (params.offset != null) q.set('offset', String(params.offset))
  const qs = q.toString()
  return apiFetch<{
    total: number
    items: Array<{
      id: number
      barcode: string
      action: string
      prev_result: string
      fail_reason?: string
      reason?: string
      remark?: string
      operator: string
      purchase_no?: string | null
      model_code?: string | null
      created_at?: string | null
    }>
  }>(`/quality/pre-oven-aoi/records${qs ? `?${qs}` : ''}`)
}

/** —— 文控月度品质报表 —— */

export interface QaMonthlyTypeCard {
  type: number
  name: string
  short: string
  ready: boolean
  file_count: number
  row_count: number
  months: string[]
  last_synced_at?: string | null
  last_status: string
}

export interface QaMonthlySyncStatus {
  config: {
    auto_sync_enabled: boolean
    sync_interval_minutes: number
    root_path: string
    lookback_months: number
    parse_types: number[]
    root_exists: boolean
  }
  counts: {
    repair: number
    lot_inspect: number
    qa_lots?: number
    events?: number
    sync_files: number
  }
  months_found?: string[]
  type_cards?: QaMonthlyTypeCard[]
  last_run: {
    id: number
    started_at?: string | null
    finished_at?: string | null
    trigger: string
    year_month: string
    scanned: number
    parsed: number
    skipped: number
    errors: number
    message: string
  } | null
  recent_files: Array<{
    id: number
    rel_path: string
    year_month: string
    report_type: number
    row_count: number
    status: string
    message: string
    synced_at?: string | null
  }>
}

export interface QaMonthlyTypeSummary {
  report_type: number
  name: string
  ready: boolean
  year_month: string
  customer_code: string
  message?: string
  kpi: Array<{ label: string; value: number | string | null; format?: string }>
  charts: {
    trend: {
      grain: string
      labels: string[]
      series: Array<{
        name: string
        type: string
        data: Array<number | null>
        as_percent?: boolean
      }>
    }
    bars: Array<{ name: string; value: number; rate?: number | null }>
    pie: Array<{ name: string; value: number }>
    pareto: Array<{ name: string; value: number; cum_rate: number }>
  }
  sample_rows: Array<Record<string, unknown>>
  sample_columns: Array<{ key: string; label: string }>
  detail_path: string
}

export function fetchQaMonthlyTypeSummary(
  reportType: number,
  params: { year_month?: string; customer_code?: string } = {},
) {
  const q = new URLSearchParams()
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.customer_code) q.set('customer_code', params.customer_code)
  const qs = q.toString()
  return apiFetch<QaMonthlyTypeSummary>(
    `/quality/monthly/types/${reportType}/summary${qs ? `?${qs}` : ''}`,
  )
}

export function fetchQaMonthlySyncStatus() {
  return apiFetch<QaMonthlySyncStatus>('/quality/monthly/sync/status')
}

export function runQaMonthlySync(params: { year_month?: string; force_all?: boolean } = {}) {
  const q = new URLSearchParams()
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.force_all) q.set('force_all', 'true')
  const qs = q.toString()
  return apiFetch<{
    ok: boolean
    message?: string
    scanned: number
    parsed: number
    skipped: number
    errors: number
    warnings?: string[]
  }>(`/quality/monthly/sync/run${qs ? `?${qs}` : ''}`, { method: 'POST', timeoutMs: 120000 })
}

export interface QaMonthlyDashboardCharts {
  trend: {
    grain: 'day' | 'month' | string
    labels: string[]
    ipqc_ok_rate: Array<number | null>
    qa_yield: Array<number | null>
    repair_count: number[]
  }
  defect_top: Array<{ name: string; value: number; cum_rate: number }>
  process_compare: Array<{
    name: string
    lots: number
    ok_rate: number | null
    ng: number
  }>
  responsibility: Array<{ name: string; value: number }>
}

export interface QaMonthlyDashboardSummary {
  year_month: string
  customer_code: string
  kpi: {
    ipqc_lots: number
    ipqc_ok: number
    ipqc_ng: number
    ipqc_ok_rate: number | null
    repair_count: number
    qa_lots: number
    qa_yield: number | null
    event_count: number
    patrol_count: number
  }
  repair_by_responsibility: Array<{ name: string; value: number }>
  risk_ng_lots: Array<{
    id: number
    inspect_date?: string | null
    customer_code: string
    order_no: string
    board_code: string
    process_name: string
    judge: string
    defect_qty?: number | null
    defect_desc: string
    inspector: string
  }>
  charts?: QaMonthlyDashboardCharts
}

export function fetchQaMonthlyDashboard(params: { year_month?: string; customer_code?: string } = {}) {
  const q = new URLSearchParams()
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.customer_code) q.set('customer_code', params.customer_code)
  const qs = q.toString()
  return apiFetch<QaMonthlyDashboardSummary>(`/quality/monthly/dashboard/summary${qs ? `?${qs}` : ''}`)
}

export function fetchQaMonthlyRepairs(params: {
  year_month?: string
  customer_code?: string
  barcode?: string
  keyword?: string
  limit?: number
  offset?: number
} = {}) {
  const q = new URLSearchParams()
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.customer_code) q.set('customer_code', params.customer_code)
  if (params.barcode) q.set('barcode', params.barcode)
  if (params.keyword) q.set('keyword', params.keyword)
  if (params.limit != null) q.set('limit', String(params.limit))
  if (params.offset != null) q.set('offset', String(params.offset))
  const qs = q.toString()
  return apiFetch<{ total: number; items: Array<Record<string, unknown>> }>(
    `/quality/monthly/repairs${qs ? `?${qs}` : ''}`,
  )
}

export function fetchQaMonthlyLotInspects(params: {
  report_type?: number
  year_month?: string
  customer_code?: string
  judge?: string
  process_name?: string
  keyword?: string
  limit?: number
  offset?: number
} = {}) {
  const q = new URLSearchParams()
  if (params.report_type != null) q.set('report_type', String(params.report_type))
  if (params.year_month) q.set('year_month', params.year_month)
  if (params.customer_code) q.set('customer_code', params.customer_code)
  if (params.judge) q.set('judge', params.judge)
  if (params.process_name) q.set('process_name', params.process_name)
  if (params.keyword) q.set('keyword', params.keyword)
  if (params.limit != null) q.set('limit', String(params.limit))
  if (params.offset != null) q.set('offset', String(params.offset))
  const qs = q.toString()
  return apiFetch<{ total: number; items: Array<Record<string, unknown>> }>(
    `/quality/monthly/lot-inspects${qs ? `?${qs}` : ''}`,
  )
}
