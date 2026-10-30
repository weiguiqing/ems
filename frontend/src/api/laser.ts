import { apiFetch } from '@/api/http'

export interface LaserBatch {
  id: number
  customer_id: string
  customer_name?: string | null
  laser_date: string
  model_code: string
  purchase_no: string
  order_qty: number
  seq_from: number
  seq_to: number
  barcode_prefix?: string | null
  remark?: string | null
  source: string
  created_by?: string | null
}

export interface LaserBatchInput {
  customer_id: string
  customer_name: string
  laser_date: string
  model_code: string
  purchase_no: string
  order_qty: number
  seq_range: string
  remark?: string
}

export interface OrderBoardSummary {
  purchase_no: string
  total: number
  pass_count: number
  fail_count: number
  unknown_count: number
  items_limit?: number
  items_truncated?: boolean
  result_filter?: string
  laser_batches: Array<{
    id: number
    laser_date: string
    model_code: string
    seq_from: number
    seq_to: number
    order_qty: number
  }>
  items: Array<{
    barcode: string
    main_pcb_seq?: string | null
    prod_no?: string | null
    model_code?: string | null
    program_name?: string | null
    laser_date?: string | null
    seq?: number | null
    side?: string | null
    result: string
    ori_result?: string | null
    machine?: string | null
    site_no?: string | null
    line_name?: string | null
    part_sn?: string | null
    track_name?: string | null
    company_no?: string | null
    point_qty?: number | null
    bad_point_qty?: number | null
    begin_time?: string | null
    end_time?: string | null
    created_datetime?: string | null
    aoi_remark?: string | null
    /** 不良位号摘要，如 U53(1)、Y1(4) */
    defect_summary?: string | null
    defect_detail?: string | null
    /** 不良现象中文，如 反向、连锡（由机台缺陷码换算） */
    defect_phenomenon?: string | null
    /** 位号+现象配对，如 U8 连锡；U6 反向 */
    defect_pairs?: string | null
    tested_at?: string | null
    source_file?: string | null
  }>
}

export async function fetchLaserBatches(params: Record<string, string | number> = {}) {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
  })
  return apiFetch<LaserBatch[]>(`/laser/batches?${q}`)
}

export async function createLaserBatch(payload: LaserBatchInput) {
  return apiFetch<LaserBatch[]>('/laser/batches', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function deleteLaserBatch(id: number) {
  return apiFetch<{ ok: boolean }>(`/laser/batches/${id}`, { method: 'DELETE' })
}

export async function importDefaultLaserExcel() {
  return apiFetch<Record<string, unknown>>('/laser/batches/import-default', { method: 'POST' })
}

export async function importFeilisiPrintRegister() {
  return apiFetch<{
    path: string
    sheet: string
    created: number
    updated: number
    skipped: number
    errors: string[]
    ict_rematch_linked?: number
    aoi_rematch_matched?: number
  }>('/laser/batches/import-feilisi-print-register', { method: 'POST' })
}

export async function importEnjiuPrintRegister() {
  return apiFetch<{
    path: string
    sheet: string
    created: number
    updated: number
    skipped: number
    errors: string[]
    ict_rematch_linked?: number
  }>('/laser/batches/import-enjiu-print-register', { method: 'POST' })
}

export async function syncAoi(forceAll = false) {
  return apiFetch<Record<string, unknown>>(`/laser/aoi/sync?force_all=${forceAll ? 'true' : 'false'}`, {
    method: 'POST',
  })
}

export async function syncIct(forceAll = false) {
  return apiFetch<Record<string, unknown>>(`/laser/ict/sync?force_all=${forceAll ? 'true' : 'false'}`, {
    method: 'POST',
  })
}

export async function syncTtsLaser(rematch = true) {
  return apiFetch<Record<string, unknown>>(`/laser/tts/sync?rematch=${rematch ? 'true' : 'false'}`, {
    method: 'POST',
  })
}

export interface OrderIctBoardSummary {
  purchase_no: string
  model_code?: string
  total: number
  pass_count: number
  fail_count: number
  unknown_count: number
  items_limit?: number
  items_truncated?: boolean
  result_filter?: string
  items: Array<{
    barcode: string
    model_code?: string | null
    board_name?: string | null
    result: string
    machine_id?: string | null
    ict_id?: string | null
    laser_date?: string | null
    seq?: number | null
    tested_at?: string | null
    source_file?: string | null
    source_host?: string | null
  }>
}

export interface OrderPreOvenAoiSummary {
  purchase_no: string
  total: number
  pass_count: number
  fail_count: number
  unknown_count: number
  false_positive_count?: number
  items_limit?: number
  items_truncated?: boolean
  result_filter?: string
  model_code?: string
  items: Array<{
    barcode: string
    model_code?: string | null
    result: string
    side?: string | null
    laser_date?: string | null
    seq?: number | null
    tested_at?: string | null
    machine?: string | null
    fail_summary?: string | null
    fail_kind?: string | null
  }>
}

export async function fetchOrderBoards(
  purchaseNo: string,
  customerId = '',
  keyword = '',
  opts: { result?: string; includeItems?: boolean; limit?: number } = {},
) {
  const q = new URLSearchParams()
  if (customerId) q.set('customer_id', customerId)
  if (keyword) q.set('keyword', keyword)
  if (opts.result) q.set('result', opts.result)
  q.set('include_items', opts.includeItems === false ? 'false' : 'true')
  if (opts.limit) q.set('limit', String(opts.limit))
  return apiFetch<OrderBoardSummary>(
    `/laser/orders/${encodeURIComponent(purchaseNo)}/boards?${q}`,
    { timeoutMs: 60000 },
  )
}

/** 导出《SMT AOI良率统计表》xlsx（工单汇总 / 日报不良 / 合格率） */
export async function exportOrderAoiYieldExcel(purchaseNo: string) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(
    `/api/laser/orders/${encodeURIComponent(purchaseNo)}/aoi-yield-export`,
    {
      method: 'GET',
      headers: token ? { 'X-Auth-Token': token } : {},
      cache: 'no-store',
    },
  )
  if (!res.ok) {
    let msg = '导出良率统计失败'
    try {
      const j = await res.json()
      msg = j.detail || j.message || msg
    } catch {
      /* ignore */
    }
    throw new Error(typeof msg === 'string' ? msg : '导出良率统计失败')
  }
  const disposition = res.headers.get('Content-Disposition') || ''
  const star = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  const plain = disposition.match(/filename="?([^";]+)"?/i)
  const filename = star
    ? decodeURIComponent(star[1])
    : plain
      ? decodeURIComponent(plain[1])
      : `SMT_AOI良率统计表_${purchaseNo}.xlsx`
  const blob = await res.blob()
  return { blob, filename }
}

export async function fetchOrderIctBoards(
  purchaseNo: string,
  customerId = '',
  keyword = '',
  opts: { result?: string; includeItems?: boolean; limit?: number; modelCode?: string } = {},
) {
  const q = new URLSearchParams()
  if (customerId) q.set('customer_id', customerId)
  if (opts.modelCode) q.set('model_code', opts.modelCode)
  if (keyword) q.set('keyword', keyword)
  if (opts.result) q.set('result', opts.result)
  q.set('include_items', opts.includeItems === false ? 'false' : 'true')
  if (opts.limit) q.set('limit', String(opts.limit))
  return apiFetch<OrderIctBoardSummary>(
    `/laser/orders/${encodeURIComponent(purchaseNo)}/ict-boards?${q}`,
    { timeoutMs: 60000 },
  )
}

export async function fetchOrderPreOvenAoiBoards(
  purchaseNo: string,
  customerId = '',
  keyword = '',
  opts: {
    result?: string
    includeItems?: boolean
    limit?: number
    modelCode?: string
  } = {},
) {
  const q = new URLSearchParams()
  if (customerId) q.set('customer_id', customerId)
  if (opts.modelCode) q.set('model_code', opts.modelCode)
  if (keyword) q.set('keyword', keyword)
  if (opts.result) q.set('result', opts.result)
  q.set('include_items', opts.includeItems === false ? 'false' : 'true')
  if (opts.limit) q.set('limit', String(opts.limit))
  return apiFetch<OrderPreOvenAoiSummary>(
    `/laser/orders/${encodeURIComponent(purchaseNo)}/pre-oven-aoi-boards?${q}`,
  )
}

export interface OrderAteBoardSummary {
  purchase_no: string
  total: number
  pass_count: number
  fail_count: number
  unknown_count: number
  items_truncated?: boolean
  result_filter?: string
  items: Array<{
    id: number
    barcode: string
    result: string
    part_no?: string | null
    work_order_no?: string | null
    program_name?: string | null
    operator?: string | null
    machine_id?: string | null
    tested_at?: string | null
    duration?: string | null
    source_folder?: string | null
    source_file?: string | null
  }>
}

export interface AteReportDetail {
  id: number
  barcode: string
  result: string
  work_order_no?: string | null
  fixture_no?: string | null
  part_no?: string | null
  program_name?: string | null
  operator?: string | null
  started_at?: string | null
  ended_at?: string | null
  duration?: string | null
  tested_at?: string | null
  machine_id?: string | null
  source_host?: string | null
  source_folder?: string | null
  source_file?: string | null
  purchase_no?: string | null
  mo_no?: string | null
  items: Array<{
    seq?: string
    content?: string
    lo?: string
    meas?: string
    hi?: string
    result?: string
  }>
}

export async function fetchOrderAteBoards(
  purchaseNo: string,
  customerId = '',
  keyword = '',
  opts: { result?: string; includeItems?: boolean; limit?: number } = {},
) {
  const q = new URLSearchParams()
  if (customerId) q.set('customer_id', customerId)
  if (keyword) q.set('keyword', keyword)
  if (opts.result) q.set('result', opts.result)
  q.set('include_items', opts.includeItems === false ? 'false' : 'true')
  if (opts.limit) q.set('limit', String(opts.limit))
  return apiFetch<OrderAteBoardSummary>(
    `/laser/orders/${encodeURIComponent(purchaseNo)}/ate-boards?${q}`,
  )
}

export async function fetchAteReport(id: number) {
  return apiFetch<AteReportDetail>(`/laser/ate/reports/${id}`)
}

export async function syncAte(forceAll = false) {
  return apiFetch<Record<string, unknown>>(`/laser/ate/sync?force_all=${forceAll ? 'true' : 'false'}`, {
    method: 'POST',
  })
}

export async function uploadAteReport(file: File) {
  const fd = new FormData()
  fd.append('file', file)
  return apiFetch<{ id: number; barcode: string; result: string; purchase_no?: string }>(
    '/laser/ate/upload',
    { method: 'POST', body: fd },
  )
}
